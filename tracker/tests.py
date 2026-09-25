from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse

from .models import JobApplication, MatchResult, Resume, Skill
from .scoring import clean_text, extract_skills, score_match
from .skills_data import SKILLS

User = get_user_model()

SAMPLE_JD = """
We are looking for a Python Developer with experience in Django and REST API development.
Required: Python, Django, MySQL or PostgreSQL, Git, and basic understanding of Docker.
Familiarity with React and AWS is a plus. You will write unit tests and debug production issues.
"""

SAMPLE_RESUME = """
Computer Science graduate skilled in Python, Django, and MySQL. Built REST APIs for a student
management system using Django REST Framework. Comfortable with Git and version control.
Learning React. Completed coursework in data structures and algorithms.
"""


def seed_skills():
    for name, category, aliases in SKILLS:
        Skill.objects.update_or_create(name=name, defaults={"category": category, "aliases": ", ".join(aliases)})


class ScoringTests(TestCase):
    def setUp(self):
        seed_skills()

    def test_clean_text_normalises_bullets_and_case(self):
        self.assertEqual(clean_text("Python \u2022 Django"), "python django")

    def test_extract_skills_finds_known_terms(self):
        skills = extract_skills("Experience with Django REST Framework and js.")
        self.assertIn("Django REST Framework", skills)
        self.assertIn("JavaScript", skills)

    def test_extract_skills_no_false_positive_for_short_ambiguous_terms(self):
        # "R" and "C" are ambiguous single letters and must not match everyday text
        skills = extract_skills("You are a great candidate for our team.")
        self.assertNotIn("R", skills)
        self.assertNotIn("C", skills)

    def test_score_match_is_explainable_and_bounded(self):
        result = score_match(SAMPLE_RESUME, SAMPLE_JD)
        self.assertGreaterEqual(result["score"], 0)
        self.assertLessEqual(result["score"], 100)
        self.assertIn("Python", result["matched_skills"])
        self.assertIn("Django", result["matched_skills"])
        self.assertIn("Docker", result["missing_skills"])
        self.assertGreater(result["score"], 40)  # decent overlap should score reasonably

    def test_score_match_handles_empty_jd_skills_gracefully(self):
        result = score_match(SAMPLE_RESUME, "We are a friendly company looking for a great teammate.")
        self.assertIsNone(result["skill_score"])
        self.assertGreaterEqual(result["score"], 0)


class AuthAndAccessTests(TestCase):
    def setUp(self):
        seed_skills()
        self.alice = User.objects.create_user("alice", password="pass12345", email="alice@example.com")
        self.bob = User.objects.create_user("bob", password="pass12345", email="bob@example.com")
        self.app = JobApplication.objects.create(user=self.alice, company="Acme", role="Developer",
                                                  jd_text=SAMPLE_JD)

    def test_signup_creates_and_logs_in_user(self):
        resp = self.client.post(reverse("signup"), {
            "username": "carol", "email": "carol@example.com",
            "password1": "a-strong-pass-1", "password2": "a-strong-pass-1",
        })
        self.assertEqual(resp.status_code, 302)
        self.assertTrue(User.objects.filter(username="carol").exists())

    def test_dashboard_requires_login(self):
        resp = self.client.get(reverse("dashboard"))
        self.assertEqual(resp.status_code, 302)

    def test_user_cannot_view_another_users_application(self):
        # Looked up through a queryset already filtered to the owner, so a non-owner
        # gets a plain 404 rather than a 403 that would confirm the object exists.
        self.client.login(username="bob", password="pass12345")
        resp = self.client.get(reverse("application_detail", args=[self.app.pk]))
        self.assertEqual(resp.status_code, 404)

    def test_owner_can_view_own_application(self):
        self.client.login(username="alice", password="pass12345")
        resp = self.client.get(reverse("application_detail", args=[self.app.pk]))
        self.assertEqual(resp.status_code, 200)

    def test_status_change_is_recorded_in_history(self):
        self.client.login(username="alice", password="pass12345")
        self.client.post(reverse("application_status", args=[self.app.pk]), {"status": "applied"})
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, "applied")
        self.assertTrue(self.app.history.filter(new_status="applied").exists())


class MatchFlowTests(TestCase):
    def setUp(self):
        seed_skills()
        self.user = User.objects.create_user("dana", password="pass12345", email="dana@example.com")
        self.client.login(username="dana", password="pass12345")
        self.app = JobApplication.objects.create(user=self.user, company="Acme", role="Developer",
                                                  jd_text=SAMPLE_JD)
        self.resume = Resume.objects.create(user=self.user, title="My resume", extracted_text=SAMPLE_RESUME)

    def test_run_match_creates_result_and_redirects_to_report(self):
        resp = self.client.post(reverse("run_match", args=[self.app.pk]), {"resume_id": self.resume.pk})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(MatchResult.objects.count(), 1)

    def test_match_report_shows_score(self):
        self.client.post(reverse("run_match", args=[self.app.pk]), {"resume_id": self.resume.pk})
        match = MatchResult.objects.first()
        resp = self.client.get(reverse("match_report", args=[match.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "Match report")

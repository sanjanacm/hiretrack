from django.conf import settings
from django.db import models
from django.urls import reverse
from django.utils import timezone


class Skill(models.Model):
    """Admin-managed skills dictionary used by the match scorer."""

    name = models.CharField(max_length=80, unique=True)
    aliases = models.TextField(blank=True, help_text="Comma-separated alternative spellings, e.g. js, ecmascript")
    category = models.CharField(max_length=40, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["name"]

    def __str__(self):
        return self.name

    def alias_list(self):
        return [a.strip() for a in self.aliases.split(",") if a.strip()]


class Resume(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="resumes")
    title = models.CharField(max_length=120)
    file = models.FileField(upload_to="resumes/%Y/%m/", blank=True)
    extracted_text = models.TextField()
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-uploaded_at"]

    def __str__(self):
        return self.title

    def get_absolute_url(self):
        return reverse("resume_detail", args=[self.pk])

    def delete(self, *args, **kwargs):
        if self.file:
            self.file.delete(save=False)
        super().delete(*args, **kwargs)


class JobApplication(models.Model):
    class Status(models.TextChoices):
        SAVED = "saved", "Saved"
        APPLIED = "applied", "Applied"
        INTERVIEW = "interview", "Interview"
        OFFER = "offer", "Offer"
        REJECTED = "rejected", "Rejected"

    ACTIVE_STATUSES = (Status.SAVED, Status.APPLIED, Status.INTERVIEW)

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="applications")
    company = models.CharField(max_length=150)
    role = models.CharField(max_length=150)
    location = models.CharField(max_length=120, blank=True)
    job_url = models.URLField(blank=True, max_length=500)
    jd_text = models.TextField("Job description", blank=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.SAVED)
    applied_date = models.DateField(null=True, blank=True)
    follow_up_date = models.DateField(null=True, blank=True)
    reminder_sent_on = models.DateField(null=True, blank=True, editable=False)
    notes = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["-updated_at"]

    def __str__(self):
        return f"{self.role} at {self.company}"

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._original_status = self.status

    def get_absolute_url(self):
        return reverse("application_detail", args=[self.pk])

    def save(self, *args, **kwargs):
        is_new = self.pk is None
        old_status = "" if is_new else self._original_status
        # set the applied date automatically the first time the job is marked applied
        if self.status == self.Status.APPLIED and not self.applied_date:
            self.applied_date = timezone.localdate()
        super().save(*args, **kwargs)
        if is_new or old_status != self.status:
            StatusHistory.objects.create(application=self, old_status=old_status, new_status=self.status)
        self._original_status = self.status

    @property
    def follow_up_due(self):
        return (
            self.follow_up_date is not None
            and self.follow_up_date <= timezone.localdate()
            and self.status in self.ACTIVE_STATUSES
        )


class StatusHistory(models.Model):
    application = models.ForeignKey(JobApplication, on_delete=models.CASCADE, related_name="history")
    old_status = models.CharField(max_length=12, blank=True)
    new_status = models.CharField(max_length=12)
    changed_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-changed_at", "-id"]
        verbose_name_plural = "status history"

    def __str__(self):
        return f"{self.application_id}: {self.old_status or '-'} -> {self.new_status}"

    def label(self, value):
        return dict(JobApplication.Status.choices).get(value, value)

    @property
    def old_label(self):
        return self.label(self.old_status) if self.old_status else "Created"

    @property
    def new_label(self):
        return self.label(self.new_status)


class MatchResult(models.Model):
    application = models.ForeignKey(JobApplication, on_delete=models.CASCADE, related_name="matches")
    resume = models.ForeignKey(Resume, on_delete=models.CASCADE, related_name="matches")
    score = models.FloatField()
    skill_score = models.FloatField(null=True, blank=True)
    text_score = models.FloatField(default=0)
    matched_skills = models.JSONField(default=list)
    missing_skills = models.JSONField(default=list)
    keywords = models.JSONField(default=list)
    engine = models.CharField(max_length=30, default="tfidf")
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-created_at", "-id"]

    def __str__(self):
        return f"{self.resume} vs {self.application}: {self.score:.0f}"

    def get_absolute_url(self):
        return reverse("match_report", args=[self.pk])

    @property
    def label(self):
        if self.score >= 75:
            return "Strong match"
        if self.score >= 50:
            return "Moderate match"
        return "Low match"

    @property
    def badge(self):
        return "success" if self.score >= 75 else "warning" if self.score >= 50 else "danger"

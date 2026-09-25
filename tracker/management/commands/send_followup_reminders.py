"""Optional: python manage.py send_followup_reminders  (wire up to a daily cron / Render cron job)."""
from django.conf import settings
from django.core.mail import send_mail
from django.core.management.base import BaseCommand
from django.utils import timezone

from tracker.models import JobApplication


class Command(BaseCommand):
    help = "Email each user a summary of applications with a follow-up due today or overdue."

    def handle(self, *args, **options):
        today = timezone.localdate()
        due = (JobApplication.objects
               .filter(follow_up_date__lte=today, status__in=JobApplication.ACTIVE_STATUSES)
               .exclude(reminder_sent_on=today)
               .select_related("user"))
        by_user = {}
        for app in due:
            by_user.setdefault(app.user, []).append(app)

        sent = 0
        for user, apps in by_user.items():
            if not user.email:
                continue
            lines = [f"- {a.role} at {a.company} (follow-up was due {a.follow_up_date})" for a in apps]
            body = "Follow-ups due:\n\n" + "\n".join(lines) + f"\n\n{settings.SITE_URL}/applications/"
            send_mail("HireTrack: follow-ups due", body, settings.DEFAULT_FROM_EMAIL, [user.email])
            for a in apps:
                a.reminder_sent_on = today
                a.save(update_fields=["reminder_sent_on"])
            sent += 1
        self.stdout.write(self.style.SUCCESS(f"Reminder emails sent: {sent}"))

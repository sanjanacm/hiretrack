from django.core.management.base import BaseCommand

from tracker.models import Skill
from tracker.skills_data import SKILLS


class Command(BaseCommand):
    help = "Load/update the starter skills dictionary (safe to re-run)."

    def handle(self, *args, **options):
        created = updated = 0
        for name, category, aliases in SKILLS:
            obj, was_created = Skill.objects.update_or_create(
                name=name, defaults={"category": category, "aliases": ", ".join(aliases)}
            )
            created += was_created
            updated += not was_created
        self.stdout.write(self.style.SUCCESS(f"Skills: {created} created, {updated} already present/updated."))

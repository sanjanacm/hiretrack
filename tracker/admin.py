from django.contrib import admin

from .models import JobApplication, MatchResult, Resume, Skill, StatusHistory


@admin.register(Skill)
class SkillAdmin(admin.ModelAdmin):
    list_display = ("name", "category", "aliases")
    search_fields = ("name", "aliases")
    list_filter = ("category",)


@admin.register(JobApplication)
class JobApplicationAdmin(admin.ModelAdmin):
    list_display = ("company", "role", "user", "status", "applied_date", "follow_up_date")
    list_filter = ("status",)
    search_fields = ("company", "role", "user__username")


@admin.register(Resume)
class ResumeAdmin(admin.ModelAdmin):
    list_display = ("title", "user", "uploaded_at")
    search_fields = ("title", "user__username")


admin.site.register(StatusHistory)
admin.site.register(MatchResult)

from django.contrib import messages
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin, UserPassesTestMixin
from django.core.paginator import Paginator
from django.db.models import Count, Q
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse_lazy
from django.utils import timezone
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from .forms import ApplicationForm, ResumeForm, SignUpForm, StatusForm
from .models import JobApplication, MatchResult, Resume
from .scoring import score_match


def landing(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    return render(request, "tracker/landing.html")


def signup(request):
    if request.user.is_authenticated:
        return redirect("dashboard")
    if request.method == "POST":
        form = SignUpForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            messages.success(request, "Welcome to HireTrack! Add your first application to get started.")
            return redirect("dashboard")
    else:
        form = SignUpForm()
    return render(request, "registration/signup.html", {"form": form})


class OwnedQuerysetMixin(LoginRequiredMixin, UserPassesTestMixin):
    """Restricts a view's object(s) to the logged-in user."""

    def get_queryset(self):
        return super().get_queryset().filter(user=self.request.user)

    def test_func(self):
        obj = getattr(self, "object", None)
        return obj is None or obj.user_id == self.request.user.id

    def handle_no_permission(self):
        if self.request.user.is_authenticated:
            return HttpResponseForbidden("You don't have access to this item.")
        return super().handle_no_permission()


# --------------------------------------------------------------------------
# Dashboard
# --------------------------------------------------------------------------
@login_required
def dashboard(request):
    apps = JobApplication.objects.filter(user=request.user)
    counts_qs = apps.values("status").annotate(n=Count("id"))
    counts = {row["status"]: row["n"] for row in counts_qs}
    status_order = JobApplication.Status.choices
    total = apps.count()

    today = timezone.localdate()
    due_soon = apps.filter(
        follow_up_date__isnull=False,
        follow_up_date__lte=today + timezone.timedelta(days=3),
        status__in=JobApplication.ACTIVE_STATUSES,
    ).order_by("follow_up_date")[:6]

    recent = apps.order_by("-updated_at")[:6]
    latest_resume = Resume.objects.filter(user=request.user).order_by("-uploaded_at").first()

    applied_or_further = apps.exclude(status=JobApplication.Status.SAVED).count()
    interview_or_further = apps.filter(
        status__in=[JobApplication.Status.INTERVIEW, JobApplication.Status.OFFER]
    ).count()
    offers = counts.get(JobApplication.Status.OFFER, 0)

    context = {
        "total": total,
        "status_order": status_order,
        "counts": counts,
        "due_soon": due_soon,
        "recent": recent,
        "latest_resume": latest_resume,
        "funnel": [
            ("Applications", total),
            ("Applied+", applied_or_further),
            ("Interview+", interview_or_further),
            ("Offers", offers),
        ],
    }
    return render(request, "tracker/dashboard.html", context)


# --------------------------------------------------------------------------
# Applications
# --------------------------------------------------------------------------
class ApplicationListView(OwnedQuerysetMixin, ListView):
    model = JobApplication
    template_name = "tracker/application_list.html"
    context_object_name = "applications"
    paginate_by = 10

    def get_queryset(self):
        qs = super().get_queryset()
        q = self.request.GET.get("q", "").strip()
        status = self.request.GET.get("status", "")
        sort = self.request.GET.get("sort", "-updated_at")
        if q:
            qs = qs.filter(Q(company__icontains=q) | Q(role__icontains=q) | Q(location__icontains=q))
        if status:
            qs = qs.filter(status=status)
        allowed_sorts = {"-updated_at", "updated_at", "company", "-company", "status", "-applied_date", "applied_date"}
        if sort in allowed_sorts:
            qs = qs.order_by(sort)
        return qs

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["status_choices"] = JobApplication.Status.choices
        ctx["q"] = self.request.GET.get("q", "")
        ctx["status"] = self.request.GET.get("status", "")
        ctx["sort"] = self.request.GET.get("sort", "-updated_at")
        base = self.request.GET.copy()
        base.pop("page", None)
        ctx["querystring"] = base.urlencode()
        return ctx


class ApplicationDetailView(OwnedQuerysetMixin, DetailView):
    model = JobApplication
    template_name = "tracker/application_detail.html"
    context_object_name = "application"

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["resumes"] = Resume.objects.filter(user=self.request.user)
        ctx["matches"] = self.object.matches.select_related("resume")
        ctx["status_form"] = StatusForm(initial={"status": self.object.status})
        return ctx


class ApplicationCreateView(LoginRequiredMixin, CreateView):
    model = JobApplication
    form_class = ApplicationForm
    template_name = "tracker/application_form.html"

    def form_valid(self, form):
        form.instance.user = self.request.user
        messages.success(self.request, "Application added.")
        return super().form_valid(form)


class ApplicationUpdateView(OwnedQuerysetMixin, UpdateView):
    model = JobApplication
    form_class = ApplicationForm
    template_name = "tracker/application_form.html"

    def form_valid(self, form):
        messages.success(self.request, "Application updated.")
        return super().form_valid(form)


class ApplicationDeleteView(OwnedQuerysetMixin, DeleteView):
    model = JobApplication
    template_name = "tracker/application_confirm_delete.html"
    success_url = reverse_lazy("application_list")

    def form_valid(self, form):
        messages.success(self.request, "Application deleted.")
        return super().form_valid(form)


@login_required
def update_status(request, pk):
    application = get_object_or_404(JobApplication, pk=pk, user=request.user)
    if request.method == "POST":
        form = StatusForm(request.POST)
        if form.is_valid():
            application.status = form.cleaned_data["status"]
            application.save()
            messages.success(request, f"Status updated to {application.get_status_display()}.")
    return redirect("application_detail", pk=pk)


# --------------------------------------------------------------------------
# Resumes
# --------------------------------------------------------------------------
@login_required
def resume_list(request):
    resumes = Resume.objects.filter(user=request.user)
    if request.method == "POST":
        form = ResumeForm(request.POST, request.FILES)
        if form.is_valid():
            from django.conf import settings as dj_settings
            resume = Resume(
                user=request.user,
                title=form.cleaned_data["title"],
                extracted_text=form.cleaned_data["text"],
            )
            if dj_settings.STORE_RESUME_FILES and form.cleaned_data.get("file"):
                resume.file = form.cleaned_data["file"]
            resume.save()
            messages.success(request, "Resume saved.")
            return redirect("resume_list")
    else:
        form = ResumeForm()
    return render(request, "tracker/resume_list.html", {"resumes": resumes, "form": form})


class ResumeDetailView(OwnedQuerysetMixin, DetailView):
    model = Resume
    template_name = "tracker/resume_detail.html"
    context_object_name = "resume"


class ResumeDeleteView(OwnedQuerysetMixin, DeleteView):
    model = Resume
    template_name = "tracker/resume_confirm_delete.html"
    success_url = reverse_lazy("resume_list")

    def form_valid(self, form):
        messages.success(self.request, "Resume deleted.")
        return super().form_valid(form)


# --------------------------------------------------------------------------
# Matching
# --------------------------------------------------------------------------
@login_required
def run_match(request, pk):
    application = get_object_or_404(JobApplication, pk=pk, user=request.user)
    resumes = Resume.objects.filter(user=request.user)
    if not resumes.exists():
        messages.warning(request, "Upload a resume first.")
        return redirect("resume_list")
    if not application.jd_text.strip():
        messages.warning(request, "Add the job description text to this application first.")
        return redirect("application_detail", pk=pk)

    resume_id = request.POST.get("resume_id") or request.GET.get("resume_id")
    resume = get_object_or_404(Resume, pk=resume_id, user=request.user) if resume_id else resumes.first()

    result = score_match(resume.extracted_text, application.jd_text)
    match = MatchResult.objects.create(application=application, resume=resume, **result)
    return redirect("match_report", pk=match.pk)


class MatchReportView(LoginRequiredMixin, UserPassesTestMixin, DetailView):
    model = MatchResult
    template_name = "tracker/match_report.html"
    context_object_name = "match"

    def test_func(self):
        match = self.get_object()
        return match.application.user_id == self.request.user.id

    def handle_no_permission(self):
        return HttpResponseForbidden("You don't have access to this item.")

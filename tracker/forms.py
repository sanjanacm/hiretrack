from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from .models import JobApplication
from .resume_parser import extract_pdf_text

User = get_user_model()


class BootstrapMixin:
    """Adds Bootstrap 5 classes to every widget."""

    def _style(self):
        for field in self.fields.values():
            w = field.widget
            if isinstance(w, forms.CheckboxInput):
                w.attrs["class"] = "form-check-input"
            elif isinstance(w, (forms.Select, forms.SelectMultiple)):
                w.attrs["class"] = "form-select"
            elif isinstance(w, forms.ClearableFileInput):
                w.attrs["class"] = "form-control"
            else:
                w.attrs["class"] = "form-control"


class SignUpForm(BootstrapMixin, UserCreationForm):
    email = forms.EmailField(required=True, help_text="Used for password reset and follow-up reminders.")

    class Meta(UserCreationForm.Meta):
        model = User
        fields = ("username", "email")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("An account with this email already exists.")
        return email


class ApplicationForm(BootstrapMixin, forms.ModelForm):
    class Meta:
        model = JobApplication
        fields = ["company", "role", "location", "job_url", "status", "applied_date",
                  "follow_up_date", "jd_text", "notes"]
        widgets = {
            "applied_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "follow_up_date": forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"),
            "jd_text": forms.Textarea(attrs={"rows": 9, "placeholder": "Paste the full job description here"}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()


class ResumeForm(BootstrapMixin, forms.Form):
    title = forms.CharField(max_length=120, help_text="e.g. 'Python Developer v2'")
    file = forms.FileField(required=False, label="PDF file")
    pasted_text = forms.CharField(
        required=False, label="...or paste resume text",
        widget=forms.Textarea(attrs={"rows": 10}),
        help_text="If you paste text, it is used instead of the text read from the PDF.",
    )

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._style()
        self.fields["file"].widget.attrs["accept"] = "application/pdf"

    def clean(self):
        data = super().clean()
        upload, pasted = data.get("file"), (data.get("pasted_text") or "").strip()
        if not upload and not pasted:
            raise forms.ValidationError("Upload a PDF or paste your resume text.")
        text = pasted
        if upload:
            try:
                pdf_text = extract_pdf_text(upload)
            except forms.ValidationError as exc:
                if not pasted:
                    raise
                pdf_text = ""  # pasted text is a valid fallback
            text = pasted or pdf_text
        if len(text) < 50:
            raise forms.ValidationError("The resume text is too short to score.")
        data["text"] = text
        return data


class StatusForm(forms.Form):
    status = forms.ChoiceField(choices=JobApplication.Status.choices)

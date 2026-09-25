"""Read text out of an uploaded resume PDF."""
from django.conf import settings
from django.core.exceptions import ValidationError

MAX_PAGES = 10
MIN_TEXT_CHARS = 50


def extract_pdf_text(uploaded_file):
    """Return the text of a PDF upload or raise ValidationError with a friendly message."""
    name = (uploaded_file.name or "").lower()
    if not name.endswith(".pdf"):
        raise ValidationError("Only PDF files are supported. You can also paste your resume text instead.")
    if uploaded_file.size > settings.MAX_RESUME_UPLOAD_MB * 1024 * 1024:
        raise ValidationError(f"File is too large (max {settings.MAX_RESUME_UPLOAD_MB} MB).")

    head = uploaded_file.read(5)
    uploaded_file.seek(0)
    if head != b"%PDF-":
        raise ValidationError("This file does not look like a valid PDF. Try another file or paste the text.")

    import pdfplumber

    try:
        with pdfplumber.open(uploaded_file) as pdf:
            pages = pdf.pages[:MAX_PAGES]
            text = "\n".join((page.extract_text() or "") for page in pages).strip()
    except Exception:
        raise ValidationError("Could not read this PDF. Please paste your resume text instead.")
    finally:
        uploaded_file.seek(0)

    if len(text) < MIN_TEXT_CHARS:
        raise ValidationError(
            "No readable text was found (the PDF may be a scanned image). Please paste your resume text instead."
        )
    return text

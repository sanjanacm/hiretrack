# HireTrack — Job Application Tracker with Resume-Match Scorer

A Django web app for tracking job applications and scoring how well a resume matches
a job description — with an **explainable** score that shows exactly which skills
matched and which are missing, not just a bare percentage.

Built as a portfolio project by **Sanjana C M**.

## Why this project

Job seekers apply to dozens of roles and quickly lose track of where they applied and
how well their resume actually fits each one. HireTrack solves both problems: one
dashboard for every application, and a scorer that explains itself so you know exactly
what to fix before you hit "Apply".

## Features

- Signup / login, with each user's data kept private to their account
- Full CRUD for job applications: company, role, JD text, link, status, notes, follow-up date
- Status pipeline (Saved → Applied → Interview → Offer / Rejected) with a timestamped history
- Resume upload (PDF, parsed with `pdfplumber`) or paste-as-text fallback
- Explainable match score: skill coverage + TF-IDF text similarity, with matched skills,
  missing skills, and extra JD keywords worth adding
- Dashboard: counts by status, a funnel, and follow-ups due in the next 3 days
- Search, filter, and sort on the applications list
- Admin-editable skills dictionary (166 starter skills with aliases) — add more from
  `/admin/` without touching code
- Dockerfile + `render.yaml` for one-click cloud deployment

## How the score is calculated

```
overall_score = 0.6 * skill_coverage + 0.4 * text_similarity
```

- **Skill coverage** — skills are extracted from both the JD and the resume using an
  admin-editable dictionary (`tracker/skills_data.py`, `Skill` model) with alias and
  word-boundary matching (`tracker/scoring.py`). Coverage = matched skills ÷ all JD skills found.
- **Text similarity** — TF-IDF vectors of the cleaned JD and resume text, compared with
  cosine similarity, then rescaled against a ceiling (`TFIDF_SIM_CEILING`, default 0.40)
  because raw cosine similarity between two documents is rarely close to 1. This is
  implemented from scratch in `tracker/scoring.py` using only the standard library
  (`re`, `math`, `collections`) — deliberately **not** scikit-learn/scipy, so it can't be
  blocked by locked-down machines that refuse to load compiled binaries, and so it stays
  light on a free-tier host. See "Windows: 'Application Control policy has blocked this
  file'" below if you're curious why this matters in practice.
- If the JD contains no skills from the dictionary, the score falls back to text
  similarity alone (`skill_score` is `null` in that case).
- An optional sentence-embedding engine (`MATCH_ENGINE=embeddings`, needs
  `requirements-extra.txt`) can be swapped in and compared against the TF-IDF baseline.

**Honest limitation:** this is a heuristic, not a trained model, and it isn't a stand-in
for an ATS. The weights (0.6 / 0.4) and the TF-IDF ceiling are starting points — validate
them against your own set of real JDs and tune from there (see "Validating the scorer" below).

## Tech stack

Python, Django, SQLite (dev) / PostgreSQL or MySQL (prod), pure-Python TF-IDF + cosine
similarity (no scikit-learn/scipy — see below), pdfplumber, Bootstrap 5, Gunicorn,
WhiteNoise, Docker.

## Project structure

```
hiretrack/
├── config/              # Django project settings, urls, wsgi/asgi
├── tracker/
│   ├── models.py        # Skill, JobApplication, StatusHistory, Resume, MatchResult
│   ├── scoring.py        # skill extraction + TF-IDF/embedding scoring
│   ├── resume_parser.py  # PDF -> text
│   ├── forms.py, views.py, urls.py, admin.py
│   ├── skills_data.py    # starter skills dictionary (166 skills + aliases)
│   ├── management/commands/seed_skills.py
│   ├── management/commands/send_followup_reminders.py
│   ├── templates/
│   └── tests.py          # 12 tests: scoring, auth/access, match flow
├── sample_data/           # a sample JD + sample resume PDF to try the app with
├── Dockerfile, docker-compose.yml, Procfile, render.yaml
└── requirements.txt, requirements-extra.txt
```

## Run it locally

```bash
python -m venv venv
source venv/bin/activate        # Windows: venv\Scripts\activate
pip install -r requirements.txt

cp .env.example .env            # defaults are fine for local dev (DEBUG=True, SQLite)

python manage.py migrate
python manage.py seed_skills    # loads the starter skills dictionary
python manage.py createsuperuser  # optional, for /admin/
python manage.py runserver
```

Open http://127.0.0.1:8000, sign up, then try `sample_data/sample_jd.txt` and
`sample_data/sample_resume.pdf` to see a real match report.

Run the tests: `python manage.py test`

## Run it with Docker

```bash
docker compose up --build
```
Serves the app at http://localhost:8000 using SQLite — good for a local demo. For
deployment, point `DATABASE_URL` at a managed Postgres/MySQL instance instead (see below).

## Deploying (Render, free tier)

1. Push this repo to GitHub.
2. In Render: **New → Blueprint**, pick the repo. `render.yaml` provisions a free
   Postgres database and a web service, generates `DJANGO_SECRET_KEY`, and runs
   migrations + `seed_skills` automatically on every deploy.
3. Once it's live, open the URL Render gives you (e.g. `https://hiretrack.onrender.com`)
   and add it to `DJANGO_ALLOWED_HOSTS` / `CSRF_TRUSTED_ORIGINS` if you use a custom domain.
4. Free-tier notes: the service sleeps when idle (first request after a while is slow —
   worth a line in your demo), and the filesystem is not persistent. That's why
   `STORE_RESUME_FILES=False` by default: only the **extracted resume text** is kept in
   the database, not the uploaded PDF file. Set it to `True` only if you attach
   persistent disk or S3-style storage.

Railway and PythonAnywhere work too — same environment variables, no `render.yaml` needed.

## Validating the scorer

Before presenting this project, run 10–15 real job descriptions from listings you've
actually seen through the matcher against your resume, and sanity-check the results:
- Do the "matched skills" actually appear in both documents?
- Do the "missing skills" look like real gaps rather than false negatives (e.g. a skill
  written differently than expected — add it as an alias via `/admin/`)?
- Does the ranking make sense — a resume tailored to a JD should score visibly higher
  than an unrelated one?

Note what you found (and any tuning you did to `SKILL_WEIGHT` / `TFIDF_SIM_CEILING`) in
this README before showing the project — being able to say "I validated this against
real data and here's what I found" is worth more in an interview than the score itself.

## Windows: "Application Control policy has blocked this file"

Some managed Windows machines (corporate or college images) run a policy (WDAC/AppLocker)
that refuses to load certain compiled `.dll`/`.pyd` files, usually ones installed to a
user-writable folder such as `AppData\Roaming`. Two things that commonly trip it:

1. **`pip.exe` itself gets blocked.** Fix: run `python -m pip install ...` instead of
   `pip install ...` — this runs pip through `python.exe`, which is usually allowed even
   when `pip.exe` on its own is not.
2. **A compiled dependency's DLL gets blocked on import**, e.g.
   `ImportError: DLL load failed while importing _hausdorff: ... Application Control
   policy has blocked this file.` This is why the default scorer here has no
   scikit-learn/scipy dependency — that specific error was scipy's compiled extensions
   getting blocked, and removing the dependency removes the problem entirely rather than
   working around it.
3. **PDF upload could hit the same issue** — `pdfplumber` pulls in `Pillow` and
   `pypdfium2`, which are also compiled packages. If uploading a PDF resume fails with a
   similar `Application Control` / `DLL load failed` error, use the **paste-text** field
   on the resume form instead — it's a first-class option, not a degraded fallback, and
   the scorer works identically either way.
4. If the block persists, try moving the project folder out of `Downloads` (some policies
   specifically restrict execution from `Downloads`/`Temp`) — e.g. to
   `C:\Users\<you>\Projects\HireTrack`.

## Known limitations / roadmap

- TF-IDF + keyword matching, not a trained ML model — explainable but not exhaustive.
- PDF parsing struggles with scanned/image-only resumes; use the paste-text fallback.
- No CSV export, email reminders are implemented but need SMTP credentials to actually send
  (`send_followup_reminders` management command — wire up a daily cron job to use it).
- Multiple resume versions compared side by side is a natural next step.

## License

MIT — free to reuse for your own portfolio.

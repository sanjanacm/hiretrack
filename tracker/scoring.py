"""Resume-vs-JD match scoring.

Overall score (0-100) = SKILL_WEIGHT * skill coverage + TEXT_WEIGHT * text similarity

* Skill coverage  : matched JD skills / all JD skills found (skills dictionary lookup).
* Text similarity : TF-IDF cosine similarity (default) or sentence embeddings (optional),
                    rescaled with a ceiling because raw cosine values are usually small.

The default TF-IDF engine below is implemented with only the standard library (re, math,
collections) rather than scikit-learn/scipy. This is a deliberate choice, not a missing
feature: scikit-learn/scipy ship compiled binaries that some locked-down Windows machines
(corporate/college images with an Application Control / WDAC policy) refuse to load, and
the same binaries add real memory weight on a free-tier host. A from-scratch TF-IDF is
also an easy thing to explain line-by-line in an interview. See embedding_similarity()
below for an optional, heavier engine if you want to compare results.
"""
import math
import re
from collections import Counter
from functools import lru_cache

from django.conf import settings
from django.db.models import Count, Max

from .models import Skill
from .skills_data import AMBIGUOUS_NAMES

# --------------------------------------------------------------------------
# Text cleaning
# --------------------------------------------------------------------------
_DASHES = dict.fromkeys(map(ord, "\u2010\u2011\u2012\u2013\u2014\u2015"), "-")
_BULLETS = dict.fromkeys(map(ord, "\u2022\u25cf\u25aa\u25e6\u2023\u00b7\uf0b7"), " ")


def clean_text(text):
    """Lowercase, unify dashes/bullets, collapse whitespace."""
    text = (text or "").translate(_DASHES).translate(_BULLETS).lower()
    return re.sub(r"\s+", " ", text).strip()


# --------------------------------------------------------------------------
# Skill extraction
# --------------------------------------------------------------------------
def _term_regex(term):
    """Regex for one skill term: word-boundary aware, tolerant to space/hyphen variants."""
    parts = [re.escape(p) for p in re.split(r"[\s\-]+", term.strip().lower()) if p]
    body = r"[\s\-]+".join(parts)
    return rf"(?<![a-z0-9.]){body}(?![a-z0-9])"


class RegexSkillMatcher:
    def __init__(self, skills):
        self._compiled = []
        for name, terms in skills:
            regex = "|".join(_term_regex(t) for t in terms)
            if regex:
                self._compiled.append((name, re.compile(regex)))

    def extract(self, text):
        text = clean_text(text)
        return {name for name, rx in self._compiled if rx.search(text)}


class SpacySkillMatcher:
    """Optional: spaCy PhraseMatcher (pip install -r requirements-extra.txt)."""

    def __init__(self, skills):
        import spacy
        from spacy.matcher import PhraseMatcher

        self.nlp = spacy.blank("en")
        self.matcher = PhraseMatcher(self.nlp.vocab, attr="LOWER")
        for name, terms in skills:
            docs = [self.nlp.make_doc(t) for t in terms]
            if docs:
                self.matcher.add(name, docs)

    def extract(self, text):
        doc = self.nlp.make_doc(clean_text(text))
        return {self.nlp.vocab.strings[m_id] for m_id, _, _ in self.matcher(doc)}


def _skill_terms():
    skills = []
    for s in Skill.objects.all():
        terms = list(s.alias_list())
        if s.name.lower() not in AMBIGUOUS_NAMES:
            terms.append(s.name)
        skills.append((s.name, terms))
    return skills


@lru_cache(maxsize=4)
def _build_matcher(kind, version):
    skills = _skill_terms()
    if kind == "spacy":
        try:
            return SpacySkillMatcher(skills)
        except ImportError:
            pass
    return RegexSkillMatcher(skills)


def get_matcher():
    """Matcher is rebuilt automatically whenever the skills table changes."""
    agg = Skill.objects.aggregate(n=Count("id"), latest=Max("updated_at"))
    return _build_matcher(getattr(settings, "SKILL_MATCHER", "regex"), (agg["n"], str(agg["latest"])))


def extract_skills(text):
    return sorted(get_matcher().extract(text))


# --------------------------------------------------------------------------
# Text similarity — pure-Python TF-IDF + cosine similarity (no scikit-learn/scipy)
# --------------------------------------------------------------------------
_WORD_RE = re.compile(r"[a-z][a-z0-9+#]+")

# A standard English stop-word list (same role as sklearn's ENGLISH_STOP_WORDS).
STOPWORDS = frozenset("""
a about above after again against all am an and any are aren't as at be because been before
being below between both but by can can't cannot could couldn't did didn't do does doesn't
doing don't down during each few for from further had hadn't has hasn't have haven't having
he he'd he'll he's her here here's hers herself him himself his how how's i i'd i'll i'm i've
if in into is isn't it it's its itself let's me more most mustn't my myself no nor not of off
on once only or other ought our ours ourselves out over own same shan't she she'd she'll she's
should shouldn't so some such than that that's the their theirs them themselves then there
there's these they they'd they'll they're they've this those through to too under until up
very was wasn't we we'd we'll we're we've were weren't what what's when when's where where's
which while who who's whom why why's will with won't would wouldn't you you'd you'll you're
you've your yours yourself yourselves
""".split())


def _terms(text):
    """Unigrams + adjacent-word bigrams, stop words removed — the TF-IDF "document"."""
    tokens = [t for t in _WORD_RE.findall(clean_text(text)) if t not in STOPWORDS]
    bigrams = [f"{a}_{b}" for a, b in zip(tokens, tokens[1:])]
    return tokens + bigrams


def _tfidf_vector(counts, other_counts):
    """TF-IDF over just these two documents: sublinear tf * smoothed idf (sklearn defaults)."""
    vocab = set(counts) | set(other_counts)
    vec = {}
    for term in vocab:
        tf = counts.get(term, 0)
        if tf == 0:
            continue
        df = (term in counts) + (term in other_counts)
        idf = math.log(3 / (1 + df)) + 1  # smooth_idf: N=2 docs -> (1+N)/(1+df)
        vec[term] = (1 + math.log(tf)) * idf  # sublinear_tf
    return vec


def _cosine(vec_a, vec_b):
    dot = sum(w * vec_b.get(t, 0.0) for t, w in vec_a.items())
    norm_a = math.sqrt(sum(w * w for w in vec_a.values()))
    norm_b = math.sqrt(sum(w * w for w in vec_b.values()))
    if norm_a == 0 or norm_b == 0:
        return 0.0
    return dot / (norm_a * norm_b)


def tfidf_similarity(resume_text, jd_text):
    a_terms, b_terms = _terms(resume_text), _terms(jd_text)
    if not a_terms or not b_terms:
        return 0.0
    a_counts, b_counts = Counter(a_terms), Counter(b_terms)
    vec_a = _tfidf_vector(a_counts, b_counts)
    vec_b = _tfidf_vector(b_counts, a_counts)
    return _cosine(vec_a, vec_b)


_model = None


def _chunks(text, size=150):
    words = clean_text(text).split()
    return [" ".join(words[i:i + size]) for i in range(0, len(words), size)] or [""]


def embedding_similarity(resume_text, jd_text):
    """Optional engine. Raises ImportError if sentence-transformers is not installed."""
    global _model
    import numpy as np
    from sentence_transformers import SentenceTransformer

    if _model is None:
        _model = SentenceTransformer("all-MiniLM-L6-v2")

    def doc_vector(text):
        vecs = _model.encode(_chunks(text), normalize_embeddings=True)
        v = np.mean(vecs, axis=0)
        return v / (np.linalg.norm(v) or 1.0)

    return float(np.dot(doc_vector(resume_text), doc_vector(jd_text)))


# --------------------------------------------------------------------------
# Missing keywords (non-skill terms that appear in the JD but not in the resume)
# --------------------------------------------------------------------------
BOILERPLATE = {
    "experience", "experienced", "work", "working", "works", "team", "teams", "ability", "able", "strong",
    "skills", "skill", "knowledge", "understanding", "required", "requirements", "requirement", "preferred",
    "responsibilities", "responsibility", "role", "roles", "job", "candidate", "candidates", "company",
    "years", "year", "minimum", "good", "excellent", "including", "related", "etc", "plus", "will", "must",
    "should", "using", "use", "used", "ensure", "support", "business", "looking", "join", "opportunity",
    "position", "seeking", "qualifications", "qualification", "degree", "bachelor", "bachelors", "master",
    "masters", "equivalent", "field", "across", "within", "new", "like", "well", "least", "day", "days",
    "high", "based", "help", "make", "need", "part", "key", "range", "various", "multiple", "similar",
    "environment", "opportunities", "benefits", "salary", "apply", "application", "location", "time",
    "please", "naukri", "check", "update", "updates", "search", "number", "call", "yet", "active", "google",
    "click", "login", "register", "email", "mobile", "phone", "share", "save", "posted", "openings",
    "applicants", "view", "jobs", "recruiter", "contact", "website", "portal", "indeed", "linkedin",
    "foundit", "monster", "glassdoor", "send", "download", "profile", "alert", "alerts", "notifications",
}
_WORD = re.compile(r"[a-z][a-z0-9+#]{2,}")


TECH_TERMS = [
    "agile", "scrum", "sdlc", "debugging", "unit testing", "manual testing", "automation testing", "test cases",
    "regression testing", "integration testing", "api", "rest api", "restful", "backend", "frontend", "full stack",
    "client side", "server side", "microservices", "database", "data structures", "algorithms", "oop",
    "object oriented", "design patterns", "version control", "ci cd", "deployment", "cloud", "devops",
    "problem solving", "code review", "code reviews", "documentation", "performance optimization", "scalable",
    "responsive design", "web development", "web applications", "software development", "software design",
    "requirements analysis", "troubleshooting", "bug fixing", "data analysis", "machine learning", "networking",
    "operating systems", "security", "authentication", "orm", "mvc", "multithreading", "caching", "queries",
    "stored procedures", "normalization", "data modeling", "etl", "data pipelines", "visualization", "analytics",
    "communication", "teamwork", "collaboration", "analytical", "ownership", "mentoring",
]
_TECH_RES = [(t, re.compile(r"\b" + re.escape(t).replace(r"\ ", r"\s+") + r"\b")) for t in TECH_TERMS]


def missing_keywords(resume_text, jd_text, missing_skills, limit=12):
    resume = re.sub(r"[^a-z0-9+#]+", " ", clean_text(resume_text).lower())
    jd = re.sub(r"[^a-z0-9+#]+", " ", clean_text(jd_text).lower())
    skip = set()
    for skill in Skill.objects.filter(name__in=missing_skills):
        for term in [skill.name, *skill.alias_list()]:
            skip.add(re.sub(r"[^a-z0-9+#]+", " ", term.lower()).strip())
    found = []
    for term, rx in _TECH_RES:
        if term in skip or rx.search(resume):
            continue
        hits = len(rx.findall(jd))
        if hits:
            found.append((hits, term))
    found.sort(key=lambda x: -x[0])
    return [t.replace(" ", "-") if t in ("client side", "server side") else t for _, t in found[:limit]]


# --------------------------------------------------------------------------
# Public API
# --------------------------------------------------------------------------
def score_match(resume_text, jd_text):
    """Return a dict with score, skill_score, text_score, matched/missing skills, keywords, engine."""
    matcher = get_matcher()
    jd_skills = matcher.extract(jd_text)
    resume_skills = matcher.extract(resume_text)
    matched = sorted(jd_skills & resume_skills)
    missing = sorted(jd_skills - resume_skills)
    skill_score = round(100 * len(matched) / len(jd_skills), 1) if jd_skills else None

    engine, ceiling = "tfidf", settings.TFIDF_SIM_CEILING
    sim = None
    if settings.MATCH_ENGINE == "embeddings":
        try:
            sim = embedding_similarity(resume_text, jd_text)
            engine, ceiling = "embeddings", settings.EMBEDDING_SIM_CEILING
        except Exception:  # not installed, model download failed, out of memory ...
            engine = "tfidf-fallback"
    if sim is None:
        sim = tfidf_similarity(resume_text, jd_text)
    text_score = round(min(max(sim, 0.0) / ceiling, 1.0) * 100, 1)

    if skill_score is None:  # JD mentions no known skills, so rely on text similarity only
        overall = text_score
    else:
        overall = settings.SKILL_WEIGHT * skill_score + settings.TEXT_WEIGHT * text_score

    return {
        "score": round(overall, 1),
        "skill_score": skill_score,
        "text_score": text_score,
        "matched_skills": matched,
        "missing_skills": missing,
        "keywords": missing_keywords(resume_text, jd_text, missing),
        "engine": engine,
    }

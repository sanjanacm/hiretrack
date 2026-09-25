FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=config.settings

WORKDIR /app

# System deps: build tools for psycopg/mysqlclient if you switch DB drivers, plus PDF/OCR libs
RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential libpq-dev curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

RUN mkdir -p /app/staticfiles /app/media
# DJANGO_DEBUG defaults to False in the image; pass a real DJANGO_SECRET_KEY at runtime.
ENV DJANGO_DEBUG=False
RUN DJANGO_SECRET_KEY=build-time-only python manage.py collectstatic --noinput

EXPOSE 8000
CMD ["sh", "-c", "python manage.py migrate --noinput && python manage.py seed_skills && gunicorn config.wsgi:application --bind 0.0.0.0:${PORT:-8000} --workers 2"]

release: python manage.py migrate --noinput && python manage.py seed_skills
web: gunicorn config.wsgi:application --bind 0.0.0.0:$PORT --workers 2

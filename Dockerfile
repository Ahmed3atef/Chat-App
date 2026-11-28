FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    DJANGO_SETTINGS_MODULE=mainProject.settings.pro

WORKDIR /app

# redis-server runs inside this container next to the app (see entrypoint.sh):
# Koyeb's free plan has a single instance, and free hosted Redis services
# delete idle databases. libpq for psycopg2.
RUN apt-get update && apt-get install -y --no-install-recommends \
    libpq5 \
    redis-server \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/
RUN pip install --no-cache-dir -r requirements.txt

COPY . /app/

# Static files are collected at build time, not on every (cold) start.
RUN SECRET_KEY=build-only-not-secret python manage.py collectstatic --noinput \
    && chmod +x /app/entrypoint.sh

EXPOSE 8000

# Starts Redis, runs migrations (waiting for the database), then daphne.
CMD ["/app/entrypoint.sh"]

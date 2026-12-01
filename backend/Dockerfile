# Runtime and development share the same supported Python release.
FROM python:3.14.10-slim-bookworm AS base
ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    DJANGO_SETTINGS_MODULE=config.settings.production
WORKDIR /app
RUN groupadd --system app && useradd --system --gid app --create-home app \
    && install -d -m 0750 -o app -g app /run/private-parser
RUN apt-get update && apt-get upgrade -y && apt-get install -y --no-install-recommends ffmpeg \
    && rm -rf /var/lib/apt/lists/*
COPY requirements/ /app/requirements/
RUN pip install --no-cache-dir -r requirements/base.txt
COPY --chown=app:app backend/ /app/backend/
WORKDIR /app/backend

FROM base AS development
ENV DJANGO_SETTINGS_MODULE=config.settings.development
USER root
RUN pip install --no-cache-dir -r /app/requirements/dev.txt
USER app
EXPOSE 8000
CMD ["python", "manage.py", "runserver", "0.0.0.0:8000"]

FROM base AS production
RUN DJANGO_SECRET_KEY=build-only-static-files-0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ \
    DJANGO_ALLOWED_HOSTS=build.example.test DATABASE_URL=postgresql://build@localhost/build \
    REDIS_URL=rediss://localhost/0 CELERY_BROKER_URL=rediss://localhost/1 \
    CELERY_RESULT_BACKEND=rediss://localhost/2 AUTH_PUBLIC_BASE_URL=https://build.example.test \
    EMAIL_HOST=localhost DEFAULT_FROM_EMAIL=build@example.test PRIVATE_S3_BUCKET=build-static \
    ERASURE_JOURNAL_BUCKET=build-journal \
    python manage.py collectstatic --noinput
USER app
EXPOSE 8000
CMD ["python", "config/run_gunicorn.py"]


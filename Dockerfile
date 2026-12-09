# Production image. Configure with environment variables (see .env.example):
#   docker build -t ctms .
#   docker run -p 8000:8000 --env-file .env ctms
# or use docker-compose.yml (app + PostgreSQL).
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 \
    APP_CONFIG=production FLASK_APP=wsgi.py PORT=8000 WEB_CONCURRENCY=3
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --create-home ctms && chown -R ctms /app
USER ctms

EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ.get(\"PORT\", \"8000\")}/healthz', timeout=4)" || exit 1

# Apply database migrations, then start Gunicorn. PORT and WEB_CONCURRENCY
# can be set by the hosting platform.
CMD ["sh", "-c", "flask upgrade-db && exec gunicorn --bind 0.0.0.0:${PORT} --workers ${WEB_CONCURRENCY} --access-logfile - wsgi:app"]

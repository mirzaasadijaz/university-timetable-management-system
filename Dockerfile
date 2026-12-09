# Production image. Configure with environment variables (see .env.example):
#   docker build -t ctms .
#   docker run -p 8000:8000 -e SECRET_KEY=... -e DATABASE_URL=... ctms
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 APP_CONFIG=production
WORKDIR /app

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY . .
RUN useradd --create-home ctms && chown -R ctms /app
USER ctms

EXPOSE 8000
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "3", "wsgi:app"]

# ModelFlow gateway
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app
COPY requirements.txt .
RUN pip install -r requirements.txt

COPY . .

# Run as a non-root user
RUN useradd --create-home modelflow && chown -R modelflow /app
USER modelflow

EXPOSE 8000
# On every start: apply DB migrations, apply providers.yaml, then serve.
# Cloud hosts (Render) pass the port in $PORT.
CMD ["sh", "-c", "alembic upgrade head && python -m scripts.sync_config && python -m scripts.bootstrap_admin && uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000} --proxy-headers --forwarded-allow-ips='*'"]

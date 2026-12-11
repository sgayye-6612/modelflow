# SIMULATED AI provider - used to demonstrate outages, fallback and circuit breaking in the cloud demo
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /app
RUN pip install fastapi "uvicorn[standard]"
COPY server.py .
RUN useradd --create-home fake && chown -R fake /app
USER fake
EXPOSE 9000
CMD ["sh", "-c", "uvicorn server:app --host 0.0.0.0 --port ${PORT:-9000}"]

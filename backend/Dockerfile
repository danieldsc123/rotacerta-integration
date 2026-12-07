FROM python:3.12-slim-bookworm AS base
WORKDIR /app
ENV PYTHONUNBUFFERED=1
COPY requirements.txt .
COPY storage.py delivery_queue.sql .
RUN pip install --no-cache-dir -r requirements.txt

FROM base AS api
COPY api.py .
CMD ["uvicorn", "api:app", "--host", "0.0.0.0", "--port", "8000"]

FROM base AS collector
COPY requirements-collector.txt .
RUN pip install --no-cache-dir -r requirements-collector.txt \
    && apt-get update \
    && apt-get install -y --no-install-recommends libatomic1 \
    && playwright install --with-deps chromium \
    && rm -rf /var/lib/apt/lists/*
COPY collector.py portal.py .
CMD ["python", "collector.py"]

# Python 3.14 slim, pinned to the multi-arch image digest published 2026-11-27.
FROM node:22-alpine AS frontend-build

WORKDIR /webapp
COPY frontend-app/package.json frontend-app/package-lock.json ./
RUN npm ci
COPY frontend-app/index.html frontend-app/vite.config.js ./
COPY frontend-app/src/ ./src/
RUN npm run build

FROM python:3.14-slim@sha256:f57c4c23b985d95deea5bc5249e2f9c8a512b4cc9d5d3fd31900cbd2f5f0a604

WORKDIR /app

# Install system dependencies
RUN apt-get update && apt-get install -y --no-install-recommends \
    curl \
    iptables \
    util-linux \
    && rm -rf /var/lib/apt/lists/*

# Copy pyproject.toml and install Python packages
COPY pyproject.toml .
RUN pip install --no-cache-dir --upgrade pip && \
    pip install --no-cache-dir .

# Copy application source code, docs, scripts, and migrations
COPY src/ /app/src/
COPY docs/ /app/docs/
COPY migrations/ /app/migrations/
COPY scripts/ /app/scripts/
COPY frontend/ /app/frontend/
COPY --from=frontend-build /webapp/dist/ /app/frontend-app/dist/

# Run as an unprivileged user by default. Services that must programmatically
# install the SMTP egress guard (user-service, notification-service) override
# this in Compose because that entrypoint needs NET_ADMIN.
RUN useradd --create-home --uid 10001 forum \
    && mkdir -p /app/uploads \
    && chown -R forum:forum /app
USER forum

EXPOSE 8000 8001 8002 8003 8004 8005 8006

CMD ["uvicorn", "src.gateway.app:app", "--host", "0.0.0.0", "--port", "8000"]

FROM node:22-bookworm-slim AS frontend
WORKDIR /app/frontend
COPY frontend/package*.json ./
RUN npm ci
COPY frontend/ ./
RUN npm run build

FROM python:3.13-slim
COPY --from=ghcr.io/astral-sh/uv:0.13.10 /uv /bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-dev && useradd --create-home relay && mkdir /data && chown relay:relay /data
COPY relay/ relay/
COPY --from=frontend /app/frontend/dist frontend/dist
ENV RELAY_DATABASE_URL=sqlite:////data/relay.db RELAY_CREDENTIAL_KEY_FILE=/data/.relay-key
USER relay
EXPOSE 8000
CMD ["/app/.venv/bin/uvicorn", "relay.main:app", "--host", "0.0.0.0", "--port", "8000", "--no-access-log"]

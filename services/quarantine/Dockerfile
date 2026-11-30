# Obraz narzędzia kwarantanny (raporty i przenoszenie do przeglądu). Uruchamiany na żądanie.
# Build z korzenia repo:
#   docker build --platform linux/amd64 -f services/quarantine/Dockerfile .
# Brak sekretów w obrazie: PHOTO_DB_URL podaje compose/środowisko w chwili uruchomienia.

ARG UV_VERSION=0.13.10
ARG PYTHON_IMAGE=python:3.12-slim-bookworm

FROM ghcr.io/astral-sh/uv:${UV_VERSION} AS uv

# --- etap budowania: zależności z uv.lock (workspace) ---
FROM ${PYTHON_IMAGE} AS builder
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app

# uv czyta wszystkich członków workspace (zob. [tool.uv.workspace] w pyproject.toml), więc
# potrzebne są ich pliki pyproject.toml; kod instalujemy z pakietów quarantine, core i embeddings
# (quarantine zależy od photo-embeddings, czyli jego źródła muszą być w obrazie).
COPY pyproject.toml uv.lock ./
COPY packages/core ./packages/core
COPY services/scanner/pyproject.toml ./services/scanner/pyproject.toml
COPY services/embeddings ./services/embeddings
COPY services/classifier_vlm/pyproject.toml ./services/classifier_vlm/pyproject.toml
COPY services/quarantine ./services/quarantine

RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-dev --no-editable --package photo-quarantine

# --- etap uruchomieniowy: tylko venv i kod ---
FROM ${PYTHON_IMAGE} AS runtime
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1
WORKDIR /app
COPY --from=builder /app/.venv /app/.venv

ENTRYPOINT ["photo-quarantine"]
CMD ["report"]

# Obraz skanera zdjęć (services/scanner).
#
# Build WYŁĄCZNIE z korzenia repo (kontekst = `.`), bo skaner zależy od workspace
# (packages/core) i od wspólnego uv.lock:
#   docker build --platform linux/amd64 -f services/scanner/Dockerfile -t photo-pipeline-scanner:latest .
#
# Kontekst ogranicza services/scanner/Dockerfile.dockerignore (allowlista).

ARG PYTHON_IMAGE=python:3.12-slim
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.10

FROM ${UV_IMAGE} AS uv

# --- Etap 1: instalacja zależności (uv, bez grup dev, bez testów) -------------
FROM ${PYTHON_IMAGE} AS builder

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

COPY --from=uv /uv /usr/local/bin/uv

WORKDIR /build
COPY pyproject.toml uv.lock ./
COPY packages ./packages
COPY services ./services

# Tylko photo-scanner i jego zależności (w tym photo-core), instalowane jako
# pakiety niezależne od katalogu źródłowego (--no-editable).
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --package photo-scanner --no-dev --frozen --no-editable

# --- Etap 2: obraz uruchomieniowy --------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime

ENV PATH="/opt/venv/bin:${PATH}" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1

# Nieuprzywilejowany użytkownik o stałym UID/GID (pliki zdjęć na NAS-ie mogą
# wymagać dopasowania UID, patrz compose/scanner.yml).
RUN groupadd --gid 10001 scanner \
 && useradd --uid 10001 --gid scanner \
        --no-create-home --home-dir /nonexistent --shell /usr/sbin/nologin scanner

COPY --from=builder /opt/venv /opt/venv

# Katalog roboczy należy do roota i nie jest zapisywalny przez użytkownika skanera.
WORKDIR /app

# Brak sekretów w obrazie: PHOTO_DB_URL podaje compose (środowisko).
USER 10001:10001

ENTRYPOINT ["photo-scanner"]

# photographer

Modular Python pipeline for indexing, deduplicating and triaging a photo library.

It works in layers, from cheap deterministic checks to model-based analysis:

1. **Scanner**: SHA-256, perceptual hashes (pHash/dHash), dimensions, animation, brightness/contrast/sharpness, and origin hints (e.g. WhatsApp naming). Idempotent: unchanged files are skipped without hashing.
2. **Embeddings**: vector features per photo (CLIP-style model, optional extra), cosine similarity search and grouping of near-identical shots.
3. **Classifier (VLM)**: structured analysis (category, confidence, tags, OCR excerpt) through a pluggable vision backend. Results are cached by SHA-256 and model-prompt key. Items that are `other` or low-confidence are marked `review`.
4. **Quarantine**: reports (console, JSON, CSV) and a safe move of candidates to a review folder. Dry-run by default, every move is logged, and `undo` restores files from the log. Nothing is ever deleted.

Shared code lives in `packages/core` (models, SQLAlchemy tables, repository, Alembic migrations). Each service in `services/` is an independent package with its own Dockerfile or compose file.

## Architecture

```mermaid
flowchart TD
    A["CLI entry point"] --> B{"Selected service"}
    B -->|Scanner| C["Find supported image files"]
    C --> D{"Unchanged metadata?"}
    D -->|Yes| E["Skip file without hashing"]
    D -->|No| F["Hash file and analyze image"]
    F --> G["Upsert photo record as scanned or error"]
    G --> DB[(PostgreSQL via photo_core)]

    B -->|Embeddings| H["Select photos missing this model's embedding"]
    H --> I["Load images and encode batches"]
    I --> J{"Batch encoding failed?"}
    J -->|Yes| K["Retry images individually; record failures"]
    J -->|No| L["Upsert vectors in a transaction"]
    K --> L
    L --> M["Mark scanned photos embedded"]
    M --> DB

    B -->|Classifier| N["Select eligible photos"]
    N --> O{"Photo has id and SHA-256?"}
    O -->|No| P["Count as skipped"]
    O -->|Yes| Q["Look up cache by SHA-256 and model-prompt key"]
    Q --> R{"Cache hit?"}
    R -->|Yes| S["Mark photo analyzed"]
    S --> DB
    R -->|No| T["Read file and verify SHA-256"]
    T --> U["Call backend and validate result"]
    U --> V{"Single-photo error?"}
    V -->|Yes| W["Record failure and continue batch"]
    V -->|No| X["Apply review rule and build analysis"]
    X --> Y["Save analysis and status in one transaction"]
    Y --> DB

    B -->|Quarantine| Z["Load active records and build report"]
    Z --> AA{"Move or undo command?"}
    AA -->|Report| AB["Render console, JSON, or CSV"]
    AA -->|Move| AC["Plan candidates and verify file hashes"]
    AC --> AD{"Apply requested?"}
    AD -->|No| AE["Show dry-run plan"]
    AD -->|Yes| AF["Move files and append operation log"]
    AA -->|Undo| AG["Plan restore from log; apply only when requested"]
```

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)
- Docker (PostgreSQL and tests that use testcontainers)

## Quick start

```bash
uv sync                      # install all workspace packages
cp .env.example .env         # then edit values; never commit .env

# Start PostgreSQL
docker compose --project-directory . --env-file .env -f compose/postgres.yml up -d

# Scan a folder (read-only is enough)
uv run photo-scanner /path/to/photos

# Compute embeddings (requires the optional models extra)
uv sync --extra models
uv run photo-embeddings embed --model "openclip:ViT-B-32/laion2b_s34b_b79k"

# Report and dry-run quarantine
uv run photo-quarantine report --format console
uv run photo-quarantine move --target /path/to/review-folder
```

Migrations are applied automatically by the scanner and other services through `photo_core`. To apply them manually, call `apply_migrations` from `photo_core`.

## Development

```bash
uv run ruff check .                              # lint
uv run pytest -m "not docker and not models"     # fast tests, no database
uv run pytest -m docker                          # tests against PostgreSQL (testcontainers)
```

Test markers:
- `docker`: needs a running Docker daemon.
- `models`: needs the optional model extra and downloaded weights; skipped by default.

## Safety

- No automatic deletion. Quarantine only moves files, and only with `--apply`.
- Dry-run is the default for every file operation.
- Scanner and quarantine mount photo folders read-only or read-write only where needed. Mount photos at the same path in the host and in the container so stored paths match.

## Documentation

- [docs/plan-pracy.md](docs/plan-pracy.md): work plan and scope (in Polish)
- [docs/plan-implementacji.md](docs/plan-implementacji.md): implementation plan and delegation (in Polish)
- [docs/postep-i-nastepne-kroki.md](docs/postep-i-nastepne-kroki.md): current status and open decisions (in Polish)
- [packages/core/CONTRACT.md](packages/core/CONTRACT.md): shared API contract for `photo_core`

# ─────────────────────────────────────────────────────────────────────────────
# WARNING: BENCHMARKS ARE NOT RUN IN THIS IMAGE, AND MUST NOT BE.
#
# Docker Desktop for Mac routes bind-mount I/O through a virtualization layer
# whose throughput is a fraction of host-native. A storage-layout benchmark run
# here would produce numbers that are both bad and unreproducible on Linux.
# 05_benchmark.py detects /.dockerenv and refuses before creating benchmark
# output.
# See docs/adr/0007-benchmarks-run-on-host-not-in-docker.md
#
# This image exists to prove the pipeline is CORRECT from a clean environment,
# which is what scripts/verify_fresh_clone.sh checks. Not to prove it is fast.
# ─────────────────────────────────────────────────────────────────────────────
FROM python:3.12-slim AS builder

COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /usr/local/bin/uv

ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never

WORKDIR /app

# Dependencies first, from the LOCKFILE, so a source edit does not re-resolve.
# --frozen: a drifted lock fails the build rather than silently resolving something
# other than what produced the published numbers.
COPY pyproject.toml uv.lock README.md ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --no-install-project --all-extras

COPY . .
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --frozen --all-extras


FROM python:3.12-slim AS runtime

RUN apt-get update \
 && apt-get install -y --no-install-recommends make ca-certificates \
 && rm -rf /var/lib/apt/lists/* \
 && useradd --create-home --uid 10001 lakehouse

COPY --from=ghcr.io/astral-sh/uv:0.9.5 /uv /usr/local/bin/uv

WORKDIR /app
COPY --from=builder --chown=lakehouse:lakehouse /app /app

ENV PATH="/app/.venv/bin:$PATH" \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    UV_NO_SYNC=1 \
    LAKE_PATH=/app/data/lake \
    SCOPE=ci \
    DASHBOARD_PORT=3260

USER lakehouse

# The lake is a runtime volume, never an image layer (.dockerignore excludes it).
VOLUME ["/app/data/lake"]

EXPOSE 3260

# Healthy means the pinned runtime imports, offline CI scope, committed fixtures,
# and an in-memory DuckDB query all work before the pipeline is invoked.
HEALTHCHECK --interval=15s --timeout=10s --start-period=20s --retries=5 \
  CMD uv run python -c "from pathlib import Path; import duckdb; \
from cfg.schema import load_scope; s=load_scope('ci'); p=Path('/app/data/sample'); \
assert s.source == 'sample'; assert all((p / f'{x}_sample.parquet').is_file() \
for x in s.services); c=duckdb.connect(':memory:'); \
assert c.execute('select 1').fetchone() == (1,); c.close()" \
  || exit 1

ENTRYPOINT ["/app/entrypoint.sh"]
CMD ["make", "all", "SCOPE=ci"]

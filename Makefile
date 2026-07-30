# ─────────────────────────────────────────────────────────────────────────────
# nyc-mobility-lakehouse
#
# SCOPE is the only dial. Every target takes it; nothing else changes between a
# 3-file smoke run and a 159-file backfill:
#
#   ci      the committed 3,000-row sample. Offline. What CI runs.
#   smoke   2025-06 x 3 services (3 files). The local dev loop.
#   dev     calendar 2025 x 3 services (36 files). The cross-check row.
#   full    2022-01..2026-05 x 3 services (159 files). Multi-session backfill.
#
# Remote reads are rate-shaped on purpose. Spec research observed a CloudFront
# penalty after roughly 50-60 rapid requests; that threshold was not measured by
# a recorded run in this repository (ADR-0003). Threads are the rate-limit dial,
# not the CPU dial.
# ─────────────────────────────────────────────────────────────────────────────
SHELL := /usr/bin/env bash
.SHELLFLAGS := -eu -o pipefail -c
.DEFAULT_GOAL := help

SCOPE            ?= smoke
PY               := uv run python
SERVICES         ?=
MONTHS           ?=
MAX_FILES_PER_RUN ?=
HTTP_SLEEP_S     ?=
DASHBOARD_PORT   ?= 3260
DAGSTER_PORT     ?= 3261
DUCKDB_UI_PORT   ?= 9260
DBT_DOCS_PORT    ?= 9261
MMDC_BIN         ?= npx --yes @mermaid-js/mermaid-cli@11.16.0

# Conservative free-disk safety floor for the full backfill. The full run has not
# been executed, so this is a policy setting rather than a measured peak.
FULL_DISK_FLOOR_GB ?= 60

SCOPE_FLAGS := --scope $(SCOPE)
ifneq ($(strip $(SERVICES)),)
SCOPE_FLAGS += --services $(SERVICES)
endif
ifneq ($(strip $(MONTHS)),)
SCOPE_FLAGS += --months $(MONTHS)
endif

INGEST_FLAGS := $(SCOPE_FLAGS)
ifneq ($(strip $(MAX_FILES_PER_RUN)),)
INGEST_FLAGS += --max-files $(MAX_FILES_PER_RUN)
endif
ifneq ($(strip $(HTTP_SLEEP_S)),)
INGEST_FLAGS += --http-sleep $(HTTP_SLEEP_S)
endif

.PHONY: help setup bootstrap count ingest silver dq marts bench ablations report figures \
        test lint types fmt diagrams-check lake-size all dashboard dagster dbt-docs clean-lake \
        guard-full-disk

help: ## Show this help
	@printf '\nnyc-mobility-lakehouse targets (SCOPE=%s)\n\n' '$(SCOPE)'
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) \
	  | awk 'BEGIN {FS = ":.*?## "}; {printf "  \033[1m%-16s\033[0m %s\n", $$1, $$2}'
	@printf '\nExample: make all SCOPE=smoke\n\n'

setup: ## Create .venv from the committed lockfile (never resolves)
	uv sync --frozen --all-extras
	@[ -f .env ] || cp .env.example .env
	@echo "setup complete. Next: make bootstrap"

bootstrap: ## Stage 00: schemas, meta tables, zone dimension (idempotent)
	$(PY) 00_bootstrap.py $(SCOPE_FLAGS)

count: ## Measure the scope remotely (footers only) -> reports/scale.json
	$(PY) 01_ingest_bronze.py $(SCOPE_FLAGS) --count-only

ingest: bootstrap ## Stage 01: land bronze through the manifest state machine
	$(if $(filter full,$(SCOPE)),$(MAKE) guard-full-disk,)
	$(PY) 01_ingest_bronze.py $(INGEST_FLAGS)

silver: ## Stage 02: conform three drifting sources onto UNIFIED_TRIP_SCHEMA
	$(PY) 02_build_silver.py $(SCOPE_FLAGS)

dq: ## Stage 03: evaluate 14 rules -> gold.fct_data_quality + quarantine
	$(PY) 03_data_quality.py $(SCOPE_FLAGS)

marts: ## Stage 04: dbt build (staging -> intermediate -> marts). Runs `dbt deps` if needed.
	$(PY) 04_build_marts.py $(SCOPE_FLAGS)

bench: ## Stage 05: published sweep of 3 backends x 10 queries; remote not run
	$(PY) 05_benchmark.py $(SCOPE_FLAGS) \
	  --backends local_parquet_hive,local_parquet_flat,duckdb_native

ablations: ## Stage 05: the six ablations with mechanical verdicts
	$(PY) 05_benchmark.py $(SCOPE_FLAGS) \
	  --backends local_parquet_hive,local_parquet_flat,duckdb_native --ablations all

report: ## Stage 06: render README tables + RESULTS.md from reports/*.json
	$(PY) 06_report.py $(SCOPE_FLAGS)

figures: ## Regenerate every figure referenced by the README (never hand-exported)
	$(PY) scripts/make_figures.py

all: bootstrap ingest silver dq marts lake-size report ## The whole pipeline at $(SCOPE)

test: ## Full offline test suite
	uv run pytest -q

lint: ## ruff check + format check
	uv run ruff check .
	uv run ruff format --check .

fmt: ## ruff format (writes)
	uv run ruff format .
	uv run ruff check --fix .

types: ## mypy --strict on the library packages
	uv run mypy --strict cfg ingestion lakehouse dq bench

diagrams-check: ## Render every Mermaid source and verify label containment
	MMDC_BIN='$(MMDC_BIN)' $(PY) scripts/check_diagram_text.py

lake-size: ## Per-layer on-disk footprint
	$(PY) scripts/lake_size.py $(SCOPE_FLAGS)

dashboard: ## Streamlit read path on the assigned port (never 8501)
	uv run streamlit run dashboard/app.py \
	  --server.port $(DASHBOARD_PORT) --server.address 127.0.0.1 --server.headless true

dagster: ## Dagster webserver on the assigned port (`dagster dev` defaults to the forbidden 3000)
	DAGSTER_HOME=$${DAGSTER_HOME:-$$PWD/.dagster_home} \
	  uv run dagster dev -p $(DAGSTER_PORT) -m orchestration.definitions

dbt-docs: ## dbt docs generate + serve on the assigned port (default 8080 is forbidden)
	cd dbt && uv run dbt docs generate --target $(if $(filter ci,$(SCOPE)),ci,dev) \
	  && uv run dbt docs serve --port $(DBT_DOCS_PORT)

guard-full-disk: ## Refuse a full backfill without headroom
	@free=$$(df -g . | awk 'NR==2 {print $$4}'); \
	if [ "$$free" -lt "$(FULL_DISK_FLOOR_GB)" ]; then \
	  echo "FAIL: $$free GB free, need >= $(FULL_DISK_FLOOR_GB) GB for SCOPE=full"; exit 1; \
	fi; \
	echo "OK: $$free GB free"

clean-lake: ## Delete the lake and the catalogue. Destructive; asks first.
	@read -p "delete data/lake entirely? [y/N] " ans; [ "$$ans" = "y" ] || exit 1
	rm -rf data/lake data/.duckdb_tmp

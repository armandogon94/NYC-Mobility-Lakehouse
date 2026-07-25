#!/usr/bin/env bash
# Clone THIS repository into a throwaway directory and run the documented quickstart
# exactly as a stranger would. Cleans up after itself, always.
#
# The point is that only COMMITTED files exist in the clone. Anything untracked that
# the quickstart needs is a bug, and this script is how that bug is found.
#
# The quickstart verified here is the OFFLINE one (SCOPE=ci, against the committed
# 3,000-row sample). That is deliberate: a fresh-clone check that needs the network
# is testing the network, and this repository's upstream host measurably rate-limits
# (ADR-0003). The remote path is exercised separately and its numbers are published
# with the scope named on every table.
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WORK="$(mktemp -d)"
USE_DOCKER="${USE_DOCKER:-auto}"
COMPOSE_PROJECT_NAME="nyc-lakehouse-verify-$$"
export COMPOSE_PROJECT_NAME
MODE="host"
HOST_FALLBACK_REASON=""

cleanup() {
  cd /
  if [ "${COMPOSE_UP:-0}" = "1" ]; then
    (cd "$WORK/clone" && docker compose down -v >/dev/null 2>&1) || true
  fi
  rm -rf "$WORK"
}
trap cleanup EXIT INT TERM

fail() { echo "FAIL: $*" >&2; exit 1; }
step() { printf '\n==> %s\n' "$*"; }

step "Cloning committed HEAD into $WORK"
git clone --quiet "$REPO_ROOT" "$WORK/clone"
cd "$WORK/clone"
PREEXISTING_FILES="$WORK/files-present-after-clone.txt"
find . -type f -not -path './.git/*' -print | LC_ALL=C sort > "$PREEXISTING_FILES"

assert_not_preexisting() {
  local path="$1"
  if grep -Fqx "./$path" "$PREEXISTING_FILES"; then
    fail "$path was already present immediately after clone; it cannot prove regeneration"
  fi
}

assert_new_artifact() {
  local path="$1"
  assert_not_preexisting "$path"
  if [ "$MODE" = "docker" ]; then
    docker compose exec -T lakehouse test -s "$path" || fail "$path was not regenerated"
  else
    test -s "$path" || fail "$path was not regenerated"
  fi
}

run_python() {
  if [ "$MODE" = "docker" ]; then
    docker compose exec -T lakehouse python "$@"
  else
    uv run python "$@"
  fi
}

step "Asserting nothing untracked is required"
test -f uv.lock                      || fail "uv.lock is not committed; the build is not reproducible"
test -f .env.example                 || fail "no .env.example"
test -f Makefile                     || fail "no Makefile"
test -s data/sample/yellow_sample.parquet || fail "committed sample missing — the offline path cannot work"
test -s data/sample/green_sample.parquet  || fail "committed sample missing"
test -s data/sample/fhvhv_sample.parquet  || fail "committed sample missing"
test -s data/sample/MANIFEST.json    || fail "committed sample has no MANIFEST.json"
test -s dbt/seeds/taxi_zones.csv     || fail "zone dimension missing; dbt build --target ci cannot run"
test -x scripts/verify_fresh_clone.sh|| fail "this script is not committed executable"

step "Confirming no published number in the COMMITTED tree was hand-typed"
# Deliberately BEFORE the pipeline. `make all SCOPE=ci` re-renders the reports from a
# CI-scope run, overwriting the committed smoke-scope artifacts; checking afterwards
# would compare committed prose against numbers from a different scope and fail for a
# reason that has nothing to do with hand-typing. The claim under test is that the
# COMMITTED documents agree with the COMMITTED artifacts, so it is checked while both
# are still pristine.
uv sync --frozen --all-extras
uv run python scripts/check_numbers.py

step "Running the documented quickstart"
# >>> These are the EXACT commands from README section Quickstart, verbatim, in order.
#     If they need improving, fix the README and copy the fixed version back here.
# ---------------------------------------------------------------------------
cp .env.example .env
if [ "$USE_DOCKER" = "0" ]; then
  HOST_FALLBACK_REASON="Docker explicitly disabled with USE_DOCKER=0"
elif ! command -v docker >/dev/null 2>&1; then
  HOST_FALLBACK_REASON="Docker CLI unavailable"
elif ! docker info >/dev/null 2>&1; then
  HOST_FALLBACK_REASON="Docker daemon unavailable"
else
  if docker compose up -d --build --wait; then
    COMPOSE_UP=1
    MODE="docker"
    docker compose exec -T lakehouse make all SCOPE=ci
  else
    HOST_FALLBACK_REASON="docker compose build/start failed"
    (docker compose down -v >/dev/null 2>&1) || true
  fi
fi

if [ "$MODE" = "host" ]; then
  if [ "$USE_DOCKER" = "1" ]; then
    fail "$HOST_FALLBACK_REASON and USE_DOCKER=1 requires the Docker path"
  fi
  echo
  echo "    WARNING: $HOST_FALLBACK_REASON."
  echo "    Running the offline pipeline on the host instead."
  echo "    This fallback does NOT check dashboard health."
  echo
  make all SCOPE=ci
fi
# ---------------------------------------------------------------------------

step "Asserting the pipeline regenerated artifacts absent from the clone"
GENERATED_ARTIFACTS=(
  "data/lake/nyc.duckdb"
  "data/lake/bronze/service=yellow/year=2025/month=06/part-0.parquet"
  "data/lake/bronze/service=green/year=2025/month=06/part-0.parquet"
  "data/lake/bronze/service=fhvhv/year=2025/month=06/part-0.parquet"
  "data/lake/silver/service=yellow/year=2025/month=06/part-0.parquet"
  "data/lake/silver/service=green/year=2025/month=06/part-0.parquet"
  "data/lake/silver/service=fhvhv/year=2025/month=06/part-0.parquet"
)
for artifact in "${GENERATED_ARTIFACTS[@]}"; do
  assert_new_artifact "$artifact"
done

run_python -c \
  "import duckdb; con=duckdb.connect('data/lake/nyc.duckdb', read_only=True); bronze=con.execute(\"select count(*) from read_parquet('data/lake/bronze/**/*.parquet', union_by_name=true)\").fetchone()[0]; silver=con.execute(\"select count(*) from read_parquet('data/lake/silver/**/*.parquet', union_by_name=true)\").fetchone()[0]; clean=con.execute('select count(*) from gold.fct_trip').fetchone()[0]; quarantine=con.execute('select count(*) from gold.quarantine_trip').fetchone()[0]; assert bronze > 0 and bronze == silver == clean + quarantine, (bronze, silver, clean, quarantine); con.close()" \
  || fail "fresh bronze/silver/gold row accounting failed"

if [ "$MODE" = "docker" ]; then
  step "Asserting the dashboard responds on this repo's assigned port (3260)"
  for i in $(seq 1 40); do
    if curl -fsS "http://localhost:3260/_stcore/health" >/dev/null 2>&1; then
      echo "    dashboard healthy after ${i}s"; break
    fi
    if [ "$i" -eq 40 ]; then
      docker compose logs --tail=50 dashboard || true
      fail "dashboard never became healthy on 3260"
    fi
    sleep 1
  done
fi

step "Running the test suite as documented"
if [ "$MODE" = "docker" ]; then
  docker compose exec -T lakehouse uv run pytest -q
else
  uv run pytest -q
fi

step "Confirming nothing heavy or agent-shaped is tracked"
git ls-files | grep -E '\.(duckdb|npz)$|^data/lake/|^reports/benchmarks/raw/' \
  && fail "heavy artifacts are tracked" || true
git ls-files -s | awk '$0 ~ /\.parquet$/ && $0 !~ /data\/sample\// {print; found=1} END {exit found?1:0}' \
  || fail "a parquet outside data/sample/ is tracked"
git ls-files | grep -iE 'CLAUDE\.md|AGENTS\.md|PORT-MAP|^PLAN\.md|LOOP_|\.handoff|\.claude/' \
  && fail "agent scaffolding is tracked" || true

step "Tearing down"
if [ "${COMPOSE_UP:-0}" = "1" ]; then
  docker compose down -v >/dev/null
fi

echo
if [ "$MODE" = "docker" ]; then
  echo "PASS: fresh clone reproduced the Docker quickstart and dashboard health check."
else
  echo "PASS (host fallback: $HOST_FALLBACK_REASON — dashboard health NOT checked)."
fi

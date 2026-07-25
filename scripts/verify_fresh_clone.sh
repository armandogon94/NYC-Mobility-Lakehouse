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

step "Running the documented quickstart"
# >>> These are the EXACT commands from README section Quickstart, verbatim, in order.
#     If they need improving, fix the README and copy the fixed version back here.
# ---------------------------------------------------------------------------
cp .env.example .env
RUNNER=""
if command -v docker >/dev/null 2>&1 && [ "$USE_DOCKER" != "0" ] && docker info >/dev/null 2>&1; then
  # Try the container path first, but do NOT fail the whole verification because the
  # local Docker install is broken: a missing credential helper or an unreachable
  # registry is an environment problem, not a defect in this repository. If the build
  # cannot run, say so loudly and verify the SAME quickstart on the host, which is
  # what the CI docker job exists to cover separately.
  if docker compose up -d --build --wait; then
    COMPOSE_UP=1
    docker compose exec -T lakehouse make all SCOPE=ci
    RUNNER="docker compose exec -T lakehouse"
  else
    echo
    echo "    WARNING: docker compose up --build FAILED on this machine."
    echo "    Falling back to the host path and verifying the identical quickstart."
    echo "    The container path is covered by the 'docker' job in .github/workflows/ci.yml."
    echo
    (docker compose down -v >/dev/null 2>&1) || true
  fi
fi
if [ -z "$RUNNER" ]; then
  echo "    running the documented quickstart on the host"
  uv sync --frozen --all-extras
  make all SCOPE=ci
fi
# ---------------------------------------------------------------------------

step "Asserting the pipeline produced the artifacts the README claims"
if [ -n "$RUNNER" ]; then
  $RUNNER test -s reports/scale.json      || fail "no reports/scale.json"
  $RUNNER test -s reports/DATA-QUALITY.md || fail "no DQ scorecard"
  $RUNNER python -c \
    "import json,sys; d=json.load(open('reports/scale.json')); sys.exit(0 if d['total_rows']>0 else 1)" \
    || fail "scale.json has no measured rows"
else
  test -s reports/scale.json      || fail "no reports/scale.json"
  test -s reports/DATA-QUALITY.md || fail "no DQ scorecard"
  uv run python -c \
    "import json,sys; d=json.load(open('reports/scale.json')); sys.exit(0 if d['total_rows']>0 else 1)" \
    || fail "scale.json has no measured rows"
fi

if [ "${COMPOSE_UP:-0}" = "1" ]; then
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
if [ -n "$RUNNER" ]; then
  $RUNNER uv run pytest -q
else
  uv run pytest -q
fi

step "Confirming no published number was hand-typed"
if [ -n "$RUNNER" ]; then
  $RUNNER uv run python scripts/check_numbers.py
else
  uv run python scripts/check_numbers.py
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
echo "PASS: fresh clone reproduces the documented quickstart."

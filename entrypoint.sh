#!/usr/bin/env bash
# Container entrypoint: bounded waits, a per-stage banner, then exec the command.
#
# `exec "$@"` at the end matters: it makes the real command PID 1, so SIGTERM from
# `docker stop` reaches it and a landing loop can shut down cleanly instead of being
# killed nine seconds later mid-write.
set -euo pipefail

LAKE_PATH="${LAKE_PATH:-/app/data/lake}"
WAIT_SECONDS="${ENTRYPOINT_WAIT_SECONDS:-30}"

banner() {
  printf '\n\033[1m=== %s ===\033[0m\n' "$*"
}

banner "nyc-mobility-lakehouse container"
printf '  scope       : %s\n' "${SCOPE:-ci}"
printf '  lake path   : %s\n' "$LAKE_PATH"
printf '  reports     : %s\n' "${REPORTS_PATH:-/app/reports}"
printf '  command     : %s\n' "$*"

# BOUNDED wait for the lake directory. Bounded, not infinite: a container that hangs
# forever waiting for a volume is indistinguishable from one that is working.
mkdir -p "$LAKE_PATH"
elapsed=0
until [ -d "$LAKE_PATH" ]; do
  if [ "$elapsed" -ge "$WAIT_SECONDS" ]; then
    echo "FAIL: $LAKE_PATH did not appear within ${WAIT_SECONDS}s" >&2
    exit 1
  fi
  sleep 1
  elapsed=$((elapsed + 1))
done

if [ -n "${SCOPE:-}" ] && [ "${SCOPE}" != "ci" ]; then
  banner "NOTE: SCOPE=${SCOPE} reaches the network from inside a container"
  echo "  The offline path is SCOPE=ci, which reads the committed 3,000-row sample."
  echo "  Benchmarks are NOT valid from in here at any scope — see ADR-0007."
fi

banner "starting"
exec "$@"

#!/usr/bin/env bash
# Every suite, once; stops at the first failure. Run from the checkout in the `env` conda
# environment, with Docker running: the memory and HTTP tests start their own PostgreSQL 18
# with pgvector through testcontainers, and never touch the stack or its .env.
#
#   bash scripts/test-all.sh [extra pytest arguments]
set -euo pipefail
cd "$(dirname "$0")/.."
ruff format --check .
ruff check .
python -m pytest "$@"
python test/perf/measure.py --check

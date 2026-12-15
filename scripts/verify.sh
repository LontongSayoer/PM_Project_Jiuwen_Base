#!/usr/bin/env bash
# One offline check for the whole desk. Stops at the first failure.
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."
export PATH="$PWD/.venv/bin:$PATH"
echo "==> [1/2] ruff"; ruff check .
echo "==> [2/2] pytest"; pytest -q
echo "[OK] verify passed"

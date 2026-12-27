#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT_DIR="${SCRIPT_DIR}/output"

mkdir -p "${OUTPUT_DIR}"
cd "${SCRIPT_DIR}"

if [[ $# -gt 0 ]]; then
  echo "Building and running scheduled crawler via docker compose with args: $*"
  docker compose build
  docker compose run --rm balfolk-crawler --output-folder /app/output "$@"
else
  echo "Building and starting scheduled crawler via docker compose..."
  docker compose up --build
fi

#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
IMAGE_NAME="${IMAGE_NAME:-balfolk-events-crawler}"
OUTPUT_DIR="${SCRIPT_DIR}/output"

mkdir -p "${OUTPUT_DIR}"

echo "Building image '${IMAGE_NAME}'..."
docker build -t "${IMAGE_NAME}" "${SCRIPT_DIR}"

echo "Running crawler and writing output to '${OUTPUT_DIR}'..."
docker run --rm \
  -v "${OUTPUT_DIR}:/app/output" \
  "${IMAGE_NAME}" \
  --output-folder /app/output "$@"

echo "Done! Output saved in: ${OUTPUT_DIR}"

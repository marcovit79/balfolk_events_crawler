#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
OUTPUT_DIR="${SCRIPT_DIR}/output"

# Read COMPOSE_CMD from .env if not already provided in the environment
if [[ -z "${COMPOSE_CMD:-}" && -f "${SCRIPT_DIR}/.env" ]]; then
  while IFS= read -r line || [[ -n "${line}" ]]; do
    line="${line%$'\r'}"
    if [[ "${line}" =~ ^[[:space:]]*(export[[:space:]]+)?COMPOSE_CMD[[:space:]]*=[[:space:]]*(.*)$ ]]; then
      val="${BASH_REMATCH[2]}"
      val="${val%"${val##*[![:space:]]}"}"
      if [[ "${val}" == \"*\" && ${#val} -ge 2 ]]; then
        val="${val:1:${#val}-2}"
      elif [[ "${val}" == \'*\' && ${#val} -ge 2 ]]; then
        val="${val:1:${#val}-2}"
      else
        val="${val%%#*}"
        val="${val%"${val##*[![:space:]]}"}"
      fi
      if [[ -n "${val}" ]]; then
        COMPOSE_CMD="${val}"
      fi
    fi
  done < "${SCRIPT_DIR}/.env"
fi

COMPOSE_CMD="${COMPOSE_CMD:-docker compose}"
read -r -a COMPOSE_ARR <<< "${COMPOSE_CMD}"

mkdir -p "${OUTPUT_DIR}"
cd "${SCRIPT_DIR}"

if [[ $# -gt 0 ]]; then
  echo "Building and running scheduled crawler via '${COMPOSE_CMD}' with args: $*"
  "${COMPOSE_ARR[@]}" build
  "${COMPOSE_ARR[@]}" run --rm balfolk-crawler --output-folder /app/output "$@"
else
  echo "Building and starting scheduled crawler via '${COMPOSE_CMD}'..."
  "${COMPOSE_ARR[@]}" up --build
fi

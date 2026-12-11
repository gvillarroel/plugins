#!/usr/bin/env bash
set -euo pipefail

if command -v playwright-cli >/dev/null 2>&1; then
  cmd=(playwright-cli)
elif command -v npx >/dev/null 2>&1; then
  cmd=(npx --yes --package @playwright/cli playwright-cli)
else
  echo "Error: install playwright-cli or provide npx on PATH." >&2
  exit 1
fi

has_session_flag="false"
for arg in "$@"; do
  case "$arg" in
    -s|-s=*|--session|--session=*)
      has_session_flag="true"
      break
      ;;
    --) break ;;
  esac
done

if [[ "${has_session_flag}" != "true" && -n "${PLAYWRIGHT_CLI_SESSION:-}" ]]; then
  cmd+=(--session "${PLAYWRIGHT_CLI_SESSION}")
fi
cmd+=("$@")

exec "${cmd[@]}"

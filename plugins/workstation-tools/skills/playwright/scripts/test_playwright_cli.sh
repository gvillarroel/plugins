#!/usr/bin/env bash
# Exercise launcher selection and exact argv forwarding without a browser or network.
set -euo pipefail
wrapper="$(cd "$(dirname "$0")" && pwd)/playwright_cli.sh"
bash_path="$BASH"
bin=$(mktemp -d)
trap 'rm -f "$bin/playwright-cli" "$bin/npx"; rmdir "$bin"' EXIT
export PLAYWRIGHT_CLI_SESSION="default session"
for launcher in playwright-cli npx; do
  printf '#!/bin/bash\nprintf "<%%s>" "${0##*/}" "$@"\n' > "$bin/$launcher"
  chmod +x "$bin/$launcher"
done

check_args() {
  local expected=$1 actual
  shift
  actual=$(PATH="$bin" "$bash_path" "$wrapper" "$@")
  [[ "$actual" == "$expected" ]] || { printf 'Unexpected argv %s\n' "$actual" >&2; exit 1; }
}

check_args '<playwright-cli><--session><default session><fill><e1><a * b>' fill e1 'a * b'
for name in -s --session; do
  check_args "<playwright-cli><$name><chosen><snapshot>" "$name" chosen snapshot
  check_args "<playwright-cli><$name=chosen><snapshot>" "$name=chosen" snapshot
done
check_args '<playwright-cli><--session><default session><type><--><-s=literal>' type -- -s=literal
rm "$bin/playwright-cli"
unset PLAYWRIGHT_CLI_SESSION
check_args '<npx><--yes><--package><@playwright/cli><playwright-cli><snapshot>' snapshot
rm "$bin/npx"
if PATH="$bin" "$bash_path" "$wrapper" snapshot 2>/dev/null; then
  echo 'Missing launchers should fail' >&2
  exit 1
fi
echo 'Playwright wrapper checks passed'

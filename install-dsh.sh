#!/usr/bin/env bash
set -euo pipefail

BUNDLE_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROFILE="${DSH_PROFILE:-web}"
LICENSE_KEY=""

while [[ $# -gt 0 ]]; do
  case "$1" in
    --profile) PROFILE="$2"; shift 2 ;;
    --license) LICENSE_KEY="$2"; shift 2 ;;
    *) shift ;;
  esac
done

if [[ -n "$LICENSE_KEY" ]]; then
  node "$BUNDLE_ROOT/runtime/connector.mjs" activate "$LICENSE_KEY" --edition suite --public-key "$BUNDLE_ROOT/runtime/public-key.pem"
fi

if command -v dsh >/dev/null 2>&1; then
  dsh plugin --profile "$PROFILE" add "$BUNDLE_ROOT"
  echo "[OK] Installed engiaxis-connector-suite into DeepSeek Harness profile '$PROFILE'."
else
  echo "dsh CLI not found on PATH. Install via DeepSeek Harness -> Plugins -> Install Local Bundle:"
  echo "  $BUNDLE_ROOT"
fi

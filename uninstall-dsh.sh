#!/usr/bin/env bash
set -euo pipefail

PROFILE="${DSH_PROFILE:-web}"
while [[ $# -gt 0 ]]; do
  case "$1" in
    --profile) PROFILE="$2"; shift 2 ;;
    *) shift ;;
  esac
done

if command -v dsh >/dev/null 2>&1; then
  dsh plugin --profile "$PROFILE" remove engiaxis-connector-suite
  echo "[OK] Removed engiaxis-connector-suite from DeepSeek Harness profile '$PROFILE'."
else
  echo "dsh CLI not found on PATH. Remove the plugin via DeepSeek Harness -> Plugins."
fi

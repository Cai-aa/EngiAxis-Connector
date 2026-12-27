#!/bin/sh
set -eu
ea_root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
ea_mode=install
if [ "${1-}" = '--uninstall' ]; then ea_mode=uninstall; shift; fi
ea_runtime=''
case "$(uname -s)" in
  Darwin) ea_embedded="${ANTIGRAVITY_USER_DATA_DIR:-$HOME/Library/Application Support/Antigravity}/bin/agy-node" ;;
  *) ea_embedded="${ANTIGRAVITY_USER_DATA_DIR:-${XDG_CONFIG_HOME:-$HOME/.config}/Antigravity}/bin/agy-node" ;;
esac
if command -v node >/dev/null 2>&1; then
  if [ "$(node -p "Number(process.versions.node.split('.')[0])>20||(Number(process.versions.node.split('.')[0])===20&&Number(process.versions.node.split('.')[1])>=17)" 2>/dev/null)" = true ]; then ea_runtime=$(command -v node); fi
fi
if [ -z "$ea_runtime" ] && [ -x "$ea_embedded" ]; then
  if [ "$("$ea_embedded" -p "Number(process.versions.node.split('.')[0])>20||(Number(process.versions.node.split('.')[0])===20&&Number(process.versions.node.split('.')[1])>=17)" 2>/dev/null)" = true ]; then ea_runtime=$ea_embedded; fi
fi
if [ -z "$ea_runtime" ]; then printf '%s\n' 'Install Node.js 20.17 or later, or start Antigravity first.' >&2; exit 1; fi
exec "$ea_runtime" "$ea_root/scripts/$ea_mode.mjs" "$@"

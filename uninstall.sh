#!/bin/sh
set -eu
ea_root=$(CDPATH='' cd -- "$(dirname -- "$0")" && pwd)
exec sh "$ea_root/install.sh" --uninstall "$@"

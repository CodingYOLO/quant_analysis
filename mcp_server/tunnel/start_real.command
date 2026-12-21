#!/bin/zsh -f
set -eu
dir=${0:A:h}
exec /usr/bin/env -i HOME="$HOME" PATH=/usr/bin:/bin "$dir/../../.venv-mcp/bin/python" -I -B "$dir/breadth_control.py" verify-close

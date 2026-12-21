#!/bin/zsh -f
set -eu
dir=${0:A:h}
exec /usr/bin/env -i HOME="$HOME" PATH=/usr/bin:/bin /usr/bin/python3 -I -B "$dir/control.py" stop

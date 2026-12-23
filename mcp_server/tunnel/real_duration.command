#!/bin/zsh -f
set -eu
dir=${0:A:h}
print '设置 AStock Real 只读会话，修改即撤销现有授权。'
print '30 分钟输入 30，1 小时输入 60，4 小时输入 240，8 小时输入 480。'
read 'minutes?输入分钟数或按回车取消 > '
[[ -n "$minutes" ]] || exit 0
exec /usr/bin/env -i HOME="$HOME" PATH=/usr/bin:/bin "$dir/../../.venv-mcp/bin/python" -I -B "$dir/real_agent.py" duration "$minutes"

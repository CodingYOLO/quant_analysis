"""One private study page. Same template for authenticated site and personal offline review."""
from __future__ import annotations

import argparse
from base64 import b64encode
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
from threading import Lock
import re

from fastapi import HTTPException
from fastapi.responses import HTMLResponse
from jinja2 import Environment, FileSystemLoader, StrictUndefined

from mcp_server.p0_preview import SHANGHAI

_HOME = Path(__file__).parent
_BUSY = Lock()
_LIMIT = 6 << 20


def render(root, end, *, offline=False, observations=None, chains=False):
    from app.strategy.daily_review import build
    if (observations is not None or chains) and not offline:
        raise ValueError('observation cards and chain studies are private to the offline copy')
    pack = build(root, end, datetime.now(SHANGHAI), **({'chains':True} if chains else {}))
    if observations is not None:
        from app.strategy.review_watch import reduce_watch
        pack['watch'] = reduce_watch(*observations)
    if offline:
        content = (pack.get('drills', []), pack.get('watch'))
        if chains:
            content += (pack['chainBook'], pack['frames'])
        pack['edition'] = hashlib.sha256(json.dumps(content, sort_keys=True, allow_nan=False).encode()).hexdigest()[:24]
    env = Environment(loader=FileSystemLoader(_HOME/'templates'), autoescape=True, undefined=StrictUndefined)
    library = b64encode((_HOME/'static'/'echarts.min.js').read_bytes()).decode('ascii') if offline else ''
    text = env.get_template('daily_review.html').render(pack=pack, offline=offline, library=library)
    if len(text.encode())>_LIMIT:
        raise ValueError('review size')
    return text


def private_page(settings, end):
    # Called only by the existing personal /perception branch behind require_auth.
    if not settings.web_password or settings.fullpush_demo:
        raise HTTPException(403, '仅本人登录的真实历史模式可用')
    if not _BUSY.acquire(blocking=False):
        raise HTTPException(409, '已有一次历史整理正在进行')
    try:
        root = settings.cache_dir
        if not end:
            from mcp_server.factor_screen_preview import cached_session
            # Skip the current calendar day entirely on the site, including after the bell.
            _, end = cached_session(root,datetime.now(SHANGHAI).replace(hour=8))
        if (not end or not re.fullmatch(r'\d{8}',end)
                or end >= datetime.now(SHANGHAI).strftime('%Y%m%d')):
            raise HTTPException(400,'请选择此前已归档的完整交易日')
        text = render(root, end)
        return HTMLResponse(text,headers={'Cache-Control':'private, no-store',
                            'Referrer-Policy':'no-referrer','X-Frame-Options':'DENY'})
    except (ValueError, OSError, TypeError, KeyError, ArithmeticError):
        raise HTTPException(422,'历史窗口不完整或读取中发生变化，请另选截止日') from None
    finally:
        _BUSY.release()


def export(root, end, output, *, observations=None, chains=False):
    # Never publish data under the website, source tree, static folder or templates.
    target = output.resolve()
    if (target.is_relative_to(_HOME.parents[1].resolve()) or target.is_relative_to(root.resolve())
            or output.suffix!='.html' or output.is_symlink()):
        raise ValueError('choose a private .html file outside the project')
    text = render(root, end, offline=True, observations=observations, chains=chains)
    with os.fdopen(os.open(target, os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600),'w',encoding='utf8') as out:
        out.write(text)


if __name__=='__main__':
    cli = argparse.ArgumentParser(description='导出仅供本人使用的历史日线练习，不连接供应商')
    cli.add_argument('end',help='最后一个交易日 YYYYMMDD')
    cli.add_argument('output',type=Path)
    cli.add_argument('--chains', action='store_true', help='个人离线版增加产业链、同股回看和次日复验')
    args = cli.parse_args()
    export(Path('data_cache'),args.end,args.output,chains=args.chains)

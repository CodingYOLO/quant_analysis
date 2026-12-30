"""One safe report parse for both email alternatives. No CSS or JS dependency."""
from __future__ import annotations

import logging
import re
from html import escape
from html.parser import HTMLParser

from app.web import report_reader

log = logging.getLogger(__name__)
_FOOTER = "A股 Agent 自动生成，仅供研究参考。"
_PAGE = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="format-detection" content="telephone=no,date=no,address=no,email=no">
</head><body style="margin:0;padding:0;background:#f3f5f8;color:#19283c">
<div style="max-width:640px;margin:0 auto;padding:16px;background:#fff;color:#19283c;
font:16px/1.7 -apple-system,'PingFang SC','Microsoft YaHei',sans-serif;
overflow-wrap:anywhere;word-break:break-word;-webkit-text-size-adjust:100%">"""
_STYLES = {
    "h1": "font-size:21px;line-height:1.4;margin:4px 0 12px",
    "h2": "font-size:19px;line-height:1.5;margin:22px 0 10px;color:#214a8f",
    "h3": "font-size:17px;margin:22px 0 8px;border-left:4px solid #416ac6;padding-left:9px",
    "h4": "font-size:16px;margin:16px 0 6px",
    "blockquote": "margin:12px 0;padding:4px 12px;background:#eef4ff;color:#193e78;border-radius:8px",
    "p": "margin:8px 0",
    "li": "margin:7px 0",
    "ul": "margin:8px 0;padding-left:20px",
    "ol": "margin:8px 0;padding-left:24px",
    "pre": "white-space:pre-wrap;word-break:break-all;padding:9px;background:#f5f7fa",
}
_CARD = '<div style="border:1px solid #dce3ef;border-radius:9px;margin:9px 0;padding:10px 12px">'
_TITLE = '<strong style="color:#214a8f">'


def _card(labels, values):
    """One labelled line per cell, with minimal repeated markup for long reports."""
    lines = []
    for i, (label, value) in enumerate(zip(labels, values, strict=True)):
        label = label or f"第{i + 1}列"
        value = value or "—"
        if i == 0:
            value = _TITLE + value + "</strong>"
        lines.append(f"<small>{label}</small>　{value}")
    return _CARD + "<br>".join(lines) + "</div>\n"


def _body(text):
    parser = report_reader._parser()
    # Capture the caption but never create a tracking image (or a link to one).
    parser.enable("image")
    parser.renderer.rules["image"] = lambda tokens, i, *_: escape(tokens[i].content)

    # A stock label ending in a closing parenthesis can abut Chinese prose.
    # Match only this text notation, never introduce arbitrary HTML.
    def stock_label(state, silent):
        if not state.src.startswith("**", state.pos):
            return False
        match = re.match(r"\*\*([^*\n<>]{1,40}[)）])\*\*(?=[\u3400-\u9fff])", state.src[state.pos:state.pos+46])
        if not match:
            return False
        if not silent:
            state.push("strong_open", "strong", 1)
            state.push("text", "", 0).content = match[1]
            state.push("strong_close", "strong", -1)
        state.pos += match.end()
        return True

    parser.inline.ruler.before("emphasis", "mail_stock_label", stock_label)
    env = {}
    text = re.sub(r"^> *(📅[^\n]*)$", lambda m: "> " + re.sub(
        r"\s+\|\s+", " · ", m[1]), text, flags=re.M)
    tokens = parser.parse(report_reader._layout(text), env)
    parts, block = [], []
    table = False
    for token in tokens:
        kind = token.type
        if kind == "inline":
            for child in token.children or []:
                if child.type == "link_open":
                    href = child.attrGet("href") or ""
                    if not re.match(r"^https?://[^/\s]", href, re.I):
                        child.attrs.clear()
                    child.attrSet("style", "color:#2457ad;word-break:break-all")
        if kind == "table_open":
            parts.append(parser.renderer.render(block, parser.options, env))
            block, labels, table, count = [], [], True, 0
        elif kind == "table_close":
            if not count:
                parts.append("<p>" + " / ".join(labels) + "（无明细）</p>")
            table = False
        elif table:
            if kind == "tr_open":
                cells = []
            elif kind == "inline":
                cells.append(parser.renderer.renderInline(token.children or [], parser.options, env))
            elif kind == "tr_close":
                if not labels:
                    labels = cells
                else:
                    parts.append(_card(labels, cells))
                    count += 1
        else:
            if token.nesting == 1 and token.tag in _STYLES:
                token.attrSet("style", _STYLES[token.tag])
            block.append(token)
    parts.append(parser.renderer.render(block, parser.options, env))
    return "".join(parts).replace("<pre>", f'<pre style="{_STYLES["pre"]}">')


class _Text(HTMLParser):
    """Plain-text readers get labelled rows, meaningful breaks and link destinations."""
    def __init__(self):
        super().__init__()
        self.parts = []
        self.href = ""
        self.lists = []

    def handle_data(self, data):
        self.parts.append(data)

    def handle_starttag(self, tag, attrs):
        if tag == "a":
            self.href = dict(attrs).get("href", "")
        elif tag in ("br", "hr"):
            self.parts.append("\n")
        elif tag in ("ul", "ol"):
            self.lists.append(int(dict(attrs).get("start", 1)) if tag == "ol" else None)
        elif tag == "li":
            number = self.lists[-1]
            self.parts.append("• " if number is None else f"{number}. ")
            if number is not None:
                self.lists[-1] += 1
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append("\n【")

    def handle_endtag(self, tag):
        if tag == "a" and self.href:
            if not self.parts or self.parts[-1] != self.href:
                self.parts.append(" (" + self.href + ")")
            self.href = ""
        elif tag in ("ul", "ol"):
            self.lists.pop()
        elif tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append("】\n")
        elif tag in ("div", "p", "pre", "li", "blockquote"):
            self.parts.append("\n")


def render_alternatives(text: str) -> tuple[str, str]:
    try:
        body = _body(text)
        parser = _Text()
        parser.feed(body)
        parser.close()
        plain = re.sub(r"\n{3,}", "\n\n", "".join(parser.parts)).strip()
    except Exception as exc:
        # Never put raw report HTML or exception payloads in mail markup or logs.
        log.warning("Mail renderer fallback (%s)", type(exc).__name__)
        plain = re.sub(r"^\s*(?:#{1,6}|>)\s+", "", text, flags=re.M).replace("**", "")
        body = f'<pre style="{_STYLES["pre"]}">{escape(plain)}</pre>'
    return (plain + "\n\n" + _FOOTER,
            _PAGE + body + f'<div style="margin-top:24px;color:#62748b;font-size:13px">{_FOOTER}</div></div></body></html>')

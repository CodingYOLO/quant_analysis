"""Read-only HTML rendering for the Report Center. Never execute report HTML."""
from __future__ import annotations

from html import escape
import logging
import re

log = logging.getLogger(__name__)
_SEPARATOR = re.compile(r"^\s*\|?\s*:?-+:?\s*(?:\|\s*:?-+:?\s*)+\|?\s*$")
_FENCE = re.compile(r"^ {0,3}(\x60{3,}|~{3,})")
_PIPE = re.compile(r"(?<!\\)\|")
_SAFE_TAG = re.compile(r"<(?:br\s*/?|/?small)>", re.I)
_LABEL = re.compile(r"(?<!\*)\*\*([^\s*<>\[\]\\][^*<>\[\]\\\n]{0,48}[：。！？）】])\*\*(?=\w)")


def _layout(text: str) -> str:
    """Keep a note below a table out of its last row, including with missing blank lines."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    result = []
    fence = ""
    width = 0
    for i, line in enumerate(lines):
        stripped = line.strip()
        if fence:
            if stripped.startswith(fence) and not stripped.strip(fence[0]):
                fence = ""
        elif match := _FENCE.match(line):
            fence = match[1]
            width = 0
        elif "|" in line and i + 1 < len(lines) and _SEPARATOR.fullmatch(lines[i+1]):
            if result and result[-1].strip():
                result.append("")
            width = len(_PIPE.split(stripped.strip("|")))
        elif width:
            if "|" not in line:
                if stripped:
                    result.append("")
                width = 0
            elif not _SEPARATOR.fullmatch(line):
                # An unescaped pipe in prose must not cause loss of trailing cells.
                cells = _PIPE.split(stripped.removeprefix("|").removesuffix("|"))
                if len(cells) > width:
                    line = "|" + "|".join(cells[:width-1] + [r"\|".join(cells[width-1:])]) + "|"
        result.append(line)
    return "\n".join(result)


def _annotation(state, silent):
    # Existing reports use <small> for attributed links and <br> in table cells.
    match = _SAFE_TAG.match(state.src, state.pos)
    if not match:
        return False
    if not silent:
        token = state.push("html_inline", "", 0)
        token.content = match[0].lower()
    state.pos = match.end()
    return True


def _cjk_label(state, silent):
    # CommonMark doesn't close **风险：** followed immediately by a Chinese word.
    # Keep the label a text token so escaping still belongs to the renderer.
    match = _LABEL.match(state.src, state.pos)
    if not match:
        return False
    if not silent:
        state.push("strong_open", "strong", 1)
        state.push("text", "", 0).content = match[1]
        state.push("strong_close", "strong", -1)
    state.pos = match.end()
    return True


def _parser():
    from markdown_it import MarkdownIt

    parser = MarkdownIt("commonmark", {"html": False, "breaks": True})
    parser.enable("table").disable("image")
    parser.inline.ruler.before("autolink", "report_note", _annotation)
    parser.inline.ruler.before("emphasis", "report_label", _cjk_label)
    return parser


def render_report(text: str) -> str:
    """One local rendering path for archived reports and API previews."""
    try:
        parser = _parser()
        env = {}
        tokens = parser.parse(_layout(text), env)
        section = 0
        for i, token in enumerate(tokens):
            if token.type == "heading_open":
                section += 1
                token.attrSet("id", f"report-section-{section}")
                if token.tag == "h1" and section > 1:
                    token.tag = tokens[i+2].tag = "h2"
            elif token.type == "table_open":
                token.attrSet("class", "reader-table")
            elif token.type == "inline":
                for child in token.children or []:
                    if child.type == "link_open":
                        child.attrSet("rel", "noreferrer noopener")
        return parser.renderer.render(tokens, parser.options, env)
    except Exception as exc:
        # Never interpolate Markdown, raw HTML, or report text into logs.
        log.warning("Report renderer fallback (%s)", type(exc).__name__)
        return '<pre class="report-plain">' + escape(text) + "</pre>"

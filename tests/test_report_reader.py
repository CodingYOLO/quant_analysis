"""Report center read path. No startup hooks, report generation or network."""
import asyncio
import re
import shutil
import subprocess
from types import SimpleNamespace

from fastapi import HTTPException
from starlette.requests import Request
import pytest

from app.web import main, report_reader


def test_packed_table_with_trailing_note_and_multiple_headers():
    raw = "# 标题\r\n## 对照\r\n说明\n|代码|备注|\n|---|---|\n|甲|一|二|\n风险提示\n# 复核\n- 结论"
    out = main._render_markdown(raw)
    assert '<table class="reader-table">' in out
    assert "<td>一|二</td>" in out
    assert "</table>\n<p>风险提示</p>" in out
    assert '<h2 id="report-section-3">复核</h2>' in out
    assert "<li>结论</li>" in out


def test_markdown_is_inert_except_for_attribution_and_breaks():
    html = report_reader.render_report(
        '<script>alert(1)</script>\n<img src=x onerror=bad()>\n'
        '[点此](javascript:bad)\n![外链](https://example.org/pixel)\n'
        '<small>[来源](https://example.org)</small><br/>说明<small onclick="bad()">'
    )
    assert "<script" not in html and "<img" not in html and 'href="javascript:' not in html
    assert '<small><a href="https://example.org" rel="noreferrer noopener">来源</a></small><br/>' in html
    assert "<small onclick" not in html


def test_fences_and_escaped_pipes():
    raw = "~~~\n表头|数据\n---|---\n甲|乙\n尾注\n~~~\n\n维度|说明\n---|---\n一|甲\\|乙\n二|丙"
    out = report_reader.render_report(raw)
    assert out.count("<table") == 1
    assert "甲|乙\n尾注" in out and "<td>甲|乙</td>" in out
    assert "<td>丙</td>" in out


def test_cjk_label_followed_by_text_and_literal_code():
    html = report_reader.render_report("**关注：**次日确认\n`**风险：**条件`")
    assert "<strong>关注：</strong>次日确认" in html
    assert "<code>**风险：**条件</code>" in html


def test_safe_fallback(monkeypatch, caplog):
    def missing():
        raise ImportError("private-example")
    monkeypatch.setattr(report_reader, "_parser", missing)
    raw = "<a>private-example</a>\n段落"
    assert main._render_markdown(raw) == '<pre class="report-plain">&lt;a&gt;private-example&lt;/a&gt;\n段落</pre>'
    assert "private-example" not in caplog.text


def request():
    return Request(dict(type="http", path="/", headers=[], method="GET", query_string=b"", app=main.app))


@pytest.mark.parametrize("name,label", [
    ("20260203","选股报告"), ("20260203_1615_post","盘后复盘"), ("20260203_0930_pre","盘前快讯"),
    ("20260203_1200_mid","盘中快讯"), ("20260203_0815_poolcheck","选股池盘前体检"),
    ("20260201_2100_digest_preview","下周前瞻"), ("20260201_1000_digest_daily","消息面复盘")])
def test_historical_detail_read_only(monkeypatch, tmp_path, name, label):
    monkeypatch.setattr(main, "get_settings", lambda: SimpleNamespace(report_dir=tmp_path))
    doc = tmp_path / (name+".md")
    md = "# 日报\n## 结论\n**重点**\n下一行\n## 依据\n> 提示"
    doc.write_text(md, encoding="utf-8")
    stamp = doc.stat().st_mtime_ns
    response = asyncio.run(main.view_report(request(), name, "local"))
    text = response.body.decode()
    assert response.status_code == 200 and main._render_markdown(md) in text
    assert "<b>"+label+"</b>" in text and 'id="report-index"' in text
    assert '<strong>重点</strong><br' in text and "window.print()" in text
    assert doc.stat().st_mtime_ns == stamp and doc.read_text(encoding="utf-8") == md


def test_errors_unchanged(monkeypatch, tmp_path):
    monkeypatch.setattr(main, "get_settings", lambda: SimpleNamespace(report_dir=tmp_path))
    for name, status in (("../unsafe",400),("missing",404)):
        with pytest.raises(HTTPException) as error:
            asyncio.run(main.view_report(request(), name, "local"))
        assert error.value.status_code == status


def test_rendered_reader_scripts_and_preview():
    env = main.templates.env
    reader = env.get_template("report.html").render(share_mode=True, date="20260203", html_body="")
    center = env.get_template("index.html").render(share_mode=True, groups=[], total=0)
    for html in (reader, center):
        assert "function prepareReport(" in html and "async function exportReport(" in html
        assert "@media print" in html and "overflow-x:auto" in html
        if shutil.which("node"):
            scripts = re.findall(r"<script>(.*?)</script>", html, flags=re.S)
            assert scripts
            subprocess.run(["node","--check"], input="\n".join(scripts), check=True, text=True)
    assert "prepareReport(document.getElementById('result-body'))" in center

"""Offline multipart messages only. No delivery, mailbox access or report generation."""
from email import message_from_string
from email.policy import default
from unittest.mock import MagicMock

import pytest

from app.notify import notifier, report_mail

REPORT = """# 试排
> **今日一句话摘要：**检查分段

### 市场温度计
| 指标 | 数值 | 评分 | 解读 |
|---|---:|---|---|
| 参与 | -1.22% | 6/20 | 待确认 |
**风险：**看条件

### 热门方向
| 板块 | 涨幅 | 资金 | 趋势 | 示例 | 催化 |
|---|---|---|---|---|---|
| 示例行业 | +1% | -4.55亿 / +9亿 | 分化 | 示例一<br>示例二 | 披露 [来源](https://example.org/a?x=1&y=2) |
| 示例行业乙 | — | | 未核实 | **示例(代码)**说明 | 首段 | 末段 |
"""


def test_cards_keep_numbers_links_and_boundary():
    plain, html = report_mail.render_alternatives(REPORT)
    for value in (plain, html):
        assert all(s not in value for s in ["|---", "###", "**", "<table"])
        for x in ("-1.22%", "6/20", "-4.55亿 / +9亿", "示例二", "末段", "看条件"):
            assert value.count(x) == 1
        assert value.count("催化") == 2
    assert "来源 (https://example.org/a?x=1&y=2)" in plain
    assert "资金　—" in plain and "示例一\n示例二" in plain
    assert 'href="https://example.org/a?x=1&amp;y=2"' in html
    assert "<strong>示例(代码)</strong>说明" in html
    assert "overflow-wrap:anywhere" in html and '<style' not in html
    assert "【市场温度计】" in plain


def test_markup_does_not_load_remote_images_or_scripts():
    text = ('<script>run()</script> ![x](https://example.org/tracker) '
            '[x](javascript:alert(0)) [url](//example.org/a) [file](file:///etc/passwd)')
    _, html = report_mail.render_alternatives(text)
    assert not any(t in html for t in ('<img', '<script>', 'src=', 'href='))
    assert "&lt;script&gt;" in html


def test_empty_table_and_lists():
    plain, html = report_mail.render_alternatives("甲 | 乙\n---|---\n\n3. 甲\n4. 乙\n\n```\n**原文**\n```")
    assert "无明细" in plain and "3. 甲" in plain and "4. 乙" in plain
    assert "**原文**" in html and "pre-wrap" in html


def test_parser_failure_escaped(monkeypatch, caplog):
    def fail():
        raise ValueError("private-error")
    monkeypatch.setattr(report_mail.report_reader, "_parser", fail)
    plain, html = report_mail.render_alternatives("# 标题\n<script>secret</script>")
    assert "标题" in plain and "&lt;script&gt;" in html and "<script>" not in html
    assert "private-error" not in caplog.text and "secret" not in caplog.text


@pytest.mark.parametrize("port", [465, 587])
def test_email_transport_uses_both_new_bodies(monkeypatch, port):
    transport = MagicMock()
    monkeypatch.setattr(notifier.smtplib, "SMTP_SSL", transport)
    monkeypatch.setattr(notifier.smtplib, "SMTP", transport)
    user = "test" + "@" + "invalid"
    assert notifier.EmailNotifier("invalid", port, user, "", user).send("标题", REPORT)
    smtp = transport.return_value.__enter__.return_value
    assert smtp.sendmail.call_count == 1
    assert smtp.starttls.call_count == int(port == 587)
    msg = message_from_string(smtp.sendmail.call_args.args[2], policy=default)
    assert msg["Subject"] == "标题"
    assert msg.get_content_type() == "multipart/alternative"
    parts = list(msg.iter_parts())
    assert [x.get_content_type() for x in parts] == ["text/plain", "text/html"]
    assert [x.get_content() for x in parts] == list(report_mail.render_alternatives(REPORT))

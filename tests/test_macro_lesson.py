"""Classroom regression. Synthetic metrics, isolated database, no external model calls."""
import json

import pytest

from app.macro import explain, registry, service, store

DAYS = ["20240603", "20240604", "20240605", "20240606", "20240607", "20240610", "20240611"]
DAY = DAYS[-1]


def seed():
    registry.sync_to_db()
    rows = []
    for i, day in enumerate(DAYS):
        for code, val in dict(fdr007=2-i/100, shibor_3m=2, margin_balance=100+i,
                              margin_buy_ratio=10, median_ret=-0.5, turnover_total=1000+i*10,
                              adv_dec_ratio=0.5, usdcnh=7, fr007=2.1).items():
            if not i and code in explain.LAGGED:
                continue
            rows.append(dict(code=code, value=val, trade_date=day, is_stale=0,
                             as_of=DAYS[i-1] if code in explain.LAGGED else day,
                             source="akshare:repo_rate_hist" if code in explain.RATES else "test"))
    store.upsert_daily(rows)


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "db_path", lambda: tmp_path/"test.db")
    seed()
    monkeypatch.setattr("app.llm.client.LLMClient", lambda: pytest.fail("unexpected model request"))


def lesson():
    return dict(steps=["像租车要付租金。", "银行周转要支付利息。"],
                counter="如果借款需求很小，价格下降也可能少人借。")


def model_reply(payload):
    return json.dumps({k: lesson() for k in json.loads(payload)["主题"]}, ensure_ascii=False), "test"


def test_same_facts_as_panel(db):
    panel = service.build_panel(DAY)
    facts = explain._lesson_facts(DAY)
    assert set(explain._questions(facts)) == {"bank", "credit", "market", "fx"}
    assert not set(facts).intersection(registry.REPO_EXTRA)
    for k, f in facts.items():
        row = panel["liquidity"]["metrics"][k]
        assert (f["value"], f["as_of"], f["change"]) == (row["value"], row["as_of"], row["delta"]["5"])
    assert facts["fdr007"]["change"] == -5
    assert facts["margin_balance"]["as_of"] == DAYS[-2]
    assert facts["turnover_total"]["change"] == 50
    assert explain._lesson_facts(DAYS[3])["fdr007"]["change"] is None
    prompt = explain._build_llm_input(DAY)
    assert "FDR007" in prompt and "-5 BP" in prompt
    assert all(k.upper() not in prompt for k in registry.REPO_EXTRA)
    assert "source_run_id" not in prompt and "test" not in prompt


@pytest.mark.parametrize("field, value", [("as_of", "20990101"), ("is_stale", 1), ("source", "other")])
def test_ineligible_inputs_do_not_block_other_lessons(db, field, value, monkeypatch):
    with store._conn() as con:
        con.execute(f"UPDATE macro_daily SET {field}=? WHERE trade_date=? AND code='fdr007'", (value, DAY))
    monkeypatch.setattr(explain, "_call_llm", model_reply)
    doc = json.loads(explain.daily_explain(DAY)["text"])
    assert "fdr007" not in doc["facts"]
    assert "bank" not in doc["lessons"] and "market" in doc["lessons"]


def test_no_future_or_empty_day_request(db):
    assert not explain.daily_explain("2000-01-01")["ok"]
    assert not explain.daily_explain("oops")["ok"]
    with store._conn() as con:
        con.execute("UPDATE macro_daily SET is_stale=1")
    assert not explain.daily_explain(DAY)["ok"]


def test_cache_single_request_and_preserved_other_fields(db, monkeypatch):
    store.upsert_summary(DAY, "keep-a", "keep-b", "keep-c", "old")
    with store._conn() as con:
        con.execute("UPDATE macro_summary SET explain='旧讲解' WHERE trade_date=?", (DAY,))
    assert explain.daily_explain(DAY)["text"] == "旧讲解"
    calls = []

    def generate(prompt):
        calls.append(prompt)
        raw, model = model_reply(prompt)
        return "\x60\x60\x60json\n"+raw+"\n\x60\x60\x60", model

    monkeypatch.setattr(explain, "_call_llm", generate)
    res = explain.daily_explain(DAY, True)
    assert res["ok"] and not res["cached"]
    assert json.loads(res["text"])["date"] == DAY
    assert explain.daily_explain(DAY)["cached"]
    assert service.build_panel(DAY)["explain_cached"] == res["text"]
    row = store.read_summary(DAY)
    assert (row["liquidity"], row["flow"], row["external"]) == ("keep-a", "keep-b", "keep-c")
    assert len(calls) == 1


@pytest.mark.parametrize("bad", ["", "{}", "incomplete", "建议加仓并抄底", "概率达到99%", "<img src=x>",
                                "价格必涨请放心", "只有四字"])
def test_invalid_rewrite_preserves_cache(db, monkeypatch, bad):
    monkeypatch.setattr(explain, "_call_llm", model_reply)
    old = explain.daily_explain(DAY)["text"]
    def broken(payload):
        rows = json.loads(model_reply(payload)[0])
        rows["bank"]["steps"][1] = bad
        return json.dumps(rows), "test"
    monkeypatch.setattr(explain, "_call_llm", broken)
    assert not explain.daily_explain(DAY, True)["ok"]
    assert store.read_summary(DAY)["explain"] == old


def test_failure_and_same_day_revision(db, monkeypatch):
    def fail(payload):
        raise RuntimeError("do not display")
    monkeypatch.setattr(explain, "_call_llm", fail)
    assert "do not display" not in str(explain.daily_explain(DAY))

    def update(payload):
        with store._conn() as con:
            con.execute("UPDATE macro_daily SET value=value+1 WHERE trade_date=? AND code='turnover_total'", (DAY,))
        return model_reply(payload)
    monkeypatch.setattr(explain, "_call_llm", update)
    assert not explain.daily_explain(DAY)["ok"]
    assert not store.read_summary(DAY)


def test_teaching_terms_and_date_checks(db):
    assert not explain.daily_explain("2024-02-31")["ok"]
    assert not explain.daily_explain("20240-610")["ok"]
    doc = {"bank": lesson()}
    facts = {"fdr007": {"value": 2, "change": 0}}
    doc["bank"]["steps"][1] = "先看FDR007的方向，再看成交金额。"
    parsed = explain._ground_lessons(json.dumps(doc, ensure_ascii=False), facts)
    assert "七天" in parsed["bank"]["steps"][1]
    doc["bank"]["steps"].pop()
    assert explain._ground_lessons(json.dumps(doc), facts) is None
    assert explain._ground_lessons('{"bank":null}', facts) is None
    assert explain._ground_lessons("{}", facts) is None
    assert explain._ground_lessons('{"bank":', facts) is None


@pytest.mark.parametrize("ratio, words", [(.5, "下跌家数更多"), (1, "涨跌家数相同"),
                                          (1.5, "上涨家数更多"), (None, "涨跌家数比缺测")])
def test_ratio_and_median_are_different(ratio, words):
    facts = {"turnover_total": {"change": 3}, "adv_dec_ratio": {"value": ratio},
             "median_ret": {"value": -0.2}}
    draft = lesson()
    draft["check"] = "涨跌家数比转负"
    draft["read"] = "伪造结论"
    draft["steps"].append("错误的必要条件")
    result = explain._ground_lessons(json.dumps({"market": draft}), facts)["market"]
    assert words in result["read"] and "中位数为负" in result["read"]
    assert "大于 1" in result["check"] and "高于 0" in result["check"]
    assert "转负" not in str(result) and "错误的" not in str(result)
    draft["steps"][0] = "涨跌家数比转负说明下跌多"
    assert explain._ground_lessons(json.dumps({"market": draft}), facts) is None


def test_credit_requires_repayments():
    facts = {"margin_balance": {"change": -1}, "margin_buy_ratio": {"change": 1}}
    result = explain._ground_lessons(json.dumps({"credit": lesson()}), facts)["credit"]
    assert "买入占比升高" in result["read"] and "余额降低" in result["read"]
    assert "偿还金额" in result["counter"]


def test_class_generation_client_contract(db, monkeypatch):
    from app.llm import client
    received = []

    class TestClient:
        def chat(self, **kw):
            received.append(kw)
            return model_reply(kw["messages"][1]["content"])[0]

    monkeypatch.setattr(client, "LLMClient", TestClient)
    assert explain.daily_explain(DAY)["ok"]
    assert len(received) == 1
    options = received[0]
    assert options["task_type"] == "flash" and options["extra_body"]["thinking"]["type"] == "disabled"
    assert "缺失不填零" in options["messages"][0]["content"]


def browser_cases():
    """Render the isolated test harness to stdout. Run with PYTHONPATH=. from repository root."""
    import tempfile
    from html import escape
    from pathlib import Path
    from jinja2 import Environment, FileSystemLoader

    here = Path(__file__).resolve().parent
    with tempfile.TemporaryDirectory() as directory, pytest.MonkeyPatch.context() as patch:
        patch.setattr(store, "db_path", lambda: Path(directory)/"class.db")
        patch.setattr(explain, "_call_llm", model_reply)
        seed()
        panel = service.build_panel(DAY)
        saved = explain.daily_explain(DAY)
        assert saved["ok"]
    template = Environment(loader=FileSystemLoader(here.parent/"app/web/templates"), autoescape=True)
    page = template.get_template("macro.html").render(page="macro")
    fixtures = "const panel="+json.dumps(panel)+";const saved="+json.dumps(saved)+";"
    harness = fixtures+(here/"macro_lesson_cases.js").read_text()
    page = page.replace("</head>", "<script>"+harness+"</script></head>")
    widths = (320, 360, 375, 390, 430, 490, 491, 720, 768, 820, 821, 980, 1024, 1280, 1440, 1792)
    frames = "".join(f'<iframe height="1600" width="{width}" srcdoc="{escape(page)}"></iframe>'
                     for width in widths)
    return ('<!doctype html><meta charset="utf-8"><body>'+frames+
            """<script>setTimeout(()=>document.body.dataset.result=Array.from(
            document.querySelectorAll('iframe'),f=>f.contentDocument.body.dataset.result||'not run'
            ).join(','),3000)</script></body>""")


if __name__ == "__main__":
    print(browser_cases())

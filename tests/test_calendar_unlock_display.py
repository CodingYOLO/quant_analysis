"""只使用临时日历与离线样本，独立于生产同步。"""
import pandas as pd
import pytest

from app.macro import store
from app.macro.calendar_seed import _unlock_summary


@pytest.fixture
def calendar(tmp_path, monkeypatch):
    monkeypatch.setattr(store, "db_path", lambda: tmp_path / "macro.db")
    store.init_db()
    return store


def event(title, **kwargs):
    return dict({"event_date": "20241220", "event_type": "float_release",
                 "region": "CN", "title": title, "note": "历史记录"}, **kwargs)


def sample(price):
    df = pd.DataFrame([
        ("A", "20241220", "甲", 2e8), ("A", "2024-12-20", "甲", 2e8),
        ("A", "20241220", "乙", 3e8), ("B", "20241220", "丙", 1e8),
        ("C", "20241220", "丁", 2e8), ("D", "20240231", "戊", 9e8),
    ], columns=["ts_code", "float_date", "holder_name", "float_share"])
    return _unlock_summary(df, {"A": price, "B": 1, "D": 1}, {}, "20241219", 1)


def test_repricing_idempotent_and_top_by_stock(calendar):
    for price in [2, 3, 2]:
        rows = sample(price)
        assert len(rows) == 1
        calendar.upsert_calendar(rows)
        shown = calendar.read_calendar("20241220", "20241220")
        assert len(shown) == 1
        assert f"约{5 * price + 1}亿元" in shown[0]["note"]
        assert "缺1笔" in shown[0]["note"] and "居前 A、B" in shown[0]["note"]
    with calendar._conn() as con:
        assert con.execute("SELECT COUNT(*) FROM macro_calendar").fetchone()[0] == 1


def test_keep_old_rows_but_show_only_dated_valuation(calendar):
    old = [event(f"大额解禁≈{i}亿") for i in range(100, 125)]
    calendar.upsert_calendar(old)
    first = calendar.read_calendar("20241220", "20241220")
    assert len(first) == 1 and "无法确认" in first[0]["note"]
    calendar.upsert_calendar(sample(2))
    calendar.upsert_calendar([event("大额解禁≈999亿")])
    shown = calendar.read_calendar("20241220", "20241220")
    assert len(shown) == 1 and "按20241219" in shown[0]["note"]
    with calendar._conn() as con:
        assert con.execute("SELECT COUNT(*) FROM macro_calendar").fetchone()[0] == 27


def test_do_not_merge_unrelated_or_manual(calendar):
    rows = [event("大额解禁≈121亿", is_manual=1), event("大额解禁≈122亿"),
            event("大额解禁≈123亿", event_date="20241221"), event("其他解禁"),
            event("大额解禁≈122亿", event_type="meeting"), event("大额解禁≈124亿", region="HK")]
    calendar.upsert_calendar(rows)
    calendar.upsert_calendar([event("大额解禁≈121亿", note="不可覆盖")])
    found = calendar.read_calendar("20241220", "20241221")
    assert len(found) == 6
    assert next(x for x in found if x["is_manual"])["note"] == "历史记录"
    assert any("计价日未记录" in x["note"] for x in found)
    assert len(calendar.read_calendar("20241221", "20241221")) == 1

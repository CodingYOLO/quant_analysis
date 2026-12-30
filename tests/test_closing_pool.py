"""Offline close-batch safeguards. Never call a provider or notification service."""
import sqlite3
from datetime import datetime
from types import SimpleNamespace

import pandas as pd
import pytest
from click.testing import CliRunner

from app import run
from app.data import composite_provider
from app.nodes import a_market_gate as gate, c_stock_selection as selection
from app.nodes import d_risk_debate as debate, e_report as report
from app.nodes.closing_review import flow_reading
from app.notify.report_mail import render_alternatives
from app.state import MarketRegime, PipelineState
from app.strategy import closing_pool as mod, db, stock_pool as engine
from app.strategy.closing_pool import ClosingPool, Pending, digest, prior_test

TD = "20250312"
NOW = datetime(2025, 3, 12, 20, tzinfo=mod.SHANGHAI)
DAYS = ["20250305", "20250306", "20250307", "20250310", "20250311", TD]
NAMES = ["A", "B", "C"]


def forbidden(*args, **kwargs):
    pytest.fail("Unexpected model, data fetch, tracking, write or notification")


def row(code="A", score=82.0, confidence=.6, focus=True):
    item = dict.fromkeys(db._POOL_COLS, 1.0)
    item.update(ts_code=code, name="样本"+code, theme="测试", sources=["测试"],
                strategies=["pullback"], risk_flags=[], strategy_label="回踩", phase="观察",
                close=12.0, pct_chg=1, rps50=90, confidence=confidence, position_pct=.03,
                main_flow_1d=1., main_flow_3d=3., circ_mv_yi=100., reason=None,
                focus_score=score, is_focus=focus, risk_penalty=2., star=1, run_date=TD)
    return item


def _bar(i):
    return pd.DataFrame(dict(ts_code=NAMES, close=[7.+i]*3, high=15., low=8.,
                             pre_close=6.+i, vol=4. if i==5 else 10.))


@pytest.fixture
def batch(tmp_path, monkeypatch):
    settings = SimpleNamespace(cache_dir=tmp_path, report_dir=tmp_path,
                               notify_channel="none", max_candidates=2)
    for module in (selection, run, report, db):
        monkeypatch.setattr(module, "get_settings", lambda: settings)
    monkeypatch.setattr(db, "_get_db_path", lambda: tmp_path / "strategy.db")
    db.init_db()
    frame = pd.DataFrame(dict(ts_code=NAMES, close=12., ma5=[10., 12., None],
                              ma20=11., roe=7., comment_score=90., consec_inflow=5))
    archive = SimpleNamespace(versions={tmp_path/"input": (1, 2)}, check=lambda: None)
    monkeypatch.setattr(mod, "factor_snapshot", lambda *a: (frame, {"modified_at_shanghai": "晚间"}, archive))
    monkeypatch.setattr(mod.v3_series, "calendar", lambda *a: (DAYS, {}))
    monkeypatch.setattr(mod, "money", lambda *a: pd.Series(1., index=NAMES))

    def table(a, folder, day, cols, *args):
        if folder == "tushare_daily_basic":
            return pd.DataFrame(dict(ts_code=NAMES, circ_mv=[1e5, 1e6, 4e6], turnover_rate=1.))
        return _bar(DAYS.index(day))

    monkeypatch.setattr(mod, "fixed_table", table)
    for module, key in ((run, "get_notifier"), (run, "LLMClient"), (run, "_backfill_forward_tracking"),
                        (selection, "_data_ready"), (selection, "_ensure_wide"),
                        (engine, "generate_reasons"), (report, "_track_candidates"),
                        (report, "_append_llm_review"), (debate, "_llm_debate")):
        monkeypatch.setattr(module, key, forbidden)
    for module in (selection, debate, gate, composite_provider):
        monkeypatch.setattr(module, "CompositeProvider", lambda: object())
    monkeypatch.setattr(selection, "_enrich_factors", lambda *a: {})
    monkeypatch.setattr(selection, "_news_guard_map", lambda *a: {})
    monkeypatch.setattr(report, "_append_tracking_section", lambda *a: None)
    return ClosingPool.load(tmp_path, TD, NOW)


def commit(batch, rows):
    batch.stats.update(signals=20, label="震荡", matched=10, excluded=1, qualified=len(rows))
    if rows:
        db.save_pool(TD, rows)
    batch.store(rows)
    _, meta = batch.verified()
    return PipelineState(trade_date=TD, closing={"batch": digest(meta), "meta":meta},
                         market_regime=MarketRegime(label="震荡", can_open=True))


def use_batch(batch, monkeypatch):
    monkeypatch.setattr(ClosingPool, "load", lambda *a: batch)


def test_missing_batch_stops_before_pipeline(batch, monkeypatch):
    use_batch(batch, monkeypatch)
    db.save_pool(TD, [row()])
    monkeypatch.setattr(run, "build_graph", forbidden)
    result = CliRunner().invoke(run.cli, ["run", "--verified-close", "--date", TD])
    assert result.exit_code == 1 and "待补数据" in result.output
    assert not (batch.cache/f"{TD}.md").exists()


def test_missing_factor_partition_and_column_stop_before_write(batch, monkeypatch):
    monkeypatch.setattr(mod, "factor_snapshot", lambda *a: (_ for _ in ()).throw(ValueError()))
    with pytest.raises(Pending, match="v45"):
        ClosingPool.load(batch.cache, TD, NOW)
    monkeypatch.setattr(mod, "factor_snapshot", lambda *a: (pd.DataFrame({"ts_code":NAMES}), {}, None))
    with pytest.raises(Pending, match="缺少评分"):
        ClosingPool.load(batch.cache, TD, NOW)
    assert not batch.path.exists()


@pytest.mark.parametrize("day,now", [(TD, NOW.replace(hour=14)), (DAYS[-2], NOW)])
def test_wrong_session(batch, day, now):
    with pytest.raises(Pending):
        ClosingPool.load(batch.cache, day, now)


def test_missing_individual_is_not_zero_and_zero_is_valid(batch):
    batch.frame.loc["A", "roe"] = None
    batch.frame.loc["B", "comment_score"] = 0
    rows = batch.enrich([row("A"), row("B")])
    assert [r["ts_code"] for r in rows] == ["B"] and rows[0]["comment_score"] == 0
    assert batch.stats["excluded"] == 1
    with pytest.raises(Pending):
        batch.enrich([row("A")])


@pytest.mark.parametrize("key", ["today", "prior2", "close", "consec_inflow"])
def test_mixed_input_aborts(batch, key):
    batch.frame.loc["A", key] = 1 if key == "consec_inflow" else 0.1
    with pytest.raises(Pending):
        batch.enrich([row()])


def test_verified_skip_and_partial_cache(batch, monkeypatch):
    use_batch(batch, monkeypatch)
    commit(batch, [row()])
    runner = CliRunner()
    args = ["stock-pool", "--date", TD, "--verified-close", "--skip-if-fresh"]
    assert "跳过计算" in runner.invoke(run.cli, args).output
    batch.stats["inputs"] = "changed"
    monkeypatch.setattr(selection, "_data_ready", lambda *a: (False, "blocked"))
    assert "未发现同一批" in runner.invoke(run.cli, args).output


def test_rewrite_same_day_invalidates_and_reason_does_not(batch):
    state = commit(batch, [row()])
    with sqlite3.connect(batch.cache/"strategy.db") as conn:
        conn.execute("UPDATE stock_pool SET reason='更新理由'")
    assert batch.verified(state.closing["batch"])[0][0]["ts_code"] == "A"
    db.save_pool(TD, [row("B")])
    with pytest.raises(Pending):
        batch.verified()


def test_empty_proven_and_stale_empty_rejected(batch, monkeypatch):
    use_batch(batch, monkeypatch)
    state = selection.node_stock_selection(commit(batch, []))
    assert "未达60分" in report._build_report(state)
    db.save_pool(TD, [row()])
    with pytest.raises(Pending):
        batch.store([])


def test_eligibility_and_veto_distinct(batch, monkeypatch):
    use_batch(batch, monkeypatch)
    state = selection.node_stock_selection(commit(batch, [row(focus=False)]))
    assert "无重点资格" in report._build_report(state)
    state = selection.node_stock_selection(commit(batch, [{**row(), "name":"ST样本"}]))
    state = debate.node_risk_debate(state)
    assert "均被否决" in report._build_report(state)
    assert "名称含ST" in report._build_report(state)


def test_report_same_rank_no_rewrite_no_red_plan(batch, monkeypatch):
    use_batch(batch, monkeypatch)
    state = commit(batch, [row("C", 65, .99), row("B", 82, .87), row()])
    monkeypatch.setattr(engine, "build_stock_pool", forbidden)
    monkeypatch.setattr(report, "_save_report", forbidden)
    monkeypatch.setattr(selection, "_news_guard_map", lambda *a: {"A":{"red":["调查"]}})
    state = selection.node_stock_selection(state)
    assert [c.code for c in state.candidates] == ["A", "B"]
    assert state.candidates[0].trade_plan.position_pct == 0
    assert state.closing["evidence"]["B"]["rank"] == 1
    state.debate = {"passed": 2, "vetoed": 0}
    state = report.node_report(state)
    assert "待确认1只，限观察1只" in state.report_md
    assert "调查" in state.report_md and "买入价" not in state.report_md
    assert "缩量触线收回" in state.report_md
    plain, html = render_alternatives(state.report_md)
    assert "###" not in plain and "<pre" not in html and "同批比较" in html


def test_closed_gate_and_market_denominators(batch, monkeypatch):
    use_batch(batch, monkeypatch)
    state = commit(batch, [row(focus=False)])
    state.market_regime.can_open = False
    assert state.closing["meta"]["ma5"] == {"n":2, "above":1}
    state = selection.node_stock_selection(state)
    assert state.candidates[0].trade_plan.position_pct == 0
    state.debate = {"passed": 1, "vetoed": 0}
    assert "仅观察1只" in report._build_report(state)


def test_incomplete_review_never_says_vetoed(batch, monkeypatch):
    use_batch(batch, monkeypatch)
    state = selection.node_stock_selection(commit(batch, [row()]))
    state.candidates = []
    with pytest.raises(Pending):
        report._build_report(state)


@pytest.mark.parametrize("low,close,vol,label", [(11,12,3,"未触及"), (8,8.5,4,"收盘失守"),
                                                  (8,9,4,"未收回上方"), (8,12,10,"未缩量")])
def test_prior_band_not_today(low, close, vol, label):
    bars = [_bar(i).set_index("ts_code") for i in range(6)]
    bars[-1].loc["A", ["low", "close", "vol"]] = [low, close, vol]
    assert label in prior_test(bars, "A")["label"]
    bars[-1].loc["A", "pre_close"] = 50.
    assert prior_test(bars, "A") is None


@pytest.mark.parametrize("nets,label", [([-1,-1,-1,-1,.1],"五日累计仍为负"),
                                         ([1,1,1,-2,-1],"净流出收窄，仍为负"),
                                         ([1,1,1,1,-1],"由正转负"), ([1,1,1,1,0],"净额为零")])
def test_flow_signs(nets, label):
    assert label in flow_reading(nets, 1)


def test_producer_real_scoring_and_sql_roundtrip(batch, monkeypatch):
    signals = pd.DataFrame([{**row(c), "industry":"同组", "breakout":True, "is_pullback":True,
                             "popular":True, "rev_form":True, "amount_yi":10.,
                             "vol_ratio":1.6, "rps50":98., "dist_high":-20.}
                            for c in NAMES]).set_index("ts_code")
    monkeypatch.setattr(engine, "build_signal_table", lambda *a: signals)
    monkeypatch.setattr(engine, "_hot_themes", lambda *a: {"同组":80.})
    monkeypatch.setattr(engine, "_theme_win_rates_safe", lambda: {})
    monkeypatch.setattr(engine, "_zhaban_premium_warn", lambda *a: False)
    monkeypatch.setattr(engine, "_recent_block_discount", lambda *a, **kw: {})
    monkeypatch.setattr(engine, "_recent_trade_dates", lambda *a: [])
    monkeypatch.setattr(engine, "_enrich_from_factor_table", forbidden)
    batch.frame.loc["A", "comment_score"] = None
    results = engine.build_stock_pool(TD, object(), closing=batch)
    rows, meta = batch.verified()
    assert meta["excluded"] == 1 and meta["matched"] == 3
    assert len(rows) == len(results) == 2 and rows[0]["focus_score"] >= 60
    assert [r["ts_code"] for r in rows] == ["B","C"]


def test_market_gate_reuses_verified_breadth(batch, monkeypatch):
    state = commit(batch, [row()])
    provider = SimpleNamespace(get_daily=lambda td: pd.DataFrame({"ts_code":NAMES, "pct_chg":[1,-1,0]}),
                               get_stock_basic=lambda: None, get_daily_basic=lambda td: None)
    monkeypatch.setattr(gate, "CompositeProvider", lambda: provider)
    monkeypatch.setattr(gate, "_calc_pct_above_ma", forbidden)
    monkeypatch.setattr(gate, "_estimate_consecutive_high", lambda *a: 1)
    monkeypatch.setattr(gate, "_calc_index_ma_status", lambda *a: (False, False))
    monkeypatch.setattr(gate, "_north_amounts", lambda *a: (None, None))
    regime = gate.node_market_gate(state).market_regime
    assert regime.pct_above_ma5 == .5 and regime.pct_above_ma20 == 1.


@pytest.mark.parametrize("switch", [False, True])
def test_cli_verified_graph_no_double_save_or_track(batch, monkeypatch, switch):
    from app import graph
    use_batch(batch, monkeypatch)
    initial = commit(batch, [row()])
    monkeypatch.setattr(run, "_backfill_forward_tracking", lambda *a: None)
    monkeypatch.setattr(graph, "node_theme_analysis", lambda state: state)
    monkeypatch.setattr(run, "_rewrite_run_info", forbidden)
    monkeypatch.setattr(engine, "build_stock_pool", forbidden)
    monkeypatch.setattr(debate, "_llm_debate", lambda *a, **kw: (["证据"],["反证"],"low",False,""))
    monkeypatch.setattr(run, "LLMClient", lambda: SimpleNamespace(
        get_daily_cost_summary=lambda: dict(input_tokens=0,output_tokens=0,estimated_cost_cny=0,calls=0)))
    saved = []

    def market(state):
        state.market_regime = initial.market_regime
        return state

    def save(td, text):
        saved.append(text)

    def review(state):
        result = report.node_report(state)
        if switch:
            db.save_pool(TD, [row("C")])
        return result

    monkeypatch.setattr(graph, "node_market_gate", market)
    monkeypatch.setattr(graph, "node_report", review)
    monkeypatch.setattr(report, "_save_report", save)
    result = CliRunner().invoke(run.cli, ["run","--verified-close","--date",TD,"--no-notify"])
    if switch:
        assert isinstance(result.exception, Pending) and not saved
    else:
        assert result.exit_code == 0, str(result.exception)
        assert len(saved) == 1 and "反证" in saved[0]


def test_missing_debate_never_approves(batch, monkeypatch):
    use_batch(batch, monkeypatch)
    monkeypatch.setattr(debate, "_llm_debate", lambda *a, **kw: ([], [], "medium", False, ""))
    state = selection.node_stock_selection(commit(batch, [row()]))
    state = debate.node_risk_debate(state)
    text = report._build_report(state)
    assert "仅观察1只" in text and "多空证据未齐" in text


def test_partial_receipt_and_replaced_files_do_not_skip(batch, monkeypatch):
    commit(batch, [row()])
    batch.path.write_text('{"version":', encoding="utf-8")
    with pytest.raises(Pending):
        batch.verified()
    monkeypatch.setattr(batch.archive, "check", lambda: (_ for _ in ()).throw(ValueError()))
    with pytest.raises(Pending):
        batch.store([row()])


def test_silent_provider_zero_cannot_be_a_genuine_empty_pool(batch):
    signals = pd.DataFrame([row()]).set_index("ts_code")
    signals["main_flow_1d"] = 0.
    with pytest.raises(Pending):
        batch.check_signals(signals)


def test_uncounted_review_cannot_appear_as_pass(batch, monkeypatch):
    use_batch(batch, monkeypatch)
    state = selection.node_stock_selection(commit(batch, [row()]))
    with pytest.raises(Pending):
        report._build_report(state)

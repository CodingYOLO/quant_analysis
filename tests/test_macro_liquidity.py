"""All fixtures are synthetic. Actual acceptance is recorded separately."""
import json
from pathlib import Path
import re
import shutil
import subprocess
import math
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

from app.macro import explain as liq, registry, service, store
from app.macro.adapters.ak_rates import RepoRateAdapter


def dates(n=25):
    return pd.bdate_range(end="2026-12-29", periods=n).strftime("%Y%m%d").tolist()[::-1]


def records(days):
    result = {}
    for i, d in enumerate(days):
        prior = days[i+1] if i+1 < len(days) else None
        vals = dict(fdr007=1.3+i/100, fr007=1.4, fr001=1.28, fdr001=1.25,
                    fdr014=1.4, fr014=1.46+i/100, median_ret=-0.45, adv_dec_ratio=.71,
                    margin_balance=300+i, margin_buy_ratio=7+i/10, turnover_total=100 if i else 120,
                    shibor_3m=1.5, vix=20, usdcnh=7, limit_down_cnt=5)
        for code, value in vals.items():
            result[d,code] = dict(trade_date=d, code=code, value=value, is_stale=0,
                                  as_of=prior if code in liq.LAGGED else d,
                                  source=RepoRateAdapter.name if code in liq.RATES else 'fixture',
                                  source_run_id='sync_'+d)
    return result


def test_single_return_ignores_duplicate_conflicts_missing_and_nonfinite(monkeypatch):
    calls = []
    def fetch(**params):
        calls.append(params)
        df = pd.DataFrame([dict(date=d,FR001=1,FDR001=1,FR007=2,FDR007=v,FR014=3,FDR014=4)
                           for d,v in [('20261229',1),('20261229',1),('20261228',1),('20261228',2),
                                       ('20261225',math.inf),('20261230',1)]])
        return df
    monkeypatch.setitem(sys.modules,'akshare',SimpleNamespace(repo_rate_hist=fetch))
    pts = RepoRateAdapter().fetch('20261225','20261229')
    assert len(calls)==1 and len(pts)==11
    assert {p.code for p in pts if p.as_of=='20261229'}==set(liq.RATES)
    assert all(p.as_of in ('20261225','20261229') and math.isfinite(p.value) for p in pts)
    assert not registry.validate()
    assert all(m.direction==0 and m.weight==0 and m.max_carry_days==0
               for m in registry.METRICS if m.code in registry.REPO_EXTRA)


def test_different_directions_and_bp():
    ds=dates()
    r=liq.diagnose_liquidity(ds[0],ds,records(ds))
    assert r['paired']==3 and '未升' in r['title']
    assert [t['value'] for t in r['terms']]==[3,10,6]
    assert r['terms'][1]['delta']=={'1':1,'5':5,'20':20}
    assert r['terms'][2]['delta']['1']==-1
    assert r['metrics']['fdr007']['delta']['1']==-1
    assert r['metrics']['turnover_total']['vs20']==20
    assert r['metrics']['margin_buy_ratio']['as_of']==ds[1]
    assert r['terms'][1]['period']=='跨年'
    assert r['terms'][1]['typical'] is None
    assert any('有扩有缩' in s for s in r['notes'])
    assert any('杠杆参与减弱' in s for s in r['notes'])
    json.dumps(r,allow_nan=False)


@pytest.mark.parametrize("bad",[dict(is_stale=1),dict(as_of='20261230'),dict(source_run_id='other'),
                                dict(as_of='20261228'),dict(source='weighted'),dict(value=None),
                                dict(value=math.inf),dict(value=0),dict(source_run_id='')])
def test_never_mix_stale_or_mismatched_legs(bad):
    ds=dates()
    rows=records(ds)
    rows[ds[0],'fr007'].update(bad)
    r=liq.diagnose_liquidity(ds[0],ds,rows)
    assert r['paired']==2 and r['terms'][1]['value'] is None
    assert all(v is None for v in r['terms'][1]['delta'].values())
    assert any('暂不判断' in s for s in r['notes'])


def test_no_compressed_window_future_exposure_or_stale_margin():
    ds=dates()
    rows=records(ds)
    del rows[ds[6],'fr007']
    del rows[ds[12],'turnover_total']
    rows[ds[1],'margin_balance']['as_of']=ds[1]
    rows[ds[1],'margin_buy_ratio']['as_of']=ds[3]
    r=liq.diagnose_liquidity(ds[1],ds,rows)
    assert r['metrics']['turnover_total']['vs20'] is None
    assert r['metrics']['turnover_total']['vs5']==0
    assert all(r['metrics'][c]['value'] is None for c in liq.LAGGED)
    assert r['terms'][1]['delta']['5'] is None and r['terms'][1]['path'][-6] is None
    assert r['terms'][1]['value']==9 and r['days'][-1]==ds[1]
    assert not liq.diagnose_liquidity('20000101',ds,rows)['ok']


def test_calendar_and_seasonal_groups():
    ds=['20261229','20251229','20241227','20231229','20231121']
    rows=records(ds)
    t=liq.diagnose_liquidity(ds[0],ds,rows)['terms'][1]
    assert t['history_years']==3 and t['history_n']==3 and t['typical']==8
    assert liq._period('20260330',7)=='跨季'
    assert liq._period('20260531',1)=='跨月'
    assert liq._period('20261201',14)=='月内'


def test_real_panel_contract_and_secondary_failure(monkeypatch,tmp_path):
    monkeypatch.setattr(store,'db_path',lambda: tmp_path/'macro.db')
    registry.sync_to_db()
    ds=dates()
    store.upsert_daily(records(ds).values())
    before=service.build_panel()
    assert before['liquidity']['paired']==3
    prompt = liq._build_llm_input(ds[0])
    assert 'FDR007' in prompt
    assert all(code.upper() not in prompt for code in registry.REPO_EXTRA)
    assert all(registry.get(code).no_dist for code in registry.REPO_EXTRA)
    assert not (set(registry.REPO_EXTRA)&{c['code'] for l in before['layers'] for c in l['cards']})
    assert not service.build_panel('20000101')['ok']
    assert service.build_panel(ds[1])['liquidity']['terms'][1]['value']==9
    store.upsert_daily([dict(records(ds)[ds[0],'fr007'],value=1.42)])
    assert service.build_panel()['liquidity']['terms'][1]['value']==12
    monkeypatch.setattr(liq,'read_liquidity',lambda *args: 1/0)
    after=service.build_panel()
    assert after['ok'] and not after['liquidity']['ok']
    for k in ('thermo','layers','chain','anomalies','calendar'):
        assert before[k]==after[k]


def test_macro_page_template_and_scripts():
    from jinja2 import Environment, FileSystemLoader
    env=Environment(loader=FileSystemLoader(str(Path(__file__).parents[1]/'app/web/templates')))
    html=env.get_template('macro.html').render(page='macro')
    assert html.index('id="thermo"')<html.index('id="liq"')<html.index('id="anomalies"')
    js=next(x for x in re.findall(r'<script>(.*?)</script>',html,re.S) if 'renderLiquidity' in x)
    assert 'seq!==panelSequence' in js and 'Number.isFinite' in js
    if shutil.which('node'):
        subprocess.run(['node','--check','-'],input=js,text=True,check=True)


def test_incremental_sync_one_call_all_three_terms_without_rescoring(monkeypatch,tmp_path):
    """Exercise the existing sync+compute pipeline locally without a vendor connection."""
    from app.macro import sync, compute
    days=dates(8)[::-1]
    monkeypatch.setattr(store,'db_path',lambda: tmp_path/'macro.db')
    registry.sync_to_db()
    # Production has a pre-existing, scoreable FDR007 history. Seed that history
    # separately, then verify only one download is used for the incremental window.
    prior=dates(320)[8:]
    store.upsert_daily([dict(code='fdr007',trade_date=d,as_of=d,value=1.35+i/10000,
                             source=RepoRateAdapter.name) for i,d in enumerate(prior)])
    calls=[]
    def history(**params):
        calls.append(params)
        return pd.DataFrame([dict(date=day,FR001=1.24,FDR001=1.21,FR007=1.41,
                                 FDR007=1.35,FR014=1.6,FDR014=1.5) for day in days])
    monkeypatch.setitem(sys.modules,'akshare',SimpleNamespace(repo_rate_hist=history))
    monkeypatch.setattr(sync,"trading_days",lambda a,b:[d for d in days if a<=d<=b])
    report=sync.run(days[0],days[-1],codes=set(liq.RATES))
    assert len(calls)==1 and set(report.ok)==set(liq.RATES) and not report.failed
    compute.run(end_date=days[-1])
    panel=service.build_panel()
    assert [t['value'] for t in panel['liquidity']['terms']]==[3,6,10]
    assert panel['liquidity']['paired']==3
    assert all(not row['anomaly'] for row in store.read_panel(days[-1]).values()
               if row['code'] in registry.REPO_EXTRA)
    assert all(code.upper() not in liq._build_llm_input(days[-1]) for code in registry.REPO_EXTRA)

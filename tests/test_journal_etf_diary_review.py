"""隔离临时库和接口，无付费调用或个人记录。"""
from datetime import date, datetime
from zoneinfo import ZoneInfo
from types import SimpleNamespace
from pathlib import Path
import shutil
import subprocess

from jinja2 import Environment, FileSystemLoader
import pytest
from app.strategy import journal as j, diary as diary, diary_ai as coach
from app.data.akshare_provider import AkshareProvider as Quotes


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(j, "db_path", lambda: tmp_path/"journal.db")
    monkeypatch.setattr(coach, "_today", lambda: date(2025, 6, 10))


@pytest.mark.parametrize("num,market", [("510300","SH"),("588000","SH"),("551000","SH"),
    ("159915","SZ"),("158900","SZ"),("512690","SH"),("159146","SZ"),("560010","SH")])
def test_forms(num,market):
    code=num+"."+market
    for form in (num, market.lower()+num, code.lower(), market+"."+num):
        assert j.normalize_code(form)==code
    with pytest.raises(ValueError):
        j.normalize_code(num+".BJ")


def test_no_unrelated_instruments():
    for item in ("501001","123456","15991","511000.SZ","SZ510300","159915.SH","510300/"):
        with pytest.raises(ValueError):
            j.normalize_code(item)


def test_fund_search():
    provider=SimpleNamespace(get_etf_names=lambda:{
        j.normalize_code("510300"):"沪深300ETF甲",j.normalize_code("159919"):"沪深300ETF乙"})
    r=j.journal_quote("沪深３００ etf",provider)
    assert len(r["candidates"])==2 and r["price"] is None and r["ts_code"]==""
    r=j.journal_quote("沪深300乙",provider)
    assert r["ts_code"]==j.normalize_code("159919") and r["price"] is None
    assert not j.journal_quote("159915",SimpleNamespace())["price"]


def test_strict_source():
    sample='var hq_str_sh510300="练习,1,1,0,1,1,'+('0,'*24)+'2025-06-10,15:00:01";'
    sym={"sh510300":j.normalize_code("510300")}
    assert not Quotes._parse_sina_quote(sample,sym,strict=True)
    assert Quotes._parse_sina_quote(sample,sym)[0]["price"]==1
    rows=Quotes._parse_sina_quote(sample.replace(",0,",",1.234,",1),sym,strict=True)
    assert rows[0]["price"]==1.234 and rows[0]["time"]=="15:00:01"


@pytest.mark.parametrize("at,stamp,day,ok",[
    ("10:01","10:00:00","10",True), ("10:01","09:00:00","10",False),
    ("11:50","11:30:00","10",True), ("14:30","14:31:00","10",False),
    ("14:30","15:00:00","09",False), ("15:25","14:59:59","10",False),
    ("15:30","15:01:00","10",True), ("08:30","15:05:00","09",True)])
def test_timing(at,stamp,day,ok):
    code=j.normalize_code("510300")
    now=datetime.fromisoformat("2025-06-10T"+at).replace(tzinfo=ZoneInfo("Asia/Shanghai"))
    row={"price":1.234,"ts_code":code,"date":"2025-06-"+day,"time":stamp}
    cal=(True,"20250610" if at>="15:00" else "20250609")
    assert bool(j._etf_price(row,code,now,cal)[0])==ok
    assert not j._etf_price(row,"other",now,cal)[0]
    assert not j._etf_price(row,code,now,(None,None))[0]


def add(day,side,price,**extra):
    return j.add_trade(dict(trade_date=day,ts_code="510300",name="练习",price=price,qty=1000,side=side,**extra))


def test_round_trip_and_fees():
    buy=add("20250602","buy",1.234,fee_manual=0)
    add("20250606","sell",1.345)
    assert j.get_fee_config()["fee_enabled"]
    assert j.build_journal()["trips"][0]["pnl"]==106.0
    j.update_trade(buy,dict(trade_date="20250602",ts_code="sh510300",name="练习",price=1.235,qty=1000,side="buy"))
    trip=j.build_journal()["trips"][0]
    assert (trip["buy_price"],trip["fee"],trip["pnl"])==(1.235,10,100)
    assert j.import_csv("日期,基金代码,名称,方向,成交价,份额\n20250609,159915,样例,买入,1.234,100")["added"]==1
    assert j.build_journal()["open_lots"][0]["ts_code"]==j.normalize_code("159915")


def test_single_scope_and_cache(monkeypatch):
    diary.upsert_entry("20250602","当天想法")
    add("20250602","buy",1.0)
    add("20250606","sell",1.2,reason_text="未来不可用")
    calls=[]
    def write(prompt,payload,tokens):
        calls.append(payload)
        return {"summary":"测试","ok":True}
    monkeypatch.setattr(coach,"_call",write)
    result=coach.analyze_single("20250602")
    assert result["evidence"][0]["closed"]==0 and "未来不可用" not in calls[0]
    assert coach.analyze_single("20250602")["cached"]
    add("20250602","buy",1.1,stop_loss=0.85)
    r=coach.analyze_single("20250602")
    assert not r["cached"] and r["evidence"][0]["stops"]==1
    assert len(calls)==2
    assert not coach.analyze_single("20991231")["ok"]


def test_split_period():
    for i in range(1,11):
        diary.upsert_entry(f"202506{i:02d}", "想法"+str(i))
    add("20250602","buy",1.1)
    add("20250606","sell",1.2)
    front,back=[s["程序统计"] for s in coach._prepare("progress","",90)]
    assert (front["end"],front["buys"],front["closed"])==("20250605",1,0)
    assert (back["start"],back["buys"],back["closed"],back["cross"])==("20250606",0,1,1)
    w=coach._prepare("period","",7)[0]["程序统计"]
    assert w["start"]=="20250604" and w["entries"]==7 and w["closed"]==1


def test_missing_orders(monkeypatch):
    diary.upsert_entry("20250602","一"*1200)
    monkeypatch.setattr(j,"list_trades",lambda:1/0)
    assert coach._prepare("single","20250602",7)[0]["程序统计"]["trades"] is None
    items,clipped=coach._notes([{"diary_date":str(i),"content":"A"*2000} for i in range(60)],6000)
    assert clipped and (items[0]["日期"],items[-1]["日期"])==("0","59")


def test_rendered_js():
    env=Environment(loader=FileSystemLoader("app/web/templates"),autoescape=True)
    for page in ("diary","journal"):
        output=env.get_template(page+".html").render(page=page,share_mode=False)
        if shutil.which("node"):
            for text in output.split("<script>")[1:]:
                subprocess.run(["node","--check"],input=text.split("</script>")[0],check=True,text=True)
    assert "cpg-older" in Path("app/web/static/chat.js").read_text()


def test_quote_name_is_not_directory_confirmation(monkeypatch):
    from mcp_server import factor_screen_preview
    monkeypatch.setattr(factor_screen_preview, "cached_session", lambda *a: (None, None))
    provider = SimpleNamespace(get_etf_names=lambda: {},
                               get_etf_quote=lambda code: {"ts_code":code, "name":"练习基金"})
    result = j.journal_quote("510300", provider)
    assert result["name"] == "练习基金"
    assert result["verified"] is False and result["price"] is None


def test_prompt_evidence_boundary():
    for prompt in coach._PROMPTS.values():
        assert "提过条件、记录了验证数据、实际满足条件" in prompt
        assert "提到但未核实" in prompt

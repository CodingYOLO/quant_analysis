"""Offline coverage checks for website chat, independent of the MCP receiver."""
from types import SimpleNamespace
import json
import shutil
import subprocess

import pandas as pd
import pytest
from jinja2 import Environment, FileSystemLoader

from app.strategy import chat_research as r, chat_agent as c


def bars(closes):
    x = pd.DataFrame({"close":[10.]*250 + closes, "vol":100.})
    return x.assign(low=x.close-.1, high=x.close+.1, trade_date=x.index.astype(str))


def test_cross_strict_touch_and_shrinking_volume():
    x = bars([12.,11.])
    assert "未从上方" in r._cross(x,20)["状态"]
    x.loc[251,"low"] = 10.5
    assert r._cross(x,20)["状态"] == "触线收回，未缩量"
    x.loc[251,"vol"] = 60
    evidence = r._cross(x,20)
    assert evidence["状态"] == "缩量触线收回"
    assert evidence["上穿日"] == "250" and evidence["上穿后触线次数"] == 1
    assert evidence["量/前5日均量"] == .6
    assert "未上穿" in r._cross(x,1)["状态"]
    x.loc[250,"vol"]=0
    assert "无成交" in r._cross(x,20)["状态"]


@pytest.mark.parametrize("tail,part", [
    ([],"历史不足"),([10.],"窗口不全"),([12.],"当日上穿"),
    ([12.,10.],"未站回"),([12.,7.],"已失效"),([12.,10.,11.],"未从上方"),
])
def test_separate_stages(tail,part):
    assert part in r._cross(bars(tail),20)["状态"]


def test_strict_arguments():
    for args in ({},{"symbols":[]},{"symbols":["示例"]*21},{"symbols":[" "]},
                 {"symbols":["示例"],"cross_days":True},{"symbols":["示例"],"cross_days":61}):
        assert "error" in r.compare_setups(args,None)
    assert "error" in c._t_screen_market({"factors":["above_ma5","unknown"]},None)


def test_exact_pool_and_isolated_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(r,"cached_session",lambda *args:(True,"20250103"))
    frame=pd.DataFrame(dict(ts_code=["000000.SZ","000000.SH","000001.BJ"],name=["甲","乙","丙"],
                            industry=["示例"]*3,close=[1.,2.,3.],up_excess=[2.,1.,None]))
    monkeypatch.setattr(r,"factor_snapshot",lambda *a:(frame,{"modified_at_shanghai":"stamp"},SimpleNamespace(check=lambda:None)))
    x=r._compare(tmp_path,r.datetime.now(r.SHANGHAI),["甲","000000","000000.SZ","未命中","丙"],0)
    assert x["有效"]==2 and x["重复"]==["000000.SZ"] and x["未识别或歧义"]==["000000","未命中"]
    assert x["明细"][1]["涨时超额点"] is None
    json.dumps(x,allow_nan=False)


def test_message_chain(monkeypatch):
    monkeypatch.setattr(c,"_now_context",lambda:"测试")
    monkeypatch.setattr(r,"compare_setups",lambda args,_:{"复核":args["symbols"],"状态":"历史不足"})
    class Client:
        def complete_with_tools(self, messages, tools, **kw):
            assert "compare_setups" in [x["function"]["name"] for x in tools]
            if messages[-1]["role"]=="tool":
                return SimpleNamespace(tool_calls=[])
            f=SimpleNamespace(name="compare_setups",arguments=json.dumps({"symbols":["例甲","例乙"]}))
            return SimpleNamespace(content="",tool_calls=[SimpleNamespace(id="comparison",function=f)])
        def stream_answer(self,messages,**kw):
            assert json.loads(messages[-2]["content"])=={"复核":["例甲","例乙"],"状态":"历史不足"}
            assert "失效" in messages[-1]["content"] and "上穿" in messages[0]["content"]
            yield "content","年线证据不足，无法确认上穿。"
    events=list(c.run_chat([dict(role="user",content="年线回踩验证")],provider=object(),client=Client()))
    assert events[-1]["type"]=="done" and "证据不足" in events[-1]["content"]


def test_chat_presets_and_inline_script():
    page=Environment(loader=FileSystemLoader("app/web/templates"),autoescape=True).get_template("chat.html").render(page="chat",share_mode=False)
    js="const QUESTIONS = "+page.split("const QUESTIONS = ")[1].split("</script>")[0]
    assert all(s in js for s in ["盘前计划","收盘复盘","年线金叉回踩","主线弹性对比","ev.isComposing"])
    assert "替换草稿" in page
    if shutil.which("node"):
        subprocess.run(["node","--check"],input=js,text=True,check=True)
        subprocess.run(["node"],text=True,check=True,input=js.split("window.addEventListener")[0]+"""
        let groups = Object.values(QUESTIONS);
        if(groups.length!==6 || groups.some(items=>items.length!==4) ||
           groups.flat().some(x=>!x[0]||!x[1]||x[2].length<30))process.exit(1);
        """)

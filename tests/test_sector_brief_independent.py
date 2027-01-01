"""Exercise only the independent release, with no prior story code installed."""
import hashlib
import importlib.util
from pathlib import Path
import shutil
import subprocess
import sys
from types import SimpleNamespace

import pandas as pd
import pytest

ROOT = Path(__file__).resolve().parents[1]
PATCHES = ROOT / "docs/patches"


def load_file(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture(scope="module")
def isolated(tmp_path_factory):
    base = tmp_path_factory.mktemp("independent")
    nodes = base / "app/nodes"
    nodes.mkdir(parents=True)
    for name in ("sector_brief.py", "quick_report.py", "closing_review.py"):
        shutil.copyfile(ROOT/"app/nodes"/name, nodes/name)

    def sha(name):
        return hashlib.sha256((nodes/name).read_bytes()).hexdigest()

    if sha("quick_report.py") == "8d0e8e2fb63a9beb45fc169adb6ea20b5744fef8cc6a07c68fe5f143aa3c811d":
        subprocess.run(["git","apply","-R",str(PATCHES/"ROTATION_STORY_20261231.patch")],
                       cwd=base,check=True)
    assert sha("quick_report.py") == "e4e9cdbc07a64d074797a5df67a17b0abba2b666515697cb31a1563be8bb40aa"
    subprocess.run(["git","apply","--unidiff-zero",str(PATCHES/"SECTOR_BRIEF_INDEPENDENT_20270101.patch")],
                   cwd=base,check=True)
    assert sha("sector_brief.py") == "877969403d8d648ae5914d35f881f18cb80c99b2e3df70bb784ae082f0d102e7"
    assert sha("quick_report.py") == "225ae2317426b663b86d73e1caeb732bc63da3f3cf58c057f732c8d0882d3985"
    assert sha("closing_review.py") == "c995346fb5c6e93ad63161c44ec81ad20eccc1961cd5c875019d2244c1221c2a"
    assert all("rotation_story" not in p.read_text() for p in nodes.glob("*.py"))
    return load_file("standalone_quick",nodes/"quick_report.py"), load_file("standalone_brief",nodes/"sector_brief.py")


@pytest.mark.parametrize("session,edition,news,used", [
    ("post","完整版",True,True), ("post","完整版",False,True),
    ("post","速报",True,False), ("post","",True,False),
    ("pre","",True,False), ("mid","",True,False),
])
def test_independent_entry(isolated, monkeypatch, tmp_path, session, edition, news, used):
    q,b=isolated
    monkeypatch.setitem(sys.modules,"app.nodes.sector_brief",b)
    monkeypatch.setitem(sys.modules,"app.nodes.rotation_story",None)
    hits=[]
    monkeypatch.setattr(q,"get_settings",lambda:SimpleNamespace(cache_dir=tmp_path,report_dir=tmp_path))
    monkeypatch.setattr(q,"_fetch_news",lambda *_:pd.DataFrame())
    monkeypatch.setattr(q,"_fetch_notices",lambda *_:"示例" if news else "")
    for name in ("_fetch_research_reports","_fetch_web_news","_realtime_watch_section"):
        monkeypatch.setattr(q,name,lambda *_:"")
    monkeypatch.setattr(q,"_cached_evidence",lambda *_:"基准交易日 仅测试")
    monkeypatch.setattr(b,"section",lambda *_:hits.append("brief") or "## 板块复盘")
    def model(*args, **kw):
        assert "板块复盘" not in repr((args,kw))
        hits.append("model")
        return "## 原有正文"
    monkeypatch.setattr(q,"_generate_analysis",model)
    path,_,content=q.build_quick_report(session,"20261231",edition)
    assert Path(path).read_text()==content
    assert hits.count("model")==int(news)
    assert hits.count("brief")==content.count("## 板块复盘")==int(used)
    if used:
        monkeypatch.setattr(b,"section",lambda *_:1/0)
        _,_,kept=q.build_quick_report(session,"20261231",edition)
        assert ("原有正文" if news else "基准交易日 仅测试") in kept
        assert "## 板块复盘" not in kept
        if not news:
            monkeypatch.setattr(q,"_cached_evidence",lambda *_:"")
            assert "暂无内容" in q.build_quick_report(session,"20261231",edition)[2]
        assert hits.count("model")==2*int(news)

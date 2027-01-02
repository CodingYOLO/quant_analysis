"""不调用模型、不读取用户数据，检验投研选择和返回型号。"""
from types import SimpleNamespace as NS
import json
import pytest
from jinja2 import Environment, FileSystemLoader

from app.config import Settings
from app.llm import client as api
from app.strategy import chat_agent as agent


def settings():
    return NS(llm_provider="deepseek", deepseek_flash_model="deepseek-v4-flash",
              deepseek_pro_model="deepseek-v4-pro", deepseek_api_key="placeholder",
              kimi_api_key="placeholder", kimi_model=Settings.model_fields["kimi_model"].default,
              kimi_base_url="https://example.invalid")


def test_settings_render():
    cfg = settings()
    opts = api.research_options(cfg)
    assert [i["model"] for i in opts] == ["deepseek-v4-pro","kimi-k3.1-pro","deepseek-flash"]
    assert api._model_id(cfg, "flash", False) == cfg.deepseek_flash_model == "deepseek-v4-flash"
    page = Environment(loader=FileSystemLoader("app/web/templates"), autoescape=True).get_template(
        "chat.html").render(page="chat", chat_models=opts)
    assert all('data-model="' + i['model'] + '">' + i['label'] in page for i in opts)
    assert "Kimi K3.1 Pro · Max" in page and "DeepSeek V4.1 Flash" in page
    cfg.kimi_api_key = ""
    cfg.deepseek_pro_model = "<not-a-model>"
    public = json.dumps(api.research_options(cfg))
    assert "kimi" not in public and "<not-a-model>" not in public and "placeholder" not in public
    cfg.llm_provider = "claude"
    cfg.claude_model = "claude-example"
    assert {i["model"] for i in api.research_options(cfg)} == {"claude-example"}


@pytest.mark.parametrize("task,model", [("kimi","kimi-k3.1-pro"), ("flash","deepseek-flash"),
                                        ("pro","deepseek-v4-pro")])
def test_research_dispatch(task, model, monkeypatch, tmp_path):
    cfg = settings()
    monkeypatch.setattr(api, "get_settings", lambda: cfg)
    calls = []
    def create(**kw):
        calls.append(kw)
        if kw.get("stream"):
            return [NS(model=model, choices=[NS(delta=NS(content="工具结果已核验，测试已完成。"),finish_reason="stop")])]
        tc = NS(id="demo", function=NS(name="demo", arguments="{}"))
        msg = NS(content="", tool_calls=[tc] if len(calls)==1 else [], reasoning_content="private_test")
        return NS(model=model, usage=None, choices=[NS(message=msg)])
    monkeypatch.setattr(api, "OpenAI", lambda **kw: NS(chat=NS(completions=NS(create=create))))
    monkeypatch.setattr(agent, "_exec_tool", lambda *a, **kw: {"ok":True})
    client = api.LLMClient(tmp_path/"log.db", research=True)
    history = [{"role":"user","content":"连通性测试"}]
    events = list(agent.run_chat(history, provider=object(), client=client, task=task))
    assert events[-1]["type"]=="done" and len(calls)==3
    assert {kw["model"] for kw in calls}=={model}
    assert [kw["max_tokens"] for kw in calls]==[16000,16000,32000 if task=="kimi" else 48000]
    assert all(kw.get("reasoning_effort")==("max" if task=="kimi" else None) for kw in calls)
    assert "private_test" in str(calls[-1]["messages"])
    assert "private_test" not in str(events) + str(history)
    assert events[-2]==dict(type="model",requested=model,reported=model,tool=model)
    assert client._cap_tokens("deepseek-chat",32000)==8000


def test_missing_model_and_unknown_revision(monkeypatch, tmp_path):
    cfg=settings()
    cfg.kimi_api_key=""
    monkeypatch.setattr(api, "get_settings", lambda: cfg)
    with pytest.raises(ValueError, match="Kimi"):
        api.LLMClient(tmp_path/"log.db",research=True)._get_client("kimi")
    assert api._public_id(None)==api._public_id("<invalid>")==""
    assert not api._effort("kimi-k3")

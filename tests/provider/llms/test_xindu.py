"""Exercise the provider picker and the real OpenAI SDK over an offline transport."""

import json
from unittest.mock import MagicMock

import httpx
import pytest

from pygpt_net.core.llm import LLM
from pygpt_net.core.models import Models
from pygpt_net.core.types import MODE_CHAT, MODE_LLAMA_INDEX
from pygpt_net.item.model import ModelItem
from pygpt_net.provider.api.openai import ApiOpenAI
from pygpt_net.provider.llms.xindu.provider import XinduLLM


@pytest.fixture
def window(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "unrelated-key")
    monkeypatch.setenv("OPENAI_BASE_URL", "https://unrelated.example/v1")
    monkeypatch.delenv("XINDU_API_KEY", raising=False)
    window = MagicMock()
    core = window.core
    core.config.get.side_effect = lambda key, default=None: default
    core.config.has.return_value = False
    values = {"api_key": "fixture-key"}
    core.config.get_provider.side_effect = lambda provider, key, default: values.get(
        key, default
    )
    core.llm = LLM(window)
    core.llm.register("xindu", XinduLLM())
    core.models = Models(window)
    core.api.openai = ApiOpenAI(window)
    core.context_manager.enabled.return_value = False
    core.context_manager.configure_llm_for_rolling_context.side_effect = lambda llm: llm
    return window


def test_scoped_settings_and_picker(window):
    llm = window.core.llm
    assert llm.get_choices(MODE_LLAMA_INDEX)["xindu"] == "Xindu"
    assert llm.is_openai_compatible("xindu")
    fields = llm.get_settings_options()
    field = fields["provider.xindu.api_key"]
    assert field["secret"] and field["tab"] == "xindu"
    assert field["urls"] == {"Get API key": "https://xindu.xyz"}
    assert fields["provider.xindu.api_base"]["value"] == "https://xindu.xyz/v1"


def test_key_link_opens_only_the_configured_homepage(window, monkeypatch):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from pygpt_net.ui.base.config_dialog import BaseConfigDialog
    from pygpt_net.ui.widget.element import labels

    browser = MagicMock()
    monkeypatch.setattr(labels, "QDesktopServices", browser)
    urls = window.core.llm.get_settings_options()["provider.xindu.api_key"]["urls"]
    widget = BaseConfigDialog(window).add_urls(urls)
    link = widget.findChild(labels.UrlLabel)
    browser.openUrl.assert_not_called()
    QTest.mouseClick(link, Qt.MouseButton.LeftButton)
    browser.openUrl.assert_called_once()
    assert browser.openUrl.call_args.args[0].toString() == "https://xindu.xyz"


def test_discovery_uses_the_dedicated_key(window, monkeypatch):
    window.core.config.get_provider.side_effect = lambda provider, key, default: default
    monkeypatch.setenv("XINDU_API_KEY", "discovery-key")

    def send(_client, request, **kwargs):
        assert request.method == "GET"
        assert request.url == "https://xindu.xyz/v1/models"
        assert request.headers["Authorization"] == "Bearer discovery-key"
        return httpx.Response(
            200,
            request=request,
            json={
                "object": "list",
                "data": [{"id": "gemini-4-argon", "object": "model"}],
            },
        )

    monkeypatch.setattr(httpx.Client, "send", send)
    assert window.core.llm.get("xindu").get_models(window) == [
        {"id": "gemini-4-argon", "name": "gemini-4-argon"},
    ]


@pytest.mark.parametrize("key", [None, "", "  "])
def test_missing_key_never_reaches_openai_or_the_network(window, monkeypatch, key):
    window.core.config.get_provider.side_effect = lambda provider, field, default: (
        key if field == "api_key" else default
    )
    other = MagicMock()
    other.get_config.return_value = "unrelated-credential"
    window.core.llm.register("openai", other)
    provider = window.core.llm.get("xindu")
    model = ModelItem("gpt-6.3-astra")
    model.provider = "xindu"
    monkeypatch.setattr(
        httpx.Client, "send", lambda *args, **kwargs: pytest.fail("unexpected request")
    )
    assert provider.get_models(window) == []
    with pytest.raises(ValueError, match="Xindu API key"):
        window.core.api.openai.get_client(MODE_CHAT, model)
    with pytest.raises(ValueError, match="Xindu API key"):
        provider.llama(window, model)
    other.get_config.assert_not_called()


@pytest.mark.parametrize(
    ("model_id", "path"),
    [
        ("gpt-6.3-astra", "/v1/responses"),
        ("claude-opus-5-6", "/v1/chat/completions"),
        ("gemini-4-argon", "/v1/chat/completions"),
    ],
)
def test_request_path_and_credentials(window, monkeypatch, model_id, path):
    requests = []

    def send(_client, request, **kwargs):
        requests.append(request)
        return httpx.Response(
            200, request=request, json={"id": "fixture", "output": [], "choices": []}
        )

    monkeypatch.setattr(httpx.Client, "send", send)
    model = ModelItem(model_id)
    model.provider = "xindu"
    api = window.core.api.openai
    api.tools = MagicMock()
    api.tools.prepare.return_value = []
    api.tools.prepare_responses_api.return_value = []
    api.remote_tools = MagicMock()
    api.remote_tools.append_to_tools.return_value = []
    context = MagicMock(
        mode=MODE_CHAT,
        model=model,
        prompt="Hello",
        stream=False,
        max_tokens=0,
        system_prompt="",
        is_expert_call=False,
        history=[],
        attachments={},
    )
    route = api.responses if api.responses.is_enabled(model, MODE_CHAT) else api.chat
    route.build = MagicMock(return_value=[{"role": "user", "content": "Hello"}])
    route.send(context)
    assert len(requests) == 1
    request = requests[0]
    assert request.method == "POST"
    assert request.url == f"https://xindu.xyz{path}"
    assert request.headers["Authorization"] == "Bearer fixture-key"
    assert json.loads(request.content)["model"] == model_id


@pytest.mark.parametrize(
    "model_id", ["gpt-6.3-astra", "claude-opus-5-6", "gemini-4-argon"]
)
def test_agent_uses_provider_credentials_and_the_same_protocol(
    window, monkeypatch, model_id
):
    from llama_index.llms.openai_like import OpenAILike
    from pygpt_net.provider.llms.xindu.responses_agent import XinduResponses

    model = ModelItem(model_id)
    model.provider = "xindu"
    model.ctx = 12345
    model.llama_index = {
        "env": [
            {"name": "OPENAI_API_KEY", "value": "wrong-key"},
            {"name": "OPENAI_API_BASE", "value": "https://unrelated.example/v1"},
        ]
    }
    monkeypatch.setattr(
        httpx.Client, "send", lambda *args, **kwargs: pytest.fail("unexpected request")
    )
    provider = window.core.llm.get("xindu")
    llm = provider.llama_agent(window, model)
    expected = XinduResponses if model_id == "gpt-6.3-astra" else OpenAILike
    assert isinstance(llm, expected)
    assert llm.metadata.model_name == model_id
    assert llm.metadata.context_window == model.ctx
    assert llm.api_key == "fixture-key"
    assert llm.api_base == "https://xindu.xyz/v1"


def test_unknown_responses_model_uses_the_library_default_until_configured(window):
    from llama_index.core.constants import DEFAULT_CONTEXT_WINDOW

    model = ModelItem("gpt-6.3-astra")
    model.provider = "xindu"
    provider = window.core.llm.get("xindu")
    metadata = provider.llama_agent(window, model).metadata
    assert metadata.context_window == DEFAULT_CONTEXT_WINDOW
    assert not metadata.is_function_calling_model
    model.tool_calls = True
    model.llama_index = {
        "args": [{"name": "context_window", "value": 16384, "type": "int"}]
    }
    model.ctx = 12345
    metadata = provider.llama_agent(window, model).metadata
    assert metadata.context_window == 16384
    assert metadata.is_function_calling_model


@pytest.mark.parametrize(
    ("model_id", "responses"),
    [
        ("gpt-6.3-astra", True),
        ("claude-opus-5-6", False),
        ("gemini-4-argon", False),
    ],
)
def test_agents_sdk_and_planner_route_the_same_model(
    window, monkeypatch, model_id, responses
):
    import agents
    import openai
    from pygpt_net.core.agents.provider import Provider
    from pygpt_net.provider.api.openai.agents import client

    responses_adapter, chat_adapter = MagicMock(), MagicMock()
    sdk = MagicMock()
    for module in (agents, client):
        monkeypatch.setattr(module, "OpenAIResponsesModel", responses_adapter)
        monkeypatch.setattr(module, "OpenAIChatCompletionsModel", chat_adapter)
        monkeypatch.setattr(module, "set_tracing_disabled", MagicMock())
    monkeypatch.setattr(openai, "AsyncOpenAI", sdk)
    monkeypatch.setattr(client, "AsyncOpenAI", sdk)
    model = ModelItem(model_id)
    model.provider = "xindu"
    selected, unused = (
        (responses_adapter, chat_adapter)
        if responses
        else (chat_adapter, responses_adapter)
    )

    assert Provider(window).get_openai_model(model) is selected.return_value
    planner = client.get_custom_model_provider(window, model)
    assert planner.get_model(model_id) is selected.return_value
    unused.assert_not_called()
    assert selected.call_count == 2
    assert sdk.call_count == 2
    for call in sdk.call_args_list:
        assert call.kwargs["api_key"] == "fixture-key"
        assert call.kwargs["base_url"] == "https://xindu.xyz/v1"

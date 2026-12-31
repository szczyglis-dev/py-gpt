#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ================================================== #
# This file is a part of PYGPT package               #
# Website: https://pygpt.net                         #
# GitHub:  https://github.com/szczyglis-dev/py-gpt   #
# MIT License                                        #
# Created By  : Marcin Szczygliński                  #
# Updated Date: 2026.12.31 00:00:00                  #
# ================================================== #

import builtins
import copy
import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import MagicMock, patch

import pytest

from pygpt_net.config import Config
from pygpt_net.controller.model.importer import Importer
from pygpt_net.core.bridge.bridge import Bridge
from pygpt_net.core.llm.llm import LLM
from pygpt_net.core.models.models import Models
from pygpt_net.core.types import MODE_CHAT, MODE_EMBEDDINGS, MODE_LLAMA_INDEX
from pygpt_net.core.types.reasoning import (
    PROVIDER_REASONING_EFFORTS,
    get_provider_efforts,
)
from pygpt_net.item.model import ModelItem
from pygpt_net.provider.llms.lxmone.config import LXMONE_DEFAULT_BASE_URL
from pygpt_net.provider.llms.lxmone.provider import LxmoneLLM
from pygpt_net.provider.llms.openai.provider import OpenAILLM


LIVE_TEXT_MODELS = (
    "gpt-6.2-sol",
    "gemini-4-hydrogen",
    "claude-sonnet-5-kiro",
)
LIVE_IMAGE_MODELS = (
    "seedream-5.5",
    "gpt-image-2.6",
    "nano-banana-3",
)


def _make_window(config_data=None, register_openai=True, register_lxmone=True):
    cfg = object.__new__(Config)
    cfg.data = copy.deepcopy(config_data or {})
    cfg.save = MagicMock()

    window = SimpleNamespace(
        core=SimpleNamespace(
            config=cfg,
            debug=MagicMock(),
            settings=SimpleNamespace(initialized=True),
            api=SimpleNamespace(openai=MagicMock(), logger=MagicMock()),
        )
    )
    window.core.llm = LLM(window)
    if register_openai:
        openai_provider = OpenAILLM()
        window.core.llm.register(openai_provider.id, openai_provider)
    if register_lxmone:
        lxmone_provider = LxmoneLLM()
        window.core.llm.register(lxmone_provider.id, lxmone_provider)
    window.core.models = Models(window)
    return window


def test_init_and_setup_metadata():
    provider = LxmoneLLM()
    setup = provider.setup()

    assert provider.id == "lxmone"
    assert provider.name == "lxmone.xyz"
    assert provider.type == [MODE_LLAMA_INDEX, MODE_EMBEDDINGS]
    assert provider.is_openai_compatible() is True
    assert provider.requires_api_key() is True
    assert setup["openai_compatible"] is True
    assert setup["settings"]["api_key"]["default"] == ""
    assert setup["settings"]["api_key"]["secret"] is True
    assert setup["settings"]["api_key"]["env"] == ["LXMONE_API_KEY"]
    assert setup["settings"]["api_key"]["urls"] == {"API Keys": "https://lxmone.xyz"}
    assert setup["settings"]["api_base"]["default"] == "https://lxmone.xyz/v1"
    assert setup["settings"]["api_base"]["default"] == LXMONE_DEFAULT_BASE_URL
    assert setup["settings"]["api_base"]["env"] == ["LXMONE_API_BASE"]


def test_env_names_include_lxmone_and_openai_fallbacks():
    provider = LxmoneLLM()
    key_names, base_names = provider.get_openai_compatible_env_names()

    assert key_names == ["LXMONE_API_KEY", "OPENAI_API_KEY"]
    assert base_names == ["LXMONE_API_BASE", "OPENAI_API_BASE"]


def test_sync_config_and_dynamic_settings_options():
    window = _make_window(register_openai=False, register_lxmone=True)
    provider = window.core.llm.get("lxmone")

    assert provider.sync_config() is True
    assert provider.sync_config() is False
    assert window.core.config.data["providers"]["lxmone"] == {
        "api_key": "",
        "api_base": "https://lxmone.xyz/v1",
    }

    options = window.core.llm.get_settings_options()
    api_key_opt = options["provider.lxmone.api_key"]
    api_base_opt = options["provider.lxmone.api_base"]

    assert api_key_opt["section"] == "api_keys"
    assert api_key_opt["tab"] == "lxmone"
    assert api_key_opt["_tab_label"] == "lxmone.xyz"
    assert api_key_opt["secret"] is True
    assert api_key_opt["value"] == ""
    assert api_key_opt["urls"] == {"API Keys": "https://lxmone.xyz"}
    assert api_key_opt["_description_params"] == {"provider": "lxmone.xyz"}

    assert api_base_opt["section"] == "api_keys"
    assert api_base_opt["tab"] == "lxmone"
    assert api_base_opt["_tab_label"] == "lxmone.xyz"
    assert api_base_opt["secret"] is False
    assert api_base_opt["value"] == "https://lxmone.xyz/v1"
    assert api_base_opt["_description_params"] == {"provider": "lxmone.xyz"}


def test_prepare_client_args_uses_lxmone_config_and_strips_openai_org():
    window = _make_window(
        config_data={
            "providers": {
                "openai": {
                    "api_key": "OPENAI-KEY",
                    "api_base": "https://api.openai.com/v1",
                    "extra": {"organization": "org-openai"},
                },
                "lxmone": {
                    "api_key": "LXMONE-KEY",
                    "api_base": "https://lxmone.xyz/v1",
                },
            }
        }
    )

    model = ModelItem("gpt-6.2-sol")
    model.provider = "lxmone"

    args = window.core.models.prepare_client_args(MODE_CHAT, model)

    assert args["api_key"] == "LXMONE-KEY"
    assert args["base_url"] == "https://lxmone.xyz/v1"
    assert "organization" not in args


def test_prepare_client_args_env_fallback_and_per_model_override(monkeypatch):
    monkeypatch.setenv("LXMONE_API_KEY", "ENV-LXMONE-KEY")
    monkeypatch.setenv("LXMONE_API_BASE", "https://custom-mirror.lxmone.xyz/v1")

    window = _make_window(
        config_data={
            "providers": {
                "lxmone": {
                    "api_key": "",
                    "api_base": "",
                }
            }
        }
    )

    model = ModelItem("gemini-4-hydrogen")
    model.provider = "lxmone"

    env_args = window.core.models.prepare_client_args(MODE_CHAT, model)
    assert env_args["api_key"] == "ENV-LXMONE-KEY"
    assert env_args["base_url"] == "https://custom-mirror.lxmone.xyz/v1"

    model.custom_api_key = "MODEL-KEY"
    model.custom_api_endpoint = "https://override.lxmone.xyz/v1"
    override_args = window.core.models.prepare_client_args(MODE_CHAT, model)
    assert override_args["api_key"] == "MODEL-KEY"
    assert override_args["base_url"] == "https://override.lxmone.xyz/v1"


def test_opt_in_isolation_does_not_alter_openai_default_or_bundled_catalog():
    window = _make_window(
        config_data={
            "providers": {
                "openai": {
                    "api_key": "OPENAI-KEY",
                    "api_base": "https://api.openai.com/v1",
                    "extra": {"organization": "org-openai"},
                },
                "lxmone": {
                    "api_key": "LXMONE-KEY",
                    "api_base": "https://lxmone.xyz/v1",
                },
            }
        }
    )

    default_args = window.core.models.prepare_client_args(MODE_CHAT, None)
    assert default_args["api_key"] == "OPENAI-KEY"
    assert default_args["base_url"] == "https://api.openai.com/v1"
    assert default_args["organization"] == "org-openai"

    openai_model = ModelItem("gpt-5")
    openai_model.provider = "openai"
    openai_args = window.core.models.prepare_client_args(MODE_CHAT, openai_model)
    assert openai_args["api_key"] == "OPENAI-KEY"
    assert openai_args["base_url"] == "https://api.openai.com/v1"
    assert openai_args["organization"] == "org-openai"

    models_json = Path(__file__).resolve().parents[3] / "src" / "pygpt_net" / "data" / "config" / "models.json"
    catalog = json.loads(models_json.read_text(encoding="utf-8"))
    assert all(item.get("provider") != "lxmone" for item in catalog.get("items", {}).values())


@pytest.mark.parametrize("model_id", LIVE_TEXT_MODELS + LIVE_IMAGE_MODELS)
def test_bridge_resolves_lxmone_models_to_openai_compatible_transport(model_id):
    window = _make_window()
    bridge = Bridge(window)
    model = ModelItem(model_id)
    model.provider = "lxmone"

    assert bridge.resolve_api_provider(model) == "openai"


def test_llama_builds_openai_like_with_provider_defaults_and_overrides():
    window = _make_window(
        config_data={
            "providers": {
                "lxmone": {
                    "api_key": "LXMONE-KEY",
                    "api_base": "https://lxmone.xyz/v1",
                }
            }
        }
    )
    provider = window.core.llm.get("lxmone")
    provider.inject_llamaindex_http_clients = MagicMock(side_effect=lambda args, cfg: args)

    model = ModelItem("claude-sonnet-5-kiro")
    model.provider = "lxmone"
    model.ctx = 200000
    model.tool_calls = True
    model.llama_index = {
        "args": [
            {"name": "temperature", "type": "float", "value": 0.2},
        ]
    }
    llm_instance = object()

    with patch("llama_index.llms.openai_like.OpenAILike", return_value=llm_instance) as openai_like:
        result = provider.llama(window=window, model=model, stream=True)

    assert result is llm_instance
    kwargs = openai_like.call_args.kwargs
    assert kwargs["model"] == "claude-sonnet-5-kiro"
    assert kwargs["api_key"] == "LXMONE-KEY"
    assert kwargs["api_base"] == "https://lxmone.xyz/v1"
    assert kwargs["temperature"] == 0.2
    assert kwargs["is_chat_model"] is True
    assert kwargs["is_function_calling_model"] is True
    assert kwargs["context_window"] == 200000
    provider.inject_llamaindex_http_clients.assert_called_once_with(kwargs, window.core.config)
    window.core.api.logger.log_input.assert_called_once()


@pytest.mark.parametrize("legacy_entry", [False, True])
def test_llama_embeddings_and_legacy_alias_use_openai_like_embedding(legacy_entry):
    window = _make_window(
        config_data={
            "providers": {
                "lxmone": {
                    "api_key": "LXMONE-KEY",
                    "api_base": "https://lxmone.xyz/v1",
                }
            }
        }
    )
    provider = window.core.llm.get("lxmone")
    provider.inject_llamaindex_embedding_http_clients = MagicMock(side_effect=lambda args, cfg: args)
    embed_instance = object()
    embed_cfg = [{"name": "model", "type": "str", "value": "text-embedding-3-large"}]

    with patch(
        "llama_index.embeddings.openai_like.OpenAILikeEmbedding",
        return_value=embed_instance,
    ) as openai_like_embed:
        method = provider.get_embeddings_model if legacy_entry else provider.llama_embeddings
        result = method(window=window, config=embed_cfg)

    assert result is embed_instance
    kwargs = openai_like_embed.call_args.kwargs
    assert kwargs["model_name"] == "text-embedding-3-large"
    assert kwargs["api_key"] == "LXMONE-KEY"
    assert kwargs["api_base"] == "https://lxmone.xyz/v1"
    provider.inject_llamaindex_embedding_http_clients.assert_called_once_with(kwargs, window.core.config)
    window.core.api.logger.log_input.assert_called_once()


def test_get_client_and_get_models_list_live_models_and_handle_errors():
    window = _make_window()
    provider = window.core.llm.get("lxmone")
    client = MagicMock()
    live_ids = list(LIVE_TEXT_MODELS + LIVE_IMAGE_MODELS)
    client.models.list.return_value = SimpleNamespace(
        data=[SimpleNamespace(id=mid) for mid in live_ids]
    )
    window.core.api.openai.get_client.return_value = client

    result = provider.get_models(window)

    assert result == [{"id": mid, "name": mid} for mid in live_ids]
    client_call = window.core.api.openai.get_client.call_args.kwargs
    assert client_call["mode"] == MODE_CHAT
    assert client_call["model"].provider == "lxmone"

    client.models.list.side_effect = RuntimeError("network offline")
    assert provider.get_models(window) == []
    window.core.debug.log.assert_called_once()


def test_model_importer_enables_tool_calls_for_lxmone():
    window = MagicMock()
    window.core.llm.is_custom_provider.return_value = False
    window.core.llm.get_provider_name.return_value = "lxmone.xyz"
    fake_llm = MagicMock()
    fake_llm.get_models.return_value = [
        {"id": "gpt-6.2-sol", "name": "gpt-6.2-sol"},
        {"id": "gemini-4-hydrogen", "name": "gemini-4-hydrogen"},
    ]
    window.core.llm.get.return_value = fake_llm
    window.core.models.create_empty.side_effect = lambda append=False: (ModelItem(), "id")

    importer = Importer(window=window)
    importer.provider = "lxmone"
    importer.set_status = MagicMock()

    imported = importer.get_provider_available()

    assert set(imported.keys()) == {"gpt-6.2-sol", "gemini-4-hydrogen"}
    for model in imported.values():
        assert model.provider == "lxmone"
        assert model.tool_calls is True
        assert model.llama_index == {}


def test_reasoning_table_declares_lxmone():
    assert "lxmone" in PROVIDER_REASONING_EFFORTS
    assert PROVIDER_REASONING_EFFORTS["lxmone"] == ()
    assert get_provider_efforts("lxmone") == []


def test_app_entrypoint_registers_lxmone_provider(monkeypatch):
    app_path = Path(__file__).resolve().parents[3] / "src" / "pygpt_net" / "app.py"
    fake_icons = ModuleType("pygpt_net.icons_rc")
    fake_utils = ModuleType("pygpt_net.utils")
    fake_utils.set_env = MagicMock()

    spec = importlib.util.spec_from_file_location("pygpt_net._test_app_lxmone", app_path)
    module = importlib.util.module_from_spec(spec)
    original_open = builtins.open
    try:
        with patch.dict(
            sys.modules,
            {"pygpt_net.icons_rc": fake_icons, "pygpt_net.utils": fake_utils},
        ):
            spec.loader.exec_module(module)
    finally:
        builtins.open = original_open

    monkeypatch.setattr("multiprocessing.freeze_support", MagicMock())
    preloader = MagicMock()
    launcher = MagicMock()
    launcher.window = SimpleNamespace(core=SimpleNamespace(llm=SimpleNamespace(sync_custom=MagicMock())))

    preload_module = ModuleType("pygpt_net.preload")
    preload_module._start_preloader = MagicMock(return_value=preloader)
    launcher_module = ModuleType("pygpt_net.launcher")
    launcher_module.Launcher = MagicMock(return_value=launcher)
    init_module = ModuleType("pygpt_net.__init__")
    init_module.__version__ = "test"

    original_import = builtins.__import__
    prefixes = ("pygpt_net.plugin.", "pygpt_net.provider.", "pygpt_net.tools.")

    def fake_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name.startswith(prefixes) and fromlist:
            mod = ModuleType(name)
            for attr in fromlist:
                if attr != "*":
                    cls = type(attr, (), {"__module__": name, "__init__": lambda self, *a, **kw: None})
                    setattr(mod, attr, cls)
            return mod
        return original_import(name, globals, locals, fromlist, level)

    with patch.dict(
        sys.modules,
        {
            "pygpt_net.preload": preload_module,
            "pygpt_net.launcher": launcher_module,
            "pygpt_net.__init__": init_module,
        },
    ), patch.object(builtins, "__import__", fake_import):
        module.run()

    registered_classes = [call.args[0].__class__.__name__ for call in launcher.add_llm.call_args_list]
    assert "LxmoneLLM" in registered_classes

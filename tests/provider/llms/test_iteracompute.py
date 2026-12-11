#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ================================================== #
# This file is a part of PYGPT package               #
# Website: https://pygpt.net                         #
# GitHub:  https://github.com/szczyglis-dev/py-gpt   #
# MIT License                                        #
# Created By  : Marcin Szczygliński                  #
# Updated Date: 2026.12.11 10:00:00                  #
# ================================================== #

from types import SimpleNamespace
from unittest.mock import MagicMock

from pygpt_net.core.types import MODE_LLAMA_INDEX, MODE_EMBEDDINGS
from pygpt_net.core.types.reasoning import get_provider_efforts
from pygpt_net.provider.llms.iteracompute.config import ITERACOMPUTE_DEFAULT_BASE_URL
from pygpt_net.provider.llms.iteracompute.provider import IteraComputeLLM


def test_iteracompute_metadata_and_setup():
    provider = IteraComputeLLM()
    assert provider.id == "iteracompute"
    assert provider.name == "IteraCompute"
    assert provider.type == [MODE_LLAMA_INDEX, MODE_EMBEDDINGS]

    cfg = provider.setup()
    assert cfg["openai_compatible"] is True
    assert cfg["settings"]["api_key"]["secret"] is True
    assert cfg["settings"]["api_key"]["env"] == ["ITERACOMPUTE_API_KEY"]
    assert cfg["settings"]["api_base"]["default"] == ITERACOMPUTE_DEFAULT_BASE_URL
    assert cfg["settings"]["api_base"]["env"] == ["ITERACOMPUTE_API_BASE"]

    keys, bases = provider.get_openai_compatible_env_names()
    assert keys[0] == "ITERACOMPUTE_API_KEY"
    assert bases[0] == "ITERACOMPUTE_API_BASE"
    assert get_provider_efforts("iteracompute") == []


def test_iteracompute_apply_auth_uses_env_and_default_base(monkeypatch):
    provider = IteraComputeLLM()
    provider.window = SimpleNamespace(core=SimpleNamespace(config=MagicMock()))
    provider.get_config = MagicMock(return_value="")

    monkeypatch.setenv("ITERACOMPUTE_API_KEY", "ic-test-key")
    monkeypatch.delenv("ITERACOMPUTE_API_BASE", raising=False)

    out = provider._apply_auth({}, provider.window)
    assert out["api_key"] == "ic-test-key"
    assert out["api_base"] == ITERACOMPUTE_DEFAULT_BASE_URL

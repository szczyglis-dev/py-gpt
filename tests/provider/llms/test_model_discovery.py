"""Regression coverage for the common OpenAI-compatible model importer."""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from pygpt_net.provider.llms.base import BaseLLM


def test_invalid_rows_do_not_hide_later_models_or_create_blank_choices():
    provider = BaseLLM()
    client = MagicMock()
    client.models.list.return_value = SimpleNamespace(
        error=None,
        data=[
            SimpleNamespace(id=" a "),
            None,
            SimpleNamespace(),
            {"id": "b"},
            {"id": " "},
            {"id": 123},
            SimpleNamespace(id="a"),
            SimpleNamespace(id="c"),
        ],
    )
    provider.get_client = MagicMock(return_value=client)

    assert provider.get_models(MagicMock()) == [
        {"id": name, "name": name} for name in ("a", "b", "c")
    ]


@pytest.mark.parametrize(
    "page",
    [
        SimpleNamespace(
            error={"message": "private"}, data=[SimpleNamespace(id="stale")]
        ),
        SimpleNamespace(data="unexpected"),
        SimpleNamespace(data=None),
        SimpleNamespace(data=[]),
    ],
)
def test_rejected_or_invalid_catalog_returns_no_models(page):
    provider = BaseLLM()
    client = MagicMock()
    client.models.list.return_value = page
    provider.get_client = MagicMock(return_value=client)
    assert provider.get_models(MagicMock()) == []


def test_discovery_does_not_log_the_upstream_body():
    provider = BaseLLM()
    client = MagicMock()
    client.models.list.side_effect = ValueError("private response")
    provider.get_client = MagicMock(return_value=client)
    window = MagicMock()

    assert provider.get_models(window) == []
    window.core.debug.log.assert_called_once()
    assert "private response" not in str(window.core.debug.log.call_args)

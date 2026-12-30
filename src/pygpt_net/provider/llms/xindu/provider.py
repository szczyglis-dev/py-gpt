"""Xindu text generation through PyGPT's existing OpenAI-compatible adapters."""

from __future__ import annotations

from pygpt_net.core.types import MODE_LLAMA_INDEX
from pygpt_net.item.model import ModelItem
from pygpt_net.provider.llms.base import BaseLLM

from .config import setup, uses_responses


class XinduLLM(BaseLLM):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.id = "xindu"
        self.name = "Xindu"
        self.type = [MODE_LLAMA_INDEX]

    def setup(self) -> dict:
        return setup()

    def get_openai_compatible_env_names(self):
        # Model-specific overrides for OpenAI must stay with OpenAI.
        return ["XINDU_API_KEY"], []

    def llama(self, window, model: ModelItem, stream: bool = False):
        args = self.prepare_openai_compatible_args(window, model)
        if model.ctx and model.ctx > 0:
            args.setdefault("context_window", model.ctx)
        args = self.inject_llamaindex_http_clients(args, window.core.config)
        if uses_responses(self.id, args["model"]):
            from .responses_agent import XinduResponses

            args.setdefault("is_function_calling_model", model.tool_calls)
            self.log_llama_create(window, model, args, "XinduResponses")
            llm = XinduResponses(**args)
            return window.core.context_manager.configure_llm_for_rolling_context(llm)

        from llama_index.llms.openai_like import OpenAILike

        args.setdefault("is_chat_model", True)
        args.setdefault("is_function_calling_model", model.tool_calls)
        self.log_llama_create(window, model, args, "OpenAILike")
        return OpenAILike(**args)

"""Responses adapter for gateway model IDs outside LlamaIndex's OpenAI catalog."""

from llama_index.core.base.llms.types import LLMMetadata
from llama_index.core.constants import DEFAULT_CONTEXT_WINDOW

from pygpt_net.provider.llms.openai.responses_agent import AgentOpenAIResponses


class XinduResponses(AgentOpenAIResponses):
    is_function_calling_model: bool = False

    @property
    def metadata(self) -> LLMMetadata:
        return LLMMetadata(
            context_window=self.context_window or DEFAULT_CONTEXT_WINDOW,
            num_output=self.max_output_tokens or -1,
            is_chat_model=True,
            is_function_calling_model=self.is_function_calling_model,
            model_name=self.model,
        )

    @property
    def _tokenizer(self):
        # The gateway's model name does not identify a local tiktoken encoding.
        return None

#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ================================================== #
# This file is a part of PYGPT package               #
# Website: https://pygpt.net                         #
# GitHub:  https://github.com/szczyglis-dev/py-gpt   #
# MIT License                                        #
# Created By  : Marcin Szczygliński                  #
# Updated Date: 2026.09.24 18:30:00                  #
# ================================================== #

import base64
import time
from typing import Optional, Dict, Any, List, Tuple

from pygpt_net.core.types import (
    MODE_CHAT,
    MODE_VISION,
    MODE_AUDIO,
    MODE_RESEARCH,
    MODE_AGENT,
    MODE_AGENT_OPENAI,
    MODE_AGENT_LLAMA,
    MODE_AGENT_V2,
    MODE_EXPERT,
    MODE_COMPUTER,
    OPENAI_DISABLE_TOOLS,
)
from pygpt_net.core.bridge.context import BridgeContext, MultimodalContext
from pygpt_net.provider.core.model.compat import (
    is_openai_reasoning_model_id,
    supports_future_computer_mode,
)
from pygpt_net.item.ctx import CtxItem
from pygpt_net.item.model import ModelItem
from pygpt_net.provider.api.reasoning import (
    ensure_reasoning_metadata, is_realtime_reasoning_enabled, store_reasoning,
)

from pygpt_net.item.attachment import AttachmentItem
from pygpt_net.item.preset import PresetItem
from pygpt_net.provider.llms.xindu.config import uses_responses as xindu_uses_responses
from .utils import append_unique_urls, extract_response_urls


class Responses:

    # Responses API modes
    RESPONSES_ALLOWED_MODES = [
        MODE_CHAT,
        MODE_RESEARCH,
        MODE_AGENT,
        MODE_AGENT_LLAMA,
        MODE_AGENT_OPENAI,
        MODE_AGENT_V2,
        MODE_EXPERT,
        MODE_COMPUTER,
    ]

    def __init__(self, window=None):
        """
        Responses API wrapper

        :param window: Window instance
        """
        self.window = window
        self.input_tokens = 0
        self.audio_prev_id = None
        self.audio_prev_expires_ts = None
        self.prev_response_id = None
        self.prev_internal_response_id = None
        self.instruction = None
        self.mcp_tools = None

    @staticmethod
    def _can_resume_server_response(item: Optional[CtxItem]) -> bool:
        """Return whether ``item.msg_id`` is safe as previous_response_id."""
        if item is None or not getattr(item, "msg_id", None):
            return False
        extra = getattr(item, "extra", None)
        return not bool(
            getattr(item, "stopped", False)
            or (isinstance(extra, dict) and extra.get("response_interrupted"))
        )

    def send(
            self,
            context: BridgeContext,
            extra: Optional[Dict[str, Any]] = None
    ):
        """
        Call OpenAI API for chat

        :param context: Bridge context
        :param extra: Extra arguments
        :return: response or stream chunks
        """
        prompt = context.prompt
        stream = context.stream
        max_tokens = int(context.max_tokens or 0)
        system_prompt = context.system_prompt
        mode = context.mode
        model = context.model
        functions = context.external_functions
        attachments = context.attachments
        multimodal_ctx = context.multimodal_ctx
        is_expert_call = context.is_expert_call
        preset = context.preset

        ctx = context.ctx
        if ctx is None:
            ctx = CtxItem()  # create empty context
        user_name = ctx.input_name  # from ctx
        ai_name = ctx.output_name  # from ctx
        self.window.core.context_manager.mark_request_generation(ctx)

        api = self.window.core.api.openai
        client = api.get_client(mode, model)

        # build chat messages
        self.reset_tokens()
        messages = self.build(
            prompt=prompt,
            system_prompt=system_prompt,
            model=model,
            history=context.history,
            attachments=attachments,
            ai_name=ai_name,
            user_name=user_name,
            multimodal_ctx=multimodal_ctx,
            is_expert_call=is_expert_call,  # use separated previous response ID for expert calls
            current_ctx=ctx,
        )
        msg_tokens = self.window.core.tokens.from_messages(
            messages,
            model.id,
        )
        self.input_tokens += msg_tokens

        # check if max tokens not exceeded
        if max_tokens > 0 and model.ctx > 0:
            if msg_tokens + int(max_tokens) > model.ctx:
                max_tokens = model.ctx - msg_tokens - 1
                if max_tokens < 0:
                    max_tokens = 0

        # extra API kwargs
        response_kwargs = {}
        if self.window.core.context_manager.enabled():
            # The local checkpoint/generation mechanism normally rolls the
            # conversation well before the hard model limit. ``auto`` is a
            # provider-side last line of defence for server-only state (hosted
            # tool items/reasoning) that cannot be estimated perfectly locally.
            response_kwargs["truncation"] = "auto"

        # tools prepare
        tools = api.tools.prepare_responses_api(model, functions)

        # Reasoning effort controls model compute independently of the optional
        # readable summary. Never request that summary when live reasoning is off.
        model_id_lc = str(model.id or "").lower()
        reasoning_effort = self.window.core.models.get_reasoning_effort(model)
        show_reasoning = is_realtime_reasoning_enabled(self.window)
        is_reasoning_model = (
            bool(getattr(model, "reasoning_effort", False))
            or is_openai_reasoning_model_id(model_id_lc)
        )
        if is_reasoning_model:
            reasoning_cfg = {}
            if show_reasoning:
                reasoning_cfg["summary"] = "auto"
            if reasoning_effort:
                reasoning_cfg["effort"] = reasoning_effort
            if reasoning_cfg:
                response_kwargs['reasoning'] = reasoning_cfg

        # append remote tools
        tools = api.remote_tools.append_to_tools(
            mode=mode,
            model=model,
            stream=stream,
            is_expert_call= is_expert_call,
            tools= tools,
            preset=preset,
        )

        # tool calls are not supported for some models
        if model.id in OPENAI_DISABLE_TOOLS:
            tools = []  # force disable

        if len(tools) > 0:
            response_kwargs['tools'] = tools

            # OpenAI only returns the complete list of URLs consulted by hosted
            # web search when this field is explicitly included. Inline
            # url_citation annotations contain only the most relevant citations.
            web_tool_types = {
                "web_search",
                "web_search_preview",
                "web_search_2025_08_26",
                "web_search_preview_2025_03_11",
            }
            if any(
                    isinstance(tool, dict) and tool.get("type") in web_tool_types
                    for tool in tools
            ):
                response_kwargs.setdefault("include", []).append(
                    "web_search_call.action.sources"
                )

        # attach previous response ID if available
        if is_expert_call:
            # expert call, use previous response ID from context
            if self.prev_internal_response_id:
                response_kwargs['previous_response_id'] = self.prev_internal_response_id
                self.prev_internal_response_id = None  # reset after use
        else:
            if self.prev_response_id:
                response_kwargs['previous_response_id'] = self.prev_response_id
                self.prev_response_id = None  # reset after use

        if system_prompt:
            response_kwargs['instructions'] = system_prompt

        if mode == MODE_COMPUTER and show_reasoning:
            response_kwargs.setdefault('reasoning', {})["summary"] = "concise"

        model_id = (model.get_ollama_model() or model.id or "").strip() if model.is_ollama() else (model.id or "")
        if not model_id:
            raise ValueError("Model name is required for the API request.")
        request_kwargs = {
            "input": messages,
            "model": model_id,
            "stream": stream,
            **response_kwargs,
        }
        self.window.core.api.logger.log_input(
            type="responses.create", provider=str(model.provider or "openai"),
            kwargs=request_kwargs, input=messages, history=context.history,
            extra=extra, model=model_id, path="client.responses.create",
        )
        response = client.responses.create(**request_kwargs)
        if not stream:
            self.window.core.api.logger.log_output(
                type="responses.create", provider=str(model.provider or "openai"),
                output=response, model=model_id,
            )

        # store previous response ID
        if not stream and response:
            ctx.msg_id = response.id

        return response

    def build(
            self,
            prompt: str,
            system_prompt: str,
            model: ModelItem,
            history: Optional[List[CtxItem]] = None,
            attachments: Optional[Dict[str, AttachmentItem]] = None,
            ai_name: Optional[str] = None,
            user_name: Optional[str] = None,
            multimodal_ctx: Optional[MultimodalContext] = None,
            is_expert_call: bool = False,
            current_ctx: Optional[CtxItem] = None,
    ) -> list:
        """
        Build list of chat messages

        :param prompt: user prompt
        :param system_prompt: system prompt
        :param history: history
        :param model: model item
        :param attachments: attachments
        :param ai_name: AI name
        :param user_name: username
        :param multimodal_ctx: Multimodal context
        :param is_expert_call: if True then expert call, use previous response ID from context
        :param current_ctx: current durable context item, used by continuous-context generations
        :return: messages list
        """
        messages = []
        if is_expert_call:
            self.prev_internal_response_id = None
        else:
            self.prev_response_id = None

        is_tool_output = False  # reset
        runtime_tool_output_msg = None

        # tokens config
        mode = MODE_CHAT
        tool_call_native_enabled = self.window.core.config.get('func_call.native', False)
        used_tokens = self.window.core.tokens.from_user(
            prompt,
            system_prompt,
        )  # threshold and extra included
        max_ctx_tokens = self.window.core.config.get('max_total_tokens')  # max context window

        # fit to max model tokens
        if max_ctx_tokens > model.ctx > 0:
            max_ctx_tokens = model.ctx

        # append messages from context (memory)
        if self.window.core.config.get('use_context'):
            items = self.window.core.ctx.get_history(
                history,
                model.id,
                mode,
                used_tokens,
                max_ctx_tokens,
            )

            break_server_chain = (
                not is_expert_call
                and self.window.core.context_manager.should_break_server_chain(items, current_ctx)
            )
            has_response_id_in_last_item = False
            if items and len(items) > 0 and not break_server_chain:
                last_item = items[-1]
                if self._can_resume_server_response(last_item):
                    has_response_id_in_last_item = True

            for item in items:
                # input
                if item.final_input is not None and item.final_input != "":
                    if not has_response_id_in_last_item:
                        messages.append({
                            "role": "user",
                            "content": item.final_input,
                        })

                # output
                if item.final_output is not None and item.final_output != "":
                    if not has_response_id_in_last_item:
                        msg = {
                            "role": "assistant",
                            "content": item.final_output,
                        }
                    else:
                        msg = {}
                    # append previous audio ID
                    if MODE_AUDIO in model.mode:
                        if item.audio_id:
                            # at first check expires_at - expired audio throws error in API
                            current_timestamp = time.time()
                            audio_timestamp = int(item.audio_expires_ts) if item.audio_expires_ts else 0
                            if audio_timestamp and audio_timestamp > current_timestamp:
                                msg["audio"] = {
                                    "id": item.audio_id
                                }
                        elif self.audio_prev_id:
                            current_timestamp = time.time()
                            audio_timestamp = int(self.audio_prev_expires_ts) if self.audio_prev_expires_ts else 0
                            if audio_timestamp and audio_timestamp > current_timestamp:
                                msg["audio"] = {
                                    "id": self.audio_prev_id
                                }

                    if msg:
                        messages.append(msg)

                    # ---- tool output ----
                    is_tool_output = False  # reset tool output flag
                    is_last_item = item is items[-1] if items else False

                    # MCP approval request
                    if (not break_server_chain and is_last_item and tool_call_native_enabled
                            and item.extra and isinstance(item.extra, dict)):
                        if "mcp_approval_request" in item.extra and isinstance(item.extra["mcp_approval_request"], dict):
                            mcp_approval_request = item.extra["mcp_approval_request"]
                            if "id" in mcp_approval_request:
                                msg = {
                                    "type": "mcp_approval_response",
                                    "approval_request_id": mcp_approval_request["id"],
                                    "approve": True
                                }
                                messages.append(msg)

                    # tool calls
                    if (not break_server_chain and is_last_item and tool_call_native_enabled
                            and item.extra and isinstance(item.extra, dict)):
                        if "tool_calls" in item.extra and isinstance(item.extra["tool_calls"], list):
                            for tool_call in item.extra["tool_calls"]:
                                output_type = "function_call_output"
                                if "type" in tool_call and tool_call["type"] == "function":
                                    output_type = "function_call_output"
                                elif "type" in tool_call and tool_call["type"] == "computer_call":
                                    output_type = "computer_call"

                                if "function" in tool_call:
                                    if "call_id" not in tool_call or "name" not in tool_call["function"]:
                                        continue

                                    if output_type == "function_call_output":
                                        if tool_call["call_id"] and tool_call["function"]["name"]:
                                            if "tool_output" in item.extra and isinstance(item.extra["tool_output"], list):
                                                exact_output = None
                                                legacy_output = None
                                                for tool_output in item.extra["tool_output"]:
                                                    if not isinstance(tool_output, dict):
                                                        continue
                                                    output_cmd = tool_output.get("cmd")
                                                    if output_cmd:
                                                        if output_cmd == tool_call["function"]["name"]:
                                                            exact_output = tool_output
                                                            break
                                                        # A named output belongs to another call; never use it
                                                        # as a positional fallback for this call_id.
                                                        continue
                                                    if legacy_output is None and "result" in tool_output:
                                                        legacy_output = tool_output

                                                tool_output = exact_output or legacy_output
                                                if tool_output is not None:
                                                    msg = {
                                                        "type": "function_call_output",
                                                        "call_id": tool_call["call_id"],
                                                        "output": str(
                                                            tool_output
                                                            if exact_output is not None
                                                            else tool_output.get("result")
                                                        ),
                                                    }
                                                    is_tool_output = True
                                                    messages.append(msg)
                                                    runtime_tool_output_msg = msg

                                    # computer call output
                                    elif output_type == "computer_call":
                                        base64img = self.window.core.api.openai.vision.get_attachment(attachments)
                                        if base64img and "call_id" in tool_call:
                                            if tool_call["call_id"]:
                                                # tool output
                                                msg = {
                                                    "call_id": tool_call["call_id"],
                                                    "type": "computer_call_output",
                                                    "output": {
                                                        "type": "computer_screenshot",
                                                        "image_url": f"data:image/png;base64,{base64img}",
                                                        "detail": "original",
                                                    },
                                                }
                                                # safety checks
                                                if ("pending_safety_checks" in item.extra
                                                        and isinstance(item.extra["pending_safety_checks"], list)
                                                        and self.window.core.security.can_acknowledge_computer_safety(item)):
                                                    safety_checks = []
                                                    for check in item.extra["pending_safety_checks"]:
                                                        safety_checks.append({
                                                            "id": check["id"],
                                                            "code": check["code"],
                                                            "message": check["message"],
                                                        })
                                                    if safety_checks:
                                                        msg["acknowledged_safety_checks"] = safety_checks
                                                is_tool_output = True
                                                messages = [msg]  # replace messages with tool output

                                                # Responses' computer_call_output has a strict screenshot-only
                                                # output schema. If PyGPT could not implement/execute the action,
                                                # report that separately as ordinary input text instead of either
                                                # dropping the error or adding a non-schema field to the tool output.
                                                computer_errors = []
                                                for tool_output in item.extra.get("tool_output") or []:
                                                    if not isinstance(tool_output, dict):
                                                        continue
                                                    result = tool_output.get("result")
                                                    if isinstance(result, dict) and result.get("error"):
                                                        computer_errors.append(str(result.get("error")))
                                                    elif isinstance(result, str) and result.lower().startswith("error"):
                                                        computer_errors.append(result)
                                                if computer_errors:
                                                    error_text = "\n".join(dict.fromkeys(computer_errors))
                                                    messages.append({
                                                        "role": "user",
                                                        "content": [{
                                                            "type": "input_text",
                                                            "text": f"[PyGPT Computer Use executor] Error: {error_text}",
                                                        }],
                                                    })
                                                break

                    # --- previous message ID ---
                    if (not break_server_chain
                            and self._can_resume_server_response(item)
                            and ((item.cmds is None or len(item.cmds) == 0) or is_tool_output)):  # if no cmds before or tool output
                        if is_expert_call:
                            self.prev_internal_response_id = item.msg_id
                        else:
                            self.prev_response_id = item.msg_id  # previous response ID to use in current input

        # A Files I/O tool may attach a local image only for this continuation.
        # Responses API function_call_output supports image/file content directly.
        # Keep the runtime image inside the matching tool output instead of adding
        # a synthetic user message. This is important when the Computer tool is
        # exposed: OpenAI rejects ordinary input_image content combined with
        # previous_response_id in a Computer-enabled continuation.
        if (is_tool_output
                and runtime_tool_output_msg is not None
                and model.is_image_input()
                and attachments):
            runtime_images = {
                key: attachment
                for key, attachment in attachments.items()
                if isinstance(getattr(attachment, "extra", None), dict)
                and attachment.extra.get("runtime_tool_attachment") is True
                and getattr(attachment, "path", None)
                and self.window.core.api.openai.vision.is_image(attachment.path)
            }
            if runtime_images:
                runtime_content = self.window.core.api.openai.vision.build_content(
                    content=str(runtime_tool_output_msg.get("output") or
                                "Image attachment returned by the preceding tool for native analysis."),
                    attachments=runtime_images,
                    responses_api=True,
                )
                runtime_tool_output_msg["output"] = runtime_content

        # use vision and audio if available in current model
        if not is_tool_output:  # append current prompt only if not tool output
            content = str(prompt)
            if model.is_image_input() and mode != MODE_COMPUTER:
                content = self.window.core.api.openai.vision.build_content(
                    content=content,
                    attachments=attachments,
                    responses_api=True,
                )
            if model.is_audio_input():
                content = self.window.core.api.openai.audio.build_content(
                    content=content,
                    multimodal_ctx=multimodal_ctx,
                )

            native_refs = self.window.core.attachments.native.get_refs(attachments, "openai", include_meta=False)
            if native_refs:
                if isinstance(content, str):
                    content = [{"type": "input_text", "text": content}]
                elif not isinstance(content, list):
                    content = [{"type": "input_text", "text": str(content or "")}]
                for ref in native_refs:
                    content.append({
                        "type": "input_file",
                        "file_id": ref["id"],
                    })

            # append current prompt
            messages.append({
                "role": "user",
                "content": content,
            })

        return messages

    def reset_tokens(self):
        """Reset input tokens counter"""
        self.input_tokens = 0

    def get_used_tokens(self) -> int:
        """
        Get input tokens counter

        :return: input tokens
        """
        return self.input_tokens

    def unpack_response(self, mode: str, response, ctx: CtxItem):
        """
        Unpack response from OpenAI API and set context

        :param mode: str - mode of the response (chat, vision, audio)
        :param response: OpenAI API response object
        :param ctx: CtxItem - context item to set the response data
        """
        output = ""
        force_func_call = False  # force function call flag
        show_reasoning = is_realtime_reasoning_enabled(self.window)

        if mode in [
            MODE_CHAT,
            # MODE_VISION,
            MODE_RESEARCH,
            MODE_COMPUTER,
        ]:
            if response.output_text:
                output = response.output_text
            if response.output:
                ctx.tool_calls = self.window.core.command.unpack_tool_calls_responses(
                    response.output,
                )

        ctx.output = output.strip() if output else ""
        ctx.msg_id = response.id
        ctx.set_tokens(
            response.usage.input_tokens,
            response.usage.output_tokens,
        )
        try:
            details = getattr(response.usage, "output_tokens_details", None)
            reasoning_tokens = getattr(details, "reasoning_tokens", 0) if details else 0
            if show_reasoning:
                ensure_reasoning_metadata(ctx, "openai", reasoning_tokens)
        except Exception:
            pass

        files = []
        tool_calls = []

        # image generation
        image_data = [
            output.result
            for output in response.output
            if output.type == "image_generation_call"
        ]
        if image_data:
            img_path = self.window.core.image.gen_unique_path(ctx)
            image_base64 = image_data[0]
            with open(img_path, "wb") as f:
                f.write(base64.b64decode(image_base64))
            self.window.core.filesystem.materialize_runtime_artifact(img_path, ctx=ctx)
            if not isinstance(ctx.images, list):
                ctx.images = []
            ctx.images += [img_path]

        for output in response.output:
            # code interpreter call
            if output.type == "code_interpreter_call":
                code_response = ("\n\n**Code interpreter**\n```python\n"
                                 + output.code
                                 + "\n\n```\n-----------\n"
                                 + response.output_text.strip())
                ctx.output = code_response
            elif output.type == "message":
                if output.content:
                    for content in output.content:
                        if content.annotations:
                            for annotation in content.annotations:
                                # url citation
                                if annotation.type == "url_citation":
                                    ctx.urls = append_unique_urls(
                                        ctx.urls,
                                        [getattr(annotation, "url", None)],
                                    )
                                # container file citation
                                elif annotation.type == "container_file_citation":
                                    container_id = annotation.container_id
                                    file_id = annotation.file_id
                                    files.append({
                                        "container_id": container_id,
                                        "file_id": file_id,
                                    })

            # computer use
            elif output.type == "computer_call":
                id = output.id
                call_id = output.call_id
                computer = self.window.core.api.openai.computer
                tool_calls, is_call = computer.handle_actions(
                    id=id,
                    call_id=call_id,
                    actions=computer.get_actions(output),
                    tool_calls=tool_calls,
                )
                computer.store_pending_safety_checks(ctx, output)
                if is_call:
                    force_func_call = True  # force function call for computer use

            elif output.type == "reasoning" and show_reasoning:
                summaries = []
                for summary in getattr(output, "summary", None) or []:
                    if getattr(summary, "type", "") == "summary_text" and getattr(summary, "text", None):
                        summaries.append(str(summary.text))
                if summaries:
                    store_reasoning(
                        ctx, provider="openai", text="".join(summaries),
                        kind="summary", raw=False, visible=True,
                    )

            # MCP: list tools
            elif output.type == "mcp_list_tools":
                tools = output.tools
                self.mcp_tools = tools  # store MCP tools for later use
                ctx.meta.extra = {
                    "mcp_tools": tools,
                }
                self.window.core.ctx.save(ctx.meta.id)

            # MCP: tool call
            elif output.type == "mcp_call":
                call = {
                    "id": output.id,
                    "type": "mcp_call",
                    "approval_request_id": output.approval_request_id,
                    "arguments": output.arguments,
                    "error": output.error,
                    "name": output.name,
                    "output": output.output,
                    "server_label": output.server_label,
                }
                ctx.extra["mcp_call"] = call

            # MCP: approval request
            elif output.type == "mcp_approval_request":
                call = {
                    "id": output.id,
                    "type": "mcp_call",
                    "arguments": output.arguments,
                    "name": output.name,
                    "server_label": output.server_label,
                }
                ctx.extra["mcp_approval_request"] = call

        # Merge all URL sources from the final Responses API object. This adds
        # web_search_call.action.sources (full consulted list) and also acts as a
        # fallback for url_citation annotations that may not have been handled
        # above due to an SDK shape change.
        ctx.urls = append_unique_urls(ctx.urls, extract_response_urls(response))

        # computer use tool calls (other functions are handled before)
        if tool_calls:
            ctx.force_call = force_func_call
            self.window.core.debug.info("[chat] Tool calls found, unpacking...")
            self.window.core.command.unpack_tool_calls_chunks(ctx, tool_calls)

        # if files from container are found, download them and append to ctx
        if files:
            self.window.core.debug.info("[chat] Container files found, downloading...")
            try:
                self.window.core.api.openai.container.download_files(ctx, files)
            except Exception as e:
                self.window.core.debug.error(f"[chat] Error downloading container files: {e}")


    def unpack_agent_response(self, result, ctx: CtxItem) -> Tuple[str, str]:
        """
        Unpack agent response and set context

        :param result: Agent response result
        :param ctx: CtxItem - context item to set the response data
        :return: Final output string, response ID
        """
        files = []
        final_output = result.final_output
        response_id = result.last_response_id

        for item in result.new_items:
            raw_item = getattr(item, "raw_item", None)
            if raw_item is not None:
                # Reuse the response URL extractor by wrapping a single raw output
                # item. This also handles web_search_call.action.sources if the
                # Agents SDK exposes them.
                ctx.urls = append_unique_urls(
                    ctx.urls,
                    extract_response_urls({"output": [raw_item]}),
                )
            if (
                    item.type == "tool_call_item"
                    and item.raw_item.type == "image_generation_call"
                    and (img_result := item.raw_item.result)
            ):
                img_path = self.window.core.image.gen_unique_path(ctx)
                with open(img_path, "wb") as f:
                    f.write(base64.b64decode(img_result))
                self.window.core.filesystem.materialize_runtime_artifact(img_path, ctx=ctx)
                if not isinstance(ctx.images, list):
                    ctx.images = []
                ctx.images += [img_path]
            elif (
                    item.type == "tool_call_item"
                    and item.raw_item.type == "code_interpreter_call"
            ):
                code_response = ("\n\n**Code interpreter**\n```python\n"
                                 + item.raw_item.code
                                 + "\n\n```\n-----------\n"
                                 + final_output.strip())
                final_output = code_response
            elif (
                    item.type == "message_output_item"
                    and item.raw_item.type == "message"
                    and item.raw_item.content
            ):
                for content in item.raw_item.content:
                    if content.annotations:
                        for annotation in content.annotations:
                            # url citation
                            if annotation.type == "url_citation":
                                ctx.urls = append_unique_urls(
                                    ctx.urls,
                                    [getattr(annotation, "url", None)],
                                )
                            # container file citation
                            elif annotation.type == "container_file_citation":
                                container_id = annotation.container_id
                                file_id = annotation.file_id
                                files.append({
                                    "container_id": container_id,
                                    "file_id": file_id,
                                })

        # if files from container are found, download them and append to ctx
        if files:
            self.window.core.debug.info("[chat] Container files found, downloading...")
            try:
                self.window.core.api.openai.container.download_files(ctx, files)
            except Exception as e:
                self.window.core.debug.error(f"[chat] Error downloading container files: {e}")

        return final_output, response_id

    def is_enabled(
            self,
            model: ModelItem,
            mode: str,
            parent_mode: str = None,
            is_expert_call: bool = False,
            preset: Optional[PresetItem] = None,
    ) -> bool:
        """
        Check if responses API is allowed for the given model and mode

        :param model:
        :param mode:
        :param parent_mode:
        :param is_expert_call:
        :param preset: PresetItem, used for expert calls
        :return: True if responses API is allowed, False otherwise
        """
        if mode == MODE_COMPUTER:
            return True  # required, even if agent plugin active

        if model is not None and xindu_uses_responses(model.provider, model.id):
            return (
                mode in self.RESPONSES_ALLOWED_MODES
                and (parent_mode or mode) in self.RESPONSES_ALLOWED_MODES
            )

        allowed = False  # default is not to use responses API
        if model is not None:
            if model.is_gpt():
                effective_parent_mode = parent_mode or mode

                # GA Computer Use is a Responses API tool. When it is enabled
                # from Remote Tools, force the Responses path regardless of the
                # user's generic api_use_responses preference; otherwise the
                # setting would be silently ignored by Chat Completions.
                preset_computer_use = False
                if is_expert_call and preset and preset.remote_tools:
                    preset_tools = {
                        item.strip() for item in str(preset.remote_tools).split(",") if item.strip()
                    }
                    preset_computer_use = "computer_use" in preset_tools

                remote_computer_use = bool(
                    (model.has_mode(MODE_COMPUTER)
                     or supports_future_computer_mode(model.provider, model.id))
                    and (
                        self.window.core.llm.get("openai").is_remote_tool_enabled("computer_use")
                        or preset_computer_use
                    )
                )
                if (remote_computer_use
                        and mode in self.RESPONSES_ALLOWED_MODES
                        and effective_parent_mode in self.RESPONSES_ALLOWED_MODES):
                    allowed = True
                # check mode
                elif (mode in self.RESPONSES_ALLOWED_MODES
                        and effective_parent_mode in self.RESPONSES_ALLOWED_MODES
                        and self.window.core.llm.get_config('openai', 'responses_api', False)):
                    allowed = True  # use responses API for chat mode, only OpenAI models

                    # Expert manager requests use the same global Responses
                    # setting as Chat. Headless Expert instances are executed by
                    # the Agents v2 LLM runtime and no longer have separate API
                    # transport configuration here.
        return allowed


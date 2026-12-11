#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ================================================== #
# This file is a part of PYGPT package               #
# Website: https://pygpt.net                         #
# GitHub:  https://github.com/szczyglis-dev/py-gpt   #
# MIT License                                        #
# Created By  : Marcin Szczygliński                  #
# Updated Date: 2026.08.13 16:00:00                  #
# ================================================== #

import os
import wave
import base64

from .base import BaseProvider

from pygpt_net.provider.core.model.compat import version_at_least


_DEFAULT_GEMINI_TTS = "gemini-3.8-flash-lite-tts"
_LEGACY_GEMINI_TTS = "gemini-2.5-flash-preview-tts"
_GEMINI_TTS_UPGRADES = {
    _LEGACY_GEMINI_TTS: _DEFAULT_GEMINI_TTS,
    "gemini-2.5-pro-preview-tts": "gemini-3.8-flash-tts",
    "gemini-3.1-flash-tts-preview": _DEFAULT_GEMINI_TTS,
}


class GoogleGenAITextToSpeech(BaseProvider):
    def __init__(self, *args, **kwargs):
        """
        Google GenAI Text-to-Speech provider (Gemini TTS via API).

        :param args: args
        :param kwargs: kwargs
        """
        super(GoogleGenAITextToSpeech, self).__init__(*args, **kwargs)
        self.plugin = kwargs.get("plugin")
        self.id = "google_genai_tts"
        self.name = "Google GenAI TTS"

        # Known preview TTS models; later numbered Gemini TTS models are accepted too.
        self.allowed_models = [
            "gemini-2.5-flash-preview-tts",
            "gemini-2.5-pro-preview-tts",
        ]

        # Prebuilt voice names exposed by Gemini TTS
        # Keep list in sync with official docs; fallback to "Puck" if invalid.
        self.allowed_voices = [
            "Zephyr", "Puck", "Charon", "Kore", "Fenrir", "Leda", "Orus",
            "Aoede", "Callirrhoe", "Autonoe", "Enceladus", "Iapetus",
            "Umbriel", "Algieba", "Despina", "Erinome", "Algenib",
            "Rasalgethi", "Laomedeia", "Achernar", "Alnilam", "Schedar",
            "Gacrux", "Pulcherrima", "Achird", "Zubenelgenubi",
            "Vindemiatrix", "Sadachbia", "Sadaltager", "Sulafat",
        ]

    def init_options(self):
        """Initialize options"""
        # Keep option names consistent with the app style; simple text fields are enough.
        self.plugin.add_option(
            "google_genai_tts_model",
            type="text",
            value="",
            label="Model",
            tab="google_genai_tts",
            description="Leave empty for the backend default, or enter a Gemini TTS model ID.",
        )
        self.plugin.add_option(
            "google_genai_tts_voice",
            type="text",
            value="Kore",
            label="Voice",
            tab="google_genai_tts",
            description="Specify voice, e.g.: Puck, Kore, Charon, Leda, Zephyr... (case-sensitive)",
            urls={
                "Voices": "https://ai.google.dev/gemini-api/docs/speech-generation"
            },
        )

    def speech(self, text: str) -> str:
        """
        Text to speech synthesis using Google GenAI (Gemini TTS).

        :param text: text to synthesize
        :return: path to generated audio file
        """
        # Get pre-configured GenAI client
        client = self.plugin.window.core.api.google.get_client()

        # Resolve path where audio should be written
        path = self.prepare_output_path("wav")

        # The Gemini Developer API shutdown does not apply to other backends.
        config = self.plugin.window.core.llm
        base_url = os.getenv("GOOGLE_GEMINI_BASE_URL", "").rstrip("/")
        native = not config.get_config("google", "use_vertex", False) and (
            not base_url or base_url == "https://generativelanguage.googleapis.com"
        )
        default_model = _DEFAULT_GEMINI_TTS if native else _LEGACY_GEMINI_TTS
        configured = self.plugin.get_option_value("google_genai_tts_model")
        model = self._normalize_model_name(configured or default_model)
        if native:
            model = _GEMINI_TTS_UPGRADES.get(model, model)
        if model not in self.allowed_models and not (
                "tts" in model.lower()
                and version_at_least(model, "gemini-", (2, 5))
        ):
            model = default_model

        # Validate/select voice
        voice = self.plugin.get_option_value("google_genai_tts_voice") or "Kore"
        # if voice not in self.allowed_voices:
            # voice = "Kore"

        # Build generation config for audio modality + voice
        # Using explicit types for clarity and forward-compatibility
        try:
            from google.genai import types
        except Exception as ex:
            # Fail fast if SDK is missing or incompatible
            raise RuntimeError("google.genai SDK is not available. Please install/update Google GenAI SDK.") from ex

        if native and model in _GEMINI_TTS_UPGRADES.values():
            options = {"http_options": types.HttpOptions(api_version="v1beta")}
        else:
            options = {"temperature": 0.8}

        gen_config = types.GenerateContentConfig(
            response_modalities=["AUDIO"],
            speech_config=types.SpeechConfig(
                voice_config=types.VoiceConfig(
                    prebuilt_voice_config=types.PrebuiltVoiceConfig(
                        voice_name=voice
                    )
                )
            ),
            **options,
        )

        # Perform TTS request
        response = client.models.generate_content(
            model=model,
            contents=text,
            config=gen_config,
        )

        audio = self._extract_audio_bytes(response)
        self._save_wav(path, audio, channels=1, rate=24000, sample_width=2)

        return str(path)

    def _extract_audio_bytes(self, response) -> bytes:
        """
        Extract audio bytes from a generate_content response.

        :param response: Google GenAI response object
        :return: WAV or raw PCM bytes
        """
        # Defensive extraction to support minor SDK variations
        data = None
        try:
            cand = response.candidates[0]
            part = cand.content.parts[0]
            if getattr(part, "inline_data", None) and getattr(part.inline_data, "data", None):
                data = part.inline_data.data
        except Exception:
            pass

        if data is None:
            # Some SDK builds may return base64 str; try resolving alternative layout
            try:
                parts = getattr(response, "candidates", [])[0].content.parts
                for p in parts:
                    if getattr(p, "inline_data", None) and getattr(p.inline_data, "data", None):
                        data = p.inline_data.data
                        break
            except Exception:
                pass

        if data is None:
            raise RuntimeError("No audio data returned by Gemini TTS response.")

        # Normalize to raw bytes
        if isinstance(data, (bytes, bytearray)):
            return bytes(data)
        if isinstance(data, str):
            # Fallback: treat as base64-encoded audio
            return base64.b64decode(data)

        # Last resort: try bytes() cast
        try:
            return bytes(data)
        except Exception as ex:
            raise RuntimeError("Unsupported audio payload type returned by Gemini TTS.") from ex

    def _save_wav(
            self,
            filename: str,
            pcm_bytes: bytes,
            channels: int = 1,
            rate: int = 24000,
            sample_width: int = 2
    ):
        """
        Save WAV audio, wrapping older headerless PCM if necessary.

        :param filename: output WAV file path
        :param pcm_bytes: complete WAV file or raw PCM bytes
        :param channels: number of audio channels (1=mono, 2=stereo)
        :param rate: sample rate in Hz (e.g., 24000)
        :param sample_width: sample width in bytes (e.g., 2 for 16-bit)
        """
        # Ensure parent directory exists
        os.makedirs(os.path.dirname(filename), exist_ok=True)

        # Gemini 3.8 TTS returns WAV by default; don't wrap the RIFF header.
        if pcm_bytes.startswith(b"RIFF") and pcm_bytes[8:12] == b"WAVE":
            with open(filename, "wb") as wav_file:
                wav_file.write(pcm_bytes)
            return

        with wave.open(filename, "wb") as wf:
            wf.setnchannels(channels)
            wf.setsampwidth(sample_width)  # bytes per sample (2 -> 16-bit)
            wf.setframerate(rate)
            wf.writeframes(pcm_bytes)

    def _normalize_model_name(self, model: str) -> str:
        """
        Normalize model id (strip optional 'models/' prefix).

        :param model: model id
        """
        try:
            return model.split("/")[-1]
        except Exception:
            return model

    def is_configured(self) -> bool:
        """
        Check if provider is configured

        :return: True if configured, False otherwise
        """
        api_key = self.plugin.window.core.llm.get_config("google", "api_key")
        return api_key is not None and api_key != ""

    def get_config_message(self) -> str:
        """
        Return message to display when provider is not configured

        :return: message
        """
        return "Google GenAI API key is not set yet. Please configure it in settings."

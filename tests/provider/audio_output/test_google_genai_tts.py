import base64
import io
import wave
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from pygpt_net.provider.audio_output.google_genai_tts import GoogleGenAITextToSpeech


@pytest.mark.parametrize(
    "configured,vertex,endpoint,expected,uses_new_api",
    [
        (None, False, None, "gemini-3.8-flash-lite-tts", True),
        ("models/gemini-2.5-flash-preview-tts", False, None, "gemini-3.8-flash-lite-tts", True),
        ("gemini-2.5-pro-preview-tts", False, None, "gemini-3.8-flash-tts", True),
        ("gemini-3.1-flash-tts-preview", False, None, "gemini-3.8-flash-lite-tts", True),
        ("gemini-3.8-flash-tts", False, None, "gemini-3.8-flash-tts", True),
        ("invalid", False, None, "gemini-3.8-flash-lite-tts", True),
        ("gemini-4-flash-tts", False, None, "gemini-4-flash-tts", False),
        (None, True, None, "gemini-2.5-flash-preview-tts", False),
        ("gemini-2.5-pro-preview-tts", False, "https://tts.example", "gemini-2.5-pro-preview-tts", False),
    ],
)
def test_gemini_tts_model_and_audio(
    monkeypatch, tmp_path, configured, vertex, endpoint, expected, uses_new_api
):
    if endpoint is None:
        monkeypatch.delenv("GOOGLE_GEMINI_BASE_URL", raising=False)
    else:
        monkeypatch.setenv("GOOGLE_GEMINI_BASE_URL", endpoint)

    pcm = b"\x01\x00\x02\x00"
    if uses_new_api:
        wav = io.BytesIO()
        with wave.open(wav, "wb") as stream:
            stream.setparams((1, 2, 24000, 0, "NONE", "not compressed"))
            stream.writeframes(pcm)
        audio = base64.b64encode(wav.getvalue()).decode()
    else:
        audio = pcm

    part = SimpleNamespace(inline_data=SimpleNamespace(data=audio))
    response = SimpleNamespace(candidates=[SimpleNamespace(
        content=SimpleNamespace(parts=[part]),
    )])
    client = MagicMock()
    client.models.generate_content.return_value = response
    plugin = MagicMock()
    plugin.output_file = "speech.mp3"
    plugin.get_option_value.side_effect = {
        "google_genai_tts_model": configured,
        "google_genai_tts_voice": "Puck",
    }.get
    plugin.window = SimpleNamespace(core=SimpleNamespace(
        config=SimpleNamespace(path=str(tmp_path)),
        api=SimpleNamespace(google=SimpleNamespace(get_client=lambda: client)),
        llm=SimpleNamespace(get_config=lambda *_: vertex),
    ))

    output = Path(GoogleGenAITextToSpeech(plugin=plugin).speech("Hello!"))
    assert output.suffix == ".wav"
    request = client.models.generate_content.call_args.kwargs
    assert request["model"] == expected
    assert request["contents"] == "Hello!"
    assert request["config"].response_modalities == ["AUDIO"]
    assert request["config"].speech_config.voice_config.prebuilt_voice_config.voice_name == "Puck"
    if uses_new_api:
        assert request["config"].http_options.api_version == "v1beta"
        assert request["config"].temperature is None
        assert output.read_bytes() == wav.getvalue()
    else:
        assert request["config"].http_options is None
        assert request["config"].temperature == 0.8
    with wave.open(str(output), "rb") as decoded:
        assert decoded.getframerate() == 24000
        assert decoded.readframes(decoded.getnframes()) == pcm

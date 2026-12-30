"""Xindu settings shared by the model importer and chat clients."""

API_BASE = "https://xindu.xyz/v1"


def uses_responses(provider_id: str, model_id: str | None) -> bool:
    return provider_id == "xindu" and model_id == "gpt-6.3-astra"


def setup() -> dict:
    return {
        "openai_compatible": True,
        "settings": {
            "api_key": {
                "type": "str",
                "default": "",
                "secret": True,
                "env": ["XINDU_API_KEY"],
                "urls": {"Get API key": "https://xindu.xyz"},
            },
            "api_base": {
                "type": "str",
                "default": API_BASE,
            },
        },
    }

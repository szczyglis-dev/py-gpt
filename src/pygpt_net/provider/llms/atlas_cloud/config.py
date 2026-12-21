#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ================================================== #
# This file is a part of PYGPT package               #
# Website: https://pygpt.net                         #
# GitHub:  https://github.com/szczyglis-dev/py-gpt   #
# MIT License                                        #
# ================================================== #

def setup() -> dict:
    return {
        "openai_compatible": True,
        "settings": {
            "api_key": {
                "type": "str",
                "default": "",
                "secret": True,
                "urls": {"API Keys": "https://console.atlascloud.ai/api-keys?utm_source=github&utm_medium=link&utm_campaign=py-gpt"},
            },
            "api_base": {
                "type": "str",
                "default": "https://api.atlascloud.ai/v1",
            },
        }
    }

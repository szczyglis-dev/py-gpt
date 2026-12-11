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

ITERACOMPUTE_DEFAULT_BASE_URL = "https://api.iteracompute.com/v1"


def setup() -> dict:
    return {
        "openai_compatible": True,
        "settings": {
            "api_key": {
                "type": "str",
                "default": "",
                "secret": True,
                "env": ["ITERACOMPUTE_API_KEY"],
                "urls": {"API Keys": "https://iteracompute.com/api-keys"},
            },
            "api_base": {
                "type": "str",
                "default": ITERACOMPUTE_DEFAULT_BASE_URL,
                "env": ["ITERACOMPUTE_API_BASE"],
            },
        },
    }

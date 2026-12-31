#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# ================================================== #
# This file is a part of PYGPT package               #
# Website: https://pygpt.net                         #
# GitHub:  https://github.com/szczyglis-dev/py-gpt   #
# MIT License                                        #
# Created By  : Marcin Szczygliński                  #
# Updated Date: 2026.12.31 00:00:00                  #
# ================================================== #

LXMONE_DEFAULT_BASE_URL = "https://lxmone.xyz/v1"


def setup() -> dict:
    return {
        "openai_compatible": True,
        "settings": {
            "api_key": {
                "type": "str",
                "default": "",
                "secret": True,
                "env": ["LXMONE_API_KEY"],
                "urls": {"API Keys": "https://lxmone.xyz"},
            },
            "api_base": {
                "type": "str",
                "default": LXMONE_DEFAULT_BASE_URL,
                "env": ["LXMONE_API_BASE"],
            },
        }
    }

# -*- coding: utf-8 -*-
REGISTRY = {}

def register(mid, name=""):
    def deco(fn):
        REGISTRY[int(mid)] = {"fn": fn, "name": name or fn.__name__}
        return fn
    return deco

# 注意：必须在 register 定义之后再 import，否则循环导入
from . import login  # noqa: E402,F401

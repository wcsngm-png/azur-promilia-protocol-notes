# -*- coding: utf-8 -*-
"""5001 之前的初始同步序列。

来源：两次官服抓包（capture/sessions/game_215449_16355 与 game_220805_18955）
对齐后得到的 80 帧顺序，稳定可复现：

  SequenceMatcher 两次对比只有两处差异
    本次多出:  18045
    本次缺少:  11014 9600 10500 10505 11250 9201 6563 6567 6075（条件帧）

官服实测（game_220805_18955 / official_1810020247）：
  5014(63) 5011(73) 5015(51) 10701(2170) ... 共 80 帧 ... 然后 5001(4036)

很多帧的 total 正好 49 字节 = 25 头 + 24 GCM 开销 → payload 为空。
所以这里构造不出来的 mid 直接发空 payload，跟官服一致。

顺序清单落盘在 out/pre5001_official.json，可用环境变量覆盖：
  AZUR_PRE5001_ORDER=0      关闭按官方顺序推送（退回 loginpack 老逻辑）
  AZUR_PRE5001_ORDER=1      按官方顺序（默认）
  AZUR_PRE5001_ORDER=strict 官方顺序 + 把构造不出来的也发空帧
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schema
import loginpack

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
ORDER_JSON = os.path.join(ROOT, "out", "pre5001_official.json")

# 这三条以及 5001 本身由 kcp_replay 的 5001 分支单独处理
HANDLED = {5014, 5011, 5015}

_cache = {"ids": None}


def order_ids():
    if _cache["ids"] is not None:
        return _cache["ids"]
    ids = []
    try:
        d = json.load(open(ORDER_JSON, encoding="utf-8"))
        ids = [int(x["id"]) for x in d.get("pre5001", [])]
    except Exception as e:
        print("[prelogin] 读取 %s 失败: %s" % (os.path.basename(ORDER_JSON), e), flush=True)
    _cache["ids"] = ids
    return ids


def allow_set():
    """闸门白名单：官方登录序列里的 mid 都放行"""
    return set(order_ids())


def build():
    """返回 [(mid, payload, real_len)]，按官服顺序"""
    out = []
    strict = os.environ.get("AZUR_PRE5001_ORDER", "1") == "strict"
    ids = order_ids()
    if not ids:
        # 没有顺序清单就退回 loginpack
        for mid, pb, real in loginpack.build_all():
            if mid in HANDLED:
                continue
            out.append((mid, pb, real))
        return out
    for mid in ids:
        if mid in HANDLED:
            continue
        pb = loginpack.build_for(mid)
        if not pb and not strict:
            # 空 payload 也要发：官服这些帧本来就只有一个头
            pass
        out.append((mid, pb, len(pb)))
    return out

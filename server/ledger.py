# -*- coding: utf-8 -*-
"""最小账本：JSON + 原子写 + 硬保护（照抄 GF2 的教训）。

铁律：测试必须隔离账本——
  os.environ["AZUR_LEDGER_STATE"] = "work/server/tmp/xxx.json"
否则 save() 直接抛 RuntimeError，避免冲掉线上状态。
"""
import json, os, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT = os.path.join(HERE, "..", "..", "out", "ledger_state.json")

def path():
    return os.environ.get("AZUR_LEDGER_STATE") or DEFAULT

def load():
    p = path()
    if os.path.exists(p):
        try:
            return json.load(open(p, encoding="utf8"))
        except Exception:
            pass
    return {"players": {}, "items": {}, "session": {}}

def save(state):
    p = path()
    if "AZUR_LEDGER_STATE" not in os.environ and os.environ.get("AZUR_ALLOW_LIVE_WRITE") != "1":
        raise RuntimeError("拒绝写线上账本：请设置 AZUR_LEDGER_STATE（测试）或 AZUR_ALLOW_LIVE_WRITE=1（生产）")
    os.makedirs(os.path.dirname(os.path.abspath(p)), exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(os.path.abspath(p)))
    with os.fdopen(fd, "w", encoding="utf8") as f:
        json.dump(state, f, ensure_ascii=False, indent=1)
    os.replace(tmp, p)
    return p

# -*- coding: utf-8 -*-
"""schema 默认实例生成器（v3）
规则：
· 标量 → 0
· 嵌套消息（在 proto_index 里确实存在的）→ 递归 {}（非 repeated 才需要）
· 枚举/未解析类型 → **跳过**（按 varint 编会写坏，按 submessage 编也会写坏）
· repeated → 省略
"""
import sys, json
sys.path.insert(0, "work/server")
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import pbcodec

_idx = json.load(open("out/dump/proto_index.json", encoding="utf-8"))
SCALARS = {"uint32", "int32", "uint64", "int64", "bool", "float", "double", "sint32", "sint64", "fixed32", "fixed64"}

def _resolve(t):
    """把 .cs.X / Protocal.Cs.X / protocal.cs.X 归一成 protocal.cs.X 并确认在索引里"""
    if t.startswith("protocal.cs."):
        k = t
    elif t.startswith("Protocal.Cs.") or t.startswith(".cs."):
        k = "protocal.cs." + t.split(".")[-1]
    else:
        return None
    return k if k in _idx else None

def default_for(key, depth=0):
    d = _idx.get(key)
    if not d or depth > 4:
        return {}
    out = {}
    for f in d.get("fields", []):
        if f.get("repeated"):
            continue
        t = str(f.get("type", ""))
        name = f["name"]
        if t in SCALARS:
            out[name] = 0
            continue
        if t in ("string", "bytes"):
            continue
        sub = _resolve(t)
        if sub:
            out[name] = default_for(sub, depth + 1)
        # 枚举 / UNRESOLVED → 跳过
    return out

def payload_for(mid, schema_mod):
    k = (schema_mod.DISPATCH.get(mid) or {}).get("rsp_key")
    if not k:
        return None, None
    try:
        return k, pbcodec.encode(k, default_for(k))
    except Exception:
        return k, None

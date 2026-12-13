# -*- coding: utf-8 -*-
"""最小 protobuf 线格式编解码器（protobuf-net 兼容的 wire 格式）。

不依赖 protobuf 库：只用 out/dump/proto_index.json 里的 tag/type 表。
支持：varint / zigzag / fixed32 / fixed64 / length-delimited（string, bytes, 嵌套 message, packed repeated）
"""
import struct
from schema import PROTO, resolve

VARINT = {"int32", "int64", "uint32", "uint64", "sint32", "sint64", "bool", "enum"}
FIXED32 = {"float", "fixed32", "sfixed32"}
FIXED64 = {"double", "fixed64", "sfixed64"}

def _varint(n):
    if n < 0:
        n += 1 << 64
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)

def _read_varint(b, i):
    shift = 0
    val = 0
    while True:
        c = b[i]; i += 1
        val |= (c & 0x7F) << shift
        if not (c & 0x80):
            return val, i
        shift += 7
        if shift > 70:
            raise ValueError("varint too long")

def _zigzag(n):
    return (n << 1) ^ (n >> 63) if n < 0 else (n << 1)

def _unzigzag(n):
    return (n >> 1) ^ -(n & 1)

def _is_msg(t):
    return t not in VARINT and t not in FIXED32 and t not in FIXED64 and t not in ("string", "bytes", "double")

import os as _os


def _zz(n):
    n = int(n)
    return (n << 1) if n >= 0 else ((-n << 1) - 1)


def _pre_zigzag(msg_key, obj):
    """[FIX-75] 客户端把 Position.x/y/z 当 sint32 解。

    实测证据：我们发 (57936, 10538, 24455)，客户端日志显示 (289.68, 52.69, -122.28)，
    正好是 ZigZag 解码的结果（偶数→正、奇数→负）。同一个包里 area_id=102000
    却是按普通 int32 解（客户端自己上传的也是 102000），说明**字段级**类型不同，
    而我们的 proto 索引把 Position 三个轴错标成了 int32。

    开关 AZUR_ZZ_POS=1 时，在编码前把坐标先 ZigZag 一次，客户端解回来就是原值。
    注意：开这个开关后，AZUR_SPAWN_POS 必须填**真实值**（57936,10538,24455），
    不能再填预编码过的 115872。默认关闭，保持现有行为不变。
    """
    if _os.environ.get('AZUR_ZZ_POS', '0') != '1':
        return obj
    if msg_key != 'protocal.cs.Position' or not isinstance(obj, dict):
        return obj
    out = dict(obj)
    for _k in ('x', 'y', 'z'):
        _v = out.get(_k)
        if isinstance(_v, int):
            out[_k] = _zz(_v)
    return out


def encode(msg_key, obj):
    obj = _pre_zigzag(msg_key, obj)
    fields = PROTO[msg_key]["fields"]
    out = bytearray()
    for f in fields:
        tag, name, typ, rep = f["tag"], f["name"], f["type"], f["repeated"]
        val = obj.get(name)
        if val is None:
            continue
        items = val if rep else [val]
        for v in items:
            if typ == "bool":
                out += _varint(tag << 3) + _varint(1 if v else 0)
            elif typ in ("int32", "int64", "uint32", "uint64", "enum"):
                out += _varint(tag << 3) + _varint(int(v))
            elif typ in ("sint32", "sint64"):
                out += _varint(tag << 3) + _varint(_zigzag(int(v)))
            elif typ in FIXED32:
                out += _varint((tag << 3) | 5) + struct.pack("<f" if typ == "float" else "<i", v)
            elif typ in FIXED64:
                out += _varint((tag << 3) | 1) + struct.pack("<d" if typ == "double" else "<q", v)
            elif typ in ("string", "bytes"):
                raw = v.encode("utf-8") if isinstance(v, str) else bytes(v)
                out += _varint((tag << 3) | 2) + _varint(len(raw)) + raw
            else:
                sub = resolve(typ)
                if sub:
                    raw = encode(sub, v)
                    out += _varint((tag << 3) | 2) + _varint(len(raw)) + raw
                elif isinstance(v, int) and not isinstance(v, bool):
                    # [R22] 未解析枚举类型（如 Protocal.Cs.SkillVerifyType / FightObjType）必须按 varint (wt=0) 编码，
                    #   否则编成 wt=2 空字节会让客户端 protobuf-net 抛 Invalid wire-type 丢弃整条 10706！
                    out += _varint(tag << 3) + _varint(int(v))
                else:
                    raw = bytes(v) if isinstance(v, (bytes, bytearray)) else b""
                    out += _varint((tag << 3) | 2) + _varint(len(raw)) + raw
    return bytes(out)

def decode(msg_key, data, _depth=0):
    if _depth > 16:
        raise ValueError("nesting too deep")
    fields = PROTO[msg_key]["fields"]
    by_tag = {f["tag"]: f for f in fields}
    obj = {}
    i = 0
    n = len(data)
    while i < n:
        key, i = _read_varint(data, i)
        tag, wt = key >> 3, key & 7
        f = by_tag.get(tag)
        if wt == 0:
            val, i = _read_varint(data, i)
            if f and f["type"] in ("sint32", "sint64"):
                val = _unzigzag(val)
            if f and f["type"] == "bool":
                val = bool(val)
        elif wt == 5:
            val = struct.unpack_from("<f" if (f and f["type"] == "float") else "<i", data, i)[0]; i += 4
        elif wt == 1:
            val = struct.unpack_from("<d" if (f and f["type"] == "double") else "<q", data, i)[0]; i += 8
        elif wt == 2:
            ln, i = _read_varint(data, i)
            raw = data[i:i+ln]; i += ln
            # [R22] 支持 protobuf packed repeated varint（如 uint64[]/uint32[]/int32[]/bool[]）
            if f and f["repeated"] and f["type"] in ("int32", "int64", "uint32", "uint64", "sint32", "sint64", "bool", "enum"):
                p, pn = 0, len(raw)
                lst = obj.setdefault(f["name"], [])
                while p < pn:
                    pv, p = _read_varint(raw, p)
                    if f["type"] in ("sint32", "sint64"):
                        pv = _unzigzag(pv)
                    elif f["type"] == "bool":
                        pv = bool(pv)
                    lst.append(pv)
                continue
            if f and f["type"] == "string":
                val = raw.decode("utf-8", "replace")
            elif f and f["type"] == "bytes":
                val = raw
            elif f:
                sub = resolve(f["type"])
                val = decode(sub, raw, _depth + 1) if sub else raw
            else:
                val = raw
        else:
            break
        if not f:
            continue
        if f["repeated"]:
            obj.setdefault(f["name"], []).append(val)
        else:
            obj[f["name"]] = val
    return obj

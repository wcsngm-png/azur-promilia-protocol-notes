# -*- coding: utf-8 -*-
"""protobuf 线格式守卫。

背景：out/dump/proto_index.json 里有一部分字段类型是 UNRESOLVED_xxxx / 只有短名，
pbcodec 遇到这些类型会退化成"空 length-delimited message"编码（tag<<3|2, len=0）。
如果客户端的真实类型是 enum（varint），线类型就对不上，protobuf-net 会抛

    ProtoException: Invalid wire-type; this usually means you have over-written a file
    without truncating or setting the length

我们就撞过这个：GroupManager.src 是 Protocal.Cs.GroupManagerChangeSrc（enum），
被编成 0x32 0x00 → 客户端解析 5001 直接失败。

本模块提供两个东西：
  prune(obj, key)      —— 递归剔除"类型不可判定"的字段，保证不会编码出错误的线类型
  audit(raw, key)      —— 对已编码字节做线类型校验，逐字段报出冲突
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import schema

WIRE_VARINT = {
    "int32", "int64", "uint32", "uint64", "sint32", "sint64", "bool", "enum",
    "Protocal.Cs.SkillVerifyType", "Protocal.Cs.FightObjType", "SurpriseType",
}
WIRE_32 = {"float", "fixed32", "sfixed32"}
WIRE_64 = {"double", "fixed64", "sfixed64"}
WIRE_LEN = {"string", "bytes"}

# [R21] proto2 Nullable<T> 语义字段：OB1.0 GameAssembly 调 ShouldSerialize*() 检查 tag 是否在线上出现。
#   实测 HeroData.Populate(HeroItemInfo) (RVA 0x4502960+0x88b) 把 heroGrade 读写挂在 ShouldSerializeHeroStar() 下，
#   若 hero_star=0 被裁掉，客户端永远跳过读取 hero_grade（导致定弦激活后前端仍认为 0 命）。
#   wguid/pet_id/hero_exp/itemnum 为 0 时也代表"清空/归零"，必须保留。
# [R24] GachaSurprise.surprise_type=0 / GachaPity.pity_count=0 显式保留，避免客户端空引用或保底数不刷新。
KEEP_ZERO_FIELDS = {
    "protocal.cs.HeroItemInfo": {
        "hero_star", "hero_grade", "hero_exp", "wguid", "waguid", "pet_id",
        "hero_rank_reward", "favorability_exp",
    },
    "protocal.cs.CommonItem": {"itemnum"},
    "protocal.cs.GachaSurprise": {"surprise_type"},
    "protocal.cs.GachaPity": {"pity_count"},
}


def kind_of(type_name):
    """返回 'varint' / '32' / '64' / 'len' / None(不可判定)"""
    t = type_name or ""
    if t in WIRE_VARINT:
        return "varint"
    if t in WIRE_32:
        return "32"
    if t in WIRE_64:
        return "64"
    if t in WIRE_LEN:
        return "len"
    if schema.resolve(t):
        return "len"
    return None


def prune(obj, key, dropped=None):
    """按 schema 递归剔除线类型不可判定的字段。dropped 收集被剔除的 (msg, field, type)。"""
    if not isinstance(obj, dict):
        return obj
    fields = schema.PROTO.get(key, {}).get("fields") or []
    known = {f["name"]: f for f in fields}
    out = {}
    for name, val in obj.items():
        f = known.get(name)
        if f is None:
            # schema 里没有这个字段 —— 客户端不认，直接丢
            if dropped is not None:
                dropped.append((key, name, "<not-in-schema>"))
            continue
        k = kind_of(f["type"])
        if k is None:
            if dropped is not None:
                dropped.append((key, name, f["type"]))
            continue
        # proto3 语义：显式发 0/false/空串 与不发等价，但会给客户端多解析一次。
        # 对齐 LurukaPS 的写法（它全部省略零值），少发更安全。
        if f["type"] in WIRE_LEN:
            if val is None or val == b"" or val == "":
                continue
        elif k in ("varint", "32", "64") and val is None:
            continue
        elif k in ("varint", "32", "64") and val is False:
            continue
        elif (k in ("varint", "32", "64") and isinstance(val, (int, float)) and val == 0
              and name not in KEEP_ZERO_FIELDS.get(key, ())):
            continue
        if k == "len" and f["type"] not in WIRE_LEN:
            sub = schema.resolve(f["type"])
            if f["repeated"]:
                out[name] = [prune(v, sub, dropped) for v in (val or [])]
            else:
                out[name] = prune(val, sub, dropped) if isinstance(val, dict) else val
        else:
            out[name] = val
    return out


def _read_varint(b, i):
    shift = 0
    val = 0
    while True:
        c = b[i]
        i += 1
        val |= (c & 0x7F) << shift
        if not (c & 0x80):
            return val, i
        shift += 7
        if shift > 70:
            raise ValueError("varint too long")


def audit(raw, key, path="", out=None):
    """逐字段校验线类型，返回冲突列表 [(path, field, expect, got)]"""
    if out is None:
        out = []
    fields = schema.PROTO.get(key, {}).get("fields") or []
    by_tag = {f["tag"]: f for f in fields}
    i = 0
    n = len(raw)
    while i < n:
        tag, i = _read_varint(raw, i)
        fnum, wt = tag >> 3, tag & 7
        f = by_tag.get(fnum)
        name = f["name"] if f else "?%d" % fnum
        exp = None
        if f:
            k = kind_of(f["type"])
            exp = {"varint": 0, "64": 1, "len": 2, "32": 5}.get(k)
        if wt == 0:
            _, i = _read_varint(raw, i)
        elif wt == 1:
            i += 8
        elif wt == 5:
            i += 4
        elif wt == 2:
            ln, i = _read_varint(raw, i)
            sub = raw[i:i + ln]
            i += ln
            if f and exp == 2 and f["type"] not in WIRE_LEN:
                sub_key = schema.resolve(f["type"])
                if sub_key:
                    audit(sub, sub_key, path + "/" + name, out)
        else:
            out.append((path, name, "0/1/2/5", wt))
            return out
        if exp is not None and exp != wt and not (f["repeated"] and exp == 0 and wt == 2):
            out.append((path, name, exp, wt))
    return out

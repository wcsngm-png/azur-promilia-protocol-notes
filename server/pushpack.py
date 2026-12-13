# -*- coding: utf-8 -*-
"""A 类纯推送消息的批量生成器

思路：按 schema 生成默认实例，能量化的用表补；
      按真实长度升序推送，先小后大，便于定位谁把客户端卡住。
"""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import pbcodec, schema, filler, content

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

def plan():
    p = os.path.join(ROOT, "out", "msg_plan.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {"A": [], "B1": [], "B2": []}

def build_one(mid):
    """返回 (id, payload) 或 None"""
    d = schema.DISPATCH.get(mid) or {}
    k = d.get("rsp_key")
    if not k:
        return None
    obj = filler.default_for(k)
    # 有表数据可用的，按消息类型喂真实内容
    try:
        name = d.get("name", "")
        if "Activity" in name:
            obj = content.activity_sync()
        elif "Shop" in name or "Mall" in name:
            obj = content.shop_list()
        elif "Task" in name:
            obj = content.task_sync()
        elif "Gacha" in name:
            obj = content.gacha_info()
        elif "Home" in name:
            obj = content.home_sync()
        elif "Achievement" in name:
            obj = content.achievement_sync()
        elif "Ornament" in name or "Equip" in name:
            obj = content.ornament_sync()
        elif "Story" in name:
            obj = content.story_sync()
        elif "Pet" in name:
            obj = content.pet_info_sync()
        elif "HeroAttr" in name:
            obj = content.hero_attr_sync()
    except Exception:
        pass
    try:
        return mid, pbcodec.encode(k, obj)
    except Exception:
        return None

def build_all(limit=None, min_len=1):
    """按真实长度升序构建 A 类推送，跳过 payload 为空的（空包会卡客户端）"""
    out = []
    for item in plan()["A"]:
        if limit is not None and len(out) >= limit:
            break
        r = build_one(item["id"])
        if not r:
            continue
        mid, pb = r
        if len(pb) < min_len:
            continue
        out.append((mid, pb, item["len"]))
    return out

if __name__ == "__main__":
    built = build_all()
    print("A 类可生成（非空）: %d 条" % len(built))
    print("%-8s %-34s %8s %8s" % ("id", "name", "我们的", "真服"))
    for mid, pb, real in built[:20]:
        d = schema.DISPATCH.get(mid) or {}
        print("%-8d %-34s %8d %8d" % (mid, str(d.get("name"))[:34], len(pb), real))
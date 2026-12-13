# -*- coding: utf-8 -*-
"""协议表：CBT3 的 1,053 条（来自 refs/dmlgzs__LurukaPS/configs/protocol.json）
   + 本 build（1.0.0.30）注册表里 26 条公测新增。
   用途：id -> 名字 / req 类 / rsp 类。服务端 dispatch 按 id 查名。
"""
import json, os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
CBT3 = os.path.join(ROOT, "refs", "dmlgzs__LurukaPS", "configs", "protocol.json")
OURS = os.path.join(ROOT, "out", "protocol_ids_clean.tsv")

def load():
    by_id, by_name = {}, {}
    if os.path.exists(CBT3):
        raw = json.load(open(CBT3, encoding="utf8"))
        items = raw.values() if isinstance(raw, dict) else raw
        for e in items:
            if not e or "id" not in e:
                continue
            rec = {"id": int(e["id"]), "name": e.get("name", ""),
                   "req": e.get("req", ""), "rsp": e.get("rsp", ""),
                   "desc": e.get("desc", ""), "src": "cbt3"}
            by_id[rec["id"]] = rec
            if rec["name"]:
                by_name[rec["name"].lower()] = rec
    if os.path.exists(OURS):
        for line in open(OURS, encoding="utf8").read().splitlines()[1:]:
            f = line.split("\t")
            if len(f) < 2 or not f[0].strip():
                continue
            try:
                i = int(f[0])
            except ValueError:
                continue
            name = f[1]
            method = f[3] if len(f) > 3 else ""
            # method: cbt3 = 与 CBT3 逐字一致（verified）；monotonic = 段内推断；fallback = 低置信
            verified = method == "cbt3" or (i in by_id and by_id[i].get("verified", False))
            rec = {"id": i, "name": name, "req": "", "rsp": "", "desc": "",
                   "src": "1.0.0.30", "method": method, "verified": verified}
            if i in by_id:
                by_id[i].update({"method": method, "verified": verified})
            else:
                by_id[i] = rec
            by_name[name.lower()] = by_id[i]
    return by_id, by_name

def is_verified(mid):
    r = BY_ID.get(int(mid))
    return bool(r and r.get("verified"))

def unverified_ids():
    return sorted(i for i, r in BY_ID.items() if r.get("src") == "1.0.0.30" and not r.get("verified"))

BY_ID, BY_NAME = load()

def name_of(mid):
    r = BY_ID.get(mid)
    return r["name"] if r else "0x%04X(unknown)" % mid

if __name__ == "__main__":
    print("entries:", len(BY_ID))
    for i in sorted(BY_ID)[:10]:
        r = BY_ID[i]
        print(" ", r["id"], r["name"], "|", r["src"])

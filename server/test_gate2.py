# -*- coding: utf-8 -*-
import os, sys, struct
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception: pass
import tempfile, shutil
TMP = os.path.join(HERE, "tmp_ledger2"); shutil.rmtree(TMP, ignore_errors=True); os.makedirs(TMP)
os.environ["AZUR_LEDGER_STATE"] = os.path.join(TMP, "s.json")
os.environ.pop("AZUR_ALLOW_LIVE_WRITE", None)
import schema, pbcodec, wire_cbt3, gate2

FAIL, TOTAL = [], [0]
def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("  PASS  " if cond else "  FAIL  ") + name + (("  " + detail) if detail and not cond else ""))
    if not cond: FAIL.append(name)

g = gate2.Gate()
peer = "t:1"

def call(mid, obj):
    d = schema.DISPATCH[mid]
    payload = pbcodec.encode(d["req_key"], obj) if d.get("req_key") and obj is not None else b""
    raw = wire_cbt3.encode(mid, payload, seq=1)
    return g.handle_bytes(peer, raw)

print("[1] 登录链（真实消息）")
rsp, frame, meta = call(1001, {"open_id": "u1", "token": "T", "app_version": "1.0.0.30",
                               "device_id": "d", "zone_id": 1, "channel_code": "c", "app_id": "a"})
check("1.1 有应答", len(rsp) > 0)
obj = pbcodec.decode(schema.DISPATCH[1001]["rsp_key"], wire_cbt3.decode(rsp)["payload"])
check("1.2 SCLogin.pid > 0", obj.get("pid", 0) > 0, str(obj))
check("1.3 open_id 回显", obj.get("open_id") == "u1", str(obj))

print("[2] 进游戏")
rsp2, _, meta2 = call(5001, {"open_id": "u1", "token": "T", "platform": 1})
o2 = pbcodec.decode(schema.DISPATCH[5001]["rsp_key"], wire_cbt3.decode(rsp2)["payload"]) if rsp2 else {}
check("2.1 SCEnterGame.player_id > 0", o2.get("player_id", 0) > 0, str(o2)[:150])
check("2.2 rc4_key 下发 16 字节", isinstance(o2.get("rc4_key"), (bytes, bytearray)) and len(o2["rc4_key"]) == 16, str(type(o2.get("rc4_key"))))
bi = (o2.get("data") or {}).get("basic_info") if isinstance(o2.get("data"), dict) else None
check("2.3 嵌套 PlayerBasicInfo 解出", isinstance(bi, dict) and bi.get("id") == o2.get("player_id"), str(bi)[:140])

print("[3] ping / 心跳")
rsp3, _, _ = call(503, {"ping": 1, "client_ts": 12345})
o3 = pbcodec.decode(schema.DISPATCH[503]["rsp_key"], wire_cbt3.decode(rsp3)["payload"])
check("3.1 client_ts 回显", o3.get("client_ts") == 12345, str(o3))
check("3.2 time_zone=8", o3.get("time_zone") == 8, str(o3))

print("[4] 未登录保护")
g2 = gate2.Gate(); peer2 = "t:2"
raw = wire_cbt3.encode(5001, pbcodec.encode(schema.DISPATCH[5001]["req_key"], {"open_id": "x"}))
r, fr, m = g2.handle_bytes(peer2, raw)
check("4.1 未登录进游戏无应答", r == b"", str(len(r)))

print("[5] 未知 id")
g.dispatch(peer, 60000, b"")
check("5.1 计入 unknown", 60000 in g.unknown)

print("")
print("TOTAL: %d 通过 / %d 失败 / 共 %d" % (TOTAL[0] - len(FAIL), len(FAIL), TOTAL[0]))
sys.exit(1 if FAIL else 0)

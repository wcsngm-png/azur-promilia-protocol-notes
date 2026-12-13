# -*- coding: utf-8 -*-
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try: sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception: pass
import pbcodec, schema

FAIL, TOTAL = [], [0]
def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("  PASS  " if cond else "  FAIL  ") + name + (("  " + detail) if detail and not cond else ""))
    if not cond: FAIL.append(name)

print("[1] schema / dispatch")
s = schema.stats()
check("1.1 message 数 >= 1700", s["messages"] >= 1700, str(s["messages"]))
check("1.2 dispatch 解析率 >= 85%", s["resolved"] / s["dispatch"] >= 0.85, "%d/%d" % (s["resolved"], s["dispatch"]))
check("1.3 1001 解析到 CSLogin/SCLogin",
      schema.DISPATCH[1001]["req_key"].endswith("CSLogin") and schema.DISPATCH[1001]["rsp_key"].endswith("SCLogin"),
      str(schema.DISPATCH[1001]))

print("[2] 线格式往返")
KEY = schema.DISPATCH[1001]["req_key"]
src = {"open_id": "abc", "token": "T0K", "app_version": "1.0.0.30", "device_id": "dev-1",
       "zone_id": 1001, "reconnect": True, "channel_code": "official", "app_id": "app"}
raw = pbcodec.encode(KEY, src)
back = pbcodec.decode(KEY, raw)
check("2.1 往返一致", back == src, str(back)[:160])
check("2.2 字节非空", len(raw) > 0)
check("2.3 字段 1 是 string", raw[0] == (1 << 3) | 2)

print("[3] 嵌套 message")
eg = schema.DISPATCH[5001]["req_key"]
if eg:
    obj = {"open_id": "a", "token": "t", "channel_code": "c", "app_id": "i", "reconnect": False, "platform": 1}
    r2 = pbcodec.encode(eg, obj)
    b2 = pbcodec.decode(eg, r2)
    check("3.1 EnterGame 往返", b2.get("platform") == 1 and b2.get("open_id") == "a", str(b2)[:160])
else:
    check("3.1 EnterGame 解析", False, "未解析到 message")

print("[4] 未知字段跳过")
try:
    junk = pbcodec.encode(KEY, {"open_id": "x"}) + bytes([0xF8, 0x7F, 0x01])  # tag 127 varint
    d = pbcodec.decode(KEY, junk)
    check("4.1 未知 tag 不炸", d.get("open_id") == "x")
except Exception as e:
    check("4.1 未知 tag 不炸", False, str(e)[:80])

print("")
print("TOTAL: %d 通过 / %d 失败 / 共 %d" % (TOTAL[0] - len(FAIL), len(FAIL), TOTAL[0]))
sys.exit(1 if FAIL else 0)

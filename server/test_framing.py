# -*- coding: utf-8 -*-
"""服务端帧格式与握手语义回归测试（无需游戏）"""
import sys, os, struct, subprocess, socket, time
sys.path.insert(0, os.path.join("work","server"))
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
import gate_crypto as G, pbcodec, kcp_replay as K

ok = 0; fail = 0
def check(name, cond):
    global ok, fail
    if cond: ok += 1; print("   PASS", name)
    else: fail += 1; print("   FAIL", name)

# 1) 帧往返
proto = pbcodec.encode("protocal.cs.CSLogin", {"open_id": "1", "token": "t"})
raw = K.build_app(1001, proto, 0)
check("total == 25+len(proto)", int.from_bytes(raw[:4], "big") == 25 + len(proto))
check("id 正确", int.from_bytes(raw[5:7], "big") == 1001)
check("反混淆后 18 字节头全 0", G.weak_xor(raw, len(raw))[7:25] == b"\x00" * 18)
check("反混淆后 body == proto", G.weak_xor(raw, len(raw))[25:] == proto)

# 2) 1001 不产生应用层回复
check("1001 无回复", K.synth_reply(1001, raw) is None)

# 3) 5001 → 5014，长度与真实一致(63)、字段 4/5/7
enter = pbcodec.encode("protocal.cs.CSEnterGame", {"open_id": "1"})
e_raw = K.build_app(5001, enter, 0)
rep = K.synth_reply(5001, e_raw)
check("5001 有回复", rep is not None)
check("回复 id = 5014", rep is not None and int.from_bytes(rep[5:7], "big") == 5014)
check("回复总长 = 63（与真实抓包一致）", rep is not None and len(rep) == 63)
body = G.weak_xor(rep, len(rep))[25:]
i = 0; fields = {}
while i < len(body):
    tb = body[i]; i += 1; fld = tb >> 3; wt = tb & 7
    if wt == 0:
        v = 0; sh = 0
        while i < len(body):
            c = body[i]; i += 1; v |= (c & 0x7f) << sh; sh += 7
            if not c & 0x80: break
        fields[fld] = v
    elif wt == 2:
        ln = body[i]; i += 1; fields[fld] = body[i:i+ln]; i += ln
    else: break
check("field5 crypto_version == 3", fields.get(5) == 3)
check("field7 是 32 字节材料", isinstance(fields.get(7), bytes) and len(fields[7]) == 32)

print("\n结果: %d 通过, %d 失败" % (ok, fail))
sys.exit(0 if fail == 0 else 1)

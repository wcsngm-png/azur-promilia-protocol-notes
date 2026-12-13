# -*- coding: utf-8 -*-
"""服务端骨架自测：5 个套件，全部离线、账本隔离。"""
import os, sys, struct, tempfile, shutil
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = os.path.join(HERE, "tmp_ledger")
shutil.rmtree(TMP, ignore_errors=True); os.makedirs(TMP)
os.environ["AZUR_LEDGER_STATE"] = os.path.join(TMP, "state.json")
os.environ.pop("AZUR_ALLOW_LIVE_WRITE", None)

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass

import protocol_map, wire_cbt3, ledger

FAIL = []
TOTAL = [0]
def check(name, cond, detail=""):
    TOTAL[0] += 1
    print(("  PASS  " if cond else "  FAIL  ") + name + (("  " + detail) if detail and not cond else ""))
    if not cond: FAIL.append(name)

print("[1] protocol_map")
check("1.1 CBT3 表非空 (>=1000)", len(protocol_map.BY_ID) >= 1000, str(len(protocol_map.BY_ID)))
check("1.2 1001 = CSProtoLogin", protocol_map.name_of(1001).lower() == "csprotologin", protocol_map.name_of(1001))
check("1.3 5001 = CSProtoEnterGame", protocol_map.name_of(5001).lower() == "csprotoentergame", protocol_map.name_of(5001))
check("1.4 未知 id 有兜底名", "unknown" in protocol_map.name_of(60000))

print("[1b] id 表置信度")
u = protocol_map.unverified_ids()
check("1b.1 verified 覆盖率 >= 90%%", (len(protocol_map.BY_ID) - len(u)) / len(protocol_map.BY_ID) >= 0.90,
      "unverified=%d/%d" % (len(u), len(protocol_map.BY_ID)))
check("1b.2 低置信 id 可枚举", isinstance(u, list) and len(u) >= 1, str(len(u)))

print("[2] wire codec (CBT3 参考实现)")
f = wire_cbt3.encode(1001, b"\x00\x00\x27\x11", seq=7)
d = wire_cbt3.decode(f)
check("2.1 编解码往返 id", d["id"] == 1001)
check("2.2 payload 往返", d["payload"] == b"\x00\x00\x27\x11")
check("2.3 seq 往返", d["seq"] == 7)
check("2.4 长度字段自洽", struct.unpack_from(">I", f, 0)[0] == len(f))
bad = False
try: wire_cbt3.decode(f[:-1])
except Exception: bad = True
check("2.5 截断帧被拒", bad)

print("[3] ledger 写保护")
st = ledger.load(); st["players"]["1"] = {"uid": 1}; p = ledger.save(st)
check("3.1 隔离环境下可写", os.path.exists(p))
os.environ.pop("AZUR_LEDGER_STATE")
guarded = False
try: ledger.save({"x": 1})
except RuntimeError: guarded = True
os.environ["AZUR_LEDGER_STATE"] = os.path.join(TMP, "state.json")
check("3.2 无隔离且无 LIVE_WRITE 时抛错", guarded)

print("[4] 已迁移")
print("  SKIP  dispatch / 会话状态改由 test_gate2.py 覆盖（真实 protobuf）")

# ===== [FIX-81/83] KCP 行为自测：ACK 语义是「客户端会不会判 dead」的唯一把手 =====
import kcp as _kcp

print("[5] kcp 段语义")
_k = _kcp.Kcp(0x1234)
_pb = _k.build(_kcp.IKCP_CMD_PUSH, 0, 0, b"hello", ts=0x11223344)
_rep, _del = _k.input(_k.parse(_pb))
check("5.1 PUSH 被交付", _del == [b"hello"], str(_del))
# 段头是小端（kcp2k 的 KcpHeaderReliable 也是小端），所以按 LE 读
check("5.2 ACK 回显被确认段的 ts",
      len(_rep) == 1 and struct.unpack_from("<I", _rep[0], 8)[0] == 0x11223344,
      _rep[0][8:12].hex() if _rep else "no-ack")
check("5.3 ACK 的 una = 累计水位", len(_rep) == 1 and struct.unpack_from("<I", _rep[0], 16)[0] == 1)

_rep2, _del2 = _k.input(_k.parse(_pb))
check("5.4 重复 PUSH 仍回 ACK", len(_rep2) == 1 and _del2 == [])
check("5.5 重复次数被记到 retrans", _k.retrans.get(0) == 1, str(_k.retrans))
check("5.6 dup 计数", _k.stats["dup"] == 1 and _k.stats["push"] == 2, str(_k.stats))

_k2 = _kcp.Kcp(0x1234)
_k2.rcv_nxt = 5
_r3, _d3 = _k2.input(_k2.parse(_k2.build(_kcp.IKCP_CMD_PUSH, 6, 0, b"b")))
_r4, _d4 = _k2.input(_k2.parse(_k2.build(_kcp.IKCP_CMD_PUSH, 5, 0, b"a")))
check("5.7 乱序到达后按序交付", _d3 == [] and _d4 == [b"a", b"b"], "%s / %s" % (_d3, _d4))
check("5.8 乱序计入 ooo", _k2.stats["ooo"] == 1, str(_k2.stats))

_k3 = _kcp.Kcp(0x1234)
_r5, _ = _k3.input(_k3.parse(_k3.build(_kcp.IKCP_CMD_WASK, 0, 0)))
check("5.9 WASK 回 WINS", len(_r5) == 1 and _r5[0][4] == _kcp.IKCP_CMD_WINS)
check("5.10 未知 sn 的 ACK 不产生上行", _k3.input(_k3.parse(_k3.build(_kcp.IKCP_CMD_ACK, 99, 1)))[0] == [])


print("")
print("TOTAL: %d 通过 / %d 失败 / 共 %d" % (TOTAL[0] - len(FAIL), len(FAIL), TOTAL[0]))
print("线上账本未被写: YES" if os.environ.get("AZUR_LEDGER_STATE") else "线上账本未被写: 未知")
sys.exit(1 if FAIL else 0)

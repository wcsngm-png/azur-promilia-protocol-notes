# -*- coding: utf-8 -*-
"""网关骨架：帧 <- codec（默认 CBT3 参考实现）-> dispatch -> handler -> 应答帧

设计要点（沿用 GF2 的四层思路，这里只实现前两层）：
  1) 结构化 handler（handlers/，按 id 注册，读账本真值现场 encode）
  2) 回放层（未接入，预留）
  3) 模板兜底（未接入）
  4) 空应答（未知 id 记日志后回空）

用法：
  python work/server/gate.py selftest        # 跑自测（不监听端口）
  python work/server/gate.py serve 20001     # 本地 TCP 监听（CBT3 帧格式）
"""
import json, os, socket, struct, sys, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import protocol_map, wire_cbt3, ledger
from handlers import REGISTRY

FRAME_LOG = os.environ.get("AZUR_FRAME_LOG", "")

class Gate:
    def __init__(self):
        self.led = ledger.load()
        self.sessions = {}
        self.unknown = {}

    def new_ctx(self, peer):
        if peer not in self.sessions:
            self.sessions[peer] = {"uid": None, "logged_in": False, "entered": False, "since": time.time()}
        return {"ledger": self.led, "session": self.sessions[peer], "peer": peer}

    def handle(self, peer, frame):
        ctx = self.new_ctx(peer)
        mid = frame["id"]
        h = REGISTRY.get(mid)
        if not h:
            self.unknown[mid] = self.unknown.get(mid, 0) + 1
            out = []
        elif not protocol_map.is_verified(mid) and protocol_map.BY_ID[mid].get("src") == "1.0.0.30":
            # 低置信 id：照常处理，但记一条警告，避免"静默使用"
            self.warn_unverified = getattr(self, "warn_unverified", {})
            self.warn_unverified[mid] = self.warn_unverified.get(mid, 0) + 1
            out = h["fn"](ctx, frame) or []
        else:
            out = h["fn"](ctx, frame) or []
        if FRAME_LOG:
            with open(FRAME_LOG, "a", encoding="utf8") as f:
                f.write(json.dumps({"ts": time.time(), "peer": peer, "in_id": mid,
                                    "in_name": protocol_map.name_of(mid),
                                    "out": [o[0] for o in out]}, ensure_ascii=False) + "\n")
        return out

    def handle_bytes(self, peer, raw):
        frame = wire_cbt3.decode(raw)
        outs = self.handle(peer, frame)
        return b"".join(wire_cbt3.encode(mid, payload, seq=frame["seq"], error=err) for mid, payload, err in outs), frame

def serve(port=20001, host="127.0.0.1"):
    g = Gate()
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port)); srv.listen(8)
    print("[gate] listening %s:%d  id->name entries=%d  handlers=%d" % (host, port, len(protocol_map.BY_ID), len(REGISTRY)), flush=True)
    while True:
        conn, addr = srv.accept()
        peer = "%s:%d" % addr
        threading.Thread(target=_client, args=(g, conn, peer), daemon=True).start()

def _client(g, conn, peer):
    buf = b""
    try:
        while True:
            chunk = conn.recv(65536)
            if not chunk:
                break
            buf += chunk
            while len(buf) >= 4:
                size = struct.unpack_from(">I", buf, 0)[0]
                if size < 25 or size > 4 * 1024 * 1024:
                    print("[gate] bad frame size %d from %s" % (size, peer)); return
                if len(buf) < size:
                    break
                raw, buf = buf[:size], buf[size:]
                try:
                    reply, frame = g.handle_bytes(peer, raw)
                    print("[gate] %s in=%d(%s) out=%d" % (peer, frame["id"], protocol_map.name_of(frame["id"]), len(reply)), flush=True)
                    if reply:
                        conn.sendall(reply)
                except Exception as e:
                    print("[gate] error: %s" % e)
    finally:
        conn.close()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "serve":
        serve(int(sys.argv[2]) if len(sys.argv) > 2 else 20001)
    else:
        print(__doc__)

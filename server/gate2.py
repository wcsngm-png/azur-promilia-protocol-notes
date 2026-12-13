# -*- coding: utf-8 -*-
"""网关（真实 protobuf）：帧 -> dispatch(id) -> 解码 req -> handler -> 编码 rsp

与 gate.py 的区别：payload 是真正的 protobuf 消息（不再用占位 4 字节）。
帧封装仍用 wire_cbt3（CBT3 参考实现），等本 build 线格式解开后只替换这一层。
"""
import json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import schema, pbcodec, wire_cbt3, ledger
from handlers import REGISTRY

class Gate:
    def __init__(self):
        self.led = ledger.load()
        self.sessions = {}
        self.unknown = {}
        self.warn_unverified = {}
        self.errors = {}

    def ctx(self, peer):
        if peer not in self.sessions:
            self.sessions[peer] = {"pid": None, "logged_in": False, "entered": False, "since": time.time()}
        return {"ledger": self.led, "session": self.sessions[peer], "peer": peer}

    def dispatch(self, peer, mid, payload):
        d = schema.DISPATCH.get(mid) or {}
        req_key = d.get("req_key")
        req = None
        if req_key:
            try:
                req = pbcodec.decode(req_key, payload) if payload else {}
            except Exception as e:
                self.errors[mid] = str(e)
                req = None
        h = REGISTRY.get(mid)
        if not h:
            self.unknown[mid] = self.unknown.get(mid, 0) + 1
            return b"", {}
        rsp_key = d.get("rsp_key")
        obj = h["fn"](self.ctx(peer), {"id": mid, "payload": payload}, req, rsp_key)
        if obj is None or not rsp_key:
            return b"", {"id": mid, "req": req, "rsp_key": rsp_key}
        return pbcodec.encode(rsp_key, obj), {"id": mid, "req": req, "rsp": obj, "rsp_key": rsp_key}

    def handle_bytes(self, peer, raw):
        frame = wire_cbt3.decode(raw)
        out, meta = self.dispatch(peer, frame["id"], frame["payload"])
        return (wire_cbt3.encode(frame["id"], out, seq=frame["seq"]) if out else b""), frame, meta

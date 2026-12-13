# -*- coding: utf-8 -*-
"""CBT3 线格式参考实现（对应 refs/dmlgzs__LurukaPS/src/wire.js）。

帧结构（25 字节头）：
  [0:4)   u32 BE  frame size (= 25 + payload)
  [4]     u8      flag   bit0 = payload 经 LZ4 压缩, bit1 = 强加密(RC4 变形)
  [5:7)   u16 BE  message id
  [7:9)   u16 BE  error code
  [9:13)  u32 BE  seq
  [13:17) u32 BE  pushSeq
  [17:25) u64 BE  signature
  [25:)   payload

弱加密：offset = len//3; for i in 7..len: b[i] ^= key[(offset + i - 7) % 127]
强加密：RC4(KSA/PRGA, 每包重置)，从 offset 7 起
注意：1.0.0.30 的实测 UDP 载荷**不匹配**本格式（见 docs/12），本文件只作为
      「已知正确语义的参考实现」，用于自测与未来适配。
"""
import json, os, struct

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
KEY_PATH = next((p for p in (
    os.environ.get("AZUR_WIRE_KEY_PATH", ""),
    os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "configs", "wire-key.json"),
    os.path.join(ROOT, "refs", "dmlgzs__LurukaPS", "configs", "wire-key.json"),
) if p and os.path.isfile(p)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "configs", "wire-key.json"))
HEADER_SIZE = 25
MAX_FRAME = 4 * 1024 * 1024

def _load_key():
    with open(KEY_PATH, encoding="utf8") as f:
        k = json.load(f)
    return bytes(k) if isinstance(k, list) else bytes(k.get("key") or k.get("wireKey"))

KEY = _load_key()

def _xor_stream(buf, key=KEY, start=7):
    b = bytearray(buf)
    offset = len(b) // 3
    for i in range(start, len(b)):
        b[i] ^= key[(offset + i - 7) % len(key)]
    return bytes(b)

def _rc4(buf, password, start=7):
    box = list(range(256)); j = 0
    for i in range(256):
        j = (j + box[i] + password[i % len(password)]) & 255
        box[i], box[j] = box[j], box[i]
    i = j = 0
    b = bytearray(buf)
    for p in range(start, len(b)):
        i = (i + 1) & 255
        j = (j + box[i]) & 255
        box[i], box[j] = box[j], box[i]
        b[p] ^= box[(box[i] + box[j]) & 255]
    return bytes(b)

def encode(mid, payload=b"", seq=0, push_seq=0, error=0, flag=0, signature=0, strong_key=None):
    size = HEADER_SIZE + len(payload)
    if size > MAX_FRAME:
        raise ValueError("frame too large")
    b = bytearray(size)
    struct.pack_into(">I", b, 0, size)
    b[4] = flag
    struct.pack_into(">H", b, 5, mid)
    struct.pack_into(">H", b, 7, error)
    struct.pack_into(">I", b, 9, seq)
    struct.pack_into(">I", b, 13, push_seq)
    struct.pack_into(">Q", b, 17, signature)
    b[HEADER_SIZE:] = payload
    raw = bytes(b)
    return _rc4(raw, strong_key) if (flag & 2 and strong_key) else _xor_stream(raw)

def decode(raw, strong_key=None):
    if len(raw) < HEADER_SIZE or len(raw) > MAX_FRAME:
        raise ValueError("bad length")
    if struct.unpack_from(">I", raw, 0)[0] != len(raw):
        raise ValueError("size mismatch")
    flag = raw[4]
    if flag & ~19:
        raise ValueError("unsupported flags")
    b = _rc4(raw, strong_key) if (flag & 2 and strong_key) else _xor_stream(raw)
    return {"flag": b[4], "id": struct.unpack_from(">H", b, 5)[0],
            "error": struct.unpack_from(">H", b, 7)[0],
            "seq": struct.unpack_from(">I", b, 9)[0],
            "push_seq": struct.unpack_from(">I", b, 13)[0],
            "signature": struct.unpack_from(">Q", b, 17)[0],
            "payload": b[HEADER_SIZE:]}

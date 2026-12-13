# -*- coding: utf-8 -*-
"""Gate ECDH + 会话加密的 Python 实现（对照 GateEcdhHandshake / GateGcmCipher 反汇编结论）

结论来源：
  X25519PublicKeyParameters..ctor(byte[],int) / X25519PrivateKeyParameters.GenerateSecret
  Sha256Digest + HkdfBytesGenerator(Sha256) + HkdfParameters(ikm, salt, info)
  info: "manjuu/gate/v3/c2s" / "manjuu/gate/v3/s2c"    domain: "manjuu/gate-handshake/v3"   Version=3
  会话层: RC4(session_key) 后接弱混淆 data[i] ^= key[(total//3 + i-7) % 127]（从 offset 7 起）
"""
import hashlib, hmac, os, struct, sys

import os as _os
DOMAIN = _os.environ.get("AZUR_DOMAIN", "manjuu/gate-handshake/v3").encode()   # 可用环境变量覆盖，便于验证候选
INFO_C2S = b"manjuu/gate/v3/c2s"
INFO_S2C = b"manjuu/gate/v3/s2c"
VERSION = 3

def _load_wire_key():
    import json as _j
    _here = os.path.dirname(os.path.abspath(__file__))
    _cands = [
        os.environ.get("AZUR_WIRE_KEY_PATH", ""),
        os.path.join(_here, "..", "configs", "wire-key.json"),
        os.path.join(_here, "..", "..", "refs", "dmlgzs__LurukaPS", "configs", "wire-key.json"),
    ]
    for _p in _cands:
        if _p and os.path.isfile(_p):
            _d = _j.load(open(_p, encoding="utf-8"))
            return bytes(_d) if isinstance(_d, list) else bytes(_d.get("key") or _d.get("wireKey") or [])
    raise FileNotFoundError("Missing configs/wire-key.json (see configs/wire-key.json.README)")

WIRE_KEY = _load_wire_key()


# ---------- X25519（RFC 7748，纯 Python，避免依赖） ----------
P = 2**255 - 19

def _clamp(k):
    k = bytearray(k)
    k[0] &= 248
    k[31] &= 127
    k[31] |= 64
    return bytes(k)

def x25519(scalar: bytes, u: bytes) -> bytes:
    k = int.from_bytes(_clamp(scalar), "little")
    x1 = int.from_bytes(u, "little") & ((1 << 255) - 1)
    x2, z2, x3, z3 = 1, 0, x1, 1
    swap = 0
    for t in range(254, -1, -1):
        kt = (k >> t) & 1
        swap ^= kt
        if swap:
            x2, x3 = x3, x2
            z2, z3 = z3, z2
        swap = kt
        a = (x2 + z2) % P; aa = a * a % P
        b = (x2 - z2) % P; bb = b * b % P
        e = (aa - bb) % P
        c = (x3 + z3) % P; d = (x3 - z3) % P
        da = d * a % P; cb = c * b % P
        x3 = (da + cb) % P; x3 = x3 * x3 % P
        z3 = (da - cb) % P; z3 = z3 * z3 % P; z3 = z3 * x1 % P
        x2 = aa * bb % P
        z2 = e * (aa + 121665 * e) % P
    if swap:
        x2, x3 = x3, x2
        z2, z3 = z3, z2
    return (x2 * pow(z2, P - 2, P) % P).to_bytes(32, "little")

def x25519_keypair(seed: bytes = None):
    priv = _clamp(seed or os.urandom(32))
    return priv, x25519(priv, (9).to_bytes(32, "little"))


# ---------- HKDF-SHA256 ----------
def hkdf_sha256(ikm: bytes, info: bytes, length: int = 32, salt: bytes = b"") -> bytes:
    prk = hmac.new(salt or b"\x00" * 32, ikm, hashlib.sha256).digest()
    out = b""; t = b""; i = 1
    while len(out) < length:
        t = hmac.new(prk, t + info + bytes([i]), hashlib.sha256).digest()
        out += t; i += 1
    return out[:length]


# ---------- transcript（94 字节） ----------
def build_transcript(client_pub: bytes, server_pub: bytes) -> bytes:
    """精确布局（GPT 反汇编校正）：
       [0]=0, [1]=22(domain 长度), [2:24]=domain, [24:29]=0,
       [29]=3(version), [30:62]=clientPub, [62:94]=serverPub
       注意 il2cpp 数组数据从对象 +0x20 起，所以 [rdi+0x21]=data[1]、[rdi+0x3D]=data[29]
    """
    t = bytearray(94)
    t[1] = len(DOMAIN)          # .cctor: s_domain = UTF8.GetBytes("manjuu/gate-handshake/v3") → 24
    t[2:2 + len(DOMAIN)] = DOMAIN
    t[29] = VERSION
    t[30:62] = client_pub
    t[62:94] = server_pub
    return bytes(t)

def build_transcript_l22(client_pub: bytes, server_pub: bytes) -> bytes:
    """变体：domain 只拷 22 字节（因为长度字节是 22）"""
    t = bytearray(94)
    t[1] = 22
    t[2:24] = DOMAIN[:22]
    t[29] = VERSION
    t[30:62] = client_pub
    t[62:94] = server_pub
    return bytes(t)

def transcript_variants(client_pub, server_pub):
    """返回若干 transcript 候选（用于一次性试探，取代反复重试）"""
    out = {}
    def mk(dom_at, ver_at=None, swap=False):
        t = bytearray(94)
        if dom_at is not None: t[dom_at:dom_at+len(DOMAIN)] = DOMAIN
        if ver_at is not None and ver_at < 94: t[ver_at] = VERSION
        a, b = (server_pub, client_pub) if swap else (client_pub, server_pub)
        t[30:62] = a; t[62:94] = b
        return bytes(t)
    out['dom2_ver61'] = mk(2, 0x3D)
    out['dom0_ver61'] = mk(0, 0x3D)
    out['nodom_ver61'] = mk(None, 0x3D)
    out['dom2_nover'] = mk(2, None)
    out['dom2_ver61_swap'] = mk(2, 0x3D, swap=True)
    out['dom0_nodom_swap'] = mk(0, None, swap=True)
    return out

def derive_session(priv: bytes, peer_pub: bytes, our_pub: bytes, client_side: bool):
    """返回 (c2s_material20, s2c_material20)，各自 = key16 + nonce前缀4"""
    shared = x25519(priv, peer_pub)
    if client_side:
        c_pub, s_pub = our_pub, peer_pub
    else:
        c_pub, s_pub = peer_pub, our_pub
    # 反汇编 0x4FD65E0~0x4FD6655：
    #   HkdfParameters(ikm = X25519 共享密钥, salt = SHA256(transcript), info = s_c2s/s_s2c)
    salt = hashlib.sha256(build_transcript(c_pub, s_pub)).digest()
    return (hkdf_sha256(shared, INFO_C2S, 20, salt),
            hkdf_sha256(shared, INFO_S2C, 20, salt))

def derive_keys(shared: bytes, client_pub: bytes, server_pub: bytes):
    ikm = hashlib.sha256(build_transcript(client_pub, server_pub)).digest()
    c2s = hkdf_sha256(ikm, INFO_C2S)
    s2c = hkdf_sha256(ikm, INFO_S2C)
    return c2s, s2c


# ---------- 会话层 ----------
def rc4(data: bytes, key: bytes) -> bytes:
    S = list(range(256)); j = 0
    for i in range(256):
        j = (j + S[i] + key[i % len(key)]) & 0xFF
        S[i], S[j] = S[j], S[i]
    out = bytearray(); i = j = 0
    for c in data:
        i = (i + 1) & 0xFF; j = (j + S[i]) & 0xFF
        S[i], S[j] = S[j], S[i]
        out.append(c ^ S[(S[i] + S[j]) & 0xFF])
    return bytes(out)

def weak_xor(buf: bytes, total: int) -> bytes:
    """从 offset 7 起混淆：buf[i] ^= WIRE_KEY[(total//3 + i - 7) % 127]"""
    out = bytearray(buf); K = total // 3
    for i in range(7, len(out)):
        out[i] ^= WIRE_KEY[(K + (i - 7)) % len(WIRE_KEY)]
    return bytes(out)


def _header18(push_seq, pid, mid=None, sig=0, seq=None):
    """18 字节头（帧内偏移 7..25）：[error 2][seq 4][pushSeq 4][sign 8]

    [FIX-100] ★ 原来只写 push_seq 的低字节，**seq 那 4 字节永远是 0**。
    客户端 core/net.lua 的请求/应答匹配是这样的：
        local seqNo = C_NetManager.SendMessageLua(...)     -- 发请求时拿到 seqNo
        self:_setOnceListener(channel, msgId, seqNo, cb)    -- 按 (msgId, seqNo) 登记回调
        ... 收到消息时 key = GetMessageKey(msgId, netMsgData.seqNo)
    官方抓包里 S2C 10784 的 seq=102（**非 0**），而纯推送类（503/9147）才是 0。
    我们所有 S2C 帧的 seq 都是 0 → 除了 1001/5001（客户端对这两个用固定 key=1）
    以外，**所有带回调的请求永远匹配不上**，回调不执行 → 那些等待中的 UI/流程一直挂着
    （pageNetworkWaiting 打开 2 秒后锁相机+锁输入），10 秒后端口自检判死 → 断线。
    """
    h = bytearray(18)
    if seq is not None:
        h[2:6] = (int(seq) & 0xFFFFFFFF).to_bytes(4, "big")     # ★ seq
        h[6:10] = (int(push_seq) & 0xFFFFFFFF).to_bytes(4, "big")
    h[9] = push_seq & 0xFF
    if mid in (5001, 9948):
        h[5] = 0x02
        h[10:18] = (sig & 0xFFFFFFFFFFFFFFFF).to_bytes(8, "big")
    else:
        h[14:18] = pid.to_bytes(4, "big")
    return bytes(h)

def gcm_seal(mid, plaintext, material, seq, push_seq, pid, sig=0):
    """构造 flag=4 的加密帧：25B头 + 8B seq + 密文 + 16B tag（AAD = 头+seq 共 33B）"""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key, prefix = material[:16], material[16:20]
    total = 33 + len(plaintext) + 16
    import os as _os
    _flag = int(_os.environ.get('AZUR_FRAME_FLAG', '4'))   # 差分实验：4=按压缩/明文路径，5=按加密路径
    head = (total.to_bytes(4, "big") + bytes([_flag]) + mid.to_bytes(2, "big")
            + _header18(push_seq, pid, mid, sig, seq=seq))
    seqb = seq.to_bytes(8, "big")
    aad = head + seqb
    ct = AESGCM(key).encrypt(prefix + seqb, plaintext, aad)
    return head + seqb + ct

def gcm_open(frame, material):
    """解一条 flag=4/5 的帧"""
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key, prefix = material[:16], material[16:20]
    seqb = frame[25:33]
    return AESGCM(key).decrypt(prefix + seqb, frame[33:], frame[:33])

def selftest():
    ok = []
    # 1) X25519 互推一致
    a_priv, a_pub = x25519_keypair(b"\x01" * 32)
    b_priv, b_pub = x25519_keypair(b"\x02" * 32)
    s1 = x25519(a_priv, b_pub); s2 = x25519(b_priv, a_pub)
    ok.append(("x25519 双向一致", s1 == s2))
    # 2) RFC 7748 向量（Alice/Bob）
    alice_priv = bytes.fromhex("77076d0a7318a57d3c16c17251b26645df4c2f87ebc0992ab177fba51db92c2a")
    alice_pub = x25519(alice_priv, (9).to_bytes(32, "little"))
    ok.append(("x25519 RFC 向量", alice_pub.hex() == "8520f0098930a754748b7ddcb43ef75a0dbf3a0d26381af4eba4a98eaa9b4e6a"))
    # 3) HKDF 自洽
    k1 = hkdf_sha256(b"abc", INFO_C2S, 32)
    ok.append(("hkdf 长度/确定性", len(k1) == 32 and k1 == hkdf_sha256(b"abc", INFO_C2S, 32)))
    # 4) 弱混淆往返
    msg = b"\x00\x00\x00\x30\x00\x13\x96" + b"\x00" * 18 + b"hello-protobuf-body"
    enc = weak_xor(msg, len(msg))
    ok.append(("弱混淆往返", weak_xor(enc, len(msg)) == msg))
    # 5) rc4 已知向量
    ok.append(("rc4 Key=Key", rc4(b"Plaintext", b"Key").hex() == "bbf316e8d940af0ad3"))
    for name, good in ok:
        print(("  PASS  " if good else "  FAIL  ") + name)
    return all(g for _, g in ok)

if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    print("gate_crypto selftest:")
    sys.exit(0 if selftest() else 1)

# 02 · 握手（Gate ECDH + HKDF）

登录前要先做一次基于 X25519 的密钥协商，之后所有帧用协商出的材料做 AES-GCM。

---

## 1. 流程

```
C2S 1001  CSLogin                (open_id / 设备信息 ...)
S2C 1001  SCLogin                (open_id / pid / guid / server_token)
C2S 5001  CSEnterGame            (field 43 = client_pub, 32 字节)
S2C 5014  SCEnterGameToken       (server_pub 等)
S2C 5011  SCEnterGameCallbackStart
S2C 5015  SCEnterGameType
... 初始同步 ...
S2C 5001  SCEnterGame            (完整 player data)
```

注意：**5001 既是请求也是响应**（`CSEnterGame` / `SCEnterGame`），
客户端发 5001 带上自己的公钥，服务端回 5001 时下发完整玩家数据。

## 2. 密钥派生

```
shared   = X25519(priv, peer_pub)
transcript = 94 字节结构体（见下）
salt     = SHA256(transcript)
c2s_20   = HKDF-SHA256(ikm=shared, salt=salt, info="…/v3/c2s", len=20)
s2c_20   = HKDF-SHA256(ikm=shared, salt=salt, info="…/v3/s2c", len=20)
```

每个 20 字节材料 = `key(16) || nonce_prefix(4)`，直接喂给 Gate GCM。

### transcript 的 94 字节布局

```
[0]       = 0
[1]       = domain 长度（22 或 24，取决于实现）
[2:24/26] = domain 字符串
[29]      = version = 3
[30:62]   = client_pub (32)
[62:94]   = server_pub (32)
```

> 这个布局是我们按反汇编逐字节对出来的。不同实现里 domain 长度有 22 / 24 两种写法，
> 两种都在真实流量里出现过，建议把两种候选都试一遍。

**验证方法**：登录后随便挑一条 S2C 帧，用推导出的 `s2c` 材料去 `AES-GCM open`，
能通过 tag 校验就说明材料对。这是最硬的验证——比"看起来像"可靠得多。

## 3. 前几条帧为什么是明文

`5014`（含服务端公钥）必须是 `flag = 0`（弱混淆、未加密），
因为此时客户端还没装好会话密钥。密钥在客户端处理完 `5014` 之后才安装，
之后的帧才是 `flag = 4/5`。

## 4. 反汇编里能看到的实现痕迹

握手实现位于 IL2CPP 的 `GateEcdhHandshake` / `GateGcmCipher` 一类类型中，
可在 `GameAssembly.dll` 里按 X25519（`X25519PublicKeyParameters..ctor`、
`X25519PrivateKeyParameters.GenerateSecret`）+ `HkdfBytesGenerator` 的特征定位。

具体地址随构建变化，不建议硬编码；用字符串/常量特征去扫更稳。

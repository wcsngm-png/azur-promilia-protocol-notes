# 09 · 复现环境：让客户端连上本地服务端

这一篇只讲**方法**，不提供任何可直接运行的中间人代码。目的是说明"为什么不用改客户端文件"，
以及这套方案有哪些副作用。

---

## 1. 原理

客户端启动时会先做一次版本/区服发现：

```
GET https://prod-version-all-p3-cn.manjuu.com/version/client/v1_0/patch
```

这个响应是一个 JSON，里面带着**游戏服的地址和端口**。客户端拿到之后才去连游戏服。

所以只要在**版本发现这一层**把响应里的 `addr` / `port` 改写成自己的服务器，
客户端就会连过来 —— **完全不需要修改客户端文件、不需要改 `GameAssembly.dll`**。

## 2. 典型的四步

```
(1) 域名劫持    把相关域名在 hosts 里指向 127.0.0.1
(2) 本地 443    起一个 TLS 中间人，用自签证书接住这些请求
(3) 改写响应    只对 /version/client/v1_0/patch 的响应体做替换：
                  原 addr/port  ->  你的服务器 IP:端口
                其它接口原样透传
(4) 游戏服      在改写后的地址上跑你自己的 KCP 服务端
```

第 (3) 步要改的字段因版本而异，用抓一次真实响应、diff 一次改写前后的方式确认最稳。

## 3. 四个实测踩过的坑

### 3.1 hosts 要覆盖所有会被请求的域名

版本、补丁、公告可能是**不同域名**，漏一个就会有一条请求打到真服，然后卡住或报错。
抓一次启动全过程，把出现的域名都列出来。

### 3.2 改写后的地址必须是客户端可达的

如果你把 `addr` 写成 `127.0.0.1`，而客户端和服务端在同一台机器上，通常没问题；
但更稳的做法是写成**本机的局域网 IP**，并且服务端监听 `0.0.0.0`。

> 注意：当你写的是本机**实际网卡** IP（而不是 127.0.0.1）时，
> Windows 会走内部回环投递，**`pktmon --comp nics` 可能看不见这部分流量**。
> 这是"抓不到自己服务器的包"的常见原因，不是服务端没发包。

### 3.3 客户端有 HTTP 缓存

客户端会把版本发现的结果缓存下来（日志里常见"启动优先使用本地缓存版本号"）。

**后果**：你改了服务端地址或本机 IP 变了，客户端仍然用旧缓存去连旧地址。

排查时第一步就是清掉客户端的 HTTP 缓存目录（`%USERPROFILE%\AppData\LocalLow\<厂商>\<游戏>\HTTPCache`），
再启动。

### 3.4 本机 IP 会变

DHCP 环境下本机 IP 变了，改写目标也得跟着变。建议改写器每次都**动态探测**当前局域网 IP，
而不是写死。

## 4. 抓包时不要同时开两套

`pktmon` 全端口抓 + 只抓游戏流，两份同时开只会互相加剧丢包。
抓游戏流时应只保留这几个端口：游戏端口、443、80。

## 5. 回滚

建议把这几步做成可一键回滚的脚本：

1. 恢复 hosts（保留 `.bak`）；
2. 停掉本地 443 中间人；
3. 清 `pktmon` 过滤器（`pktmon filter remove`）。

> 本项目的做法是把这些写成了几个 `.bat`，但**不随仓库分发**（它们包含本机路径与本机 IP）。
> 需要的话按上面四步自己写一份即可，总量不到一百行。

---

## 4. 附：2026-12-05 实测可用的启动配置

> 这一节是"目前真能跑起来"的具体参数，属于经验记录，不是通用方法。

### 4.1 服务端必须的环境变量

```
AZUR_HERO_SHAPE=real      # ★ 必须。guid 走 (1<<56)|(conf<<32)|pid，不是写死的 1000
AZUR_MAP_ID=102           # ★ 目前唯一能完成场景加载的地图（序章，unity_dragonbornruin_art）
AZUR_POINT_ID=10201
AZUR_ENTRY_OBJS=372       # 世界物体数量，102 全量是 372
AZUR_MAP_CMD=256          # ★ 不要改成 0，会抛 NullReferenceException
AZUR_PID=<你的 pid>
AZUR_ZONE_ID=22
```

缺 `AZUR_HERO_SHAPE=real` 时的症状：场景能加载、UI 能起来，但
`CreateFormationEntity` / `CreateAvatarHero` 恒为 0，随后
`ESetMainControl` 报错、`LoadPlayerTask` 失败、`CreateMyPlayer=0`。

### 4.2 判定"进世界成功"的标志

```bash
grep -c "CreateFormationEntity" Player.log   # >0  ← 关键
grep -c "CreateAvatarHero"      Player.log   # >0
grep -c "ESetMainControl"       Player.log   # 0
grep -c "SceneReady"            Player.log   # >=1
```

### 4.3 目前的失败标志

```bash
grep -c "SafePosition:Birth" Player.log      # >0 表示找不到地面（当前卡点）
```

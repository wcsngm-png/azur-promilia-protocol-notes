# 00 · 项目总览与进度汇总

> 最后更新：本轮会话结束时。这是唯一一份"读到就能接手"的文档，
> 其它文档是分主题的细节，本文是全景 + 状态 + 踩过的坑。

---

## 1. 一句话现状

**协议层全部打通，真实客户端能完成握手、登录、收到进场批次并开始加载场景；
但卡在客户端自己的加载进度聚合器上（16 个 update source 只完成 1 个），
场景加载进度恒定 0.1106936，永远到不了完成线 1.0。**

## 2. 目标与客户端

| 项 | 值 |
|---|---|
| 客户端 | P3_CN_OB1.0-Client-PC-Release_51.139 |
| 引擎 | Unity 2022.3.62f3 + IL2CPP |
| ZoneId | 22 |
| 传输 | **KCP over UDP 2001**（官方实测） |
| metadata | v31，54,806,748 字节，sanity 0xFAB11BAF |
| GameAssembly.dll | 307,507,816 字节，ImageBase 0x180000000 |

## 3. 链路全景

| 环节 | 状态 | 关键点 |
|---|---|---|
| UDP 2001 + KCP | 通 | 官方服务器实测端口；客户端 KcpSocket |
| 帧头 25 字节 | 通 | 见 01-wire-format.md |
| 弱混淆 | 通 | **按帧**算偏移，不是按流 |
| Gate GCM | 通 | 序号 u64 在 [25:33]，AAD=[0:33] |
| X25519 + HKDF | 通 | 94 字节 transcript，见 02-handshake.md |
| 1001 / 5014 / 5011 / 5015 / 5001 | 通 | 顺序见 03-login-sequence.md |
| 进场批次（19 条） | 顺序对齐 | 内容大部分仍是空帧 |
| 客户端场景加载 | **卡住** | 见第 6 节 |
| 编队 / 玩家实体 | 未到达 | 依赖上一步 |

## 4. 本轮修掉的问题（按发现顺序）

| 编号 | 现象 | 根因 | 修法 |
|---|---|---|---|
| FIX-19 | 客户端崩在登录早期 | 用编造数据发 6102/6517/红点 | 先全部关掉 |
| FIX-20 | worldMapData-200000-100 刷屏 | objs 用了 200000+ 假 id | 改真表 id |
| FIX-21 | 同上 | 真表 worldmap_100.json | 从表生成 WorldObj |
| FIX-22 | 区域模块查不到配置 | area_id 填了不存在的 1 | 从 worldAreaIds 反推 → **100004** |
| FIX-23/26 | 进场批次不全 | 只发 3 条，官服发 19 条 | 按官方顺序补全 |
| FIX-24 | 客户端发 9132 请求传送 | 我方把点列表塞进 9105 | 去掉 9105（官服不发） |
| FIX-25/27 | 相机加载中跳变 | 进场坐标与传送坐标不一致 | 统一用 world_borthpos |
| FIX-28 | 多段包被丢弃 | continue 写在 if 外面 | 解析成功则继续处理 |
| FIX-29 | 9103 只有一条全尺寸 | 官服是 642/643/61 三条 | 发 cmd=256 + cmd=49 + cmd=19 |
| FIX-30 | sceneMode不存在id为0的配置 | 11055 发空帧 → mode=0 | 从真表推 → **mode=1** |
| FIX-31 | ACE 桥接 NullReferenceException | 发空的 10901 AceData | 不发 |
| FIX-33 | SkillService.PetInfoHandler NRE | pet_infos 字段缺失（null） | 发 {'pet_infos': {}}（0a 00） |
| FIX-34 | Lua battleAction.lua:137 pairs(nil) | 10009 空帧 → infos 为 nil | 不发（protobuf 无法表达空列表） |

### 一条反复出现的规律

**"空 payload" 和 "字段为空" 在 protobuf 里完全不同。**
字段缺失 → 反序列化成 null → 客户端解引用就 NRE / Lua 报错；
而这些异常发生在 NetMessage.ReceiveNetMsg 的队列处理里，**会打断同批后续消息**。

所以：**造不出来的消息宁可整条不发，也不要发空帧。**

## 5. 数据层的铁律

1. 一切 id / 坐标 / 常量都从真表取，**不要手写**。
   手填过一次出生点，Y 比真值低 118 米，角色直接进地下。
2. 真表在 refs/AzurPromiliaDataXZ/CN/tables（2264 个文件）。
   早期用的 18 行裁剪版 hero.json 导致主角选错、区域 id 编造。
3. 主角 conf_id = AVATAR_HERO_ID_FEMALE（199001），不是 107001。
4. system_skill_levels 长度 = 该英雄 skillSystem 条目数（主角 6）。
5. heros[].oguid 必须正好 5 个。

## 6. 当前卡点（已从"猜"变成"读代码"）

### 6.1 现象

    [Error]-[None]-[ClientErrorCode] [LoadSceneTask] 已用时20.096s!
        加载进度:0.1106936,  [UpdateSource.UpdateCount]:16,  [UpdateSource.updatePercent]:1

进度值 **逐位恒定**，跨几十次实验、跨重连都不变。除它以外客户端**零错误**。

### 6.2 反汇编读出来的事实

Azur.Gameplay.Flows.LoadSceneTask 的 9 个方法（地址已解析并校验）：

| 方法 | VA | 结论 |
|---|---|---|
| GetTaskProgress | 0x184CDF450 | movss xmm0,[rcx+30h]; ret → 返回 this+0x30 的 float |
| IsTaskComplete | 0x184CDF650 | comiss xmm0,[0x18D4EBB08] → **progress >= 1.0f** |
| OnUpdate | 0x184CE0510 | **空函数** |
| LoadScene | 0x184CDF6B0 | 360 条指令，**不写** +0x30 |
| OvertimeLog | 0x184CE06B0 | 读单例 [0x1910B13D8]→+0xB8 的 int@+0x3C / float@+0x40 |

0x18D4EBB08 = 1.0f。

### 6.3 推论

    完成条件 = progress >= 1.0
    progress 由外部写入（本类的 OnUpdate 是空的）
    OvertimeLog 读到的 int@+0x3C / float@+0x40  ==  日志里的 UpdateCount:16 / updatePercent:1

**所以卡点不在 LoadSceneTask，而在上游的更新源聚合器：
16 个 source 只完成 1 个，进度永远到不了 1.0。**

### 6.4 下一步

反汇编 Lens.Framework.UpdateSource（类型 index 47003，
位于 AzurFramework.dll，16 个方法已定位，但**名字与地址的对应还没用
"连续类初始化标志"校验过**，需要先校验再读 Initialize / UpdatePercent）。

目标：**列出那 16 个 source 分别是什么**。名字一出来，缺哪个就一目了然。

## 7. 反汇编方法论（可复用）

详细过程见 10-client-flow-methods.md，这里只列要点：

1. **metadata 结构体大小要实测**：本构建 Il2CppTypeDefinition=88（非 92）、
   Il2CppMethodDefinition=36（非 32）。判据是"段大小能否整除" +
   "第一个类型名必须是 <Module>"。
2. **方法指针**：找 "<Assembly>.dll" 字符串 → 找指向它的唯一指针
   → 那就是 Il2CppCodeGenModule.moduleName，+8 是数量、+16 是数组。
3. **下标**：数组下标不是简单的全局方法下标，要减去该 image 的方法起点。
   减错会**整体错位一格**，症状是"名字和反汇编语义对不上"（getter 变成 bool 等）。
4. **最硬的校验**：IL2CPP 类初始化标志 cmp byte ptr [GUARD],0，
   同一个类的方法 GUARD 地址应当是**连续字节**。
   9 个方法拿到 [0x1914F6E1B]..[0x1914F6E23] 就是顺序正确的铁证。

## 8. 仓库地图

    docs/00-summary.md                  本文（全景 + 状态）
    docs/01-wire-format.md              帧格式
    docs/02-handshake.md                X25519 + HKDF
    docs/03-login-sequence.md           登录与进场序列（官服实测）
    docs/04-capture-methodology.md      抓包方法论（GCM 序号反推丢包率）
    docs/05-dead-ends.md                走过的死路（ACE / cmd / 9132 / 编造数据）
    docs/06-open-questions.md           卡点，求助用
    docs/07-message-ids.md              消息 id 速查（105 条）
    docs/08-key-messages.md             关键消息字段布局
    docs/09-repro-setup.md              怎么让客户端连上本地服务端
    docs/10-client-flow-methods.md      IL2CPP metadata 解析 + 反汇编实录
    data/seq-*.json                     官服实测序列（机器可读）
    tools/                              kcp_analyze / log_digest / res_manifest

## 9. 环境怎么起（本机）

    1) hosts：6 条 manjuu 域名指向 127.0.0.1
    2) 443：TLS 中间人，改写 /version/client/v1_0/patch 响应里的 addr/port
    3) UDP 2001：自己的 KCP 服务端
    4) 客户端 HTTPCache 有缓存，改地址后必须清

注意：中间人进程会静默死掉，**必须套一个重启循环**，否则表现为"一开就连接错误"。

## 10. 没做成的事（诚实记录）

* 场景加载没跑通（本文第 6 节）；
* 进场批次里 10800 / 9198 / 9205 / 9948 仍发空帧（官服有真实内容）；
* 6102 / 6517 只发了新号的最小内容（官服 313 / 610 字节）；
* 客户端第一次进图会发 9132 请求传送，我方回 cmd=19 兜底，
  但官服全程不发这条，说明我方的流程在某个地方与官服不同；
* 反汇编只走到 LoadSceneTask 一层，UpdateSource 聚合器还没读透。

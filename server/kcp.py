# -*- coding: utf-8 -*-
"""最小 KCP 实现（服务端够用：收 PUSH 按序交付、回 ACK、发 PUSH）

段格式（全部小端）: conv(u32) cmd(u8) frg(u8) wnd(u16) ts(u32) sn(u32) una(u32) len(u32) + data
参考: skywind3000/kcp"""
import struct, time

IKCP_CMD_PUSH = 81
IKCP_CMD_ACK = 82
IKCP_CMD_WASK = 83
IKCP_CMD_WINS = 84
HEADER = 24

class Kcp:
    def __init__(self, conv, wnd=256):
        self.conv = conv
        self.wnd = wnd
        self.ts = 0
        self.sn = 0            # 下一个发送序号
        self.rcv_nxt = 0       # 期望收到的序号
        self.una = 0           # 对端已确认到的位置
        self.rcv_buf = {}      # sn -> payload
        self.acked = set()
        # [FIX-81] 诊断计数：断线攻坚要能回答「客户端哪一段我们没 ACK」
        self.stats = {'push': 0, 'dup': 0, 'ooo': 0, 'ack_out': 0,
                      'wask': 0, 'wins_out': 0, 'other': 0, 'max_sn': -1}
        self.last_push_ts = 0
        # [FIX-83] 每个 sn 被重传的次数。客户端重传 = 它没收到我们的 ACK，
        #   到 dead_link 上限时它自己把这条链判死（state=-1）-> CheckKcpHealth
        #   -> EventReceiveFailed -> OnConnectBreak。这张表就是死因的直接证据。
        self.retrans = {}

    def parse(self, data):
        if len(data) < HEADER:
            return None
        conv, cmd, frg, wnd, ts, sn, una, ln = struct.unpack_from("<IBBHIIII", data, 0)
        if ln != len(data) - HEADER:
            return None
        return {"conv": conv, "cmd": cmd, "frg": frg, "wnd": wnd, "ts": ts,
                "sn": sn, "una": una, "len": ln, "payload": data[HEADER:HEADER + ln]}

    def build(self, cmd, sn, una, payload=b"", frg=0, ts=None):
        # [FIX-81] ACK 必须回显被确认 PUSH 的 ts：ikcp/kcp2k 的 RTT 计算用的是
        #   「本段 ts」与 kcp->current 的差（ikcp_input 的 IKCP_CMD_ACK 分支），
        #   填当前时间会让 RTT 恒为 0，rx_rto 塌到 rx_minrto，对端重传节奏被打乱。
        if ts is None:
            self.ts = int(time.time() * 1000) & 0xFFFFFFFF
        else:
            self.ts = ts & 0xFFFFFFFF
        return struct.pack("<IBBHIIII", self.conv, cmd, frg, self.wnd, self.ts, sn, una, len(payload)) + payload

    def input(self, seg):
        """返回 (要回给对端的字节列表, 按序可交付的 payload 列表)"""
        replies, delivered = [], []
        if seg is None:
            return replies, delivered
        if seg["cmd"] == IKCP_CMD_PUSH:
            sn = seg["sn"]
            self.stats['push'] += 1
            if sn > self.stats['max_sn']:
                self.stats['max_sn'] = sn
            _dup = (sn < self.rcv_nxt) or (sn in self.rcv_buf)
            if _dup:
                self.stats['dup'] += 1          # 重复段：仍要回 ACK，否则对端会一直重传
                self.retrans[sn] = self.retrans.get(sn, 0) + 1
            else:
                if sn > self.rcv_nxt:
                    self.stats['ooo'] += 1      # 乱序：先缓存，ACK 仍带累计 rcv_nxt
                self.rcv_buf[sn] = seg["payload"]
            self.last_push_ts = seg["ts"]
            while self.rcv_nxt in self.rcv_buf:
                delivered.append(self.rcv_buf.pop(self.rcv_nxt))
                self.rcv_nxt += 1
            # [FIX-81] ACK 回显被确认段的 ts（RTT），una 用累计水位
            replies.append(self.build(IKCP_CMD_ACK, sn, self.rcv_nxt, ts=seg["ts"]))
            self.stats['ack_out'] += 1
        elif seg["cmd"] == IKCP_CMD_ACK:
            self.acked.add(seg["sn"])
            if seg["una"] > self.una:
                self.una = seg["una"]
        elif seg["cmd"] == IKCP_CMD_WASK:
            self.stats['wask'] += 1
            replies.append(self.build(IKCP_CMD_WINS, self.sn, self.rcv_nxt))
            self.stats['wins_out'] += 1
        else:
            self.stats['other'] += 1
        return replies, delivered

    def send(self, payload):
        """打成 PUSH 段（不分片）"""
        seg = self.build(IKCP_CMD_PUSH, self.sn, self.rcv_nxt, payload)
        self.sn += 1
        return [seg]

    def send_fragmented(self, payload, mss=1176):
        """按 frg 倒序分片发送（KCP 协议要求 frg = n-1, n-2, ..., 1, 0；游戏侧 MSS=1176）"""
        segs = []
        total = len(payload)
        if total == 0:
            return self.send(b"")
        n_segs = (total + mss - 1) // mss
        pos = 0
        idx = 0
        while pos < total:
            chunk = payload[pos:pos + mss]
            frg = max(0, min(255, n_segs - 1 - idx))
            segs.append(self.build(IKCP_CMD_PUSH, self.sn, self.rcv_nxt, chunk, frg=frg))
            self.sn += 1
            pos += mss
            idx += 1
        return segs

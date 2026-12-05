#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""udp_relay.py - lossless UDP relay with self-written pcapng output.

Why this exists: pktmon on this machine captured zero game packets twice,
including on a real 14-minute official session with 8 successful scene loads.
A relay does not need a capture driver: if we are in the path we see every
datagram by construction, so loss is zero and the file is always analyzable.

    client --> MITM(443, rewrites patch addr/port) --> THIS RELAY --> real server

Usage:
  python tools/udp_relay.py --listen 2001 --target auto  --out cap.pcapng
  python tools/udp_relay.py --listen 2001 --target 1.2.3.4:2001 --out cap.pcapng

  --target auto  reads configs/official_target.json, which the MITM writes the
                 moment it rewrites a patch response. Resolution is LAZY: the
                 file does not exist yet when the relay starts, because the
                 client has not asked for the patch yet. The first datagram of
                 the first client triggers the lookup, and it is retried.
"""
import argparse, json, os, signal, socket, struct, sys, threading, time

NL = chr(10)


class PcapngWriter:
    def __init__(self, path, snaplen=262144, flush_every=1):
        self.path = path
        self.snaplen = snaplen
        self.flush_every = flush_every
        self.n = 0
        self.bytes = 0
        self.lock = threading.Lock()
        self.f = open(path, "wb")
        self._write_shb()
        self._write_idb()

    def _block(self, btype, body):
        total = 12 + len(body)
        self.f.write(struct.pack("<II", btype, total))
        self.f.write(body)
        self.f.write(struct.pack("<I", total))

    def _write_shb(self):
        self._block(0x0A0D0D0A, struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1))

    def _write_idb(self):
        self.f.flush()
        body = struct.pack("<HHI", 1, 0, self.snaplen)
        body += struct.pack("<HH", 2, 14) + struct.pack("<H", 1) + struct.pack("<H", 0)
        body += struct.pack("<HH", 9, 1) + bytes([6, 0, 0, 0])
        body += struct.pack("<HH", 0, 0)
        self._block(0x00000001, body)

    def write(self, payload, src, dst, ts=None):
        if ts is None:
            ts = time.time()
        eth = bytes(12) + struct.pack(">H", 0x0800)
        udp = struct.pack(">HHHH", src[1], dst[1], 8 + len(payload), 0)
        ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, 20 + 8 + len(payload), 0, 0,
                         64, 17, 0, socket.inet_aton(src[0]), socket.inet_aton(dst[0]))
        pkt = eth + ip + udp + payload
        sec = int(ts)
        usec = int((ts - sec) * 1000000)
        body = struct.pack("<IIIII", 0, sec >> 32, sec & 0xFFFFFFFF, usec, len(pkt))
        body += pkt
        body += bytes((4 - len(pkt) % 4) % 4)
        with self.lock:
            self._block(0x00000006, body)
            self.n += 1
            self.bytes += len(pkt)
            # 每包都 flush：被杀进程（TaskKill / terminate）时缓冲区不会丢。
            # 代价可以忽略（一局 60pps 也就 ~200KB/s）。
            if self.flush_every and self.n % self.flush_every == 0:
                self.f.flush()

    def close(self):
        try:
            self.f.flush()
            self.f.close()
        except Exception:
            pass


def parse_target(spec, cfg_path):
    host, _, port = spec.rpartition(":")
    if not host or not port.isdigit():
        raise ValueError("bad target: " + spec)
    return (host, int(port))


def load_cfg(cfg_path):
    if not os.path.exists(cfg_path):
        return None
    try:
        c = json.load(open(cfg_path, encoding="utf-8"))
        return (c["addr"], int(c["port"]))
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, default=2001)
    ap.add_argument("--target", default="auto")
    ap.add_argument("--out", default=None)
    ap.add_argument("--cfg", default=None)
    a = ap.parse_args()

    here = os.path.dirname(os.path.abspath(__file__))
    cfg = a.cfg or os.path.join(here, "..", "configs", "official_target.json")
    if a.out is None:
        a.out = time.strftime("relay_%Y%m%d_%H%M%S.pcapng")

    w = PcapngWriter(a.out)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", a.listen))
    print("relay listening :%d" % a.listen)
    print("output         %s" % os.path.abspath(a.out))
    if a.target == "auto":
        print("target         auto -> %s" % os.path.abspath(cfg))
        c = load_cfg(cfg)
        print("               now: %s" % ("(not yet known, will retry)" if not c else str(c)))
    else:
        print("target         %s" % a.target)

    upstream = {}
    target = None if a.target == "auto" else parse_target(a.target, cfg)
    stop = threading.Event()

    def on_sig(*_):
        stop.set()

    signal.signal(signal.SIGINT, on_sig)
    signal.signal(signal.SIGTERM, on_sig)

    try:
        while not stop.is_set():
            sock.settimeout(0.5)
            try:
                data, caddr = sock.recvfrom(65535)
            except socket.timeout:
                continue
            except OSError:
                break

            if target is None:
                target = load_cfg(cfg)
                if target is None:
                    print("!! 还不能转发：%s 里没有官服地址。" % cfg)
                    print("   先把 MITM 跑起来并让客户端请求一次 patch，然后再玩。")
                    target = None
                    continue
                print("target resolved: %s:%d" % target)

            us = upstream.get(caddr)
            if us is None:
                us = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
                us.bind(("0.0.0.0", 0))
                upstream[caddr] = us
                print("client %s:%d" % (caddr[0], caddr[1]))

                def pump(su=us, ca=caddr, tg=target):
                    while True:
                        try:
                            d2, _ = su.recvfrom(65535)
                        except OSError:
                            return
                        w.write(d2, tg, ca)
                        try:
                            sock.sendto(d2, ca)
                        except OSError:
                            return

                threading.Thread(target=pump, daemon=True).start()

            w.write(data, caddr, target)
            try:
                us.sendto(data, target)
            except OSError as e:
                print("send failed: %s" % e)
    finally:
        w.close()
        print()
        print("packets %d, wire bytes %d" % (w.n, w.bytes))
        print("written %s" % os.path.abspath(a.out))
        print("next: node tools/kcp_analyze.mjs \"%s\" <outdir>" % os.path.basename(a.out))


if __name__ == "__main__":
    main()

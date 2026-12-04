#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""udp_relay.py - lossless UDP relay with pcapng output.

Why: pktmon captured 339 packets over a real 14-minute official session that
had 8 successful scene loads, and zero of them were game traffic. A relay does
not need a capture driver at all: if we sit in the path we see every datagram
by construction, so loss is zero.

Architecture:
  client --> MITM(443) rewrites patch addr/port --> THIS RELAY --> real server

Usage:
  python tools/udp_relay.py --listen 2001 --target 1.2.3.4:2001 --out cap.pcapng
  python tools/udp_relay.py --listen 2001 --target auto --out cap.pcapng
"""
import argparse, json, socket, struct, threading, time


class PcapngWriter:
    def __init__(self, path, snaplen=65535):
        self.f = open(path, "wb")
        self.snaplen = snaplen
        self._write_shb()
        self._write_idb()

    def _block(self, btype, body):
        total = 12 + len(body)
        self.f.write(struct.pack("<II", btype, total))
        self.f.write(body)
        self.f.write(struct.pack("<I", total))

    def _write_shb(self):
        body = struct.pack("<IHHq", 0x1A2B3C4D, 1, 0, -1)
        self._block(0x0A0D0D0A, body)

    def _write_idb(self):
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
        ip_total = 20 + len(udp) + len(payload)
        ip = struct.pack(">BBHHHBBH4s4s", 0x45, 0, ip_total, 0, 0, 64, 17, 0,
                         socket.inet_aton(src[0]), socket.inet_aton(dst[0]))
        pkt = eth + ip + udp + payload
        sec = int(ts)
        usec = int((ts - sec) * 1000000)
        body = struct.pack("<IIIII", 0, sec >> 32, sec & 0xFFFFFFFF, usec, len(pkt))
        body += pkt
        body += bytes((4 - len(pkt) % 4) % 4)
        self._block(0x00000006, body)

    def close(self):
        self.f.flush()
        self.f.close()


def resolve_target(spec, cfg_path):
    if spec != "auto":
        host, _, port = spec.rpartition(":")
        return (host, int(port))
    cfg = json.load(open(cfg_path, encoding="utf-8"))
    return (cfg["addr"], int(cfg["port"]))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--listen", type=int, default=2001)
    ap.add_argument("--target", default="auto")
    ap.add_argument("--out", default="relay.pcapng")
    ap.add_argument("--cfg", default="configs/official_target.json")
    a = ap.parse_args()

    target = resolve_target(a.target, a.cfg)
    w = PcapngWriter(a.out)
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind(("0.0.0.0", a.listen))
    print("relay listening :%d -> %s:%d" % (a.listen, target[0], target[1]))
    print("writing", a.out)

    upstream = {}
    while True:
        data, caddr = sock.recvfrom(65535)
        us = upstream.get(caddr)
        if us is None:
            us = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            us.bind(("0.0.0.0", 0))
            upstream[caddr] = us
            print("new client %s:%d" % (caddr[0], caddr[1]))

            def pump(su=us, ca=caddr):
                while True:
                    try:
                        d2, _ = su.recvfrom(65535)
                    except OSError:
                        return
                    w.write(d2, target, ca)
                    try:
                        sock.sendto(d2, ca)
                    except OSError:
                        return

            threading.Thread(target=pump, daemon=True).start()

        w.write(data, caddr, target)
        us.sendto(data, target)


if __name__ == "__main__":
    main()

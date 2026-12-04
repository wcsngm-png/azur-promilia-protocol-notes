import fs from "node:fs";
import path from "node:path";
import os from "node:os";

/**
 * kcp_analyze.mjs v3
 *
 * 用法: node tools/kcp_analyze.mjs <file.pcapng> [outDir] [compare.pcapng]
 *
 * v3 关键改动：**按远端 IP:PORT + KCP conv 分流**。
 * 一次抓包里同时有官服和私服的流量时（客户端 IP 都是本机同一张网卡），
 * 只按端口分流会把两条 KCP 会话的 GCM 序号混在一起，算出来的丢包率是假的。
 */

const args = process.argv.slice(2);
const file = args[0];
if (!file) {
    console.error("usage: node tools/kcp_analyze.mjs <file.pcapng> [outDir] [compare.pcapng]");
    process.exit(1);
}
const outDir = args[1] && !args[1].endsWith(".pcapng") ? args[1] : null;
const compare = args[1]?.endsWith(".pcapng") ? args[1] : args[2];

// 弱混淆密钥不随仓库分发（属于从客户端提取的数据）。
// 请自行放到 configs/wire-key.json，格式为 1~256 之间的整数数组。
const KEY_PATH = new URL("../configs/wire-key.json", import.meta.url);
let WIRE_KEY;
try {
    WIRE_KEY = Buffer.from(JSON.parse(fs.readFileSync(KEY_PATH, "utf8")));
} catch {
    console.error(
        "缺少 configs/wire-key.json\n" +
        "  弱混淆（flag 无 2/4 的帧）需要这份密钥才能解头和正文。\n" +
        "  获取方式见 configs/wire-key.json.README\n" +
        "  如果只想看加密帧（flag 4/5）的头部，可以临时放一个全 0 的占位数组。"
    );
    process.exit(2);
}
const LOCAL_IPS = new Set(["127.0.0.1", "::1"]);
for (const list of Object.values(os.networkInterfaces())) for (const a of list || []) LOCAL_IPS.add(a.address);

function weakXor(buf) {
    const out = Buffer.from(buf);
    const K = Math.floor(out.length / 3);
    for (let i = 7; i < out.length; i++) out[i] ^= WIRE_KEY[(K + i - 7) % WIRE_KEY.length];
    return out;
}
function unweak(frameBuf) {
    const flag = frameBuf[4];
    if (flag & 2 || flag & 4) return frameBuf;
    return weakXor(frameBuf);
}

function readPcapng(f) {
    const buf = fs.readFileSync(f);
    const epbs = [];
    let off = 0;
    let linkType = 1;
    while (off + 12 <= buf.length) {
        const btype = buf.readUInt32LE(off);
        const blen = buf.readUInt32LE(off + 4);
        if (blen < 12 || off + blen > buf.length) break;
        const body = buf.subarray(off + 8, off + blen - 4);
        if (btype === 1) linkType = body.readUInt16LE(0);
        else if (btype === 6) {
            const tsH = buf.readUInt32LE(off + 12);
            const tsL = buf.readUInt32LE(off + 16);
            const capLen = buf.readUInt32LE(off + 20);
            epbs.push({ ts: tsH * 4294967296 + tsL, pkt: buf.subarray(off + 28, off + 28 + capLen) });
        }
        off += blen;
    }
    return { epbs, linkType };
}

function parseUdp(pkt, linkType) {
    let l2 = linkType === 1 ? 14 : linkType === 113 ? 16 : linkType === 0 ? 4 : 0;
    if (!l2) return null;
    if (linkType === 1) {
        const et = pkt.readUInt16BE(12);
        if (et === 0x8100) l2 = 18;
        else if (et !== 0x0800) return null;
    }
    if (pkt.length < l2 + 28) return null;
    const ip = pkt.subarray(l2);
    if (ip[0] >> 4 !== 4 || ip[9] !== 17) return null;
    const ihl = (ip[0] & 0xf) * 4;
    const udp = ip.subarray(ihl);
    if (udp.length < 8) return null;
    const ulen = udp.readUInt16BE(4);
    return {
        src: ip[12] + "." + ip[13] + "." + ip[14] + "." + ip[15],
        dst: ip[16] + "." + ip[17] + "." + ip[18] + "." + ip[19],
        sport: udp.readUInt16BE(0),
        dport: udp.readUInt16BE(2),
        payload: udp.subarray(8, Math.max(8, Math.min(ulen, udp.length))),
    };
}

function findKcp(b) {
    for (let st = 0; st <= 24; st++) {
        if (b.length - st < 24) return null;
        const cmd = b[st + 4];
        const len = b.readUInt32LE(st + 20);
        if (cmd < 81 || cmd > 84) continue;
        if (len > b.length - st - 24) continue;
        return {
            st,
            conv: b.readUInt32LE(st),
            cmd,
            frg: b[st + 5],
            kts: b.readUInt32LE(st + 8),
            sn: b.readUInt32LE(st + 12),
            len,
        };
    }
    return null;
}

function cutStream(stream, offsets, dir) {
    const frames = [];
    let resync = 0;
    let i = 0;
    const tsAt = (pos) => {
        let t = 0;
        for (const o of offsets) if (o.start <= pos) t = o.ts;
        return t;
    };
    while (i + 7 <= stream.length) {
        const total = stream.readUInt32BE(i);
        const flag = stream[i + 4];
        if (total >= 25 && total <= 4 * 1024 * 1024 && !(flag & ~7) && i + total <= stream.length) {
            const fb = unweak(Buffer.from(stream.subarray(i, i + total)));
            const mid = fb.readUInt16BE(5);
            if (mid > 0) {
                frames.push({
                    dir,
                    app: {
                        total,
                        flag,
                        mid,
                        error: fb.readUInt16BE(7),
                        seq: fb.readUInt32BE(9),
                        pushSeq: fb.readUInt32BE(13),
                        signature: fb.readBigUInt64BE(17),
                        gcm: flag & 4 ? fb.readBigUInt64BE(25) : null,
                    },
                    raw: fb,
                    ts: tsAt(i),
                });
                i += total;
                continue;
            }
        }
        resync++;
        i++;
    }
    return { frames, resync };
}

// ---------- 抓包读取 ----------
const { epbs, linkType } = readPcapng(file);
const udps = [];
for (const e of epbs) {
    const u = parseUdp(e.pkt, linkType);
    if (u) udps.push({ ts: e.ts, ...u });
}

// 五元组（带 IP）
const flow5 = new Map();
for (const u of udps) {
    const k = u.src + ":" + u.sport + " -> " + u.dst + ":" + u.dport;
    const f = flow5.get(k) || { k, n: 0, bytes: 0 };
    f.n++;
    f.bytes += u.payload.length;
    flow5.set(k, f);
}

// KCP 段
const segRaw = [];
for (const u of udps) {
    const k = findKcp(u.payload);
    if (!k) continue;
    segRaw.push({
        ts: u.ts,
        src: u.src,
        dst: u.dst,
        sport: u.sport,
        dport: u.dport,
        k,
        payload: u.payload.subarray(k.st + 24, k.st + 24 + k.len),
    });
}
const portCount = new Map();
for (const s of segRaw) {
    const p = Math.min(s.sport, s.dport);
    portCount.set(p, (portCount.get(p) || 0) + 1);
}
const gamePort = [...portCount.entries()].sort((a, b) => b[1] - a[1])[0]?.[0] ?? null;

// 去重
const seen = new Set();
const segs = [];
let dupPackets = 0;
for (const s of segRaw) {
    if (Math.min(s.sport, s.dport) !== gamePort) continue;
    const key = s.sport + "|" + s.dport + "|" + s.k.conv + "|" + s.k.sn + "|" + s.k.kts + "|" + s.k.len + "|" + s.payload.subarray(0, 16).toString("hex");
    if (seen.has(key)) {
        dupPackets++;
        continue;
    }
    seen.add(key);
    const serverIsSrc = s.sport === gamePort;
    s.dir = serverIsSrc ? "S2C" : "C2S";
    s.remote = serverIsSrc ? s.src : s.dst;     // 服务器 IP（源端口是游戏端口时源就是服务器）
    s.remotePort = gamePort;
    s.client = serverIsSrc ? s.dst : s.src;
    segs.push(s);
}

// 按 (remote, conv) 分会话
const sessions = new Map();
for (const s of segs) {
    const key = s.remote + "|" + s.k.conv;
    const it = sessions.get(key) || { key, remote: s.remote, conv: s.k.conv, segs: [] };
    it.segs.push(s);
    sessions.set(key, it);
}
const sessList = [...sessions.values()].sort((a, b) => b.segs.length - a.segs.length);

function buildStream(list) {
    const sorted = [...list].filter((s) => s.k.cmd === 81 && s.k.len > 0).sort((a, b) => a.k.sn - b.k.sn);
    const snSeen = new Set();
    const parts = [];
    const offsets = [];
    let cursor = 0;
    let dupSn = 0;
    for (const s of sorted) {
        if (snSeen.has(s.k.sn)) {
            dupSn++;
            continue;
        }
        snSeen.add(s.k.sn);
        parts.push(s.payload);
        offsets.push({ start: cursor, ts: s.ts });
        cursor += s.payload.length;
    }
    return { stream: Buffer.concat(parts), offsets, n: sorted.length, dupSn };
}

function analyzeSession(sess) {
    const out = { remote: sess.remote, conv: sess.conv, local: LOCAL_IPS.has(sess.remote), dirs: {} };
    const all = [];
    for (const dir of ["S2C", "C2S"]) {
        const list = sess.segs.filter((s) => s.dir === dir);
        const { stream, offsets, n, dupSn } = buildStream(list);
        const { frames, resync } = cutStream(stream, offsets, dir);
        out.dirs[dir] = { segs: n, dupSn, streamBytes: stream.length, frames: frames.length, resync };
        for (const f of frames) all.push(f);
    }
    all.sort((a, b) => (a.ts || 0) - (b.ts || 0));
    out.frames = all;
    out.t0 = all.length ? all[0].ts : 0;

    out.gaps = (dir) => {
        const list = all.filter((f) => f.dir === dir && f.app.gcm !== null);
        const r = { count: list.length, first: null, last: null, missing: [], dup: 0 };
        if (!list.length) return r;
        const vals = list.map((f) => Number(f.app.gcm)).sort((a, b) => a - b);
        r.first = vals[0];
        r.last = vals[vals.length - 1];
        const set = new Set(vals);
        r.dup = vals.length - set.size;
        let prev = null;
        for (const v of [...set].sort((a, b) => a - b)) {
            if (prev !== null && v > prev + 1) r.missing.push([prev, v]);
            prev = v;
        }
        return r;
    };
    out.byMid = new Map();
    for (const f of all) {
        const k = f.dir + ":" + f.app.mid;
        const it = out.byMid.get(k) || { dir: f.dir, mid: f.app.mid, n: 0, min: 1e9, max: 0, errors: 0, flags: new Set() };
        it.n++;
        it.min = Math.min(it.min, f.app.total);
        it.max = Math.max(it.max, f.app.total);
        if (f.app.error) it.errors++;
        it.flags.add(f.app.flag);
        out.byMid.set(k, it);
    }
    out.mids = [...out.byMid.values()].sort((a, b) => (a.dir === b.dir ? a.mid - b.mid : a.dir < b.dir ? -1 : 1));
    return out;
}

const results = sessList.map(analyzeSession);

const L = [];
L.push("=== 文件 ===");
L.push(path.basename(file) + "  " + (fs.statSync(file).size / 1048576).toFixed(1) + "MB  linkType=" + linkType);
L.push("packets=" + epbs.length + "  udp=" + udps.length + "  kcpSeg(去重前)=" + segRaw.length +
    "  去重=" + dupPackets + "  有效段=" + segs.length + "  → 游戏端口 " + gamePort);

L.push("");
L.push("=== 0. UDP 流（带 IP，用来确认到底连的谁）===");
const fl = [...flow5.values()].sort((a, b) => b.bytes - a.bytes).slice(0, 10);
for (const f of fl) L.push("  " + f.k.padEnd(46) + " n=" + String(f.n).padStart(6) + " bytes=" + f.bytes);
const peers = new Set(segs.map((s) => s.remote));
L.push("  游戏对端: " + [...peers].join(", "));
L.push("  → " + ([...peers].every((p) => LOCAL_IPS.has(p))
    ? "全部是本机地址：抓到的是私服流量，没有官服数据"
    : "含非本机地址，官方流量在包里"));

L.push("");
L.push("=== 1. 会话拆分（远端 IP + KCP conv）===");
L.push("  同一端口上有多条 KCP 会话时必须分开算，否则 GCM 序号会串，丢包率是假的。");
for (const r of results) {
    const n = r.dirs.S2C.segs + r.dirs.C2S.segs;
    L.push("  " + (r.local ? "[私服] " : "[官方] ") + r.remote + ":" + gamePort +
        "  conv=" + r.conv + "  段=" + n + "  S2C帧=" + r.dirs.S2C.frames + "  C2S帧=" + r.dirs.C2S.frames +
        "  时长=" + ((r.frames.length ? r.frames[r.frames.length - 1].ts - r.t0 : 0) / 1e6).toFixed(1) + "s");
}

for (const r of results) {
    const tag = r.local ? "私服" : "官方";
    L.push("");
    L.push("################################################################");
    L.push("### " + tag + "  " + r.remote + ":" + gamePort + "  conv=" + r.conv);
    L.push("################################################################");
    for (const d of ["S2C", "C2S"]) {
        const s = r.dirs[d];
        L.push("  " + d + ": push段=" + s.segs + " 重复sn=" + s.dupSn + " 流=" + s.streamBytes + "B 帧=" + s.frames + " 重同步=" + s.resync);
    }
    const gS = r.gaps("S2C");
    const gC = r.gaps("C2S");
    L.push("");
    L.push("  --- Gate GCM 序号 ---");
    for (const [t, g] of [["S2C", gS], ["C2S", gC]]) {
        if (!g.count) { L.push("    " + t + ": 无加密帧"); continue; }
        const span = g.last - g.first + 1;
        L.push("    " + t + ": frames=" + g.count + " seq " + g.first + ".." + g.last +
            " span=" + span + " 缺失=" + (span - g.count) + " 重复=" + g.dup);
        for (const [a, b] of g.missing.slice(0, 8)) L.push("        缺 " + (b - a - 1) + " @ " + (a + 1) + ".." + (b - 1));
    }
    if (gS.count) {
        const span = gS.last - gS.first + 1;
        const lost = span - gS.count;
        L.push("  --- 完整性 ---");
        L.push("    S2C 服务端封 " + span + " 帧，抓到 " + gS.count + "，丢 " + lost + " (" + ((lost / span) * 100).toFixed(1) + "%)" +
            (lost === 0 ? "  OK" : lost / span < 0.02 ? "  少量丢失" : "  不可作为顺序基准"));
    }
    const errs = r.frames.filter((f) => f.app.error && f.dir === "S2C");
    L.push("  --- S2C 非零 error ---");
    if (!errs.length) L.push("    （无）");
    else {
        const m = new Map();
        for (const f of errs) m.set(f.app.mid + ":" + f.app.error, (m.get(f.app.mid + ":" + f.app.error) || 0) + 1);
        for (const [k, n] of m) L.push("    mid:error = " + k + " x" + n);
    }
    L.push("  --- 按 mid 汇总 ---");
    for (const x of r.mids)
        L.push("    " + x.dir + " " + String(x.mid).padStart(6) + " n=" + String(x.n).padStart(4) +
            " size=" + (x.min === x.max ? String(x.min) : x.min + "~" + x.max) +
            " flags=" + [...x.flags].join("/") + (x.errors ? " ERR=" + x.errors : ""));
    L.push("  --- S2C 前 120 帧顺序 ---");
    L.push("    " + r.frames.filter((f) => f.dir === "S2C").slice(0, 120).map((f) => f.app.mid).join(" "));
}

// 差异
if (results.length > 1) {
    const sets = results.map((r) => new Set(r.frames.map((f) => f.dir + ":" + f.app.mid)));
    L.push("");
    L.push("=== 会话间差异 ===");
    for (let i = 0; i < results.length; i++)
        for (let j = i + 1; j < results.length; j++) {
            const a = (results[i].local ? "私服" : "官方") + i;
            const b = (results[j].local ? "私服" : "官方") + j;
            L.push("  " + a + " 有、" + b + " 无: " + ([...sets[i]].filter((x) => !sets[j].has(x)).join(" ") || "无"));
            L.push("  " + b + " 有、" + a + " 无: " + ([...sets[j]].filter((x) => !sets[i].has(x)).join(" ") || "无"));
        }
}

console.log(L.join("\n"));

if (outDir) {
    fs.mkdirSync(outDir, { recursive: true });
    for (let idx = 0; idx < results.length; idx++) {
        const r = results[idx];
        const sub = results.length > 1 ? path.join(outDir, (r.local ? "private_" : "official_") + r.conv) : outDir;
        fs.mkdirSync(sub, { recursive: true });
        const rows = ["t_rel_ms,dir,mid,flag,total,error,seq,pushSeq,gcm_seq,signature"];
        for (const f of r.frames)
            rows.push([
                (((f.ts || r.t0) - r.t0) / 1e3).toFixed(1),
                f.dir, f.app.mid, f.app.flag, f.app.total, f.app.error, f.app.seq, f.app.pushSeq,
                f.app.gcm === null ? "" : f.app.gcm.toString(), f.app.signature.toString(16),
            ].join(","));
        fs.writeFileSync(path.join(sub, "timeline.csv"), rows.join("\n"));
        fs.writeFileSync(path.join(sub, "s2c_order.json"),
            JSON.stringify(r.frames.filter((f) => f.dir === "S2C").map((f) => ({ id: f.app.mid, len: f.app.total })), null, 1));
        const rawDir = path.join(sub, "frames");
        fs.mkdirSync(rawDir, { recursive: true });
        r.frames.forEach((f, i) => {
            fs.writeFileSync(path.join(rawDir, String(i).padStart(5, "0") + "_" + f.dir + "_mid" + f.app.mid + "_len" + f.app.total + ".bin"), f.raw);
        });
    }
    console.log("\n-> " + outDir + "/(official_*|private_*)/{timeline.csv,s2c_order.json,frames/}");
}

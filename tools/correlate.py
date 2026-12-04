#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""correlate.py - align Player.log with timeline.csv into one chronological view.

Why: the hard part of research is not capturing, it is knowing what the player
actually did. Player.log IS an action log (scene switches, formations, battles,
UI). Aligning it with the network frames means nobody has to narrate anything.

Usage:
  python tools/correlate.py <timeline.csv> <Player.log> [-o out.txt]

Alignment: timeline.csv has t_rel_ms; Player.log has no absolute time, so two
anchors give a linear mapping:
  anchor1: first C2S 5001  <->  first line containing "Start EnterGame ServerOpen"
  anchor2: first C2S 9100  <->  first line containing "SceneService:EnterSceneInternal"
Approximate (frame rate varies) but good enough to tell which frames an action
produced.
"""
import csv, io, sys, argparse

NL = chr(10)

ANCHORS = [
    ("5001", "Start EnterGame ServerOpen"),
    ("9100", "SceneService:EnterSceneInternal"),
]

SKIP_PREFIX = ("UnityEngine.", "Lens.", "Azur.", "Cysharp.", "System.",
               "AzurEngine.", "Gameplay.", "StateUpdateService", "ServiceProxy")


def load_frames(path):
    rows = []
    with io.open(path, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            try:
                r["t"] = float(r["t_rel_ms"])
            except Exception:
                continue
            rows.append(r)
    return rows


def load_log(path):
    events = []
    with io.open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f, 1):
            s = line.rstrip()
            if not s or s.startswith("    "):
                continue
            if any(s.startswith(p) for p in SKIP_PREFIX):
                continue
            events.append((i, s))
    return events


def build_mapping(frames, path):
    # 锚点必须在【原始】日志里找 —— EnterSceneInternal 那一行的前缀是 Azur.*，
    # 会被 SKIP_PREFIX 过滤掉，所以不能拿过滤后的 events 来定锚。
    first = {}
    with io.open(path, encoding="utf-8", errors="replace") as f:
        for i, line in enumerate(f, 1):
            for _, needle in ANCHORS:
                if needle not in first and needle in line:
                    first[needle] = i
    pairs = []
    for mid, needle in ANCHORS:
        fr = next((f for f in frames if f["dir"] == "C2S" and f["mid"] == mid), None)
        if fr and needle in first:
            pairs.append((first[needle], fr["t"]))
    pairs.sort()
    return pairs


def line_to_time(line_no, pairs):
    if not pairs:
        return None
    if len(pairs) == 1:
        return pairs[0][1]
    if line_no <= pairs[0][0]:
        (l0, t0), (l1, t1) = pairs[0], pairs[1]
        k = (t1 - t0) / max(1, (l1 - l0))
        return t0 + (line_no - l0) * k
    if line_no >= pairs[-1][0]:
        (l0, t0), (l1, t1) = pairs[-2], pairs[-1]
        k = (t1 - t0) / max(1, (l1 - l0))
        return t1 + (line_no - l1) * k
    for j in range(len(pairs) - 1):
        (l0, t0), (l1, t1) = pairs[j], pairs[j + 1]
        if l0 <= line_no <= l1:
            k = (t1 - t0) / max(1, (l1 - l0))
            return t0 + (line_no - l0) * k
    return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("timeline")
    ap.add_argument("playerlog")
    ap.add_argument("-o", "--out", default=None)
    a = ap.parse_args()

    frames = load_frames(a.timeline)
    events = load_log(a.playerlog)
    pairs = build_mapping(frames, a.playerlog)

    out = []
    out.append("# capture <-> Player.log correlation")
    out.append("")
    n_c2s = sum(1 for f in frames if f["dir"] == "C2S")
    out.append("frames %d (C2S %d / S2C %d), log lines kept %d" % (
        len(frames), n_c2s, len(frames) - n_c2s, len(events)))
    out.append("")
    if pairs:
        out.append("anchors:")
        for l, t in pairs:
            out.append("  log line %-7d <-> t=%8.1f ms" % (l, t))
    else:
        out.append("!! no anchor found; csv and Player.log may be from different sessions")
    out.append("")

    if not pairs:
        sys.stdout.write(NL.join(out) + NL)
        return

    merged = []
    for f in frames:
        merged.append((f["t"], 0, "%s %-6s len=%-5s seq=%-4s gcm=%s" % (
            f["dir"], f["mid"], f["total"], f["seq"], f.get("gcm_seq") or "")))
    for ln, s in events:
        t = line_to_time(ln, pairs)
        if t is None:
            continue
        merged.append((t, 1, "L%-6d %s" % (ln, s[:150])))
    merged.sort(key=lambda x: (x[0], x[1]))

    out.append("## merged timeline")
    out.append("")
    prev = None
    for t, kind, text in merged:
        if prev is not None and t - prev > 3000:
            out.append("      ......  %.1f s gap  ......" % ((t - prev) / 1000.0))
        out.append("%9.1f ms  %s" % (t, text))
        prev = t

    txt = NL.join(out) + NL
    if a.out:
        io.open(a.out, "w", encoding="utf-8").write(txt)
        print("wrote %s (%d lines)" % (a.out, len(out)))
    else:
        sys.stdout.write(txt)


if __name__ == "__main__":
    main()

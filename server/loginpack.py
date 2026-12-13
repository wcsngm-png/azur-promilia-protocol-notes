# -*- coding: utf-8 -*-
"""登录后一次性推送包：按真服抓包顺序推送 30+ 条初始同步"""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.stdout.reconfigure(encoding='utf-8', errors='replace')
import pbcodec, schema, filler, content

# 真服登录后推送顺序（id, 真服长度）—— 来自 2026-12-02 抓包
LOGIN_PUSH = [
    (6518, 63), (6601, 156), (6602, 57), (9126, 51), (9865, 55),
    (9900, 138), (9901, 54), (9907, 53), (10400, 343), (9147, 49),
    (9900, 120), (9901, 54), (9907, 53), (10772, 51), (11450, 271),
    (18000, 395), (19003, 80), (9900, 5279), (5104, 278), (6031, 404),
    (6580, 99), (6601, 230), (9512, 49), (9616, 49), (9907, 53),
    (9909, 52), (10400, 601), (10442, 51), (11600, 49), (19002, 53),
    (6102, 451), (6229, 49), (9700, 222), (11025, 73), (11255, 49),
    (11260, 49), (11880, 2716),
]

GEN = {
    9900: lambda: content.achievement_sync(),
    6031: lambda: content.ornament_sync(),
    6102: lambda: content.home_sync(),
    9700: lambda: content.gacha_info(),
    10400: lambda: content.activity_sync(),
    5104: lambda: content.table('item') and {'infos': []},
}


def _pad_to(k, obj, target):
    """用第一个 repeated 字段填充，把长度补到 target 的 80% 以上"""
    import json as _J
    _root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', '..'))
    idx = _J.load(open(os.path.join(_root, 'out', 'dump', 'proto_index.json'), encoding='utf-8'))
    fields = (idx.get(k) or {}).get('fields') or []
    rep = next((f for f in fields if f.get('repeated')), None)
    if not rep:
        return pbcodec.encode(k, obj)
    name = rep['name']
    typ = str(rep.get('type'))
    sub = (idx.get(typ) or {}).get('fields') or []
    best = pbcodec.encode(k, obj)
    for n in range(1, 60):
        if name not in obj or not isinstance(obj.get(name), list):
            obj[name] = []
        if sub:
            e = {}
            idf = next((f['name'] for f in sub if 'id' in f['name']), None)
            if idf:
                e[idf] = 1000 + n
            obj[name].append(e)
        else:
            obj[name].append(1)
        try:
            best = pbcodec.encode(k, obj)
        except Exception:
            break
        if len(best) >= target * 0.8:
            break
    return best

def build_for(mid, real=0):
    """按 mid 单独构造一条推送；构造不出来就返回 b''（官服很多帧就是 25+24=49 的空帧）"""
    d = schema.DISPATCH.get(mid) or {}
    k = d.get('rsp_key')
    if not k:
        return b''
    obj = None
    g = GEN.get(mid)
    if g:
        try:
            obj = g()
        except Exception:
            obj = None
    if obj is None:
        try:
            obj = filler.default_for(k)
        except Exception:
            return b''
    try:
        if real and os.environ.get('AZUR_LOGIN_PAD', '1') == '1':
            return _pad_to(k, obj, real)
        return pbcodec.encode(k, obj)
    except Exception:
        return b''


def build_all():
    out = []
    for mid, real in LOGIN_PUSH:
        d = schema.DISPATCH.get(mid) or {}
        k = d.get('rsp_key')
        if not k:
            continue
        obj = None
        g = GEN.get(mid)
        if g:
            try:
                obj = g()
            except Exception:
                obj = None
        if obj is None:
            try:
                obj = filler.default_for(k)
            except Exception:
                continue
        try:
            pb = _pad_to(k, obj, real) if os.environ.get('AZUR_LOGIN_PAD', '1') == '1' else pbcodec.encode(k, obj)
        except Exception:
            continue
        out.append((mid, pb, real))
    return out

if __name__ == '__main__':
    items = build_all()
    print('登录推送包: %d 条' % len(items))
    print('%-7s %-34s %7s %7s' % ('id', 'name', 'ours', 'real'))
    for mid, pb, real in items:
        d = schema.DISPATCH.get(mid) or {}
        print('%-7d %-34s %7d %7d' % (mid, str(d.get('name'))[:34], len(pb), real))
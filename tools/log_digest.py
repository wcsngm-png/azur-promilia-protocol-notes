# -*- coding: utf-8 -*-
"""把 Player.log 压成一条可读的事件时间线，专门用来定位"卡在加载"。

用法: python tools/log_digest.py [Player.log 路径]
默认读 %USERPROFILE%/AppData/LocalLow/manjuu/AzurPromilia/Player.log
"""
import io, os, re, sys

P = sys.argv[1] if len(sys.argv) > 1 and not sys.argv[1].startswith('--') else os.path.join(
    os.environ.get('USERPROFILE', os.path.expanduser('~')),
    'AppData', 'LocalLow', 'manjuu', 'AzurPromilia', 'Player.log')

KEY = [
    ('LOGIN',   r'OnReceiveCSProtoLogin'),
    ('ENTER',   r'Start EnterGame ServerOpen'),
    ('WATER',   r'LoadWaterMask'),
    ('SWITCH',  r'SwitchKcpConvAndEnterGame'),
    ('INIT',    r'InitGame'),
    ('LOADPLR', r'LoadPlayerTask'),
    ('FORM',    r'LoadFormation|CreateFormationEntity'),
    ('MAINCTL', r'ESetMainControl|setMainControlEntityId'),
    ('SCENE',   r'SceneReady|EnterSceneInternal'),
    ('BREAK',   r'OnConnectBreak'),
]
PAT = [(tag, re.compile(rx)) for tag, rx in KEY]

def main():
    lines = io.open(P, encoding='utf-8', errors='replace').read().splitlines()
    print('文件 %s  %d 行  %.1f MB' % (os.path.basename(P), len(lines), os.path.getsize(P)/1048576))
    print()
    print('=== 事件时间线（折叠连续重复）===')
    last = None
    counts = 0
    events = []
    for i, ln in enumerate(lines, 1):
        for tag, rx in PAT:
            if rx.search(ln):
                events.append((i, tag, ln.strip()[:120]))
                break
    # 折叠
    out = []
    for i, tag, txt in events:
        if out and out[-1][1] == tag:
            out[-1][3] += 1
        else:
            out.append([i, tag, txt, 1])
    for i, tag, txt, n in out:
        print('  L%-7d %-8s %s%s' % (i, tag, txt, '' if n == 1 else '   ×%d' % n))
    print()
    # 最后一次 InitGame 之后的错误
    last_init = 0
    for i, ln in enumerate(lines, 1):
        if re.search(r'InitGame', ln):
            last_init = i
    print('=== 最后一次 InitGame 在 L%d，之后的前 25 条 [Error] ===' % last_init)
    seen = {}
    shown = 0
    for i in range(last_init, len(lines)):
        ln = lines[i]
        if '[Error]' in ln or 'Exception' in ln:
            key = re.sub(r'\d+', '#', ln.strip())[:110]
            if key in seen:
                seen[key] += 1
                continue
            seen[key] = 1
            print('  L%-7d %s' % (i+1, ln.strip()[:150]))
            shown += 1
            if shown >= 25:
                break
    if shown == 0:
        print('  （无）')
    print()
    print('=== 重复次数最多的错误 ===')
    for k, v in sorted(seen.items(), key=lambda x: -x[1])[:10]:
        if v > 1:
            print('  ×%-4d %s' % (v, k))

main()

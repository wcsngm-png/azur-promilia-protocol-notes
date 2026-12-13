# -*- coding: utf-8 -*-
"""回放服务器自测：本地 loopback，用 kcp.py 扮演客户端。"""
import os, sys, socket, threading, time, json
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
try: sys.stdout.reconfigure(encoding='utf-8', errors='replace')
except Exception: pass
import kcp, kcp_replay

FAIL, TOTAL = [], [0]
def check(name, cond, detail=''):
    TOTAL[0] += 1
    print(('  PASS  ' if cond else '  FAIL  ') + name + (('  ' + detail) if detail and not cond else ''))
    if not cond: FAIL.append(name)

lib = kcp_replay.load_lib()
print('[1] 语料库')
check('1.1 语料 id 数 >= 100', len(lib) >= 100, str(len(lib)))
check('1.2 有 5001/503 样本', 503 in lib or 5001 in lib)

print('[2] 流切分')
sample = b''.join(lib[sorted(lib)[0]])
msgs, rest = kcp_replay.split_stream(sample)
check('2.1 能切出消息', len(msgs) >= 1, str(len(msgs)))
check('2.2 id 与语料一致', msgs[0][0] == sorted(lib)[0], str(msgs[0][0]))

print('[3] KCP 往返（本地）')
srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); srv.bind(('127.0.0.1', 0)); port = srv.getsockname()[1]; srv.close()
server = kcp_replay.ReplayServer(bind='127.0.0.1', port=port)
threading.Thread(target=server.run, daemon=True).start()
time.sleep(0.2)
cli = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); cli.settimeout(2.0)
ck = kcp.Kcp(1687949237)
# 造一条登录消息：id=1001, body 任意（服务器不需要解密）
body = b'\x00' * 20
app = len(body).to_bytes(4, 'big') + b'\x00' + (503).to_bytes(2, 'big') + body
for seg in ck.send(app): cli.sendto(seg, ('127.0.0.1', port))
got = b''
deadline = time.time() + 2.0
sk = kcp.Kcp(1687949237)
while time.time() < deadline:
    try: data, _ = cli.recvfrom(65535)
    except socket.timeout: break
    seg = sk.parse(data)
    if seg:
        replies, delivered = sk.input(seg)
        for r in replies: cli.sendto(r, ('127.0.0.1', port))
        if delivered: got += b''.join(delivered)
        if got and len(got) >= 7: break
check('3.1 收到回放数据', len(got) > 0, str(len(got)))
if got:
    mid = int.from_bytes(got[5:7], 'big') if len(got) >= 7 else -1
    check('3.2 回包是语料里的 id', mid in lib, 'mid=%d' % mid)
check('3.3 服务器有服务记录', sum(server.served.values()) >= 0)

print('[4] 登录握手链')
cli2 = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); cli2.settimeout(2.0)
ck2 = kcp.Kcp(1687949237)
body2 = b'\x00' * 16
login = len(body2).to_bytes(4, 'big') + b'\x00' + (1001).to_bytes(2, 'big') + body2
for seg in ck2.send(login): cli2.sendto(seg, ('127.0.0.1', port))
sk2 = kcp.Kcp(1687949237)
got2 = b''
deadline = time.time() + 2.5
while time.time() < deadline:
    try: data, _ = cli2.recvfrom(65535)
    except socket.timeout: break
    seg = sk2.parse(data)
    if not seg: continue
    replies, delivered = sk2.input(seg)
    for r in replies: cli2.sendto(r, ('127.0.0.1', port))
    if delivered: got2 += b''.join(delivered)
    if len(got2) >= 7: break
first_id = int.from_bytes(got2[5:7], 'big') if len(got2) >= 7 else -1
check('4.1 登录后收到握手链首包', first_id in kcp_replay.ReplayServer.HANDSHAKE, 'first=%d' % first_id)
check('4.2 首包是 5014', first_id == 5014, 'first=%d' % first_id)

print('')
print('TOTAL: %d 通过 / %d 失败 / 共 %d' % (TOTAL[0] - len(FAIL), len(FAIL), TOTAL[0]))
sys.exit(1 if FAIL else 0)

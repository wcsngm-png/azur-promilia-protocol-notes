# -*- coding: utf-8 -*-
"""登录链（真实 protobuf 消息，字段来自 metadata 的 [ProtoMember]）

id 1001 CSProtoLogin      req=CSLogin       rsp=SCLogin {open_id,pid,server_token,guid,sign}
id 5001 CSProtoEnterGame  req=CSEnterGame   rsp=SCEnterGame{data:PlayerData, rc4_key, time*, seq*}
id 503  CSProtoPing       req=CSPing        rsp=SCPing {time_zone,time,time_msec,client_ts}
id 5007 CSProtoCreatePlayer req=CSCreatePlayer rsp=SCCreatePlayer{data:PlayerData}
"""
import hashlib, struct, time
from . import register

SERVER_TOKEN = b"srv-token-demo"
RC4_KEY = bytes(range(16))          # SCEnterGame.rc4_key：服务端下发的强加密密钥

def _pid(open_id: str) -> int:
    h = hashlib.sha1(open_id.encode()).digest()
    return 100000 + (struct.unpack("<I", h[:4])[0] % 900000)

@register(1001, "CSProtoLogin")
def cs_login(ctx, frame, req, rsp_key):
    open_id = (req or {}).get("open_id") or "anon"
    pid = _pid(open_id)
    st = ctx["ledger"]
    st.setdefault("players", {}).setdefault(str(pid), {
        "pid": pid, "open_id": open_id, "name": "Tester", "level": 1,
        "created": int(time.time()),
    })
    ctx["session"].update({"pid": pid, "logged_in": True})
    return {"open_id": open_id, "pid": pid, "server_token": SERVER_TOKEN.decode(),
            "guid": 1, "sign": 0}

@register(5001, "CSProtoEnterGame")
def cs_enter_game(ctx, frame, req, rsp_key):
    if not ctx["session"].get("logged_in"):
        return None                      # 未登录 → 空应答 + 错误码
    pid = ctx["session"]["pid"]
    ctx["session"]["entered"] = True
    now = int(time.time())
    data = {"basic_info": {"id": pid, "zone_id": 1, "name": "Tester".encode(),
                           "lv": 1, "gold": 0, "diamond": 0, "exp": 0,
                           "is_created": True, "language": 1, "map_id": 1}}
    return {"data": data, "reconnect": bool((req or {}).get("reconnect")),
            "time_zone": 8, "time": now, "time_msec": now * 1000 % 1000,
            "player_id": pid, "server_token": SERVER_TOKEN.decode(),
            "rc4_key": RC4_KEY, "ntf_seq": 1, "req_seq": 1,
            "line_id": 1, "server_id": "local-1", "node_id": "node-1", "global_zone_id": 1}

@register(503, "CSProtoPing")
def cs_ping(ctx, frame, req, rsp_key):
    now = int(time.time())
    return {"time_zone": 8, "time": now, "time_msec": now * 1000 % 1000,
            "client_ts": (req or {}).get("client_ts") or 0}

@register(5007, "CSProtoCreatePlayer")
def cs_create_player(ctx, frame, req, rsp_key):
    pid = ctx["session"].get("pid") or 100001
    name = (req or {}).get("name") or b"Tester"
    if isinstance(name, (bytes, bytearray)):
        name = bytes(name).decode("utf-8", "replace")
    return {"data": {"basic_info": {"id": pid, "zone_id": 1, "name": name.encode() if isinstance(name, str) else name,
                                    "lv": 1, "is_created": True}}}

@register(1002, "CSProtoLogout")
def cs_logout(ctx, frame, req, rsp_key):
    ctx["session"].update({"logged_in": False, "entered": False})
    return {}

@register(5004, "CSProtoOffline")
def cs_offline(ctx, frame, req, rsp_key):
    ctx["session"].update({"logged_in": False, "entered": False})
    return {}

# -*- coding: utf-8 -*-
"""协议 schema + dispatch 表。

数据源：
  out/dump/proto_index.json   1,759 个 message，5,752 个字段（从 metadata 的 [ProtoMember] 提取）
  refs/dmlgzs__LurukaPS/configs/protocol.json  1,053 条 id -> {name, req, rsp}
  out/protocol_ids_clean.tsv   190 条本 build 的模块 id（含公测新增）
"""
import json, os, re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))

def _load_json(p):
    with open(p, encoding="utf-8") as f:
        return json.load(f)

PROTO = _load_json(os.path.join(ROOT, "out", "dump", "proto_index.json"))

# [R26] 补齐 proto_index.json 缺失的 WorldObj 嵌套子消息（精确对齐 WorldMap.proto 与 OB1.0 dump.cs）
_EXTRA_PROTOS = {
    "protocal.cs.WorldObj.StateData": {
        "file": "WorldMap.proto",
        "fields": [
            {"tag": 1, "name": "step", "type": "uint32", "repeated": False},
            {"tag": 2, "name": "complete", "type": "bool", "repeated": False},
            {"tag": 3, "name": "children", "type": "StateData", "repeated": True},
            {"tag": 4, "name": "cur_hp", "type": "uint32", "repeated": False},
        ],
    },
    "protocal.cs.WorldObj.BattleGroup": {
        "file": "WorldMap.proto",
        "fields": [
            {"tag": 1, "name": "monsters", "type": "FObjInfo", "repeated": True},
            {"tag": 2, "name": "world_indexes", "type": "uint32", "repeated": True},
            {"tag": 3, "name": "special_index", "type": "uint32", "repeated": False},
            {"tag": 4, "name": "special_type", "type": "uint32", "repeated": False},
            {"tag": 5, "name": "color", "type": "uint32", "repeated": False},
            {"tag": 6, "name": "colorful", "type": "uint32", "repeated": False},
        ],
    },
    "protocal.cs.WorldObj.RandomBattleGroup.GroupWithType": {
        "file": "WorldMap.proto",
        "fields": [
            {"tag": 1, "name": "type", "type": "uint32", "repeated": False},
            {"tag": 2, "name": "group_id", "type": "uint32", "repeated": False},
        ],
    },
    "protocal.cs.WorldObj.RandomBattleGroup": {
        "file": "WorldMap.proto",
        "fields": [
            {"tag": 1, "name": "random_groups", "type": "GroupWithType", "repeated": True},
            {"tag": 2, "name": "record_group_id", "type": "uint32", "repeated": False},
            {"tag": 3, "name": "monsters", "type": "FObjInfo", "repeated": True},
            {"tag": 4, "name": "world_indexes", "type": "uint32", "repeated": True},
            {"tag": 5, "name": "special_index", "type": "uint32", "repeated": False},
            {"tag": 6, "name": "special_type", "type": "uint32", "repeated": False},
            {"tag": 7, "name": "color", "type": "uint32", "repeated": False},
            {"tag": 8, "name": "colorful", "type": "uint32", "repeated": False},
        ],
    },
    "protocal.cs.WorldObj.ExpandData": {
        "file": "WorldMap.proto",
        "fields": [
            {"tag": 1, "name": "battle_group", "type": "BattleGroup", "repeated": False},
            {"tag": 2, "name": "state_data", "type": "StateData", "repeated": False},
            {"tag": 3, "name": "random_battle_group", "type": "RandomBattleGroup", "repeated": False},
        ],
    },
    "protocal.cs.WorldSyncCommonValue.Value": {
        "file": "Battle.proto",
        "fields": [
            {"tag": 1, "name": "intValue", "type": "sint32", "repeated": False},
            {"tag": 2, "name": "floatValue", "type": "float", "repeated": False},
            {"tag": 3, "name": "boolValue", "type": "bool", "repeated": False},
        ],
    },
}
for _ek, _ev in _EXTRA_PROTOS.items():
    if _ek not in PROTO:
        PROTO[_ek] = _ev

# [R28] 修补 proto_index.json 中 OB1.0 邮件系统(5900..5909) 的 UNRESOLVED_* 字段与缺失 tag（严格对齐 Mail.proto）
_PATCH_PROTOS = {
    "protocal.cs.MailboxChange": [
        {"tag": 1, "name": "type", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "mail_id", "type": "uint64", "repeated": False},
        {"tag": 3, "name": "mail", "type": "Protocal.Cs.MailView", "repeated": False},
    ],
    "protocal.cs.MailboxDelta": [
        {"tag": 1, "name": "base_version", "type": "uint64", "repeated": False},
        {"tag": 2, "name": "mailbox_version", "type": "uint64", "repeated": False},
        {"tag": 3, "name": "summary", "type": "Protocal.Cs.MailboxSummary", "repeated": False},
        {"tag": 4, "name": "changes", "type": "Protocal.Cs.MailboxChange", "repeated": True},
        {"tag": 5, "name": "reset_required", "type": "bool", "repeated": False},
    ],
    "protocal.cs.SCListMails": [
        {"tag": 1, "name": "mails", "type": "Protocal.Cs.MailView", "repeated": True},
        {"tag": 2, "name": "cursor", "type": "bytes", "repeated": False},
        {"tag": 3, "name": "has_more", "type": "bool", "repeated": False},
        {"tag": 4, "name": "mailbox_version", "type": "uint64", "repeated": False},
        {"tag": 5, "name": "summary", "type": "Protocal.Cs.MailboxSummary", "repeated": False},
        {"tag": 6, "name": "code", "type": "uint32", "repeated": False},
    ],
    "protocal.cs.CSListMails": [
        {"tag": 1, "name": "list_type", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "cursor", "type": "bytes", "repeated": False},
        {"tag": 3, "name": "limit", "type": "uint32", "repeated": False},
        {"tag": 4, "name": "known_mailbox_version", "type": "uint64", "repeated": False},
    ],
    "protocal.cs.CSMailClaim": [
        {"tag": 1, "name": "selector", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "mails", "type": "Protocal.Cs.MailClaimTarget", "repeated": True},
        {"tag": 3, "name": "request_id", "type": "bytes", "repeated": False},
    ],
    "protocal.cs.MailClaimResult": [
        {"tag": 1, "name": "mail_id", "type": "uint64", "repeated": False},
        {"tag": 2, "name": "claim_id", "type": "bytes", "repeated": False},
        {"tag": 3, "name": "code", "type": "uint32", "repeated": False},
        {"tag": 4, "name": "status", "type": "uint32", "repeated": False},
        {"tag": 5, "name": "rewards", "type": "Protocal.Cs.Rewards", "repeated": False},
        {"tag": 6, "name": "detail", "type": "bytes", "repeated": False},
    ],
    "protocal.cs.SCMailClaim": [
        {"tag": 1, "name": "results", "type": "Protocal.Cs.MailClaimResult", "repeated": True},
        {"tag": 2, "name": "delta", "type": "Protocal.Cs.MailboxDelta", "repeated": False},
        {"tag": 3, "name": "code", "type": "uint32", "repeated": False},
    ],
    "protocal.cs.CSMailDelete": [
        {"tag": 1, "name": "selector", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "mail_ids", "type": "uint64", "repeated": True},
        {"tag": 3, "name": "request_id", "type": "bytes", "repeated": False},
    ],
    "protocal.cs.SCMailDelete": [
        {"tag": 1, "name": "results", "type": "Protocal.Cs.MailOperationResult", "repeated": True},
        {"tag": 2, "name": "delta", "type": "Protocal.Cs.MailboxDelta", "repeated": False},
        {"tag": 3, "name": "code", "type": "uint32", "repeated": False},
        {"tag": 4, "name": "has_more", "type": "bool", "repeated": False},
    ],
    "protocal.cs.SCMailRead": [
        {"tag": 1, "name": "result", "type": "Protocal.Cs.MailOperationResult", "repeated": False},
        {"tag": 2, "name": "delta", "type": "Protocal.Cs.MailboxDelta", "repeated": False},
        {"tag": 3, "name": "code", "type": "uint32", "repeated": False},
    ],
    "protocal.cs.SCMailFavorite": [
        {"tag": 1, "name": "result", "type": "Protocal.Cs.MailOperationResult", "repeated": False},
        {"tag": 2, "name": "delta", "type": "Protocal.Cs.MailboxDelta", "repeated": False},
        {"tag": 3, "name": "code", "type": "uint32", "repeated": False},
    ],
    "protocal.cs.SCStartMailClaimAll": [
        {"tag": 1, "name": "request_seq", "type": "uint64", "repeated": False},
        {"tag": 2, "name": "operation_id", "type": "string", "repeated": False},
        {"tag": 3, "name": "state", "type": "uint32", "repeated": False},
        {"tag": 4, "name": "code", "type": "uint32", "repeated": False},
    ],
    "protocal.cs.SCMailClaimAllUpdate": [
        {"tag": 1, "name": "operation_id", "type": "string", "repeated": False},
        {"tag": 2, "name": "update_seq", "type": "uint64", "repeated": False},
        {"tag": 3, "name": "state", "type": "uint32", "repeated": False},
        {"tag": 4, "name": "results", "type": "Protocal.Cs.MailClaimResult", "repeated": True},
        {"tag": 5, "name": "skipped_results", "type": "Protocal.Cs.MailOperationResult", "repeated": True},
        {"tag": 6, "name": "delta", "type": "Protocal.Cs.MailboxDelta", "repeated": False},
        {"tag": 7, "name": "summary_code", "type": "uint32", "repeated": False},
        {"tag": 8, "name": "has_pending", "type": "bool", "repeated": False},
    ],
    "protocal.cs.MailOperationResult": [
        {"tag": 1, "name": "mail_id", "type": "uint64", "repeated": False},
        {"tag": 2, "name": "code", "type": "uint32", "repeated": False},
        {"tag": 3, "name": "detail", "type": "bytes", "repeated": False},
    ],
    "protocal.cs.SCGetMailboxSummary": [
        {"tag": 1, "name": "summary", "type": "Protocal.Cs.MailboxSummary", "repeated": False},
        {"tag": 2, "name": "code", "type": "uint32", "repeated": False},
    ],
    # [R29] EscBg.proto / BattlePass.proto / Activity.proto / CommonMsg.proto 缺漏枚举 tag 补齐
    "protocal.cs.CSSaveEscBackground": [
        {"tag": 1, "name": "tab_type", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "play_type", "type": "uint32", "repeated": False},
        {"tag": 3, "name": "slots", "type": "Protocal.Cs.EscBackgroundSlotInfo", "repeated": True},
    ],
    "protocal.cs.EscBackgrounInfo": [
        {"tag": 1, "name": "tab_type", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "play_type", "type": "uint32", "repeated": False},
        {"tag": 3, "name": "slots", "type": "Protocal.Cs.EscBackgroundSlotInfo", "repeated": True},
    ],
    "protocal.cs.BattlePassTaskInfo": [
        {"tag": 1, "name": "task_id", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "curr_count", "type": "uint32", "repeated": False},
        {"tag": 3, "name": "state", "type": "uint32", "repeated": False},
        {"tag": 4, "name": "end_time", "type": "uint64", "repeated": False},
    ],
    "protocal.cs.ActivityReward": [
        {"tag": 1, "name": "id", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "val", "type": "uint32", "repeated": False},
        {"tag": 3, "name": "state", "type": "uint32", "repeated": False},
        {"tag": 4, "name": "flag", "type": "uint32", "repeated": False},
    ],
    "protocal.cs.CSMonthlyCardReward": [],
    # [R31] 载具同步包 SCVehicleDataSync (6592) 缺失的 repeated VehicleInfo 修复（原 UNRESOLVED_40116）
    "protocal.cs.SCVehicleDataSync": [
        {"tag": 1, "name": "owned_vehicles", "type": "Protocal.Cs.VehicleInfo", "repeated": True},
        {"tag": 2, "name": "vehicle_roulette", "type": "uint64", "repeated": True},
    ],
    # [R32] 称号列表(10300)与时装染色预设(9815)的 UNRESOLVED_* 字段修补
    "protocal.cs.TitleList": [
        {"tag": 1, "name": "infos", "type": "Protocal.Cs.TitleInfo", "repeated": True},
    ],
    "protocal.cs.PresetClothesInfo": [
        {"tag": 1, "name": "info_list", "type": "Protocal.Cs.ClothesInfo", "repeated": True},
    ],
    # [R33] F3 委托与副本协议缺失枚举 tag 与 InitMapMember 类型修补（对齐 Campaign.proto / WorldMap.proto）
    "protocal.cs.CampaignSceneData": [
        {"tag": 1, "name": "scene_id", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "scene_status", "type": "uint32", "repeated": False},
        {"tag": 3, "name": "win_values", "type": "uint32", "repeated": True},
        {"tag": 4, "name": "cur_step", "type": "uint32", "repeated": False},
        {"tag": 5, "name": "objs", "type": "WorldObj", "repeated": True},
    ],
    "protocal.cs.MultiCampaignInfo": [
        {"tag": 1, "name": "dungeon_id", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "status", "type": "uint32", "repeated": False},
        {"tag": 3, "name": "start_time", "type": "uint64", "repeated": False},
        {"tag": 4, "name": "end_time", "type": "uint64", "repeated": False},
        {"tag": 6, "name": "star", "type": "uint32", "repeated": False},
        {"tag": 7, "name": "score", "type": "uint32", "repeated": False},
        {"tag": 8, "name": "dungeon_scene_id", "type": "uint32", "repeated": False},
        {"tag": 9, "name": "enable_end_time", "type": "uint32", "repeated": False},
        {"tag": 10, "name": "map_id", "type": "uint32", "repeated": False},
        {"tag": 11, "name": "line_id", "type": "uint32", "repeated": False},
        {"tag": 12, "name": "timeline_time", "type": "uint64", "repeated": False},
        {"tag": 13, "name": "dungeon_player_num", "type": "uint32", "repeated": False},
        {"tag": 14, "name": "stage_id", "type": "uint32", "repeated": False},
        {"tag": 15, "name": "clearance_time", "type": "uint64", "repeated": False},
        {"tag": 16, "name": "reward_claimed_num", "type": "uint32", "repeated": False},
    ],
    "protocal.cs.MultiCampaignBaseInfo": [
        {"tag": 1, "name": "player_list", "type": "protocal.scene.InitMapMember", "repeated": True},
        {"tag": 2, "name": "team_option_list", "type": ".cs.MultiCampaignPlayerTeamOption", "repeated": True},
        {"tag": 3, "name": "player_attr_list", "type": ".cs.TeamMemberAttr", "repeated": True},
        {"tag": 4, "name": "dungeon_id", "type": "uint32", "repeated": False},
        {"tag": 5, "name": "dungeon_scene_id", "type": "uint32", "repeated": False},
        {"tag": 6, "name": "player_status_list", "type": ".cs.MultiCampaignPlayerStatus", "repeated": True},
    ],
    "protocal.cs.MultiCampaignPlayerStatus": [
        {"tag": 1, "name": "player_id", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "status", "type": "uint32", "repeated": False},
    ],
    "protocal.cs.ObjAppearData": [
        {"tag": 1, "name": "obj_id", "type": "uint32", "repeated": False},
        {"tag": 2, "name": "obj_type", "type": "uint32", "repeated": False},
        {"tag": 3, "name": "obj_data", "type": "ObjAppearIndexData", "repeated": True},
    ],
}
for _pk, _pf in _PATCH_PROTOS.items():
    PROTO[_pk] = {"file": "R29Patch.proto", "fields": _pf}

# 后缀索引：protocal.cs.CSPing -> CSPing
BY_SHORT = {}
for k in PROTO:
    BY_SHORT.setdefault(k.rsplit(".", 1)[-1], []).append(k)

def resolve(type_name):
    """把 'cs.CSPing' / 'CSPing' / 'Protocal.Cs.CSPing' 解析成 PROTO 里的完整 key"""
    if not type_name:
        return None
    if type_name in PROTO:
        return type_name
    short = type_name.rsplit(".", 1)[-1]
    cands = BY_SHORT.get(short) or []
    if len(cands) == 1:
        return cands[0]
    # 多个同名：优先 protocal.cs 包
    for c in cands:
        if c.startswith("protocal.cs."):
            return c
    return cands[0] if cands else None

DISPATCH = {}      # id -> {"name","req","rsp","req_key","rsp_key","src"}
for _p_cand in (
    os.path.join(ROOT, "refs", "LurukaPS-main", "configs", "protocol.json"),
    os.path.join(ROOT, "refs", "dmlgzs__LurukaPS", "configs", "protocol.json"),
):
    if os.path.exists(_p_cand):
        raw = _load_json(_p_cand)
        items = raw.values() if isinstance(raw, dict) else raw
        for e in items:
            if not e or "id" not in e:
                continue
            i = int(e["id"])
            if i in DISPATCH:
                continue
            DISPATCH[i] = {
                "id": i, "name": e.get("name", ""),
                "req": e.get("req", ""), "rsp": e.get("rsp", ""),
                "req_key": resolve(e.get("req", "")), "rsp_key": resolve(e.get("rsp", "")),
                "src": "cbt3",
            }

_ot = os.path.join(ROOT, "out", "protocol_ids_clean.tsv")
if os.path.exists(_ot):
    for line in open(_ot, encoding="utf-8").read().splitlines()[1:]:
        f = line.split("\t")
        if len(f) < 2 or not f[0].strip():
            continue
        try:
            i = int(f[0])
        except ValueError:
            continue
        if i in DISPATCH:
            continue
        DISPATCH[i] = {"id": i, "name": f[1], "req": "", "rsp": "",
                       "req_key": resolve(f[1].replace("ScProto", "CSProto").replace("CsProto", "CSProto")),
                       "rsp_key": resolve(f[1]), "src": "1.0.0.30"}

def stats():
    tot = len(DISPATCH)
    res = sum(1 for v in DISPATCH.values() if v["req_key"] or v["rsp_key"])
    both = sum(1 for v in DISPATCH.values() if v["req_key"] and v["rsp_key"])
    return {"dispatch": tot, "resolved": res, "both": both, "messages": len(PROTO)}

if __name__ == "__main__":
    s = stats()
    print("schema:", s)
    for i in list(DISPATCH)[:5]:
        d = DISPATCH[i]
        print(" ", d["id"], d["name"], "|", d["req_key"], "->", d["rsp_key"])

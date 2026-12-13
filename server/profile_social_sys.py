# -*- coding: utf-8 -*-
"""[R32] 玩家个人资料、自定义立牌、自定义主角（捏脸/换装/预设）、拍照模板与场景展示、称号与聊天个性化模块。

覆盖协议（严格对齐 refs/LurukaPS-main 与 OB1.0 真表）：
  1) 个人资料         : 6135 ChangeName / 6136 ChangeSign / 6140 ChangeBirthday / 6158 SetHomeName
                        5100 PlayerInfo / 6139 GetComplexInfo / 6146 SetNewerFlag
  2) 自定义立牌与名片 : 5104 StandPlatesBagInfo / 5105 PlayerCardDressInfo
                        6141 ChangeStandPlates / 6142 SetStandPlatesRole
                        6137 ChangeShowHero / 6138 ChangeShowPet
                        10300 TitleGetList / 10301 TitleChange
  3) 自定义主角       : 9790 ClothesInfoSync（全解锁）/ 9805 PinchFaceDataUp（捏脸/性别）
                        5023 PlayerClothesInfoChange（换装）/ 5021 PlayerApparelInfoChange（配饰）
                        9813/9814 PresetWardrobe（捏脸预设）/ 9815/9816 PresetClothesInfo（染色预设）
  4) 拍照与场景展示   : 9810 PhotoGraphTempletSync / 9808 ChangePhotoGraphTempletInfo
                        9809 ChangePhotoGraphTempletName / 9807 DeletePhotoGraphTemplet
                        6143 ChangeSceneShowcase / 6144 ChangeShowcaseType / 6145 ChangeShowcaseId
                        11212/11213 SetPerformAction / 11214/11215 StopPerformAction
  5) 聊天轻社交装扮   : 9942 ChatEmojiSync / 9941 CollectChatEmojiChange
                        9949/9950 ChatBubble / 9951/9952 ChatBackground
"""
import copy
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import content
import pbcodec

_CARD_DRESS = None
_CARD_DEFAULTS = None
_TITLES = None
_TITLE_DEFAULTS = None
_CLOTHES_ALL = None
_EMOJIS = None
_CHAT_BUBBLES = None
_CHAT_BGS = None

_SLOT_TYPE_BY_FIELD = {
    'backboard': 202,
    'baseboard': 201,
    'pet_accessory': 204,
    'role': 203,
    'profile': 101,
    'profile_frame': 102,
}


def _ensure_tables():
    global _CARD_DRESS, _CARD_DEFAULTS, _TITLES, _TITLE_DEFAULTS
    global _CLOTHES_ALL, _EMOJIS, _CHAT_BUBBLES, _CHAT_BGS
    if _CARD_DRESS is not None:
        return
    _CARD_DRESS = {
        int(r['id']): r for r in content.table('playercard_dress')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _CARD_DEFAULTS = {}
    for field, tp in _SLOT_TYPE_BY_FIELD.items():
        drow = next((r for r in _CARD_DRESS.values()
                     if int(r.get('type') or 0) == tp and int(r.get('defaultComponent') or 0) == 1), None)
        if drow is None:
            drow = next((r for r in _CARD_DRESS.values() if int(r.get('type') or 0) == tp), None)
        if drow is not None:
            _CARD_DEFAULTS[field] = int(drow['id'])

    _TITLES = {
        int(r['id']): r for r in content.table('player_title')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _TITLE_DEFAULTS = [0, 0]
    for g in content.table('game'):
        if isinstance(g, dict) and g.get('title') == 'PLAYERTITLE_DEFAULT':
            ids = [int(x) for x in str(g.get('value') or '').split('|') if x.strip().isdigit()]
            for tid in ids:
                trow = _TITLES.get(tid)
                if trow:
                    tp = int(trow.get('type') or 1)
                    if tp in (1, 2):
                        _TITLE_DEFAULTS[tp - 1] = tid
            break

    _CLOTHES_ALL = {
        int(r['id']): r for r in content.table('clothing_item')
        if isinstance(r, dict) and r.get('id') is not None and int(r.get('id') or 0) > 0
    }
    _EMOJIS = {
        int(r['id']): r for r in content.table('chat_emoji')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _CHAT_BUBBLES = sorted({
        int(r['id']) for r in content.table('chat_bubble')
        if isinstance(r, dict) and r.get('id') is not None and int(r.get('id') or 0) > 0
    })
    _CHAT_BGS = sorted({
        int(r['id']) for r in content.table('chat_bg')
        if isinstance(r, dict) and r.get('id') is not None and int(r.get('id') or 0) > 0
    })


def _as_bytes(v, default=b''):
    if isinstance(v, bytes):
        return v
    if isinstance(v, str):
        return v.encode('utf-8')
    return default


def _as_str(v, default=''):
    if isinstance(v, bytes):
        return v.decode('utf-8', errors='replace')
    if isinstance(v, str):
        return v
    return default


def _days_in_month(month):
    # 按 2024 闰年校验（允许 2 月 29 日），与 LurukaPS handlers/core.js:110 一致
    return (0, 31, 29, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)[month]


# ===== 0. 档案状态初始化与 basic_info 叠加 =====

def ensure_profile(ws):
    """确保 ws['profile'] 含完整默认字段（立牌/称号/资料/捏脸/时装/拍照模板/场景展示/聊天）。"""
    _ensure_tables()
    prof = ws.get('profile')
    if not isinstance(prof, dict):
        prof = {}
        ws['profile'] = prof

    if not prof.get('name'):
        prof['name'] = 'Tester'
    if 'sign' not in prof:
        prof['sign'] = ''
    if not isinstance(prof.get('birthday'), dict):
        prof['birthday'] = {}
    prof.setdefault('last_change_name_time', 0)
    if prof.get('sex') not in (1, 2):
        prof['sex'] = 2
    prof.setdefault('preffix_title', _TITLE_DEFAULTS[0])
    prof.setdefault('suffix_title', _TITLE_DEFAULTS[1])

    # 立牌与头像默认值
    sp = prof.get('stand_plates')
    if not isinstance(sp, dict):
        sp = {}
        prof['stand_plates'] = sp
    for field, default_id in _CARD_DEFAULTS.items():
        if field == 'role':
            if not isinstance(sp.get('role'), dict) or not int(sp['role'].get('config') or 0):
                sp['role'] = {'config': default_id, 'url': ''}
            else:
                sp['role'].setdefault('url', '')
        else:
            if not int(sp.get(field) or 0):
                sp[field] = default_id

    # 自定义角色立牌图 URL 映射：{str(config_id): url_str}
    if not isinstance(prof.get('stand_role_urls'), dict):
        prof['stand_role_urls'] = {}
    if not isinstance(prof.get('show_heroes'), list):
        prof['show_heroes'] = []
    if not isinstance(prof.get('show_pets'), list):
        prof['show_pets'] = []
    if not isinstance(prof.get('wardrobe_presets'), list):
        prof['wardrobe_presets'] = []
    if not isinstance(prof.get('clothes_presets'), list):
        prof['clothes_presets'] = []
    if not isinstance(prof.get('photo_templates'), dict):
        prof['photo_templates'] = {}
    if not isinstance(prof.get('scene_showcase'), list):
        prof['scene_showcase'] = []
    prof.setdefault('show_case', 0)
    prof.setdefault('show_case_id', 1)
    if not isinstance(prof.get('collect_emojis'), list):
        prof['collect_emojis'] = []
    prof.setdefault('use_bubble', _CHAT_BUBBLES[0] if _CHAT_BUBBLES else 0)
    prof.setdefault('use_chat_bg', _CHAT_BGS[0] if _CHAT_BGS else 0)
    prof.setdefault('home_name', 'Home')
    return prof


def _normalize_stand_plates_wire(ws, prof, heroes=None, pets=None):
    sp = dict(prof.get('stand_plates') or {})
    role = sp.get('role')
    if isinstance(role, dict):
        role = {'config': int(role.get('config') or _CARD_DEFAULTS.get('role', 20305)),
                'url': _as_str(role.get('url') or '')}
    else:
        role = {'config': int(_CARD_DEFAULTS.get('role', 20305)), 'url': ''}
    h_cnt = len(heroes) if heroes is not None else len(ws.get('heroes') or [])
    p_cnt = len(pets) if pets is not None else len(ws.get('pets') or [])
    ach_pts = len((ws.get('achievements') or {}).get('claimed') or []) * 5
    return {
        'backboard': int(sp.get('backboard') or _CARD_DEFAULTS.get('backboard', 20201)),
        'baseboard': int(sp.get('baseboard') or _CARD_DEFAULTS.get('baseboard', 20101)),
        'pet_accessory': int(sp.get('pet_accessory') or _CARD_DEFAULTS.get('pet_accessory', 20401)),
        'role': role,
        'achievement_point': ach_pts,
        'hero_count': h_cnt,
        'pet_count': p_cnt,
        'profile': int(sp.get('profile') or _CARD_DEFAULTS.get('profile', 10101)),
        'profile_frame': int(sp.get('profile_frame') or _CARD_DEFAULTS.get('profile_frame', 10201)),
    }


def apply_profile_to_basic_info(ws, bi, heroes=None, pets=None):
    """将持久化玩家资料、立牌、捏脸、时装、称号、场景展示完整叠加到 PlayerBasicInfo。"""
    if not isinstance(bi, dict):
        return bi
    prof = ensure_profile(ws)
    bi['name'] = _as_bytes(prof.get('name'), b'Tester')
    bi['sign'] = _as_bytes(prof.get('sign'), b'')
    bi['sex'] = int(prof.get('sex') or bi.get('sex') or 2)
    bi['last_change_name_time'] = int(prof.get('last_change_name_time') or 0)
    bday = prof.get('birthday') or {}
    if int(bday.get('month') or 0) > 0 and int(bday.get('day') or 0) > 0:
        bi['birthday'] = {'month': int(bday['month']), 'day': int(bday['day'])}
    else:
        bi['birthday'] = {}
    if int(prof.get('preffix_title') or 0) > 0:
        bi['preffix_title'] = int(prof['preffix_title'])
    if int(prof.get('suffix_title') or 0) > 0:
        bi['suffix_title'] = int(prof['suffix_title'])
    bi['stand_plates'] = _normalize_stand_plates_wire(ws, prof, heroes=heroes, pets=pets)
    if isinstance(prof.get('wardrobe'), dict) and prof['wardrobe']:
        bi['wardrobe'] = copy.deepcopy(prof['wardrobe'])
        bi['last_sex_wardrobe'] = copy.deepcopy(prof['wardrobe'])
    if isinstance(prof.get('clothes_info'), dict) and prof['clothes_info']:
        bi['clothes_info'] = copy.deepcopy(prof['clothes_info'])
    if isinstance(prof.get('apparel_info'), dict) and prof['apparel_info']:
        bi['apparel_info'] = copy.deepcopy(prof['apparel_info'])
    info = dict(bi.get('info') or {})
    if prof.get('show_heroes'):
        info['hero'] = copy.deepcopy(prof['show_heroes'])
    if prof.get('show_pets'):
        info['pet'] = copy.deepcopy(prof['show_pets'])
    bi['info'] = info
    bi['show_case'] = int(prof.get('show_case') or 0)
    bi['show_case_id'] = int(prof.get('show_case_id') or 1)
    bi['scene_showcase'] = copy.deepcopy(prof.get('scene_showcase') or [])
    return bi


# ===== 1. 登录同步包构造器（5104 / 5105 / 9790 / 9810 / 9813 / 9815 / 9942 / 9949 / 9951）=====

def stand_plates_bag_payload(ws):
    """5104 CSProtoStandPlatesBagInfo：全量下发 131 件名片/头像/头像框/立牌装扮（保留自定义立牌 URL）。"""
    _ensure_tables()
    prof = ensure_profile(ws)
    urls = prof.get('stand_role_urls') or {}
    bags = []
    for cid in sorted(_CARD_DRESS.keys()):
        bags.append({
            'config': cid,
            'url': _as_str(urls.get(str(cid)) or ''),
            'num': 1,
        })
    return {'bags': bags}


def card_dress_list_payload(ws):
    """5105 CSProtoPlayerCardDressInfo：已解锁名片装扮 ID 列表。"""
    _ensure_tables()
    return {'id': sorted(_CARD_DRESS.keys())}


def all_clothes_unlock_payload(ws):
    """9790 SCProtoClothesInfoSync：私服全解锁全部 clothing_item + 默认部件 + 商城购买时装。"""
    _ensure_tables()
    ids = set(_CLOTHES_ALL.keys())
    for p in content.default_clothes_parts():
        if int(p.get('id') or 0) > 0:
            ids.add(int(p['id']))
    for x in ((ws.get('unlocked_cosmetics') or {}).get('34') or []):
        if int(x or 0) > 0:
            ids.add(int(x))
    return {'unlock_clothes': sorted(ids)}


def preset_wardrobe_sync_payload(ws):
    """9813 SCProtoPresetWardrobeSync：已保存的捏脸预设。"""
    prof = ensure_profile(ws)
    return {'info_list': copy.deepcopy(prof.get('wardrobe_presets') or [])}


def preset_clothes_sync_payload(ws):
    """9815 SCProtoPresetClothesInfoSync：已保存的时装染色预设。"""
    prof = ensure_profile(ws)
    return {'info_list': copy.deepcopy(prof.get('clothes_presets') or [])}


def photo_template_sync_payload(ws):
    """9810 CSProtoPhotoGraphTempletSync：全部已保存拍照模板（含滤镜/景深/镜头/贴纸参数）。"""
    prof = ensure_profile(ws)
    tpls = prof.get('photo_templates') or {}
    infos = []
    for k in sorted(tpls.keys(), key=lambda x: int(x) if str(x).isdigit() else 0):
        row = tpls[k]
        if isinstance(row, dict) and int(row.get('id') or 0) > 0:
            infos.append({
                'id': int(row['id']),
                'name': _as_str(row.get('name') or ''),
                'url': _as_bytes(row.get('url'), b''),
                'arg': _as_str(row.get('arg') or ''),
            })
    return {'infos': infos, 'dels': []}


def title_list_payload(ws):
    """10300 CSProtoTitleGetList：全量解锁全部 22 个前缀/后缀称号（省略 deadtime 防止客户端 +1 误判限时）。"""
    _ensure_tables()
    return {
        'infos': [
            {'id': cid, 'type': int(_TITLES[cid].get('type') or 1)}
            for cid in sorted(_TITLES.keys())
        ]
    }


def chat_emoji_sync_payload(ws):
    """9942 CSProtoChatEmojiSync：全量解锁 28 个聊天表情包 + 收藏列表。"""
    _ensure_tables()
    prof = ensure_profile(ws)
    collects = [int(x) for x in (prof.get('collect_emojis') or []) if int(x) in _EMOJIS]
    return {
        'bags': [{'id': eid} for eid in sorted(_EMOJIS.keys())],
        'collects': collects,
        'collect_dels': [],
        'lately_collects': collects[-8:],
    }


def chat_bubble_sync_payload(ws):
    """9949 SCProtoChatBubbleSync：全量解锁聊天气泡。"""
    _ensure_tables()
    prof = ensure_profile(ws)
    use_b = int(prof.get('use_bubble') or 0)
    if use_b not in _CHAT_BUBBLES and _CHAT_BUBBLES:
        use_b = _CHAT_BUBBLES[0]
    return {'use_bubble': use_b, 'unlock_bubble': list(_CHAT_BUBBLES)}


def chat_background_sync_payload(ws):
    """9951 SCProtoChatBackgroundSync：全量解锁聊天背景。"""
    _ensure_tables()
    prof = ensure_profile(ws)
    use_bg = int(prof.get('use_chat_bg') or 0)
    if use_bg not in _CHAT_BGS and _CHAT_BGS:
        use_bg = _CHAT_BGS[0]
    return {'use_background': use_bg, 'unlock_background': list(_CHAT_BGS)}


def login_sync_packets(ws):
    """进图登录批次推送包清单（5104/5105/9810/9942/9949/9951）。"""
    return [
        (5104, pbcodec.encode('protocal.cs.AllStandPlatesBagInfo', stand_plates_bag_payload(ws))),
        (5105, pbcodec.encode('protocal.cs.CardDressListInfo', card_dress_list_payload(ws))),
        (9810, pbcodec.encode('protocal.cs.AllPhotoGraphTempletInfo', photo_template_sync_payload(ws))),
        (9942, pbcodec.encode('protocal.cs.AllChatEmojiInfo', chat_emoji_sync_payload(ws))),
        (9949, pbcodec.encode('protocal.cs.SCChatBubbleInfo', chat_bubble_sync_payload(ws))),
        (9951, pbcodec.encode('protocal.cs.SCChatBackgroundInfo', chat_background_sync_payload(ws))),
    ]


# ===== 2. 个人资料处理器（改名 6135 / 改签名 6136 / 设生日 6140 / 家园名 6158 / 称号 10301）=====

def handle_change_name(ws, req, now=None):
    prof = ensure_profile(ws)
    now = int(now or time.time())
    name_s = _as_str(req.get('name')).strip()
    if not name_s or len(name_s) > 32:
        return {'ok': False}
    prof['name'] = name_s
    prof['last_change_name_time'] = now
    return {'ok': True}


def handle_change_sign(ws, req):
    prof = ensure_profile(ws)
    sign_s = _as_str(req.get('sign'))
    if len(sign_s) > 120:
        sign_s = sign_s[:120]
    prof['sign'] = sign_s
    return {'ok': True}


def handle_change_birthday(ws, req):
    prof = ensure_profile(ws)
    m = int(req.get('month') or 0)
    d = int(req.get('day') or 0)
    if not (1 <= m <= 12 and 1 <= d <= _days_in_month(m)):
        return {'ok': False}
    prof['birthday'] = {'month': m, 'day': d}
    return {'ok': True}


def handle_set_home_name(ws, req):
    prof = ensure_profile(ws)
    name_s = _as_str(req.get('name')).strip()
    if not name_s or len(name_s) > 32:
        return {'ok': False}
    prof['home_name'] = name_s
    return {'ok': True}


def handle_title_change(ws, req):
    _ensure_tables()
    prof = ensure_profile(ws)
    tp = int(req.get('type') or 0)
    tid = int(req.get('id') or 0)
    if tp not in (1, 2):
        return {'ok': False}
    if tid > 0:
        row = _TITLES.get(tid)
        if not row or int(row.get('type') or 0) != tp:
            return {'ok': False}
    field = 'preffix_title' if tp == 1 else 'suffix_title'
    prof[field] = tid
    return {'ok': True}


# ===== 3. 自定义立牌 / 展示角色与奇波（6141 / 6142 / 6137 / 6138）=====

def handle_change_stand_plates(ws, req):
    """6141 CSProtoChangeStandPlates：按请求增量修改立牌背板/底座/角色/奇波饰品/头像/头像框。"""
    _ensure_tables()
    prof = ensure_profile(ws)
    sp = prof.setdefault('stand_plates', {})
    urls = prof.setdefault('stand_role_urls', {})
    changed = False
    for field, tp in _SLOT_TYPE_BY_FIELD.items():
        if field not in req:
            continue
        if field == 'role':
            role_obj = req.get('role')
            if not isinstance(role_obj, dict):
                continue
            cid = int(role_obj.get('config') or 0)
            row = _CARD_DRESS.get(cid)
            if not row or int(row.get('type') or 0) != tp:
                continue
            url = _as_str(role_obj.get('url') or urls.get(str(cid)) or '')
            sp['role'] = {'config': cid, 'url': url}
            if url:
                urls[str(cid)] = url
            changed = True
        else:
            cid = int(req.get(field) or 0)
            row = _CARD_DRESS.get(cid)
            if not row or int(row.get('type') or 0) != tp:
                continue
            sp[field] = cid
            changed = True
    return {'ok': changed}


def handle_set_stand_plates_role(ws, req):
    """6142 CSProtoSetStandPlatesRole：保存自定义立牌截图 URL，并同步 5104 与立牌显示。"""
    _ensure_tables()
    prof = ensure_profile(ws)
    cid = int(req.get('config') or 0)
    url = _as_str(req.get('url') or '')
    row = _CARD_DRESS.get(cid)
    if not row or int(row.get('type') or 0) != 203 or len(url) > 512:
        return {'ok': False, 'push_5104': None}
    urls = prof.setdefault('stand_role_urls', {})
    urls[str(cid)] = url
    sp = prof.setdefault('stand_plates', {})
    if isinstance(sp.get('role'), dict) and int(sp['role'].get('config') or 0) == cid:
        sp['role'] = {'config': cid, 'url': url}
    pb5104 = pbcodec.encode('protocal.cs.AllStandPlatesBagInfo', stand_plates_bag_payload(ws))
    return {'ok': True, 'push_5104': pb5104}


def handle_change_show_hero(ws, heroes, req):
    """6137 CSProtoChangeShowHero：设置 1..3 号名片展示角色。"""
    prof = ensure_profile(ws)
    sel = req.get('hero') or []
    by_guid = {int(h.get('guid') or 0): h for h in (heroes or []) if isinstance(h, dict)}
    shown = []
    seen_pos = set()
    for ent in sel[:3]:
        if not isinstance(ent, dict):
            continue
        hg = int(ent.get('hero_id') or 0)
        pos = int(ent.get('pos') or 0)
        h = by_guid.get(hg)
        if not h or not (1 <= pos <= 3) or pos in seen_pos:
            continue
        seen_pos.add(pos)
        shown.append({
            'id': hg,
            'config': int(h.get('conf_id') or 0),
            'lv': int(h.get('hero_lv') or 1),
            'pos': pos,
            'star': int(h.get('hero_star') or 0),
            'skin': int(h.get('hero_skin') or h.get('conf_id') or 0),
        })
    shown.sort(key=lambda x: x['pos'])
    prof['show_heroes'] = shown
    return {'ok': True}


def handle_change_show_pet(ws, pets, req):
    """6138 CSProtoChangeShowPet：设置 1..4 号名片展示奇波。"""
    prof = ensure_profile(ws)
    sel = req.get('pet') or []
    by_guid = {int(p.get('guid') or 0): p for p in (pets or []) if isinstance(p, dict)}
    shown = []
    seen_pos = set()
    for ent in sel[:4]:
        if not isinstance(ent, dict):
            continue
        pg = int(ent.get('pet_guid') or 0)
        pos = int(ent.get('pos') or 0)
        p = by_guid.get(pg)
        if not p or not (1 <= pos <= 4) or pos in seen_pos:
            continue
        seen_pos.add(pos)
        shown.append({
            'guid': pg,
            'id': int(p.get('config_id') or 0),
            'rank': int(p.get('rank') or 0),
            'lv': int(p.get('lv') or 1),
            'special': int(p.get('special') or 0),
            'color': int(p.get('color') or 0),
            'grade': int(p.get('grade') or 0),
            'pos': pos,
            'colorful': int(p.get('colorful') or 0),
        })
    shown.sort(key=lambda x: x['pos'])
    prof['show_pets'] = shown
    return {'ok': True}


# ===== 4. 自定义主角：捏脸 / 换装 / 挂饰 / 捏脸预设 / 时装染色预设 =====

def _merge_wardrobe(prev, upd):
    """严格对齐 LurukaPS appearance-wardrobe.js mergeWardrobeInfo：按部位增量合并捏脸数据。"""
    res = copy.deepcopy(prev) if isinstance(prev, dict) else {}
    for k, v in (upd or {}).items():
        if k not in ('parts', 'avatars'):
            res[k] = copy.deepcopy(v)
    res['present'] = int((upd or {}).get('present') or 0)
    for scalar in ('sex', 'height', 'complexion'):
        if not int((upd or {}).get(scalar) or 0) and scalar in (prev or {}):
            res[scalar] = prev[scalar]
    if res.get('sex') not in (1, 2):
        res['sex'] = int((prev or {}).get('sex') or 2)

    parts_map = {int(p.get('type') or 0): copy.deepcopy(p) for p in (res.get('parts') or [])
                 if isinstance(p, dict) and int(p.get('type') or 0) > 0}
    for part in ((upd or {}).get('parts') or []):
        if not isinstance(part, dict):
            continue
        pt = int(part.get('type') or 0)
        if pt <= 0:
            continue
        old = parts_map.get(pt) or {}
        nxt = copy.deepcopy(old)
        nxt.update(copy.deepcopy(part))
        if not int(part.get('id') or 0) and old.get('id') is not None:
            nxt['id'] = old['id']
        if not (part.get('colors') or []) and old.get('colors'):
            nxt['colors'] = copy.deepcopy(old['colors'])
        if 'color_formular_ids' not in part and 'color_formular_ids' in old:
            nxt['color_formular_ids'] = copy.deepcopy(old['color_formular_ids'])
        parts_map[pt] = nxt
    res['parts'] = list(parts_map.values())

    av_map = {str(a.get('avatar_type') or ''): copy.deepcopy(a) for a in ((prev or {}).get('avatars') or [])
              if isinstance(a, dict) and a.get('avatar_type')}
    for av in ((upd or {}).get('avatars') or []):
        if isinstance(av, dict) and av.get('avatar_type'):
            av_map[str(av['avatar_type'])] = {
                'avatar_type': str(av['avatar_type']),
                'avatar_url': _as_str(av.get('avatar_url') or ''),
            }
    res['avatars'] = list(av_map.values())
    return res


def handle_pinch_face(ws, base_wardrobe, req):
    """9805 CSProtoPinchFaceDataUp：保存主角捏脸/性别/肤色/发型修改。"""
    prof = ensure_profile(ws)
    prev = prof.get('wardrobe') or base_wardrobe or {'sex': 2, 'height': 90, 'complexion': 61, 'parts': [], 'avatars': []}
    merged = _merge_wardrobe(prev, req or {})
    prof['wardrobe'] = merged
    prof['sex'] = int(merged.get('sex') or 2)
    return {'ok': True}


def handle_clothes_change(ws, req):
    """5023 CSProtoPlayerClothesInfoChange：保存主角时装穿戴与染色方案。"""
    prof = ensure_profile(ws)
    info = copy.deepcopy(req or {})
    parts = [copy.deepcopy(p) for p in (info.get('parts') or []) if isinstance(p, dict) and int(p.get('type') or 0) > 0]
    # 兜底必选基础槽位，避免 PageCustomClothes 出现空部件
    have_types = {int(p['type']) for p in parts}
    for dpart in content.default_clothes_parts():
        dt = int(dpart.get('type') or 0)
        if dt > 0 and dt not in have_types:
            parts.append({'type': dt, 'id': int(dpart['id'])})
    info['parts'] = parts
    if int(info.get('sex') or 0) not in (1, 2):
        info['sex'] = int(prof.get('sex') or 2)
    prof['clothes_info'] = info
    return {'ok': True}


def handle_apparel_change(ws, req):
    """5021 CSProtoPlayerApparelInfoChange：保存主角配饰/外显。"""
    prof = ensure_profile(ws)
    ids = [int(x) for x in ((req or {}).get('apparel_ids') or []) if int(x or 0) > 0]
    prof['apparel_info'] = {'apparel_ids': ids}
    return {'ok': True}


def handle_preset_wardrobe(ws, req):
    """9814 CSProtoPresetWardrobeReq：保存捏脸预设（每性别 1..3 槽）并回推 9813。"""
    prof = ensure_profile(ws)
    sex = int((req or {}).get('sex') or 0)
    slot = int((req or {}).get('present') or 0)
    if sex not in (1, 2) or not (1 <= slot <= 3):
        return {'ok': False, 'sync_pb': pbcodec.encode('protocal.cs.PresetWardrobeInfo', preset_wardrobe_sync_payload(ws))}
    presets = list(prof.get('wardrobe_presets') or [])
    entry = copy.deepcopy(req)
    idx = next((i for i, x in enumerate(presets) if int(x.get('sex') or 0) == sex and int(x.get('present') or 0) == slot), -1)
    if idx < 0:
        presets.append(entry)
    else:
        presets[idx] = entry
    prof['wardrobe_presets'] = presets
    return {'ok': True, 'sync_pb': pbcodec.encode('protocal.cs.PresetWardrobeInfo', preset_wardrobe_sync_payload(ws))}


def handle_preset_clothes(ws, req):
    """9816 CSProtoPresetClothesInfoReq：保存时装染色预设（每性别每时装 1..3 槽）并回推 9815。"""
    prof = ensure_profile(ws)
    sex = int((req or {}).get('sex') or 0)
    slot = int((req or {}).get('present') or 0)
    cid = int((req or {}).get('clothesid') or 0)
    if sex not in (1, 2) or not (1 <= slot <= 3) or cid <= 0:
        return {'ok': False, 'sync_pb': pbcodec.encode('protocal.cs.PresetClothesInfo', preset_clothes_sync_payload(ws))}
    presets = list(prof.get('clothes_presets') or [])
    entry = copy.deepcopy(req)
    idx = next((i for i, x in enumerate(presets)
                if int(x.get('sex') or 0) == sex and int(x.get('clothesid') or 0) == cid and int(x.get('present') or 0) == slot), -1)
    if idx < 0:
        presets.append(entry)
    else:
        presets[idx] = entry
    prof['clothes_presets'] = presets
    return {'ok': True, 'sync_pb': pbcodec.encode('protocal.cs.PresetClothesInfo', preset_clothes_sync_payload(ws))}


# ===== 5. 拍照模板（9808/9809/9807）与场景展示/自由摆拍（6143/6144/6145）=====

def handle_save_photo_template(ws, req):
    """9808 CSProtoChangePhotoGraphTempletInfo：保存/更新拍照滤镜与镜头模板并推送 9810。"""
    prof = ensure_profile(ws)
    tid = int((req or {}).get('id') or 0)
    if tid <= 0:
        return {'ok': False, 'sync_pb': pbcodec.encode('protocal.cs.AllPhotoGraphTempletInfo', photo_template_sync_payload(ws))}
    name_s = _as_str(req.get('name') or '').strip() or ('模板%d' % tid)
    url_b = _as_bytes(req.get('url'), b'')
    arg_s = _as_str(req.get('arg') or '')
    row = {'id': tid, 'name': name_s, 'url': url_b, 'arg': arg_s}
    tpls = prof.setdefault('photo_templates', {})
    tpls[str(tid)] = row
    sync_pb = pbcodec.encode('protocal.cs.AllPhotoGraphTempletInfo', {'infos': [row], 'dels': []})
    return {'ok': True, 'sync_pb': sync_pb}


def handle_rename_photo_template(ws, req):
    """9809 CSProtoChangePhotoGraphTempletName：重命名拍照模板并推送 9810。"""
    prof = ensure_profile(ws)
    tid = int((req or {}).get('id') or 0)
    tpls = prof.setdefault('photo_templates', {})
    row = tpls.get(str(tid))
    if not isinstance(row, dict):
        return {'ok': False, 'sync_pb': pbcodec.encode('protocal.cs.AllPhotoGraphTempletInfo', photo_template_sync_payload(ws))}
    name_s = _as_str(req.get('name') or '').strip()
    if not name_s:
        return {'ok': False, 'sync_pb': pbcodec.encode('protocal.cs.AllPhotoGraphTempletInfo', photo_template_sync_payload(ws))}
    row['name'] = name_s
    wire_row = {'id': tid, 'name': name_s, 'url': _as_bytes(row.get('url'), b''), 'arg': _as_str(row.get('arg') or '')}
    return {'ok': True, 'sync_pb': pbcodec.encode('protocal.cs.AllPhotoGraphTempletInfo', {'infos': [wire_row], 'dels': []})}


def handle_delete_photo_template(ws, req):
    """9807 CSProtoDeletePhotoGraphTemplet：删除拍照模板并推送 9810 dels。"""
    prof = ensure_profile(ws)
    tid = int((req or {}).get('u32') or 0)
    tpls = prof.setdefault('photo_templates', {})
    existed = str(tid) in tpls
    tpls.pop(str(tid), None)
    return {'ok': existed, 'sync_pb': pbcodec.encode('protocal.cs.AllPhotoGraphTempletInfo', {'infos': [], 'dels': [tid] if existed else []})}


def handle_change_scene_showcase(ws, req):
    """6143 CSProtoChangeSceneShowcase：保存 3D 拍照场景展示/自由摆拍方案（角色/奇波/摆件/贴纸/镜头/环境）。"""
    prof = ensure_profile(ws)
    data = (req or {}).get('data')
    if not isinstance(data, dict) or int(data.get('id') or 0) <= 0:
        return {'ok': False}
    sid = int(data['id'])
    entry = {
        'id': sid,
        'name': _as_str(data.get('name') or ''),
        'cover': _as_str(data.get('cover') or ''),
        'show_data': _as_str(data.get('show_data') or ''),
    }
    lst = [x for x in (prof.get('scene_showcase') or []) if isinstance(x, dict) and int(x.get('id') or 0) != sid]
    lst.append(entry)
    lst.sort(key=lambda x: int(x['id']))
    prof['scene_showcase'] = lst
    return {'ok': True}


def handle_change_showcase_type(ws, req):
    """6144 CSProtoChangeShowcaseType：切换名片 2D 立牌(0) / 3D 场景展示(1)。"""
    prof = ensure_profile(ws)
    mode = int((req or {}).get('u32') or 0)
    if mode not in (0, 1):
        return {'ok': False}
    prof['show_case'] = mode
    return {'ok': True}


def handle_change_showcase_id(ws, req):
    """6145 CSProtoChangeShowcaseId：切换当前启用的场景展示槽位（1..6）。"""
    prof = ensure_profile(ws)
    sid = int((req or {}).get('u32') or 0)
    if sid <= 0:
        return {'ok': False}
    prof['show_case_id'] = sid
    return {'ok': True}


# ===== 6. 聊天个性化（9941/9950/9952）与个人资料查询（5100/6139）=====

def handle_collect_chat_emoji(ws, req):
    _ensure_tables()
    prof = ensure_profile(ws)
    ids = [int(x) for x in ((req or {}).get('u32s') or []) if int(x or 0) in _EMOJIS]
    prof['collect_emojis'] = ids
    return {'ok': True, 'sync_pb': pbcodec.encode('protocal.cs.AllChatEmojiInfo', chat_emoji_sync_payload(ws))}


def handle_change_chat_bubble(ws, req):
    _ensure_tables()
    prof = ensure_profile(ws)
    bid = int((req or {}).get('u32') or 0)
    if bid in _CHAT_BUBBLES or bid == 0:
        prof['use_bubble'] = bid
        return {'ok': True, 'sync_pb': pbcodec.encode('protocal.cs.SCChatBubbleInfo', chat_bubble_sync_payload(ws))}
    return {'ok': False, 'sync_pb': pbcodec.encode('protocal.cs.SCChatBubbleInfo', chat_bubble_sync_payload(ws))}


def handle_change_chat_bg(ws, req):
    _ensure_tables()
    prof = ensure_profile(ws)
    bgid = int((req or {}).get('u32') or 0)
    if bgid in _CHAT_BGS or bgid == 0:
        prof['use_chat_bg'] = bgid
        return {'ok': True, 'sync_pb': pbcodec.encode('protocal.cs.SCChatBackgroundInfo', chat_background_sync_payload(ws))}
    return {'ok': False, 'sync_pb': pbcodec.encode('protocal.cs.SCChatBackgroundInfo', chat_background_sync_payload(ws))}


def handle_player_info_query(pid, basic_info, req):
    """5100 CSProtoPlayerInfo：返回当前玩家最新资料（供名片预览与好友资料页读取）。"""
    pids = [int(x) for x in ((req or {}).get('player_ids') or []) if int(x or 0) > 0]
    if not pids or int(pid) in pids:
        return pbcodec.encode('protocal.cs.PlayerBasicInfos', {'player_infos': [basic_info]})
    return pbcodec.encode('protocal.cs.PlayerBasicInfos', {'player_infos': []})


def handle_get_complex_info(ws, pets, req):
    """6139 CSProtoGetComplexInfo：返回展示奇波详细信息。"""
    prof = ensure_profile(ws)
    by_guid = {int(p.get('guid') or 0): p for p in (pets or []) if isinstance(p, dict)}
    show_pets = []
    for sp in (prof.get('show_pets') or []):
        p = by_guid.get(int(sp.get('guid') or 0))
        if p:
            show_pets.append({
                'guid': int(p['guid']),
                'config_id': int(p.get('config_id') or 0),
                'lv': int(p.get('lv') or 1),
                'rank': int(p.get('rank') or 0),
                'pet_name': _as_str(p.get('pet_name') or ''),
            })
    return pbcodec.encode('protocal.cs.SCGetComplexRsp', {'complex_info': {'show_pets': show_pets}})

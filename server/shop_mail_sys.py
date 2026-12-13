# -*- coding: utf-8 -*-
"""[R28/R29] 游戏主商城（18020..18048）、本地模拟氪金（18034/18037）与 OB1.0 邮箱系统 V2（5900..5909）。

R29 关键增强：
  1) 邮箱 V2 即时反馈修复：
     - 5906 SCMailClaim / 5909 SCMailClaimAllUpdate 必须下发 16 字节 claim_id（MergeClaimResults 强校验）
     - 5903/5904/5905/5906/5908 状态变更后同步推送 5907 SCProtoMailboxDelta
     - 5908 SCStartMailClaimAll 返回 state=1 (Running)，随后推 5909 state=2 (Finished)
  2) 商店分类补齐：
     - 统一 5200 CommonTimeConf 覆盖 gacha / mall_shop / mall_goods / mall_pay_goods /
       mall_shop_recommend / shop / goods / game_events 全部 timelimit 时间窗
     - 补齐 18020/18021 月卡、18040/18041 初见新手礼包、18045/18046 红点、18033 付费空晶买皮肤/装扮
     - 完整保留全 itemtype 奖励（含 26 头像名片、34 主角时装、37 奇波装扮、39 角色皮肤、40 家私、41 奇具）
  3) 本地模拟氪金（对齐 LurukaPS handlers/local-payments.js）：
     - 18034 PlayerMallCreatePayOrder / 18037 NonMallCreatePayOrder
     - 推送 18035/18038 errcode=4294957297 (-9999 >>> 0) 直接关闭下单遮罩，不弹第三方支付二维码
     - 即时发货（648 首充双倍/空晶、月卡、游记通行证进阶/豪华、初见礼包、直购礼包/皮肤）+ 18048 官方结算弹窗
"""
import os
import sys
import time
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import content
import pbcodec

# 客户端离线支付完成哨兵错误码（-9999 >>> 0），客户端收到后直接关闭下单遮罩不拉起外部支付 SDK
OFFLINE_PAY_CALLBACK_ERR = (-9999) & 0xFFFFFFFF  # 4294957297

_MALL_SHOPS = None
_MALL_GOODS = None
_MALL_PAY_GOODS = None
_MALL_RECHARGE = None
_MONTHLY_CARDS = None
_PURCHASE_SDK = None
_NOVICE_LOGIN = None
_MALL_GAME = None
_CI_BY_ID = None
_HERO_CLOTHING = None
_PET_SKINS = None
_VEHICLES = None
_TEMPLATE_VALUE = None
_CLOTHING_ITEMS = None

# 视为已完成的前置主线任务 ID（用于商城 2007 条件判断）
_DONE_MAIN_TASKS = {
    106010, 106011, 106012, 106013, 106014, 106015, 106016, 106017,
    106022, 106023, 107016, 108016, 102019, 102025, 102035,
}


def _ensure_tables():
    global _MALL_SHOPS, _MALL_GOODS, _MALL_PAY_GOODS, _MALL_RECHARGE
    global _MONTHLY_CARDS, _PURCHASE_SDK, _NOVICE_LOGIN, _MALL_GAME, _CI_BY_ID
    global _HERO_CLOTHING, _PET_SKINS, _VEHICLES, _TEMPLATE_VALUE, _CLOTHING_ITEMS
    if _MALL_SHOPS is not None:
        return
    _MALL_SHOPS = {int(r['shopId']): r for r in content.table('mall_shop') if isinstance(r, dict) and r.get('shopId') is not None}
    _MALL_GOODS = {int(r['goodsId']): r for r in content.table('mall_goods') if isinstance(r, dict) and r.get('goodsId') is not None}
    _MALL_PAY_GOODS = {int(r['goodsId']): r for r in content.table('mall_pay_goods') if isinstance(r, dict) and r.get('goodsId') is not None}
    _MALL_RECHARGE = {int(r['purchaseSdkID']): r for r in content.table('mall_recharge_diamond') if isinstance(r, dict) and r.get('purchaseSdkID') is not None}
    _MONTHLY_CARDS = {}
    for r in content.table('monthly_card'):
        if isinstance(r, dict) and r.get('purchaseSdkID') is not None:
            _MONTHLY_CARDS[int(r['purchaseSdkID'])] = r
            if r.get('id') is not None:
                _MONTHLY_CARDS.setdefault(int(r['id']), r)
    _PURCHASE_SDK = {int(r['id']): r for r in content.table('purchase_sdk') if isinstance(r, dict) and r.get('id') is not None}
    _NOVICE_LOGIN = sorted(
        [r for r in content.table('mall_shop_giftpack_login') if isinstance(r, dict) and r.get('id') is not None],
        key=lambda x: (int(x.get('groupId') or 0), int(x.get('day') or 0), int(x['id'])),
    )
    _MALL_GAME = {str(r.get('title') or ''): str(r.get('value') or '') for r in content.table('mall_game') if isinstance(r, dict) and r.get('title')}
    _CI_BY_ID = {int(r['id']): r for r in content.table('common_item') if isinstance(r, dict) and r.get('id') is not None}
    _HERO_CLOTHING = {
        int(r['clothingid']): r for r in content.table('hero_clothing')
        if isinstance(r, dict) and r.get('clothingid') is not None and int(r.get('hero') or 0) > 0
    }
    _PET_SKINS = {
        int(r['id']): r for r in content.table('pet_skin')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _VEHICLES = {
        int(r['id']): r for r in content.table('vehicle')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _TEMPLATE_VALUE = {
        int(r['id']): r for r in content.table('template_value')
        if isinstance(r, dict) and r.get('id') is not None
    }
    _CLOTHING_ITEMS = {
        int(r['id']): r for r in content.table('clothing_item')
        if isinstance(r, dict) and r.get('id') is not None
    }


def _mall_game_int(key, default=0):
    _ensure_tables()
    v = _MALL_GAME.get(key, '')
    return int(v) if str(v).strip().isdigit() else int(default)


def _parse_rewards(s, keep_all_types=False):
    out = []
    for tok in str(s or '').split('|'):
        ps = [p.strip() for p in tok.split('#')]
        if len(ps) >= 3 and ps[0].isdigit() and ps[1].isdigit() and ps[2].isdigit():
            tp, iid, num = int(ps[0]), int(ps[1]), int(ps[2])
            if iid > 0 and num > 0 and (keep_all_types or tp in (3, 10)):
                out.append({'itemtype': tp, 'itemid': iid, 'itemnum': num})
    return out


def _merge_rewards(rwds):
    merged = {}
    for r in rwds:
        k = (int(r.get('itemtype') or 3), int(r.get('itemid') or 0))
        num = int(r.get('itemnum') or 0)
        if k[1] <= 0 or num <= 0:
            continue
        if k not in merged:
            merged[k] = {'itemtype': k[0], 'itemid': k[1], 'itemnum': num}
        else:
            merged[k]['itemnum'] += num
    return list(merged.values())


def _record_cosmetic_rewards(ws, rwds):
    """记录非背包/货币类装扮奖励（角色皮肤39/奇波装扮37/主角时装34/名片26/家私40/奇具41），供后续持久展示。"""
    cos = ws.setdefault('unlocked_cosmetics', {})
    for r in rwds:
        tp = int(r.get('itemtype') or 0)
        iid = int(r.get('itemid') or 0)
        if tp not in (3, 10) and iid > 0:
            lst = cos.setdefault(str(tp), [])
            if iid not in lst:
                lst.append(iid)


def _next_reset_ts(now=None, hour=4):
    now = int(now or time.time())
    # 北京时间 UTC+8 凌晨 hour 点
    zone = 8 * 3600
    day_idx = (now + zone - hour * 3600) // 86400
    return (day_idx + 1) * 86400 - zone + hour * 3600


def _day_index(now=None, hour=4):
    now = int(now or time.time())
    return (now + (8 - hour) * 3600) // 86400


def _next_period_reset_ts(refresh_type, now=None, hour=4):
    """[R31] 对齐 LurukaPS mall.js/shops.js：计算周期限购商品的下次刷新时间戳（UTC+8 04:00）。
    refreshType: 4=每日, 5=每周(周一04:00), 3=每月(1日04:00), 1/6/0=无周期刷新(0)。
    """
    rt = int(refresh_type or 0)
    if rt not in (3, 4, 5):
        return 0
    now = int(now or time.time())
    if rt == 4:
        return _next_reset_ts(now, hour=hour)
    import calendar
    # 以 UTC+8 计算（先减 hour 小时对齐游戏日历）
    zone = 8 * 3600
    gm = time.gmtime(now + zone - hour * 3600)
    if rt == 5:
        # 本周一 04:00 -> 下周一 04:00（tm_wday: Mon=0..Sun=6）
        days_to_next_mon = 7 - gm.tm_wday
        next_day_epoch = calendar.timegm((gm.tm_year, gm.tm_mon, gm.tm_mday, hour, 0, 0, 0, 0, 0)) + days_to_next_mon * 86400
        return int(next_day_epoch - zone)
    # rt == 3: 下月 1 日 04:00
    ny, nm = (gm.tm_year + 1, 1) if gm.tm_mon == 12 else (gm.tm_year, gm.tm_mon + 1)
    next_mon_epoch = calendar.timegm((ny, nm, 1, hour, 0, 0, 0, 0, 0))
    return int(next_mon_epoch - zone)


def _period_key_for_refresh(refresh_type, now=None, hour=4):
    rt = int(refresh_type or 0)
    if rt not in (3, 4, 5):
        return None
    return str(_next_period_reset_ts(rt, now=now, hour=hour))


# ===== 0. 统一 5200 CommonTimeConf（卡池 + 商城 + 推荐 + 商店 + F2 活动时间窗）=====

def unified_common_time_conf_payload(now=None, gacha_payload=None):
    """汇总 gacha / mall_shop / mall_goods / mall_pay_goods / mall_shop_recommend / shop / goods / game_events 全部时间窗。
    [R31] 对齐 LurukaPS configs/mall-schedule-policy.json：CommonTimeId.end_time 为 uint64，统一使用 4102444800 (2100-01-01 UTC)。
    """
    end_ts = 4102444800
    by_id = {}
    if isinstance(gacha_payload, dict):
        for entry in gacha_payload.get('data_list') or []:
            tid = int(entry.get('time_id') or 0)
            if tid > 0:
                by_id[tid] = {
                    'time_id': tid,
                    'start_time': int(entry.get('start_time') or 0),
                    'end_time': max(int(entry.get('end_time') or 0), end_ts),
                }
    for tname in ('mall_shop', 'mall_goods', 'mall_pay_goods', 'mall_shop_recommend', 'shop', 'goods', 'game_events'):
        for row in content.table(tname):
            if not isinstance(row, dict):
                continue
            tid = int(row.get('timelimit') or row.get('timeLimit') or 0)
            if tid > 0 and tid not in by_id:
                by_id[tid] = {'time_id': tid, 'start_time': 0, 'end_time': end_ts}
    return {'data_list': [by_id[k] for k in sorted(by_id.keys())]}


# ===== 0.5 装扮/皮肤/载具同步与穿戴（11901/11903, 6549/6548, 9790, 6592/6590/6591）=====

def ensure_vehicles(ws):
    """确保 ws['vehicles'] 完整（自动从 unlocked_cosmetics['41'] 补全历史载具），并保证每辆车拥有 32<<56 合法 GUID。"""
    _ensure_tables()
    vehicles = ws.setdefault('vehicles', [])
    by_conf = {}
    max_seq = int(ws.get('next_vehicle_seq') or 1)
    cleaned = []
    for v in vehicles:
        if not isinstance(v, dict):
            continue
        cid = int(v.get('conf_id') or 0)
        if cid not in _VEHICLES or cid in by_conf:
            continue
        guid = int(v.get('guid') or 0)
        if (guid >> 56) != 32:
            guid = (32 << 56) | (cid << 32) | max_seq
            max_seq += 1
        entry = {
            'guid': guid,
            'conf_id': cid,
            'roulette_pos': max(0, min(8, int(v.get('roulette_pos') or 0))),
            'speed': max(1, int(v.get('speed') or 10000)),
        }
        by_conf[cid] = entry
        cleaned.append(entry)
    cos41 = (ws.get('unlocked_cosmetics') or {}).get('41') or []
    for raw_cid in cos41:
        cid = int(raw_cid or 0)
        if cid in _VEHICLES and cid not in by_conf:
            guid = (32 << 56) | (cid << 32) | max_seq
            max_seq += 1
            entry = {'guid': guid, 'conf_id': cid, 'roulette_pos': 0, 'speed': 10000}
            by_conf[cid] = entry
            cleaned.append(entry)
    ws['vehicles'] = cleaned
    ws['next_vehicle_seq'] = max_seq
    return cleaned


def grant_vehicle(ws, conf_id):
    """发放一辆载具（若已拥有则返回已有记录），对齐 LurukaPS vehicles.js:50-65。"""
    _ensure_tables()
    cid = int(conf_id or 0)
    if cid not in _VEHICLES:
        return None
    vehicles = ensure_vehicles(ws)
    for v in vehicles:
        if int(v['conf_id']) == cid:
            return v
    seq = int(ws.get('next_vehicle_seq') or 1)
    guid = (32 << 56) | (cid << 32) | seq
    ws['next_vehicle_seq'] = seq + 1
    entry = {'guid': guid, 'conf_id': cid, 'roulette_pos': 0, 'speed': 10000}
    vehicles.append(entry)
    cos = ws.setdefault('unlocked_cosmetics', {}).setdefault('41', [])
    if cid not in cos:
        cos.append(cid)
    return entry


def vehicle_sync_payload(ws):
    """生成 6592 SCVehicleDataSync（owned_vehicles + vehicle_roulette）。"""
    vehicles = ensure_vehicles(ws)
    roulette = [0] * 8
    for v in vehicles:
        pos = int(v.get('roulette_pos') or 0)
        if 1 <= pos <= 8:
            roulette[pos - 1] = int(v['guid'])
    # 去掉尾部 0，与 LurukaPS vehicleSnapshot 对齐
    while roulette and roulette[-1] == 0:
        roulette.pop()
    return {
        'owned_vehicles': [
            {
                'guid': int(v['guid']),
                'conf_id': int(v['conf_id']),
                'roulette_pos': int(v.get('roulette_pos') or 0),
                'speed': int(v.get('speed') or 10000),
            }
            for v in vehicles
        ],
        'vehicle_roulette': roulette,
    }


def vehicle_attr_sync_payload(ws):
    """生成 10006 SCHeroAttrInfoSync（type=32 载具属性，对齐 LurukaPS vehicles.js:74-112）。"""
    _ensure_tables()
    vehicles = ensure_vehicles(ws)
    heros = []
    for v in vehicles:
        row = _VEHICLES.get(int(v['conf_id']))
        if not row:
            continue
        tv = _TEMPLATE_VALUE.get(int(row.get('baseAttributeId') or 0))
        attrs = []
        for tok in str((tv or {}).get('baseAttribute') or '').split('|'):
            ps = [p.strip() for p in tok.split('#')]
            if len(ps) == 2 and ps[0].isdigit():
                try:
                    attrs.append({'attr_id': int(ps[0]), 'attr_val': int(float(ps[1]))})
                except Exception:
                    pass
        if not attrs:
            attrs = [{'attr_id': 35, 'attr_val': int(v.get('speed') or 10000)}]
        heros.append({
            'hero_guid': int(v['guid']),
            'hero_conf_id': int(v['conf_id']),
            'type': 32,
            'modules': [{'module_type': 0, 'sub_modules': [{'sub_module_id': 0, 'attrs': {'attrs': attrs}, 'skills': {'skills': []}}]}],
        })
    return {'heros': heros} if heros else None


def hero_skins_sync_payload(ws, heroes=None):
    """[R31] 生成 11901 SCHeroSkinMessageSync：全量已拥有角色的基础皮肤 + unlocked_cosmetics['39'] 商城解锁皮肤。"""
    _ensure_tables()
    by_hero = {}
    hlist = heroes if heroes is not None else (ws.get('heroes') or [])
    for h in hlist:
        if not isinstance(h, dict):
            continue
        cid = int(h.get('conf_id') or 0)
        if cid <= 0:
            continue
        if cid in _HERO_CLOTHING and int(_HERO_CLOTHING[cid].get('hero') or 0) == cid:
            by_hero.setdefault(cid, set()).add(cid)
        worn = int(h.get('hero_skin') or 0)
        if worn in _HERO_CLOTHING and int(_HERO_CLOTHING[worn].get('hero') or 0) == cid:
            by_hero.setdefault(cid, set()).add(worn)
    for raw_sid in ((ws.get('unlocked_cosmetics') or {}).get('39') or []):
        sid = int(raw_sid or 0)
        row = _HERO_CLOTHING.get(sid)
        if row:
            hid = int(row.get('hero') or 0)
            if hid > 0:
                by_hero.setdefault(hid, set()).add(sid)
                if hid in _HERO_CLOTHING:
                    by_hero[hid].add(hid)
    return {
        'hero_skin_info': [
            {'hero_id': hid, 'skin_id': sorted(sids)}
            for hid, sids in sorted(by_hero.items())
        ]
    }


def pet_skins_sync_payload(ws):
    """[R31] 生成 6549 SCPetSkinInfoSync（奇波装扮，itemtype=37）。"""
    _ensure_tables()
    sids = sorted({
        int(x) for x in ((ws.get('unlocked_cosmetics') or {}).get('37') or [])
        if int(x or 0) > 0 and (not _PET_SKINS or int(x) in _PET_SKINS)
    })
    return {'skin_infos': [{'skin_id': sid} for sid in sids]}


def clothes_sync_payload(ws):
    """[R31] 生成 9790 SCClothesInfo（默认主角部件 + unlocked_cosmetics['34'] 解锁时装）。"""
    _ensure_tables()
    ids = {int(x['id']) for x in content.default_clothes_parts() if int(x.get('id') or 0) > 0}
    for raw_id in ((ws.get('unlocked_cosmetics') or {}).get('34') or []):
        cid = int(raw_id or 0)
        if cid > 0 and (not _CLOTHING_ITEMS or cid in _CLOTHING_ITEMS):
            ids.add(cid)
    return {'unlock_clothes': sorted(ids)}


def cosmetic_sync_packets_for_rewards(ws, rewards, heroes=None):
    """[R31] 根据刚发放的奖励列表，构造必须在 ACK 之前下发的装扮/载具所有权同步包。
    同时对 itemtype=41 载具奖励生成真车辆记录并回写 r['guid']。
    """
    _ensure_tables()
    types = set()
    for r in (rewards or []):
        tp = int(r.get('itemtype') or 0)
        iid = int(r.get('itemid') or 0)
        if tp in (34, 37, 39, 40, 41) and iid > 0:
            types.add(tp)
            if tp == 41:
                v = grant_vehicle(ws, iid)
                if v:
                    r['guid'] = int(v['guid'])
    pkts = []
    if 39 in types:
        pkts.append((11901, pbcodec.encode('protocal.cs.SCHeroSkinMessageSync', hero_skins_sync_payload(ws, heroes=heroes))))
    if 37 in types:
        pkts.append((6549, pbcodec.encode('protocal.cs.SCPetSkinInfoSync', pet_skins_sync_payload(ws))))
    if 34 in types:
        pkts.append((9790, pbcodec.encode('protocal.cs.SCClothesInfo', clothes_sync_payload(ws))))
    if 41 in types:
        pkts.append((6592, pbcodec.encode('protocal.cs.SCVehicleDataSync', vehicle_sync_payload(ws))))
        vattr = vehicle_attr_sync_payload(ws)
        if vattr:
            pkts.append((10006, pbcodec.encode('protocal.cs.SCHeroAttrInfoSync', vattr)))
    if 40 in types:
        pkts.append((6102, pbcodec.encode('protocal.cs.SCHomeSync', content.home_sync_rich(ws))))
    return pkts


def handle_hero_update_skin(ws, heroes, req):
    """处理 11903 CSProtoHeroUpdateSkin：为指定角色切换皮肤。"""
    _ensure_tables()
    hguid = int(req.get('hero_guid') or 0)
    skin_id = int(req.get('skin_id') or 0)
    hero = next((h for h in (heroes or []) if int(h.get('guid') or 0) == hguid), None)
    if not hero or skin_id <= 0:
        return {'ok': False, 'hero': None}
    cid = int(hero.get('conf_id') or 0)
    row = _HERO_CLOTHING.get(skin_id)
    if not row or int(row.get('hero') or 0) != cid:
        return {'ok': False, 'hero': None}
    owned = set(int(x) for x in ((ws.get('unlocked_cosmetics') or {}).get('39') or []))
    owned.add(cid)
    if skin_id not in owned:
        return {'ok': False, 'hero': None}
    hero['hero_skin'] = skin_id
    return {'ok': True, 'hero': hero}


def handle_wear_pet_skin(ws, pets, req):
    """处理 6548 CSProtoWearPetSkin：为指定奇波穿戴/卸下装扮。"""
    _ensure_tables()
    pguid = int(req.get('pet_guid') or 0)
    skin_id = int(req.get('skin_id') or 0)
    pet = next((p for p in (pets or []) if int(p.get('guid') or 0) == pguid), None)
    if not pet:
        return {'ok': False, 'pet': None,
                'rsp_pb': pbcodec.encode('protocal.cs.SCPetWearPetSkinRsp', {'pet_guid': pguid, 'skin_id': 0})}
    if skin_id > 0:
        owned = set(int(x) for x in ((ws.get('unlocked_cosmetics') or {}).get('37') or []))
        if skin_id not in owned:
            return {'ok': False, 'pet': None,
                    'rsp_pb': pbcodec.encode('protocal.cs.SCPetWearPetSkinRsp', {'pet_guid': pguid, 'skin_id': int(pet.get('wear_skin_id') or 0)})}
    pet['wear_skin_id'] = skin_id
    return {
        'ok': True,
        'pet': pet,
        'rsp_pb': pbcodec.encode('protocal.cs.SCPetWearPetSkinRsp', {'pet_guid': pguid, 'skin_id': skin_id}),
    }


def handle_vehicle_roulette(ws, req, remove=False):
    """处理 6590 CSProtoSetVehicleRoulettePos / 6591 CSProtoRemoveVehicleRoulettePos。"""
    vehicles = ensure_vehicles(ws)
    changed = False
    if remove:
        pos = int(req.get('u32') or 0)
        for v in vehicles:
            if int(v.get('roulette_pos') or 0) == pos and pos > 0:
                v['roulette_pos'] = 0
                changed = True
    else:
        guid = int(req.get('guid') or 0)
        pos = int(req.get('pos') or 0)
        if 1 <= pos <= 8:
            target = next((v for v in vehicles if int(v['guid']) == guid), None)
            if target:
                for v in vehicles:
                    if int(v['guid']) != guid and int(v.get('roulette_pos') or 0) == pos:
                        v['roulette_pos'] = 0
                if int(target.get('roulette_pos') or 0) != pos:
                    target['roulette_pos'] = pos
                    changed = True
    pkts = [(6592, pbcodec.encode('protocal.cs.SCVehicleDataSync', vehicle_sync_payload(ws)))]
    return {'changed': changed, 'push_pkts': pkts}


# ===== 1. 主商城（18020..18048）与本地模拟氪金（18034/18037）=====

def _cosmetic_owned_count(ws, item_type, item_id):
    tp, iid = int(item_type or 0), int(item_id or 0)
    if tp == 41:
        return 1 if any(int(v.get('conf_id') or 0) == iid for v in ensure_vehicles(ws)) else 0
    if tp == 39:
        owned = set(int(x) for x in ((ws.get('unlocked_cosmetics') or {}).get('39') or []))
        for h in (ws.get('heroes') or []):
            if isinstance(h, dict) and int(h.get('conf_id') or 0) == iid:
                return 1
        return 1 if iid in owned else 0
    if tp in (26, 34, 37, 40):
        owned = set(int(x) for x in ((ws.get('unlocked_cosmetics') or {}).get(str(tp)) or []))
        return 1 if iid in owned else 0
    return 0


def _eval_mall_conditions(ws, row):
    """[R31] 严格对齐 LurukaPS mall-conditions.js:61-120：
    12280(前置商品售罄) 与 12083(装扮持有范围) 为客户端静态条件，禁止写入 unlock_cond_id / unlock_progress，
    否则客户端按 process 索引 unlockParam 越界！
    """
    text = str((row or {}).get('commonCondition') or '').strip()
    if not text:
        return [], [], True
    lv = int(ws.get('player_lv') or 40)
    ids, prog, process_checks = [], [], []
    for tok in text.split('|'):
        tok = tok.strip()
        if not tok:
            continue
        parts = [int(p) for p in tok.split('#') if p.strip().isdigit()]
        if not parts:
            continue
        kind = parts[0]
        if kind in (12280, 12083):
            continue  # 静态条件不进 process 列表
        val = 0
        passed = False
        if kind == 2004 and len(parts) >= 2:
            val = min(lv, parts[1])
            passed = val >= parts[1]
        elif kind == 2007 and len(parts) >= 2:
            val = parts[1] if parts[1] in _DONE_MAIN_TASKS else 0
            passed = val >= parts[1]
        elif kind == 12081 and len(parts) >= 4:
            val = _cosmetic_owned_count(ws, parts[1], parts[2])
            passed = (val == parts[3])
        else:
            passed = True
        ids.append(kind)
        prog.append(val)
        process_checks.append(passed)
    return ids, prog, all(process_checks)


def _mall_goods_wire(ws, is_pay, gid, now=None):
    _ensure_tables()
    now = int(now or time.time())
    row = (_MALL_PAY_GOODS if is_pay else _MALL_GOODS).get(int(gid)) or {}
    purchases = (ws.get('mall') or {}).get('purchases') or {}
    key = '%s:%d' % ('pay' if is_pay else 'diamond', int(gid))
    rec = purchases.get(key) or {}
    cnt = int(rec.get('count') or 0)
    ref_type = int(row.get('refreshType') or 0)
    reset_ts = _next_period_reset_ts(ref_type, now=now)
    # 周期商品跨周期后重置已购次数
    if cnt > 0 and reset_ts > 0 and rec.get('period') and str(rec.get('period')) != str(reset_ts):
        cnt = 0

    # 自愈：买过一次性装扮商品但历史 bug 导致未写入 unlocked_cosmetics/vehicles -> 报成未购买
    if cnt > 0:
        rwds = _parse_rewards(row.get('item'), keep_all_types=True)
        cos = ws.get('unlocked_cosmetics') or {}
        if rwds and all(int(r.get('itemtype') or 0) not in (3, 10) for r in rwds):
            owned_any = any(
                _cosmetic_owned_count(ws, r['itemtype'], r['itemid']) > 0
                or int(r['itemid']) in (cos.get(str(r['itemtype'])) or [])
                for r in rwds
            )
            if not owned_any:
                cnt = 0

    cond_ids, cond_prog, all_done = _eval_mall_conditions(ws, row)
    # [R31] 对齐 LurukaPS configs/mall-schedule-policy.json：
    # PlayerMallGoods.begin_time / end_time 保持 0/0（限时窗由 5200 CommonTimeConf 驱动）。
    return {
        'is_pay_goods': bool(is_pay),
        'goods_id': int(gid),
        'begin_time': 0,
        'end_time': 0,
        'curr_purchase_num': cnt,
        'reset_time': reset_ts,
        'unlock_cond_id': cond_ids,
        'unlock_progress': cond_prog,
        'is_all_cond_done': bool(all_done),
    }


def _mall_shop_goods_ids(is_pay, shop_id=0, goods_id=0):
    _ensure_tables()
    cat = _MALL_PAY_GOODS if is_pay else _MALL_GOODS
    if shop_id and int(shop_id) in _MALL_SHOPS:
        sh = _MALL_SHOPS[int(shop_id)]
        raw = str(sh.get('goodsListPurchase' if is_pay else 'goodsList') or '')
        ids = [int(x) for x in raw.split('|') if x.strip().isdigit() and int(x) in cat]
    else:
        ids = sorted(cat.keys())
    if goods_id and int(goods_id) in ids:
        ids = [int(goods_id)]
    return ids


def handle_mall_get_diamond_goods(ws, req):
    sid = int(req.get('diamond_shop_id') or 0)
    ids = _mall_shop_goods_ids(False, shop_id=sid)
    return pbcodec.encode('protocal.cs.SCPlayerMallGetDiamondGoodsList', {
        'diamond_shop_id': sid,
        'diamond_goods_list': [_mall_goods_wire(ws, False, g) for g in ids],
    })


def handle_mall_get_pay_goods(ws, req):
    sid = int(req.get('pay_shop_id') or 0)
    gid = int(req.get('pay_goods_id') or 0)
    ids = _mall_shop_goods_ids(True, shop_id=sid, goods_id=gid)
    return pbcodec.encode('protocal.cs.SCPlayerMallGetPayGoodsList', {
        'pay_shop_id': sid,
        'pay_goods_id': gid,
        'pay_goods_list': [_mall_goods_wire(ws, True, g) for g in ids],
    })


def _expand_auto_open(rwds, auto_open):
    if not auto_open:
        return rwds
    content._ensure_drop_indexes(100)
    out = []
    for r in rwds:
        if r['itemtype'] == 3:
            ci = _CI_BY_ID.get(r['itemid'])
            uf = str((ci or {}).get('useFunction') or '').strip()
            if ci and int(ci.get('type') or 0) == 5 and uf.isdigit():
                for _ in range(min(r['itemnum'], 64)):
                    out.extend(content._roll_drop_pool(int(uf)))
                continue
        out.append(r)
    return out


def handle_mall_buy_diamond_goods(ws, pid, req, spend_fn, now=None):
    _ensure_tables()
    now = int(now or time.time())
    sid = int(req.get('diamond_shop_id') or 0)
    gid = int(req.get('diamond_goods_id') or 0)
    cnt = max(1, min(100, int(req.get('buy_count') or 1)))
    row = _MALL_GOODS.get(gid)
    if not row:
        return {'ok': False, 'rewards': [], 'changed_spend': False,
                'rsp_pb': pbcodec.encode('protocal.cs.SCPlayerMallBuyDiamondGoods', {'diamond_shop_id': sid})}

    mall = ws.setdefault('mall', {})
    purchases = mall.setdefault('purchases', {})
    pkey = 'diamond:%d' % gid
    cur_cnt = int((purchases.get(pkey) or {}).get('count') or 0)
    limit = int(row.get('goodsNum') or 0)
    if limit > 0 and cur_cnt + cnt > limit:
        return {'ok': False, 'rewards': [], 'changed_spend': False,
                'rsp_pb': pbcodec.encode('protocal.cs.SCPlayerMallBuyDiamondGoods', {
                    'diamond_shop_id': sid,
                    'diamond_goods': _mall_goods_wire(ws, False, gid, now),
                    'diamond_rewards': {'rewards': []},
                })}

    costs = [{'itemtype': c['itemtype'], 'itemid': c['itemid'], 'itemnum': c['itemnum'] * cnt}
             for c in _parse_rewards(row.get('costId'))]
    changed_spend = False
    if costs and spend_fn is not None:
        ok, _, _ = spend_fn(pid, costs)
        if not ok:
            # 付费空晶(901/902)余额不足时允许用免费星石(1)兜底
            alt_costs = [{'itemtype': 10, 'itemid': 1, 'itemnum': c['itemnum']}
                         if (c['itemtype'] == 10 and c['itemid'] in (901, 902)) else c for c in costs]
            ok, _, _ = spend_fn(pid, alt_costs)
            if not ok:
                return {'ok': False, 'rewards': [], 'changed_spend': False,
                        'rsp_pb': pbcodec.encode('protocal.cs.SCPlayerMallBuyDiamondGoods', {
                            'diamond_shop_id': sid,
                            'diamond_goods': _mall_goods_wire(ws, False, gid, now),
                            'diamond_rewards': {'rewards': []},
                        })}
        changed_spend = True

    raw_rwds = [{'itemtype': r['itemtype'], 'itemid': r['itemid'], 'itemnum': r['itemnum'] * cnt}
                for r in _parse_rewards(row.get('item'), keep_all_types=True)]
    rlist = _merge_rewards(_expand_auto_open(raw_rwds, bool(int(row.get('autoOpen') or 0))))
    if not rlist:
        print('[mall] BUY-DIAMOND goods=%d 奖励解析为空 → 不记账' % gid, flush=True)
        return {'ok': False, 'rewards': [], 'changed_spend': changed_spend,
                'rsp_pb': pbcodec.encode('protocal.cs.SCPlayerMallBuyDiamondGoods', {
                    'diamond_shop_id': sid,
                    'diamond_goods': _mall_goods_wire(ws, False, gid, now),
                    'diamond_rewards': {'rewards': []},
                })}
    _record_cosmetic_rewards(ws, rlist)
    cos_pkts = cosmetic_sync_packets_for_rewards(ws, rlist)
    p_rec = {'count': cur_cnt + cnt, 'time': now}
    pk = _period_key_for_refresh(row.get('refreshType'), now=now)
    if pk:
        p_rec['period'] = pk
    purchases[pkey] = p_rec
    rsp_pb = pbcodec.encode('protocal.cs.SCPlayerMallBuyDiamondGoods', {
        'diamond_shop_id': sid,
        'diamond_goods': _mall_goods_wire(ws, False, gid, now),
        'diamond_rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype'], **({'guid': r['guid']} if r.get('guid') else {})} for r in rlist]},
    })
    return {'ok': True, 'rewards': rlist, 'changed_spend': changed_spend, 'cosmetic_pkts': cos_pkts, 'rsp_pb': rsp_pb}


def handle_mall_buy_pay_goods(ws, pid, req, spend_fn, now=None):
    """处理 18033 CSProtoPlayerMallBuyPayGoods：使用付费空晶(901/902)购买角色皮肤/奇波装扮/主角时装/奇具/家私。"""
    _ensure_tables()
    now = int(now or time.time())
    sid = int(req.get('pay_shop_id') or 0)
    gid = int(req.get('pay_goods_id') or 0)
    cnt = max(1, min(100, int(req.get('buy_count') or 1)))
    row = _MALL_PAY_GOODS.get(gid)
    if not row:
        return {'ok': False, 'rewards': [], 'changed_spend': False,
                'rsp_pb': pbcodec.encode('protocal.cs.SCPlayerMallBuyPayGoods', {'pay_shop_id': sid})}

    mall = ws.setdefault('mall', {})
    purchases = mall.setdefault('purchases', {})
    pkey = 'pay:%d' % gid
    cur_cnt = int((purchases.get(pkey) or {}).get('count') or 0)
    limit = int(row.get('goodsNum') or 0)
    if limit > 0 and cur_cnt + cnt > limit:
        return {'ok': False, 'rewards': [], 'changed_spend': False,
                'rsp_pb': pbcodec.encode('protocal.cs.SCPlayerMallBuyPayGoods', {
                    'pay_shop_id': sid,
                    'pay_goods': _mall_goods_wire(ws, True, gid, now),
                    'pay_rewards': {'rewards': []},
                })}

    dia_cost = int(row.get('costPurchaseDiamondNum') or 0) * cnt
    changed_spend = False
    if dia_cost > 0 and spend_fn is not None:
        # 优先扣 901 付费空晶 -> 902 赠空晶 -> 1 免费星石（方便私服体验皮肤购买）
        ok, _, _ = spend_fn(pid, [{'itemtype': 10, 'itemid': 901, 'itemnum': dia_cost}])
        if not ok:
            ok, _, _ = spend_fn(pid, [{'itemtype': 10, 'itemid': 902, 'itemnum': dia_cost}])
        if not ok:
            ok, _, _ = spend_fn(pid, [{'itemtype': 10, 'itemid': 1, 'itemnum': dia_cost}])
        if not ok:
            return {'ok': False, 'rewards': [], 'changed_spend': False,
                    'rsp_pb': pbcodec.encode('protocal.cs.SCPlayerMallBuyPayGoods', {
                        'pay_shop_id': sid,
                        'pay_goods': _mall_goods_wire(ws, True, gid, now),
                        'pay_rewards': {'rewards': []},
                    })}
        changed_spend = True

    raw_rwds = [{'itemtype': r['itemtype'], 'itemid': r['itemid'], 'itemnum': r['itemnum'] * cnt}
                for r in _parse_rewards(row.get('item'), keep_all_types=True)]
    rlist = _merge_rewards(_expand_auto_open(raw_rwds, bool(int(row.get('autoOpen') or 0))))
    if not rlist:
        print('[mall] BUY-PAY goods=%d 奖励解析为空 → 不记账（避免"已购买但没得到"）' % gid, flush=True)
        return {'ok': False, 'rewards': [], 'changed_spend': changed_spend,
                'rsp_pb': pbcodec.encode('protocal.cs.SCPlayerMallBuyPayGoods', {
                    'pay_shop_id': sid,
                    'pay_goods': _mall_goods_wire(ws, True, gid, now),
                    'pay_rewards': {'rewards': []},
                })}
    _record_cosmetic_rewards(ws, rlist)
    cos_pkts = cosmetic_sync_packets_for_rewards(ws, rlist)
    p_rec = {'count': cur_cnt + cnt, 'time': now}
    pk = _period_key_for_refresh(row.get('refreshType'), now=now)
    if pk:
        p_rec['period'] = pk
    purchases[pkey] = p_rec
    rsp_pb = pbcodec.encode('protocal.cs.SCPlayerMallBuyPayGoods', {
        'pay_shop_id': sid,
        'pay_goods': _mall_goods_wire(ws, True, gid, now),
        'pay_rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype'], **({'guid': r['guid']} if r.get('guid') else {})} for r in rlist]},
    })
    return {'ok': True, 'rewards': rlist, 'changed_spend': changed_spend, 'cosmetic_pkts': cos_pkts, 'rsp_pb': rsp_pb}


def handle_mall_exchange_diamond(ws, pid, req, spend_fn):
    amt = max(0, int(req.get('u32') or 0))
    if amt <= 0:
        return {'ok': False, 'rewards': [], 'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0})}
    if spend_fn is not None:
        ok, _, _ = spend_fn(pid, [{'itemtype': 10, 'itemid': 902, 'itemnum': amt}])
        if not ok:
            spend_fn(pid, [{'itemtype': 10, 'itemid': 901, 'itemnum': amt}])
    rwds = [{'itemtype': 10, 'itemid': 1, 'itemnum': amt}]
    rsp_pb = pbcodec.encode('protocal.cs.Rewards', {
        'rewards': [{'itemid': 1, 'itemnum': amt, 'itemtype': 10}], 'src': 0,
    })
    return {'ok': True, 'rewards': rwds, 'rsp_pb': rsp_pb}


def handle_mall_get_recharge_diamond(ws):
    recs = (ws.get('mall') or {}).get('recharges') or []
    return pbcodec.encode('protocal.cs.SCPlayerMallGetRechargeDiamond', {
        'purchase_sdk_id_list': [int(r.get('purchase_sdk_id') or 0) for r in recs],
        'first_recharge_time_list': [int(r.get('first_recharge_time') or 0) for r in recs],
    })


def mall_reddot_sync_payload(ws):
    rd = (ws.get('mall') or {}).get('reddots') or {}
    return {
        'diamond_reddot': list(rd.get('diamond_reddot') or []),
        'pay_reddot': list(rd.get('pay_reddot') or []),
    }


def handle_mall_reddot_set(ws, req):
    mall = ws.setdefault('mall', {})
    rd = mall.setdefault('reddots', {'diamond_reddot': [], 'pay_reddot': []})
    for key in ('diamond_reddot', 'pay_reddot'):
        incoming = req.get(key) or []
        if incoming:
            by_id = {int(x.get('goods_id') or 0): dict(x) for x in (rd.get(key) or [])}
            for x in incoming:
                gid = int(x.get('goods_id') or 0)
                if gid > 0:
                    by_id[gid] = {'goods_id': gid, 'status': int(x.get('status') or 1), 'cycle_time': int(x.get('cycle_time') or 0)}
            rd[key] = list(by_id.values())
    return pbcodec.encode('protocal.cs.MallReddotInfo', mall_reddot_sync_payload(ws))


# ===== 1.5 月卡（18020 / 18021）与初见新手礼包（18040 / 18041）=====

def monthly_card_sync_payload(ws, is_first=False):
    mc = ws.get('monthly_card') or {}
    return {
        'monthly_card_info': {
            'monthly_card_endtime': int(mc.get('end_time') or 0),
            'monthly_card_client_reward_endtime': int(mc.get('claim_until') or 0),
        },
        'is_first': bool(is_first),
    }


def handle_monthly_card_reward(ws, now=None):
    _ensure_tables()
    now = int(now or time.time())
    mc = ws.get('monthly_card') or {}
    end_ts = int(mc.get('end_time') or 0)
    claim_until = int(mc.get('claim_until') or 0)
    if end_ts <= now or claim_until > now:
        return {'changed': False, 'rewards': [],
                'sync_pb': pbcodec.encode('protocal.cs.SCMonthlyCardInfoSync', monthly_card_sync_payload(ws)),
                'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {'rewards': [], 'src': 0})}
    cfg = _MONTHLY_CARDS.get(int(mc.get('purchase_sdk_id') or 5001)) or next(iter(_MONTHLY_CARDS.values()), None)
    rwds = _parse_rewards((cfg or {}).get('dailyReward'), keep_all_types=True)
    mc['claim_until'] = _next_reset_ts(now, hour=4)
    ws['monthly_card'] = mc
    return {
        'changed': True,
        'rewards': rwds,
        'sync_pb': pbcodec.encode('protocal.cs.SCMonthlyCardInfoSync', monthly_card_sync_payload(ws)),
        'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {
            'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rwds],
            'src': 0,
        }),
    }


def _novice_pack_meta():
    _ensure_tables()
    sh = _MALL_SHOPS.get(202) or {}
    ps = [int(x) for x in str(sh.get('param') or '1#101').split('#') if x.strip().isdigit()]
    nid = ps[0] if len(ps) >= 1 else 1
    gid = ps[1] if len(ps) >= 2 else 101
    rows = [r for r in _NOVICE_LOGIN if int(r.get('groupId') or 0) == gid]
    return nid, gid, rows


def novice_pack_sync_payload(ws, now=None):
    now = int(now or time.time())
    nid, gid, rows = _novice_pack_meta()
    np = ws.get('novice_pack')
    if not isinstance(np, dict) or not np.get('bought'):
        return {'id': nid, 'bought': False, 'login_days': 0, 'already_fetched': [], 'group_id': gid, 'status': 0}
    d = _day_index(now, hour=4)
    days = sorted(set(int(x) for x in (np.get('login_days') or [d])))
    if d not in days:
        days.append(d)
    np['login_days'] = days
    return {
        'id': nid,
        'bought': True,
        'login_days': len(days),
        'already_fetched': [int(x) for x in (np.get('claimed_ids') or [])],
        'group_id': gid,
        'status': 1,
    }


def handle_novice_pack_reward(ws, req, now=None):
    now = int(now or time.time())
    nid, gid, rows = _novice_pack_meta()
    np = ws.get('novice_pack')
    target_id = int(req.get('u32') or 0)
    rewards = []
    changed = False
    if isinstance(np, dict) and np.get('bought'):
        snap = novice_pack_sync_payload(ws, now=now)
        claimed = set(int(x) for x in (np.get('claimed_ids') or []))
        for r in rows:
            rid = int(r['id'])
            if (target_id == 0 or rid == target_id) and rid not in claimed and int(r.get('day') or 1) <= snap['login_days']:
                claimed.add(rid)
                rewards.extend(_parse_rewards(r.get('reward'), keep_all_types=True))
                changed = True
        np['claimed_ids'] = sorted(claimed)
    merged = _merge_rewards(rewards)
    _record_cosmetic_rewards(ws, merged)
    return {
        'changed': changed,
        'rewards': merged,
        'sync_pb': pbcodec.encode('protocal.cs.NovicePackInfo', novice_pack_sync_payload(ws, now=now)),
        'rsp_pb': pbcodec.encode('protocal.cs.Rewards', {
            'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in merged],
            'src': 0,
        }),
    }


# ===== 1.8 本地模拟氪金（18034 PlayerMallCreatePayOrder / 18037 NonMallCreatePayOrder / 18048 Popup）=====

def _next_mall_seq(ws, key, start=10001):
    mall = ws.setdefault('mall', {})
    seq = int(mall.get(key) or start)
    mall[key] = seq + 1
    return seq


def handle_get_recharge_popup(ws):
    mall = ws.setdefault('mall', {})
    q = mall.setdefault('popup_queue', [])
    if q:
        popup = q.pop(0)
        return pbcodec.encode('protocal.cs.RechargePopupData', popup), True
    return pbcodec.encode('protocal.cs.RechargePopupData', {'popup_id': 0}), False


def handle_create_pay_order(ws, req, is_mall=False, now=None):
    """原生离线模拟氪金：无需二维码/外部 SDK，直接发货并回推 4294957297 关闭下单遮罩 + 18048 官方弹窗。

    支持：
      - 648 / 各档空晶充值（mall_recharge_diamond 2001..2006，含首充双倍）
      - 月卡（monthly_card 5001，+30 天并立得 300 赠空晶）
      - 游记通行证（4001 进阶 / 4002 豪华 +10 级 / 4003 升级豪华）
      - 商城直购礼包、初见礼包(20201)、皮肤/家私直购（mall_pay_goods）
    """
    _ensure_tables()
    now = int(now or time.time())
    mall = ws.setdefault('mall', {})
    cnt = max(1, min(100, int(req.get('buy_count') or 1)))
    pay_shop_id = int(req.get('pay_shop_id') or 0)
    pay_goods_id = int(req.get('pay_goods_id') or 0)
    sdk_id = int(req.get('purchase_sdk_id') or 0)

    pay_row = _MALL_PAY_GOODS.get(pay_goods_id) if is_mall else None
    if is_mall and pay_row:
        sdk_id = int(pay_row.get('purchaseSdkID') or sdk_id)

    order_id = _next_mall_seq(ws, 'next_order_id', start=900001)
    popup_id = _next_mall_seq(ws, 'next_popup_id', start=1)
    rewards = []
    extra_pkts = []
    popup = None

    bp_adv = _mall_game_int('BATTLEPASS_PURCHASE_SDK_ID_ADV', 4001)
    bp_lux = _mall_game_int('BATTLEPASS_PURCHASE_SDK_ID_LUXURY', 4002)
    bp_up = _mall_game_int('BATTLEPASS_PURCHASE_SDK_ID_UP', 4003)

    if (not is_mall) and sdk_id in (bp_adv, bp_lux, bp_up):
        # ---- 通行证进阶 / 豪华 / 升级 ----
        import activity_sys
        bp = activity_sys._ensure_battle_pass(ws, now=now)
        bp_conf = activity_sys._BP_CONF or {}
        first_paid = int(bp.get('pay_state') or 0) == 0
        is_lux = sdk_id in (bp_lux, bp_up)
        add_lv = int(bp_conf.get('luxuryLevelReward') or 10) if is_lux else 0
        max_lv = max(activity_sys._BP_REWARDS.keys()) if activity_sys._BP_REWARDS else 70
        up_lv = min(add_lv, max(0, max_lv - int(bp['level'])))
        bp['level'] = int(bp['level']) + up_lv
        bp['pay_state'] = 2 if is_lux else max(1, int(bp.get('pay_state') or 0))
        if first_paid:
            rewards.extend(_parse_rewards(bp_conf.get('advancedReward'), keep_all_types=True))
        if is_lux:
            rewards.extend(_parse_rewards(bp_conf.get('luxuryReward'), keep_all_types=True))
        rewards = _merge_rewards(rewards)
        _record_cosmetic_rewards(ws, rewards)
        bp_rwd_dict = {
            'rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rewards], 'src': 0},
            'up_level': up_lv,
        }
        extra_pkts.append((18005, activity_sys._bp_level_exp_pb(bp)))
        extra_pkts.append((18008, pbcodec.encode('protocal.cs.SCBattlePassPayRewards', bp_rwd_dict)))
        popup = {'popup_id': popup_id, 'pay_source': 0, 'purchase_sdk_id': sdk_id, 'battlepass_data': bp_rwd_dict}

    elif sdk_id in _MONTHLY_CARDS:
        # ---- 月卡（5001）----
        mc_cfg = _MONTHLY_CARDS[sdk_id]
        prev = ws.get('monthly_card') or {}
        prev_end = int(prev.get('end_time') or 0)
        is_first = prev_end <= now
        new_end = max(now, prev_end) + int(mc_cfg.get('day') or 30) * 86400 * cnt
        rewards = _merge_rewards([
            {'itemtype': r['itemtype'], 'itemid': r['itemid'], 'itemnum': r['itemnum'] * cnt}
            for r in _parse_rewards(mc_cfg.get('reward'), keep_all_types=True)
        ])
        ws['monthly_card'] = {
            'config_id': int(mc_cfg.get('id') or sdk_id),
            'purchase_sdk_id': int(mc_cfg.get('purchaseSdkID') or sdk_id),
            'end_time': new_end,
            'claim_until': int(prev.get('claim_until') or 0),
        }
        extra_pkts.append((18020, pbcodec.encode('protocal.cs.SCMonthlyCardInfoSync', monthly_card_sync_payload(ws, is_first=is_first))))
        popup = {
            'popup_id': popup_id, 'pay_source': 0, 'purchase_sdk_id': sdk_id,
            'monthly_card_data': {
                'rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rewards], 'src': 0},
            },
        }

    elif sdk_id in _MALL_RECHARGE:
        # ---- 648 / 各档空晶充值（2001..2006）----
        rc = _MALL_RECHARGE[sdk_id]
        recs = mall.setdefault('recharges', [])
        rec = next((x for x in recs if int(x.get('purchase_sdk_id') or 0) == sdk_id), None)
        first = rec is None
        base = int(rc.get('rechargeDiamondNum') or 0) * cnt
        first_bonus = int(rc.get('firstRechargeBonus') or 0) if first else 0
        norm_bonus = int(rc.get('rechargeBonus') or 0) * (cnt - (1 if first else 0))
        total_bonus = first_bonus + norm_bonus
        rewards = [{'itemtype': 10, 'itemid': 901, 'itemnum': base}]
        if total_bonus > 0:
            rewards.append({'itemtype': 10, 'itemid': 902, 'itemnum': total_bonus})
        if rec is None:
            rec = {'purchase_sdk_id': sdk_id, 'first_recharge_time': now, 'count': cnt}
            recs.append(rec)
        else:
            rec['count'] = int(rec.get('count') or 1) + cnt
        rc_ntf = {
            'purchase_sdk_id': sdk_id,
            'buy_count': cnt,
            'recharge_diamond_num': base,
            'first_recharge_bonus': first_bonus,
            'recharge_bonus': norm_bonus,
            'rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rewards], 'src': 0},
            'first_recharge_time': int(rec['first_recharge_time']),
        }
        extra_pkts.append((18043, pbcodec.encode('protocal.cs.SCPlayerMallGetRechargeDiamond', rc_ntf)))
        popup = {'popup_id': popup_id, 'pay_source': 0, 'purchase_sdk_id': sdk_id, 'recharge_diamond': rc_ntf}

    else:
        # ---- 商城直购礼包 / 初见礼包(20201) / 直购皮肤 ----
        if not pay_row and sdk_id:
            pay_row = next((r for r in _MALL_PAY_GOODS.values() if int(r.get('purchaseSdkID') or 0) == sdk_id), None)
            if pay_row:
                pay_goods_id = int(pay_row['goodsId'])
        if not pay_shop_id and pay_goods_id:
            for sid_k, sh in _MALL_SHOPS.items():
                if str(pay_goods_id) in str(sh.get('goodsListPurchase') or '').split('|'):
                    pay_shop_id = sid_k
                    break
        if pay_row:
            raw_rwds = [{'itemtype': r['itemtype'], 'itemid': r['itemid'], 'itemnum': r['itemnum'] * cnt}
                        for r in _parse_rewards(pay_row.get('item'), keep_all_types=True)]
            rewards = _merge_rewards(_expand_auto_open(raw_rwds, bool(int(pay_row.get('autoOpen') or 0))))
            _record_cosmetic_rewards(ws, rewards)
            purchases = mall.setdefault('purchases', {})
            pkey = 'pay:%d' % pay_goods_id
            purchases[pkey] = {'count': int((purchases.get(pkey) or {}).get('count') or 0) + cnt, 'time': now}
            # 若为初见礼包(shop 202 / goods 20201)，激活 NovicePackInfo
            if pay_shop_id == 202 or pay_goods_id == 20201:
                nid, gid, _ = _novice_pack_meta()
                ws['novice_pack'] = {
                    'id': nid, 'group_id': gid, 'bought': True,
                    'login_days': [_day_index(now, hour=4)], 'claimed_ids': [],
                }
                extra_pkts.append((18040, pbcodec.encode('protocal.cs.NovicePackInfo', novice_pack_sync_payload(ws, now=now))))
            gift_ntf = {
                'pay_shop_id': pay_shop_id,
                'pay_goods_id': pay_goods_id,
                'pay_rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r['itemtype']} for r in rewards], 'src': 0},
                'is_oversold': False,
                'order_id': order_id,
                'send_type': 0,
            }
            extra_pkts.append((18036, pbcodec.encode('protocal.cs.SCPlayerMallPaySuccessNtf', gift_ntf)))
            popup = {'popup_id': popup_id, 'pay_source': 0, 'purchase_sdk_id': sdk_id, 'mall_data': gift_ntf}
        elif sdk_id in _PURCHASE_SDK:
            rewards = _merge_rewards(_parse_rewards(_PURCHASE_SDK[sdk_id].get('repeatPurchase'), keep_all_types=True))
            _record_cosmetic_rewards(ws, rewards)

    # 构造 18035 / 18038 回调哨兵通知（errcode=4294957297 关闭下单遮罩，不拉起 SDK 支付二维码）
    # [R31] 若奖励包含装扮/皮肤/载具/家私，先推所有权同步包（11901/6549/9790/6592+10006/6102）再推结算通知
    order_pkts = list(cosmetic_sync_packets_for_rewards(ws, rewards))
    if is_mall:
        order_pkts.append((18035, pbcodec.encode('protocal.cs.SCPlayerMallCreatePayOrderNtf', {
            'errcode': OFFLINE_PAY_CALLBACK_ERR,
            'pay_shop_id': pay_shop_id,
            'pay_goods_id': pay_goods_id,
            'buy_count': cnt,
            'purchase_sdk_id': 0,
            'purchase_sdk_item': 'azur-offline',
            'order_id': order_id,
            'ext_info': 'offline-simulated',
        })))
    else:
        order_pkts.append((18038, pbcodec.encode('protocal.cs.SCNonMallCreatePayOrderNtf', {
            'errcode': OFFLINE_PAY_CALLBACK_ERR,
            'order_id': order_id,
            'purchase_sdk_id': 0,
            'purchase_sdk_item': 'azur-offline',
            'ext_info': 'offline-simulated',
            'buy_count': cnt,
        })))

    order_pkts.extend(extra_pkts)

    if not is_mall:
        order_pkts.append((18039, pbcodec.encode('protocal.cs.SCPlayerNoMallPaySuccessNtf', {
            'purchase_sdk_id': sdk_id,
            'is_oversold': False,
            'order_id': order_id,
            'send_type': 0,
        })))

    if popup is not None:
        # 立即推送 18048 RechargePopupData（客户端 18048 监听器弹出官方结算恭喜获得界面）
        order_pkts.append((18048, pbcodec.encode('protocal.cs.RechargePopupData', popup)))

    return {
        'ok': bool(rewards or popup or extra_pkts),
        'sdk_id': sdk_id,
        'rewards': rewards,
        'push_pkts': order_pkts,
    }


# ===== 2. OB1.0 邮箱系统 V2（5900..5909）=====

def _ensure_claim_id(raw_cid):
    if isinstance(raw_cid, bytes) and len(raw_cid) == 16:
        return raw_cid
    return os.urandom(16)


def _ensure_mailbox(ws, now=None):
    now = int(now or time.time())
    mb = ws.get('mailbox')
    if not isinstance(mb, dict) or not isinstance(mb.get('mails'), list):
        mb = {
            'version': 1,
            'next_id': 10003,
            'mails': [
                {
                    'mail_id': 10001,
                    'create_time': now,
                    'visible_time': now,
                    'expire_time': now + 90 * 86400,
                    'sender': '星原旅谣私服管理处',
                    'title': '欢迎来到蓝色星原：旅谣测试服',
                    'content': '邮箱系统已全面接入 OB1.0 协议，支持阅读、收藏、单领、一键领取与删除。附赠一份开拓补给请查收！',
                    'rewards': [
                        {'itemtype': 10, 'itemid': 1, 'itemnum': 1600},
                        {'itemtype': 10, 'itemid': 2, 'itemnum': 50000},
                        {'itemtype': 3, 'itemid': 501001, 'itemnum': 10},
                    ],
                    'read': False,
                    'claimed': False,
                    'favorite': False,
                    'category': 2,
                },
                {
                    'mail_id': 10002,
                    'create_time': now,
                    'visible_time': now,
                    'expire_time': now + 90 * 86400,
                    'sender': '奇波协会',
                    'title': '星结卡与奇波养成测试补给',
                    'content': '附赠高级星结卡与奇波经验材料，祝你在普罗米利亚探索愉快！',
                    'rewards': [
                        {'itemtype': 3, 'itemid': 1000005, 'itemnum': 10},
                        {'itemtype': 3, 'itemid': 1000091, 'itemnum': 3},
                        {'itemtype': 3, 'itemid': 400002, 'itemnum': 20},
                    ],
                    'read': False,
                    'claimed': False,
                    'favorite': False,
                    'category': 3,
                },
            ],
        }
        ws['mailbox'] = mb
    return mb


def _mail_view_dict(m):
    rwds = [{'itemid': int(r['itemid']), 'itemnum': int(r['itemnum']), 'itemtype': int(r.get('itemtype') or 3)}
            for r in (m.get('rewards') or [])]
    return {
        'mail_id': int(m['mail_id']),
        'create_time': int(m.get('create_time') or 0),
        'sender_id': str(m.get('sender') or 'System').encode('utf-8'),
        'template_id': int(m.get('template_id') or 0),
        'title': str(m.get('title') or '').encode('utf-8'),
        'content': str(m.get('content') or '').encode('utf-8'),
        'reward': {'rewards': rwds},
        'visible_time': int(m.get('visible_time') or m.get('create_time') or 0),
        'expire_time': int(m.get('expire_time') or 0),
        'read': bool(m.get('read')),
        'claimed': bool(m.get('claimed')),
        'favorite': bool(m.get('favorite')),
        'category': int(m.get('category') or 2),
    }


def _mailbox_summary(mb):
    mails = [m for m in mb['mails'] if not m.get('deleted')]
    unread = sum(1 for m in mails if (not m.get('read')) or ((not m.get('claimed')) and bool(m.get('rewards'))))
    fav = sum(1 for m in mails if m.get('favorite'))
    unclaimed = sum(1 for m in mails if (not m.get('claimed')) and bool(m.get('rewards')))
    return {
        'total_visible_count': len(mails),
        'unread_count': unread,
        'favorite_count': fav,
        'mailbox_version': int(mb.get('version') or 1),
        'unclaimed_reward_mail_count': unclaimed,
    }


def _bump_delta(mb, changes):
    base = int(mb.get('version') or 1)
    nxt = base + 1 if changes else base
    mb['version'] = nxt
    return {
        'base_version': base,
        'mailbox_version': nxt,
        'summary': _mailbox_summary(mb),
        'changes': changes,
        'reset_required': False,
    }


def _delta_push_pb(delta):
    return pbcodec.encode('protocal.cs.SCMailboxDelta', {'delta': delta, 'capacity_full_notice': False})


def handle_mail_summary(ws):
    mb = _ensure_mailbox(ws)
    return pbcodec.encode('protocal.cs.SCGetMailboxSummary', {
        'summary': _mailbox_summary(mb),
        'code': 0,
    })


def handle_mail_list(ws, req):
    mb = _ensure_mailbox(ws)
    ltype = int(req.get('list_type') or 1)
    mails = [m for m in mb['mails'] if not m.get('deleted')]
    if ltype == 2:
        mails = [m for m in mails if (not m.get('read')) or ((not m.get('claimed')) and bool(m.get('rewards')))]
    elif ltype == 3:
        mails = [m for m in mails if m.get('favorite')]
    mails.sort(key=lambda m: (
        -(1 if ((not m.get('read')) or ((not m.get('claimed')) and bool(m.get('rewards')))) else 0),
        -(1 if m.get('favorite') else 0),
        -int(m.get('create_time') or 0),
        -int(m['mail_id']),
    ))
    return pbcodec.encode('protocal.cs.SCListMails', {
        'mails': [_mail_view_dict(m) for m in mails],
        'cursor': b'',
        'has_more': False,
        'mailbox_version': int(mb.get('version') or 1),
        'summary': _mailbox_summary(mb),
        'code': 0,
    })


def handle_mail_sync(ws, req):
    mb = _ensure_mailbox(ws)
    ver = int(mb.get('version') or 1)
    since = int(req.get('since_version') or 0)
    deltas = []
    if since < ver:
        changes = [{'type': 1, 'mail_id': int(m['mail_id']), 'mail': _mail_view_dict(m)}
                   for m in mb['mails'] if not m.get('deleted')]
        deltas.append({
            'base_version': since, 'mailbox_version': ver,
            'summary': _mailbox_summary(mb), 'changes': changes, 'reset_required': False,
        })
    return pbcodec.encode('protocal.cs.SCSyncMailbox', {
        'deltas': deltas, 'last_version': ver, 'has_more': False, 'mailbox_version': ver, 'code': 0,
    })


def handle_mail_read(ws, req):
    mb = _ensure_mailbox(ws)
    mid_m = int(req.get('mail_id') or 0)
    target = next((m for m in mb['mails'] if int(m['mail_id']) == mid_m and not m.get('deleted')), None)
    if not target:
        return pbcodec.encode('protocal.cs.SCMailRead', {
            'result': {'mail_id': mid_m, 'code': 4}, 'code': 4,
        }), False, None
    changed = not target.get('read')
    target['read'] = True
    changes = [{'type': 1, 'mail_id': mid_m, 'mail': _mail_view_dict(target)}] if changed else []
    delta = _bump_delta(mb, changes)
    return pbcodec.encode('protocal.cs.SCMailRead', {
        'result': {'mail_id': mid_m, 'code': 0}, 'delta': delta, 'code': 0,
    }), changed, (_delta_push_pb(delta) if changed else None)


def handle_mail_favorite(ws, req):
    mb = _ensure_mailbox(ws)
    mid_m = int(req.get('mail_id') or 0)
    fav = bool(req.get('favorite'))
    target = next((m for m in mb['mails'] if int(m['mail_id']) == mid_m and not m.get('deleted')), None)
    if not target:
        return pbcodec.encode('protocal.cs.SCMailFavorite', {
            'result': {'mail_id': mid_m, 'code': 4}, 'code': 4,
        }), False, None
    changed = bool(target.get('favorite')) != fav
    target['favorite'] = fav
    changes = [{'type': 1, 'mail_id': mid_m, 'mail': _mail_view_dict(target)}] if changed else []
    delta = _bump_delta(mb, changes)
    return pbcodec.encode('protocal.cs.SCMailFavorite', {
        'result': {'mail_id': mid_m, 'code': 0}, 'delta': delta, 'code': 0,
    }), changed, (_delta_push_pb(delta) if changed else None)


def handle_mail_claim(ws, req):
    mb = _ensure_mailbox(ws)
    targets = req.get('mails') or []
    results = []
    changes = []
    all_rwds = []
    for t in targets:
        mid_m = int((t.get('mail_id') if isinstance(t, dict) else t) or 0)
        # [R29] 1.0 客户端 MergeClaimResults 强校验 claim_id 必须为精确 16 字节
        cid = _ensure_claim_id(t.get('claim_id') if isinstance(t, dict) else b'')
        m = next((x for x in mb['mails'] if int(x['mail_id']) == mid_m and not x.get('deleted')), None)
        if not m:
            results.append({'mail_id': mid_m, 'claim_id': cid, 'code': 4, 'status': 4})
            continue
        if m.get('claimed') or not m.get('rewards'):
            results.append({'mail_id': mid_m, 'claim_id': cid, 'code': 15, 'status': 4})
            continue
        rwds = [dict(r) for r in m.get('rewards') or []]
        all_rwds.extend(rwds)
        m['read'] = True
        m['claimed'] = True
        changes.append({'type': 1, 'mail_id': mid_m, 'mail': _mail_view_dict(m)})
        results.append({
            'mail_id': mid_m, 'claim_id': cid, 'code': 0, 'status': 3,
            'rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r.get('itemtype', 3)} for r in rwds]},
        })
    delta = _bump_delta(mb, changes)
    rsp_pb = pbcodec.encode('protocal.cs.SCMailClaim', {
        'results': results, 'delta': delta, 'code': 0 if changes else 15,
    })
    return {
        'rewards': all_rwds,
        'changed': bool(changes),
        'delta_pb': _delta_push_pb(delta) if changes else None,
        'rsp_pb': rsp_pb,
    }


def handle_mail_claim_all(ws, req):
    mb = _ensure_mailbox(ws)
    rseq = int(req.get('request_seq') or 1)
    op_id = str(uuid.uuid4())
    results = []
    changes = []
    all_rwds = []
    for m in mb['mails']:
        if m.get('deleted') or m.get('claimed') or not m.get('rewards'):
            continue
        mid_m = int(m['mail_id'])
        rwds = [dict(r) for r in m.get('rewards') or []]
        all_rwds.extend(rwds)
        m['read'] = True
        m['claimed'] = True
        changes.append({'type': 1, 'mail_id': mid_m, 'mail': _mail_view_dict(m)})
        results.append({
            'mail_id': mid_m, 'claim_id': os.urandom(16), 'code': 0, 'status': 3,
            'rewards': {'rewards': [{'itemid': r['itemid'], 'itemnum': r['itemnum'], 'itemtype': r.get('itemtype', 3)} for r in rwds]},
        })
    delta = _bump_delta(mb, changes)
    # [R29] 对齐 mailbox.js:433：5908 回 state=1 (Running)，随后 5909 推 state=2 (Finished) + 5907 delta
    pb_5908 = pbcodec.encode('protocal.cs.SCStartMailClaimAll', {
        'request_seq': rseq, 'operation_id': op_id, 'state': 1, 'code': 0,
    })
    pb_5909 = pbcodec.encode('protocal.cs.SCMailClaimAllUpdate', {
        'operation_id': op_id, 'update_seq': 1, 'state': 2,
        'results': results, 'skipped_results': [], 'delta': delta,
        'summary_code': 0 if results else 15, 'has_pending': False,
    })
    return {
        'rewards': all_rwds,
        'changed': bool(changes),
        'delta_pb': _delta_push_pb(delta) if changes else None,
        'pb_5908': pb_5908,
        'pb_5909': pb_5909,
    }


def handle_mail_delete(ws, req):
    mb = _ensure_mailbox(ws)
    sel = int(req.get('selector') or 1)
    ids = req.get('mail_ids') or []
    if isinstance(ids, int):
        ids = [ids]
    id_set = {int(x) for x in ids if int(x or 0) > 0}
    results = []
    changes = []
    for m in mb['mails']:
        if m.get('deleted'):
            continue
        mid_m = int(m['mail_id'])
        if sel == 1 and mid_m not in id_set:
            continue
        if m.get('favorite') or (not m.get('read')) or (bool(m.get('rewards')) and not m.get('claimed')):
            if sel == 1:
                results.append({'mail_id': mid_m, 'code': 5})
            continue
        m['deleted'] = True
        results.append({'mail_id': mid_m, 'code': 0})
        changes.append({'type': 2, 'mail_id': mid_m})
    mb['mails'] = [m for m in mb['mails'] if not m.get('deleted')]
    delta = _bump_delta(mb, changes)
    rsp_pb = pbcodec.encode('protocal.cs.SCMailDelete', {
        'results': results, 'delta': delta, 'code': 0, 'has_more': False,
    })
    return {
        'changed': bool(changes),
        'delta_pb': _delta_push_pb(delta) if changes else None,
        'rsp_pb': rsp_pb,
    }

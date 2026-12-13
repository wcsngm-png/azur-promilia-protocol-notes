# -*- coding: utf-8 -*-
"""[R19] 测试账号进度持久化（work/server/data/save_<pid>.json）。

保存与恢复：
  - 英雄列表（等级/经验/突破阶/符文槽/星赐/突破奖励掩码/技能等级/装备奇波）
  - 奇波列表与小屋（等级/经验/源脉注能/资质/固有技能/好感/锁/坐骑轮盘槽/进化）
  - 角色编队、奇波对决编队、解谜/道具轮盘、零食袋、坐骑鞍具与当前坐骑
  - 背包道具、货币、商店限购、已解锁传送点
  - 当前地图与最后所在大世界坐标/朝向/区域（重启后从上次位置继续）

受环境变量 AZUR_PERSIST_SAVE=1（默认开）控制；删除对应 save_<pid>.json 即可重置为 1 级新档。
"""
import copy
import json
import os
import time

DATA_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data')
SCHEMA_VERSION = 1


def enabled():
    return str(os.environ.get('AZUR_PERSIST_SAVE', '1')).strip() not in ('', '0', 'false', 'False')


def save_path(pid):
    base = os.environ.get('AZUR_SAVE_DIR') or DATA_DIR
    return os.path.join(base, 'save_%d.json' % int(pid))


def _to_json_safe(obj):
    if isinstance(obj, bytes):
        return {'__b__': obj.decode('utf-8', errors='replace')}
    if isinstance(obj, dict):
        return {str(k): _to_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [_to_json_safe(x) for x in obj]
    if isinstance(obj, set):
        return sorted(_to_json_safe(x) for x in obj)
    return obj


def _from_json_safe(obj):
    if isinstance(obj, dict):
        if len(obj) == 1 and '__b__' in obj and isinstance(obj['__b__'], str):
            return obj['__b__'].encode('utf-8')
        return {k: _from_json_safe(v) for k, v in obj.items()}
    if isinstance(obj, list):
        return [_from_json_safe(x) for x in obj]
    return obj


def _int_key_dict(d):
    out = {}
    if isinstance(d, dict):
        for k, v in d.items():
            try:
                out[int(k)] = v
            except Exception:
                pass
    return out


def save_world_state(pid, ws):
    """将 WORLD_STATE 中属于 pid 的持久字段原子落盘。"""
    if not enabled() or not isinstance(ws, dict):
        return False
    pid = int(pid)
    snap = {
        'version': SCHEMA_VERSION,
        'pid': pid,
        'saved_at': int(time.time()),
    }
    if ws.get('heroes_pid') == pid and ws.get('heroes'):
        snap['heroes'] = _to_json_safe(ws['heroes'])
    if ws.get('pets_pid') == pid and ws.get('pets'):
        snap['pets'] = _to_json_safe(ws['pets'])
    if ws.get('pboxes_pid') == pid and ws.get('pet_boxes'):
        snap['pet_boxes'] = _to_json_safe(ws['pet_boxes'])
    if ws.get('gmgrs_pid') == pid and ws.get('group_mgrs'):
        snap['group_mgrs'] = _to_json_safe(ws['group_mgrs'])
    if ws.get('kibo_duel_pid') == pid and ws.get('kibo_duel_groups'):
        snap['kibo_duel_groups'] = _to_json_safe(ws['kibo_duel_groups'])
        snap['kibo_duel_slot'] = int(ws.get('kibo_duel_slot') or 1)
    if ws.get('roulettes_pid') == pid and ws.get('roulettes') is not None:
        snap['roulettes'] = _to_json_safe(ws['roulettes'])
    if ws.get('snack_pid') == pid and ws.get('snack_bags') is not None:
        snap['snack_bags'] = _to_json_safe(ws['snack_bags'])
    if ws.get('mount_pid') == pid and ws.get('mount_state'):
        snap['mount_state'] = _to_json_safe(ws['mount_state'])
    if ws.get('bag_pid') == pid and ws.get('bag_items') is not None:
        snap['bag_items'] = _to_json_safe([it for it in ws['bag_items'] if int(it.get('itemnum') or 0) > 0])
    if ws.get('bag_pid') == pid and ws.get('currencies') is not None:
        snap['currencies'] = {str(int(k)): int(v) for k, v in ws['currencies'].items()}
    if ws.get('souls_pid') == pid and ws.get('soulessences') is not None:
        snap['soulessences'] = _to_json_safe(ws['soulessences'])
    if ws.get('orns_pid') == pid and ws.get('ornaments') is not None:
        snap['ornaments'] = _to_json_safe(ws['ornaments'])
        snap['smelt_num'] = int(ws.get('smelt_num') or 0)
    if ws.get('equip_mats_seeded'):
        snap['equip_mats_seeded'] = True
    if ws.get('gacha_tickets_seeded'):
        snap['gacha_tickets_seeded'] = True
    if ws.get('gacha_pid') == pid and isinstance(ws.get('gacha'), dict):
        snap['gacha'] = _to_json_safe(ws['gacha'])
    if isinstance(ws.get('hero_acq_counts'), dict) and ws['hero_acq_counts']:
        snap['hero_acq_counts'] = {str(int(k)): int(v) for k, v in ws['hero_acq_counts'].items() if int(v) > 0}
    if ws.get('playable_finishes'):
        snap['playable_finishes'] = _to_json_safe(ws['playable_finishes'])
    if ws.get('playable_stage_claims'):
        snap['playable_stage_claims'] = _to_json_safe(ws['playable_stage_claims'])
    if ws.get('playable_score_claims'):
        snap['playable_score_claims'] = {str(int(k)): int(v) for k, v in ws['playable_score_claims'].items()}
    if isinstance(ws.get('world_objects'), dict) and ws['world_objects']:
        snap['world_objects'] = _to_json_safe(ws['world_objects'])
    if isinstance(ws.get('boss_first_chests'), dict) and ws['boss_first_chests']:
        snap['boss_first_chests'] = _to_json_safe(ws['boss_first_chests'])
    if isinstance(ws.get('world_collections'), dict) and ws['world_collections']:
        snap['world_collections'] = _to_json_safe(ws['world_collections'])
    if isinstance(ws.get('playable_saves'), dict) and ws['playable_saves']:
        snap['playable_saves'] = _to_json_safe(ws['playable_saves'])
    if isinstance(ws.get('astraxiom'), dict) and ws['astraxiom']:
        snap['astraxiom'] = _to_json_safe(ws['astraxiom'])
    if ws.get('r27_mats_seeded'):
        snap['r27_mats_seeded'] = True
    # [R28/R29/R32/R33] 奇波图鉴/世界难度/探索/体力/轮播背景/商城/月卡/初见/装扮/邮箱/活跃度/通行证/成就/旅途/F2活动/F3委托持久化
    for _k28 in ('pet_handbook', 'pet_eggs', 'release_ledgers', 'world_diff_lv',
                 'world_diff_redpoints', 'exploration', 'stamina_ts', 'stamina_buy',
                 'esc_background', 'mall', 'monthly_card', 'novice_pack', 'unlocked_cosmetics',
                 'vehicles', 'next_vehicle_seq', 'profile', 'entrust',
                 'mailbox', 'daily_active', 'battle_pass', 'achievements', 'journey', 'f2_activities'):
        if ws.get(_k28) is not None and ws.get(_k28) != {} and ws.get(_k28) != []:
            snap[_k28] = _to_json_safe(ws[_k28])
    if ws.get('shop_pid') == pid and ws.get('shop_purchases'):
        snap['shop_purchases'] = {'%d:%d' % (int(k[0]), int(k[1])): int(v)
                                  for k, v in ws['shop_purchases'].items()}
    if ws.get('unlocked_points'):
        snap['unlocked_points'] = sorted(int(x) for x in ws['unlocked_points'])
    # [R33] 若玩家正处于副本中，存档始终写回进入副本前的大世界坐标与地图，防止重启后卡在副本场景内
    _eret = ws.get('entrust_run', {}).get('return_world') if isinstance(ws.get('entrust_run'), dict) else None
    if isinstance(_eret, dict) and _eret.get('map_id'):
        snap['map_id'] = int(_eret['map_id'])
        if isinstance(_eret.get('pos'), dict):
            snap['live_pos'] = {k: int(_eret['pos'].get(k) or 0) for k in ('x', 'y', 'z')}
            snap['live_angle'] = int(_eret.get('angle') or 0)
        if _eret.get('area_id'):
            snap['live_area_id'] = int(_eret['area_id'])
    else:
        if ws.get('map_id'):
            snap['map_id'] = int(ws['map_id'])
        if isinstance(ws.get('live_pos'), dict):
            snap['live_pos'] = {k: int(ws['live_pos'].get(k) or 0) for k in ('x', 'y', 'z')}
            snap['live_angle'] = int(ws.get('live_angle') or 0)
        if ws.get('live_area_id'):
            snap['live_area_id'] = int(ws['live_area_id'])
    if ws.get('default_catch_card'):
        snap['default_catch_card'] = int(ws['default_catch_card'])

    path = save_path(pid)
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        tmp = path + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(snap, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
        ws['_last_save_ts'] = time.time()
        return True
    except Exception as e:
        print('[save] 写入存档失败 pid=%d: %s' % (pid, str(e)[:80]), flush=True)
        return False


def load_world_state(pid, ws):
    """首次访问 pid 时从 save_<pid>.json 恢复状态进 WORLD_STATE。"""
    pid = int(pid)
    if ws.get('_save_loaded_pid') == pid:
        return False
    ws['_save_loaded_pid'] = pid
    if not enabled():
        return False
    path = save_path(pid)
    if not os.path.exists(path):
        return False
    try:
        with open(path, encoding='utf-8') as f:
            snap = json.load(f)
        if not isinstance(snap, dict):
            return False
        if snap.get('heroes'):
            ws['heroes'] = _from_json_safe(snap['heroes'])
            ws['heroes_pid'] = pid
        if snap.get('pets'):
            _loaded_pets = _from_json_safe(snap['pets'])
            # [R22] 清理旧版捉宠写入的 "奇波<数字>" 占位名，清空后客户端会自动显示官方本名（保留玩家自定义改名）
            import re as _re
            for _pt in _loaded_pets:
                if isinstance(_pt, dict) and _pt.get('catch_item'):
                    _pn = _pt.get('pet_name')
                    _ps = _pn.decode('utf-8', 'ignore') if isinstance(_pn, (bytes, bytearray)) else str(_pn or '')
                    if _re.fullmatch(r'\u5947\u6ce2\d+', _ps):
                        _pt['pet_name'] = b''
            ws['pets'] = _loaded_pets
            ws['pets_pid'] = pid
        if snap.get('pet_boxes'):
            ws['pet_boxes'] = _from_json_safe(snap['pet_boxes'])
            ws['pboxes_pid'] = pid
        if snap.get('group_mgrs'):
            ws['group_mgrs'] = _from_json_safe(snap['group_mgrs'])
            ws['gmgrs_pid'] = pid
        if snap.get('kibo_duel_groups'):
            ws['kibo_duel_groups'] = _int_key_dict(_from_json_safe(snap['kibo_duel_groups']))
            ws['kibo_duel_slot'] = int(snap.get('kibo_duel_slot') or 1)
            ws['kibo_duel_pid'] = pid
        if snap.get('roulettes') is not None:
            ws['roulettes'] = _int_key_dict(_from_json_safe(snap['roulettes']))
            ws['roulettes_pid'] = pid
        if snap.get('snack_bags') is not None:
            ws['snack_bags'] = _int_key_dict(_from_json_safe(snap['snack_bags']))
            ws['snack_pid'] = pid
        if snap.get('mount_state'):
            ws['mount_state'] = _from_json_safe(snap['mount_state'])
            ws['mount_pid'] = pid
        if snap.get('bag_items') is not None and snap.get('currencies') is not None:
            ws['bag_items'] = _from_json_safe(snap['bag_items'])
            ws['currencies'] = _int_key_dict(snap['currencies'])
            ws['bag_pid'] = pid
        if snap.get('soulessences') is not None:
            ws['soulessences'] = _from_json_safe(snap['soulessences'])
            ws['souls_pid'] = pid
        if snap.get('ornaments') is not None:
            ws['ornaments'] = _from_json_safe(snap['ornaments'])
            ws['smelt_num'] = int(snap.get('smelt_num') or 0)
            ws['orns_pid'] = pid
        if snap.get('equip_mats_seeded'):
            ws['equip_mats_seeded'] = True
        if snap.get('gacha_tickets_seeded'):
            ws['gacha_tickets_seeded'] = True
        if isinstance(snap.get('gacha'), dict):
            ws['gacha'] = _from_json_safe(snap['gacha'])
            ws['gacha_pid'] = pid
        if isinstance(snap.get('hero_acq_counts'), dict):
            ws['hero_acq_counts'] = _int_key_dict(snap['hero_acq_counts'])
        if snap.get('playable_finishes'):
            ws['playable_finishes'] = _int_key_dict(_from_json_safe(snap['playable_finishes']))
        if snap.get('playable_stage_claims'):
            ws['playable_stage_claims'] = _int_key_dict(_from_json_safe(snap['playable_stage_claims']))
        if snap.get('playable_score_claims'):
            ws['playable_score_claims'] = _int_key_dict(snap['playable_score_claims'])
        if isinstance(snap.get('world_objects'), dict):
            ws['world_objects'] = _from_json_safe(snap['world_objects'])
            _iobjs = ws.setdefault('interacted_objs', set())
            for _wk, _wrec in ws['world_objects'].items():
                if isinstance(_wrec, dict) and _wrec.get('complete') and _wrec.get('obj_id'):
                    _iobjs.add(int(_wrec['obj_id']))
        if isinstance(snap.get('boss_first_chests'), dict):
            ws['boss_first_chests'] = _int_key_dict(_from_json_safe(snap['boss_first_chests']))
        if isinstance(snap.get('world_collections'), dict):
            ws['world_collections'] = _int_key_dict(_from_json_safe(snap['world_collections']))
        if isinstance(snap.get('playable_saves'), dict):
            ws['playable_saves'] = _from_json_safe(snap['playable_saves'])
        if isinstance(snap.get('astraxiom'), dict):
            ws['astraxiom'] = _int_key_dict(_from_json_safe(snap['astraxiom']))
        if snap.get('r27_mats_seeded'):
            ws['r27_mats_seeded'] = True
        if isinstance(snap.get('pet_handbook'), dict):
            ws['pet_handbook'] = _int_key_dict(_from_json_safe(snap['pet_handbook']))
        if isinstance(snap.get('pet_eggs'), list):
            ws['pet_eggs'] = _from_json_safe(snap['pet_eggs'])
        if isinstance(snap.get('release_ledgers'), dict):
            ws['release_ledgers'] = _from_json_safe(snap['release_ledgers'])
        if snap.get('world_diff_lv'):
            ws['world_diff_lv'] = int(snap['world_diff_lv'])
        if isinstance(snap.get('world_diff_redpoints'), list):
            ws['world_diff_redpoints'] = [int(x) for x in snap['world_diff_redpoints']]
        if isinstance(snap.get('exploration'), dict):
            ws['exploration'] = _int_key_dict(_from_json_safe(snap['exploration']))
        if snap.get('stamina_ts'):
            ws['stamina_ts'] = int(snap['stamina_ts'])
        if isinstance(snap.get('stamina_buy'), dict):
            ws['stamina_buy'] = _from_json_safe(snap['stamina_buy'])
        if isinstance(snap.get('mall'), dict):
            ws['mall'] = _from_json_safe(snap['mall'])
        if isinstance(snap.get('mailbox'), dict):
            ws['mailbox'] = _from_json_safe(snap['mailbox'])
        if isinstance(snap.get('daily_active'), dict):
            ws['daily_active'] = _from_json_safe(snap['daily_active'])
        if isinstance(snap.get('battle_pass'), dict):
            ws['battle_pass'] = _from_json_safe(snap['battle_pass'])
        if isinstance(snap.get('achievements'), dict):
            ws['achievements'] = _from_json_safe(snap['achievements'])
        if isinstance(snap.get('journey'), dict):
            ws['journey'] = _from_json_safe(snap['journey'])
        if isinstance(snap.get('esc_background'), dict):
            ws['esc_background'] = _from_json_safe(snap['esc_background'])
        if isinstance(snap.get('monthly_card'), dict):
            ws['monthly_card'] = _from_json_safe(snap['monthly_card'])
        if isinstance(snap.get('novice_pack'), dict):
            ws['novice_pack'] = _from_json_safe(snap['novice_pack'])
        if isinstance(snap.get('unlocked_cosmetics'), dict):
            ws['unlocked_cosmetics'] = _from_json_safe(snap['unlocked_cosmetics'])
        if isinstance(snap.get('vehicles'), list):
            ws['vehicles'] = _from_json_safe(snap['vehicles'])
        if snap.get('next_vehicle_seq'):
            ws['next_vehicle_seq'] = int(snap['next_vehicle_seq'])
        if isinstance(snap.get('profile'), dict):
            ws['profile'] = _from_json_safe(snap['profile'])
        if isinstance(snap.get('entrust'), dict):
            ws['entrust'] = _from_json_safe(snap['entrust'])
        if isinstance(snap.get('f2_activities'), dict):
            ws['f2_activities'] = _from_json_safe(snap['f2_activities'])
        # 清理旧存档里指向占位符 wguid=1000 的无效引用（若仓库无 guid=1000）
        if ws.get('heroes'):
            _owned_sguids = {int(s.get('guid') or 0) for s in (ws.get('soulessences') or [])}
            for _h in ws['heroes']:
                if int(_h.get('wguid') or 0) == 1000 and 1000 not in _owned_sguids:
                    _h['wguid'] = 0
        if snap.get('shop_purchases'):
            sp = {}
            for k, v in snap['shop_purchases'].items():
                if ':' in str(k):
                    a, b = str(k).split(':', 1)
                    sp[(int(a), int(b))] = int(v)
            ws['shop_purchases'] = sp
            ws['shop_pid'] = pid
        if snap.get('unlocked_points'):
            ws['unlocked_points'] = {int(x) for x in snap['unlocked_points']}
        if snap.get('map_id'):
            ws['map_id'] = int(snap['map_id'])
        if isinstance(snap.get('live_pos'), dict):
            ws['live_pos'] = {k: int(snap['live_pos'].get(k) or 0) for k in ('x', 'y', 'z')}
            ws['live_angle'] = int(snap.get('live_angle') or 0)
        if snap.get('live_area_id'):
            ws['live_area_id'] = int(snap['live_area_id'])
        if snap.get('default_catch_card'):
            ws['default_catch_card'] = int(snap['default_catch_card'])
        print('[save] 已加载存档 %s (heroes=%d pets=%d bag=%d pts=%d pos=%s)'
              % (os.path.basename(path), len(ws.get('heroes') or []),
                 len(ws.get('pets') or []), len(ws.get('bag_items') or []),
                 len(ws.get('unlocked_points') or []), ws.get('live_pos')), flush=True)
        return True
    except Exception as e:
        print('[save] 加载存档失败 %s: %s' % (path, str(e)[:80]), flush=True)
        return False

"""把存档过滤成「苏丹亲眼看得见的局势」。

原则：只报苏丹在场的仪式（他自己就在某个卡槽里），而且只报那一场当面呈上的卡的公开名称。
不枚举手牌，不给任何 ID、标签、数值、卡池。拿不准就省略，不补断言。
"""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import settings  # noqa: E402
import sg_parse  # noqa: E402  宽松读游戏配置（注释、尾逗号、重复键）

SULTAN = 2000024
CONFIG = settings.GAME_CONFIG    # 读玩家自己装的游戏配置（卡名、仪式名）

# 审核过的「苏丹在场」仪式：仪式 ID → 苏丹所在的卡槽序号（0 起算）。没登记的仪式一律不报。
# 教学 5005101/5005102 苏丹在 s1；上朝 5001001 在 s2。
WITNESSED_RITES = {5005101: 0, 5005102: 0, 5001001: 1}

_names = {}
_types = {}


GRADES = {1: "岩石", 2: "青铜", 3: "白银", 4: "黄金"}


def _card_name(cid):
    if not _names:
        for k, v in sg_parse.load(os.path.join(CONFIG, "cards.json")).items():
            if isinstance(v, dict):
                name = v.get("name", "")
                if v.get("type") == "sudan":          # 苏丹卡配置里只叫「杀戮」，卡面叫「黄金杀戮卡」
                    name = f"{GRADES.get(v.get('rare'), '')}{name}卡"
                _names[int(k)] = name
                _types[int(k)] = v.get("type")
    return _names.get(int(cid), "")


def _rite_name(rid):
    return sg_parse.load(os.path.join(CONFIG, "rite", f"{rid}.json")).get("name", "")


def _witnessed(save):
    """本帧里苏丹在场、已展示、已开始的仪式：{仪式ID: 事实}。"""
    out = {}
    for r in save.get("rites", []):
        slot = WITNESSED_RITES.get(r.get("id"))
        cards = r.get("cards") or []
        if slot is None or not (r.get("is_show") and r.get("start")):
            continue
        if slot >= len(cards) or not cards[slot] or cards[slot].get("id") != SULTAN:
            continue
        shown = [c for i, c in enumerate(cards) if c and i != slot]
        fact = {"仪式": _rite_name(r["id"]), "状态": "已开始"}
        if shown:
            fact["当面选定的人"] = _card_name(shown[0]["id"])
        if len(shown) > 1:
            fact["当面展示的卡"] = _card_name(shown[1]["id"])
        out[r["id"]] = fact
    return out


def _given_sultan_cards(save):
    """苏丹卡是苏丹亲手发的，他当然知道发了哪张、期限还剩几天。卡池（还没抽到的）照旧不给。

    存档里苏丹卡的 life 是「已经过了几天」（发卡当天 0，每天 +1），期限是 sudan_card_init_life（这局 7）。
    还没完结的卡要么在大臣手上（cards[]），要么已经放进某个进行中的仪式槽里（rites[].cards[]，结算时才折断）；
    折断/完成的卡两边都不在了。放在哪个仪式里不告诉苏丹——那是大臣在做的事。
    （2026-11-08 修正：原先只看 cards[]，并把已过天数误当成剩余天数。）"""
    _card_name(0)    # 确保名称表已载入
    limit = int(save.get("sudan_card_init_life", 7) or 7)
    held = list(save.get("cards", []))
    for rite in save.get("rites", []):
        held += [c for c in (rite.get("cards") or []) if c]
    out, seen = [], set()
    for c in held:
        if _types.get(int(c.get("id", 0))) != "sudan" or c.get("uid") in seen:
            continue
        seen.add(c.get("uid"))
        left = max(0, limit - int(c.get("life", 0) or 0))
        out.append({"卡": _card_name(c["id"]), "期限还剩": f"{left} 天"})
    return out


def view(save, prev=None, order_status=None, favor=None, intel=None):
    """save：当前帧；prev：同一分支的上一帧（判断"已结束"要用）；
    order_status / favor / intel：由桥接按旨意日志核对过后传进来的人话，不从存档原值直接取。"""
    seen = []
    now = _witnessed(save)
    if prev is not None:
        before = _witnessed(prev)
        ended_now, ended_before = save.get("end_rites", {}), prev.get("end_rites", {})
        for rid, fact in before.items():
            if rid not in now and int(ended_now.get(str(rid), 0)) > int(ended_before.get(str(rid), 0)):
                seen.append(dict(fact, 状态="已结束"))
    seen += list(now.values())
    out = {"回合": save["round"]}
    given = _given_sultan_cards(save)
    if given:
        out["你给大臣的苏丹卡"] = given
    if seen:
        out["亲历"] = seen
    if order_status:
        out["旨意"] = order_status
    if favor is not None:
        out["宠信"] = favor
    if intel:
        out["密报"] = intel
    return out

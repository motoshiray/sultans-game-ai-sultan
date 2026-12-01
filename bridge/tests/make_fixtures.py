#!/usr/bin/env python3
"""生成测试用的合成数据（tests/fixtures/）：假的游戏配置和假存档，全是编的，不含任何原版内容或真存档。

  python3 tests/make_fixtures.py      重写 fixtures/

存档照游戏自己的写法：紧凑 JSON、中文原样 UTF-8、不转义。配置照原版的宽松写法：有注释、有重复键。
"""
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
FIX = os.path.join(HERE, "fixtures")

CARDS = {
    "2000024": {"id": 2000024, "name": "苏丹", "title": "", "text": "（测试用）", "type": "char", "rare": 4, "tag": {}},
    "2000001": {"id": 2000001, "name": "测试主角", "type": "char", "rare": 3, "tag": {"主角": 1}},
    "2000002": {"id": 2000002, "name": "维齐尔", "type": "char", "rare": 3, "tag": {}},
    "2000003": {"id": 2000003, "name": "宠妃", "type": "char", "rare": 2, "tag": {}},
    "2000029": {"id": 2000029, "name": "金币", "type": "item", "rare": 1, "tag": {}},
    "2010004": {"id": 2010004, "name": "杀戮", "type": "sudan", "rare": 4, "tag": {}},
    "2010006": {"id": 2010006, "name": "纵欲", "type": "sudan", "rare": 2, "tag": {}},
    "2010011": {"id": 2010011, "name": "奢靡", "type": "sudan", "rare": 3, "tag": {}},
}

# 假的上朝原版：有注释、有重复键（原版就这么写），settlement_prior 里有一条「原版」分支
COURT = """// 测试用的假上朝仪式（不是原版内容）
{
    "id": 5001001,
    "name": "权力的游戏",
    "text": "测试用的朝会。",
    "round_number": 1,
    "cards_slot": {
        "s1": { "guid": "00000000-0000-0000-0000-000000000001", "condition": { "type": "item" }, "text": "格子一" },
        "s2": { "guid": "00000000-0000-0000-0000-000000000002", "condition": { "is": 2000024 }, "text": "苏丹" }
    },
    "settlement_prior": [
        {
            "guid": "00000000-0000-0000-0000-0000000000a1",
            "condition": { "!s7.is": 1, "!s7.is": 2 },
            "result_title": "",
            "result_text": "原版的优先分支（测试用）",
            "result": {},
            "action": {}
        },
    ],
    "settlement": [],
}
"""

# 假的召见模板（生成脚本以它为底改出 5097611）
SUMMON_BASE = {
    "id": 5001014, "name": "测试底板", "text": "测试用的仪式。", "round_number": 1, "waiting_round": 0,
    "tips_text": ["底板提示一", "底板提示二"],
    "open_conditions": [{"condition": {"counter.7100003>=": 3}, "tips": "底板门槛"}],
    "cards_slot": {
        "s1": {"guid": "00000000-0000-0000-0000-0000000000b1", "condition": {"type": "char", "主角": 1}, "is_empty": 0, "text": "底板格子一"},
        "s2": {"guid": "00000000-0000-0000-0000-0000000000b2", "condition": {"type": "item", "cost.金币": 10}, "is_empty": 0, "text": "底板格子二"},
    },
    "settlement": [{"guid": "00000000-0000-0000-0000-0000000000b9", "condition": {}, "result_title": "", "result_text": "底板结算", "result": {}, "action": {}}],
    "settlement_extre": [{"guid": "00000000-0000-0000-0000-0000000000ba", "condition": {"金币": 1}, "result_text": "底板额外", "result": {}, "action": {}}],
}

RITES = {5005102: "黄金杀戮卡", 5006072: "测试用的长仪式"}


def card(cid, uid, **kw):
    return dict({"uid": uid, "id": cid, "count": 1, "life": 0, "tag": {}}, **kw)


def save(rnd, cards, rites, end_rites=None, name="测试大臣"):
    return {"configId": 1, "configVersion": 0, "name": name, "difficulty": 1, "round": rnd, "min_round": 0,
            "counter": {}, "cards": cards, "rites": rites, "end_rites": end_rites or {}, "sudan_card_init_life": 7}


def rite(rid, uid, cards, start=True, show=True, life=0):
    return {"uid": uid, "id": rid, "is_show": show, "start": start, "life": life, "cards": cards}


def saves():
    hand = [card(2000001, 1), card(2000002, 2), card(2000003, 3), card(2000029, 4, count=10)]
    return {
        # 第 1 天末：朝会进行中，苏丹坐在 s2（下标 1），宠妃上朝，呈上一张白银奢靡卡
        "round_1_end.json": save(1, hand, [rite(5001001, 100, [card(2000003, 3), card(2000024, 50), card(2010011, 60, life=1)])]),
        # 第 2 天开局：朝会结束了；苏丹发了一张黄金杀戮卡（已过 0 天）
        "round_2.json": save(2, hand + [card(2010004, 70)], [], end_rites={"5001001": 1}),
        # 第 2 天末：杀戮卡放进了它自己的仪式，苏丹在 s1（下标 0），维齐尔被当面选定
        "round_2_end.json": save(2, hand, [rite(5005102, 101, [card(2000024, 50), card(2000002, 2), card(2010004, 70)])],
                                 end_rites={"5001001": 1}),
        # 纵欲卡放在一个进行中的长仪式里（已过 2 天）
        "card_in_rite.json": save(7, hand, [rite(5006072, 102, [card(2000001, 1), card(2010006, 80, life=2)], show=False)]),
    }


def write(rel, text):
    path = os.path.join(FIX, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)


def main():
    write("config/cards.json", "// 测试用的假卡表\n" + json.dumps(CARDS, ensure_ascii=False, indent=1) + "\n")
    write("config/rite/5001001.json", COURT)
    write("config/rite/5001014.json", "// 测试用的假召见底板\n" + json.dumps(SUMMON_BASE, ensure_ascii=False, indent=1) + "\n")
    for rid, name in RITES.items():
        write(f"config/rite/{rid}.json", json.dumps({"id": rid, "name": name}, ensure_ascii=False) + "\n")
    for name, data in saves().items():
        write(f"saves/{name}", json.dumps(data, ensure_ascii=False, separators=(",", ":")))
    print("fixtures 已写好：", FIX)


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""用玩家自己电脑上装的《苏丹的游戏》生成 AI 苏丹 MOD。

本仓库不包含任何游戏原版内容。MOD 里需要改原版文件的地方（上朝、召见、眼线），都在这里
从你自己的游戏配置现场生成：读原版文件 → 只做下面列出的改动 → 写到输出目录 → 逐个核对。

  python3 mod/build_mod.py                 生成到 ./build/<mod_name>/
  python3 mod/build_mod.py --install       生成并装进游戏的 MOD 目录（覆盖同名 MOD）
  python3 mod/build_mod.py --game-config DIR --out DIR

生成内容：
  - 原创文件（mod/src/）：Info.json、事件 5397611–5397699、眼线抽签池 6097611–6097614
  - rite/5001001（上朝「权力的游戏」）：原版整份 + settlement_prior 开头插入 6 条赏罚分支，其余逐字节不动
  - rite/5097611（召见）：以原版 rite/5001014 为底，改名字、文字、等待回合、去掉门槛；结算只弹苏丹的话
  - 10 处原版分支的眼线钩子：只在指定分支的 action 里插一句 "loot":609761x，其余逐字节不动
  - cards.json（可选）：只覆盖苏丹本人 2000024 的名字、头衔、介绍（config 里设了才生成）
台词：先用 ~/.sultan_bridge/words.json（sultan.py say / words 写过的），没有就用默认句。
"""
import argparse
import json
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "bridge"))
import settings  # noqa: E402
import sg_parse  # noqa: E402

SRC = os.path.join(HERE, "src")
SUMMON_GUID = "7d1e5c2a-0b6f-4f3e-9a5d-c0005e3a0001"
COURT_CODES = (11, 12, 13, 21, 22, 23)
DEFAULT_COURT = {
    11: "你办事还算得力。这份内幕，拿去。",
    12: "赏你三枚金币。别让朕失望。",
    13: "近前来。这份东西，朕只给信得过的人。收好。",
    21: "外头有人在议论你，朕听见了。名声脏了，要你自己去洗。",
    22: "你的手伸得太长了。朕收回你一些分量，好让你记住这座宫殿是谁的。",
    23: "十枚金币，充入国库。别讨价还价。",
}
DEFAULT_SUMMON = "近前来。朕有话要当面问你。"

# 眼线：(文件, 分支所在数组, 下标, 分支 guid 或 None, 抽签池)。guid 用来在原文里定位那一个分支。
POOLS = (6097611, 6097612, 6097613, 6097614)
HOOKS = [
    ("rite/5000329", "settlement", 2, "71770dc4-3072-4f56-8d6a-e6d75d1cf8c5", 6097611),   # 私下用高阶谋反思潮
    ("rite/5000329", "settlement", 3, "8d0bb0dd-86aa-4ea2-a16f-ea61d89b6f02", 6097611),
    ("rite/5000688", "settlement", 2, "305dcf32-0169-4429-89f0-1c70d07318c1", 6097611),
    ("rite/5000688", "settlement", 3, "b705b71c-3a09-49b5-8d54-33f768cf65cf", 6097611),
    ("event/5320024", "case:op2", None, None, 6097612),                                    # 招来谗言、猜疑、猜忌
    ("event/5320025", "case:op2", None, None, 6097612),
    ("rite/5006580", "settlement", 1, "94d01066-a05d-47ca-ade5-2697e7c628db", 6097612),
    ("rite/5006584", "settlement", 1, "cff37b06-9bbd-47c8-ab1e-27a5c8c673aa", 6097612),
    ("rite/5006103", "settlement_extre", 2, "107235e6-a240-4d6f-8881-17d2be05a11c", 6097612),
    ("rite/5006139", "settlement_extre", 4, "f05b1916-bc17-4c4a-aeee-8315b3c3c783", 6097612),
    ("rite/5002006", "settlement", 1, "cf6f3216-7f38-4e76-aced-3236629c78d3", 6097613),   # 普通买书
    ("rite/5008197", "settlement", 0, "94b6f318-df4a-4cc9-8d29-673838615df8", 6097614),   # 普通帮闲
]


class BuildError(Exception):
    pass


def read_text(path):
    with open(path, encoding="utf-8-sig") as f:
        return f.read()


def load_words():
    try:
        with open(os.path.join(settings.STATE_DIR, "words.json"), encoding="utf-8") as f:
            w = json.load(f)
    except (OSError, ValueError):
        w = {}
    court = {c: (w.get("court") or {}).get(str(c)) or f"{settings.SULTAN_NAME}：{DEFAULT_COURT[c]}" for c in COURT_CODES}
    return court, w.get("summon") or DEFAULT_SUMMON


class Builder:
    def __init__(self, game_config, out):
        if not os.path.isdir(os.path.join(game_config, "rite")):
            raise BuildError(f"找不到游戏配置：{game_config}（应当有 rite/、event/、cards.json）。用 --game-config 指定。")
        self.cfg, self.out = game_config, out
        self.court_words, self.summon_words = load_words()

    def write(self, rel, text):
        path = os.path.join(self.out, rel)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)

    # ---- 原创文件 ----
    def originals(self):
        for root, _, files in os.walk(SRC):
            for name in files:
                if name.endswith(".jsonc"):
                    continue
                src = os.path.join(root, name)
                rel = os.path.relpath(src, SRC)
                text = read_text(src).replace("{{SULTAN}}", settings.SULTAN_NAME)
                if rel == "Info.json":
                    info = json.loads(text)
                    info["name"] = f"AI {settings.SULTAN_NAME}"
                    text = json.dumps(info, ensure_ascii=False, indent=2) + "\n"
                self.write(rel, text)

    # ---- 上朝 ----
    def court(self):
        rel = "config/rite/5001001.json"
        van = read_text(os.path.join(self.cfg, "rite", "5001001.json"))
        i = van.index('"settlement_prior"')
        j = van.index("[", i) + 1
        block = read_text(os.path.join(SRC, "court_branches.jsonc"))
        for code in COURT_CODES:
            block = block.replace("{{WORDS_%d}}" % code, json.dumps(self.court_words[code], ensure_ascii=False))
        if "{{WORDS_" in block:
            raise BuildError("上朝模板里还有没填的台词")
        text = van[:j] + block + van[j:]
        self.write(rel, "// AI 苏丹：由 mod/build_mod.py 从你的原版文件生成，只在 settlement_prior 开头插了 6 条赏罚分支。\n" + text)
        # 核对：剪掉插入块与原版逐字节一致；解析得了；前 6 条是我们的
        if text[:j] + text[j + len(block):] != van:
            raise BuildError("上朝：剪掉插入块后与原版不一致")
        prior = sg_parse.load(os.path.join(self.out, rel))["settlement_prior"]
        got = [p["condition"]["counter.7610001="] for p in prior[:6]]
        if got != list(COURT_CODES):
            raise BuildError(f"上朝：插入的分支顺序不对 {got}")
        return f"上朝：原版 + 6 条赏罚分支（原版 settlement_prior 共 {len(prior) - 6} 条，未改）"

    # ---- 召见 ----
    def summon(self):
        rite = sg_parse.load(os.path.join(self.cfg, "rite", "5001014.json"))
        slots = rite.get("cards_slot") or {}
        if not {"s1", "s2"} <= set(slots):
            raise BuildError("召见：原版 rite/5001014 的卡槽和预期不一样（游戏更新了？）")
        name = settings.SULTAN_NAME
        rite.update({
            "id": 5097611,
            "name": f"{name}召见",
            "text": f"{name}请你来宫廷一叙。",
            "waiting_round": 3,
            "tips_text": ["三回合内可前来。礼物随意。"],
            "open_conditions": [],
            "settlement_extre": [],
            "settlement": [{"guid": SUMMON_GUID, "condition": {}, "result_title": name,
                            "result_text": self.summon_words, "result": {}, "action": {}}],
        })
        s1, s2 = dict(slots["s1"]), dict(slots["s2"])
        s1.update({"guid": "50709e41-320a-4507-8763-b537be7c0dde", "text": "请亲自赴约。"})
        cond = {k: v for k, v in (s2.get("condition") or {}).items() if not k.startswith("cost.")}
        s2.update({"guid": "bc1296e9-4b2c-478b-980a-261fa5dba97f", "condition": cond, "is_empty": 1, "text": "可带一件礼物。"})
        rite["cards_slot"] = dict(slots, s1=s1, s2=s2)
        self.write("config/rite/5097611.json",
                   "// AI 苏丹：由 mod/build_mod.py 以你的原版 rite/5001014 为底生成；改名字文字、去门槛、等三回合，结算只弹苏丹的话。\n"
                   + json.dumps(rite, ensure_ascii=False, indent=2, default=_plain) + "\n")
        return "召见：以原版 rite/5001014 为底生成"

    # ---- 眼线 ----
    def informants(self):
        done = {}
        for rel, part, idx, guid, pool in HOOKS:
            path = os.path.join(self.cfg, rel + ".json")
            src = done.get(rel) or read_text(path)
            orig = sg_parse.load(path)
            if guid:
                branch = orig[part][idx]
                if branch.get("guid") != guid:
                    raise BuildError(f"眼线：{rel} 的 {part}[{idx}] 不是预期的分支（游戏更新了？）")
                if "loot" in (branch.get("action") or {}):
                    raise BuildError(f"眼线：{rel} 那条分支的 action 里已经有 loot")
                a = src.index('"action"', src.index(guid))
                src = _insert_after_brace(src, a, pool, empty=not branch.get("action"))
            else:
                if src.count('"case:op2"') != 1:
                    raise BuildError(f"眼线：{rel} 里 case:op2 不是唯一的")
                op2 = orig["settlement"][0]["action"]["case:op2"]
                if "loot" in op2:
                    raise BuildError(f"眼线：{rel} 的 op2 里已经有 loot")
                src = _insert_after_brace(src, src.index('"case:op2"'), pool, empty=not op2)
            done[rel] = src
        for rel, src in done.items():
            self.write(f"config/{rel}.json",
                       "// AI 苏丹：由 mod/build_mod.py 从你的原版同名文件生成，只在指定分支的 action 里加了 \"loot\":609761x（眼线抽签），其余未改。\n" + src)
            new = sg_parse.load(os.path.join(self.out, "config", rel + ".json"))
            old = sg_parse.load(os.path.join(self.cfg, rel + ".json"))
            strip = lambda d: {k: v for k, v in d.items() if not (k == "loot" and isinstance(v, int) and v in POOLS)}  # noqa: E731
            if json.loads(json.dumps(new, default=_plain), object_hook=strip) != json.loads(json.dumps(old, default=_plain)):
                raise BuildError(f"眼线：{rel} 除了眼线抽签之外还有别的不同")
        return f"眼线：{len(HOOKS)} 处分支、{len(done)} 个原版文件"

    # ---- 苏丹角色卡（可选）----
    def sultan_card(self):
        c = settings.CFG
        if c.get("sultan_name") == "苏丹" and not c.get("sultan_title") and not c.get("sultan_text"):
            return None
        cards = sg_parse.load(os.path.join(self.cfg, "cards.json"))
        card = dict(cards.get("2000024") or {})
        if not card:
            raise BuildError("cards.json 里找不到苏丹 2000024")
        card["name"] = c["sultan_name"]
        if c.get("sultan_title"):
            card["title"] = c["sultan_title"]
        if c.get("sultan_text"):
            card["text"] = c["sultan_text"]
        self.write("config/cards.json", "// AI 苏丹：只覆盖苏丹本人 2000024 的名字、头衔、介绍；由 mod/build_mod.py 从你的原版生成。\n"
                   + json.dumps({"2000024": card}, ensure_ascii=False, indent=2, default=_plain) + "\n")
        return f"苏丹角色卡：改名「{c['sultan_name']}」"


def _plain(o):
    """sg_parse 把重复键读成特殊列表；召见/角色卡里不应出现，出现就报错而不是悄悄写坏。"""
    raise BuildError(f"生成的 JSON 里出现了无法原样写出的结构：{type(o).__name__}（原版文件可能有重复键）")


def _insert_after_brace(text, pos, pool, empty):
    brace = text.index("{", pos)
    insert = f' "loot":{pool}' + ("" if empty else ",") + " // AI 苏丹：眼线抽签"
    return text[:brace + 1] + insert + "\n" + text[brace + 1:]


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--game-config", default=settings.GAME_CONFIG)
    ap.add_argument("--out", default=os.path.join(os.path.dirname(HERE), "build", settings.CFG["mod_name"]))
    ap.add_argument("--install", action="store_true", help=f"生成后装进 {settings.MOD_DIR}")
    a = ap.parse_args()
    tmp = a.out + ".tmp"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        b = Builder(a.game_config, tmp)
        b.originals()
        report = [b.court(), b.summon(), b.informants(), b.sultan_card()]
    except BuildError as e:
        shutil.rmtree(tmp, ignore_errors=True)
        sys.exit(f"没有生成：{e}")
    shutil.rmtree(a.out, ignore_errors=True)
    os.replace(tmp, a.out)
    for line in filter(None, report):
        print("✓", line)
    print(f"已生成到 {a.out}")
    if a.install:
        shutil.rmtree(settings.MOD_DIR, ignore_errors=True)
        shutil.copytree(a.out, settings.MOD_DIR)
        print(f"已装进 {settings.MOD_DIR}。在游戏「模组管理」里启用，重开游戏生效。")


if __name__ == "__main__":
    main()

"""读《苏丹的游戏》的存档（严格 JSON，只读）。

存档在 settings.SAVE_ROOT/<SteamID64>/（macOS 默认 ~/Library/Application Support/com.DoubleCross.SultansGame/SAVEDATA）。
游戏自己写的格式是无空格的紧凑 JSON，中文等非 ASCII 字符原样写成 UTF-8（不转义）；dumps() 照这个格式写回，
读进来再写出去应当逐字节一致。（2026-11-08 修正：起初只用没有中文的教学关存档定格式，误以为是 ASCII 转义。）
"""
import hashlib
import json
import os
import re

import settings  # noqa: E402

SAVE_ROOT = settings.SAVE_ROOT

# MOD 专用计数器（扫过全部原版配置：原版没用过这七个编号）
C_ORDER, C_SEQ, C_DONE, C_TASK, C_FAVOR, C_INTEL, C_INTEL_KIND = (str(7610001 + i) for i in range(7))
MOD_COUNTERS = (C_ORDER, C_SEQ, C_DONE, C_TASK, C_FAVOR, C_INTEL, C_INTEL_KIND)


class SaveFormatError(Exception):
    """存档里出现认不出的结构：拒绝处理，不悄悄修。"""


def _no_dup_keys(pairs):
    keys = [k for k, _ in pairs]
    if len(keys) != len(set(keys)):
        raise SaveFormatError(f"重复键：{sorted(k for k in set(keys) if keys.count(k) > 1)}")
    return dict(pairs)


def load(path):
    with open(path, "rb") as f:
        raw = f.read()
    try:
        data = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_no_dup_keys)
    except ValueError as e:
        raise SaveFormatError(f"{os.path.basename(path)} 不是合法 JSON：{e}") from e
    if not isinstance(data, dict) or "round" not in data or not isinstance(data.get("counter", {}), dict):
        raise SaveFormatError(f"{os.path.basename(path)} 缺少 round 或 counter 结构")
    return data, raw


def dumps(data):
    return json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def fingerprint(raw):
    return hashlib.sha256(raw).hexdigest()[:16]


def mod_counters(data):
    c = data.get("counter", {})
    return {k: int(c.get(k, 0)) for k in MOD_COUNTERS}


def account_dirs(root=SAVE_ROOT):
    return [os.path.join(root, d) for d in sorted(os.listdir(root)) if d.isdigit()] if os.path.isdir(root) else []


def round_frames(account_dir):
    """回合快照：{(回合, 是否回合末): 路径}。round_N.json 是回合开始，round_N_end.json 是回合末。"""
    frames = {}
    for name in os.listdir(account_dir):
        m = re.fullmatch(r"round_(\d+)(_end)?\.json", name)
        if m:
            frames[(int(m.group(1)), bool(m.group(2)))] = os.path.join(account_dir, name)
    return frames

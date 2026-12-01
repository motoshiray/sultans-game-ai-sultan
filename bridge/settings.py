"""所有路径和名字集中在这里。要改就写 ~/.sultan_bridge/config.json（键名同下面的小写名），
或者设环境变量 SULTAN_BRIDGE_CONFIG 指向另一份 config.json。默认值对应 macOS + Steam 版。"""
import json
import os

HOME = os.path.expanduser("~")
STATE_DIR = os.environ.get("SULTAN_BRIDGE_DIR", os.path.join(HOME, ".sultan_bridge"))
_CONFIG_PATH = os.environ.get("SULTAN_BRIDGE_CONFIG", os.path.join(STATE_DIR, "config.json"))

DEFAULTS = {
    # 游戏装在哪（Steam 默认库）
    "game_dir": os.path.join(HOME, "Library/Application Support/Steam/steamapps/common/Sultan's Game"),
    # 存档根目录（下面一层是 SteamID64）
    "save_root": os.path.join(HOME, "Library/Application Support/com.DoubleCross.SultansGame/SAVEDATA"),
    # 游戏读 MOD 的地方
    "mod_root": os.path.join(HOME, "DoubleCross/SultansGame/Mod"),
    "mod_name": "ai_sultan",
    # 苏丹在弹窗里的署名、角色卡上的名字
    "sultan_name": "苏丹",
    "sultan_title": "",
    "sultan_text": "",
}


def _load():
    cfg = dict(DEFAULTS)
    try:
        with open(_CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except FileNotFoundError:
        pass
    for k in ("game_dir", "save_root", "mod_root"):
        cfg[k] = os.path.expanduser(cfg[k])
    return cfg


CFG = _load()
GAME_DIR = CFG["game_dir"]
GAME_CONFIG = os.path.join(GAME_DIR, "Sultan's Game.app/Contents/Resources/Data/StreamingAssets/config")
SAVE_ROOT = CFG["save_root"]
MOD_DIR = os.path.join(CFG["mod_root"], CFG["mod_name"])
RT_DIR = os.path.join(STATE_DIR, "rt")          # 和游戏里的 SultanBridge 插件约好的交接目录
SULTAN_NAME = CFG["sultan_name"]

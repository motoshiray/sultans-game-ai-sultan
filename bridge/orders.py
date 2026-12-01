"""苏丹的旨意：校验 → 写入 → 等回执。

一次只下一道令：写 SEQ = DONE + 1、ORDER = 编码；MOD 执行时 DONE+1、ORDER=0。
两条送达方式，之后走同一套 MOD 事件：
  · 游戏关着：只改存档 counter 里MOD 专用键，写前备份，写后读回核对（第一步）。
  · 游戏开着：交给游戏里的实时插件 SultanBridge（plugin/），它在主线程校验后
    只改内存里MOD 专用计数器，回执写 state/rt/ack.json（第二步）。
回档、旨意挂着不落地、旨意丢了、文件被改过，一律暂停并报告，不自动重发。
"""
import json
import os
import re
import shutil
import subprocess
import time

import save_reader as S
import settings

RT_FRESH = 5.0          # 插件心跳超过这么多秒没更新，就当它不在
RT_WAIT = 8.0           # 等插件回执的秒数
RT_EXPIRE = 10.0        # 旨意请求的有效期（插件过了期就拒，不会晚到）
RT_STATUS_MAX_AGE = 900  # 实时下旨前，status 最多是这么多秒以前看的

# 已经有 MOD 页的旨意。游戏里实测过的：40、1（2026-11-08）；其余还没在游戏里跑过。
ENABLED = {40: "记一笔", 1: "召见", 11: "轻赏", 12: "中赏", 13: "重赏", 21: "轻罚", 22: "中罚", 23: "重罚",
           30: "猜忌", 99: "死刑"}
DEATH, DEATH_OVER = 99, 8     # 死刑走原版结局 8；这一局结束，回执以存档里的结局编号为准
STUCK_ROUNDS = 7          # 写入后过了这么多回合还没回执，就当作挂住了
APP_ID = "3117820"


class Refused(Exception):
    """不写，原因写在消息里（给 玩家和苏丹看）。"""


def game_running():
    return subprocess.run(["pgrep", "-f", "Sultan's Game.app/Contents/MacOS"], capture_output=True).returncode == 0


def cloud_off(steamid64):
    """这款游戏的 Steam 云存档是否已关。Steam 只在关掉时写 cloudenabled "0"，默认是开。"""
    account = int(steamid64) - 76561197960265728
    path = os.path.expanduser(f"~/Library/Application Support/Steam/userdata/{account}/7/remote/sharedconfig.vdf")
    try:
        text = open(path, encoding="utf-8", errors="replace").read()
    except OSError:
        return False
    m = re.search(r'"%s"\s*\{([^{}]*)\}' % APP_ID, text)
    return bool(m and re.search(r'"cloudenabled"\s*"0"', m.group(1)))


class Bridge:
    def __init__(self, account_dir, state_dir, target="auto_save.json",
                 is_game_running=game_running, is_cloud_off=None, rt_dir=None, clock=time.time, sleep=time.sleep):
        self.account_dir = account_dir
        self.target = os.path.join(account_dir, target)    # 哪个文件会被游戏读进来，第 0 步实测后定
        self.state_dir = state_dir
        self.ledger_path = os.path.join(state_dir, "ledger.json")
        self.rt_dir = rt_dir or os.path.join(state_dir, "rt")
        self.is_game_running = is_game_running
        self.is_cloud_off = is_cloud_off or (lambda: cloud_off(os.path.basename(account_dir)))
        self.clock, self.sleep = clock, sleep
        os.makedirs(state_dir, exist_ok=True)
        self.ledger = json.load(open(self.ledger_path)) if os.path.exists(self.ledger_path) else {"orders": [], "paused": None, "last_read": None}

    def _save_ledger(self):
        tmp = self.ledger_path + ".tmp"
        with open(tmp, "w") as f:
            json.dump(self.ledger, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.ledger_path)

    # ---------- 读与对账 ----------

    def reconcile(self):
        """读当前存档（游戏开着时以插件报的内存计数器为准），和旨意日志对账。
        返回 (存档, 计数器, 暂停原因或 None)。

        只在「说了算」的时候判回档、落地、丢失：游戏关着（存档就是全部）或插件心跳新鲜且在局里
        （内存比存档新）。游戏开着但插件不在时，存档可能落后几步，只判挂太久。"""
        data, raw = self._load_save()
        c, rnd, over = S.mod_counters(data), data["round"], data.get("over_reason")
        running = self.is_game_running()
        run_over = not os.path.exists(self.target)          # 这一局已经结束：结局记录就是最终局势
        live = self.rt_live() if running and not run_over else None
        in_game = bool(live and live.get("in_game"))
        if in_game:
            c, rnd = self._live_counters(live), live["round"]
            over = live.get("over_reason", over)
        authoritative = run_over or not running or in_game

        if authoritative:
            landed = [o["seq"] for o in self.ledger["orders"] if o["status"] == "已落地"]
            if landed and c[S.C_DONE] < max(landed):
                self._pause(f"回档：游戏里回执是 {c[S.C_DONE]}，日志里已经落地到 {max(landed)}。")
        for o in self.ledger["orders"]:
            if o["status"] != "已写入":
                continue
            name = ENABLED.get(o["code"], o["code"])
            if authoritative and (c[S.C_DONE] >= o["seq"] or (o["code"] == DEATH and over == DEATH_OVER)):
                o["status"], o["landed_round"] = "已落地", rnd
            elif authoritative and c[S.C_SEQ] < o["seq"]:
                o["status"] = "丢失"
                self._pause(f"第 {o['seq']} 道旨意「{name}」不见了：游戏里的序号回到了 {c[S.C_SEQ]}"
                            "（读了旧档、回退了一天，或者写进去以后游戏没来得及存档就关了）。没有自动重下；"
                            "玩家和苏丹看过以后 resume，再重新下。")
            elif rnd >= o["round"] + STUCK_ROUNDS:
                self._pause(f"第 {o['seq']} 道旨意「{name}」写入 {STUCK_ROUNDS} 回合后仍未执行（例如罚金不够扣）。")
        self.ledger["last_read"] = {"fp": S.fingerprint(raw), "round": rnd, "at": self.clock(), "live": in_game}
        self._save_ledger()
        return data, c, self.ledger["paused"]

    def run_over_record(self):
        """一局结束后游戏会删掉 auto_save.json，只留 OVERRECORDDATA/over_record_No.N.json（id＝结局编号，
        player_data＝最后的局势）。当前存档不在、结局记录在时，返回最新那份 (player_data, 原始字节)，否则 None。"""
        if os.path.exists(self.target):
            return None
        folder = os.path.join(self.account_dir, "OVERRECORDDATA")
        try:
            files = [os.path.join(folder, n) for n in os.listdir(folder) if n.startswith("over_record_") and n.endswith(".json")]
        except OSError:
            return None
        if not files:
            return None
        path = max(files, key=os.path.getmtime)
        with open(path, "rb") as f:
            raw = f.read()
        rec = json.loads(raw.decode("utf-8-sig"))
        data = rec.get("player_data")
        if not isinstance(data, dict) or "round" not in data:
            return None
        data = dict(data)
        data.setdefault("over_reason", rec.get("id"))
        return data, raw

    def _load_save(self):
        """游戏开着时它随时在写存档，读到半截就稍等重读。一局结束、存档已删时，读结局记录。"""
        over = self.run_over_record()
        if over is not None:
            return over
        for attempt in range(4):
            try:
                return S.load(self.target)
            except (ValueError, S.SaveFormatError):
                if attempt == 3 or not self.is_game_running():
                    raise
                self.sleep(0.3)

    # ---------- 实时插件 ----------

    def rt_live(self):
        """实时插件的心跳（state/rt/live.json）；没有、读不了或超过 RT_FRESH 秒没更新就返回 None。"""
        try:
            with open(os.path.join(self.rt_dir, "live.json"), encoding="utf-8") as f:
                live = json.load(f)
        except (OSError, ValueError):
            return None
        if not isinstance(live, dict) or self.clock() - float(live.get("t", 0)) > RT_FRESH:
            return None
        return live

    @staticmethod
    def _live_counters(live):
        raw = live.get("counters") or {}
        return {k: int(raw.get(k) or 0) for k in S.MOD_COUNTERS}

    def _rt_send(self, name, payload, ack_name):
        """把请求原子地放进 rt 目录，等插件回执（按 nonce 对上）。
        超时就撤回；撤回失败说明插件已经拿走了，再多等一轮。返回 (回执或 None, 是否已撤回)。"""
        path = os.path.join(self.rt_dir, name)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, path)
        ack = self._rt_wait(ack_name, payload["nonce"])
        if ack is not None:
            return ack, False
        try:
            os.rename(path, path + ".cancelled")      # 抢在插件之前改名＝撤回成功
        except FileNotFoundError:
            return self._rt_wait(ack_name, payload["nonce"]), False
        try:
            os.remove(path + ".cancelled")
        except OSError:
            pass
        return None, True

    def _rt_wait(self, ack_name, nonce):
        deadline = self.clock() + RT_WAIT
        path = os.path.join(self.rt_dir, ack_name)
        while True:
            try:
                with open(path, encoding="utf-8") as f:
                    ack = json.load(f)
                if ack.get("nonce") == nonce:
                    return ack
            except (OSError, ValueError):
                pass
            if self.clock() >= deadline:
                return None
            self.sleep(0.1)

    def _pause(self, why):
        if not self.ledger["paused"]:
            self.ledger["paused"] = why

    def new_run(self, note):
        """玩家开了新的一局（例如死刑结束了上一局）：把这一局的旨意日志归档，从头计数。
        只在游戏里MOD 专用计数器确实是新局（SEQ=DONE=0）时才允许，免得拿它绕过回档报警。"""
        if self.is_game_running():
            live = self.rt_live()
            if not live or not live.get("in_game"):
                raise Refused("游戏开着，但看不到新局的局势（插件没回应或不在局里）。进到新局里再试。")
            c = self._live_counters(live)
        else:
            data, _ = self._load_save()
            c = S.mod_counters(data)
        if c[S.C_SEQ] or c[S.C_DONE] or c[S.C_ORDER]:
            raise Refused(f"游戏里MOD 专用计数器不是新局（SEQ={c[S.C_SEQ]}，DONE={c[S.C_DONE]}）。"
                          "如果是读了旧档或回退，请照暂停说明处理，不要开新局。")
        self.ledger.setdefault("archived_runs", []).append({
            "at": self.clock(), "note": note, "orders": self.ledger["orders"],
            "intel": self.ledger.get("intel"), "paused": self.ledger["paused"]})
        self.ledger["orders"] = []
        self.ledger["paused"] = None
        self.ledger["last_read"] = None
        self.ledger.pop("last_status", None)
        self.ledger.pop("intel", None)
        self._save_ledger()

    def resume(self, note):
        """玩家和苏丹看过原因以后手动解除暂停。"""
        self.ledger["paused"] = None
        self.ledger.setdefault("notes", []).append({"at": time.time(), "resume": note})
        self._save_ledger()

    # ---------- 下旨 ----------

    def mark_status(self, rnd):
        """苏丹看过一次 status（实时下旨要求看完以后局势没变）。"""
        self.ledger["last_status"] = {"round": rnd, "at": self.clock()}
        self._save_ledger()

    def issue(self, code, favor_delta=0, reason=""):
        if code not in ENABLED:
            raise Refused(f"旨意 {code} 还没有 MOD 落地，不能下。")
        if self.ledger["paused"]:
            raise Refused(f"桥接暂停中：{self.ledger['paused']}")
        if not self.is_cloud_off():
            raise Refused("这款游戏的 Steam 云存档还开着，写进去可能被旧版本覆盖。请先在 Steam 里关掉。")
        if not os.path.exists(self.target):
            raise Refused("这一局已经结束了（存档里没有正在进行的局）。等 玩家开新局、进局以后再下。")
        if self.is_game_running():
            return self._issue_realtime(code, favor_delta, reason)
        data, raw = S.load(self.target)
        last = self.ledger["last_read"]
        if not last or last["fp"] != S.fingerprint(raw):
            raise Refused("存档在上次对账之后变过。请先对账（reconcile）再下旨。")
        c = S.mod_counters(data)
        if c[S.C_SEQ] > c[S.C_DONE] or any(o["status"] == "已写入" for o in self.ledger["orders"]):
            raise Refused("上一道旨意还没有回执，一次只能下一道。")

        seq = c[S.C_DONE] + 1
        backup = self._backup()
        counter = data.setdefault("counter", {})
        counter[S.C_ORDER] = code
        counter[S.C_SEQ] = seq
        if favor_delta:
            counter[S.C_FAVOR] = max(-10, min(10, c[S.C_FAVOR] + int(favor_delta)))
        self._atomic_write(S.dumps(data))

        # 读回核对：只有MOD 专用计数器变了
        after, after_raw = S.load(self.target)
        before, _ = S.load(os.path.join(backup, os.path.basename(self.target)))
        changed = {k for k in set(before) | set(after) if before.get(k) != after.get(k)}
        bc, ac = before.get("counter", {}), after.get("counter", {})
        changed_counters = {k for k in set(bc) | set(ac) if bc.get(k) != ac.get(k)}
        if changed - {"counter"} or changed_counters - set(S.MOD_COUNTERS) or S.mod_counters(after)[S.C_SEQ] != seq:
            shutil.copy2(os.path.join(backup, os.path.basename(self.target)), self.target)
            raise Refused("写入后核对不一致，已用备份还原。")

        self.ledger["orders"].append({"seq": seq, "code": code, "status": "已写入", "round": data["round"], "mode": "save",
                                      "favor_delta": favor_delta, "reason": reason, "backup": backup, "at": self.clock()})
        self.ledger["last_read"] = {"fp": S.fingerprint(after_raw), "round": after["round"], "at": self.clock()}
        self._save_ledger()
        return seq

    def _issue_realtime(self, code, favor_delta, reason):
        """游戏开着：交给实时插件，它只改内存里MOD 专用计数器。之后的执行和关着游戏下旨一样。"""
        live = self.rt_live()
        if not live:
            raise Refused("游戏还开着，但实时插件没有回应（没装好，或者游戏卡住了）。请完全退出游戏再下旨。")
        if not live.get("in_game"):
            raise Refused("游戏开着，但 玩家现在不在局里（标题画面或读档中）。等玩家进到局里再下。")
        if live.get("game_over"):
            raise Refused("这一局已经结束了。")
        if live.get("settling"):
            raise Refused("玩家现在停在结算画面上（新一天开局，或者某个仪式正在结算），这时插件不接旨。"
                          "等玩家点过去、回到平常的画面再下。")
        seen = self.ledger.get("last_status")
        if not seen or seen.get("round") != live["round"] or self.clock() - seen.get("at", 0) > RT_STATUS_MAX_AGE:
            raise Refused("局势在你上次 status 之后变了（玩家过了一天，或者隔得太久）。请先 status 再下旨。")
        c = self._live_counters(live)
        if c[S.C_ORDER] or c[S.C_SEQ] > c[S.C_DONE] or any(o["status"] == "已写入" for o in self.ledger["orders"]):
            raise Refused("上一道旨意还没有回执，一次只能下一道。")

        seq = c[S.C_DONE] + 1
        favor = max(-10, min(10, c[S.C_FAVOR] + int(favor_delta))) if favor_delta else None
        request = {"nonce": os.urandom(8).hex(), "seq": seq, "code": code, "favor": favor,
                   "expires": self.clock() + RT_EXPIRE}
        ack, withdrawn = self._rt_send("request.json", request, "ack.json")
        entry = {"seq": seq, "code": code, "status": "已写入", "round": live["round"], "mode": "realtime",
                 "favor_delta": favor_delta, "reason": reason, "nonce": request["nonce"], "at": self.clock()}

        if ack is None and withdrawn:
            raise Refused(f"实时插件 {RT_WAIT:.0f} 秒内没有接旨（可能正在结算动画），已经撤回，什么都没写。稍后再下。")
        if ack is None:
            # 插件拿走了却没回执：可能写了也可能没写。照「已写入」记账，对账会按游戏里的序号判落地或丢失
            entry["unconfirmed"] = True
            self.ledger["orders"].append(entry)
            self._pause(f"实时插件接了第 {seq} 道旨意却没有回执，不知道写没写进去。请玩家看一眼游戏，确认后再 resume。")
            self._save_ledger()
            raise Refused(self.ledger["paused"])
        if ack.get("status") != "applied":
            raise Refused("实时插件没有写：" + (ack.get("reason") or "没说原因"))

        got = self._live_counters(ack)
        if got[S.C_SEQ] != seq or got[S.C_ORDER] != code:
            entry["unconfirmed"] = True
            self.ledger["orders"].append(entry)
            self._pause(f"实时插件的回执和旨意对不上（回执里 ORDER={got[S.C_ORDER]}、SEQ={got[S.C_SEQ]}）。请 玩家和苏丹确认后再 resume。")
            self._save_ledger()
            raise Refused(self.ledger["paused"])
        entry["round"] = ack.get("round", live["round"])
        self.ledger["orders"].append(entry)
        self._save_ledger()
        return seq

    def _backup(self):
        dest = os.path.join(self.state_dir, "backups", time.strftime("%Y%m%d-%H%M%S"))
        n = 0
        while os.path.exists(dest + (f"-{n}" if n else "")):
            n += 1
        dest += f"-{n}" if n else ""
        shutil.copytree(self.account_dir, dest)
        return dest

    def _atomic_write(self, payload):
        tmp = self.target + ".sultan_tmp"
        with open(tmp, "wb") as f:
            f.write(payload)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, self.target)


    WORDS_FILE = os.path.join(settings.STATE_DIR, "words.json")

    def _remember_words(self, kind, key, text):
        """台词另存一份（{"summon": "...", "court": {"11": "..."}}），mod/build_mod.py 重新生成 MOD 时会用上。"""
        try:
            with open(self.WORDS_FILE, encoding="utf-8") as f:
                words = json.load(f)
        except (OSError, ValueError):
            words = {}
        if kind == "court":
            words.setdefault("court", {})[str(key)] = text
        else:
            words["summon"] = text
        os.makedirs(os.path.dirname(self.WORDS_FILE), exist_ok=True)
        tmp = self.WORDS_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(words, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self.WORDS_FILE)

    # ---------- 召见台词 ----------

    SUMMON_RITE = os.path.join(settings.MOD_DIR, "config", "rite", "5097611.json")

    def set_summon_words(self, text):
        """把苏丹在召见时要说的话写进装好的 MOD（召见仪式的结算文字）。
        游戏关着：写进 MOD 文件，重开后生效（已经开出来的召见也会用上新台词）。
        游戏开着且实时插件在：同样写进文件（下次启动也是这句），再请插件把内存里那条结算文字当场换掉。
        返回 "live"（当场换上）或 "file"（重开后生效）。"""
        text = text.strip()
        if not text or len(text) > 400:
            raise Refused("台词要有内容，且不超过 400 字。")
        live = self.rt_live() if self.is_game_running() else None
        if self.is_game_running() and not live:
            raise Refused("游戏还开着，实时插件又没有回应。台词要在游戏关着时写（重开后生效），或者等插件在了再写。")
        with open(self.SUMMON_RITE, encoding="utf-8") as f:
            header, body = f.read().split("\n", 1)        # 第一行是来源注释
        rite = json.loads(body)
        rite["settlement"] = [{
            "guid": "7d1e5c2a-0b6f-4f3e-9a5d-c0005e3a0001",
            "condition": {},
            "result_title": settings.SULTAN_NAME,
            "result_text": text,
            "result": {},
            "action": {},
        }]
        tmp = self.SUMMON_RITE + ".sultan_tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(header + "\n" + json.dumps(rite, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, self.SUMMON_RITE)
        self.ledger.setdefault("summon_words", []).append({"at": self.clock(), "text": text, "live": bool(live)})
        self._save_ledger()
        self._remember_words("summon", None, text)
        if not live:
            return "file"
        ack, _ = self._rt_send("say.json", {"nonce": os.urandom(8).hex(), "text": text,
                                            "expires": self.clock() + RT_EXPIRE}, "say_ack.json")
        if ack is None or ack.get("status") != "applied":
            why = "插件没有回执" if ack is None else (ack.get("reason") or "没说原因")
            raise Refused(f"台词已经写进 MOD（重开游戏后生效），但没能当场换上：{why}")
        return "live"

    # ---------- 上朝时赏罚的话 ----------

    COURT_WORDS = {11: "轻赏", 12: "中赏", 13: "重赏", 21: "轻罚", 22: "中罚", 23: "重罚"}
    COURT_RITE_FILES = (
        os.path.join(settings.MOD_DIR, "config", "rite", "5001001.json"),          # 装好的 MOD
    )

    @staticmethod
    def _court_text_span(raw, code):
        """MOD 那条赏罚结算里 result_text 字符串字面量的 [起, 止)。文件里有重复键（游戏的写法），
        不能整体读进来再写回，只能精确改这一个字面量。"""
        key = f'"counter.7610001=": {code},'
        i = raw.find(key)
        if i < 0 or raw.find(key, i + 1) >= 0:
            raise Refused(f"上朝结算里找不到唯一一条「{Bridge.COURT_WORDS[code]}」。")
        j = raw.find('"result_text": ', i)
        if j < 0 or '"guid"' in raw[i:j]:
            raise Refused(f"「{Bridge.COURT_WORDS[code]}」那条结算的格式认不出来，没有改。")
        start = j + len('"result_text": ')
        if raw[start] != '"':
            raise Refused(f"「{Bridge.COURT_WORDS[code]}」那条结算的格式认不出来，没有改。")
        k = start + 1
        while k < len(raw):
            if raw[k] == "\\":
                k += 2
                continue
            if raw[k] == '"':
                return start, k + 1
            k += 1
        raise Refused("上朝结算文件不完整，没有改。")

    def court_words(self):
        """六句赏罚的话现在是什么（读装好的那份）。"""
        with open(self.COURT_RITE_FILES[0], encoding="utf-8") as f:
            raw = f.read()
        out = {}
        for code in self.COURT_WORDS:
            a, b = self._court_text_span(raw, code)
            out[code] = json.loads(raw[a:b])
        return out

    def set_court_words(self, code, text):
        """把苏丹在上朝时下赏罚要说的话写进上朝结算（装好的 MOD 和源码两份都写）。
        游戏开局时才读 MOD，所以重开游戏后生效；旨意的效果、回执都不受影响。"""
        if code not in self.COURT_WORDS:
            raise Refused(f"只有赏罚（{', '.join(map(str, self.COURT_WORDS))}）在上朝时说话。")
        text = text.strip()
        if not text or len(text) > 300:
            raise Refused("这句话要有内容，且不超过 300 字。")
        literal = json.dumps(text, ensure_ascii=False)
        staged = []
        for path in self.COURT_RITE_FILES:
            with open(path, encoding="utf-8") as f:
                raw = f.read()
            a, b = self._court_text_span(raw, code)
            new = raw[:a] + literal + raw[b:]
            a2, b2 = self._court_text_span(new, code)
            if json.loads(new[a2:b2]) != text or new[:a] != raw[:a] or new[a + len(literal):] != raw[b:]:
                raise Refused("写入前自检不一致，没有改。")
            staged.append((path, new))
        for path, new in staged:
            tmp = path + ".sultan_tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                f.write(new)
            os.replace(tmp, path)
        self.ledger.setdefault("court_words", []).append({"at": self.clock(), "code": code, "text": text})
        self._save_ledger()
        self._remember_words("court", code, text)

    # ---------- 眼线 ----------

    INTEL_LINE = "侍从报告：近日有可疑往来。"
    INTEL_EVERY = 3        # 每满三个回合最多投递一次

    def intel_report(self, data, c):
        """返回要交给苏丹的密报（只有那一句话，或者 None）。类型、次数、时刻都不给。
        计数比上次见到的少＝回档：只把基准拉回去，不补报、不把"未来"的密报带回来。"""
        st = self.ledger.setdefault("intel", {"seen": 0, "window": 0})
        n, r = c[S.C_INTEL], data["round"]
        if n < st["seen"]:
            st["seen"], st["window"] = n, r - r % self.INTEL_EVERY
            self._save_ledger()
            return None
        if r < st["window"] + self.INTEL_EVERY or n == st["seen"]:
            return None
        st["seen"], st["window"] = n, r - r % self.INTEL_EVERY
        self._save_ledger()
        return self.INTEL_LINE

    # ---------- 给苏丹看的人话 ----------

    def order_status(self):
        """最近一道旨意的状态，给苏丹视野用。"""
        if not self.ledger["orders"]:
            return None
        o = self.ledger["orders"][-1]
        return f"你的第 {o['seq']} 道旨意「{ENABLED.get(o['code'], o['code'])}」{o['status']}。"

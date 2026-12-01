"""桥接单元测试：只用 tests/fixtures/ 里的合成数据（make_fixtures.py 生成），不碰真存档、不需要装游戏。

跑法：cd bridge && python3 -m unittest -v tests.test_bridge
"""
import json
import os
import shutil
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BRIDGE = os.path.dirname(HERE)
REPO = os.path.dirname(BRIDGE)
sys.path.insert(0, BRIDGE)
sys.path.insert(0, os.path.join(REPO, "mod"))

import orders  # noqa: E402
import save_reader as S  # noqa: E402
import sg_parse  # noqa: E402
import sultan_view  # noqa: E402
import build_mod  # noqa: E402

FIX = os.path.join(HERE, "fixtures")
SAMPLES = os.path.join(FIX, "saves")
CONFIG = os.path.join(FIX, "config")
ACCOUNT = "76561190000000001"          # 假的 SteamID64
sultan_view.CONFIG = CONFIG
sultan_view._names.clear()
sultan_view._types.clear()


def sample(name):
    return S.load(os.path.join(SAMPLES, name))[0]


def build(out):
    """用生成脚本从假配置现场生成上朝、召见两个文件（顺带测生成脚本）。"""
    b = build_mod.Builder(CONFIG, out)
    b.court()
    b.summon()
    return os.path.join(out, "config", "rite")


class RoundTrip(unittest.TestCase):
    def test_rewrite_is_byte_identical(self):
        """红线①：读进来原样写回去，必须一个字节都不差。"""
        for name in sorted(os.listdir(SAMPLES)):
            if name.endswith(".json") and not name.startswith("global"):
                data, raw = S.load(os.path.join(SAMPLES, name))
                self.assertEqual(S.dumps(data), raw.lstrip(b"\xef\xbb\xbf"), name)

    def test_duplicate_keys_refused(self):
        path = os.path.join(tempfile.mkdtemp(), "dup.json")
        with open(path, "w") as f:
            f.write('{"round":1,"counter":{},"round":2}')
        with self.assertRaises(S.SaveFormatError):
            S.load(path)


class SultanView(unittest.TestCase):
    def test_round2_end_one_ended_one_started(self):
        """第 2 天末：前一天的朝会已结束、今天的杀戮卡仪式已开始；苏丹只知道当面见到的人和卡。"""
        got = sultan_view.view(sample("round_2_end.json"), prev=sample("round_1_end.json"))
        self.assertEqual(got.pop("你给大臣的苏丹卡"), [{"卡": "黄金杀戮卡", "期限还剩": "7 天"}])
        self.assertEqual(got, {"回合": 2, "亲历": [
            {"仪式": "权力的游戏", "状态": "已结束", "当面选定的人": "宠妃", "当面展示的卡": "白银奢靡卡"},
            {"仪式": "黄金杀戮卡", "状态": "已开始", "当面选定的人": "维齐尔", "当面展示的卡": "黄金杀戮卡"},
        ]})

    def test_round2_start_only_knows_previous_ended(self):
        got = sultan_view.view(sample("round_2.json"), prev=sample("round_1_end.json"))
        self.assertEqual([f["状态"] for f in got["亲历"]], ["已结束"])

    def test_no_raw_ids_or_numbers_leak(self):
        """输出里不能有卡 ID、计数器编号、uid 这类原值。"""
        text = json.dumps(sultan_view.view(sample("round_2_end.json"), prev=sample("round_1_end.json")), ensure_ascii=False)
        for leak in ("2000024", "5005102", "uid", "7610", "tag", "life"):
            self.assertNotIn(leak, text)


class Orders(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.account = os.path.join(self.tmp, "76561190000000001")
        os.makedirs(self.account)
        self.put("round_2.json")
        self.running = False
        self.cloud = True
        self.b = orders.Bridge(self.account, os.path.join(self.tmp, "state"),
                               is_game_running=lambda: self.running, is_cloud_off=lambda: self.cloud)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def put(self, name, folder=SAMPLES):
        shutil.copy2(os.path.join(folder, name), os.path.join(self.account, "auto_save.json"))

    def put_counters(self, **c):
        """在当前存档上改 MOD 计数器（模拟游戏执行了 / 读了旧档）。"""
        path = os.path.join(self.account, "auto_save.json")
        d = S.load(path)[0]
        d["counter"].update({getattr(S, "C_" + k.upper()): v for k, v in c.items()})
        with open(path, "wb") as f:
            f.write(S.dumps(d))

    def counters(self):
        return S.mod_counters(S.load(os.path.join(self.account, "auto_save.json"))[0])

    def test_issue_writes_only_mod_counters(self):
        before = S.load(os.path.join(self.account, "auto_save.json"))[0]
        self.b.reconcile()
        self.assertEqual(self.b.issue(40, favor_delta=2), 1)
        after = S.load(os.path.join(self.account, "auto_save.json"))[0]
        self.assertEqual({k for k in before if before[k] != after[k]}, {"counter"})
        self.assertEqual(after["counter"], {"7610001": 40, "7610002": 1, "7610005": 2})
        self.assertTrue(os.path.isdir(self.b.ledger["orders"][0]["backup"]))

    def test_refusals(self):
        self.b.reconcile()
        with self.assertRaises(orders.Refused):
            self.b.issue(77)                       # 动作表里没有的编码
        self.running = True
        with self.assertRaises(orders.Refused):
            self.b.issue(40)                       # 游戏开着
        self.running, self.cloud = False, False
        with self.assertRaises(orders.Refused):
            self.b.issue(40)                       # 云存档开着
        self.cloud = True
        self.put("round_2_end.json")
        with self.assertRaises(orders.Refused):
            self.b.issue(40)                       # 对账后存档变了
        self.b.reconcile()
        self.b.issue(40)
        with self.assertRaises(orders.Refused):
            self.b.issue(1)                        # 上一道还没回执
        self.assertEqual(self.counters()[S.C_SEQ], 1)

    def test_receipt_then_rollback_pauses(self):
        self.b.reconcile()
        self.b.issue(40)
        self.put_counters(order=0, done=1)           # 游戏执行了：DONE=1
        _, c, paused = self.b.reconcile()
        self.assertIsNone(paused)
        self.assertEqual(self.b.ledger["orders"][0]["status"], "已落地")
        self.put_counters(order=40, done=0)          # 读了旧档：DONE 回到 0
        _, _, paused = self.b.reconcile()
        self.assertIn("回档", paused)
        with self.assertRaises(orders.Refused):
            self.b.issue(40)

    def test_stuck_order_pauses(self):
        self.b.reconcile()
        self.b.issue(23)
        later = S.load(os.path.join(self.account, "auto_save.json"))[0]
        later["round"] += orders.STUCK_ROUNDS
        with open(os.path.join(self.account, "auto_save.json"), "wb") as f:
            f.write(S.dumps(later))
        _, _, paused = self.b.reconcile()
        self.assertIn("仍未执行", paused)

    def test_gap_fixture_is_not_landed(self):
        """SEQ 比 DONE 领先 2：不合规，MOD 不会执行，桥接也不该当作落地。"""
        self.put_counters(order=40, seq=2, done=0)
        _, c, _ = self.b.reconcile()
        self.assertEqual(c[S.C_SEQ] - c[S.C_DONE], 2)
        with self.assertRaises(orders.Refused):
            self.b.issue(40)                       # 有未回执的序号，不能再叠


class Death(unittest.TestCase):
    def test_death_receipt_by_ending(self):
        """死刑：这一局结束，回执以存档里的结局编号 8 为准。"""
        tmp = tempfile.mkdtemp()
        acc = os.path.join(tmp, "76561190000000001")
        os.makedirs(acc)
        shutil.copy2(os.path.join(SAMPLES, "round_2.json"), os.path.join(acc, "auto_save.json"))
        b = orders.Bridge(acc, os.path.join(tmp, "state"), is_game_running=lambda: False, is_cloud_off=lambda: True)
        b.reconcile()
        b.issue(99, reason="测试")
        data = S.load(os.path.join(acc, "auto_save.json"))[0]
        data["over_reason"] = orders.DEATH_OVER
        with open(os.path.join(acc, "auto_save.json"), "wb") as f:
            f.write(S.dumps(data))
        b.reconcile()
        self.assertEqual(b.ledger["orders"][0]["status"], "已落地")
        shutil.rmtree(tmp)


class Intel(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        acc = os.path.join(self.tmp, "76561190000000001")
        os.makedirs(acc)
        shutil.copy2(os.path.join(SAMPLES, "round_2.json"), os.path.join(acc, "auto_save.json"))
        self.b = orders.Bridge(acc, os.path.join(self.tmp, "state"), is_game_running=lambda: False, is_cloud_off=lambda: True)
        self.base = S.load(os.path.join(acc, "auto_save.json"))[0]

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def at(self, rnd, intel, kind=1):
        d = json.loads(json.dumps(self.base))
        d["round"] = rnd
        d["counter"].update({S.C_INTEL: intel, S.C_INTEL_KIND: kind})
        return d, S.mod_counters(d)

    def test_one_vague_line_per_three_rounds(self):
        self.assertIsNone(self.b.intel_report(*self.at(2, 1)))        # 还没满三回合
        self.assertEqual(self.b.intel_report(*self.at(3, 2)), orders.Bridge.INTEL_LINE)
        self.assertIsNone(self.b.intel_report(*self.at(4, 3)))        # 同一窗口内不再报
        self.assertEqual(self.b.intel_report(*self.at(6, 3, kind=2)), orders.Bridge.INTEL_LINE)
        self.assertIsNone(self.b.intel_report(*self.at(9, 3)))        # 没有新命中就不报

    def test_rollback_does_not_replay_future_reports(self):
        self.b.intel_report(*self.at(3, 2))
        self.assertIsNone(self.b.intel_report(*self.at(3, 0)))        # 读了旧档：计数变少
        self.assertIsNone(self.b.intel_report(*self.at(4, 0)))

    def test_kind_and_count_never_reach_sultan(self):
        line = self.b.intel_report(*self.at(3, 5, kind=2))
        out = json.dumps(sultan_view.view(self.at(3, 5)[0], intel=[line]), ensure_ascii=False)
        for leak in ("5", "2", "7610", "往来类", "议论"):
            self.assertNotIn(leak, out.replace('"回合": 3', ""))


class SummonWords(unittest.TestCase):
    def test_words_written_into_summon_rite(self):
        tmp = tempfile.mkdtemp()
        rite = os.path.join(build(tmp), "5097611.json")
        b = orders.Bridge(tmp, os.path.join(tmp, "state"), is_game_running=lambda: False, is_cloud_off=lambda: True)
        b.SUMMON_RITE = rite
        b.WORDS_FILE = os.path.join(tmp, "state", "words.json")
        b.set_summon_words("近前来。朕听说你最近很忙。")
        d = sg_parse.load(rite)
        self.assertEqual(d["settlement"][0]["result_text"], "近前来。朕听说你最近很忙。")
        self.assertEqual(d["name"], "苏丹召见")
        self.assertEqual(d["open_conditions"], [])                       # 去掉了底板的门槛
        self.assertNotIn("cost.金币", d["cards_slot"]["s2"]["condition"])
        b.is_game_running = lambda: True
        with self.assertRaises(orders.Refused):
            b.set_summon_words("游戏开着、插件又不在时不许写")
        shutil.rmtree(tmp)


class Realtime(unittest.TestCase):
    """第二步：游戏开着时经实时插件下旨。用一个假插件模拟 SultanBridge 的行为（plugin/SultanBridge/Bridge.cs）。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.account = os.path.join(self.tmp, "76561190000000001")
        os.makedirs(self.account)
        shutil.copy2(os.path.join(SAMPLES, "round_2.json"), os.path.join(self.account, "auto_save.json"))
        self.save_bytes = open(os.path.join(self.account, "auto_save.json"), "rb").read()
        self.now, self.running, self.round, self.in_game = 1000.0, True, 2, True
        self.mem = {k: 0 for k in S.MOD_COUNTERS}
        self.plugin = "ok"            # ok / off / take_only / refuse
        self.said = []
        self.b = orders.Bridge(self.account, os.path.join(self.tmp, "state"), is_game_running=lambda: self.running,
                               is_cloud_off=lambda: True, clock=lambda: self.now, sleep=self.tick)
        self.rt = self.b.rt_dir
        os.makedirs(self.rt, exist_ok=True)
        self.heartbeat()

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def heartbeat(self, age=0.0, settling=False):
        live = {"in_game": self.in_game, "game_over": False, "settling": settling, "round": self.round,
                "counters": dict(self.mem), "t": self.now - age}
        with open(os.path.join(self.rt, "live.json"), "w") as f:
            json.dump(live, f)

    def tick(self, dt):
        self.now += dt
        self.fake_plugin()

    def fake_plugin(self):
        if self.plugin == "off":
            return
        req = os.path.join(self.rt, "request.json")
        if os.path.exists(req):
            taken = req + ".taken"
            os.rename(req, taken)
            if self.plugin == "take_only":
                return
            r = json.load(open(taken))
            os.remove(taken)
            m = self.mem
            if self.plugin == "refuse":
                status, why = "refused", "测试：插件拒绝"
            elif self.now > r["expires"] or m[S.C_ORDER] or m[S.C_SEQ] != m[S.C_DONE] or r["seq"] != m[S.C_DONE] + 1:
                status, why = "refused", "校验不过"
            else:
                if r.get("favor") is not None:
                    m[S.C_FAVOR] = r["favor"]
                m[S.C_ORDER], m[S.C_SEQ] = r["code"], r["seq"]
                status, why = "applied", None
            with open(os.path.join(self.rt, "ack.json"), "w") as f:
                json.dump({"nonce": r["nonce"], "status": status, "reason": why, "seq": r["seq"], "code": r["code"],
                           "round": self.round, "counters": dict(m), "t": self.now}, f)
            self.heartbeat()
        say = os.path.join(self.rt, "say.json")
        if os.path.exists(say):
            r = json.load(open(say))
            os.remove(say)
            self.said.append(r["text"])
            with open(os.path.join(self.rt, "say_ack.json"), "w") as f:
                json.dump({"nonce": r["nonce"], "status": "refused" if self.plugin == "refuse" else "applied",
                           "reason": "测试：插件拒绝" if self.plugin == "refuse" else None}, f)

    def look(self):
        """AI 苏丹跑一次 status：对账 + 记下看的是哪一天。"""
        self.heartbeat()
        self.b.reconcile()
        self.b.mark_status(self.b.ledger["last_read"]["round"])

    def test_issue_goes_into_memory_not_the_save(self):
        self.look()
        self.assertEqual(self.b.issue(40, favor_delta=1), 1)
        self.assertEqual((self.mem[S.C_ORDER], self.mem[S.C_SEQ], self.mem[S.C_FAVOR]), (40, 1, 1))
        o = self.b.ledger["orders"][-1]
        self.assertEqual((o["mode"], o["status"]), ("realtime", "已写入"))
        self.assertEqual(open(os.path.join(self.account, "auto_save.json"), "rb").read(), self.save_bytes)  # 存档没动

    def test_needs_live_plugin_in_game_and_fresh_status(self):
        with self.assertRaises(orders.Refused):
            self.b.issue(40)                         # 没看过 status
        self.look()
        self.round = 3
        self.heartbeat()
        with self.assertRaises(orders.Refused):
            self.b.issue(40)                         # 看完以后玩家过了一天
        self.look()
        self.heartbeat(age=orders.RT_FRESH + 1)
        with self.assertRaises(orders.Refused):
            self.b.issue(40)                         # 插件心跳停了
        self.in_game = False
        self.heartbeat()
        with self.assertRaises(orders.Refused):
            self.b.issue(40)                         # 在标题画面
        os.remove(os.path.join(self.rt, "live.json"))
        with self.assertRaises(orders.Refused):
            self.b.issue(40)                         # 没有插件
        self.assertEqual(self.b.ledger["orders"], [])
        self.assertEqual(self.mem[S.C_SEQ], 0)

    def test_landing_then_rollback_loses_the_next_order(self):
        self.look()
        self.b.issue(40)
        self.mem[S.C_DONE], self.mem[S.C_ORDER] = 1, 0      # 下一回合开始，MOD 执行了
        self.round = 3
        self.look()
        self.assertEqual(self.b.ledger["orders"][0]["status"], "已落地")
        self.b.issue(1)                                       # 第 2 道：召见
        self.mem[S.C_SEQ], self.mem[S.C_ORDER] = 1, 0         # 玩家回退了一天，内存回到写入之前
        self.heartbeat()
        _, _, paused = self.b.reconcile()
        self.assertEqual(self.b.ledger["orders"][1]["status"], "丢失")
        self.assertIn("不见了", paused)
        with self.assertRaises(orders.Refused):
            self.b.issue(1)                                   # 暂停中，不自动重下

    def test_lost_when_game_closed_before_it_saved(self):
        self.look()
        self.b.issue(40)                     # 只进了内存
        self.running = False                 # 玩家 Cmd+Q，存档里还是 SEQ=0
        _, _, paused = self.b.reconcile()
        self.assertEqual(self.b.ledger["orders"][0]["status"], "丢失")
        self.assertIn("没来得及存档", paused)

    def test_stale_save_while_running_is_not_called_lost(self):
        self.look()
        self.b.issue(40)
        os.remove(os.path.join(self.rt, "live.json"))   # 插件一时没心跳，存档又落后
        _, _, paused = self.b.reconcile()
        self.assertEqual(self.b.ledger["orders"][0]["status"], "已写入")
        self.assertIsNone(paused)

    def test_settling_screen_refused_at_once(self):
        self.look()
        self.heartbeat(settling=True)
        start = self.now
        with self.assertRaises(orders.Refused) as e:
            self.b.issue(40)
        self.assertIn("结算画面", str(e.exception))
        self.assertEqual(self.now, start)                 # 不白等 8 秒
        self.assertFalse(os.path.exists(os.path.join(self.rt, "request.json")))
        self.heartbeat()
        self.assertEqual(self.b.issue(40), 1)              # 玩家点过去以后就能下

    def test_timeout_withdraws_and_writes_nothing(self):
        self.look()
        self.plugin = "off"
        with self.assertRaises(orders.Refused) as e:
            self.b.issue(40)
        self.assertIn("撤回", str(e.exception))
        self.assertFalse(os.path.exists(os.path.join(self.rt, "request.json")))
        self.assertFalse(os.path.exists(os.path.join(self.rt, "request.json.cancelled")))   # 不留标记文件
        self.assertEqual(self.b.ledger["orders"], [])
        self.plugin = "ok"
        self.fake_plugin()                    # 插件迟到也拿不到已撤回的请求
        self.assertEqual(self.mem[S.C_SEQ], 0)

    def test_taken_without_ack_pauses_and_reconciles(self):
        self.look()
        self.plugin = "take_only"
        with self.assertRaises(orders.Refused):
            self.b.issue(40)
        o = self.b.ledger["orders"][0]
        self.assertTrue(o["unconfirmed"])
        self.assertIn("没有回执", self.b.ledger["paused"])
        self.heartbeat()
        self.b.reconcile()                    # 其实没写进去：按游戏里的序号判成丢失
        self.assertEqual(o["status"], "丢失")

    def test_new_run_after_death(self):
        self.look()
        self.b.issue(99)
        self.mem[S.C_DONE], self.mem[S.C_ORDER] = 1, 0
        self.heartbeat()
        self.b.reconcile()
        self.assertEqual(self.b.ledger["orders"][0]["status"], "已落地")
        with self.assertRaises(orders.Refused):
            self.b.new_run("还没开新局")                  # 计数器不是新局，不许归档
        self.mem = {k: 0 for k in S.MOD_COUNTERS}          # 玩家开了新局
        self.round = 1
        self.heartbeat()
        _, _, paused = self.b.reconcile()
        self.assertIn("回档", paused)                       # 不归档的话会被当成回档
        self.b.new_run("上一局死刑结束")
        self.assertEqual(self.b.ledger["orders"], [])
        self.assertIsNone(self.b.ledger["paused"])
        self.assertEqual(len(self.b.ledger["archived_runs"][0]["orders"]), 1)
        self.look()
        self.assertEqual(self.b.issue(40), 1)              # 新局从第 1 道开始

    def test_run_over_reads_the_ending_record(self):
        """死刑执行后游戏删掉 auto_save.json、只留结局记录：对账读结局记录，死刑记成已落地；不能再下旨。"""
        self.look()
        self.b.issue(99)
        save = S.load(os.path.join(self.account, "auto_save.json"))[0]
        save["counter"].update({S.C_ORDER: 0, S.C_SEQ: 1, S.C_DONE: 1})
        os.makedirs(os.path.join(self.account, "OVERRECORDDATA"))
        with open(os.path.join(self.account, "OVERRECORDDATA", "over_record_No.0.json"), "w") as f:
            json.dump({"id": orders.DEATH_OVER, "player_data": save}, f, ensure_ascii=False)
        os.remove(os.path.join(self.account, "auto_save.json"))
        self.in_game = False
        self.heartbeat()
        _, _, paused = self.b.reconcile()
        self.assertEqual(self.b.ledger["orders"][-1]["status"], "已落地")
        self.assertIsNone(paused)
        with self.assertRaises(orders.Refused) as e:
            self.b.issue(40)
        self.assertIn("已经结束", str(e.exception))

    def test_plugin_refusal_is_reported_and_not_logged(self):
        self.look()
        self.plugin = "refuse"
        with self.assertRaises(orders.Refused) as e:
            self.b.issue(40)
        self.assertIn("测试：插件拒绝", str(e.exception))
        self.assertEqual(self.b.ledger["orders"], [])

    def test_summon_words_live(self):
        rite = os.path.join(build(os.path.join(self.tmp, "mod")), "5097611.json")
        self.b.SUMMON_RITE = rite
        self.b.WORDS_FILE = os.path.join(self.tmp, "state", "words.json")
        self.assertEqual(self.b.set_summon_words("近前来。"), "live")
        self.assertEqual(self.said, ["近前来。"])
        self.assertIn("近前来。", open(rite, encoding="utf-8").read())     # 文件也写了，下次启动还是这句
        self.plugin = "refuse"
        with self.assertRaises(orders.Refused) as e:
            self.b.set_summon_words("再近一点。")
        self.assertIn("写进 MOD", str(e.exception))


class CourtWords(unittest.TestCase):
    """上朝时赏罚的六句话：只精确改那六个字符串，文件其余部分（含重复键的原版内容）一个字节都不动。"""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        src = os.path.join(build(os.path.join(self.tmp, "mod")), "5001001.json")
        self.files = (os.path.join(self.tmp, "installed.json"), os.path.join(self.tmp, "copy.json"))
        for f in self.files:
            shutil.copy2(src, f)
        with open(src, encoding="utf-8") as f:
            self.original = f.read()
        self.b = orders.Bridge(self.tmp, os.path.join(self.tmp, "state"), is_game_running=lambda: True, is_cloud_off=lambda: True)
        self.b.COURT_RITE_FILES = self.files
        self.b.WORDS_FILE = os.path.join(self.tmp, "state", "words.json")

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_all_six_written_exactly(self):
        words = {11: "赏你一张内幕。", 12: '三枚金币，拿去。"别谢"。', 13: "金色的，\n收好。", 21: "记你一笔恶名\\。",
                 22: "权势减三。", 23: "罚金十枚。"}
        for code, text in words.items():
            self.b.set_court_words(code, text)
        for path in self.files:
            prior = sg_parse.load(path)["settlement_prior"]
            got = {code: prior[i]["result_text"] for i, code in enumerate(words)}
            self.assertEqual(got, words)
            with open(path, encoding="utf-8") as f:
                text = f.read()
            for code in words:                      # 换回测试前的原句，应当和原文件逐字节一致
                a, b = self.b._court_text_span(text, code)
                oa, ob = self.b._court_text_span(self.original, code)
                text = text[:a] + self.original[oa:ob] + text[b:]
            self.assertEqual(text, self.original)
        self.assertEqual(self.b.court_words(), words)

    def test_refusals(self):
        for code, text in ((40, "记一笔不在朝上说话"), (11, "   "), (11, "长" * 301)):
            with self.assertRaises(orders.Refused):
                self.b.set_court_words(code, text)
        with open(self.files[0], encoding="utf-8") as f:
            self.assertEqual(f.read(), self.original)


class GivenSultanCard(unittest.TestCase):
    def test_sultan_knows_the_card_he_gave_but_not_the_pool(self):
        save = sample("round_2.json")
        save["cards"].append({"uid": 999, "id": 2010011, "count": 1, "life": 4, "tag": {}})
        save["sudan_card_pool"] = [{"uid": 998, "id": 2010006, "life": 0}]
        out = sultan_view.view(save)
        self.assertIn({"卡": "白银奢靡卡", "期限还剩": "3 天"}, out["你给大臣的苏丹卡"])   # life 是已过天数
        self.assertNotIn("纵欲", json.dumps(out, ensure_ascii=False))                     # 卡池不给

    def test_card_in_hand_and_card_inside_a_rite(self):
        """刚发的卡（已过 0 天 → 7 天）；放进进行中仪式里的卡照样算还拿着，但不说是哪个仪式。"""
        self.assertIn({"卡": "黄金杀戮卡", "期限还剩": "7 天"}, sultan_view.view(sample("round_2.json"))["你给大臣的苏丹卡"])
        out = sultan_view.view(sample("card_in_rite.json"))
        self.assertEqual(out["你给大臣的苏丹卡"], [{"卡": "青铜纵欲卡", "期限还剩": "5 天"}])
        self.assertNotIn("测试用的长仪式", json.dumps(out, ensure_ascii=False))

    def test_broken_card_is_gone(self):
        save = sample("round_2.json")
        save["cards"] = [c for c in save["cards"] if c["id"] != 2010004]     # 折断了
        self.assertNotIn("你给大臣的苏丹卡", sultan_view.view(save))


if __name__ == "__main__":
    unittest.main()

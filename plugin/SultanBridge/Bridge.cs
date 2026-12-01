using System;
using System.Collections.Generic;
using System.IO;
using System.Text;
using System.Text.Json;
using MelonLoader;
using Il2Cpp;

[assembly: MelonInfo(typeof(SultanBridge.Bridge), "SultanBridge", "0.2.0", "sultan-bridge")]

namespace SultanBridge
{
    // AI 苏丹 · 实时桥接（MelonLoader MOD）。游戏开着时：
    //   1. 每秒把局势写到 <状态目录>/rt/live.json（心跳；只给桥接程序用，AI 苏丹不直接读）；
    //   2. 接桥接程序放下的 request.json（一道旨意），在主线程校验后只改 MOD 专用的计数器
    //      7610001 ORDER / 7610002 SEQ / 7610005 FAVOR，回执写 ack.json。
    //      之后由第一步已经测通的 MOD 事件在下一回合开始时执行，跟关着游戏下旨走同一条路；
    //   3. 接 say.json，只改 MOD 自己的召见仪式（5097611，按 guid 核对）的结算文字。
    // 不调用会推进游戏的方法，不写存档文件；拿不准就拒绝并说明原因，不重试、不猜。
    public class Bridge : MelonMod
    {
        private const int C_ORDER = 7610001, C_SEQ = 7610002, C_DONE = 7610003, C_FAVOR = 7610005;
        private static readonly int[] ModCounters = { 7610001, 7610002, 7610003, 7610004, 7610005, 7610006, 7610007 };
        private static readonly HashSet<int> Allowed = new() { 40, 1, 11, 12, 13, 21, 22, 23, 30, 99 };

        private const int SummonRite = 5097611;
        private const string SummonGuid = "7d1e5c2a-0b6f-4f3e-9a5d-c0005e3a0001";

        private string _dir, _live, _events, _request, _requestTaken, _ack, _say, _sayTaken, _sayAck;
        private float _nextLive, _nextPoll;
        private string _last;
        private int _errors;

        public override void OnInitializeMelon()
        {
            // 和桥接程序（bridge/settings.py）约好的目录：$SULTAN_BRIDGE_DIR/rt，默认 ~/.sultan_bridge/rt
            string root = Environment.GetEnvironmentVariable("SULTAN_BRIDGE_DIR");
            if (string.IsNullOrEmpty(root))
                root = Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), ".sultan_bridge");
            _dir = Path.Combine(root, "rt");
            Directory.CreateDirectory(_dir);
            _live = Path.Combine(_dir, "live.json");
            _events = Path.Combine(_dir, "events.log");
            _request = Path.Combine(_dir, "request.json");
            _requestTaken = Path.Combine(_dir, "request.taken.json");
            _ack = Path.Combine(_dir, "ack.json");
            _say = Path.Combine(_dir, "say.json");
            _sayTaken = Path.Combine(_dir, "say.taken.json");
            _sayAck = Path.Combine(_dir, "say_ack.json");
            LoggerInstance.Msg("AI 苏丹实时桥接已加载：" + _dir);
            Log("bridge start 0.2.0");
        }

        public override void OnUpdate()
        {
            float t = UnityEngine.Time.realtimeSinceStartup;
            try
            {
                if (t >= _nextPoll)
                {
                    _nextPoll = t + 0.25f;
                    if (File.Exists(_request))
                        HandleRequest();
                    if (File.Exists(_say))
                        HandleSay();
                }
                if (t >= _nextLive)
                {
                    _nextLive = t + 1f;
                    WriteLive();
                }
            }
            catch (Exception e)
            {
                if (_errors++ < 20)
                    LoggerInstance.Warning("实时桥接出错：" + e.GetType().Name + ": " + e.Message);
            }
        }

        // ---------- 局势 ----------

        private sealed class Snapshot
        {
            public bool InGame, GameOver, Settling;
            public Player Player;
            public int Round = -1;
            public Dictionary<int, int?> Counters = new();
        }

        private static Snapshot Read()
        {
            var s = new Snapshot();
            GameController gc = GameController.Inst;
            s.Player = GameApplication.datapool?.player;
            s.InGame = gc != null && s.Player != null;
            if (gc != null)
            {
                s.GameOver = gc.game_over;
                s.Settling = gc.riteSettling;
            }
            if (s.Player != null)
            {
                s.Round = s.Player.round;
                var counter = s.Player.counter;
                foreach (int id in ModCounters)
                    s.Counters[id] = counter != null && counter.ContainsKey(id) ? counter[id] : null;
            }
            return s;
        }

        private static int Value(Snapshot s, int id) => s.Counters.TryGetValue(id, out int? v) && v.HasValue ? v.Value : 0;

        private void WriteLive()
        {
            Snapshot s = Read();
            var sb = new StringBuilder();
            sb.Append("{\"in_game\":").Append(s.InGame ? "true" : "false")
              .Append(",\"game_over\":").Append(s.GameOver ? "true" : "false")
              .Append(",\"settling\":").Append(s.Settling ? "true" : "false")
              .Append(",\"round\":").Append(s.Round);
            if (s.Player != null)
                sb.Append(",\"configId\":").Append(s.Player.configId)
                  .Append(",\"over_reason\":").Append(s.Player.over_reason);
            sb.Append(",\"counters\":").Append(CountersJson(s));
            string state = sb.ToString() + "}";
            WriteAtomic(_live, sb.Append(",\"plugin\":\"SultanBridge 0.2.0\",\"t\":").Append(UnixNow().ToString("F3")).Append('}').ToString());
            if (state != _last)
            {
                Log(state);
                _last = state;
            }
        }

        private static string CountersJson(Snapshot s)
        {
            var sb = new StringBuilder("{");
            bool first = true;
            foreach (int id in ModCounters)
            {
                if (!first)
                    sb.Append(',');
                first = false;
                sb.Append('"').Append(id).Append("\":");
                int? v = s.Counters.TryGetValue(id, out int? x) ? x : null;
                sb.Append(v.HasValue ? v.Value.ToString() : "null");
            }
            return sb.Append('}').ToString();
        }

        // ---------- 旨意 ----------

        private void HandleRequest()
        {
            Snapshot s = Read();

            // 结算动画进行中先不接，下一拍再看（请求自己有过期时间，过期就拒）
            if (s.InGame && s.Settling && !Expired(_request))
                return;

            try
            {
                File.Move(_request, _requestTaken, true);
            }
            catch (IOException)
            {
                return; // 桥接程序已经撤回
            }

            string nonce = null;
            int seq = 0, code = 0;
            var undo = new List<(int Id, int? Old)>();
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(_requestTaken));
                JsonElement r = doc.RootElement;
                nonce = r.GetProperty("nonce").GetString();
                seq = r.GetProperty("seq").GetInt32();
                code = r.GetProperty("code").GetInt32();
                double expires = r.GetProperty("expires").GetDouble();
                int? favor = r.TryGetProperty("favor", out JsonElement f) && f.ValueKind == JsonValueKind.Number ? f.GetInt32() : null;

                string why = Check(s, seq, code, favor, expires);
                if (why != null)
                {
                    Ack(nonce, "refused", why, seq, code, s);
                    return;
                }

                var player = s.Player;
                if (favor.HasValue)
                    Set(player, C_FAVOR, favor.Value, undo);
                Set(player, C_ORDER, code, undo);
                Set(player, C_SEQ, seq, undo);    // SEQ 最后写：MOD 事件看 SEQ−DONE，写完它才算交出去

                Snapshot after = Read();
                if (Value(after, C_ORDER) != code || Value(after, C_SEQ) != seq
                    || (favor.HasValue && Value(after, C_FAVOR) != favor.Value))
                {
                    string got = CountersJson(after);
                    Restore(player, undo);
                    Ack(nonce, "refused", "写入后读回不一致（" + got + "），已改回原样。", seq, code, Read());
                    return;
                }
                Ack(nonce, "applied", null, seq, code, after);
            }
            catch (Exception e)
            {
                string restored = "";
                if (undo.Count > 0)
                {
                    try
                    {
                        Restore(s.Player, undo);
                        restored = "已把写了一半的计数器改回原样。";
                    }
                    catch (Exception e2)
                    {
                        restored = "⚠ 改回原样也失败了（" + e2.Message + "），计数器可能是半截状态，要人工看。";
                    }
                }
                Ack(nonce, "refused", "插件处理出错：" + e.GetType().Name + ": " + e.Message + " " + restored, seq, code, Read());
            }
            finally
            {
                TryDelete(_requestTaken);
            }
        }

        private static string Check(Snapshot s, int seq, int code, int? favor, double expires)
        {
            if (UnixNow() > expires)
                return "旨意送到时已经过期，没有写入。";
            if (!s.InGame)
                return "玩家现在不在局里（标题画面或读档中），没有写入。";
            if (s.GameOver)
                return "这一局已经结束，没有写入。";
            if (!Allowed.Contains(code))
                return $"旨意编码 {code} 不在插件的白名单里，没有写入。";
            int order = Value(s, C_ORDER), sq = Value(s, C_SEQ), done = Value(s, C_DONE);
            if (order != 0 || sq != done)
                return $"上一道旨意还没执行完（ORDER={order}，SEQ={sq}，DONE={done}），一次只能下一道。";
            if (seq != done + 1)
                return $"序号对不上：这道是第 {seq} 道，游戏里已执行到第 {done} 道。请先 status 再下旨。";
            if (favor.HasValue && (favor.Value < -10 || favor.Value > 10))
                return $"宠信 {favor.Value} 超出 −10…10。";
            return null;
        }

        // 跟游戏自己的 counter 操作一样：改字典里的值，再发 OnCounterChanged 通知
        private static void Set(Player player, int id, int value, List<(int Id, int? Old)> undo)
        {
            var counter = player.counter;
            int? old = counter.ContainsKey(id) ? counter[id] : null;
            undo.Add((id, old));
            counter[id] = value;
            player.NotifyCounterChanged(id, value, old ?? 0);
        }

        private static void Restore(Player player, List<(int Id, int? Old)> undo)
        {
            var counter = player.counter;
            for (int i = undo.Count - 1; i >= 0; i--)
            {
                (int id, int? old) = undo[i];
                int now = counter.ContainsKey(id) ? counter[id] : 0;
                if (old.HasValue)
                    counter[id] = old.Value;
                else
                    counter.Remove(id);
                player.NotifyCounterChanged(id, old ?? 0, now);
            }
            undo.Clear();
        }

        private void Ack(string nonce, string status, string reason, int seq, int code, Snapshot s)
        {
            var sb = new StringBuilder("{");
            sb.Append("\"nonce\":").Append(JsonSerializer.Serialize(nonce ?? ""))
              .Append(",\"status\":\"").Append(status).Append('"')
              .Append(",\"reason\":").Append(reason == null ? "null" : JsonSerializer.Serialize(reason))
              .Append(",\"seq\":").Append(seq)
              .Append(",\"code\":").Append(code)
              .Append(",\"round\":").Append(s.Round)
              .Append(",\"counters\":").Append(CountersJson(s))
              .Append(",\"t\":").Append(UnixNow().ToString("F3"))
              .Append('}');
            WriteAtomic(_ack, sb.ToString());
            Log($"order seq={seq} code={code} {status}{(reason == null ? "" : " " + reason)}");
        }

        // ---------- 召见台词 ----------

        private void HandleSay()
        {
            try
            {
                File.Move(_say, _sayTaken, true);
            }
            catch (IOException)
            {
                return;
            }

            string nonce = null, status = "refused", reason = null;
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(_sayTaken));
                JsonElement r = doc.RootElement;
                nonce = r.GetProperty("nonce").GetString();
                string text = r.GetProperty("text").GetString();
                double expires = r.GetProperty("expires").GetDouble();

                RiteNode rite = GameApplication.datapool?.config?.rite?.TryGetValue(SummonRite);
                var settlement = rite?.settlement;
                if (UnixNow() > expires)
                    reason = "台词送到时已经过期，没有改。";
                else if (string.IsNullOrWhiteSpace(text) || text.Length > 400)
                    reason = "台词要有内容，且不超过 400 字。";
                else if (settlement == null || settlement.Length < 1 || settlement[0] == null)
                    reason = "游戏内存里找不到 MOD 的召见仪式（MOD 没加载？）。";
                else if (settlement[0].guid != SummonGuid)
                    reason = "召见仪式的结算不是 MOD 的那一条（guid 不对），没有改。";
                else
                {
                    settlement[0].result_text = text;
                    status = settlement[0].result_text == text ? "applied" : "refused";
                    reason = status == "applied" ? null : "写入后读回不一致。";
                }
            }
            catch (Exception e)
            {
                reason = "插件处理出错：" + e.GetType().Name + ": " + e.Message;
            }
            finally
            {
                TryDelete(_sayTaken);
            }

            var sb = new StringBuilder("{");
            sb.Append("\"nonce\":").Append(JsonSerializer.Serialize(nonce ?? ""))
              .Append(",\"status\":\"").Append(status).Append('"')
              .Append(",\"reason\":").Append(reason == null ? "null" : JsonSerializer.Serialize(reason))
              .Append(",\"t\":").Append(UnixNow().ToString("F3"))
              .Append('}');
            WriteAtomic(_sayAck, sb.ToString());
            Log("say " + status + (reason == null ? "" : " " + reason));
        }

        // ---------- 小工具 ----------

        private static bool Expired(string path)
        {
            try
            {
                using var doc = JsonDocument.Parse(File.ReadAllText(path));
                return UnixNow() > doc.RootElement.GetProperty("expires").GetDouble();
            }
            catch (Exception)
            {
                return true; // 读不了就交给 HandleRequest 去拒
            }
        }

        private static double UnixNow() => DateTimeOffset.UtcNow.ToUnixTimeMilliseconds() / 1000.0;

        private static void WriteAtomic(string path, string text)
        {
            string tmp = path + ".tmp";
            File.WriteAllText(tmp, text + "\n");
            File.Move(tmp, path, true);
        }

        private static void TryDelete(string path)
        {
            try
            {
                File.Delete(path);
            }
            catch (Exception)
            {
            }
        }

        private void Log(string line)
        {
            try
            {
                File.AppendAllText(_events, DateTime.Now.ToString("yyyy-MM-ddTHH:mm:ss") + " " + line + "\n");
            }
            catch (Exception e)
            {
                if (_errors++ < 20)
                    LoggerInstance.Warning("实时桥接写日志失败：" + e.Message);
            }
        }
    }
}

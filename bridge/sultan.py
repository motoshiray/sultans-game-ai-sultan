#!/usr/bin/env python3
"""AI 当苏丹用的入口：看局势、下旨、解除暂停。

  python3 sultan.py status                    苏丹看得见的局势 + 最近一道旨意的状态
  python3 sultan.py codes                     能下的旨意
  python3 sultan.py issue 40 --why "……"       下旨（可加 --favor -2…2 改宠信）
  python3 sultan.py resume "看过了，继续"      桥接暂停后，玩家和苏丹看过原因再解除
  python3 sultan.py newrun "上一局死刑结束"    玩家开了新的一局后：旧局的旨意归档，从头计数
  python3 sultan.py say "……"                  召见时你要对大臣说的话（游戏开着当场换上；关着则重开后生效）
  python3 sultan.py words                     看六句赏罚的话（上朝结算时弹出）
  python3 sultan.py words 11 "……"             写「轻赏」那句（11/12/13 赏、21/22/23 罚；重开游戏后生效）

下旨前提：这款游戏的 Steam 云存档已关、上一道旨意已回执，并且满足下面一条：
  · 游戏完全退出（写进存档，玩家打开游戏、继续游戏后生效）；或
  · 游戏开着、玩家在局里、实时插件在（当场交进游戏，不用退出），且你看过 status 之后玩家还没过下一天。
旨意都在下一回合开始时执行；赏罚在下一次上朝时执行。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import orders  # noqa: E402
import settings  # noqa: E402
import save_reader as S  # noqa: E402
import sultan_view  # noqa: E402


def bridge():
    accounts = S.account_dirs()
    if len(accounts) != 1:
        sys.exit(f"找到 {len(accounts)} 个存档账号，不知道用哪个：{accounts}")
    return orders.Bridge(accounts[0], settings.STATE_DIR)


def status(b):
    data, c, paused = b.reconcile()
    prev_path = S.round_frames(b.account_dir).get((data["round"] - 1, True))
    prev = S.load(prev_path)[0] if prev_path else None
    favor = c[S.C_FAVOR] if b.ledger["orders"] else None    # 只有苏丹自己动过宠信才报
    line = b.intel_report(data, c)
    out = sultan_view.view(data, prev=prev, order_status=b.order_status(), favor=favor, intel=[line] if line else None)
    b.mark_status(b.ledger["last_read"]["round"])
    print(json.dumps(out, ensure_ascii=False, indent=1))
    if not os.path.exists(b.target):
        print("\n这一局已经结束了（上面是最后一天的局势）。玩家开新局、进局以后，跑 newrun 归档旧账、从头计数。")
    if paused:
        print(f"\n⚠ 桥接暂停：{paused}")


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("codes")
    p = sub.add_parser("issue")
    p.add_argument("code", type=int)
    p.add_argument("--favor", type=int, default=0, choices=range(-2, 3))
    p.add_argument("--why", default="")
    r = sub.add_parser("resume")
    r.add_argument("note")
    nr = sub.add_parser("newrun")
    nr.add_argument("note")
    w = sub.add_parser("say")
    w.add_argument("text")
    cw = sub.add_parser("words")
    cw.add_argument("code", type=int, nargs="?")
    cw.add_argument("text", nargs="?")
    a = ap.parse_args()

    if a.cmd == "codes":
        for code, name in orders.ENABLED.items():
            print(code, name)
        return
    b = bridge()
    if a.cmd == "status":
        status(b)
    elif a.cmd == "issue":
        b.reconcile()
        try:
            seq = b.issue(a.code, favor_delta=a.favor, reason=a.why)
        except orders.Refused as e:
            sys.exit(f"没有下旨：{e}")
        name = orders.ENABLED[a.code]
        when = "下一次上朝时执行" if 11 <= a.code <= 23 else "下一回合开始时执行"
        if b.ledger["orders"][-1].get("mode") == "realtime":
            print(f"第 {seq} 道旨意「{name}」已经交进游戏（玩家不用退出），{when}。")
        else:
            print(f"第 {seq} 道旨意「{name}」已写入存档。请 玩家打开游戏、继续游戏，{when}。")
    elif a.cmd == "say":
        try:
            how = b.set_summon_words(a.text)
        except orders.Refused as e:
            sys.exit(f"没有写入：{e}")
        if how == "live":
            print("台词已经当场换上：玩家这次赴约结算时就会弹出（以后重开游戏也是这句）。")
        else:
            print("台词已写进召见。玩家重开游戏后，赴约结算时会弹出。")
    elif a.cmd == "words":
        if a.code is None:
            for code, text in b.court_words().items():
                print(f"{code} {orders.Bridge.COURT_WORDS[code]}：{text}")
            return
        if a.text is None:
            sys.exit("要写的话放在编码后面，例如：python3 sultan.py words 11 \"……\"")
        try:
            b.set_court_words(a.code, a.text)
        except orders.Refused as e:
            sys.exit(f"没有写入：{e}")
        live = " 游戏现在开着，这句要等 玩家重开游戏后才用上。" if orders.game_running() else ""
        print(f"「{orders.Bridge.COURT_WORDS[a.code]}」那句已写进上朝结算。{live}")
    elif a.cmd == "newrun":
        try:
            b.new_run(a.note)
        except orders.Refused as e:
            sys.exit(f"没有归档：{e}")
        print("上一局的旨意已归档，账本从头计数。")
    elif a.cmd == "resume":
        b.resume(a.note)
        print("已解除暂停。")


if __name__ == "__main__":
    main()

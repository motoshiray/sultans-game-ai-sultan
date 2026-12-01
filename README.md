# AI 苏丹（Sultan's Game MOD）

让一个 AI 来当《苏丹的游戏》（Sultan's Game）里的苏丹。你照常当大臣玩，AI 只看「苏丹亲眼看得见的局势」，用一道道**旨意**真的改变游戏：记一笔、召见、上朝时赏罚、猜忌，甚至死刑。

*An AI plays the Sultan in Sultan's Game. You play the minister as usual; the AI sees only what the Sultan would witness and issues orders (note, summon, rewards/punishments at court, suspicion, execution) that really change your game. Orders are delivered either by editing the save while the game is closed, or live through a MelonLoader plugin. macOS / Apple Silicon only so far.*

> 粉丝自制项目，与游戏开发商 DoubleCross 无关。**本仓库不包含任何游戏原版内容**：需要改原版文件的部分，都由 `mod/build_mod.py` 从你自己电脑上装的游戏现场生成。

## 怎么运作

```
AI 苏丹 ──sultan.py issue──▶ 桥接（bridge/）──▶ 写入 MOD 专用计数器 7610001–7610007
                                   │                 · 游戏关着：改存档（写前备份、写后读回核对）
                                   │                 · 游戏开着：交给游戏里的 SultanBridge 插件改内存
                                   ▼
                     游戏里的 MOD 事件在下一回合开局执行旨意（赏罚在下一次上朝结算时）
                                   │
AI 苏丹 ◀──sultan.py status── 对账：已落地 / 挂着 / 丢失 / 回档，一律报告，不自动重发
```

- **一次只在途一道旨意**：写 `SEQ = DONE + 1`，MOD 执行时 `DONE + 1`。每道旨意只执行一次，读档、回退不会重放。
- **出事就暂停，不自作主张**：发现回档（已执行的旨意被退掉）、旨意丢失（写进去后被读旧档/回退/没存档就关游戏）、挂太久，桥接暂停并说明原因，等人看过再 `resume`。
- **苏丹只看得见他该看见的**：`status` 只报苏丹在场的仪式、当面呈上的卡、他发出的苏丹卡和期限，以及一条有意模糊的「密报」。不给卡池、ID、数值。AI 苏丹应当只用 `sultan.py`，不去读存档或配置（这条靠自觉）。
- **原版优先**：赏罚分支给原版的特殊结算让路（例如朝会上有人当众造反，照原版处理）。

## 旨意

| 编码 | 旨意 | 游戏里发生什么 | 什么时候 |
|---|---|---|---|
| 40 | 记一笔 | 只弹一句「苏丹记下了一笔」 | 下一回合开局 |
| 1 | 召见 | 宫廷里开出「苏丹召见」，3 回合内可赴约；赴约时弹出苏丹的话（`say`） | 下一回合开局 |
| 11 / 12 / 13 | 轻 / 中 / 重赏 | 一张「内幕」/ 3 金币 / 一张金色情报 | 下一次上朝结算 |
| 21 / 22 / 23 | 轻 / 中 / 重罚 | +1 恶名 / −3 权势 / −10 金币（中、重罚不够扣就不执行，挂着） | 下一次上朝结算 |
| 30 | 猜忌 | 一张原版七日猜忌卡 | 下一回合开局 |
| 99 | 死刑 | 走原版结局「伴君如伴虎」，这一局结束 | 下一回合开局 |

另有「眼线」：你做某些事时（例如私下用谋反思潮、招来谗言、买书）有一定概率被侍从报告，苏丹在 `status` 里最多每三回合看到一句「近日有可疑往来」，而且可能冤枉人。

实测（2026-11/12，Unity 2022.3.62f2 版游戏）：除中罚（权势不够没跑到）和密报（自然触发，还没碰上）外，上面每一道都在游戏里测通过，游戏开着、关着两种送达方式都测过。

## 需要

- macOS（Apple Silicon 上测的），Steam 版《苏丹的游戏》。
- Python 3.9+（只用标准库）。
- **关掉这款游戏的 Steam 云存档**（Steam → 属性 → 常规）。开着的话桥接拒绝下旨，以免被云端旧档覆盖。
- 可选「游戏开着也能下旨」：.NET SDK、自己编译的 MelonLoader（见 [melonloader/README.md](melonloader/README.md)）。

## 开始

1. 生成并安装 MOD（从你自己的游戏配置生成）：
   ```bash
   python3 mod/build_mod.py --install
   ```
   在游戏标题画面的「模组管理」里启用，开**新游戏**。
2. （可选）在 `~/.sultan_bridge/config.json` 里改设置，例如苏丹的名字，见 [config.example.json](config.example.json)。改了名字要重新生成。
3. AI 苏丹用的命令（都在 `bridge/` 下）：
   ```bash
   python3 bridge/sultan.py status                 # 苏丹看得见的局势
   python3 bridge/sultan.py codes                  # 能下的旨意
   python3 bridge/sultan.py issue 40 --why "……"    # 下旨（--favor -2…2 顺便改宠信）
   python3 bridge/sultan.py say "近前来……"         # 召见时要说的话
   python3 bridge/sultan.py words 11 "……"          # 上朝赏罚时说的话（六档各一句；重开游戏后生效）
   python3 bridge/sultan.py resume "看过了"          # 暂停后，人看过原因再解除
   python3 bridge/sultan.py newrun "上一局结束"      # 开了新的一局后，把旧局的旨意归档
   ```
4. 节奏：
   - **游戏关着**：玩家退出游戏 → `status` → `issue` → 玩家继续游戏。
   - **游戏开着**（装了插件）：玩家在局里、不在结算画面时 `status` → `issue`，不用退出。看完 `status` 以后玩家过了一天，就要重新 `status`。

## 游戏开着也能下旨（可选）

`plugin/SultanBridge/` 是一个 MelonLoader MOD。它每秒把局势写到 `~/.sultan_bridge/rt/live.json`，接桥接放下的旨意，在游戏主线程校验后**只改 MOD 专用计数器**，然后照样由 MOD 事件执行。它不写存档文件，拿不准就拒绝并说明原因。

macOS 上原生（arm64）跑 MelonLoader 目前还要自己编译，并给这款游戏打一个「钉死钩子地址」的补丁，步骤和原因见 [melonloader/README.md](melonloader/README.md)。**游戏一更新，钉死的地址就失效**（MOD 会安全地退回不加载），要用 `tools/retrace_hooks.py` 重新追一遍。

```bash
cd plugin/SultanBridge && dotnet build -c Release
cp bin/Release/net6.0/SultanBridge.dll "<游戏目录>/Mods/"
```

## 测试

```bash
cd bridge && python3 -m unittest -v tests.test_bridge
```

只用 `bridge/tests/fixtures/` 里的合成数据（`make_fixtures.py` 生成），不需要装游戏。

## 目录

| 目录 | 内容 |
|---|---|
| `mod/` | `build_mod.py`：从你的游戏生成 MOD；`src/`：原创的事件、抽签池、上朝分支模板 |
| `bridge/` | 桥接：下旨、对账、苏丹视野；`sultan.py` 是命令行入口 |
| `plugin/SultanBridge/` | 游戏里的实时插件（C#，MelonLoader） |
| `melonloader/` | 给 MelonLoader 的补丁和编译说明 |
| `tools/` | 追 arm64 钩子地址、列 Il2Cpp 代理类型的只读小工具 |

## 许可

本仓库的代码以 MIT 许可发布（见 [LICENSE](LICENSE)）。`melonloader/` 下的补丁修改的是 MelonLoader（Apache-2.0），见 [NOTICE.md](NOTICE.md)。《苏丹的游戏》及其内容归其开发商所有，本仓库不包含、也不分发任何游戏文件。

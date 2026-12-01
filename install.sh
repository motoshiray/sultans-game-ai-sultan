#!/bin/bash
# AI 苏丹 · 一键安装（macOS / Apple Silicon，Steam 版《苏丹的游戏》）
#
#   ./install.sh               装 MelonLoader + 实时插件 + 生成并安装 MOD（推荐）
#   ./install.sh --mod-only    只生成并安装 MOD（下旨时要退出游戏，不注入任何东西）
#   ./install.sh --game-dir DIR   游戏不在 Steam 默认位置时指定
#
# 动游戏文件夹之前，会把原来的 MelonLoader 相关文件备份到 ~/.sultan_bridge/backup/<时间>/。
# 卸载：./uninstall.sh
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
GAME="$HOME/Library/Application Support/Steam/steamapps/common/Sultan's Game"
MOD_ONLY=0
while [ $# -gt 0 ]; do
    case "$1" in
        --mod-only) MOD_ONLY=1 ;;
        --game-dir) GAME="$2"; shift ;;
        -h|--help) sed -n '2,10p' "$0"; exit 0 ;;
        *) echo "不认识的参数：$1" >&2; exit 2 ;;
    esac
    shift
done
APP="$GAME/Sultan's Game.app"
GA="$APP/Contents/Frameworks/GameAssembly.dylib"
BIN="$HERE/bin"
KNOWN_UUID="8CB92224-DE50-315C-89C1-3BF4C69D16C3"

say() { printf '%s\n' "$*"; }
die() { printf '✗ %s\n' "$*" >&2; exit 1; }

# ---- 检查 ----
[ "$(uname -s)" = "Darwin" ] || die "只支持 macOS。"
[ -d "$APP" ] || die "找不到游戏：$APP（用 --game-dir 指定游戏文件夹）"
command -v python3 >/dev/null || die "需要 python3（装 Xcode 命令行工具即可：xcode-select --install）"
if pgrep -f "Sultan's Game.app/Contents/MacOS" >/dev/null; then die "游戏还开着，请先完全退出（Cmd+Q）。"; fi

if [ "$MOD_ONLY" = 0 ]; then
    [ "$(uname -m)" = "arm64" ] || die "实时插件只支持 Apple Silicon。Intel Mac 请用 --mod-only。"
    [ -f "$BIN/melonloader/MelonLoader.Bootstrap.dylib" ] || die "没有找到编好的 MelonLoader（bin/）。请从 GitHub 发布页下载完整压缩包，或用 --mod-only。"
    uuid="$(dwarfdump --uuid "$GA" 2>/dev/null | awk '/arm64/ {print $2}')"
    if [ "$uuid" != "$KNOWN_UUID" ]; then
        say "⚠ 你的游戏版本（GameAssembly $uuid）和测试过的版本不同。"
        say "  MelonLoader 能装，但钉死的钩子地址对不上，实时插件会安全地不加载（MOD 本身照常能用，下旨时要退出游戏）。"
        say "  要适配新版本，见 melonloader/README.md 里「游戏更新以后」。"
        read -r -p "  仍然继续安装？[y/N] " ans
        [ "$ans" = "y" ] || [ "$ans" = "Y" ] || exit 1
    fi
fi

# ---- 生成并安装 MOD（从你自己的游戏配置生成）----
say "→ 生成 MOD…"
python3 "$HERE/mod/build_mod.py" --install --game-config "$APP/Contents/Resources/Data/StreamingAssets/config"

if [ "$MOD_ONLY" = 1 ]; then
    say ""
    say "✓ 装好了（只有 MOD）。在游戏标题画面「模组管理」里启用它，开新游戏。"
    exit 0
fi

# ---- 备份并装 MelonLoader + 插件 ----
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP="$HOME/.sultan_bridge/backup/$STAMP"
for f in MelonLoader MelonLoader.Bootstrap.dylib melonloader-launch.sh Mods; do
    if [ -e "$GAME/$f" ]; then
        mkdir -p "$BACKUP"
        cp -Rp "$GAME/$f" "$BACKUP/"
    fi
done
[ -d "$BACKUP" ] && say "→ 原来的文件已备份到 $BACKUP"

say "→ 装 MelonLoader 和实时插件…"
rm -rf "$GAME/MelonLoader/net6" "$GAME/MelonLoader/net35" "$GAME/MelonLoader/net472" "$GAME/MelonLoader/Dependencies/SupportModules"
mkdir -p "$GAME/MelonLoader" "$GAME/Mods"
cp -Rp "$BIN/melonloader/MelonLoader/." "$GAME/MelonLoader/"
cp -p "$BIN/melonloader/MelonLoader.Bootstrap.dylib" "$BIN/melonloader/melonloader-launch.sh" "$GAME/"
cp -p "$BIN/Mods/SultanBridge.dll" "$GAME/Mods/"
chmod +x "$GAME/melonloader-launch.sh"
# 从网上下载的压缩包会带隔离标记，系统会拦住注入的 dylib：只清我们刚装的这些文件
xattr -dr com.apple.quarantine "$GAME/MelonLoader" "$GAME/MelonLoader.Bootstrap.dylib" "$GAME/melonloader-launch.sh" "$GAME/Mods/SultanBridge.dll" 2>/dev/null || true

cat <<EOF

✓ 装好了。还有三件事要你自己做：

  1. Steam → 苏丹的游戏 → 属性 → 常规 → 启动选项，粘贴这一行：
     "$GAME/melonloader-launch.sh" %command%

  2. 同一页关掉这款游戏的 Steam 云存档（开着的话桥接会拒绝下旨，以免被云端旧档覆盖）。

  3. 启动游戏（第一次会多等一会儿：MelonLoader 要下载运行时并生成代码），
     在标题画面「模组管理」里启用「AI $(python3 -c "import sys; sys.path.insert(0, '$HERE/bridge'); import settings; print(settings.SULTAN_NAME)")」，开新游戏。

成功的话，$GAME/MelonLoader/Latest.log 里会有：
  Using 7/7 pinned Il2CppInterop targets … / Support Module Loaded … / SultanBridge

之后让你的 AI 读 docs/给AI苏丹的说明.md，用 bridge/sultan.py 当苏丹。
EOF

#!/bin/bash
# AI 苏丹 · 卸载：删掉 MelonLoader、实时插件和 MOD。存档不动。
#   ./uninstall.sh [--game-dir DIR]
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
GAME="$HOME/Library/Application Support/Steam/steamapps/common/Sultan's Game"
[ "${1:-}" = "--game-dir" ] && GAME="$2"

if pgrep -f "Sultan's Game.app/Contents/MacOS" >/dev/null; then echo "✗ 游戏还开着，请先完全退出（Cmd+Q）。" >&2; exit 1; fi

MOD_DIR="$(python3 -c "import sys; sys.path.insert(0, '$HERE/bridge'); import settings; print(settings.MOD_DIR)")"
echo "要删除："
echo "  $GAME/MelonLoader/ MelonLoader.Bootstrap.dylib melonloader-launch.sh Mods/SultanBridge.dll"
echo "  以及 MelonLoader 首次运行生成的 $GAME/UserData/ UserLibs/ Plugins/（如果有）"
echo "  MOD：$MOD_DIR"
read -r -p "确定？[y/N] " ans
[ "$ans" = "y" ] || [ "$ans" = "Y" ] || exit 1

rm -rf "$GAME/MelonLoader" "$GAME/MelonLoader.Bootstrap.dylib" "$GAME/melonloader-launch.sh" "$GAME/Mods/SultanBridge.dll" \
       "$GAME/UserData" "$GAME/UserLibs" "$GAME/Plugins"
rmdir "$GAME/Mods" 2>/dev/null || true
rm -rf "$MOD_DIR"

cat <<'EOF'
✓ 删好了。还有两件事：
  1. Steam → 苏丹的游戏 → 属性 → 启动选项：清空。
  2. Steam → 属性 → 已安装文件 → 验证游戏文件的完整性。
桥接的状态（账本、台词）在 ~/.sultan_bridge/，不需要了可以自己删。
EOF

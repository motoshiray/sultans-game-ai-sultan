# 在 macOS（Apple Silicon）上原生跑 MelonLoader

> ⚠ 实验性质。动手前备份存档；随时可以卸载（见文末）。只在《苏丹的游戏》Unity 2022.3.62f2、arm64 GameAssembly UUID `8CB92224-DE50-315C-89C1-3BF4C69D16C3` 上测过。

## 为什么要自己编译

1. MelonLoader 正式版的 Mac 包只有 x64；开发版 arm64 构建在这款游戏上会崩（SIGILL）：Dobby 的 16 字节内联钩子盖坏了只有 4 字节长的 `il2cpp_resolve_icall`。上游 PR #1231（Igorchk/MelonLoader）修了这个问题。
2. PR #1231 按 GameAssembly 的**本地符号**找 Il2CppInterop 要钩的函数，但这款游戏的 GameAssembly **只有导出符号**，找不到就退回 Il2CppInterop 的 x86 专用扫描器，在 arm64 上什么都找不到，支持模块加载失败。
3. 所以 `pinned-hook-targets.patch` 给它加了一张按 arm64 切片 LC_UUID 钉死的目标表。地址是手工追出来的，`../tools/retrace_hooks.py` 能从导出函数自动重追。每个目标在使用前都会核对开头 8 条指令：游戏一更新，对不上就不用，支持模块安全地起不来，不会钩错地方。

## 编译

```bash
git clone https://github.com/Igorchk/MelonLoader.git ml && cd ml
git checkout 4d71b436bb208515d8faa5e66d69b50d1507942e      # PR #1231
git apply ../pinned-hook-targets.patch
# 命令行工具里旧版 clang 默认 gnu++98，osxentry.cpp 需要 C++17：在 PATH 前面放一个 g++ 包装
mkdir -p ../toolwrap && printf '#!/bin/bash\nexec /usr/bin/g++ -std=c++17 "$@"\n' > ../toolwrap/g++ && chmod +x ../toolwrap/g++
export PATH=$PWD/../toolwrap:$PATH
dotnet restore -p:Platform=arm64 -p:ForceRID=osx-arm64
dotnet build --no-restore -c Release -p:Platform=arm64 -p:ForceRID=osx-arm64
```

产物在 `Output/Release/osx-arm64/`，整份拷进游戏目录（`…/steamapps/common/Sultan's Game/`）。

## 启动脚本的两处改动

Steam 客户端是 Intel 程序，它会把游戏也拉成 x86_64，arm64 的 MelonLoader 注入就会失败。所以要改游戏目录里的 `melonloader-launch.sh`，把最后的启动换成：

```bash
# 照 PR #1231：别让 JIT 在 Harmony 改道后重新编译方法
export DOTNET_TieredCompilation=0
# arch 是系统程序，会清掉 DYLD_ 环境变量，所以用 -e 原样交给游戏进程；不带 Steam 自己注入的库
exec /usr/bin/arch -arm64 -e DYLD_INSERT_LIBRARIES="$DYLD_INSERT_LIBRARIES" -e DYLD_LIBRARY_PATH="$DYLD_LIBRARY_PATH" "$@"
```

Steam 启动选项：`"<游戏目录>/melonloader-launch.sh" %command%`。

## 认得出成功

`<游戏目录>/MelonLoader/Latest.log` 里依次出现：

```
Using 7/7 pinned Il2CppInterop targets for Sultan's Game 2022.3.62f2 (GameAssembly 8CB92224…)
[Il2CppInterop] Registered mono type MelonLoader.Support.MonoEnumeratorWrapper in il2cpp domain
Support Module Loaded: …/Il2Cpp.dll
```

## 游戏更新以后

```bash
python3 ../tools/retrace_hooks.py "<游戏目录>/Sultan's Game.app/Contents/Frameworks/GameAssembly.dylib"
```

它从导出函数沿着验证过的 arm64 路径自动重追 7 个目标，打印可以贴进补丁 `PinnedBuilds` 的表。路径对不上会直接报错，不会乱猜。结果仍要拿反汇编人工核对一遍。

## 注意

- 这款游戏没有本地符号，MelonLoader「函数太小就拒绝下钩子」的检查对游戏方法不起作用。自己给游戏方法下 Harmony 钩子时，要先确认目标方法至少 16 字节。
- 卸载：清空 Steam 启动选项，删掉游戏目录里 MelonLoader 加的文件（`MelonLoader.Bootstrap.dylib`、`melonloader-launch.sh`、`MelonLoader/`、`Mods/` 等），再在 Steam 里「验证游戏文件完整性」。

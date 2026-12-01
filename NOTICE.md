# 第三方说明 / Third-party notices

- **MelonLoader**（https://github.com/LavaGang/MelonLoader ，PR #1231 分支 https://github.com/Igorchk/MelonLoader ）以 Apache License 2.0 发布。
  `melonloader/pinned-hook-targets.patch` 修改了其中 `MelonLoader/Fixes/Il2CppInterop/Il2CppInteropMacOSSymbolHooksFix.cs`：
  在找不到本地符号时，改用按 GameAssembly LC_UUID 钉死、使用前核对指令的钩子目标表。该补丁随 MelonLoader 以 Apache-2.0 许可提供。
- 发布页的压缩包（`bin/melonloader/`）带有编译好的 MelonLoader 及其依赖（Il2CppInterop〔LGPL-3.0〕、HarmonyX、Dobby、AsmResolver 等），
  均未修改（MelonLoader 自身只打了上面那个补丁），许可证原文和第三方声明在 `bin/melonloader/MelonLoader/Documentation/`（LICENSE.md、NOTICE.txt）。
  其中二进制只把编译时嵌入的本机调试路径替换成了同长度的中性字符串，并去掉了调试符号文件。
  源码：MelonLoader https://github.com/LavaGang/MelonLoader ；PR #1231 提交 4d71b436bb208515d8faa5e66d69b50d1507942e。
- **《苏丹的游戏》（Sultan's Game）**及其全部内容归其开发商所有。本仓库不包含、不分发任何游戏文件或游戏数据；
  需要用到原版配置的地方，由 `mod/build_mod.py` 在使用者本机从其自己安装的游戏中生成。

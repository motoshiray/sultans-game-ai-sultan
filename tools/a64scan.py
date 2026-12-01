#!/usr/bin/env python3
"""只读：在 GameAssembly.dylib 的 arm64 切片上模拟 Il2CppInterop 的 XrefScannerLowLevel.JumpTargets。

x86 版语义：线性往下解码；遇到 ret（且不忽略）就停；call 和 jmp 都记下目标；
函数里第一个控制流指令如果就是无条件 jmp（即整个函数是个跳板），记下后停。
arm64 上：BL = call；B imm26 = jmp。函数内部的 B（跳过一段代码）在 x86 上多半是短跳被过滤掉，
这里按距离近似：目标落在 [起点, 当前位置+MAX_LOCAL] 之内的 B 当作函数内跳转，不记。
"""
import struct
import sys

MAX_LOCAL = 0x800      # 函数内 B 的经验距离上限
MAX_INSNS = 4096


class Image:
    def __init__(self, path):
        data = open(path, "rb").read()
        magic = struct.unpack(">I", data[:4])[0]
        if magic == 0xCAFEBABE:                       # fat
            n = struct.unpack(">I", data[4:8])[0]
            for i in range(n):
                cputype, _, off, size, _ = struct.unpack(">iiIII", data[8 + i * 20: 28 + i * 20])
                if cputype == 0x0100000C:             # arm64
                    data = data[off:off + size]
                    break
        self.data = data
        ncmds = struct.unpack("<I", data[16:20])[0]
        p = 32
        self.segs = []
        for _ in range(ncmds):
            cmd, size = struct.unpack("<II", data[p:p + 8])
            if cmd == 0x19:                           # LC_SEGMENT_64
                vmaddr, vmsize, fileoff, filesize = struct.unpack("<QQQQ", data[p + 24:p + 56])
                self.segs.append((vmaddr, vmsize, fileoff, filesize))
            p += size

    def u32(self, addr):
        for vm, vs, fo, fs in self.segs:
            if vm <= addr < vm + fs:
                o = fo + (addr - vm)
                return struct.unpack("<I", self.data[o:o + 4])[0]
        raise ValueError(hex(addr))


def jump_targets(img, start, ignore_ret=False, verbose=False):
    out = []
    first_flow = True
    pc = start
    for _ in range(MAX_INSNS):
        ins = img.u32(pc)
        if ins == 0xD65F03C0 and not ignore_ret:      # ret
            if verbose: print(f"  {pc:#x} ret")
            break
        if (ins & 0xFC000000) in (0x94000000, 0x14000000):
            imm = ins & 0x03FFFFFF
            if imm & 0x02000000:
                imm -= 0x04000000
            target = pc + imm * 4
            is_call = (ins & 0xFC000000) == 0x94000000
            local = (not is_call) and start <= target <= pc + MAX_LOCAL
            if verbose: print(f"  {pc:#x} {'bl' if is_call else 'b '} {target:#x}{'  (local)' if local else ''}")
            if not local:
                out.append(target)
                if first_flow and not is_call:
                    break
            first_flow = False
        elif (ins & 0xFF000010) == 0x54000000 or (ins & 0x7E000000) in (0x34000000, 0x36000000):
            first_flow = False                        # b.cond / cbz / tbz：控制流，但不记
        elif (ins & 0xFFFFFC1F) in (0xD63F0000, 0xD61F0000):
            if verbose: print(f"  {pc:#x} {'blr' if ins & 0x200000 else 'br'}")
            first_flow = False
        pc += 4
    return out


if __name__ == "__main__":
    img = Image(sys.argv[1])
    for a in sys.argv[2:]:
        ig = a.endswith("!")
        addr = int(a.rstrip("!"), 16)
        print(f"{addr:#x}{' (ignore ret)' if ig else ''}:", [hex(t) for t in jump_targets(img, addr, ig, verbose=True)])

#!/usr/bin/env python3
"""只读：在 arm64 切片的 __TEXT,__text 里找所有 BL/B 到给定地址的调用点。
用法: python3 a64xref.py <arm64 thin dylib> <hexaddr> [hexaddr...]"""
import struct, sys
import numpy as np

def text_section(data):
    ncmds = struct.unpack("<I", data[16:20])[0]
    p = 32
    for _ in range(ncmds):
        cmd, size = struct.unpack("<II", data[p:p + 8])
        if cmd == 0x19:
            nsects = struct.unpack("<I", data[p + 64:p + 68])[0]
            q = p + 72
            for _ in range(nsects):
                sect = data[q:q + 16].rstrip(b"\0").decode()
                seg = data[q + 16:q + 32].rstrip(b"\0").decode()
                addr, size2, off = struct.unpack("<QQI", data[q + 32:q + 52])
                if seg == "__TEXT" and sect == "__text":
                    return addr, size2, off
                q += 80
        p += size
    raise SystemExit("no __text")

data = open(sys.argv[1], "rb").read()
addr, size, off = text_section(data)
ins = np.frombuffer(data, dtype="<u4", count=size // 4, offset=off).astype(np.int64)
pcs = addr + 4 * np.arange(len(ins), dtype=np.int64)
op = ins & 0xFC000000
isbr = (op == 0x94000000) | (op == 0x14000000)
imm = ins & 0x03FFFFFF
imm = np.where(imm & 0x02000000, imm - 0x04000000, imm)
tgt = pcs + imm * 4
for a in sys.argv[2:]:
    t = int(a, 16)
    hits = np.nonzero(isbr & (tgt == t))[0]
    print(f"{t:#x}: " + ", ".join(f"{pcs[i]:#x}({'bl' if op[i] == 0x94000000 else 'b'})" for i in hits))

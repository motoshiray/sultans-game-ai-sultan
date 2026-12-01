#!/usr/bin/env python3
"""只读：游戏更新后，重新找 Il2CppInterop 要钩的 5 个函数（arm64 切片），打印给 MelonLoader 用的表。

用法: python3 -I retrace_hooks.py "<…/GameAssembly.dylib>"

每一步都是 2026-11-08 在 Sultan's Game（Unity 2022.3.62f2）上手工追过、验证过的路径：
  GenericMethod_GetMethod_Hook        il2cpp_object_get_virtual_method → Object::GetVirtualMethod
                                      → 尾调用 GetGenericVirtualMethod → 未命中缓存时 `mov x0, sp; mov w1, #1; bl Z` 的 Z
  GetTypeInfoFromTypeDefinitionIndex  il2cpp_image_get_class → Image::GetType（bl …; b B）
                                      → B（GetTypeInfoFromHandle 跳板）→ 第一个尾调用
  GetFieldDefaultValue                il2cpp_field_static_get_value → StaticGetValue（mov x2,#0; b …）
                                      → `tbnz w8, #6, L`（字面量字段）→ L 后第一个 bl → 跳过 4 字节跳板
  FromIl2CppType                      il2cpp_class_from_type（mov w1,#1; b X）→ X
  FromName                            il2cpp_class_from_name → 跳板 → 真函数
  GenericMethod_GetMethod_Unity6_Hook 上面那个 Z 的调用者里，开头把 x0..x2 存成栈上 Il2CppGenericMethod 的三参数 GetMethod
                                      （MelonLoader 对 Unity 2022.3.62+ 实际用这个）
  Class::Init                         mono_class_instance_size 与 GetMethodFromNameFlags 的第一个 bl（两条路必须一致）
路径对不上就报错退出，不猜。打印出来的结果仍要人看一遍（反汇编核对）再写进 C#。
"""
import struct
import sys

PROLOGUE_WORDS = 8


class Image:
    def __init__(self, path):
        data = open(path, "rb").read()
        if struct.unpack(">I", data[:4])[0] == 0xCAFEBABE:
            n = struct.unpack(">I", data[4:8])[0]
            for i in range(n):
                cputype, _, off, size, _ = struct.unpack(">iiIII", data[8 + i * 20:28 + i * 20])
                if cputype == 0x0100000C:
                    data = data[off:off + size]
                    break
            else:
                raise SystemExit("没有 arm64 切片")
        if struct.unpack("<I", data[:4])[0] != 0xFEEDFACF or struct.unpack("<i", data[4:8])[0] != 0x0100000C:
            raise SystemExit("不是 arm64 Mach-O")
        self.data = data
        self.segs, self.uuid, self.text, symtab = [], None, None, None
        ncmds = struct.unpack("<I", data[16:20])[0]
        p = 32
        for _ in range(ncmds):
            cmd, size = struct.unpack("<II", data[p:p + 8])
            if cmd == 0x19:
                segname = data[p + 8:p + 24].rstrip(b"\0").decode()
                vmaddr, vmsize, fileoff, filesize = struct.unpack("<QQQQ", data[p + 24:p + 56])
                self.segs.append((vmaddr, fileoff, filesize))
                nsects = struct.unpack("<I", data[p + 64:p + 68])[0]
                for s in range(nsects):
                    q = p + 72 + s * 80
                    sect = data[q:q + 16].rstrip(b"\0").decode()
                    addr, ssize = struct.unpack("<QQ", data[q + 32:q + 48])
                    if segname == "__TEXT" and sect == "__text":
                        self.text = (addr, addr + ssize)
            elif cmd == 0x1B:
                self.uuid = data[p + 8:p + 24].hex().upper()
            elif cmd == 0x2:
                symtab = struct.unpack("<IIII", data[p + 8:p + 24])
            p += size
        self.exports = {}
        symoff, nsyms, stroff, _ = symtab
        for i in range(nsyms):
            strx, ntype, nsect, _, value = struct.unpack("<IBBHQ", data[symoff + i * 16:symoff + i * 16 + 16])
            if ntype & 0x0E == 0x0E and ntype & 0x01:  # N_SECT | N_EXT
                end = data.index(b"\0", stroff + strx)
                self.exports[data[stroff + strx:end].decode()] = value

    def u32(self, addr):
        for vm, fo, fs in self.segs:
            if vm <= addr < vm + fs:
                o = fo + addr - vm
                return struct.unpack("<I", self.data[o:o + 4])[0]
        raise ValueError(hex(addr))

    def export(self, name):
        try:
            return self.exports["_" + name]
        except KeyError:
            raise SystemExit(f"找不到导出 {name}")


def sx(v, bits):
    return v - (1 << bits) if v & (1 << (bits - 1)) else v


def b_target(img, pc):
    """pc 处是 B imm26 → 目标，否则 None"""
    ins = img.u32(pc)
    return pc + sx(ins & 0x3FFFFFF, 26) * 4 if ins & 0xFC000000 == 0x14000000 else None


def bl_target(img, pc):
    ins = img.u32(pc)
    return pc + sx(ins & 0x3FFFFFF, 26) * 4 if ins & 0xFC000000 == 0x94000000 else None


def follow(img, addr, hops=4):
    for _ in range(hops):
        t = b_target(img, addr)
        if t is None:
            return addr
        addr = t
    raise SystemExit(f"{addr:#x} 跳板太多层")


def fail(msg):
    raise SystemExit("路径对不上：" + msg + "（不要猜，手工重追）")


MOV_X0_SP, MOV_W1_1, MOV_X2_0 = 0x910003E0, 0x52800021, 0xD2800002


def find_generic_get_method(img):
    gvm = follow(img, img.export("il2cpp_object_get_virtual_method"))
    tail = None
    for i in range(300):
        pc = gvm + 4 * i
        t = b_target(img, pc)
        if t is not None and not (gvm <= t <= gvm + 0x1000):
            tail = t
            break
    if tail is None:
        fail("Object::GetVirtualMethod 里没找到尾调用")
    for i in range(2, 200):
        pc = tail + 4 * i
        z = bl_target(img, pc)
        if z is not None and img.u32(pc - 4) == MOV_W1_1 and img.u32(pc - 8) == MOV_X0_SP:
            return z, f"GetVirtualMethod {gvm:#x} → GetGenericVirtualMethod {tail:#x} → bl @ {pc:#x}"
    fail("GetGenericVirtualMethod 里没找到 `mov x0, sp; mov w1, #1; bl`")


def callers_of(img, target):
    import numpy as np
    lo, hi = img.text
    off = next(fo + lo - vm for vm, fo, fs in img.segs if vm <= lo < vm + fs)
    ins = np.frombuffer(img.data, dtype="<u4", count=(hi - lo) // 4, offset=off).astype(np.int64)
    pc = lo + 4 * np.arange(len(ins), dtype=np.int64)
    imm = ins & 0x3FFFFFF
    imm = np.where(imm & 0x2000000, imm - 0x4000000, imm)
    m = ((ins & 0x7C000000) == 0x14000000) & (pc + imm * 4 == target)
    return [int(x) for x in pc[m]]


def find_generic_get_method_3param(img, create):
    """三参数 GetMethod：调用创建路径的函数里，开头把 x0、x1、x2 存成栈上 Il2CppGenericMethod 的那个"""
    found = set()
    for site in callers_of(img, create):
        for back in range(1, 80):
            s0 = site - 4 * back
            ins = img.u32(s0)
            if ins & 0xFFC003FF == 0xD10003FF:  # sub sp, sp, #imm
                body = [img.u32(s0 + 4 * k) for k in range(7)]
                if 0xA90007E0 in body and 0xF9000BE2 in body:  # stp x0, x1, [sp] / str x2, [sp, #16]
                    found.add(s0)
                break
    if len(found) != 1:
        fail(f"三参数 GetMethod 候选不是正好一个：{[hex(x) for x in sorted(found)]}")
    a = found.pop()
    return a, f"创建路径 {create:#x} 的调用者里唯一一个把 x0..x2 存成 Il2CppGenericMethod 的函数"


def first_bl(img, start, limit):
    for k in range(limit):
        t = bl_target(img, start + 4 * k)
        if t is not None:
            return t
    return None


def find_class_init(img):
    a = first_bl(img, img.export("mono_class_instance_size"), 8)
    gm = follow(img, img.export("il2cpp_class_get_method_from_name"))
    flags = None
    for k in range(4):
        t = b_target(img, gm + 4 * k)
        if t is not None:
            flags = t
            break
    b = first_bl(img, flags, 24) if flags else None
    if a is None or a != b:
        fail(f"Class::Init 两条路对不上：mono_class_instance_size→{a and hex(a)}，GetMethodFromNameFlags→{b and hex(b)}")
    return a, f"mono_class_instance_size 与 GetMethodFromNameFlags 的第一个 bl 一致"


def find_get_type_info(img):
    igt = follow(img, img.export("il2cpp_image_get_class"))
    b = None
    for i in range(10):
        b = b_target(img, igt + 4 * i)
        if b is not None:
            break
    if b is None:
        fail("Image::GetType 里没找到尾调用")
    h = follow(img, b)
    for i in range(40):
        c = b_target(img, h + 4 * i)
        if c is not None:
            c = follow(img, c)
            if not any(img.u32(c + 4 * k) == 0x3100041F for k in range(12)):  # cmn w0, #1
                fail(f"{c:#x} 开头没有 index == -1 检查")
            return c, f"Image::GetType {igt:#x} → GetTypeInfoFromHandle {h:#x} → {c:#x}"
    fail("GetTypeInfoFromHandle 里没找到尾调用")


def find_field_default_value(img):
    sgv = follow(img, img.export("il2cpp_field_static_get_value"))
    if img.u32(sgv) == MOV_X2_0 and b_target(img, sgv + 4) is not None:
        sgv = b_target(img, sgv + 4)
    for i in range(80):
        pc = sgv + 4 * i
        ins = img.u32(pc)
        # tbnz w8, #6, L  （b5=0, b40=6, Rt=8）
        if ins & 0xFFF8001F == 0x37300008:
            lbl = pc + sx((ins >> 5) & 0x3FFF, 14) * 4
            for k in range(10):
                t = bl_target(img, lbl + 4 * k)
                if t is not None:
                    u = follow(img, t)
                    return u, f"StaticGetValueInternal {sgv:#x} → 字面量分支 {lbl:#x} → bl {t:#x} → {u:#x}"
            fail("字面量分支里没有 bl")
    fail("StaticGetValueInternal 里没找到 FIELD_ATTRIBUTE_LITERAL 检查")


def find_from_type(img):
    e = img.export("il2cpp_class_from_type")
    if img.u32(e) != MOV_W1_1 or b_target(img, e + 4) is None:
        fail("il2cpp_class_from_type 不是 `mov w1, #1; b X`")
    x = follow(img, b_target(img, e + 4))
    return x, f"il2cpp_class_from_type {e:#x} → {x:#x}"


def find_from_name(img):
    e = img.export("il2cpp_class_from_name")
    x = follow(img, e)
    return x, f"il2cpp_class_from_name {e:#x} → {x:#x}"


def branches_into(img, targets):
    """有没有分支/adr 落进每个目标的 +4..+12（Dobby 16 字节补丁会把它盖掉）"""
    import numpy as np
    lo, hi = img.text
    off = next(fo + lo - vm for vm, fo, fs in img.segs if vm <= lo < vm + fs)
    ins = np.frombuffer(img.data, dtype="<u4", count=(hi - lo) // 4, offset=off).astype(np.int64)
    pc = lo + 4 * np.arange(len(ins), dtype=np.int64)

    def sxa(v, bits):
        return np.where(v & (1 << (bits - 1)), v - (1 << bits), v)

    kinds = [
        ((ins & 0x7C000000) == 0x14000000, pc + sxa(ins & 0x3FFFFFF, 26) * 4),
        (((ins & 0xFF000010) == 0x54000000) | ((ins & 0x7E000000) == 0x34000000), pc + sxa((ins >> 5) & 0x7FFFF, 19) * 4),
        ((ins & 0x7E000000) == 0x36000000, pc + sxa((ins >> 5) & 0x3FFF, 14) * 4),
        ((ins & 0x9F000000) == 0x10000000, pc + sxa(((ins >> 5) & 0x7FFFF) << 2 | ((ins >> 29) & 3), 21)),
    ]
    out = {}
    for a in targets:
        hits = []
        for o in (4, 8, 12):
            for m, t in kinds:
                hits += [hex(p) for p in pc[m & (t == a + o)]]
        out[a] = hits
    return out


def main():
    img = Image(sys.argv[1])
    print(f"arm64 LC_UUID: {img.uuid}")
    anchor = img.export("il2cpp_class_from_name")
    rows = [
        ("GenericMethod_GetMethod_Hook", find_generic_get_method),
        ("MetadataCache_GetTypeInfoFromTypeDefinitionIndex_Hook", find_get_type_info),
        ("Class_GetFieldDefaultValue_Hook", find_field_default_value),
        ("Class_FromIl2CppType_Hook", find_from_type),
        ("Class_FromName_Hook", find_from_name),
    ]
    found = []
    create, how = find_generic_get_method(img)
    rows.insert(1, ("GenericMethod_GetMethod_Unity6_Hook", lambda im: find_generic_get_method_3param(im, create)))
    for name, fn in rows:
        addr, how = fn(img)
        if b_target(img, addr) is not None:
            fail(f"{name} 的目标 {addr:#x} 还是跳板")
        found.append((name, addr))
        print(f"  {name}: {addr:#x}    ({how})")
    class_init, how = find_class_init(img)
    print(f"  Class::Init: {class_init:#x}    ({how})")
    bad = branches_into(img, [a for _, a in found])
    for name, a in found:
        if bad[a]:
            fail(f"{name} {a:#x} 的前 16 字节里有分支落点：{bad[a]}")
    print("\n// 贴进 Il2CppInteropMacOSSymbolHooksFix.cs 的 PinnedBuilds（先反汇编核对一遍）：")
    ci = ", ".join(f"0x{img.u32(class_init + 4 * k):08X}" for k in range(PROLOGUE_WORDS))
    print(f'["{img.uuid}"] = new("<游戏名 Unity 版本>", "il2cpp_class_from_name", 0x{anchor:X},')
    print(f'    new(0x{class_init:X}, new uint[] {{ {ci} }}), new()')
    print("{")
    for name, a in found:
        words = ", ".join(f"0x{img.u32(a + 4 * k):08X}" for k in range(PROLOGUE_WORDS))
        print(f'    [HooksNamespace + "{name}"] = new(0x{a:X}, new uint[] {{ {words} }}),')
    print("}),")


if __name__ == "__main__":
    main()

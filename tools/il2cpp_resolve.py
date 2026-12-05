#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""il2cpp_resolve.py - 给定类型名/方法名，直接算出方法在 GameAssembly.dll 里的地址。

为什么需要它：IL2CPP 的托管方法没有符号，日志里的调用栈只给类名和方法名，
拿不到地址就没法反汇编。这个脚本把"名字 -> 地址"这一步自动做掉。

用法（在本仓库根目录、且已准备好两个文件时）：
  python tools/il2cpp_resolve.py --list-types PlayerData
  python tools/il2cpp_resolve.py --type MyPlayerData
  python tools/il2cpp_resolve.py --find MainControl
  python tools/il2cpp_resolve.py --type MyPlayerData --method GetHeroEntity --disasm 40

需要的输入文件（不随仓库分发，见 README）：
  out/global-metadata.public.dec.dat   解密后的 metadata（v31）
  refs/m1-disasm/GameAssembly.dll      客户端主程序集

本构建的实测常量（和常见文档不同，务必用段大小整除来校验）：
  Il2CppTypeDefinition   = 88 字节（不是 92）
  Il2CppMethodDefinition = 36 字节（不是 32）
  Assembly-CSharp 的 Il2CppCodeGenModule 位于 file 0xDA76FC0，
    methodPointerCount = 228965，methodPointers = 0x190A12160
  image#0 的数组下标 == 全局方法下标（免换算），其它 image 需要减起点
"""
import argparse, struct, sys

MD = "out/global-metadata.public.dec.dat"
DLL = "refs/m1-disasm/GameAssembly.dll"
BASE = 0x180000000

# metadata 段（v31 实测）
S_STR, STR_SZ = 3158716, 7975276
S_MET, MD_SZ, MD_STRIDE = 12649244, 15673284, 36
S_TD, TD_SZ, TD_STRIDE = 45603072, 4634080, 88
S_FLD = 38298140

# Assembly-CSharp 的 codegen module
MOD_OFF = 0xDA76FC0

SECS = [
    (".text", 0x1000, 0x1582A64, 0x400, 0x1582C00),
    ("il2cpp", 0x1584000, 0xBF59E44, 0x1583000, 0xBF5A000),
    (".rdata", 0xD4DE000, 0x33DF1C0, 0xD4DD000, 0x33DF200),
    (".data", 0x108BE000, 0xF332C4, 0x108BC200, 0xC07400),
]


def rva2off(rva):
    for _n, va, vsz, ro, _rsz in SECS:
        if va <= rva < va + vsz:
            return ro + (rva - va)
    return None


class Meta:
    def __init__(self):
        self.m = open(MD, "rb").read()
        self.d = open(DLL, "rb").read()
        self.cnt, = struct.unpack_from("<I", self.d, MOD_OFF + 8)
        self.arr, = struct.unpack_from("<Q", self.d, MOD_OFF + 16)

    def cstr(self, i):
        if not (0 <= i < STR_SZ):
            return None
        e = self.m.find(b"\x00", S_STR + i)
        try:
            return self.m[S_STR + i:e].decode("utf-8")
        except Exception:
            return None

    def types(self):
        for t in range(TD_SZ // TD_STRIDE):
            o = S_TD + t * TD_STRIDE
            ni, nsi = struct.unpack_from("<ii", self.m, o)
            yield t, o, (self.cstr(nsi) or ""), (self.cstr(ni) or "")

    def type_by_name(self, name):
        for t, o, ns, nm in self.types():
            if nm == name:
                return t, o, ns, nm
        return None

    def methods_of(self, o):
        ms, = struct.unpack_from("<i", self.m, o + 36)
        mc, = struct.unpack_from("<H", self.m, o + 68)
        out = []
        for j in range(mc):
            ni, = struct.unpack_from("<i", self.m, S_MET + (ms + j) * MD_STRIDE)
            out.append((ms + j, self.cstr(ni)))
        return out

    def va_of(self, idx):
        o = rva2off(self.arr - BASE) + idx * 8
        if o is None or o + 8 > len(self.d):
            return None
        return struct.unpack_from("<Q", self.d, o)[0]

    def disasm(self, va, n):
        try:
            import iced_x86
        except ImportError:
            return ["(需要 iced_x86 才能反汇编)"]
        o = rva2off(va - BASE)
        if o is None:
            return ["(地址不在任何段内)"]
        dec = iced_x86.Decoder(64, self.d[o:o + n * 10], ip=va)
        fmt = iced_x86.Formatter(iced_x86.FormatterSyntax.INTEL)
        out = []
        while dec.can_decode and len(out) < n:
            out.append("0x%X  %s" % (dec.ip, fmt.format(dec.decode())))
        return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--type")
    ap.add_argument("--method")
    ap.add_argument("--find")
    ap.add_argument("--list-types")
    ap.add_argument("--disasm", type=int, default=0)
    a = ap.parse_args()

    m = Meta()
    print("module: count=%d methodPointers=0x%X" % (m.cnt, m.arr), file=sys.stderr)

    if a.list_types:
        n = 0
        for t, o, ns, nm in m.types():
            if a.list_types.lower() in nm.lower():
                print("  type#%-6d %s.%s" % (t, ns, nm))
                n += 1
                if n > 40:
                    break
        return

    if a.find:
        key = a.find.lower()
        n = 0
        for idx in range(MD_SZ // MD_STRIDE):
            ni, dt = struct.unpack_from("<ii", m.m, S_MET + idx * MD_STRIDE)
            nm = m.cstr(ni)
            if nm and key in nm.lower():
                print("  idx=%-7d %s" % (idx, nm))
                n += 1
                if n > 60:
                    print("  ...(截断)")
                    break
        return

    if a.type:
        hit = m.type_by_name(a.type)
        if not hit:
            print("找不到类型", a.type)
            return
        t, o, ns, nm = hit
        print("%s.%s  type#%d" % (ns, nm, t))
        for idx, mname in m.methods_of(o):
            va = m.va_of(idx)
            ok = ""
            if va is None:
                ok = "?"
            elif 0x180001000 <= va < 0x1801583A64:
                ok = ".text"
            else:
                ok = "OUT"
            mark = "  <--" if (a.method and mname == a.method) else ""
            print("   idx=%-7d 0x%-11s %-34s %s%s" % (idx, ("%X" % va) if va else "-", ok, mname, mark))
            if a.method and mname == a.method and a.disasm and va:
                for line in m.disasm(va, a.disasm):
                    print("       " + line)
        return

    ap.print_help()


if __name__ == "__main__":
    main()

# -*- coding: utf-8 -*-
"""解析 AzurPromilia 的 YOO AssetBundle 清单（PackageManifest）。

用法:
    python tools/res_manifest.py list  [manifest路径]     列出 pack/bundle
    python tools/res_manifest.py find  <关键词>           只列包含关键词的 bundle

清单在  <游戏>/AzurPromilia_Data/.res/<package>/ManifestFiles/*.bytes
文件头 magic = 5853007（"YOO file"）。
"""
import struct, sys, os, io

class BR:
    def __init__(self, f): self.f = f
    def _r(self, fmt, n): return struct.unpack(fmt, self.f.read(n))[0]
    def u8(self): return self._r('<B', 1)
    def u16(self): return self._r('<H', 2)
    def i32(self): return self._r('<i', 4)
    def u32(self): return self._r('<I', 4)
    def i64(self): return self._r('<Q', 8)
    def b(self): return self._r('<?', 1)
    def s(self):
        n = self.u16()
        return self.f.read(n).decode('utf-8', 'replace')

class PackRes:
    __slots__ = ('name', 'hash', 'size', 'uid', 'bundles')
    def __init__(self, br):
        self.name = br.s(); self.hash = br.s(); self.size = br.i64(); self.uid = br.u32(); self.bundles = []

class BundleCompact:
    __slots__ = ('fileSize','crc','nameIdx','depCount','refOff','refCount','mainNum','packResID',
                 'fileOffset','tags','bundleIndex','encrypted')

def parse(path):
    with open(path, 'rb') as f:
        br = BR(f)
        magic = br.u32()
        if magic != 5853007:
            raise SystemExit('不是 YOO 清单，magic=%d' % magic)
        ver = br.s()
        addr = br.b(); extless = br.b() if ver != '2.3.1' else False
        lower = br.b(); guid = br.b()
        style = br.i32(); btype = br.i32()
        pipeline = br.s(); pkgname = br.s(); pkgver = br.s(); pkgnote = br.s()
        acount = br.i32()
        assets = [(br.i32(), br.i32(), br.i32(), br.i32(), br.i32(), br.i32()) for _ in range(acount)]
        adep = [br.i32() for _ in range(br.i32())]
        bcount = br.i32()
        bundles = []
        for _ in range(bcount):
            bc = BundleCompact()
            bc.fileSize = br.i64(); bc.crc = br.u32(); bc.nameIdx = br.i32(); bc.depCount = br.i32()
            bc.refOff = br.i32(); bc.refCount = br.i32(); bc.mainNum = br.i32(); bc.packResID = br.i32()
            bc.fileOffset = br.i64(); bc.tags = br.u32(); bc.bundleIndex = br.i32()
            bc.encrypted = br.u8(); br.u8(); br.u8(); br.u8()
            bundles.append(bc)
        bref = [br.i32() for _ in range(br.u32())]
        hashes = [br.s() for _ in range(br.i32())]
        prcount = br.i32()
        packs = []
        for _ in range(prcount):
            p = PackRes(br); packs.append(p)
        for i, bc in enumerate(bundles):
            pr = bc.packResID
            if 0 <= pr < len(packs):
                packs[pr].bundles.append(i)
        bnames = [br.s() for _ in range(br.i32())]
    return dict(ver=ver, pkg=pkgname, pkgver=pkgver, assets=len(assets),
                bundles=bundles, packs=packs, bnames=bnames, bref=len(bref))

def main():
    mode = sys.argv[1] if len(sys.argv) > 1 else 'list'
    kw = (sys.argv[2] if len(sys.argv) > 2 else '').lower()
    if mode == 'find':
        mp = sys.argv[3] if len(sys.argv) > 3 else None
    else:
        mp = sys.argv[2] if len(sys.argv) > 2 else None
    if not mp:
        # 用环境变量指到游戏目录，例如：
        #   set AZUR_RES_DIR=D:\Games\<Game>\<Game>_Data\.res
        base = os.environ.get('AZUR_RES_DIR', '')
        cands = []
        for pkg in os.listdir(base):
            mdir = os.path.join(base, pkg, 'ManifestFiles')
            if not os.path.isdir(mdir): continue
            for f in os.listdir(mdir):
                if f.endswith('.bytes') and f.startswith(('00_', '20_')):
                    cands.append(os.path.join(mdir, f))
        if not cands:
            raise SystemExit('没找到清单：请用参数指定，或设置 AZUR_RES_DIR 环境变量指向 .res 目录')
        mp = cands[0]
        print('自动选择清单: %s' % mp)
    d = parse(mp)
    print('版本=%s 包名=%s 包版本=%s assets=%d bundles=%d packs=%d bref=%d'
          % (d['ver'], d['pkg'], d['pkgver'], d['assets'], len(d['bundles']), len(d['packs']), d['bref']))
    shown = 0
    for p in d['packs']:
        print('  pack %-28s bundles=%-4d size=%d' % (p.name, len(p.bundles), p.size))
        for bi in p.bundles:
            bc = d['bundles'][bi]
            name = d['bnames'][bc.nameIdx] if bc.nameIdx < len(d['bnames']) else '?'
            if mode == 'find' and kw not in name.lower():
                continue
            print('      %-52s enc=%d off=%-10d size=%-9d' % (name, bc.encrypted, bc.fileOffset, bc.fileSize))
            shown += 1
            if mode == 'list' and shown > 40:
                return

main()

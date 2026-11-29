#!/usr/bin/env python3
"""lib/bootimg.py: extrai o ramdisk de uma Android bootimg (cabeçalho v0-v2), descomprimido (cpio).

uso: bootimg.py <bootimg ou partição> <saída.cpio>
KNULLI: a p1 ("boot") traz o kernel 4.9 do aparelho e o ramdisk (gzip) com o busybox do init.
"""
import gzip
import lzma
import struct
import sys


def main():
    src, out = sys.argv[1], sys.argv[2]
    with open(src, "rb") as f:
        head = f.read(48)
        if head[:8] != b"ANDROID!":
            sys.exit(f"{src}: não é uma Android bootimg")
        ksize, _, rsize, _, _, _, _, page, version = struct.unpack("<9I", head[8:44])
        if version > 2:
            sys.exit(f"{src}: bootimg v{version} não suportada (só v0-v2)")

        def pages(n):
            return (n + page - 1) // page * page

        f.seek(page + pages(ksize))
        rd = f.read(rsize)
    if len(rd) != rsize:
        sys.exit(f"{src}: ramdisk truncado")
    if rd[:2] == b"\x1f\x8b":
        rd = gzip.decompress(rd)
    elif rd[:6] == b"\xfd7zXZ\x00":
        rd = lzma.decompress(rd)
    if rd[:6] not in (b"070701", b"070702"):
        sys.exit(f"{src}: o ramdisk não é um cpio newc (compressão desconhecida?)")
    with open(out, "wb") as f:
        f.write(rd)
    print(f"   ramdisk: {len(rd) // 1024} KiB (bootimg v{version})")


if __name__ == "__main__":
    main()

#!/usr/bin/env python3
"""lib/initramfs.py: extrai o initramfs embutido no KERNEL de CFWs da família LibreELEC (ROCKNIX, AmberELEC, Arch R).

O kernel do aparelho traz o initramfs compactado dentro do próprio arquivo (CONFIG_INITRAMFS_SOURCE): em LZO no
ROCKNIX, em gzip no AmberELEC, em zstd no Arch R. O portbench usa o kernel genérico e passa este initramfs ao QEMU com -initrd, para
o init do próprio CFW montar o SYSTEM e a STORAGE como no aparelho.

uso: lib/initramfs.py <KERNEL> <saída.cpio>
Procura cada assinatura (LZO, gzip, xz, zstd), descompacta a partir dela e fica com o primeiro resultado que for um
cpio "newc" de verdade (mais de um arquivo; o kernel também embute um cpio vazio de 40 bytes).
"""
import lzma
import subprocess
import sys
import zlib

LZO = b"\x89LZO\x00\r\n\x1a\n"
GZIP = b"\x1f\x8b\x08"
XZ = b"\xfd7zXZ\x00"
ZSTD = b"\x28\xb5\x2f\xfd"
LIMIT = 256 * 1024 * 1024


def offsets(data, magic):
    i = data.find(magic)
    while i >= 0:
        yield i
        i = data.find(magic, i + 1)


def try_lzo(data, i):
    p = subprocess.run(["lzop", "-dc"], input=data[i:], capture_output=True)
    return p.stdout


def try_gzip(data, i):
    return zlib.decompressobj(16 + zlib.MAX_WBITS).decompress(data[i:], LIMIT)


def try_xz(data, i):
    return lzma.LZMADecompressor().decompress(data[i:], max_length=LIMIT)


def try_zstd(data, i):
    # o zstd reclama do que vem depois do bloco ("unsupported format"), mas a saída do bloco sai inteira
    p = subprocess.run(["zstd", "-dc"], input=data[i:], capture_output=True)
    return p.stdout


def is_cpio(out):
    # "070701" = cpio newc; um initramfs de verdade tem dezenas de entradas
    return out[:6] == b"070701" and out.count(b"070701") > 3


def main():
    kernel, dest = sys.argv[1], sys.argv[2]
    data = open(kernel, "rb").read()
    for name, magic, fn in (("LZO", LZO, try_lzo), ("gzip", GZIP, try_gzip), ("xz", XZ, try_xz),
                            ("zstd", ZSTD, try_zstd)):
        for i in offsets(data, magic):
            try:
                out = fn(data, i)
            except (OSError, ValueError, EOFError, lzma.LZMAError, zlib.error):
                continue
            if is_cpio(out):
                open(dest, "wb").write(out)
                print(f"   initramfs ({name}): {len(out)} bytes")
                return 0
    sys.exit("ERRO: initramfs (LZO, gzip, xz ou zstd) não encontrado no KERNEL")


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""lib/copia.py: copia ou descompacta uma imagem para um arquivo esparso, com progresso.

uso: copia.py <origem (.img, .img.gz, .img.xz)> <destino>
O progresso é a posição na origem (o tamanho descompactado de um .gz não é confiável acima de 4 GB): vai para o
terminal (uma linha que se reescreve) e, com PORTBENCH_PROGRESS, para a janela de progresso da interface.
Blocos só de zeros viram buracos no destino (como o dd conv=sparse): a imagem ocupa só o que tem dados.
"""
import gzip
import lzma
import os
import sys
import time

BLOCK = 4 << 20
ZERO = bytes(BLOCK)


def main():
    src, dst = sys.argv[1], sys.argv[2]
    total = os.path.getsize(src)
    raw = open(src, "rb")
    if src.endswith(".gz"):
        stream = gzip.GzipFile(fileobj=raw)
    elif src.endswith(".xz"):
        stream = lzma.LZMAFile(raw)
    else:
        stream = raw
    prog = os.environ.get("PORTBENCH_PROGRESS")
    tty = sys.stderr.isatty()
    out = os.open(dst, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o644)
    written = 0
    last_pct, last_t, start = -1, 0.0, time.monotonic()
    try:
        while True:
            buf = stream.read(BLOCK)
            if not buf:
                break
            if buf == ZERO[:len(buf)]:
                os.lseek(out, len(buf), os.SEEK_CUR)   # buraco
            else:
                os.write(out, buf)
            written += len(buf)
            pct = raw.tell() * 100 // total if total else 100
            now = time.monotonic()
            if pct != last_pct or now - last_t > 2:
                if prog and pct != last_pct:
                    with open(prog, "a") as f:
                        f.write(f"pct\t{pct}\n")
                rate = written / max(now - start, 0.001) / 1e6
                msg = f"   {pct:3d}%  {written / 1e9:.2f} GB gravados  {rate:.0f} MB/s"
                print("\r" + msg if tty else msg, end="" if tty else "\n", file=sys.stderr, flush=True)
                last_pct, last_t = pct, now
        os.ftruncate(out, written)   # o tamanho certo, mesmo terminando num buraco
        os.fsync(out)
    finally:
        os.close(out)
    if tty:
        print(file=sys.stderr)
    print(f"   {written / 1e9:.2f} GB em {time.monotonic() - start:.0f} s", file=sys.stderr)


if __name__ == "__main__":
    try:
        main()
    except (OSError, EOFError, lzma.LZMAError, gzip.BadGzipFile) as e:
        sys.exit(f"copia.py: {e}")

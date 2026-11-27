#!/usr/bin/env python3
"""lib/dtb-model.py — troca propriedades de texto do nó raiz de um device tree binário (FDT).

uso: dtb-model.py <entrada.dtb> <saida.dtb> model="Game Console R36S" [compatible="a,b\\0linux,dummy-virt"]

Alguns CFWs reconhecem o aparelho pelo device tree (o ROCKNIX lê /sys/firmware/devicetree/base/model).
O QEMU gera o dtb da máquina virt (-machine dumpdtb=...); este script troca o model e o devolve com -dtb.
Sem dependências (o dtc não vem no Fedora padrão). Em compatible, \\0 separa os itens da lista.
"""
import struct
import sys

BEGIN, END_NODE, PROP, NOP, END = 1, 2, 3, 4, 9


def pad4(n):
    return (n + 3) & ~3


def main():
    src, dst, *pairs = sys.argv[1:]
    new = {}
    for p in pairs:
        k, v = p.split("=", 1)
        new[k] = v.replace("\\0", "\0").encode() + b"\0"

    d = open(src, "rb").read()
    (magic, total, off_struct, off_strings, off_rsv, version, last_comp,
     boot_cpu, size_strings, size_struct) = struct.unpack(">10I", d[:40])
    if magic != 0xD00DFEED:
        sys.exit("não é um dtb")
    strings = bytearray(d[off_strings:off_strings + size_strings])

    def name_at(off):
        return bytes(strings[off:strings.index(b"\0", off)]).decode()

    def name_off(name):
        b = name.encode() + b"\0"
        i = strings.find(b)
        if i < 0 or (i > 0 and strings[i - 1] != 0):
            i = len(strings)
            strings.extend(b)
        return i

    out = bytearray()
    pos, depth, done = off_struct, 0, set()
    while True:
        tok = struct.unpack(">I", d[pos:pos + 4])[0]
        if tok == BEGIN:
            end = d.index(b"\0", pos + 4)
            nxt = pos + 4 + pad4(end - (pos + 4) + 1)
            out += d[pos:nxt]
            pos, depth = nxt, depth + 1
        elif tok == PROP:
            ln, noff = struct.unpack(">II", d[pos + 4:pos + 12])
            nxt = pos + 12 + pad4(ln)
            name = name_at(noff)
            if depth == 1 and name in new:
                val = new[name]
                out += struct.pack(">III", PROP, len(val), noff) + val + b"\0" * (pad4(len(val)) - len(val))
                done.add(name)
            else:
                out += d[pos:nxt]
            pos = nxt
        elif tok == END_NODE:
            if depth == 1:   # propriedades novas no fim do nó raiz
                for name, val in new.items():
                    if name not in done:
                        out += struct.pack(">III", PROP, len(val), name_off(name)) + val + b"\0" * (pad4(len(val)) - len(val))
                        done.add(name)
            out += d[pos:pos + 4]
            pos, depth = pos + 4, depth - 1
        elif tok == NOP:
            pos += 4
        elif tok == END:
            out += d[pos:pos + 4]
            break
        else:
            sys.exit(f"token inválido {tok} em {pos}")

    rsv = d[off_rsv:off_struct] if off_rsv < off_struct else d[off_rsv:off_rsv + 16]
    o_rsv = 40
    o_struct = pad4(o_rsv + len(rsv))
    o_strings = o_struct + len(out)
    blob = bytearray(o_struct) + out + strings
    total = len(blob)
    blob[0:40] = struct.pack(">10I", 0xD00DFEED, total, o_struct, o_strings, o_rsv,
                             version, last_comp, boot_cpu, len(strings), len(out))
    blob[o_rsv:o_rsv + len(rsv)] = rsv
    open(dst, "wb").write(blob)


if __name__ == "__main__":
    main()

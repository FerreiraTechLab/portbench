#!/usr/bin/env python3
"""lib/portmaster.py: prepara o PortMaster oficial para ir para uma VM (chamado por: portbench portmaster).

uso: lib/portmaster.py <PortMaster.zip> <pasta de saída> [override]

* Extrai o zip na pasta de saída (fica <saída>/PortMaster/...).
* Permissões: o zip não marca os binários como executáveis (love.aarch64, gptokeyb, 7zzs...), e o unzip do BusyBox
  dos CFWs nem preserva as que ele marca. Sem isso o PortMaster sai na hora ("love.aarch64: Permission denied").
  Aqui, todo arquivo ELF ou com "#!" vira executável, como o instalador oficial faz.
* Cópia do PortMaster.sh na raiz (<saída>/PortMaster.sh): é o que o gamelist.xml do PortMaster aponta
  ("./PortMaster.sh") e o que o menu do CFW mostra em Ports. O script acha a pasta do PortMaster sozinho.
* override (ex.: batocera, no KNULLI): como o instalador oficial faz para o CFW, PortMaster/<override>/control.txt
  substitui o control.txt (no Batocera/KNULLI, directory="userdata/roms") e PortMaster/<override>/PortMaster.txt,
  se houver, vira o PortMaster.sh.
* Imprime a versão (arquivo PortMaster/version).
"""
import os
import shutil
import stat
import sys
import zipfile


def main():
    zpath, out = sys.argv[1], sys.argv[2]
    override = sys.argv[3] if len(sys.argv) > 3 else ""
    with zipfile.ZipFile(zpath) as z:
        z.extractall(out)
        for info in z.infolist():   # o que o zip marca, ele marca certo
            mode = (info.external_attr >> 16) & 0o777
            path = os.path.join(out, info.filename)
            if mode and os.path.isfile(path) and not os.path.islink(path):
                os.chmod(path, mode)
    pm = os.path.join(out, "PortMaster")
    if not os.path.isfile(os.path.join(pm, "PortMaster.sh")):
        sys.exit("ERRO: o zip não tem PortMaster/PortMaster.sh")
    fixed = 0
    for root, _dirs, files in os.walk(pm):
        for f in files:
            p = os.path.join(root, f)
            if os.path.islink(p):
                continue
            with open(p, "rb") as fh:
                head = fh.read(4)
            mode = os.stat(p).st_mode
            if (head == b"\x7fELF" or head[:2] == b"#!") and not mode & 0o111:
                os.chmod(p, mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
                fixed += 1
    if override:
        od = os.path.join(pm, override)
        if not os.path.isdir(od):
            sys.exit(f"ERRO: o zip não tem PortMaster/{override} (override do CFW)")
        if os.path.isfile(os.path.join(od, "control.txt")):
            shutil.copy2(os.path.join(od, "control.txt"), os.path.join(pm, "control.txt"))
        if os.path.isfile(os.path.join(od, "PortMaster.txt")):
            shutil.copy2(os.path.join(od, "PortMaster.txt"), os.path.join(pm, "PortMaster.sh"))
            os.chmod(os.path.join(pm, "PortMaster.sh"), 0o755)
        print(f"   override do CFW: PortMaster/{override}")
    shutil.copy2(os.path.join(pm, "PortMaster.sh"), os.path.join(out, "PortMaster.sh"))
    os.chmod(os.path.join(out, "PortMaster.sh"), 0o755)
    version = ""
    vfile = os.path.join(pm, "version")
    if os.path.isfile(vfile):
        version = open(vfile).read().strip()
    print(f"   PortMaster {version or '(sem versão)'}: {fixed} arquivos ganharam permissão de execução")


if __name__ == "__main__":
    main()

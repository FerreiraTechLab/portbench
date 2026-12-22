"""Prepara cópias temporárias para exercitar o boot normal em LAN offline."""
import json
import os
from pathlib import Path
import shutil
import shlex
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import redes


def estado():
    return json.loads(subprocess.check_output([ROOT / "portbench", "agente", "estado"]))["vms"]


def preparar(pasta, nomes, vincular=True):
    # O sufixo @/caminho permite usar duas bibliotecas mesmo quando o
    # dispositivo removível não foi detectado automaticamente pelo findmnt.
    vms = []
    for nome in nomes:
        base, sep, caminho = nome.partition("@")
        env = os.environ.copy()
        if sep and Path(caminho).is_absolute():
            env["PORTBENCH_DATA"] = caminho
            nome = base
        lista = json.loads(subprocess.check_output([ROOT / "portbench", "agente", "estado"], env=env))
        v = next(v for v in lista["vms"] if v["vm"] == nome)
        biblioteca = Path(v["pasta"]).parent
        libs = json.loads(subprocess.check_output([ROOT / "portbench", "json"], env=env))["libs"]
        comum = Path(next(l["comum"] for l in libs if Path(l["path"]) == biblioteca))
        if not (comum / "ssh/id_portbench").is_file() or not (comum / "Image-virt").is_file():
            raise ValueError("biblioteca sem kernel ou chave SSH disponível")
        vms.append((v, comum))
    if (len(vms) != 2 or len({v["ssh_porta"] for v, _ in vms}) != 2
            or any(v["ligada"] or not v["disco"] for v, _ in vms)):
        raise ValueError("use duas VMs desligadas com portas diferentes")
    (pasta / "comum").symlink_to(vms[0][1])
    for i, (v, comum) in enumerate(vms, 1):
        alvo = pasta / f"boot{i}"
        alvo.mkdir()
        origem = Path(v["pasta"])
        shutil.copyfile(origem / "vm.conf", alvo / "vm.conf")
        with (alvo / "vm.conf").open("a") as conf:
            conf.write(f'\nCOMUM={shlex.quote(str(comum))}\nSSH_KEY="$COMUM/ssh/id_portbench"\n')
        for nome in ("disco.qcow2", "sd2.qcow2"):
            if not (origem / nome).is_file():
                continue
            info = json.loads(subprocess.check_output(["qemu-img", "info", "--output=json", origem / nome]))
            shutil.copyfile(origem / nome, alvo / nome)
            base = info.get("backing-filename")
            if base and not Path(base).is_absolute():
                # Só a cópia muda de diretório. A imagem continua somente leitura.
                subprocess.run(["qemu-img", "rebase", "-u", "-f", "qcow2", "-F",
                                info.get("backing-filename-format", "raw"), "-b",
                                (origem / base).resolve(strict=True), alvo / nome], check=True)
        for item in origem.iterdir():
            if item.suffix == ".cpio":
                (alvo / item.name).symlink_to(item)
    os.environ.update(PORTBENCH_DATA=str(pasta), XDG_CONFIG_HOME=str(pasta / "cfg"))
    if not vincular:
        return
    cadastro = redes.Cadastro()
    cadastro.criar("ensaio", "lan-offline")
    for i in (1, 2):
        cadastro.vincular("ensaio", f"boot{i}", lambda: json.loads(
            subprocess.check_output([ROOT / "portbench", "json"])))
    print(f"PORTBENCH_DATA={pasta} XDG_CONFIG_HOME={pasta}/cfg", flush=True)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="pbb-") as temp:
        pasta = Path(temp)
        preparar(pasta, sys.argv[1:])
        while not (pasta / "encerrar").exists() or any(v["ligada"] for v in estado()):
            time.sleep(.5)

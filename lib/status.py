#!/usr/bin/env python3
"""lib/status.py: estado da bancada em JSON (chamado por: portbench json).

Entrada (stdin), uma linha por item, separada por TAB:
  WARN  <aviso sobre pastas inacessíveis>
  L     <pasta das VMs>  <cartucho|pc|adicionada|variavel>  <1 se padrão>  <1 se tem kernel>  <1 se tem overlay>
        <1 se tem build/ antigo>  <1 se o kernel é o que o repositório pede (kernel/id.sh)>  <a pasta comum/ dela>
  P     <perfil>  <NAME>  <SSH_HOST_PORT>  <FRONTEND_START>  <BATTERY_DRAIN>  <parte extra do overlay (OVERLAY_EXTRA)>
        <PORTMASTER_DIR: onde portbench portmaster instala, nos CFWs que não trazem o PortMaster>
  V     <vm>  <perfil>  <imagem de origem>  <pasta das VMs>  <porta SSH no PC>  <RAM>  <1 se tem 2º SD>
        <id: como chamá-la na CLI; o nome, ou nome@pc / nome@cartucho / nome@<pasta> se o nome se repete>
        <resolução da tela (RES do perfil ou do vm.conf)>  <provision.id: versão do que o provision instalou>
        <overlays aplicados no disco>  <overlays em comum/>  <id do kernel em comum/>  <pasta comum/>
        (overlays: "overlay=<id>;<extra>=<id>"; id vazio = sem registro)
  (P termina com a versão atual do que o provision instala para o perfil: lib/provision-id.sh)
Argumento: <pasta dos sockets QMP> (<vm>.qmp)
Duas VMs com o mesmo nome dividem o socket (só uma liga por vez): a ligada é a do disco na linha de comando do QEMU.
Também lista os pendrives/HDs montados ("drives") e, para cada pasta das VMs, o formato do disco em que ela está.
"""
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rede_vm


def running_qmp_sockets():
    """{socket QMP: argumentos} de todo QEMU rodando (-qmp unix:<caminho>,server,nowait)."""
    found = {}
    for pid in os.listdir("/proc"):
        if not pid.isdigit():
            continue
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as f:
                args = f.read().split(b"\0")
        except OSError:
            continue
        if not args or not os.path.basename(args[0]).startswith(b"qemu-system"):
            continue
        for i, a in enumerate(args[:-1]):
            if a == b"-qmp" and args[i + 1].startswith(b"unix:"):
                found[args[i + 1][5:].split(b",")[0].decode(errors="replace")] = \
                    [a.decode(errors="replace") for a in args]
    return found


def disk_info(disk):
    """Tamanho no disco e snapshots do qcow2 (-U: lê mesmo com a VM ligada)."""
    try:
        out = subprocess.run(["qemu-img", "info", "-U", "--output=json", disk],
                             capture_output=True, text=True, timeout=20, check=True).stdout
        info = json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {"used": None, "snapshots": []}
    snaps = [{"name": s.get("name"), "date": s.get("date-sec")} for s in info.get("snapshots", [])]
    return {"used": info.get("actual-size"), "snapshots": snaps}


def mounts():
    """(ponto de montagem, tipo, dispositivo) de /proc/mounts, do mais longo para o mais curto."""
    out = []
    with open("/proc/mounts") as f:
        for line in f:
            dev, mnt, fstype = line.split()[:3]
            out.append((mnt.replace("\\040", " "), fstype, dev))
    return sorted(out, key=lambda m: len(m[0]), reverse=True)


def mount_of(path, table):
    path = os.path.realpath(path)
    for mnt, fstype, dev in table:
        if path == mnt or path.startswith(mnt.rstrip("/") + "/"):
            return mnt, fstype, dev
    return "/", "", ""


NOT_POSIX = {"msdos", "vfat", "exfat", "fuseblk", "ntfs", "ntfs3"}


def drives():
    """Pendrives/HDs montados pelo usuário (/run/media, /media): lugares possíveis para guardar VMs."""
    try:
        out = subprocess.run(["lsblk", "-J", "-b", "-o", "PATH,MOUNTPOINT,LABEL,FSTYPE,FSAVAIL,SIZE,TRAN,HOTPLUG"],
                             capture_output=True, text=True, timeout=10, check=True).stdout
        tree = json.loads(out)["blockdevices"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return []
    found = []

    def walk(nodes):
        for n in nodes:
            m = n.get("mountpoint") or ""
            if m.startswith(("/run/media/", "/media/")) and n.get("fstype"):
                found.append({"mount": m, "device": n.get("path"), "label": n.get("label") or os.path.basename(m),
                              "fstype": n["fstype"], "free": int(n.get("fsavail") or 0),
                              "size": int(n.get("size") or 0), "usable": n["fstype"] not in {"vfat", "msdos"}})
            walk(n.get("children") or [])

    walk(tree)
    return found


def pairs(text):
    """"a=1;b=" -> {"a": "1", "b": ""}"""
    return dict(x.split("=", 1) for x in text.split(";") if "=" in x)


def overlay_state(applied, library):
    """O que o disco da VM tem contra o que a pasta das VMs tem, por componente. current: True (em dia), False (falta
    aplicar com o provision) ou None (a pasta tem um build local sem identidade: não há o que comparar). Com identidade
    na pasta e sem registro no disco, conta como pendente: não dá para dizer que o disco tem aquela versão."""
    return [{"name": n, "applied": applied.get(n), "library": lib or None,
             "current": (applied.get(n) == lib) if lib else None} for n, lib in library.items()]


def read_id(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def overlay_ok(comum, extra):
    # opt/studio só vem do overlay comum: a pasta pode existir só com o extra de um perfil
    base = os.path.join(comum, "overlay")
    return os.path.isdir(os.path.join(base, "opt", "studio")) and (not extra or os.path.isdir(os.path.join(base, extra)))


def main():
    rundir = sys.argv[1]
    running = running_qmp_sockets()
    out = {"warning": "", "libs": [], "profiles": [], "vms": [], "drives": drives()}
    table = mounts()
    extras = {}
    for line in sys.stdin.read().splitlines():
        f = line.split("\t")
        if f[0] == "WARN":
            out["warning"] = f[1] if len(f) > 1 else ""
        elif f[0] == "L":
            du = shutil.disk_usage(f[1])
            mnt, fstype, dev = mount_of(f[1], table)
            out["libs"].append({"path": f[1], "source": f[2], "default": f[3] == "1",
                                "mount": mnt, "fstype": fstype, "posix": fstype not in NOT_POSIX,
                                "kernel": f[4] == "1", "overlay": f[5] == "1", "legacy": f[6] == "1",
                                "kernel_current": len(f) > 7 and f[7] == "1",
                                "comum": f[8] if len(f) > 8 else os.path.join(f[1], "comum"),
                                "free": du.free, "total": du.total})
        elif f[0] == "P":
            extras[f[1]] = f[6] if len(f) > 6 else ""
            out["profiles"].append({"id": f[1], "name": f[2], "ssh": bool(f[3]), "native": bool(f[4]),
                                    "battery": bool(f[5]), "overlay_extra": extras[f[1]],
                                    "portmaster": bool(f[7]) if len(f) > 7 else False,
                                    "sd2_fs": f[8] if len(f) > 8 else "",
                                    "ram": int(f[9]) if len(f) > 9 and f[9].isdigit() else 1024,
                                    "res": f[10] if len(f) > 10 else "",
                                    "provision_id": f[11] if len(f) > 11 else ""})
        elif f[0] == "V":
            name, profile, image, lib = f[1], f[2], f[3], f[4]
            disk = os.path.join(lib, name, "disco.qcow2")
            qemu = running.get(os.path.join(rundir, f"{name}.qmp"))
            on = qemu is not None and any(a.startswith(f"file={disk},") for a in qemu)
            bus = os.path.join(rundir, f"{name}.bus")
            vm = {"name": name, "id": f[8] if len(f) > 8 and f[8] else name,
                  "res": f[9] if len(f) > 9 else "",
                  "provision_id": f[10] if len(f) > 10 else "", "profile": profile, "image": image, "lib": lib,
                  "ssh_port": f[5] if len(f) > 5 else "",
                  "ram": int(f[6]) if len(f) > 6 and f[6].isdigit() else None,
                  "sd2": len(f) > 7 and f[7] == "1",
                  "image_ok": bool(image) and os.path.exists(image),
                  # uma criação que parou no meio deixa o disco pela metade: conta como sem disco (a interface oferece
                  # "Tentar de novo", e o provision o refaz)
                  "disk": os.path.exists(disk) and not os.path.exists(os.path.join(lib, name, "criacao-incompleta")),
                  "running": on,
                  # barramento D-Bus da tela (portbench run --display dbus); só existe com a VM ligada assim
                  "bus": bus if on and os.path.exists(bus) else "",
                  "overlay_ok": overlay_ok(f[14] if len(f) > 14 else os.path.join(lib, "comum"),
                                           extras.get(profile, ""))}
            if on:
                try:
                    vm["ssh_ativo"] = rede_vm.ssh_ativo(Path(lib) / name, vm["ssh_port"], qemu)
                except (OSError, rede_vm.redes.ErroRede):
                    vm["ssh_ativo"] = False
            vm["overlays"] = overlay_state(pairs(f[11]), pairs(f[12])) if len(f) > 12 else []
            vm["overlay_pending"] = [o["name"] for o in vm["overlays"] if o["current"] is False] if vm["disk"] else []
            # kernel trocado com a VM ligada: ela segue com o antigo até o próximo boot
            booted = read_id(os.path.join(rundir, f"{name}.kernel")) if on else ""
            vm["kernel_next_boot"] = bool(booted and len(f) > 13 and f[13] and booted != f[13])
            vm.update(disk_info(disk) if vm["disk"] else {"used": None, "snapshots": []})
            out["vms"].append(vm)
    # os arquivos do portbench no disco da VM são os do repositório de agora? (None: provision de antes do registro)
    pids = {p["id"]: p["provision_id"] for p in out["profiles"]}
    for vm in out["vms"]:
        vm["provision_current"] = (vm["provision_id"] == pids.get(vm["profile"])) if vm["provision_id"] else None
    # o overlay de cada perfil existe em alguma pasta? (o create copia de lá)
    for p in out["profiles"]:
        p["overlay_anywhere"] = any(overlay_ok(lib["comum"], p["overlay_extra"]) for lib in out["libs"])
    out["kernel_anywhere"] = any(lib["kernel"] for lib in out["libs"])
    # o kernel que o repositório pede existe em alguma pasta? (senão: recompilar; o run copia de lá)
    out["kernel_current_anywhere"] = any(lib["kernel_current"] for lib in out["libs"])
    out["legacy"] = any(lib["legacy"] for lib in out["libs"])
    if "--redes" in sys.argv[2:]:
        import rede_cli
        try:
            out.update(rede_cli.executar(["listar"], inventario_atual=out))
            out.update(rede_cli.executar(["cenarios"]))
        except (OSError, ValueError, rede_cli.redes.ErroRede) as exc:
            # Um cadastro ilegível não deve esconder as VMs.
            out["erro_redes"] = str(exc)
    json.dump(out, sys.stdout, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()

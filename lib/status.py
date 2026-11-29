#!/usr/bin/env python3
"""lib/status.py: estado da bancada em JSON (chamado por: portbench json).

Entrada (stdin), uma linha por item, separada por TAB:
  WARN  <aviso sobre pastas inacessíveis>
  L     <pasta das VMs>  <cartucho|pc|adicionada|variavel>  <1 se padrão>  <1 se tem kernel>  <1 se tem overlay>
        <1 se tem build/ antigo>
  P     <perfil>  <NAME>  <SSH_HOST_PORT>  <FRONTEND_START>  <BATTERY_DRAIN>  <parte extra do overlay (OVERLAY_EXTRA)>
        <PORTMASTER_DIR: onde portbench portmaster instala, nos CFWs que não trazem o PortMaster>
  V     <vm>  <perfil>  <imagem de origem>  <pasta das VMs>  <porta SSH no PC>
Argumento: <pasta dos sockets QMP> (<vm>.qmp)
"""
import json
import os
import shutil
import subprocess
import sys


def running_qmp_sockets():
    """Caminhos dos sockets QMP de todo QEMU rodando (-qmp unix:<caminho>,server,nowait)."""
    found = set()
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
                found.add(args[i + 1][5:].split(b",")[0].decode(errors="replace"))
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


def overlay_ok(lib, extra):
    base = os.path.join(lib, "comum", "overlay")
    return os.path.isdir(base) and (not extra or os.path.isdir(os.path.join(base, extra)))


def main():
    rundir = sys.argv[1]
    running = running_qmp_sockets()
    out = {"warning": "", "libs": [], "profiles": [], "vms": []}
    extras = {}
    for line in sys.stdin.read().splitlines():
        f = line.split("\t")
        if f[0] == "WARN":
            out["warning"] = f[1] if len(f) > 1 else ""
        elif f[0] == "L":
            du = shutil.disk_usage(f[1])
            out["libs"].append({"path": f[1], "source": f[2], "default": f[3] == "1",
                                "kernel": f[4] == "1", "overlay": f[5] == "1", "legacy": f[6] == "1",
                                "free": du.free, "total": du.total})
        elif f[0] == "P":
            extras[f[1]] = f[6] if len(f) > 6 else ""
            out["profiles"].append({"id": f[1], "name": f[2], "ssh": bool(f[3]), "native": bool(f[4]),
                                    "battery": bool(f[5]), "overlay_extra": extras[f[1]],
                                    "portmaster": bool(f[7]) if len(f) > 7 else False})
        elif f[0] == "V":
            name, profile, image, lib = f[1], f[2], f[3], f[4]
            disk = os.path.join(lib, name, "disco.qcow2")
            vm = {"name": name, "profile": profile, "image": image, "lib": lib,
                  "ssh_port": f[5] if len(f) > 5 else "",
                  "image_ok": bool(image) and os.path.exists(image),
                  "disk": os.path.exists(disk),
                  "running": os.path.join(rundir, f"{name}.qmp") in running,
                  # barramento D-Bus da tela (portbench run --display dbus); só existe com a VM ligada assim
                  "bus": os.path.join(rundir, f"{name}.bus") if os.path.exists(os.path.join(rundir, f"{name}.bus")) else "",
                  "overlay_ok": overlay_ok(lib, extras.get(profile, ""))}
            vm.update(disk_info(disk) if vm["disk"] else {"used": None, "snapshots": []})
            out["vms"].append(vm)
    # o overlay de cada perfil existe em alguma pasta? (o create copia de lá)
    for p in out["profiles"]:
        p["overlay_anywhere"] = any(overlay_ok(lib["path"], p["overlay_extra"]) for lib in out["libs"])
    out["kernel_anywhere"] = any(lib["kernel"] for lib in out["libs"])
    out["legacy"] = any(lib["legacy"] for lib in out["libs"])
    json.dump(out, sys.stdout, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()

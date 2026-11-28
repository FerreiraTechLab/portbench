#!/usr/bin/env python3
"""lib/status.py: estado da bancada em JSON (chamado por: portbench json).

Entrada (stdin), uma linha por item, separada por TAB:
  LIB     <pasta das VMs>  <variavel|escolhida|cartucho|pc>  <aviso>
  COMUM   <1 se há kernel>  <1 se há overlay>
  LEGACY  1                                    (há <pasta>/build no formato antigo)
  P       <perfil>  <NAME>  <SSH_HOST_PORT>  <FRONTEND_START>  <BATTERY_DRAIN>
  V       <vm>  <perfil>  <imagem de origem>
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


def main():
    rundir = sys.argv[1]
    running = running_qmp_sockets()
    out = {"lib": None, "comum": {"kernel": False, "overlay": False}, "legacy": False,
           "profiles": [], "vms": []}
    for line in sys.stdin.read().splitlines():
        f = line.split("\t")
        if f[0] == "LIB":
            du = shutil.disk_usage(f[1])
            out["lib"] = {"path": f[1], "source": f[2], "warning": f[3] if len(f) > 3 else "",
                          "free": du.free, "total": du.total}
        elif f[0] == "COMUM":
            out["comum"] = {"kernel": f[1] == "1", "overlay": f[2] == "1"}
        elif f[0] == "LEGACY":
            out["legacy"] = True
        elif f[0] == "P":
            out["profiles"].append({"id": f[1], "name": f[2], "ssh": bool(f[3]), "native": bool(f[4]),
                                    "battery": bool(f[5])})
        elif f[0] == "V":
            name, profile, image = f[1], f[2], f[3]
            vdir = os.path.join(out["lib"]["path"], name)
            disk = os.path.join(vdir, "disco.qcow2")
            vm = {"name": name, "profile": profile, "image": image,
                  "image_ok": bool(image) and os.path.exists(image),
                  "disk": os.path.exists(disk),
                  "running": os.path.join(rundir, f"{name}.qmp") in running}
            vm.update(disk_info(disk) if vm["disk"] else {"used": None, "snapshots": []})
            out["vms"].append(vm)
    json.dump(out, sys.stdout, ensure_ascii=False)
    print()


if __name__ == "__main__":
    main()

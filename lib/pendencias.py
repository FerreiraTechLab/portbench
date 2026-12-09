#!/usr/bin/env python3
"""lib/pendencias.py <pasta das VMs> — depois de um "portbench baixar": o que falta para as VMs dessa pasta usarem os
componentes que estão nela. Lê o portbench json na entrada. Um overlay só vale depois do provision (é copiado para o
disco da VM); o kernel fica fora do disco e vale no próximo boot."""
import json
import os
import sys


def main():
    lib = os.path.realpath(sys.argv[1])
    vms = [v for v in json.load(sys.stdin)["vms"] if os.path.realpath(v["lib"]) == lib and v["disk"]]
    for v in vms:
        if v["kernel_next_boot"]:
            print(f"portbench: {v['id']} está ligada com o kernel anterior; o novo vale no próximo boot")
    todo = [v for v in vms if v["overlay_pending"]]
    if todo:
        print("portbench: falta aplicar o overlay ao disco destas VMs (com elas desligadas; pede o sudo):")
        for v in todo:
            print(f"  portbench provision {v['id']}   # {', '.join(v['overlay_pending'])}"
                  + ("; desligue antes" if v["running"] else ""))


main()

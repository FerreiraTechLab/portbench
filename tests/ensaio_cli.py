"""E05: rede via JSON com duas cópias de teste. Usa somente o agente nas VMs."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from ensaio_boot import preparar, ROOT


def agente(*args, falha=None):
    proc = subprocess.run([ROOT / "portbench", "agente", *args], capture_output=True,
                          text=True, timeout=200)
    resposta = json.loads(proc.stdout)
    if falha:
        if resposta.get("codigo_erro") != falha or proc.returncode != 1:
            raise RuntimeError(resposta)
    elif proc.returncode or not resposta["ok"]:
        raise RuntimeError(resposta)
    return resposta


def rede(*args, **kwargs):
    return agente("rede", *args, **kwargs)


def consultar_https(vm):
    # Só repetir a sonda de leitura se o canal administrativo não abriu.
    # Um erro do curl é o resultado da medição e nunca deve ser repetido.
    for tentativa in range(3):
        try:
            return agente("ssh", vm, "curl -4 -s -o /dev/null --max-time 6 https://1.1.1.1/; echo $?")
        except RuntimeError as erro:
            dados = erro.args[0]
            if tentativa == 2 or not isinstance(dados, dict) or dados.get("codigo") != 255:
                raise
            print("Nova tentativa de SSH", vm, dados.get("erro"), flush=True)
            time.sleep(3)


def verificar():
    clientes = ("boot1", "boot2")
    rede("criar", "casa", "--cenario", "domestica")
    for vm in clientes:
        rede("conectar", "casa", vm)
    print("Reservas", rede("estado", "casa")["vinculos"], flush=True)
    for vm in reversed(clientes):
        agente("ligar", vm, "--sem-menu")
    limite = time.monotonic() + 180
    while True:
        estado = rede("estado", "casa")
        if len(estado["clientes"]) == 2 and all(
                c["ipv4"] == c["ipv4_reservado"] and c["ssh_porta"] for c in estado["clientes"]):
            break
        if time.monotonic() > limite:
            raise TimeoutError(estado)
        time.sleep(3)
    print("Clientes", estado["clientes"], flush=True)
    rede("desconectar", "casa", "boot1", falha="vm_ligada")
    for vm in clientes:
        while True:
            try:
                agente("ssh", vm, "true")
                break
            except RuntimeError:
                if time.monotonic() > limite:
                    raise
                time.sleep(2)
    for modo in ("on", "off", "on"):
        rede("internet", "casa", modo)
        estado = rede("estado", "casa")
        if estado["internet_permitida"] != (modo == "on"):
            raise RuntimeError(estado)
        for vm in clientes:
            resultado = consultar_https(vm)
            if resultado["saida"].strip() != ("28" if modo == "off" else "0"):
                raise RuntimeError(resultado)
        print("HTTPS verificado nos dois consoles", modo, flush=True)
    for vm in clientes:
        agente("desligar", vm)
    for vm in clientes:
        rede("desconectar", "casa", vm)
    print("Encerramento", rede("estado", "casa"), flush=True)


if __name__ == "__main__":
    pasta = Path(tempfile.mkdtemp(prefix="pbe05-"))
    print("Biblioteca temporária", pasta, flush=True)
    preparar(pasta, sys.argv[1:], vincular=False)
    try:
        verificar()
    finally:
        # Se um desligamento falhar, manter a biblioteca até a recuperação.
        for vm in agente("estado")["vms"]:
            if vm["ligada"]:
                agente("desligar", vm["vm"])
        if not any(v["ligada"] for v in agente("estado")["vms"]):
            shutil.rmtree(pasta)

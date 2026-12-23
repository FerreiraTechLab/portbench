"""Matriz opcional em duas cópias. Registra só perfis, versões e resultados."""
import os
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from ensaio_boot import preparar, estado, ROOT
from ensaio_cli import agente, rede

VMS = ("boot1", "boot2")


def ssh(vm, comando):
    try:
        return agente("ssh", vm, comando)["saida"].strip()
    except RuntimeError as erro:
        dados = erro.args[0]
        if not isinstance(dados, dict) or dados.get("codigo") != 255:
            raise
        print(vm, "SSH 255, nova tentativa", flush=True)
        time.sleep(3)
        return agente("ssh", vm, comando)["saida"].strip()


def enviar_arquivo(vm, origem, destino):
    proc = subprocess.run([ROOT / "portbench", "agente", "ssh", vm, "--stdin",
                           f"cat >{destino} && chmod 700 {destino}"],
                          stdin=open(origem, "rb"), capture_output=True, text=True, timeout=120)
    if proc.returncode:
        raise RuntimeError(proc.stdout or proc.stderr)


def dupla(servidor, cliente):
    print("Servidor", servidor, flush=True)
    with ThreadPoolExecutor(1) as pool:
        espera = pool.submit(ssh, servidor, "timeout 40 /tmp/dupla servidor")
        time.sleep(4)
        for resultado in (ssh(cliente, "timeout 22 /tmp/dupla cliente"), espera.result()):
            if "confirmadas" not in resultado:
                raise RuntimeError("troca incompleta")
    print(servidor, "→", cliente, "UDP e TCP confirmados", flush=True)


def iniciar(vm):
    print("Iniciando", vm, flush=True)
    if agente("ligar", vm, "--sem-menu").get("ja_estava"):
        raise RuntimeError("conflito de VM")
    limite = time.monotonic() + 180
    while True:
        try:
            agente("ssh", vm, "true")
            break
        except RuntimeError:
            if time.monotonic() > limite:
                raise TimeoutError(vm)
            time.sleep(3)
    print(vm, "boot e SSH OK", flush=True)


def saida(vm, permitido):
    # O curl distingue falha DNS (6) de conexão expirada (28).
    for url in ("https://1.1.1.1/", "https://example.org/"):
        rc = ssh(vm, f"curl -4 -s -o /dev/null --max-time 7 {url}; echo $?")
        print(vm, url, "curl", rc, flush=True)
        if rc not in (("0",) if permitido else ("6", "28")):
            raise RuntimeError("saída inesperada")


def verificar(pasta, modos):
    if {v["vm"] for v in estado()} != set(VMS) or any(v["ligada"] for v in estado()):
        raise RuntimeError("inventário inesperado")
    if "nat" in modos:
        print("NAT individual", flush=True)
        for vm in VMS:
            iniciar(vm)
            saida(vm, True)
            agente("desligar", vm)
    if "lan" not in modos:
        return
    exe = pasta / "dupla"
    subprocess.run(["aarch64-linux-gnu-gcc", "-Os", "-static", "-nostdlib", "-s",
                    "-Wl,-z,max-page-size=4096", ROOT / "examples/rede/dupla.c", "-o", exe], check=True)
    print("LAN domestica", flush=True)
    rede("criar", "dupla")
    for vm in VMS:
        rede("conectar", "dupla", vm)
    for vm in VMS:
        iniciar(vm)
        # Pela entrada padrão do agente: nem todo CFW tem base64 (a AmberELEC não tem).
        enviar_arquivo(vm, exe, "/tmp/dupla")
    clientes = rede("estado", "dupla")["clientes"]
    if len(clientes) != 2 or not all(v["ipv4"] == v["ipv4_reservado"] for v in clientes):
        raise RuntimeError("DHCP incompleto")
    for modo in ("on", "off", "on"):
        rede("internet", "dupla", modo)
        print("Saída", modo, flush=True)
        dupla(*VMS)
        dupla(*reversed(VMS))
        for vm in VMS:
            saida(vm, modo == "on")
    for vm in VMS:
        agente("desligar", vm)
    if rede("estado", "dupla")["estado"] != "parada":
        raise RuntimeError("roteador ainda ativo")


def main(nomes, modos, ensaio=verificar):
    print(subprocess.check_output(["qemu-system-aarch64", "--version"], text=True).splitlines()[0])
    pasta = Path(tempfile.mkdtemp(prefix="pb07-"))
    try:
        preparar(pasta, nomes, vincular=False)
    except Exception:
        shutil.rmtree(pasta)
        raise
    os.environ["XDG_CACHE_HOME"] = str(pasta / "cache")
    try:
        for v in estado():
            print(v["vm"], v["cfw"], flush=True)
        ensaio(pasta, modos)
    finally:
        for v in estado():
            if v["ligada"] and v["vm"] in VMS and Path(v["pasta"]).parent == pasta:
                try:
                    agente("desligar", v["vm"])
                except RuntimeError:
                    print("Desligamento pendente", v["vm"])
        if any(v["ligada"] for v in estado()):
            print("Biblioteca preservada para recuperação", pasta)
            raise RuntimeError("VM ainda ligada")
        shutil.rmtree(pasta)
        print("Cópias encerradas e removidas")


if __name__ == "__main__":
    try:
        if len(sys.argv) < 3 or set(sys.argv[3:]) - {"nat", "lan"}:
            sys.exit("uso: ensaio_m1.py <vm1> <vm2> [nat|lan]")
        main(sys.argv[1:3], sys.argv[3:] or ("nat", "lan"))
    except Exception as erro:
        dados = erro.args[0] if erro.args and isinstance(erro.args[0], dict) else {}
        if isinstance(erro, (RuntimeError, ValueError)) and not dados:
            print(str(erro))
        if isinstance(erro, StopIteration):
            print("VM ou biblioteca ausente, confira agente estado")
        print("Falha", type(erro).__name__, dados.get("vm", ""), dados.get("codigo", ""),
              dados.get("codigo_erro", ""), getattr(erro, "returncode", ""))
        if dados.get("erro"):
            # a resposta do agente traz o motivo; sem ele, uma falha ao ligar não diz nada
            print("Motivo:", dados["erro"])
        sys.exit(1)

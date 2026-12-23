"""T03.6: descoberta em LAN offline com o binário ARM64 real do KMP."""
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import secrets
import shlex
import subprocess
import sys
import time

from ensaio_m1 import ROOT, VMS, iniciar, main, rede, ssh


def enviar(vm, destino, dados):
    proc = subprocess.run([ROOT / "portbench", "agente", "ssh", vm, "--stdin",
                           "cat > " + shlex.quote(destino)], input=dados, capture_output=True, timeout=150)
    if proc.returncode or not json.loads(proc.stdout)["ok"]:
        raise RuntimeError(f"{vm}: falha ao enviar {destino}")


def torrent(dados):
    # Torrent v1 de um único arquivo sintético, sem tracker nem endereços de pares.
    tamanho = 65536
    partes = b"".join(hashlib.sha1(dados[i:i+tamanho]).digest() for i in range(0, len(dados), tamanho))
    metainfo = (f"d4:infod6:lengthi{len(dados)}e4:name9:teste.bin12:piece lengthi{tamanho}e"
                f"6:pieces{len(partes)}:").encode() + partes + b"ee"
    return base64.b64encode(metainfo).decode()


def rpc(vm, token, metodo, *args):
    pedido = json.dumps(dict(jsonrpc="2.0", id=1, method=metodo, params=["token:" + token, *args]))
    resultado = json.loads(ssh(vm, "curl -fsS --max-time 10 --data-binary " + shlex.quote(pedido)
                               + " http://127.0.0.1:26801/jsonrpc"))
    if "error" in resultado:
        raise RuntimeError(f'{vm}: {metodo} falhou ({resultado["error"]["code"]})')
    return resultado["result"]


def preparar_kmp(vm, exe, pasta, token, limite="128K"):
    ssh(vm, f"mkdir -p {pasta}/downloads")
    enviar(vm, pasta + "/kmp", exe)
    ssh(vm, f"cd {pasta} && chmod 700 kmp && (KMP_RPC_SECRET={token} ./kmp --upload-limit {shlex.quote(limite)} "
            "--local-discovery=true </dev/null >daemon.log 2>&1 &)")
    for _ in range(25):
        try:
            versao = rpc(vm, token, "aria2.getVersion")
            break
        except RuntimeError:
            time.sleep(1)
    else:
        raise RuntimeError(f"{vm}: RPC indisponível")
    print(vm, versao["version"], flush=True)
    if not {"LPD", "PeerTotals"}.issubset(versao["enabledFeatures"]):
        raise RuntimeError("Daemon sem LPD ou PeerTotals")


def testar(pasta, binario):
    rede("internet", "dupla", "off")
    clientes = rede("estado", "dupla")["clientes"]
    ips = {v["vm"]: v["ipv4"] for v in clientes if v["ipv4"] == v["ipv4_reservado"]}
    if set(ips) != set(VMS):
        raise RuntimeError("DHCP incompleto")
    ssdp(ips)
    exe = Path(binario).read_bytes()
    token = secrets.token_hex(16)
    local = "/tmp/lpd-" + secrets.token_hex(5)
    origem, destino = VMS
    try:
        for vm in VMS:
            preparar_kmp(vm, exe, local, token)
        dados = secrets.token_bytes(4 * 1024 * 1024)
        arquivo = local + "/downloads/teste.bin"
        enviar(origem, arquivo, dados)
        info = torrent(dados)
        gids = {vm: rpc(vm, token, "aria2.addTorrent", info, [], {}) for vm in VMS}
        limite = time.monotonic() + 150
        restaurada = False
        while time.monotonic() < limite:
            total = int(rpc(destino, token, "aria2.tellStatus", gids[destino])["completedLength"])
            if not restaurada and total:
                pares = {vm: rpc(vm, token, "kmp.getPeerTotals", gids[vm]) for vm in VMS}
                for vm in VMS:
                    for p in pares[vm]:
                        print(vm, p["source"], p["network"], "recebidos", p["downloadedBytes"],
                              "enviados", p["uploadedBytes"], flush=True)
                if not any(p["source"] == "Lpd" and p["ip"] == ips[outro]
                           and int(p[campo]) > 0 for vm, outro, campo in
                           [(origem, destino, "uploadedBytes"), (destino, origem, "downloadedBytes")]
                           for p in pares[vm]):
                    raise RuntimeError("Transferência sem comprovação de LPD")
                if total >= len(dados) or rede("estado", "dupla")["internet_permitida"]:
                    raise RuntimeError("Não foi possível medir o progresso offline")
                print("LPD confirmado sem WAN,", total, "bytes recebidos", flush=True)
                rede("internet", "dupla", "on")
                if not rede("estado", "dupla")["internet_permitida"]:
                    raise RuntimeError("Saída continua bloqueada")
                restaurada = True
            elif restaurada and total == len(dados):
                if ssh(destino, "sha256sum " + arquivo).split()[0] != hashlib.sha256(dados).hexdigest():
                    raise RuntimeError("Arquivo divergente")
                print("Transferência concluída após restauração, SHA-256 conferido", flush=True)
                return
            time.sleep(2)
        raise TimeoutError("Transferência incompleta")
    finally:
        for vm in VMS:
            try:
                rpc(vm, token, "aria2.shutdown")
            except (RuntimeError, ValueError):
                pass


BUSCA = (b'M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: "ssdp:discover"\r\n'
         b'MX: 1\r\nST: ssdp:all\r\n\r\n')


def ssdp(ips):
    for origem, destino in (VMS, VMS[::-1]):
        comum = f"""
import socket, time
s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
grupo = ('239.255.255.250', 1900)
busca = {BUSCA!r}
"""
        ouvir = comum + f"""
s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
s.bind(('', 1900))
s.setsockopt(socket.IPPROTO_IP, socket.IP_ADD_MEMBERSHIP,
             socket.inet_aton(grupo[0]) + socket.inet_aton('{ips[destino]}'))
fim = time.monotonic() + 18
while time.monotonic() < fim:
    s.settimeout(fim - time.monotonic())
    dados, remetente = s.recvfrom(2048)
    if dados == busca and remetente[0] == '{ips[origem]}':
        print('recebido')
        break
"""
        enviar_busca = comum + """
s.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 2)
for _ in range(5):
    s.sendto(busca, grupo)
    time.sleep(1)
"""
        with ThreadPoolExecutor(1) as pool:
            recebido = pool.submit(ssh, destino, "python3 -c " + shlex.quote(ouvir))
            time.sleep(2)
            ssh(origem, "python3 -c " + shlex.quote(enviar_busca))
            if recebido.result() != "recebido":
                raise RuntimeError("M-SEARCH não recebido")
        print(origem, "→", destino, "SSDP confirmado", flush=True)


def executar(pasta, binario):
    rede("criar", "dupla", "--cenario", "lan-offline")
    for vm in VMS:
        rede("conectar", "dupla", vm)
    for vm in VMS:
        iniciar(vm)
    testar(pasta, binario)


if __name__ == "__main__":
    if len(sys.argv) != 4 or not Path(sys.argv[3]).is_file():
        sys.exit("uso: ensaio_lpd.py <vm1> <vm2> <kmp-torrentd ARM64>")
    main(sys.argv[1:3], sys.argv[3], executar)

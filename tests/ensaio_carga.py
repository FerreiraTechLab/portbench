"""T07.6. Mede 2–4 cópias de dArkOS, com discos temporários no meio escolhido."""
import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import secrets
import shlex
import shutil
import subprocess
import tempfile
import time

from ensaio_boot import estado
from ensaio_lpd import enviar, preparar_kmp, rpc
from ensaio_m1 import agente, iniciar, rede, ssh

MIB = 1024 ** 2


def memoria():
    campos = {l.split(":")[0]: int(l.split()[1]) // 1024
              for l in Path("/proc/meminfo").read_text().splitlines()}
    return {k: campos[k] for k in ("MemTotal", "MemAvailable", "SwapFree")}


def espaco_minimo(base, maximo, mib):
    # Um arquivo na origem e um por receptor, sem reutilizar os das rodadas anteriores.
    return base + (800 + sum(range(2, maximo + 1)) * mib) * MIB


def preparar(origem, pasta, vms):
    # Uma cópia da base por rodada. Nenhum QEMU abre o qcow2 original.
    fonte = Path(origem["pasta"])
    comum = fonte.parent / "comum"
    if not (comum / "ssh/id_portbench").is_file() or not (comum / "Image-virt").is_file():
        raise ValueError("O ensaio requer uma biblioteca POSIX com SSH e kernel")
    info = json.loads(subprocess.check_output(["qemu-img", "info", "--output=json", fonte / "disco.qcow2"]))
    base = pasta / "base.qcow2"
    shutil.copyfile(fonte / "disco.qcow2", base)
    if "backing-filename" in info:
        imagem = (fonte / info["backing-filename"]).resolve(strict=True)
        subprocess.run(["qemu-img", "rebase", "-u", "-f", "qcow2", "-F", info["backing-filename-format"],
                        "-b", imagem, base], check=True)
    (pasta / "comum").symlink_to(comum)
    for i, vm in enumerate(vms):
        alvo = pasta / vm
        alvo.mkdir()
        (alvo / "vm.conf").write_text(f"PROFILE=darkos\nSSH_HOST_PORT={24201+i}\nRAM=1024\nCPUS=4\n")
        subprocess.run(["qemu-img", "create", "-q", "-f", "qcow2", "-F", "qcow2",
                        "-b", base, alvo / "disco.qcow2"], check=True)
    os.environ.update(PORTBENCH_DATA=str(pasta), XDG_CONFIG_HOME=str(pasta / "cfg"),
                      XDG_CACHE_HOME=str(pasta / "cache"))
    rede("criar", "carga", "--cenario", "lan-offline")
    for vm in vms:
        rede("conectar", "carga", vm)


def processos(discos):
    achados = {}
    for proc in Path("/proc").glob("[0-9]*"):
        try:
            args = (proc / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if not args[0].endswith(b"qemu-system-aarch64"):
            continue
        for d in discos:
            if any(arg.startswith(b"file=" + bytes(d) + b",") for arg in args):
                achados[d] = proc
    if set(achados) != set(discos):
        raise RuntimeError("Não consegui identificar todos os processos QEMU")
    return list(achados.values())


def amostra(procs, discos):
    rss = leitura = escrita = 0
    for p in procs:
        rss += int((p / "statm").read_text().split()[1]) * os.sysconf("SC_PAGE_SIZE")
        io = dict(l.split(": ") for l in (p / "io").read_text().splitlines())
        leitura += int(io["read_bytes"])
        escrita += int(io["write_bytes"])
    return dict(**memoria(), rss=rss / MIB, leitura=leitura / MIB, escrita=escrita / MIB,
                discos=[d.stat().st_blocks * 512 / MIB for d in discos])


def metainfo(bloco, nome, tamanho):
    partes = hashlib.sha1(bloco).digest() * tamanho
    cab = (f"d4:infod6:lengthi{tamanho * MIB}e4:name{len(nome)}:{nome}"
           f"12:piece lengthi{MIB}e6:pieces{len(partes)}:").encode()
    return base64.b64encode(cab + partes + b"ee").decode()


def observar(vm, operacao, *args):
    """Só para leituras e sync. Nunca repetir a inclusão de um torrent."""
    for tentativa in range(3):
        try:
            return operacao(vm, *args)
        except (subprocess.TimeoutExpired, RuntimeError, ValueError):
            if tentativa == 2:
                raise RuntimeError(f"{vm}: falha persistente na medição") from None
            print(vm, "consulta indisponível, nova tentativa", flush=True)
            time.sleep(5)


def rodada(pasta, vms, tamanho, token, local):
    nome = f"carga{len(vms)}.bin"
    arquivo = local + "/downloads/" + nome
    bloco = secrets.token_bytes(MIB)
    info = metainfo(bloco, nome, tamanho)
    esperado = hashlib.sha256()
    for _ in range(tamanho):
        esperado.update(bloco)
    enviar(vms[0], local + "/bloco", bloco)
    gerar = f"""import os
b = open('{local}/bloco','rb').read()
with open('{arquivo}','wb') as f:
    for _ in range({tamanho}):
        f.write(b)
    f.flush()
    os.fsync(f.fileno())"""
    ssh(vms[0], "python3 -c " + shlex.quote(gerar))

    def chamada(vm, metodo, *args):
        if metodo == "aria2.tellStatus":
            return observar(vm, rpc, token, metodo, *args)
        try:
            return rpc(vm, token, metodo, *args)
        except (RuntimeError, subprocess.TimeoutExpired):
            raise RuntimeError(f"{vm}: falha em {metodo}") from None

    gid = chamada(vms[0], "aria2.addTorrent", info, [], {})
    limite = time.monotonic() + 180
    while int(chamada(vms[0], "aria2.tellStatus", gid)["completedLength"]) != tamanho * MIB:
        if time.monotonic() > limite:
            raise TimeoutError("A origem não validou o arquivo")
        time.sleep(2)

    discos = [pasta / v / "disco.qcow2" for v in vms]
    procs = processos(discos)
    inicio = amostra(procs, discos)
    amostras = [inicio]
    print("Transferência", len(vms), "VMs", inicio, flush=True)
    t0 = time.monotonic()
    with ThreadPoolExecutor(len(vms)) as pool:
        def receber(vm):
            identificador = chamada(vm, "aria2.addTorrent", info, [], {})
            while time.monotonic() - t0 < 1200:
                status = chamada(vm, "aria2.tellStatus", identificador)
                if int(status["completedLength"]) == tamanho * MIB:
                    break
                print(vm, int(status["completedLength"]) // MIB, "MiB", flush=True)
                time.sleep(8)
            else:
                raise TimeoutError("Download incompleto")
            observar(vm, ssh, "sync")
            return time.monotonic() - t0
        tarefas = [pool.submit(receber, v) for v in vms[1:]]
        while not all(t.done() for t in tarefas):
            time.sleep(2)
            amostras.append(amostra(procs, discos))
            if len(amostras) % 30 == 0:
                print("Amostra", amostras[-1], flush=True)
        tempos = [t.result() for t in tarefas]
    fim = amostra(procs, discos)
    for vm in vms[1:]:
        if observar(vm, ssh, "sha256sum " + arquivo).split()[0] != esperado.hexdigest():
            raise RuntimeError("Arquivo divergente")
    if rede("estado", "carga")["internet_permitida"]:
        raise RuntimeError("Saída externa habilitada")
    return dict(vms=len(vms), mib=tamanho, segundos=[round(t, 1) for t in tempos],
                rss_pico=round(max(a["rss"] for a in amostras)),
                memoria_min=min(a["MemAvailable"] for a in amostras),
                swap_livre_min=min(a["SwapFree"] for a in amostras),
                leitura=round(fim["leitura"] - inicio["leitura"], 1),
                escrita=round(fim["escrita"] - inicio["escrita"], 1),
                crescimento=[round(b-a, 1) for a, b in zip(inicio["discos"], fim["discos"])])


def executar(args):
    origem = next(v for v in estado() if v["vm"] == args.vm)
    if origem["perfil"] != "darkos" or origem["ligada"] or not origem["disco"]:
        raise ValueError("Use uma VM dArkOS desligada com disco")
    exe = args.binario.read_bytes()
    token = secrets.token_hex(16)
    local = "/roms/pb-" + secrets.token_hex(6)
    vms = ["carga" + secrets.token_hex(4) + str(i) for i in range(args.maximo)]
    if not 1 <= args.mib <= 1024:
        raise ValueError("Use de 1 a 1024 MiB por transferência")
    if not args.destino.is_dir():
        raise ValueError("Destino ausente")
    base = (Path(origem["pasta"]) / "disco.qcow2").stat().st_size
    if shutil.disk_usage(args.destino).free < espaco_minimo(base, args.maximo, args.mib):
        raise RuntimeError("Espaço insuficiente para a cópia e todas as etapas")
    pasta = Path(tempfile.mkdtemp(prefix="pbcarga-", dir=args.destino.resolve()))
    ligadas = []
    print("Temporários", pasta, memoria(), flush=True)
    try:
        preparar(origem, pasta, vms)
        for n, vm in enumerate(vms, 1):
            if memoria()["MemAvailable"] < 1800 or shutil.disk_usage(pasta).free < (800 + n * args.mib) * MIB:
                raise RuntimeError("Margem de memória ou disco insuficiente para o próximo nível")
            ligadas.append(vm)
            iniciar(vm)
            print(ssh(vm, "df -Pm /roms | tail -1"), flush=True)
            preparar_kmp(vm, exe, local, token, "0")
            if n >= 2 and (not args.somente or n == args.maximo):
                print("RESULTADO", json.dumps(rodada(pasta, vms[:n], args.mib, token, local)), flush=True)
    finally:
        for vm in reversed(ligadas):
            try:
                if agente("estado", vm)["ligada"]:
                    agente("desligar", vm)
            except (RuntimeError, subprocess.TimeoutExpired):
                print("Verificar desligamento", vm, flush=True)
        if ligadas and any(v["ligada"] for v in estado()):
            raise RuntimeError(f"Biblioteca preservada em {pasta}")
        shutil.rmtree(pasta)
        print("Biblioteca temporária removida", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("vm")
    parser.add_argument("binario", type=Path)
    parser.add_argument("destino", type=Path)
    parser.add_argument("--maximo", type=int, choices=(2, 3, 4), default=4)
    parser.add_argument("--somente", action="store_true", help="medir apenas o nível de --maximo")
    parser.add_argument("--mib", type=int, default=200)
    executar(parser.parse_args())

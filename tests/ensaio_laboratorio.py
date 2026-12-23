"""E13. Exercita o Client Python e o daemon ARM64 sem alterar os discos originais."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import secrets
import sys
import time

from ensaio_lpd import enviar, preparar_kmp, rpc
from ensaio_m1 import iniciar, main, rede, ssh, VMS
from laboratorio import laboratorio


def memoria(pid):
    """Amostra do supervisor, espelho, tracker, nó de seed e daemon nativo no host."""
    raiz = Path(f"/proc/{pid}")
    try:
        filhos = (raiz / f"task/{pid}/children").read_text().split()
        rss = next(int(s.split()[1]) for s in (raiz / "status").read_text().splitlines()
                   if s.startswith("VmRSS:"))
    except (OSError, StopIteration):
        return 0
    return rss + sum(memoria(int(f)) for f in filhos)


def verificar(pasta, opcoes):
    kmp, modo = opcoes
    for vm in VMS:
        rede("criar", vm, "--cenario", modo)
        rede("conectar", vm, vm)
    for vm in VMS:
        iniciar(vm)
    lab = pasta / "lab"
    lab.mkdir()
    raiz = "/tmp/pb13"
    exe = (kmp / "KMP/libs.aarch64/kmp-torrentd").read_bytes()
    with laboratorio(kmp, lab) as (item, proc), ThreadPoolExecutor(2) as pool:
        def preparar(vm):
            ssh(vm, f"mkdir -p {raiz}")
            for nome in ("catalog_sync.py", "catalog_security.py", "catalog-root.pub", "port_mapper.py"):
                enviar(vm, raiz + "/" + nome, (kmp / "KMP" / nome).read_bytes())
            for f in (lab / "cliente").iterdir():
                enviar(vm, raiz + "/" + f.name, f.read_bytes())
            print(vm, ssh(vm, f"cd {raiz} && date -u && curl -sS --max-time 10 --cacert tls.pem "
                          "https://203.0.113.2:8443/head.json | wc -c"))
            assert not rede("estado", vm)["internet_permitida"]

        list(pool.map(preparar, VMS))
        for ativo in ("off", "on"):
            token = secrets.token_hex(16)
            base = raiz + "/" + ativo

            def sincronizar(vm):
                rede("servico", vm, "upnp", ativo)
                preparar_kmp(vm, exe, base, token, "512K")
                cmd = f"cd {raiz} && export SSL_CERT_FILE={raiz}/tls.pem && "
                if ativo == "off":
                    recusa = ssh(vm, cmd + "python3 catalog_sync.py discover --sources fontes.txt "
                                 "--public-key catalog-root.pub --pending negado --state negado.json || true")
                    print(vm, "raiz oficial", recusa)
                    assert "assinatura inválida" in json.loads(recusa)["error"]
                else:
                    ssh(vm, cmd + "python3 -c 'import port_mapper as p; p.UpnpMapping.create(6881)'")
                    assert len(rede("estado", vm)["mapeamentos"]) == 2
                dados = ssh(vm, cmd + f"export KMP_ARIA2_SECRET={token} && timeout 65 python3 catalog_sync.py sync "
                            f"--sources fontes.txt --public-key teste.pub --pending {base}/pending "
                            f"--state {base}/state.json --active {base}/active.json --downloads {base}/downloads "
                            "--rpc http://127.0.0.1:26801/jsonrpc || tail -c 800 " + base + "/daemon.log")
                print(vm, ativo, dados[:950])
                assert json.loads(dados)["ok"]
                assert json.loads(ssh(vm, f"cat {base}/active.json"))["items"][0] == item

            list(pool.map(sincronizar, VMS))
            for i, vm in enumerate(VMS):
                if i and ativo == "on" and modo == "casas":
                    (lab / "so-pares").touch()
                metainfo = ssh(vm, f"""python3 -c 'import json;print(json.load(open("{base}/active.json"))["items"][0]["torrent"])'""")
                gid = rpc(vm, token, "aria2.addTorrent", metainfo, [], {})
                limite = time.monotonic() + 55
                while time.monotonic() < limite:
                    if int(rpc(vm, token, "aria2.tellStatus", gid)["completedLength"]) == item["sizeBytes"]:
                        break
                    time.sleep(1)
                pares = rpc(vm, token, "kmp.getPeerTotals", gid)
                print(vm, modo, ativo, [(p["ip"], p["source"], p["downloadedBytes"]) for p in pares])
                assert any(int(p["downloadedBytes"]) > 0 for p in pares)
                if (lab / "so-pares").exists():
                    assert any(p["ip"].startswith("192.0.2.") and int(p["downloadedBytes"]) for p in pares)
                assert ssh(vm, f"sha256sum {base}/downloads/love-teste.zip").split()[0] == item["packageSha256"]
            for vm in VMS:
                print(vm, "memória", ssh(vm, "grep MemAvailable /proc/meminfo"))
                rpc(vm, token, "aria2.shutdown")
            print("Serviços RSS KiB", memoria(proc.pid))
            print("Nó", (lab / "seed/memlog.jsonl").read_text()[-400:])
            assert proc.poll() is None
            time.sleep(2)


if __name__ == "__main__":
    if len(sys.argv) != 5 or sys.argv[4] not in ("casas", "cgnat"):
        sys.exit("uso: ensaio_laboratorio.py darkos muos ../KMP casas|cgnat")
    main(sys.argv[1:3], (Path(sys.argv[3]).resolve(), sys.argv[4]), verificar)

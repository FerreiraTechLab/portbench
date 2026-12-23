"""E13. Catálogo efêmero e cliente opcional numa cópia local do KMP."""
import argparse
import base64
from contextlib import contextmanager
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import zipfile

ROOT = Path(__file__).resolve().parents[1]
if __package__:
    from . import transito, roteador
else:
    sys.path.insert(0, str(ROOT / "lib"))
    import transito, roteador

URL = f"https://{transito.LAB}:8443/"
TRACKER = f"http://{transito.LAB}:6969/announce"


def criar(kmp, pasta):
    espelho = pasta / "espelho"
    pacotes = espelho / "packages"
    pacotes.mkdir(parents=True)
    cliente = pasta / "cliente"
    cliente.mkdir()
    (cliente / "fontes.txt").write_text(URL + "\n")
    (pasta / "fontes.txt").write_text(espelho.as_uri() + "/\n")
    chave = pasta / "assinatura.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "ED25519", "-out", chave], check=True)
    subprocess.run(["openssl", "pkey", "-in", chave, "-pubout", "-out", cliente / "teste.pub"], check=True)
    subprocess.run(["openssl", "req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256",
                    "-nodes", "-days", "2", "-subj", "/CN=Portbench offline",
                    "-addext", f"subjectAltName=IP:{transito.LAB}", "-keyout", pasta / "tls.key",
                    "-out", cliente / "tls.pem"], check=True)
    construir = runpy.run_path(str(kmp / "tools/make-file-torrent.py"))["build"]
    pacote = pacotes / "love-teste.zip"
    origem = ROOT / "examples/love-teste"
    with zipfile.ZipFile(pacote, "w") as z:
        z.write(origem / "love-teste.sh", "love-teste.sh")
        for arquivo in (origem / "game").iterdir():
            z.write(arquivo, "love-teste/game/" + arquivo.name)
        # Mais de uma peça para permitir observar a origem dos dados.
        z.writestr("love-teste/amostra.bin", os.urandom(512 * 1024))
    torrent = pasta / "port.torrent"
    magnet = construir(pacote, torrent, [TRACKER], [])
    item = dict(id="love-teste", name="Love Teste", version="1.0", description="Teste offline do Portbench",
                license="Uso local", sizeBytes=pacote.stat().st_size,
                packageSha256=hashlib.sha256(pacote.read_bytes()).hexdigest(), packageFile=pacote.name,
                infoHash=magnet.split("btih:")[1][:40], magnet=magnet,
                torrent=base64.b64encode(torrent.read_bytes()).decode(),
                install=dict(portId="love-teste", paths=["love-teste.sh", "love-teste"]))
    catalogo = pasta / "catalog-00000003.json"
    agora = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    catalogo.write_text(json.dumps(dict(schemaVersion=2, sequence=3, generatedAt=agora, items=[item])))
    torrent = pasta / "catalog.torrent"
    magnet = construir(catalogo, torrent, [TRACKER], [])
    subprocess.run([sys.executable, "-B", kmp / "tools/catalog-release.py", catalogo, "--private-key", chave,
                    "--torrent", torrent, "--magnet", magnet, "--valid-days", "1", "--output", espelho], check=True)
    chave.unlink()
    (espelho / "snapshots").mkdir()
    shutil.move(espelho / catalogo.name, espelho / "snapshots" / catalogo.name)
    return item


def montar_cliente(kmp, pasta):
    """O launcher separado é a opção explícita. Não alterar a raiz instalada nem o game.love oficial."""
    destino = pasta / "port/KMP-Lab"
    shutil.copytree(kmp / "KMP", destino, ignore=shutil.ignore_patterns(
        "conf", "downloads", "diagnostics", "__pycache__", "log.txt", "catalog-url.txt", "peer.txt"))
    shutil.copytree(pasta / "cliente", destino / "lab")
    script = (kmp / "KMP.sh").read_text()
    # O laboratório não aplica uma atualização pendente da instalação oficial.
    script = script[:script.index("CLIENT_UPDATER=")] + script[script.index('if [ -d "/opt/system/Tools/PortMaster/" ]'):]
    finalizacao = script.index('if [ -f "$SCRIPT_DIR/.kmp/client-update/pending.json" ]')
    script = script[:finalizacao] + script[script.index("printf 'Interface encerrada", finalizacao):]
    inicio = script.index('if [ -f "$GAMEDIR/catalog-sources.txt" ]')
    fim = script.index('bundled_torrentd=', inicio)
    script = script[:inicio] + '''mkdir -p "$CONFDIR/lab" "$CONFDIR/daemon" || exit 1
if [ ! -f "$CONFDIR/daemon/settings.conf" ]; then
    printf '%s\\n' 'rpc_port=26802' > "$CONFDIR/daemon/settings.conf"
fi
export KMP_PORTBENCH_LAB=1
export SSL_CERT_FILE="$GAMEDIR/lab/tls.pem"
export KMP_CATALOG_PUBLIC_KEY="$GAMEDIR/lab/teste.pub"
export KMP_CATALOG_SOURCES="$GAMEDIR/lab/fontes.txt"
export KMP_CATALOG_STATE="$CONFDIR/lab/state.json"
export KMP_CATALOG_PENDING="$CONFDIR/lab/pending"
export KMP_CATALOG_DOWNLOADS="$CONFDIR/lab/torrents"
export KMP_CATALOG_ACTIVE="$CONFDIR/lab/active.json"
unset KMP_CATALOG_URL KMP_PEER
export KMP_SELF_UPDATE=""
''' + script[fim:]
    if "GAMEDIR=/$directory/ports/KMP\n" not in script:
        raise ValueError("launcher KMP incompatível")
    script = script.replace("GAMEDIR=/$directory/ports/KMP\n", "GAMEDIR=/$directory/ports/KMP-Lab\n")
    launcher = destino.parent / "KMP Laboratorio.sh"
    launcher.write_text(script)
    launcher.chmod(0o755)
    conf = destino / "game/conf.lua"
    conf.write_text(conf.read_text().replace('"kdownloader_pm"', '"portbench_kmp_lab"'))
    lua = (destino / "game/main.lua").read_text()
    # Reservar a faixa acima da tela de 640x480, sem cobrir o cabeçalho da loja.
    escala = lua.index("    love.graphics.scale(scale, scale)", lua.index("function love.draw()"))
    topo = lua.index("\n", escala)
    lua = lua[:topo] + '''
    love.graphics.push()
    love.graphics.translate(16, 24)
    love.graphics.scale(0.95, 0.95)''' + lua[topo:]
    ponto = lua.rindex("    love.graphics.pop()")
    lua = lua[:ponto] + '''    love.graphics.pop()
    if os.getenv("KMP_PORTBENCH_LAB") == "1" then
        love.graphics.setColor(0.65, 0.16, 0.02, 1)
        love.graphics.rectangle("fill", 0, 0, 640, 24)
        love.graphics.setFont(fontSub)
        love.graphics.setColor(1, 1, 1, 1)
        love.graphics.printf("LABORATÓRIO PORTBENCH · CATÁLOGO DE TESTE", 0, 3, 640, "center")
    end
''' + lua[ponto:]
    (destino / "game/main.lua").write_text(lua)
    with zipfile.ZipFile(destino / "game.love", "w", zipfile.ZIP_DEFLATED) as z:
        for f in (destino / "game").rglob("*"):
            if f.is_file():
                z.write(f, f.relative_to(destino / "game"))


@contextmanager
def laboratorio(kmp, pasta):
    kmp = kmp.resolve()
    node = kmp / "build/torrentd/kmp-torrentd-linux-amd64"
    if not node.is_file():
        raise FileNotFoundError(f"compile o daemon Linux do KMP em {node}")
    item = criar(kmp, pasta)
    montar_cliente(kmp, pasta)
    base = roteador.pasta_vr(os.getenv("XDG_RUNTIME_DIR") or "/tmp", "laboratorio").parent
    comando = ["unshare", "-Urnpf", "--kill-child", sys.executable, "-I", "-B",
               ROOT / "lib/servidor_lab.py", kmp, pasta, transito.prefixo(base)]
    with subprocess.Popen(comando, stdin=subprocess.PIPE) as proc:
        try:
            for _ in range(200):
                if proc.poll() is not None:
                    raise RuntimeError("servidor do laboratório encerrou durante o início")
                if (pasta / "pronto").exists():
                    break
                time.sleep(.1)
            else:
                raise TimeoutError("nó de seed não ficou pronto")
            yield item, proc
        finally:
            proc.stdin.close()
            try:
                proc.wait(12)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kmp", type=Path)
    args = parser.parse_args()
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        with tempfile.TemporaryDirectory(prefix="pb13-") as tmp:
            with laboratorio(args.kmp, Path(tmp)) as (_, proc):
                print(f"Laboratório ativo em {URL} · cópia do Client em {tmp}/port · Ctrl+C para encerrar", flush=True)
                sys.exit(proc.wait())
    except KeyboardInterrupt:
        pass
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as erro:
        sys.exit(f"Laboratório indisponível — {erro}")

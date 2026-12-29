#!/usr/bin/env python3
"""tests/test_componentes.py — o download e a instalação dos componentes (lib/componentes.py) quando algo dá errado.

Sem rede, sem root e sem VM: um servidor local imita a API de releases do GitHub e serve pacotes pequenos, com a mesma
estrutura e as identidades do checkout. Rodar: python3 tests/test_componentes.py
"""
import hashlib
import http.server
import importlib.util
import io
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.dont_write_bytecode = True
spec = importlib.util.spec_from_file_location("componentes", os.path.join(ROOT, "lib", "componentes.py"))
C = importlib.util.module_from_spec(spec)
spec.loader.exec_module(C)
C.say = lambda msg: None
IDS = {name: (typ, cid, prof) for name, typ, cid, prof in C.wanted(ROOT)}
# a libmks é do PC: fora do "tudo" e do wanted(), mas sai nas mesmas releases
_n, _t, _c, _p = C.libmks_item(ROOT)
ALL = dict(IDS, **{_n: (_t, _c, _p)})


def package(typ, name, cid, text="novo", evil=None):
    """Um .tar.zst com a estrutura do componente; text marca o conteúdo."""
    files = {"kernel": {"Image-virt": text, "Image-virt.licenca.txt": "GPL", "Image-virt.id": cid + "\n"},
             "overlay": {"overlay/opt/studio/bin/studio-pad": text, "overlay/usr/lib/libSDL2.so": text,
                         "overlay/licencas/arquivos.tsv": "x", "overlay/.id": cid + "\n"},
             "libmks": {"libmks/lib/libmks-1.so.0.1.5": text, "libmks/girepository-1.0/Mks-1.typelib": text,
                        "libmks/licencas/COPYING": "LGPL", "libmks/.id": cid + "\n"}}.get(
        typ, {f"overlay/{name}/lib/libgbm.so": text, f"overlay/{name}/.id": cid + "\n"})
    if evil:
        files[evil] = "mal"
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w") as t:
        for p, data in files.items():
            ti = tarfile.TarInfo(p)
            ti.size = len(data)
            t.addfile(ti, io.BytesIO(data.encode()))
    return subprocess.run(["zstd", "-q", "-c"], input=raw.getvalue(), capture_output=True, check=True).stdout


class Server(http.server.ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self):
        super().__init__(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self.server_port}"
        self.files, self.releases = {}, []
        self.cut, self.slow = set(), set()     # arquivos que caem no meio / que andam devagar
        threading.Thread(target=self.serve_forever, daemon=True).start()

    def release(self, tag, names, text="novo", ids=None, fmt=1, evil=None):
        comps = []
        for n in names:
            typ, cid, prof = ALL[n]
            cid = (ids or {}).get(n, cid)
            data = package(typ, n, cid, text, evil)
            f = f"{tag}-{n}.tar.zst"
            self.files[f] = data
            comps.append({"type": typ, "name": n, "id": cid, "file": f, "size": len(data), "unpacked_size": 1000,
                          "sha256": hashlib.sha256(data).hexdigest()})
        self.files[f"{tag}-manifest.json"] = json.dumps({"format": fmt, "tag": tag, "components": comps}).encode()
        assets = [{"name": "manifest.json", "browser_download_url": f"{self.url}/f/{tag}-manifest.json"}] + [
            {"name": c["file"], "browser_download_url": f"{self.url}/f/{c['file']}"} for c in comps]
        self.releases.insert(0, {"tag_name": tag, "draft": False, "assets": assets})      # a mais nova primeiro


class Handler(http.server.BaseHTTPRequestHandler):
    def log_message(self, *_a):
        pass

    def do_GET(self):
        s = self.server
        if self.path.startswith("/repos/"):
            data, name = json.dumps(s.releases).encode(), ""
        else:
            name = self.path.rsplit("/", 1)[1]
            data = s.files.get(name)
        if data is None:
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if name in s.cut:
            self.wfile.write(data[:len(data) // 2])      # a conexão cai no meio
            return
        if name in s.slow:
            self.wfile.write(data[:len(data) // 2])
            self.wfile.flush()
            time.sleep(20)
            return
        self.wfile.write(data)


class Componentes(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="pb-teste-")
        self.comum = os.path.join(self.dir, "lib", "comum")
        self.srv = Server()
        C.API = self.srv.url

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.dir, ignore_errors=True)

    def baixar(self, *targets, **kw):
        extra = [x for k, v in kw.items() for x in (["--" + k.replace("_", "-")] + ([] if v is True else [v]))]
        return C.main(["baixar", ROOT, self.comum, *targets, "--de", "dono/releases", *extra])

    def read(self, rel):
        with open(os.path.join(self.comum, rel)) as f:
            return f.read()

    def id(self, name):
        return C.installed_id(self.comum, ALL[name][0], name)

    def no_leftovers(self):
        left = [n for n in os.listdir(self.comum) if n.startswith(".") and n != ".portbench-componentes.lock"]
        self.assertEqual(left, [])

    def test_instalacao_limpa(self):
        self.srv.release("v1", list(IDS))
        self.baixar("tudo")
        for n, (_t, cid, _p) in IDS.items():
            self.assertEqual(self.id(n), cid)
        self.no_leftovers()

    def test_libmks_fora_do_tudo(self):
        self.srv.release("v1", list(ALL))
        self.baixar("tudo")
        self.assertIsNone(self.id("libmks"))       # o "tudo" é da pasta das VMs; a libmks é do PC
        self.baixar("libmks")
        self.assertEqual(self.id("libmks"), ALL["libmks"][1])
        self.assertEqual(self.read("libmks/lib/libmks-1.so.0.1.5"), "novo")
        self.baixar("libmks", so_faltando=True)    # já instalada: fica
        self.no_leftovers()

    def test_libmks_com_caminho_de_fora(self):
        self.srv.release("v1", ["libmks"], evil="overlay/usr/lib/libSDL2.so")
        with self.assertRaises(C.Erro):
            self.baixar("libmks")
        self.assertIsNone(self.id("libmks"))
        self.assertFalse(os.path.exists(os.path.join(self.comum, "overlay")))
        self.no_leftovers()

    def test_download_interrompido_e_nova_tentativa(self):
        self.srv.release("velha", ["kernel"], text="velho", ids={"kernel": "aaaaaaaaaaaa"})
        self.baixar("kernel", mais_nova=True)
        self.srv.release("v1", ["kernel"])
        self.srv.cut.add("v1-kernel.tar.zst")
        with self.assertRaisesRegex(C.Erro, "download falhou|incompleto"):
            self.baixar("kernel")
        self.assertEqual((self.id("kernel"), self.read("Image-virt")), ("aaaaaaaaaaaa", "velho"))
        self.no_leftovers()
        self.srv.cut.clear()
        self.baixar("kernel")
        self.assertEqual((self.id("kernel"), self.read("Image-virt")), (IDS["kernel"][1], "novo"))

    def test_hash_incorreto(self):
        self.srv.release("v1", ["overlay"])
        f = "v1-overlay.tar.zst"
        good = self.srv.files[f]
        self.srv.files[f] = good[:-1] + bytes([good[-1] ^ 1])
        with self.assertRaisesRegex(C.Erro, "SHA-256"):
            self.baixar("overlay")
        self.assertIsNone(self.id("overlay"))
        self.no_leftovers()
        self.srv.files[f] = good
        self.baixar("overlay")
        self.assertEqual(self.id("overlay"), IDS["overlay"][1])

    def test_versao_incompativel(self):
        self.srv.release("outra", ["kernel"], text="outra", ids={"kernel": "bbbbbbbbbbbb"})
        with self.assertRaisesRegex(C.Erro, "nenhuma release"):
            self.baixar("kernel")
        self.assertIsNone(self.id("kernel"))
        self.baixar("kernel", mais_nova=True)
        self.assertEqual(self.id("kernel"), "bbbbbbbbbbbb")       # o registro diz o que de fato foi instalado

    def test_escolhe_a_release_do_checkout_e_nao_a_mais_nova(self):
        self.srv.release("v1", ["kernel"], text="certa")
        self.srv.release("v2", ["kernel"], text="mais nova", ids={"kernel": "cccccccccccc"})
        self.baixar("kernel", mais_nova=True)
        self.assertEqual((self.id("kernel"), self.read("Image-virt")), (IDS["kernel"][1], "certa"))

    def test_formato_de_manifesto_desconhecido(self):
        self.srv.release("futura", ["kernel"], fmt=2)
        with self.assertRaisesRegex(C.Erro, "nenhuma release"):
            self.baixar("kernel", mais_nova=True)

    def test_pacote_com_caminho_de_fora(self):
        for evil in ("../../fora.txt", "ssh/id_portbench"):
            self.srv.releases.clear()
            self.srv.release("mal", ["knulli-mesa"], evil=evil)
            with self.assertRaisesRegex(C.Erro, "recusado|de fora do componente"):
                self.baixar("knulli")
            self.assertFalse(os.path.exists(os.path.join(self.comum, "ssh")))
            self.assertFalse(os.path.exists(os.path.join(self.dir, "lib", "fora.txt")))
            self.no_leftovers()

    def test_atualizacao_independente(self):
        velho = {n: "dddddddddddd" for n in IDS}
        self.srv.release("velha", list(IDS), text="velho", ids=velho)
        self.baixar("tudo", mais_nova=True)
        self.srv.release("v1", list(IDS))
        self.baixar("kernel")
        self.assertEqual((self.id("kernel"), self.id("overlay")), (IDS["kernel"][1], "dddddddddddd"))
        self.baixar("knulli")
        self.assertEqual(self.id("knulli-mesa"), IDS["knulli-mesa"][1])
        self.assertEqual((self.id("overlay"), self.id("archr-mesa")), ("dddddddddddd", "dddddddddddd"))
        self.baixar("overlay")
        self.assertEqual((self.id("overlay"), self.id("archr-mesa")), (IDS["overlay"][1], "dddddddddddd"))

    def test_sem_rede_com_copia_local(self):
        other = os.path.join(self.dir, "outra", "comum")
        self.srv.release("v1", ["kernel", "overlay", "knulli-mesa"])
        mine, self.comum = self.comum, other
        self.baixar("kernel", "overlay", "knulli")
        self.comum = mine
        C.API = "http://127.0.0.1:9"                             # ninguém escuta aqui
        self.baixar("kernel", "overlay", "knulli", outros=other)
        self.assertEqual(self.id("knulli-mesa"), IDS["knulli-mesa"][1])
        with self.assertRaisesRegex(C.Erro, "não consegui listar"):
            self.baixar("rocknix", outros=other)

    def test_sem_espaco(self):
        self.srv.release("v1", ["overlay"])
        real, C.free_bytes = C.free_bytes, lambda _p: 10
        try:
            with self.assertRaisesRegex(C.Erro, "falta espaço"):
                self.baixar("overlay")
        finally:
            C.free_bytes = real
        self.assertIsNone(self.id("overlay"))

    def child(self, code):
        """Roda o módulo noutro processo (para poder matá-lo), com a API apontando para o servidor do teste."""
        run = (f"import runpy, sys\nsys.argv=['componentes.py','baixar',{ROOT!r},{self.comum!r},'overlay','--de','a/b']\n"
               f"src=open({os.path.join(ROOT, 'lib/componentes.py')!r}).read().replace('https://api.github.com',{self.srv.url!r})\n"
               f"{code}\nexec(compile(src,'componentes.py','exec'),{{'__name__':'__main__'}})")
        return subprocess.Popen([sys.executable, "-c", run], stderr=subprocess.PIPE, text=True)

    def test_cancelado_no_download(self):
        self.srv.release("velha", ["overlay"], text="velho", ids={"overlay": "eeeeeeeeeeee"})
        self.baixar("overlay", mais_nova=True)
        self.srv.release("v1", ["overlay"])
        self.srv.slow.add("v1-overlay.tar.zst")
        for sig, clean in ((signal.SIGTERM, True), (signal.SIGKILL, False)):
            p = self.child("")
            for _ in range(100):
                if any(n.startswith(".baixando-") for n in os.listdir(self.comum)):
                    break
                time.sleep(0.1)
            time.sleep(0.3)
            p.send_signal(sig)
            err = p.communicate(timeout=10)[1]
            self.assertEqual(self.id("overlay"), "eeeeeeeeeeee")
            if clean:                                           # o Cancelar da interface limpa na saída
                self.assertIn("cancelado", err)
                self.no_leftovers()
        self.srv.slow.clear()
        self.baixar("overlay")                                  # morto à força: a próxima operação limpa
        self.assertEqual(self.id("overlay"), IDS["overlay"][1])
        self.no_leftovers()

    def test_morto_em_cada_passo_da_troca(self):
        """Mata o processo na N-ésima renomeação da troca, para todo N: sempre volta a um componente inteiro."""
        for first in (False, True):                             # atualizando e na 1ª instalação
            steps = 0
            for n in range(1, 40):
                shutil.rmtree(self.comum, ignore_errors=True)
                self.srv.releases.clear()
                if not first:
                    self.srv.release("velha", ["overlay"], text="velho", ids={"overlay": "ffffffffffff"})
                    self.baixar("overlay", mais_nova=True)
                self.srv.release("v1", ["overlay"])
                p = self.child("import os\nreal, left = os.rename, [%d]\ndef rename(a, b):\n    left[0] -= 1\n"
                               "    if left[0] == 0: os._exit(9)\n    real(a, b)\nos.rename = rename" % n)
                p.communicate(timeout=20)
                if p.returncode == 0:
                    break                                       # já passou de todas as renomeações
                steps += 1
                lk = C.lock(self.comum)
                C.recover(self.comum)
                lk.close()
                self.no_leftovers()
                got = self.id("overlay")
                if got == IDS["overlay"][1]:
                    want = "novo"                               # morreu depois da troca pronta
                else:
                    self.assertEqual(got, None if first else "ffffffffffff", f"passo {n}")
                    want = None if first else "velho"
                if want:
                    for rel in ("overlay/opt/studio/bin/studio-pad", "overlay/usr/lib/libSDL2.so"):
                        self.assertEqual(self.read(rel), want, f"passo {n}: {rel}")
            self.assertGreater(steps, 4)

    def test_duas_operacoes_ao_mesmo_tempo(self):
        self.srv.release("v1", ["kernel"])
        lk = C.lock(self.comum)
        with self.assertRaisesRegex(C.Erro, "outra operação"):
            self.baixar("kernel")
        lk.close()
        self.baixar("kernel")


if __name__ == "__main__":
    unittest.main()

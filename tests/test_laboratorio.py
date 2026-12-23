"""Contratos do E13. O teste de assinatura usa a árvore local do KMP quando disponível."""
import json
import os
from pathlib import Path
import shutil
import socket
import struct
import subprocess
import sys
import tempfile
import unittest
from urllib.parse import urlencode
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import laboratorio
from servidor_lab import Tracker

KMP = Path(os.getenv("PORTBENCH_KMP", ROOT.parent / "KMP")).resolve()


class Laboratorio(unittest.TestCase):
    def test_tracker(self):
        chave = bytes(range(20))
        tracker = Tracker([chave])
        consulta = urlencode(dict(info_hash=chave, port=6881))
        ip = laboratorio.transito.LAB
        compacto = socket.inet_aton(ip) + struct.pack("!H", 6881)
        self.assertNotIn(compacto, tracker.anuncio(ip, consulta))
        self.assertIn(compacto, tracker.anuncio("192.0.2.1", consulta + "&ip=127.0.0.1"))
        self.assertNotIn(compacto, tracker.anuncio("192.0.2.1", consulta, True))
        tracker.anuncio(ip, consulta + "&event=stopped")
        self.assertNotIn(compacto, tracker.anuncio("192.0.2.1", consulta))
        with self.assertRaises(KeyError):
            tracker.anuncio(ip, "info_hash=desconhecido&port=6881")

    @unittest.skipUnless((KMP / "tools/catalog-release.py").is_file() and shutil.which("openssl"),
                         "requer KMP e OpenSSL")
    def test_confianca(self):
        with tempfile.TemporaryDirectory() as tmp:
            pasta = Path(tmp)
            item = laboratorio.criar(KMP, pasta)
            laboratorio.montar_cliente(KMP, pasta)
            self.assertFalse((pasta / "assinatura.pem").exists())
            cliente = pasta / "port/KMP-Lab"
            self.assertEqual((cliente / "catalog-root.pub").read_bytes(), (KMP / "KMP/catalog-root.pub").read_bytes())
            launcher = pasta / "port/KMP Laboratorio.sh"
            subprocess.run(["bash", "-n", launcher], check=True)
            self.assertNotIn("CLIENT_UPDATER", launcher.read_text())
            self.assertIn('KMP_CATALOG_PUBLIC_KEY="$GAMEDIR/lab/teste.pub"', launcher.read_text())
            self.assertIn('mkdir -p "$CONFDIR/lab"', launcher.read_text())
            with zipfile.ZipFile(cliente / "game.love") as z:
                self.assertIn("CATÁLOGO DE TESTE", z.read("main.lua").decode())
            if shutil.which("lua"):
                subprocess.run(["lua", "-e", 'local d = require("json").decode(io.read("*a")); '
                                'assert(require("catalog").validate(d)[1].id == "love-teste")'],
                               input=(pasta / "catalog-00000003.json").read_bytes(),
                               cwd=cliente / "game", check=True)
                interface = """
local banner = false
local g = setmetatable({}, {__index = function() return function() end end})
g.printf = function(texto)
    if texto:find("CATÁLOGO DE TESTE", 1, true) then banner = true end
end
love = {graphics=g, system={getOS=function() return "Linux" end}}
dofile("main.lua")
love.draw()
assert(banner)
"""
                subprocess.run(["lua", "-e", interface], cwd=cliente / "game", check=True,
                               env=dict(os.environ, KMP_PORTBENCH_LAB="1"))
            for chave, ok in [(cliente / "catalog-root.pub", False), (cliente / "lab/teste.pub", True)]:
                proc = subprocess.run([sys.executable, "-B", cliente / "catalog_sync.py", "discover",
                                       "--public-key", chave, "--sources", pasta / "fontes.txt",
                                       "--state", pasta / "estado", "--pending", pasta / "pendente"],
                                      capture_output=True)
                self.assertEqual(json.loads(proc.stdout)["ok"], ok)
            self.assertNotIn("ws=", item["magnet"])

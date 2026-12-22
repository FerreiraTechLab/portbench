"""Diagnóstico e modo legado sem rede, guest ou acesso privilegiado."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "lib"))
import diagnostico_rede as diag
import rede_vm


class Dependencias(unittest.TestCase):
    def test_completa(self):
        with patch.object(diag.shutil, "which", return_value="/bin/ip"), patch.object(
                diag.subprocess, "check_output", return_value="user\nstream\nhubport\n"):
            self.assertTrue(diag.diagnostico()["disponivel"])

    def test_sem_stream(self):
        with patch.object(diag.shutil, "which", return_value=None), patch.object(
                diag.subprocess, "check_output", return_value="user\nhubport\n"):
            self.assertEqual(diag.diagnostico()["faltas"], ["ip (iproute ou iproute2)", "QEMU -netdev stream"])

    def test_nat_sem_vr(self):
        with patch.object(rede_vm.redes.Cadastro, "ler", return_value={"versao": 1, "redes": []}), patch.object(
                rede_vm.roteador, "Gerente", side_effect=AssertionError("VR inesperado")):
            self.assertEqual(rede_vm.preparar(Path("/inexistente/muos"), "2222", True, []), "")


class Distribuicao(unittest.TestCase):
    def test_copia_usuario(self):
        import json
        import os
        import subprocess
        import tempfile

        raiz = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temp:
            destino = Path(temp) / "aplicativo"
            subprocess.run(["bash", "-euo", "pipefail", "-c",
                            'source lib/instalar.sh; app_copiar "$PWD" "$1"', "teste", destino],
                           cwd=raiz, check=True)
            for nome in ("lib/diagnostico_rede.py", "gui/redes_gui.py", "examples/rede/dupla.c"):
                self.assertTrue((destino / nome).is_file())
            env = dict(os.environ, PORTBENCH_DATA=temp, XDG_CONFIG_HOME=temp, XDG_DATA_HOME=temp)
            estado = json.loads(subprocess.check_output([destino / "portbench", "setup", "--estado"], env=env))
            self.assertEqual(estado["redes"]["disponivel"], not estado["redes"]["faltas"])
            dados = json.loads(subprocess.check_output([destino / "portbench", "json", "--redes"], env=env))
            self.assertEqual(dados["redes"], [])

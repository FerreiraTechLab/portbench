"""Integração de boot sem discos, nem janela ou firmware real."""
import json
import os
from pathlib import Path
import pty
import select
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "lib"))
import rede_vm as vm
import redes


class Boot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, XDG_CONFIG_HOME=tmp.name, XDG_RUNTIME_DIR=tmp.name))
        self.pasta = self.base / "muos"
        self.pasta.mkdir()
        (self.pasta / "vm.conf").write_text("PROFILE=muos\n")
        self.c = redes.Cadastro()
        self.registro = dict(name="muos", lib=str(self.base), running=False, disk=True,
                             ssh_port="2222", id="muos")

    def vincular(self):
        self.c.criar("casa")
        return self.c.vincular("casa", "muos", lambda: {"vms": [self.registro]})

    def preparar(self, ssh=True):
        return vm.preparar(self.pasta, "2222", ssh, [self.base])

    def test_nat(self):
        self.assertEqual(self.preparar(), "")
        self.assertFalse(vm.ssh_ativo(self.pasta, "2222", ["-netdev", "user,id=n0"]))
        self.assertTrue(vm.ssh_ativo(self.pasta, "2222",
                                     ["-netdev", "user,hostfwd=tcp:127.0.0.1:2222-:22,id=n0"]))
        self.vincular()
        self.c.vincular(None, "muos", lambda: {"vms": [self.registro]})
        self.assertEqual(self.preparar(), "")

    def test_erro_nao_ativa_nat(self):
        self.vincular()
        with patch.object(vm.roteador.Gerente, "comando", side_effect=redes.ErroRede("erro", "VR falhou")):
            with self.assertRaisesRegex(redes.ErroRede, "VR falhou"):
                self.preparar()
        self.c.arquivo.write_text("{")
        with self.assertRaises(redes.ErroRede):
            self.preparar()

    def test_marcador_perdido(self):
        self.vincular()
        (self.pasta / "rede.id").unlink()
        with self.assertRaisesRegex(redes.ErroRede, "identidade"):
            self.preparar()

    def test_falha_boot_agente(self):
        # A VM fictícia tem metadados válidos e cadastro de redes inválido.
        # Um QEMU de teste registra se houve tentativa de boot com o NAT antigo.
        self.vincular()
        self.c.arquivo.write_text("{")
        (self.base / "comum").mkdir()
        (self.base / "comum/Image-virt").touch()
        (self.pasta / "disco.qcow2").touch()
        for nome, cmd in (("qemu-img", "echo '{}'"), ("qemu-system-aarch64", 'touch "$PORTBENCH_DATA/tentou"')):
            f = self.base / nome
            f.write_text("#!/bin/bash\nset -euo pipefail\n" + cmd + "\n")
            f.chmod(0o700)
        env = dict(os.environ, PORTBENCH_DATA=str(self.base), XDG_CACHE_HOME=str(self.base),
                   PATH=f"{self.base}:{os.environ['PATH']}")
        proc = subprocess.run([ROOT / "portbench", "agente", "ligar", "muos"], env=env,
                              capture_output=True, text=True, timeout=15)
        resposta = json.loads(proc.stdout)
        self.assertFalse(resposta["ok"])
        self.assertIn("redes.json", resposta["erro"])
        self.assertFalse((self.base / "tentou").exists())

    def test_trava_de_boot(self):
        self.vincular()
        with redes.travar_vm(self.registro):
            with self.assertRaisesRegex(redes.ErroRede, "VM em uso"):
                self.c.vincular(None, "muos", lambda: {"vms": [self.registro]})
        self.assertEqual(len(self.c.ler()["redes"][0]["vinculos"]), 1)

    def test_sem_ssh(self):
        v = self.vincular()
        with patch.object(vm.roteador.Gerente, "comando", return_value={"socket": "/tmp/teste"}) as pedido:
            plano = self.preparar(False)
            self.assertTrue(plano.startswith(v["mac"] + "\tstream,id=n0,"))
            pedido.assert_called_once_with("iniciar", v["id"], False)
        for porta in (None, 2222, 3333):
            estado = {"clientes": [dict(id=v["id"], ssh_porta=porta)]}
            with patch.object(vm.roteador.Gerente, "comando", return_value=estado):
                self.assertEqual(vm.ssh_ativo(self.pasta, "2222", ["-netdev", plano.split("\t")[1]]),
                                 porta == 2222)

    def test_console_sem_janela(self):
        # A ponta externa representa o VTE. O filho escreve mais que o buffer
        # do terminal depois que a janela fecha e só então confirma sua saída.
        marca = self.base / "fim"
        codigo = ("import sys,time,pathlib; print('pronto',flush=True); time.sleep(.3); "
                  "print('x'*500000); pathlib.Path(sys.argv[1]).touch()")
        externo, interno = pty.openpty()
        with subprocess.Popen([sys.executable, "-I", ROOT / "lib/console_vm.py", sys.executable,
                               "-c", codigo, marca], stdin=interno, stdout=interno, stderr=interno) as proc:
            os.close(interno)
            try:
                self.assertTrue(select.select([externo], [], [], 4)[0])
                self.assertIn(b"pronto", os.read(externo, 4096))
            finally:
                os.close(externo)
            self.assertEqual(proc.wait(timeout=5), 0)
            self.assertTrue(marca.exists())


if __name__ == "__main__":
    unittest.main()

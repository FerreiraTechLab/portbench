#!/usr/bin/env python3
"""tests/test_setup.py — o setup por família de pacotes (lib/setup.sh): dnf, apt e pacman.

Sem root e sem rede: os-release falsos para as distros e derivadas, e rpm, dpkg-query, pacman, sudo e pkexec falsos
no PATH. A instalação de verdade é conferida em contêineres (docs/plano-distros.md, Épico 2).
Rodar: python3 tests/test_setup.py
"""
import os
import shlex
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SETUP = os.path.join(ROOT, "lib", "setup.sh")

# (ID, ID_LIKE, família esperada); "" = sem família
DISTROS = [
    ("fedora", "", "dnf"),
    ("nobara", "rhel centos fedora", "dnf"),
    ("ultramarine", "fedora", "dnf"),
    ("rhel", "fedora", ""),
    ("almalinux", "rhel centos fedora", ""),
    ("debian", "", "apt"),
    ("ubuntu", "debian", "apt"),
    ("linuxmint", "ubuntu debian", "apt"),
    ("pop", "ubuntu debian", "apt"),
    ("zorin", "ubuntu", "apt"),
    ("arch", "", "pacman"),
    ("manjaro", "arch", "pacman"),
    ("endeavouros", "arch", "pacman"),
    ("cachyos", "arch", "pacman"),
    ("steamos", "arch", ""),
    ("opensuse-tumbleweed", "opensuse suse", ""),
    ("nixos", "", ""),
]


class Setup(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = self.tmp.name
        self.bin = os.path.join(self.dir, "bin")
        os.mkdir(self.bin)
        self.log = os.path.join(self.dir, "chamadas")

    def tearDown(self):
        self.tmp.cleanup()

    def fake(self, name, body):
        path = os.path.join(self.bin, name)
        with open(path, "w") as f:
            f.write("#!/bin/bash\n" + body + "\n")
        os.chmod(path, 0o755)

    def bash(self, script, env=None):
        full = f"set -euo pipefail\ndie() {{ echo \"ERRO: $*\" >&2; exit 1; }}\npb_stage() {{ :; }}\npb_admin() {{ :; }}\n" \
               f". {shlex.quote(SETUP)}\n{script}"
        environ = dict(os.environ, PATH=self.bin + ":" + os.environ["PATH"], CHAMADAS=self.log, **(env or {}))
        return subprocess.run(["bash", "-c", full], capture_output=True, text=True, env=environ)

    def lista(self, funcao, *args):
        r = self.bash(f"{funcao} {' '.join(args)}")
        self.assertEqual(r.returncode, 0, r.stderr)
        return r.stdout.split("\n")[:-1]

    def test_familias_e_derivadas(self):
        for distro, like, esperada in DISTROS:
            with self.subTest(distro=distro):
                arquivo = os.path.join(self.dir, "os-release-" + distro)
                with open(arquivo, "w") as f:
                    f.write(f'NAME="{distro}"\nID={distro}\n' + (f'ID_LIKE="{like}"\n' if like else ""))
                r = self.bash(f"setup_familia {shlex.quote(arquivo)}")
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(r.stdout.strip(), esperada)

    def test_os_release_ausente(self):
        r = self.bash(f"setup_familia {shlex.quote(os.path.join(self.dir, 'nao-existe'))}")
        self.assertEqual((r.returncode, r.stdout), (0, ""))

    def test_listas(self):
        for familia in ("dnf", "apt", "pacman"):
            with self.subTest(familia=familia):
                base = self.lista("setup_pacotes_" + familia)
                build = self.lista("setup_pacotes_build", familia)
                self.assertTrue(base and build)
                self.assertEqual(len(base + build), len(set(base + build)), "pacote repetido")
                # a libmks só existe no Fedora; nas outras a interface usa a janela do QEMU (Épico 3)
                self.assertEqual("libmks" in base, familia == "dnf")
        self.assertEqual(self.lista("setup_pacotes_dnf"), self.lista("setup_pacotes_fedora"))
        self.assertIn("qemu-system-modules-opengl", self.lista("setup_pacotes_apt"))  # tela por D-Bus
        self.assertIn("qemu-ui-dbus", self.lista("setup_pacotes_pacman"))
        self.assertIn("qemu-user-binfmt", self.lista("setup_pacotes_build", "apt"))
        self.assertNotIn("qemu-user-static", self.lista("setup_pacotes_build", "apt"))
        self.assertEqual(self.lista("setup_pacotes_build", "outra"), [])

    def test_faltando_rpm(self):
        self.fake("rpm", '[ "${!#}" = instalado ]')
        self.assertEqual(self.lista("setup_faltando", "dnf", "instalado", "ausente"), ["ausente"])

    def test_faltando_dpkg(self):
        # "rc" = removido com a configuração: dpkg-query -W o encontra, mas não está instalado
        self.fake("dpkg-query", 'case ${!#} in instalado) printf "ii ";; multi) printf "ii ii ";; '
                                'removido) printf "rc ";; *) exit 1;; esac')
        self.assertEqual(self.lista("setup_faltando", "apt", "instalado", "multi", "removido", "ausente"),
                         ["removido", "ausente"])

    def test_faltando_pacman(self):
        self.fake("pacman", '[ "$1" = -T ] || exit 2\nshift; [ "$1" = -- ] && shift\nr=0\n'
                            'for p; do [ "$p" = instalado ] || { echo "$p"; r=127; }; done\nexit $r')
        self.assertEqual(self.lista("setup_faltando", "pacman", "instalado", "ausente"), ["ausente"])
        self.assertEqual(self.lista("setup_faltando", "pacman"), [])

    def instalar(self, familia, gui=False, falha=False):
        registra = 'printf "%s\\n" "$0" "$@" > "$CHAMADAS"' + ("\nexit 1" if falha else "")
        self.fake("sudo", registra)
        self.fake("pkexec", registra)
        for gerenciador in ("dnf", "pacman"):
            self.fake(gerenciador, "exit 0")
        return self.bash(f"setup_instalar {familia} pacote-a pacote-b", {"PORTBENCH_GUI_AUTH": "1" if gui else ""})

    def chamada(self):
        with open(self.log) as f:
            return f.read().split("\n")[:-1]

    def test_instalar_dnf(self):
        r = self.instalar("dnf")
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = self.chamada()
        self.assertEqual(os.path.basename(argv[0]), "sudo")
        self.assertEqual(argv[1:], [os.path.join(self.bin, "dnf"), "install", "-y", "pacote-a", "pacote-b"])

    def test_instalar_apt_pelo_assistente(self):
        r = self.instalar("apt", gui=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = self.chamada()
        self.assertEqual(os.path.basename(argv[0]), "pkexec")
        self.assertIn("DEBIAN_FRONTEND=noninteractive", argv)
        script = argv[argv.index("-c") + 1]
        self.assertIn("apt-get update", script)
        self.assertIn("apt-get install -y", script)
        self.assertEqual(argv[-2:], ["pacote-a", "pacote-b"])

    def test_instalar_pacman_sem_atualizacao_parcial(self):
        r = self.instalar("pacman")
        self.assertEqual(r.returncode, 0, r.stderr)
        argv = self.chamada()
        self.assertIn("-S", argv)
        self.assertIn("--needed", argv)
        # -Sy sem -u deixaria o Arch numa atualização parcial
        self.assertFalse(any(a.startswith("-S") and "y" in a for a in argv), argv)

    def test_falha_do_pacman_sugere_atualizar(self):
        r = self.instalar("pacman", falha=True)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("pacman -Syu", r.stderr)

    def test_gerenciador_ausente(self):
        vazio = os.path.join(self.dir, "vazio")
        os.mkdir(vazio)
        r = self.bash("PATH=" + shlex.quote(vazio) + "; setup_gerenciador_ok pacman || echo nao")
        self.assertEqual(r.stdout.strip(), "nao")
        self.fake("pacman", "exit 0")
        r = self.bash("setup_gerenciador_ok pacman && echo sim")
        self.assertEqual(r.stdout.strip(), "sim")


if __name__ == "__main__":
    unittest.main()

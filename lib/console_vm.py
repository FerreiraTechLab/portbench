"""Mantém o console serial da VM vivo mesmo depois que o VTE fecha."""
import errno
import os
import pty
import select
import signal
import sys
import tty


def escrever(fd, dados):
    while dados:
        dados = dados[os.write(fd, dados):]


def main(argv):
    # A sessão do portbench tem seu próprio terminal. Ao perder o terminal
    # externo, continuar drenando a serial para que o QEMU não bloqueie.
    signal.signal(signal.SIGHUP, signal.SIG_IGN)
    pid, serial = pty.fork()
    if pid == 0:
        signal.signal(signal.SIGHUP, signal.SIG_DFL)
        os.execv(argv[0], argv)
    tty.setraw(0)
    ligado = True
    try:
        while True:
            prontos = select.select([serial, 0] if ligado else [serial], [], [])[0]
            if serial in prontos:
                try:
                    dados = os.read(serial, 65536)
                except OSError as erro:
                    if erro.errno != errno.EIO:
                        raise
                    break
                if not dados:
                    break
                if ligado:
                    try:
                        escrever(1, dados)
                    except OSError:
                        ligado = False
            if ligado and 0 in prontos:
                try:
                    dados = os.read(0, 4096)
                    if dados:
                        escrever(serial, dados)
                    else:
                        ligado = False
                except OSError:
                    ligado = False
    finally:
        os.close(serial)
    codigo = os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1])
    return codigo if codigo >= 0 else 128 - codigo


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

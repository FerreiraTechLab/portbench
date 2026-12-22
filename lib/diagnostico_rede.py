"""Verifica recursos locais sem iniciar guests nem consultar a rede física."""
import shutil
import subprocess


def diagnostico():
    faltas = []
    if not shutil.which("ip"):
        faltas.append("ip (iproute ou iproute2)")
    try:
        ajuda = subprocess.check_output(["qemu-system-aarch64", "-M", "none", "-netdev", "help"],
                                        stderr=subprocess.STDOUT, text=True, timeout=5)
    except (OSError, subprocess.SubprocessError):
        faltas.append("qemu-system-aarch64 com suporte a -netdev")
    else:
        for recurso in ("user", "stream", "hubport"):
            if recurso not in ajuda.split():
                faltas.append("QEMU -netdev " + recurso)
    texto = ("Recursos disponíveis para LAN compartilhada." if not faltas else
             "LAN compartilhada indisponível. Confira " + ", ".join(faltas) + ".")
    return dict(disponivel=not faltas, faltas=faltas, resumo=texto)


if __name__ == "__main__":
    print(diagnostico()["resumo"])

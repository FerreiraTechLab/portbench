"""T08.1 em duas cópias descartáveis. Testa SSH, saída e isolamento da LAN."""
import sys

from ensaio_m1 import VMS, iniciar, main, rede, saida, ssh


def verificar(pasta, modos):
    rede("criar", "casa")
    rede("clonar", "casa", "visita", "--subrede", "192.168.61.0/24")
    rede("editar", "visita", "--isolamento", "on", "--dhcp", "192.168.61.100", "192.168.61.110")
    for vm in VMS:
        rede("conectar", "visita", vm)
    rede("editar", "visita", "--reserva", VMS[0], "192.168.61.109")
    for vm in VMS:
        iniciar(vm)
    r = rede("estado", "visita")
    ips = {v["vm"]: v["ipv4"] for v in r["clientes"]}
    if ips != {VMS[0]: "192.168.61.109", VMS[1]: "192.168.61.101"}:
        raise RuntimeError("DHCP divergente")
    rede("editar", "visita", "--isolamento", "off", falha="rede_em_uso")
    for vm, par in (VMS, VMS[::-1]):
        saida(vm, True)
        resultado = ssh(vm, f"ping -c 1 -W 3 {ips[par]} >/dev/null; echo $?")
        if resultado != "1":
            raise RuntimeError(f"{vm}: resultado inesperado no ping entre visitantes: {resultado}")
        print(vm, "sem resposta do outro console", flush=True)
    rede("internet", "visita", "off")
    for vm in VMS:
        ssh(vm, "true")
    print("SSH preservado durante o corte", flush=True)


if __name__ == "__main__":
    main(sys.argv[1:], None, verificar)

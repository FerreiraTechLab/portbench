"""T08.2. RTT local e disponibilidade externa com duas cópias descartáveis."""
import re
import statistics
import sys

from ensaio_m1 import VMS, iniciar, main, rede, ssh


def verificar(pasta, modos):
    rede("criar", "teste")
    for vm in VMS:
        rede("conectar", "teste", vm)
    for vm in VMS:
        iniciar(vm)
    a, b = VMS
    ip = next(v["ipv4"] for v in rede("estado", "teste")["clientes"] if v["vm"] == b)
    if not ip:
        raise RuntimeError("DHCP incompleto")

    def enlace(alvo, sentido, *args):
        return rede("enlace", "teste", alvo, sentido, *args)["enlace"]

    def medir(etapa):
        texto = ssh(a, f"LC_ALL=C ping -n -i 0.3 -c 6 -W 2 {ip}")
        rtts = [float(x) for x in re.findall(r"time[=<]([0-9.]+)", texto)]
        if len(rtts) < 5:
            raise RuntimeError("Poucas respostas ao ping")
        mediana = statistics.median(rtts)
        print(etapa, "RTT mediano", round(mediana, 2), "ms", flush=True)
        return mediana

    def externo(vm, esperado):
        rc = ssh(vm, "curl -4 -s -o /dev/null --max-time 6 https://1.1.1.1/; echo $?")
        print(vm, "HTTPS via SSH, curl", rc, flush=True)
        if rc != esperado:
            raise RuntimeError("Resultado HTTPS inesperado")

    base = medir("Base")
    externo(a, "0")
    enlace(a, "envio", "--latencia", "90", "--jitter", "5")
    enlace(b, "recepcao", "--latencia", "40")
    if not 110 <= medir("Envio + recepção") - base <= 170:
        raise RuntimeError("Atraso local fora da tolerância")
    enlace(a, "envio", "--perda", "100")
    externo(a, "28")
    externo(b, "0")
    enlace(a, "envio", "limpar")
    enlace(b, "recepcao", "limpar")
    enlace("wan", "recepcao", "--perda", "100")
    externo(a, "28")
    if medir("WAN com perda total") > base + 30:
        raise RuntimeError("A WAN afetou a LAN")
    enlace("wan", "recepcao", "limpar")
    externo(a, "0")
    if medir("Restaurado") > base + 30:
        raise RuntimeError("Efeito residual")

    def baixar(etapa):
        # 2 MB de um servidor de teste de velocidade; o curl informa a média em bytes/s.
        url = "https://speed.cloudflare.com/__down?bytes=2000000"
        taxa = float(ssh(a, f"curl -4 -s -o /dev/null --max-time 40 -w '%{{speed_download}}' '{url}'") or 0)
        print(etapa, "download", round(taxa * 8 / 1000), "kbit/s", flush=True)
        return taxa * 8 / 1000

    livre = baixar("Sem limite")
    enlace("wan", "recepcao", "--banda", "2000")
    limitado = baixar("WAN 2000 kbit/s")
    enlace("wan", "recepcao", "limpar")
    if livre < 4000 or not 1200 <= limitado <= 2200:
        raise RuntimeError("Limite de banda fora da tolerância")


if __name__ == "__main__":
    main(sys.argv[1:], None, verificar)

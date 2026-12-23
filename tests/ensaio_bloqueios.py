"""T08.5 em duas cópias descartáveis: cada bloqueio derruba só o que promete e sai sem reiniciar a rede.

uso: python3 tests/ensaio_bloqueios.py <vm1> <vm2>

Para cada bloqueio, confere na primeira VM o HTTPS por IP, por nome e ao GitHub (o "catálogo"), o UDP
direto para fora (sonda_udp.c) e, na LAN, a descoberta UDP e a troca TCP entre as duas (dupla.c).
O SSH administrativo é usado o tempo todo, então ele também fica provado em cada etapa.
"""
import base64
import subprocess
import sys
import time

from ensaio_m1 import VMS, ROOT, agente, dupla, iniciar, main, rede, ssh

CURL = "curl -4 -s -o /dev/null --max-time 8 {}; echo $?"
# 0 passou; 6 nome não resolvido; 28 tempo esgotado (resolução ou conexão); 7, 35, 56 recusa ou RST.
CORTADO = {"6", "7", "28", "35", "56"}


def compilar(pasta, fonte, nome):
    exe = pasta / nome
    subprocess.run(["aarch64-linux-gnu-gcc", "-Os", "-static", "-nostdlib", "-s",
                    "-Wl,-z,max-page-size=4096", fonte, "-o", exe], check=True)
    return base64.b64encode(exe.read_bytes()).decode()


def medir(vm):
    r = {}
    for nome, url in (("ip", "https://1.1.1.1/"), ("nome", "https://example.org/"),
                      ("github", "https://github.com/"), ("api", "https://api.github.com/")):
        inicio = time.monotonic()
        r[nome] = ssh(vm, CURL.format(url))
        r[nome + "_s"] = round(time.monotonic() - inicio, 1)
    r["udp"] = "0" if ssh(vm, "/tmp/sonda_udp; echo $?").endswith("0") else "1"
    return r


def conferir(etapa, vm, esperado):
    r = medir(vm)
    print(etapa, " ".join(f"{k}={v}" for k, v in r.items()), flush=True)
    for chave, quer in esperado.items():
        valor = r[chave]
        cortado = valor != "0" if chave == "udp" else valor in CORTADO
        if (quer == "corta" and not cortado) or (quer == "passa" and valor != "0"):
            raise RuntimeError(f"{etapa}: {chave}={valor}, esperado {quer}")
    return r


def verificar(pasta, modos):
    dados = {"dupla": compilar(pasta, ROOT / "examples/rede/dupla.c", "dupla"),
             "sonda_udp": compilar(pasta, ROOT / "tests/sonda_udp.c", "sonda_udp")}
    rede("criar", "bloqueios")
    for vm in VMS:
        rede("conectar", "bloqueios", vm)
    for vm in VMS:
        iniciar(vm)
        for nome, b64 in dados.items():
            ssh(vm, f"echo {b64} | base64 -d >/tmp/{nome} && chmod 700 /tmp/{nome}")
    a = VMS[0]
    tudo = dict(ip="passa", nome="passa", github="passa", api="passa", udp="passa")

    def bloqueio(*args):
        d = rede("bloqueio", "bloqueios", *args)
        print("bloqueio", *args, "→", d["bloqueios"], flush=True)

    conferir("base", a, tudo)
    dupla(*VMS)

    bloqueio("dns", "on")
    conferir("só DNS", a, {**tudo, "nome": "corta", "github": "corta", "api": "corta", "udp": "corta"})
    dupla(*VMS)
    bloqueio("dns", "off")
    conferir("DNS restaurado", a, tudo)

    bloqueio("udp", "on")
    # O caso do aceite: sem UDP, o HTTPS ao catálogo continua (o DNS da LAN segue respondendo).
    conferir("só UDP", a, {**tudo, "udp": "corta"})
    dupla(*VMS)  # a descoberta UDP entre consoles é LAN e não muda
    bloqueio("udp", "off")
    conferir("UDP restaurado", a, tudo)

    bloqueio("https", "github.com", "on")
    r = conferir("só HTTPS do GitHub", a, {**tudo, "github": "corta", "api": "corta"})
    if r["github_s"] > 5:
        raise RuntimeError("o bloqueio por SNI deveria falhar na hora (RST), não por tempo")
    bloqueio("https", "github.com", "off")
    conferir("GitHub restaurado", a, tudo)

    bloqueio("entrada", "on")
    conferir("só entrada", a, tudo)  # nada de fora entra; o SSH administrativo e a saída seguem
    dupla(*VMS)

    bloqueio("dns", "on")
    bloqueio("udp", "on")
    bloqueio("limpar")
    estado = rede("estado", "bloqueios")
    if estado["bloqueios"] != dict(dns=False, udp=False, entrada=False, https=[]) or estado["estado"] != "ativa":
        raise RuntimeError("limpar deveria zerar os bloqueios com a rede ativa")
    conferir("limpo", a, tudo)
    for vm in VMS:
        agente("desligar", vm)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__.split("\n\n")[1])
    main(sys.argv[1:], None, verificar)

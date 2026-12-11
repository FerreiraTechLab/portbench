#!/usr/bin/env python3
"""dist/validar-vm.py <vm>... — valida uma VM pronta para uma release (Épico 6 do plano de distribuição), pelo agente:
liga, espera o SSH, confere o gráfico, instala o love-teste, abre, confere, fecha e desliga.

Não pede sudo. Antes: "portbench baixar" dos componentes da release e "portbench provision <vm>". O resultado diz com
quais versões a VM rodou (o kernel e os overlays aplicados ao disco) e termina com código 1 se algo falhou. Uma VM que
já estava ligada fica ligada. Use --foto <pasta> para guardar a captura do port aberto."""
import json
import os
import subprocess
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PB = os.path.join(ROOT, "portbench")


def agente(*args, timeout=400):
    p = subprocess.run([PB, "agente", *args], capture_output=True, text=True, timeout=timeout)
    try:
        return json.loads(p.stdout)
    except ValueError:
        return {"ok": False, "erro": (p.stderr or p.stdout).strip()[-300:]}


class Passos:
    def __init__(self, vm):
        self.vm, self.bad = vm, 0

    def __call__(self, what, ok, detail=""):
        self.bad += not ok
        print(f"  {'ok   ' if ok else 'FALHA'} {what}" + (f": {detail}" if detail else ""), flush=True)
        return ok


def versions(vm):
    st = json.loads(subprocess.run([PB, "json"], capture_output=True, text=True).stdout)
    v = next(x for x in st["vms"] if x["id"] == vm)
    comum = next(x["comum"] for x in st["libs"] if x["path"] == v["lib"])
    try:
        kernel = open(os.path.join(comum, "Image-virt.id")).read().strip()
    except OSError:
        kernel = "sem registro"
    over = ", ".join(f"{o['name']} {o['applied'] or 'sem registro'}" for o in v["overlays"])
    return f"kernel {kernel}; no disco: {over}", v["overlay_pending"]


def port_dirs(profile):
    """As pastas onde um port deste perfil pode gravar o log.txt."""
    conf = os.path.join(ROOT, "profiles", profile, "profile.conf")
    out = subprocess.run(["bash", "-c", 'PORTS_DIR=""; PORTS_DATA_DIR=""; . "$1"; echo "$PORTS_DIR"; echo "$PORTS_DATA_DIR"',
                          "_", conf], capture_output=True, text=True).stdout.split()
    return list(dict.fromkeys(out))


def install(vm, profile):
    """Instala o port de exemplo. O install.sh dele o põe também no autorun do portbench; aqui isso não fica: o autorun
    volta a ser o que era (o de quem usa a VM, ou nenhum)."""
    auto = subprocess.run(["bash", "-c", 'AUTORUN=""; . "$1"; echo "$AUTORUN"', "_",
                           os.path.join(ROOT, "profiles", profile, "profile.conf")], capture_output=True, text=True).stdout.strip()
    # o install.sh grava em /roms/portbench-autorun.sh fora do muOS, qualquer que seja o AUTORUN do perfil
    files = " ".join(dict.fromkeys(x for x in (auto, "/roms/portbench-autorun.sh") if x))
    keep = f'for A in {files}; do [ -e "$A.antes" ] || [ ! -e "$A" ] || mv "$A" "$A.antes"; done; '
    back = f' ; c=$?; for A in {files}; do rm -f "$A"; [ ! -e "$A.antes" ] || mv "$A.antes" "$A"; done; exit $c'
    # alguns CFWs reiniciam o SSH durante o boot (o ROCKNIX, uns 40 s depois de ligar): conexão que cai, tenta de novo
    for n in range(4):
        tar = subprocess.Popen(["tar", "-C", os.path.join(ROOT, "examples"), "-cf", "-", "love-teste"], stdout=subprocess.PIPE)
        p = subprocess.run([PB, "ssh", vm, keep + "tar -xf - -C /tmp && sh /tmp/love-teste/install.sh" + back],
                           stdin=tar.stdout, capture_output=True, text=True, errors="replace")
        if p.returncode != 255:          # 255: o ssh caiu; outro código é do comando
            break
        time.sleep(8)
    out = [x for x in (p.stdout + p.stderr).strip().splitlines() if "known hosts" not in x]
    return p.returncode == 0, out[-1] if out else ""


def validar(vm, foto):
    st = agente("estado", vm)
    step = Passos(vm)
    print(f"== {vm}")
    if not step("a VM existe", st.get("ok", False), st.get("cfw") or st.get("erro", "")):
        return step.bad
    vm = st["vm"]
    ver, pend = versions(vm)
    print(f"        {ver}")
    if pend:
        print(f"        AVISO: overlay baixado e ainda não aplicado ({', '.join(pend)}): rode portbench provision {vm}")
    was_on = st["ligada"]
    t0 = time.time()
    if not was_on:
        r = agente("ligar", vm)
        if not step("liga", r.get("ok", False), r.get("erro", "")):
            return step.bad
    try:
        up = False
        while time.time() - t0 < 180 and not up:
            up = agente("ssh", vm, "true").get("ok", False)
            up or time.sleep(3)
        if not step("boot e SSH", up, f"{time.time() - t0:.0f} s"):
            return step.bad
        r = agente("ssh", vm, "uname -rm")
        step("kernel da VM", "aarch64" in r.get("saida", ""), r.get("saida", "").strip())
        if "love-teste" in agente("ports", vm).get("ports", []):
            step("love-teste já instalado", True)
        else:
            step("instala o love-teste", *install(vm, st["perfil"]))
        dirs = port_dirs(st["perfil"])
        agente("ssh", vm, "rm -f " + " ".join(f"{d}/love-teste/log.txt" for d in dirs))   # nada de log de outra vez
        # o frontend ainda pode estar subindo logo depois do boot
        for n in range(3):
            r = agente("abrir", vm, "love-teste", "--espera", "40")
            if r.get("estado") == "rodando":
                break
            time.sleep(15)
        opened = step("abre o love-teste", r.get("estado") == "rodando", r.get("erro") or f"{r.get('segundos')} s")
        # o frontend diz "rodando" já no começo do script; com a CPU emulada, o PortMaster ainda leva dezenas de segundos
        # até o jogo desenhar e gravar o log
        t1, log = time.time(), ""
        while opened and time.time() - t1 < 120 and "joystick" not in log:
            log = "\n".join(agente("log", vm, f"{d}/love-teste/log.txt").get("saida", "") for d in dirs)
            time.sleep(2)
        if opened:
            print(f"        o jogo apareceu {time.time() - t1:.0f} s depois")
        gl = next((x for x in log.splitlines() if "renderer" in x), "").replace("\t", " ")
        step("gráfico pela GPU (virgl)", "virgl" in log, gl or "sem a linha do renderer no log.txt")
        pad = next((x for x in log.splitlines() if "joystick" in x), "").replace("\t", " ")
        step("controle reconhecido", "gamepad=true" in log, pad or "sem a linha do joystick no log.txt")
        if opened:
            time.sleep(3)
            step("continua rodando", agente("rodando", vm).get("rodando") is True)
            if foto:
                os.makedirs(foto, exist_ok=True)
                png = os.path.join(foto, f"{vm.replace('/', '_')}.png")
                step("captura", agente("tela", vm, png).get("ok", False), png)
            r = agente("fechar", vm)
            step("fecha o port", r.get("estado") == "fechado", r.get("erro", ""))
    finally:
        if not was_on:
            r = agente("desligar", vm)
            step("desliga pelo próprio CFW", r.get("ok", False), r.get("erro", ""))
    return step.bad


def main(args):
    foto = None
    if "--foto" in args:
        i = args.index("--foto")
        foto = args[i + 1]
        del args[i:i + 2]
    if not args or args[0] in ("-h", "--help"):
        print(__doc__)
        return 2
    bad = {vm: validar(vm, foto) for vm in args}
    print("== resumo: " + "; ".join(f"{vm} {'ok' if not n else f'{n} falha(s)'}" for vm, n in bad.items()))
    return 1 if any(bad.values()) else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

#!/usr/bin/env python3
"""lib/tecla.py: aperta botões do controle virtual (ou teclas do PC) numa VM ligada, pelo QMP do QEMU.

uso: tecla.py <socket QMP> <keymap.conf> [--segurar MS] [--intervalo MS] <passo>...

Cada passo é um destes:
  a  b  x  y  start  select  hotkey  up  down  left  right  l1  r1  l2  r2  l3  r3 ...
        botão do controle, pelo nome. Vira a tecla do PC que o keymap.conf liga a ele (o studio-pad, dentro da VM,
        a transforma no botão). Os nomes seguem as ETIQUETAS do aparelho (a = botão A).
        Também valem os nomes do SDL do keymap.conf (dpup, leftshoulder, back, guide...) e os analógicos
        (lefty-, leftx+, righty-...).
  hotkey+start
        vários juntos (segura todos e solta todos).
  a@1000
        segura por 1000 ms (o padrão é --segurar, 150 ms).
  espera:2.5
        espera 2,5 s antes do próximo passo.
  pc:f1  pc:shift+esc
        tecla do PC crua, com o nome do QEMU (qcode: a-z, 0-9, esc, ret, backspace, tab, spc, up, f1, shift...).
Entre um passo e outro: --intervalo (padrão 300 ms).

Imprime cada passo como foi enviado. Sai com erro se um nome não existir (nada é enviado nesse caso).
"""
import json
import os
import socket
import sys
import time

# nomes do keymap.conf (teclas do PC) -> qcode do QEMU
KEY_QCODE = {"UP": "up", "DOWN": "down", "LEFT": "left", "RIGHT": "right", "ENTER": "ret", "RETURN": "ret",
             "BACKSPACE": "backspace", "ESC": "esc", "SPACE": "spc", "TAB": "tab", "LSHIFT": "shift",
             "RSHIFT": "shift_r", "LCTRL": "ctrl", "RCTRL": "ctrl_r", "LALT": "alt", "RALT": "alt_r"}
# apelidos -> nome do SDL usado no keymap.conf
ALIASES = {"up": "dpup", "down": "dpdown", "left": "dpleft", "right": "dpright",
           "cima": "dpup", "baixo": "dpdown", "esquerda": "dpleft", "direita": "dpright",
           "select": "back", "hotkey": "guide", "menu": "guide",
           "l1": "leftshoulder", "r1": "rightshoulder", "l2": "lefttrigger", "r2": "righttrigger",
           "l3": "leftstick", "r3": "rightstick"}


def load_keymap(path):
    """nome do botão -> qcode, a partir do keymap.conf (TECLA botão)."""
    out = {}
    with open(path) as f:
        for line in f:
            parts = line.split("#")[0].split()
            if len(parts) < 2:
                continue
            key, pad = parts[0].upper(), parts[1].lower()
            q = KEY_QCODE.get(key, key.lower())
            out.setdefault(pad, q)
    return out


def parse(steps, keymap, hold):
    """Lista de ("keys", [qcodes], ms, texto) ou ("wait", segundos, texto). Erro antes de enviar qualquer coisa."""
    plan = []
    for step in steps:
        if step.startswith("espera:"):
            plan.append(("wait", float(step.split(":", 1)[1].replace(",", ".")), step))
            continue
        ms = hold
        if "@" in step:
            step, t = step.rsplit("@", 1)
            ms = int(t)
        if step.startswith("pc:"):
            keys = step[3:].split("+")
        else:
            keys = []
            # "+" separa botões juntos, mas também termina o nome de um eixo (leftx+): "a+leftx+" = a, leftx+
            names = []
            for part in step.lower().split("+"):
                if part == "" and names and not names[-1].endswith(("+", "-")):
                    names[-1] += "+"
                elif part:
                    names.append(part)
            for name in names:
                pad = ALIASES.get(name, name)
                if pad not in keymap:
                    known = sorted(set(keymap) | set(ALIASES))
                    sys.exit(f"tecla: botão desconhecido: {name} (conhecidos: {' '.join(known)}; tecla crua: pc:<qcode>)")
                keys.append(keymap[pad])
        plan.append(("keys", keys, ms, step))
    return plan


def main():
    args = sys.argv[1:]
    if len(args) < 3:
        sys.exit(__doc__)
    sock_path, keymap_path, args = args[0], args[1], args[2:]
    hold, gap = 150, 300
    steps = []
    i = 0
    while i < len(args):
        if args[i] == "--segurar":
            hold = int(args[i + 1]); i += 2
        elif args[i] == "--intervalo":
            gap = int(args[i + 1]); i += 2
        else:
            steps.append(args[i]); i += 1
    if not steps:
        sys.exit("tecla: diga o que apertar (ex.: a, start, hotkey+start, espera:2)")
    plan = parse(steps, load_keymap(keymap_path), hold)

    s = socket.socket(socket.AF_UNIX)
    try:
        s.connect(sock_path)
    except OSError as e:
        sys.exit(f"tecla: não consegui falar com o QEMU ({sock_path}): {e}. A VM está ligada?")
    f = s.makefile("rw")

    def cmd(c):
        f.write(json.dumps(c) + "\n")
        f.flush()
        while True:
            line = f.readline()
            if not line:
                sys.exit("tecla: o QEMU fechou a conexão")
            r = json.loads(line)
            if "error" in r:
                sys.exit(f"tecla: o QEMU recusou: {r['error'].get('desc')}")
            if "return" in r:
                return r["return"]

    f.readline()                       # saudação do QMP
    cmd({"execute": "qmp_capabilities"})
    for n, item in enumerate(plan):
        if item[0] == "wait":
            print(f"   {item[2]}", flush=True)
            time.sleep(item[1])
            continue
        _k, keys, ms, text = item
        cmd({"execute": "send-key", "arguments": {
            "keys": [{"type": "qcode", "data": k} for k in keys], "hold-time": ms}})
        print(f"   {text} -> {'+'.join(keys)} ({ms} ms)", flush=True)
        # o send-key volta antes de soltar: espera soltar e mais o intervalo
        if n < len(plan) - 1:
            time.sleep((ms + gap) / 1000)
        else:
            time.sleep(ms / 1000 + 0.05)


if __name__ == "__main__":
    main()

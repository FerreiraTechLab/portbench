#!/usr/bin/env python3
"""lib/agente.py: portbench agente, a parte da CLI feita para agentes (Claude Code, Codex, Copilot, Gemini...).

uso: agente.py <raiz do repositório> <subcomando> [argumentos]   (normalmente via: portbench agente ...)

Regras, para um agente poder confiar sem ler o código:
  * toda resposta é UM objeto JSON na saída padrão; diagnósticos vão para a saída de erro;
  * "ok": true/false em toda resposta; com false, "erro" diz o motivo; código de saída 0 (ok), 1 (falhou), 2 (uso errado);
  * nunca espera resposta no terminal;
  * só expõe o que não destrói nada: sem sudo, sem apagar, sem forçar. Criar, atualizar, apagar e forçar continuam
    nos comandos normais do portbench, para um humano rodar (ver AGENTS.md).

Subcomandos:
  estado [vm]                      VMs: perfil, ligada?, tela por D-Bus?, porta SSH, onde está
  ligar <vm> [--sem-menu]          liga com a tela por D-Bus (a interface também a mostra) e espera o QEMU subir
  desligar <vm>                    desliga pelo próprio CFW (como no menu); nunca força
  tela <vm> [arquivo.png]          captura a tela agora
  espera-tela <vm> [arquivo.png] [--estavel S] [--max S]
                                   captura quando a imagem parar de mudar por S s (padrão 1), no máximo --max (15)
  tecla <vm> <passo>...            aperta botões (a b x y start select hotkey up l1 r2..., a+b, a@1000, espera:2)
  botoes <vm>                      nomes dos botões, a tecla do PC de cada um e os atalhos do CFW (sair do jogo...)
  ssh <vm> <comando>               roda um comando de shell na VM (root); devolve código e saída
  log <vm> <arquivo> [--linhas N]  as últimas N linhas (padrão 50) de um arquivo da VM
"""
import hashlib
import json
import os
import subprocess
import sys
import time

ROOT = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTBENCH = os.path.join(ROOT, "portbench")
CACHE = os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "portbench")
MAX_OUT = 64 * 1024


class Falha(Exception):
    pass


def responder(obj, code=0):
    print(json.dumps(obj, ensure_ascii=False))
    sys.exit(code)


def pb(*args, timeout=120, check=False):
    """Roda um comando do portbench; devolve (código, saída padrão, saída de erro)."""
    try:
        p = subprocess.run([PORTBENCH, *args], capture_output=True, text=True, timeout=timeout,
                           stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise Falha(f"portbench {args[0]} demorou mais de {timeout} s")
    if check and p.returncode != 0:
        raise Falha(last(p.stderr) or last(p.stdout) or f"portbench {args[0]} falhou ({p.returncode})")
    return p.returncode, p.stdout, p.stderr


def last(text):
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def state():
    _c, out, _e = pb("json", check=True)
    return json.loads(out)


def find_vm(name):
    st = state()
    for v in st["vms"]:
        if v["name"] == name:
            prof = next((p for p in st["profiles"] if p["id"] == v["profile"]), {})
            return v, prof
    raise Falha(f"não existe VM {name} (veja: portbench agente estado)")


def vm_info(v, prof):
    return {"vm": v["name"], "perfil": v["profile"], "cfw": prof.get("name", v["profile"]),
            "ligada": v["running"], "tela": bool(v["bus"]), "ssh_porta": int(v["ssh_port"]) if v.get("ssh_port") else None,
            "pasta": os.path.join(v["lib"], v["name"]), "disco": v["disk"],
            "portmaster": prof.get("portmaster", False)}


def need_on(v, screen=False):
    if not v["running"]:
        raise Falha(f"a VM {v['name']} está desligada (portbench agente ligar {v['name']})")
    if screen and not v["bus"]:
        raise Falha(f"a VM {v['name']} está ligada sem a tela por D-Bus (foi ligada com a janela do QEMU); "
                    f"desligue e ligue com: portbench agente ligar {v['name']}")


def capture(vm, path):
    path = os.path.abspath(path)
    c, out, err = pb("tela", vm, path, timeout=30)
    if c != 0:
        raise Falha(last(err) or last(out) or "a captura falhou")
    w = h = None
    tail = last(out)   # "<arquivo> (640x480)"
    if tail.endswith(")") and "(" in tail:
        try:
            w, h = (int(x) for x in tail.rsplit("(", 1)[1].rstrip(")").split("x"))
        except ValueError:
            pass
    return {"arquivo": path, "largura": w, "altura": h}


def png_pixels_hash(path):
    """Hash só dos dados de imagem do PNG (IDAT): dois PNGs da mesma tela dão o mesmo hash."""
    data = open(path, "rb").read()
    h, i = hashlib.sha1(), 8
    while i + 8 <= len(data):
        n = int.from_bytes(data[i:i + 4], "big")
        kind = data[i + 4:i + 8]
        if kind == b"IDAT":
            h.update(data[i + 8:i + 8 + n])
        i += 12 + n
    return h.hexdigest()


def default_png(vm, prefix="tela"):
    return os.path.join(os.getcwd(), f"{prefix}-{vm}-{time.strftime('%Y%m%d-%H%M%S')}.png")


def opt(args, name, default, conv=float):
    if name in args:
        i = args.index(name)
        try:
            val = conv(args[i + 1].replace(",", "."))
        except (IndexError, ValueError):
            raise Falha(f"{name} precisa de um número")
        del args[i:i + 2]
        return val
    return default


def main():
    args = sys.argv[2:]
    if not args or args[0] in ("-h", "--help", "ajuda", "help"):
        print(__doc__, file=sys.stderr)
        responder({"ok": False, "erro": "diga o subcomando (veja a ajuda na saída de erro)"}, 2)
    cmd, args = args[0], args[1:]

    if cmd == "estado":
        st = state()
        vms = []
        for v in st["vms"]:
            prof = next((p for p in st["profiles"] if p["id"] == v["profile"]), {})
            vms.append(vm_info(v, prof))
        if args:
            one = [x for x in vms if x["vm"] == args[0]]
            if not one:
                raise Falha(f"não existe VM {args[0]}")
            responder({"ok": True, **one[0]})
        responder({"ok": True, "vms": vms, "perfis": [p["id"] for p in st["profiles"]],
                   "kernel_atual": st.get("kernel_current_anywhere", True)})

    if not args:
        responder({"ok": False, "erro": f"uso: portbench agente {cmd} <vm> ..."}, 2)
    vm, args = args[0], args[1:]
    v, prof = find_vm(vm)

    if cmd == "ligar":
        if v["running"]:
            responder({"ok": True, "ja_estava": True, **vm_info(v, prof)})
        if not v["disk"]:
            raise Falha(f"a VM {vm} não tem disco (criação incompleta: um humano precisa rodar portbench provision {vm})")
        run = ["run", vm, "--display", "dbus"]
        if prof.get("native") and "--sem-menu" not in args:
            run += ["--frontend", "native"]
        os.makedirs(CACHE, exist_ok=True)
        logp = os.path.join(CACHE, f"agente-{vm}.log")
        with open(logp, "w") as logf:
            subprocess.Popen([PORTBENCH, *run], stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                             start_new_session=True)
        for _ in range(120):            # até 60 s para o QEMU e a tela por D-Bus aparecerem
            time.sleep(0.5)
            v2, _p = find_vm(vm)
            if v2["running"] and v2["bus"]:
                responder({"ok": True, "log": logp, **vm_info(v2, prof),
                           "aviso": "o CFW ainda está iniciando: use espera-tela para saber quando a tela assentou"})
        raise Falha(f"o QEMU não subiu em 60 s; veja {logp}")

    if cmd == "desligar":
        need_on(v)
        c, out, err = pb("stop", vm, timeout=180)
        if c != 0:
            raise Falha((last(err) or last(out)) + " (não forcei; se travou, um humano decide: portbench stop "
                        f"{vm} --forcar)")
        responder({"ok": True, "vm": vm, "mensagem": last(out)})

    if cmd == "tela":
        need_on(v, screen=True)
        responder({"ok": True, **capture(vm, args[0] if args else default_png(vm))})

    if cmd == "espera-tela":
        need_on(v, screen=True)
        stable = opt(args, "--estavel", 1.0)
        maxs = opt(args, "--max", 15.0)
        path = os.path.abspath(args[0] if args else default_png(vm))
        start = time.monotonic()
        prev, since, info = None, None, None
        while True:
            info = capture(vm, path)
            hsh = png_pixels_hash(path)
            now = time.monotonic()
            if hsh != prev:
                prev, since = hsh, now
            elif now - since >= stable:
                responder({"ok": True, "estavel": True, "segundos": round(now - start, 1), **info})
            if now - start >= maxs:
                responder({"ok": True, "estavel": False, "segundos": round(now - start, 1), **info,
                           "aviso": "a tela continuou mudando (animação, vídeo ou jogo rodando): esta é a última"})
            time.sleep(min(0.4, stable / 2))

    if cmd == "tecla":
        need_on(v)
        if not args:
            raise Falha("diga o que apertar (ex.: a, start, hotkey+start, a@1000, espera:2)")
        c, out, err = pb("tecla", vm, *args, timeout=600)
        if c != 0:
            raise Falha(last(err) or last(out))
        sent = [ln.strip() for ln in out.splitlines() if ln.strip()]
        responder({"ok": True, "vm": vm, "enviados": sent})

    if cmd == "botoes":
        keymap = []
        with open(os.path.join(ROOT, "guest", "keymap.conf")) as f:
            for line in f:
                parts = line.split("#")[0].split()
                if len(parts) >= 2:
                    keymap.append({"tecla_pc": parts[0], "botao": parts[1]})
        cuts = []
        try:
            with open(os.path.join(ROOT, "profiles", v["profile"], "atalhos.txt")) as f:
                for line in f:
                    if line.strip() and not line.startswith("#") and "\t" in line:
                        a, k = line.rstrip("\n").split("\t", 1)
                        cuts.append({"acao": a, "teclas_pc": k})
        except OSError:
            pass
        responder({"ok": True, "vm": vm, "perfil": v["profile"],
                   "nomes": ["a", "b", "x", "y", "start", "select", "hotkey", "up", "down", "left", "right",
                             "l1", "r1", "l2", "r2", "leftx-", "leftx+", "lefty-", "lefty+",
                             "rightx-", "rightx+", "righty-", "righty+"],
                   "observacao": "os nomes seguem as etiquetas do aparelho; nos ports, o CFW pode entregar por "
                                 "posição (no KNULLI, o botão A chega como SDL 'b')",
                   "teclado": keymap, "atalhos_cfw": cuts})

    if cmd in ("ssh", "log"):
        need_on(v)
        if cmd == "log":
            n = int(opt(args, "--linhas", 50, int))
            if not args:
                raise Falha("diga o arquivo (ex.: /userdata/roms/ports/love-teste/log.txt)")
            remote = f"tail -n {n} {sh_quote(args[0])}"
        else:
            if not args:
                raise Falha("diga o comando")
            remote = " ".join(args)
        c, out, err = pb("ssh", vm, remote, timeout=300)
        text = out + (("\n" + err) if err.strip() else "")
        cut = len(text) > MAX_OUT
        responder({"ok": c == 0, "vm": vm, "codigo": c, "saida": text[-MAX_OUT:], "cortado": cut,
                   **({} if c == 0 else {"erro": last(err) or f"o comando saiu com {c}"})}, 0 if c == 0 else 1)

    responder({"ok": False, "erro": f"subcomando desconhecido: {cmd} (veja: portbench agente ajuda)"}, 2)


def sh_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


if __name__ == "__main__":
    try:
        main()
    except Falha as e:
        responder({"ok": False, "erro": str(e)}, 1)
    except (OSError, ValueError) as e:
        responder({"ok": False, "erro": f"{type(e).__name__}: {e}"}, 1)

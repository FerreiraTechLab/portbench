#!/usr/bin/env python3
"""lib/agente.py: portbench agente, a parte da CLI feita para agentes (Claude Code, Codex, Copilot, Gemini...).

uso: agente.py <raiz do repositório> <subcomando> [argumentos]   (normalmente via: portbench agente ...)

Regras, para um agente poder confiar sem ler o código:
  * toda resposta é UM objeto JSON na saída padrão; diagnósticos vão para a saída de erro;
  * "ok": true/false em toda resposta; com false, "erro" diz o motivo; código de saída 0 (ok), 1 (falhou), 2 (uso errado);
  * nunca espera resposta no terminal;
  * só expõe o que não destrói nada: sem sudo, sem apagar, sem forçar. Criar VMs, atualizar, apagar e forçar continuam
    nos comandos normais do portbench, para um humano rodar (ver AGENTS.md).

Subcomandos:
  rede ajuda                       redes virtuais: cenarios, listar, criar, clonar, editar, conectar, desconectar, estado, internet, bloqueio, enlace, familia, servico, mover, ponto, interromper, restaurar, eventos
  estado [vm]                      VMs: perfil, ligada?, tela por D-Bus?, porta SSH, onde está
  ligar <vm> [--sem-menu]          liga com a tela por D-Bus (a interface também a mostra) e espera o QEMU subir
  desligar <vm>                    desliga pelo próprio CFW (como no menu); nunca força
  tela <vm> [arquivo.png]          captura a tela agora
  espera-tela <vm> [arquivo.png] [--estavel S] [--max S]
                                   captura quando a imagem parar de mudar por S s (padrão 1), no máximo --max (15)
  tecla <vm> <passo>...            aperta botões (a b x y start select hotkey up l1 r2..., a+b, a@1000, espera:2)
  botoes <vm>                      nomes dos botões, a tecla do PC de cada um e os atalhos do CFW (sair do jogo...)
  ssh <vm> [--stdin] <comando>               roda um comando de shell na VM (root); devolve código e saída
  log <vm> <arquivo> [--linhas N]  as últimas N linhas (padrão 50) de um arquivo da VM
  ports <vm>                       os ports instalados (os .sh de PORTS_DIR) e o que está rodando
  rodando <vm>                     o port aberto agora (nenhum = "rodando": false)
  abrir <vm> <port> [--espera S]   abre o port como o frontend do CFW abriria e espera até S s (padrão 20):
                                   devolve se está rodando, se saiu (e o código) e o fim do log.txt dele
  fechar <vm>                      fecha o port como o CFW fecha (atalho de sair) e confere que fechou

ports/rodando/abrir/fechar respondem pelo estado da VM (SSH), sem captura de tela: um agente só precisa olhar a tela
quando quiser ver o jogo. Cada perfil diz como o CFW faz (PORTS_DIR, PORT_OPEN, PORT_RUNNING, PORT_STOP).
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


def pb(*args, timeout=120, check=False, entrada=subprocess.DEVNULL):
    """Roda um comando do portbench; devolve (código, saída padrão, saída de erro). errors="replace": um log pode ter
    bytes que não são UTF-8, ou um caractere acentuado cortado ao meio pelo limite da leitura."""
    try:
        p = subprocess.run([PORTBENCH, *args], capture_output=True, text=True, errors="replace", timeout=timeout,
                           stdin=entrada)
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


def lib_of(st, where):
    """Pasta das VMs indicada pelo que vem depois do @: pc, cartucho ou o caminho da pasta."""
    for lib in st["libs"]:
        if lib["source"] == where or os.path.realpath(lib["path"]) == os.path.realpath(os.path.expanduser(where)):
            return lib["path"]
    return None


def find_vm(name):
    """A VM chamada por <nome> ou <nome>@pc|cartucho|<pasta> (duas pastas podem ter VMs com o mesmo nome).
    Nome repetido sem @ é erro, com as opções: pegar uma delas sem avisar seria agir na VM errada."""
    st = state()
    if "@" in name:
        n, where = name.split("@", 1)
        lib = lib_of(st, where)
        found = [v for v in st["vms"] if v["name"] == n and lib and v["lib"] == lib]
    else:
        found = [v for v in st["vms"] if v["name"] == name]
    if not found:
        raise Falha(f"não existe VM {name} (veja: portbench agente estado)")
    if len(found) > 1:
        raise Falha(f"há mais de uma VM {name}; escolha uma: " + ", ".join(v["id"] for v in found))
    v = found[0]
    prof = next((p for p in st["profiles"] if p["id"] == v["profile"]), {})
    return v, prof


def vm_info(v, prof):
    return {"vm": v["id"], "perfil": v["profile"], "cfw": prof.get("name", v["profile"]),
            "ligada": v["running"], "tela": bool(v["bus"]),
            "ssh_porta": int(v["ssh_port"]) if v.get("ssh_port") and v.get("ssh_ativo", True) else None,
            "pasta": os.path.join(v["lib"], v["name"]), "disco": v["disk"],
            "portmaster": prof.get("portmaster", False),
            # overlays já baixados que o disco desta VM ainda não tem (quem aplica é o usuário: portbench provision)
            "overlay_pendente": v.get("overlay_pending", [])}


def need_on(v, screen=False):
    if not v["running"]:
        raise Falha(f"a VM {v['id']} está desligada (portbench agente ligar {v['id']})")
    if screen and not v["bus"]:
        raise Falha(f"a VM {v['id']} está ligada sem a tela por D-Bus (foi ligada com a janela do QEMU); "
                    f"desligue e ligue com: portbench agente ligar {v['id']}")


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
    vm = vm.replace("/", "_")     # o id pode ser nome@<pasta>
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

    if cmd in ("estado", "rede"):
        sys.path.insert(0, os.path.join(ROOT, "lib"))
        import rede_cli

    if cmd == "rede":
        dados, codigo = rede_cli.resposta(args, agente=True)
        responder(dados, codigo)

    if cmd == "estado":
        st = state()
        try:
            indice = rede_cli.redes_das_vms()
        except (OSError, rede_cli.redes.ErroRede) as erro:
            # O estado básico e o desligamento continuam disponíveis com cadastro corrompido.
            indice = None
            aviso = str(erro)

        def info(v, prof):
            dados = vm_info(v, prof)
            if indice is None:
                dados["erro_rede"] = aviso
            else:
                try:
                    chave = rede_cli.redes.identidade(v) if indice else None
                    dados["rede"] = indice.get(chave)
                except (OSError, rede_cli.redes.ErroRede) as erro:
                    dados["erro_rede"] = str(erro)
            return dados

        vms = []
        for v in st["vms"]:
            prof = next((p for p in st["profiles"] if p["id"] == v["profile"]), {})
            vms.append(info(v, prof))
        if args:
            v, prof = find_vm(args[0])     # aceita nome@pc|cartucho|<pasta>; nome repetido sem @ é erro
            responder({"ok": True, **info(v, prof)})
        responder({"ok": True, "vms": vms, "perfis": [p["id"] for p in st["profiles"]],
                   "kernel_atual": st.get("kernel_current_anywhere", True)})

    if not args:
        responder({"ok": False, "erro": f"uso: portbench agente {cmd} <vm> ..."}, 2)
    vm, args = args[0], args[1:]
    v, prof = find_vm(vm)
    vm = v["id"]          # daqui em diante, o nome sem ambiguidade (o que a CLI aceita)

    if cmd == "ligar":
        if v["running"]:
            responder({"ok": True, "ja_estava": True, **vm_info(v, prof)})
        if not v["disk"]:
            raise Falha(f"a VM {vm} não tem disco (criação incompleta: um humano precisa rodar portbench provision {vm})")
        run = ["run", vm, "--display", "dbus"]
        if prof.get("native") and "--sem-menu" not in args:
            run += ["--frontend", "native"]
        os.makedirs(CACHE, exist_ok=True)
        logp = os.path.join(CACHE, f"agente-{vm.replace('/', '_')}.log")
        with open(logp, "w") as logf:
            proc = subprocess.Popen([PORTBENCH, *run], stdout=logf, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                    start_new_session=True)
        for _ in range(120):            # até 60 s para o QEMU e a tela por D-Bus aparecerem
            time.sleep(0.5)
            if proc.poll() is not None:
                with open(logp, errors="replace") as logf:
                    raise Falha(f"falha ao iniciar {vm}: {last(logf.read())} (veja {logp})")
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
        entrada = subprocess.DEVNULL
        if cmd == "ssh" and args[:1] == ["--stdin"]:
            if sys.stdin.isatty():
                raise Falha("use --stdin com arquivo ou pipe")
            args.pop(0)
            entrada = sys.stdin.buffer
        if cmd == "log":
            n = int(opt(args, "--linhas", 50, int))
            if not args:
                raise Falha("diga o arquivo (ex.: /userdata/roms/ports/love-teste/log.txt)")
            remote = f"tail -n {n} {sh_quote(args[0])}"
        else:
            if not args:
                raise Falha("diga o comando")
            remote = " ".join(args)
        c, out, err = pb("ssh", vm, remote, timeout=300, entrada=entrada)
        text = out + (("\n" + err) if err.strip() else "")
        cut = len(text) > MAX_OUT
        responder({"ok": c == 0, "vm": vm, "codigo": c, "saida": text[-MAX_OUT:], "cortado": cut,
                   **({} if c == 0 else {"erro": last(err) or f"o comando saiu com {c}"})}, 0 if c == 0 else 1)

    if cmd in ("ports", "rodando", "abrir", "fechar"):
        need_on(v)
        pv = prof_vars(v["profile"], "PORTS_DIR", "PORTS_DATA_DIR", "PORT_OPEN", "PORT_RUNNING", "PORT_STOP")
        if not pv["PORTS_DIR"]:
            raise Falha(f"o perfil {v['profile']} ainda não diz onde ficam os ports (PORTS_DIR)")

        if cmd == "ports":
            out = ssh_out(vm, f"ls -1 {sh_quote(pv['PORTS_DIR'])} 2>/dev/null | grep '\\.sh$' || true")
            names = [ln.strip() for ln in out.splitlines() if ln.strip()]
            responder({"ok": True, "vm": vm, "pasta": pv["PORTS_DIR"],
                       "ports": [n[:-3] for n in names], "rodando": running(vm, pv)})

        if cmd == "rodando":
            responder({"ok": True, "vm": vm, **running(vm, pv)})

        if cmd == "abrir":
            if not pv["PORT_OPEN"]:
                raise Falha(f"o perfil {v['profile']} ainda não sabe abrir um port sem o menu (PORT_OPEN); "
                            "use tecla e tela")
            wait = opt(args, "--espera", 20.0)
            if not args:
                raise Falha("diga o port (ex.: KMP, love-teste; veja: portbench agente ports " + vm + ")")
            script = resolve_port(vm, pv, args[0])
            t0 = time.time()
            # marcador para achar o log.txt escrito por este port (o find do BusyBox não tem -newermt)
            mark = "/run/portbench/abrir.mark"
            ssh_out(vm, f"mkdir -p /run/portbench && touch {mark}")
            c, out, err = pb("ssh", vm, pv["PORT_OPEN"].replace("%s", sh_quote(script)), timeout=60)
            if c != 0:
                raise Falha(last(err) or last(out) or f"não abriu ({c})")
            # espera o port aparecer como rodando; se sair antes do prazo, diz como saiu
            # responde 4 s depois de o port aparecer (tempo de ele escrever o log.txt), sem esperar o prazo inteiro
            seen, st = None, {}
            while time.time() - t0 < wait:
                time.sleep(1)
                st = running(vm, pv)
                if st["rodando"]:
                    seen = seen or time.time()
                    if time.time() - seen >= 4:
                        break
                elif seen or exit_code(vm) is not None:
                    break
            st = running(vm, pv)
            code = exit_code(vm)
            estado = "rodando" if st["rodando"] else ("saiu" if (seen is not None or code is not None) else "não abriu")
            resp = {"ok": estado != "não abriu", "vm": vm, "port": script, "estado": estado,
                    "segundos": round(time.time() - t0, 1), **({"codigo_saida": code} if code is not None else {}),
                    **port_log(vm, pv, mark)}
            if estado == "não abriu":
                resp["erro"] = f"o port não apareceu como rodando em {wait:g} s (abriu devagar? veja o log)"
            responder(resp, 0 if resp["ok"] else 1)

        if cmd == "fechar":
            st = running(vm, pv)
            if not st["rodando"]:
                responder({"ok": True, "vm": vm, "estado": "nenhum port rodando"})
            if not pv["PORT_STOP"]:
                raise Falha(f"o perfil {v['profile']} ainda não sabe fechar um port (PORT_STOP); use o atalho em botoes")
            pb("ssh", vm, pv["PORT_STOP"], timeout=60)
            for _ in range(15):
                time.sleep(1)
                if not running(vm, pv)["rodando"]:
                    code = exit_code(vm)
                    responder({"ok": True, "vm": vm, "port": st["port"], "estado": "fechado",
                               **({"codigo_saida": code} if code is not None else {})})
            raise Falha(f"o port {st['port']} continua rodando 15 s depois de {pv['PORT_STOP']}")

    responder({"ok": False, "erro": f"subcomando desconhecido: {cmd} (veja: portbench agente ajuda)"}, 2)


def prof_vars(profile, *names):
    """Variáveis do profile.conf do perfil (o mesmo bash que o portbench usa para lê-lo)."""
    conf = os.path.join(ROOT, "profiles", profile, "profile.conf")
    script = '. "$1"; shift; for n in "$@"; do printf "%s\\0" "${!n:-}"; done'
    p = subprocess.run(["bash", "-c", script, "prof", conf, *names], capture_output=True, text=True, errors="replace")
    if p.returncode != 0:
        raise Falha(f"não consegui ler {conf}")
    vals = p.stdout.split("\0")
    return dict(zip(names, vals))


def ssh_out(vm, remote, timeout=60):
    c, out, err = pb("ssh", vm, remote, timeout=timeout)
    if c != 0:
        raise Falha(last(err) or f"o comando na VM saiu com {c}")
    return out


def running(vm, pv):
    """O port rodando agora, pelo PORT_RUNNING do perfil (vazio = nenhum)."""
    if not pv["PORT_RUNNING"]:
        return {"rodando": None, "port": None, "obs": "o perfil não diz como ver o port rodando (PORT_RUNNING)"}
    c, out, _e = pb("ssh", vm, pv["PORT_RUNNING"] + " || true", timeout=30)
    port = last(out) if c == 0 else ""
    return {"rodando": bool(port), "port": port or None}


def exit_code(vm):
    """Código de saída do último port aberto pelo agente (gravado pelo PORT_OPEN), ou None se ele não terminou."""
    c, out, _e = pb("ssh", vm, "cat /run/portbench/port-exit 2>/dev/null || true", timeout=30)
    t = out.strip()
    return int(t) if c == 0 and t.lstrip("-").isdigit() else None


def resolve_port(vm, pv, name):
    """KMP, KMP.sh ou o caminho inteiro -> o caminho do .sh na VM (sem diferenciar maiúsculas)."""
    if name.startswith("/"):
        return name
    out = ssh_out(vm, f"ls -1 {sh_quote(pv['PORTS_DIR'])} 2>/dev/null | grep '\\.sh$' || true")
    names = [ln.strip() for ln in out.splitlines() if ln.strip()]
    want = name.lower().removesuffix(".sh")
    hits = [n for n in names if n.lower().removesuffix(".sh") == want]
    if not hits:
        raise Falha(f"não há port {name} em {pv['PORTS_DIR']} (há: {', '.join(n[:-3] for n in names) or 'nenhum'})")
    return pv["PORTS_DIR"].rstrip("/") + "/" + hits[0]


def port_log(vm, pv, mark, lines=15):
    """O log.txt de port escrito depois do arquivo 'mark' na VM: os ports do PortMaster gravam a saída ali.
    Procura em PORTS_DIR e em PORTS_DATA_DIR (muOS: scripts em ROMS/Ports, dados em ports/)."""
    d = " ".join(sh_quote(x) for x in (pv["PORTS_DIR"], pv.get("PORTS_DATA_DIR") or "") if x)
    remote = (f"f=$(find {d} -maxdepth 2 -name log.txt -newer {mark} 2>/dev/null | head -n 1); "
              f"[ -n \"$f\" ] && {{ echo \"$f\"; tail -n {lines} \"$f\"; }} || true")
    c, out, _e = pb("ssh", vm, remote, timeout=30)
    if c != 0 or not out.strip():
        return {"log": None}
    first, _, rest = out.partition("\n")
    return {"log": first.strip(), "log_fim": rest.rstrip("\n")[-4000:]}


def sh_quote(s):
    return "'" + s.replace("'", "'\\''") + "'"


if __name__ == "__main__":
    try:
        main()
    except Falha as e:
        responder({"ok": False, "erro": str(e)}, 1)
    except (OSError, ValueError) as e:
        responder({"ok": False, "erro": f"{type(e).__name__}: {e}"}, 1)

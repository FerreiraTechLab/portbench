#!/usr/bin/env python3
"""lib/componentes.py — consulta e instalação dos componentes prontos (kernel, overlay comum, extras dos perfis).

Chamado pela CLI (portbench componentes / baixar), que passa a pasta comum/ da pasta das VMs e as das outras pastas
conhecidas. Formato dos pacotes e do manifesto: docs/formato-pacotes.md; releases: docs/release.md.

  componentes.py estado  <raiz> <comum> [--json] [--de FONTE] [--outros comum2:comum3...]
  componentes.py baixar  <raiz> <comum> <alvo>... [--de FONTE] [--mais-nova] [--so-faltando] [--outros ...]
    --so-faltando: só o que não existe (o setup usa: não troca um build local que já funciona)
    alvo: kernel | overlay | <perfil> (o extra dele) | tudo (kernel, overlay e os extras dos perfis) | libmks
    libmks: a tela embutida da interface, do PC e não da VM (portbench libmks baixar passa a pasta do PC como <comum>);
            fica fora do "tudo" e do estado das pastas das VMs
    FONTE: uma pasta com manifest.json e os pacotes (uma release baixada; serve sem rede) ou owner/repo no GitHub
           (padrão: PORTBENCH_RELEASES, senão FerreiraTechLab/portbench-releases)

Regras (docs/plano-distribuicao.md, Épico 3):
  * instala o pacote cuja identidade é a do checkout; sem nenhuma igual, só com --mais-nova (a da release mais nova,
    com aviso). Nunca troca sozinho um componente que já está com a identidade certa;
  * reaproveita o de outra pasta das VMs que tenha a mesma identidade, antes de baixar;
  * baixa sem sudo para uma área temporária dentro de comum/, confere tamanho e SHA-256, extrai com o filtro seguro
    do tarfile (sem caminho absoluto, sem .., sem link para fora) e confere a estrutura antes de ativar;
  * uma operação por vez em cada pasta (trava em comum/.portbench-componentes.lock); ativação por renomeação, com
    o componente antigo guardado até o novo estar no lugar (volta atrás se algo falhar).
"""
import fcntl
import hashlib
import http.client
import json
import os
import shutil
import signal
import subprocess
import sys
import tarfile
import tempfile
import urllib.request

DEFAULT_REPO = "FerreiraTechLab/portbench-releases"
API = "https://api.github.com"
UA = {"User-Agent": "portbench", "Accept": "application/vnd.github+json"}


class Erro(Exception):
    pass


def say(msg):
    print(f"portbench: {msg}", file=sys.stderr, flush=True)


def progress(kind, val):
    """Uma linha para a janela de progresso da interface (mesmo formato do lib/progress.sh); sem ela, nada."""
    path = os.environ.get("PORTBENCH_PROGRESS")
    if path:
        try:
            with open(path, "a") as f:
                f.write(f"{kind}\t{val}\n")
        except OSError:
            pass


# ---------------------------------------------------------------- o que o checkout pede

def profile_extras(root):
    """{perfil: destino do extra} dos perfis que têm OVERLAY_EXTRA."""
    out = {}
    for p in sorted(os.listdir(os.path.join(root, "profiles"))):
        conf = os.path.join(root, "profiles", p, "profile.conf")
        if not os.path.isfile(conf):
            continue
        x = subprocess.run(["bash", "-c", 'OVERLAY_EXTRA=""; . "$1"; echo "${OVERLAY_EXTRA:-}"', "_", conf],
                           capture_output=True, text=True).stdout.strip()
        if x:
            out[p] = x.split(":", 1)[0]
    return out


def wanted(root):
    """[(nome no manifesto, tipo, identidade do checkout, perfil)] — kernel, overlay e um extra por perfil."""
    run = lambda *a: subprocess.run(list(a), capture_output=True, text=True, check=True).stdout.strip()
    items = [("kernel", "kernel", run(os.path.join(root, "kernel/id.sh")), None),
             ("overlay", "overlay", run(os.path.join(root, "overlay/id.sh")), None)]
    for prof, dest in profile_extras(root).items():
        items.append((dest, "extra", run(os.path.join(root, "overlay/id.sh"), prof), prof))
    return items


def libmks_item(root):
    """(nome, tipo, identidade do checkout, perfil) da libmks do PC (libmks/id.sh)."""
    out = subprocess.run([os.path.join(root, "libmks/id.sh")], capture_output=True, text=True, check=True).stdout
    return ("libmks", "libmks", out.strip(), None)


def id_file(comum, typ, name):
    return {"kernel": os.path.join(comum, "Image-virt.id"),
            "overlay": os.path.join(comum, "overlay", ".id"),
            "libmks": os.path.join(comum, "libmks", ".id")}.get(typ) or os.path.join(comum, "overlay", name, ".id")


def present(comum, typ, name):
    return {"kernel": os.path.isfile(os.path.join(comum, "Image-virt")),
            "overlay": os.path.isdir(os.path.join(comum, "overlay", "usr")),
            "libmks": os.path.isfile(os.path.join(comum, "libmks", "girepository-1.0", "Mks-1.typelib"))}.get(
        typ, os.path.isdir(os.path.join(comum, "overlay", name)))


def read_id(path):
    try:
        with open(path) as f:
            return f.read().strip()
    except OSError:
        return ""


def installed_id(comum, typ, name):
    """Identidade gravada; "" = presente sem registro (build local antigo); None = ausente."""
    if not present(comum, typ, name):
        return None
    return read_id(id_file(comum, typ, name))


# ---------------------------------------------------------------- de onde baixar

def http_json(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=30) as r:
        return json.load(r)


class Fonte:
    """Releases disponíveis: [(tag, manifesto, função que devolve a URL/caminho de um arquivo)], a mais nova antes."""

    def __init__(self, spec):
        self.spec = spec or os.environ.get("PORTBENCH_RELEASES") or DEFAULT_REPO
        self._rel = None

    def releases(self):
        if self._rel is not None:
            return self._rel
        s = self.spec
        if os.path.isdir(s):
            with open(os.path.join(s, "manifest.json")) as f:
                man = json.load(f)
            self._rel = [(man.get("tag", "local"), man, lambda f, d=s: os.path.join(d, f))]
            return self._rel
        if s.startswith(("/", ".", "~")):
            raise Erro(f"a pasta {s} não existe (--de: uma pasta com o manifest.json de uma release, ou dono/repositório)")
        try:
            rels = http_json(f"{API}/repos/{s}/releases?per_page=30")
        except Exception as e:  # sem rede, repositório inexistente, limite da API...
            raise Erro(f"não consegui listar as releases de {s}: {e}")
        out = []
        for r in rels:
            if r.get("draft"):
                continue
            assets = {a["name"]: a["browser_download_url"] for a in r.get("assets", [])}
            if "manifest.json" not in assets:
                continue
            try:
                man = http_json(assets["manifest.json"])
            except Exception as e:
                say(f"aviso: manifest.json da release {r.get('tag_name')} ilegível ({e}); pulando")
                continue
            out.append((r.get("tag_name"), man, lambda f, a=assets: a.get(f)))
        self._rel = out
        return out

    def find(self, name, cid, newest_ok):
        """(tag, componente, onde) com a identidade pedida; sem ela, a mais nova se newest_ok; senão None."""
        rels = self.releases()
        for tag, man, where in rels:
            if man.get("format") != 1:
                continue
            for c in man.get("components", []):
                if c.get("name") == name and c.get("id") == cid:
                    return tag, c, where
        if newest_ok:
            for tag, man, where in rels:
                for c in man.get("components", []) if man.get("format") == 1 else []:
                    if c.get("name") == name:
                        return tag, c, where
        return None


# ---------------------------------------------------------------- instalar

def free_bytes(path):
    return shutil.disk_usage(path).free


def fetch(where, comp, dest):
    """Baixa (ou copia) o pacote para dest, conferindo tamanho e SHA-256."""
    src = where(comp["file"])
    if not src:
        raise Erro(f"a release não tem o arquivo {comp['file']}")
    h = hashlib.sha256()
    n, last = 0, -1
    try:
        if os.path.exists(src):
            f = open(src, "rb")
        else:
            f = urllib.request.urlopen(urllib.request.Request(src, headers={"User-Agent": "portbench"}), timeout=60)
        with f, open(dest, "wb") as out:
            for b in iter(lambda: f.read(1 << 18), b""):
                out.write(b)
                h.update(b)
                n += len(b)
                pct = min(n * 100 // max(comp["size"], 1), 100)
                if pct != last:
                    progress("pct", pct)
                    last = pct
    except (OSError, http.client.HTTPException) as e:   # URLError e o tempo esgotado são OSError
        raise Erro(f"{comp['file']}: o download falhou ({e}); tente de novo")
    if n != comp["size"]:
        raise Erro(f"{comp['file']}: tamanho {n}, o manifesto diz {comp['size']} (download incompleto?)")
    if h.hexdigest() != comp["sha256"]:
        raise Erro(f"{comp['file']}: SHA-256 não confere com o manifesto")


def extract(pkg, dest):
    """Extrai o .tar.zst com o filtro seguro do tarfile (recusa caminho absoluto, .., link para fora, dispositivos)."""
    z = subprocess.Popen(["zstd", "-dc", pkg], stdout=subprocess.PIPE)
    try:
        with tarfile.open(fileobj=z.stdout, mode="r|") as t:
            t.extractall(dest, filter="data")
    except (tarfile.FilterError, tarfile.TarError) as e:
        raise Erro(f"{os.path.basename(pkg)}: pacote recusado ({e})")
    finally:
        z.stdout.close()
        if z.wait() != 0:
            raise Erro(f"{os.path.basename(pkg)}: o zstd falhou (pacote corrompido?)")


def layout(typ, name):
    """Os caminhos (relativos a comum/) que o componente ocupa, na ordem de ativação (a identidade por último)."""
    if typ == "kernel":
        return ["Image-virt", "Image-virt.licenca.txt", "Image-virt.id"]
    if typ == "overlay":
        return ["overlay/opt", "overlay/usr", "overlay/licencas", "overlay/.id"]
    if typ == "libmks":
        return ["libmks"]
    return [f"overlay/{name}"]


def check_structure(stage, typ, name, cid):
    """O pacote extraído tem só o seu componente e a identidade anunciada."""
    allowed = layout(typ, name)
    bad = []
    for dirpath, dirs, files in os.walk(stage):
        for n in dirs + files:
            p = os.path.relpath(os.path.join(dirpath, n), stage)
            if p != "overlay" and not any(p == a or p.startswith(a + "/") for a in allowed):
                bad.append(p)
    if bad:
        raise Erro(f"o pacote de {name} traz caminhos de fora do componente: {sorted(bad)[:5]}")
    got = read_id(id_file(stage, typ, name))
    if got != cid:
        raise Erro(f"o pacote de {name} diz identidade {got or '(nenhuma)'}, o manifesto diz {cid}")


def remove(path):
    if os.path.isdir(path) and not os.path.islink(path):
        shutil.rmtree(path)
    elif os.path.lexists(path):
        os.remove(path)


def activate(comum, stage, typ, name):
    """Troca o componente: o antigo vai para comum/.antigo-*, o novo entra; se algo falhar, o antigo volta. Se o
    processo morrer no meio (cancelado, sem energia), o recover() da próxima operação desfaz a troca."""
    old = tempfile.mkdtemp(prefix=".antigo-", dir=comum)
    with open(os.path.join(old, "marca"), "w") as f:
        json.dump([typ, name], f)
    os.rename(os.path.join(old, "marca"), os.path.join(old, MARK))      # inteira ou ausente
    try:
        for rel in layout(typ, name):
            cur = os.path.join(comum, rel)
            if os.path.lexists(cur):
                os.makedirs(os.path.dirname(os.path.join(old, rel)), exist_ok=True)
                os.rename(cur, os.path.join(old, rel))
        open(os.path.join(old, MARK + ".saiu"), "w").close()
        for rel in layout(typ, name):
            new = os.path.join(stage, rel)
            if os.path.lexists(new):
                os.makedirs(os.path.dirname(os.path.join(comum, rel)), exist_ok=True)
                os.rename(new, os.path.join(comum, rel))
    except BaseException as e:
        roll_back(comum, old)
        if isinstance(e, OSError):
            raise Erro(f"não consegui pôr {name} no lugar ({e}); o anterior foi mantido")
        raise
    discard(comum, old)


MARK = ".componente"      # dentro de .antigo-*: de que componente é aquela troca


def roll_back(comum, old):
    """Desfaz uma troca: tira o que já tinha entrado e devolve o antigo (se não havia antigo, fica ausente)."""
    with open(os.path.join(old, MARK)) as f:
        typ, name = json.load(f)
    # .saiu: todo o antigo já tinha saído, então o que está no lugar é do novo. Sai primeiro o novo, depois a marca, e
    # só então volta o antigo: interrompida em qualquer ponto, esta volta atrás pode ser repetida
    gone = os.path.join(old, MARK + ".saiu")
    if os.path.exists(gone):
        for rel in layout(typ, name):
            remove(os.path.join(comum, rel))
        os.remove(gone)
    for rel in layout(typ, name):
        if os.path.lexists(os.path.join(old, rel)):
            os.rename(os.path.join(old, rel), os.path.join(comum, rel))
    discard(comum, old)


def discard(comum, old):
    """Apaga o antigo. Muda de nome antes: um .antigo-* sempre está inteiro, e dá para voltar a ele."""
    trash = tempfile.mkdtemp(prefix=".lixo-", dir=comum)
    os.rename(old, os.path.join(trash, "x"))
    shutil.rmtree(trash, ignore_errors=True)


def recover(comum):
    """Limpa o que uma operação interrompida deixou (chamado com a trava: ninguém mais está mexendo)."""
    for n in sorted(os.listdir(comum)):
        p = os.path.join(comum, n)
        if n.startswith(".antigo-"):
            if os.path.isfile(os.path.join(p, MARK)):
                say("uma troca de componente foi interrompida; voltando ao anterior")
                roll_back(comum, p)
            else:
                shutil.rmtree(p, ignore_errors=True)      # parou antes de mover qualquer coisa
        elif n.startswith((".baixando-", ".copiando-", ".lixo-", ".libmks-build.", ".libmks-antiga")):
            shutil.rmtree(p, ignore_errors=True)


def copy_from_other(others, comum, typ, name, cid):
    """Copia o componente de outra pasta das VMs que tenha a mesma identidade; devolve a pasta usada ou None."""
    for o in others:
        if o != comum and installed_id(o, typ, name) == cid:
            stage = tempfile.mkdtemp(prefix=".copiando-", dir=comum)
            try:
                for rel in layout(typ, name):
                    s = os.path.join(o, rel)
                    if os.path.lexists(s):
                        d = os.path.join(stage, rel)
                        os.makedirs(os.path.dirname(d), exist_ok=True)
                        (shutil.copytree(s, d, symlinks=True) if os.path.isdir(s) and not os.path.islink(s)
                         else shutil.copy2(s, d, follow_symlinks=False))
                check_structure(stage, typ, name, cid)
                activate(comum, stage, typ, name)
                return o
            finally:
                shutil.rmtree(stage, ignore_errors=True)
    return None


def install(comum, fonte, item, others, newest_ok, only_missing=False):
    name, typ, cid, prof = item
    have = installed_id(comum, typ, name)
    if only_missing and have is not None:
        say(f"{name}: já existe ({have or 'build local sem registro'}); fica como está")
        return "ok"
    if have == cid:
        say(f"{name}: já está com a identidade do checkout ({cid})")
        return "ok"
    used = copy_from_other(others, comum, typ, name, cid)
    if used:
        say(f"{name}: copiado de {used} (mesma identidade, {cid})")
        return "copiado"
    hit = fonte.find(name, cid, newest_ok)
    if not hit:
        build = {"kernel": "kernel", "libmks": "libmks"}.get(typ) or "overlay" + (" " + prof if prof else "")
        raise Erro(f"{name}: nenhuma release tem a identidade do checkout ({cid}). Use --mais-nova para a da release "
                   f"mais nova (feita de outra revisão), ou compile: portbench {build}")
    tag, comp, where = hit
    if comp["id"] != cid:
        say(f"aviso: {name}: usando o da release {tag} ({comp['id']}), de antes de mudanças no repositório (o checkout "
            f"pede {cid}); o portbench vai mostrar o componente como desatualizado")
    if have and have != cid and comp["id"] == have:
        say(f"{name}: a release {tag} tem a mesma identidade do instalado ({have}); nada a fazer")
        return "ok"
    if comp.get("test_build"):
        say(f"aviso: {name}: o pacote da release {tag} é de teste (test_build)")
    need = comp["size"] + comp["unpacked_size"]
    if free_bytes(comum) < need:
        raise Erro(f"{name}: falta espaço em {comum} (precisa de ~{need >> 20} MB)")
    stage = tempfile.mkdtemp(prefix=".baixando-", dir=comum)
    try:
        say(f"{name}: baixando {comp['file']} ({comp['size'] >> 20} MB) da release {tag}")
        progress("stage", f"Baixando {name} ({comp['size'] >> 20} MB, release {tag})")
        pkg = os.path.join(stage, comp["file"])
        fetch(where, comp, pkg)
        progress("stage", f"Conferindo e instalando {name}")
        root = os.path.join(stage, "x")
        os.mkdir(root)
        extract(pkg, root)
        check_structure(root, typ, name, comp["id"])
        activate(comum, root, typ, name)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    say(f"{name}: instalado ({comp['id']}, release {tag})")
    return "baixado"


# ---------------------------------------------------------------- comandos

def status(root, comum, fonte, others):
    out = []
    try:
        rels = fonte.releases()
        err = None
    except Erro as e:
        rels, err = [], str(e)
    for name, typ, cid, prof in wanted(root):
        have = installed_id(comum, typ, name)
        avail = None
        for tag, man, _w in rels:
            c = next((c for c in man.get("components", []) if c.get("name") == name), None)
            if c and (avail is None or c["id"] == cid):
                avail = {"tag": tag, "id": c["id"], "size": c["size"], "current": c["id"] == cid}
                if c["id"] == cid:
                    break
        out.append({"name": name, "type": typ, "profile": prof, "wanted": cid,
                    "installed": have, "current": have == cid,
                    "other_lib": next((o for o in others if o != comum and installed_id(o, typ, name) == cid), None),
                    "available": avail})
    return {"comum": comum, "source": fonte.spec, "source_error": err, "components": out}


def lock(comum):
    os.makedirs(comum, exist_ok=True)
    f = open(os.path.join(comum, ".portbench-componentes.lock"), "w")
    try:
        fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        f.close()   # a trava é da outra operação: este arquivo só seria fechado pelo coletor de lixo
        raise Erro(f"outra operação de componentes está em andamento em {comum}")
    return f


def main(argv):
    if len(argv) < 3:
        raise Erro("uso: componentes.py estado|baixar <raiz> <comum> ...")
    cmd, root, comum = argv[0], argv[1], os.path.realpath(argv[2])
    rest = argv[3:]
    spec, newest, js, others, targets, only_missing = None, False, False, [], [], False
    i = 0
    while i < len(rest):
        a = rest[i]
        if a == "--de":
            spec = rest[i + 1]; i += 1
        elif a == "--outros":
            others = [os.path.realpath(x) for x in rest[i + 1].split(":") if x]; i += 1
        elif a == "--mais-nova":
            newest = True
        elif a == "--so-faltando":
            only_missing = True
        elif a == "--json":
            js = True
        else:
            targets.append(a)
        i += 1
    fonte = Fonte(spec)
    if cmd == "baixar":
        progress("stage", "Procurando as releases")
    if cmd == "estado":
        st = status(root, comum, fonte, others)
        if js:
            json.dump(st, sys.stdout, ensure_ascii=False)
            print()
            return 0
        print(f"pasta: {os.path.dirname(comum)} | releases: {st['source']}"
              + (f" (indisponível: {st['source_error']})" if st["source_error"] else ""))
        print(f"{'componente':<16} {'instalado':<14} {'checkout':<14} disponível")
        for c in st["components"]:
            inst = {None: "-", "": "(sem registro)"}.get(c["installed"], c["installed"])
            mark = "ok" if c["current"] else ("" if c["installed"] is None else "desatualizado")
            av = c["available"]
            avs = f"{av['id']} ({av['tag']}{'' if av['current'] else ', outra revisão'})" if av else "-"
            print(f"{c['name']:<16} {inst:<14} {c['wanted']:<14} {avs}  {mark}")
        return 0
    if cmd == "baixar":
        if not targets:
            raise Erro("diga o que baixar: kernel, overlay, <perfil> ou tudo")
        items = wanted(root)
        byname = {"kernel": [items[0]], "overlay": [items[1]], "tudo": items}
        for it in items[2:]:
            byname[it[3]] = [it]
            byname[it[0]] = [it]
        if "libmks" in targets:
            byname["libmks"] = [libmks_item(root)]
        sel = []
        for t in targets:
            if t not in byname:
                raise Erro(f"alvo desconhecido: {t} (kernel, overlay, tudo, libmks ou um perfil com extra: "
                           f"{', '.join(it[3] for it in items[2:])}; os outros perfis só usam o overlay comum)")
            sel += [x for x in byname[t] if x not in sel]
        lk = lock(comum)
        try:
            recover(comum)
            for it in sel:
                install(comum, fonte, it, others, newest, only_missing)
        finally:
            lk.close()
        return 0
    raise Erro(f"comando desconhecido: {cmd}")


def on_term(_sig, _frame):
    raise KeyboardInterrupt


if __name__ == "__main__":
    # o "Cancelar" da interface manda SIGTERM: sai pelo mesmo caminho do Ctrl-C, desfazendo e limpando
    signal.signal(signal.SIGTERM, on_term)
    try:
        sys.exit(main(sys.argv[1:]))
    except KeyboardInterrupt:
        print("portbench: cancelado; os componentes instalados ficaram como estavam", file=sys.stderr)
        sys.exit(130)
    except Erro as e:
        print(f"portbench: {e}", file=sys.stderr)
        sys.exit(1)

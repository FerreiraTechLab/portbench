#!/usr/bin/env python3
"""portbench: interface gráfica (GTK 4 + libadwaita). Abra com: ./portbench gui

É uma casca sobre o CLI: o estado vem de `portbench json` e cada ação chama um comando do portbench.
* VMs: cada uma é uma pasta <pasta das VMs>/<vm>/ (vm.conf, disco.qcow2...), criada com `portbench create`.
  Pode haver várias pastas das VMs (no PC, num pendrive...); a lista mostra as VMs de todas.
* Tela: a VM roda com `portbench run <vm> --display dbus`; o QEMU exporta a tela (org.qemu) num barramento
  D-Bus só dela ($XDG_RUNTIME_DIR/portbench/<vm>.bus) e o libmks a mostra aqui. Várias VMs ao mesmo tempo:
  cada uma tem a sua tela, o seu Console e o seu Shell; as abas mostram a VM selecionada.
* Console: comandos longos (ligar, criar, compilar, migrar) rodam num terminal (VTE), que também mostra o
  console serial do CFW. A autenticação de administrador aparece no diálogo do sistema.
* Shell: `portbench ssh <vm>` num terminal por VM (um shell de root na VM ligada).
"""
import json
import os
import shlex
import re
import signal
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTBENCH = os.path.join(ROOT, "portbench")

# O libmks importa a tela da VM (dmabuf) com EGL; o GTK 4 recente desenha com Vulkan por padrão e aí não
# há contexto EGL ("No provider of eglCreateImageKHR"). Tem que ser definido antes de carregar o GTK.
os.environ.setdefault("GSK_RENDERER", "gl")

# Sem a libmks do sistema (fora do Fedora), a baixada pelo portbench: pode reiniciar este processo com ela no caminho
import libmks_local  # noqa: E402
libmks_local.ensure()

try:
    import gi
    for _ns, _ver in (("Gtk", "4.0"), ("Adw", "1"), ("Mks", "1"), ("Vte", "3.91")):
        gi.require_version(_ns, _ver)
except (ImportError, ValueError):
    os.execv(PORTBENCH, [PORTBENCH, "setup", "--gui"])
from gi.repository import Adw, Gdk, Gio, GLib, Gtk, Mks, Vte  # noqa: E402

import desktop  # noqa: E402
import redes_gui  # noqa: E402

VM_NAME = re.compile(r"^[a-z0-9][a-z0-9-]{0,31}$")
RESERVED = {"comum", "build", "imagens"}
# palavras no nome do arquivo da imagem que indicam o perfil (para sugerir o CFW)
IMAGE_HINTS = {"muos": ("muos", "mustardos"), "darkos": ("darkos",), "rocknix": ("rocknix",)}


def gb(n):
    return f"{n / 1e9:.1f} GB".replace(".", ",")


def mb(n):
    return f"{n / 1e6:.0f} MB" if n < 1e9 else gb(n)


def home_short(path):
    home = os.path.expanduser("~")
    return "~" + path[len(home):] if path == home or path.startswith(home + os.sep) else path


FS_NAMES = {"exfat": "exFAT", "vfat": "FAT32", "msdos": "FAT32", "ntfs3": "NTFS", "ntfs": "NTFS", "fuseblk": "NTFS",
            "ext4": "ext4", "ext2/ext3": "ext4", "btrfs": "btrfs", "xfs": "xfs"}


def lib_label(lib, drives=()):
    """Nome curto de uma pasta das VMs: Pendrive PORTBENCH, Neste PC, Pendrive <rótulo> ou o caminho."""
    if lib["source"] in ("cartucho", "pc"):
        return {"cartucho": "Pendrive PORTBENCH", "pc": "Neste PC"}[lib["source"]]
    d = next((d for d in drives if d["mount"] == lib.get("mount")), None)
    return f"Pendrive {d['label']}" if d else home_short(lib["path"])


def locations(state):
    """Lugares para guardar VMs: as pastas das VMs conhecidas e os pendrives/HDs montados que ainda não têm uma
    (neles, a pasta <pendrive>/portbench é criada). Não precisa de rótulo nem de ext4."""
    drives = state.get("drives", [])
    locs = [{"path": lib["path"], "label": lib_label(lib, drives), "free": lib["free"], "fstype": lib.get("fstype", ""),
             "default": lib["default"], "new": False} for lib in state["libs"]]
    for d in drives:
        if any(lib["path"] == d["mount"] or lib["path"].startswith(d["mount"].rstrip("/") + "/") for lib in state["libs"]):
            continue
        locs.append({"path": os.path.join(d["mount"], "portbench"), "label": f"Pendrive {d['label']}",
                     "free": d["free"], "fstype": d["fstype"], "default": False, "new": True})
    return locs


def location_text(loc):
    fs = FS_NAMES.get(loc.get("fstype", ""), loc.get("fstype", ""))
    extra = " · cria a pasta portbench" if loc.get("new") else ""
    return f"{loc['label']} — {home_short(loc['path'])} ({gb(loc['free'])} livres{', ' + fs if fs else ''}){extra}"


def location_problem(loc):
    """O que impede de guardar VMs num lugar (ou "" se dá)."""
    if loc and loc.get("fstype") in ("vfat", "msdos"):
        return ("Esse lugar é FAT32: o disco e a imagem da VM passam de 4 GB, e o FAT32 não guarda arquivos assim. "
                "Use exFAT, NTFS ou ext4.")
    return ""


def location_note(loc):
    if loc and loc.get("fstype") in ("exfat", "ntfs", "ntfs3", "fuseblk"):
        return (f"{FS_NAMES[loc['fstype']]} não guarda links nem permissões: o kernel e o overlay ficam no PC, e a pasta "
                "leva uma cópia empacotada (comum.tar, ~300 MB) para funcionar em outro PC.")
    return ""


# nomes dos botões do SDL (guest/keymap.conf) como aparecem no aparelho
PAD_NAMES = {"a": "A", "b": "B", "x": "X", "y": "Y", "start": "Start", "back": "Select", "guide": "Hotkey / Menu",
             "leftshoulder": "L1", "rightshoulder": "R1", "lefttrigger": "L2", "righttrigger": "R2",
             "dpup": "Direcional ↑", "dpdown": "Direcional ↓", "dpleft": "Direcional ←", "dpright": "Direcional →",
             "lefty-": "Analógico esq. ↑", "lefty+": "Analógico esq. ↓", "leftx-": "Analógico esq. ←",
             "leftx+": "Analógico esq. →", "righty-": "Analógico dir. ↑", "righty+": "Analógico dir. ↓",
             "rightx-": "Analógico dir. ←", "rightx+": "Analógico dir. →", "leftstick": "L3", "rightstick": "R3"}
KEY_NAMES = {"UP": "↑", "DOWN": "↓", "LEFT": "←", "RIGHT": "→", "BACKSPACE": "Backspace", "ENTER": "Enter",
             "ESC": "Esc", "SPACE": "Espaço", "TAB": "Tab"}


def read_keymap():
    """[(tecla do PC, botão)] do guest/keymap.conf (o padrão que o provision põe na VM)."""
    out = []
    try:
        with open(os.path.join(ROOT, "guest", "keymap.conf")) as f:
            for line in f:
                parts = line.split("#")[0].split()
                if len(parts) >= 2:
                    out.append((KEY_NAMES.get(parts[0], parts[0]), PAD_NAMES.get(parts[1], parts[1])))
    except OSError:
        pass
    return out


def read_shortcuts(profile):
    """[(ação, teclas)] de profiles/<perfil>/atalhos.txt (combinações do CFW, ex.: sair do jogo)."""
    out = []
    try:
        with open(os.path.join(ROOT, "profiles", profile, "atalhos.txt")) as f:
            for line in f:
                if line.strip() and not line.startswith("#") and "\t" in line:
                    a, k = line.rstrip("\n").split("\t", 1)
                    out.append((a, k))
    except OSError:
        pass
    return out


def portbench(args, done=None, merge=True):
    """Roda `portbench <args>` sem travar a janela; done(ok, saída) quando terminar."""
    flags = Gio.SubprocessFlags.STDOUT_PIPE | (Gio.SubprocessFlags.STDERR_MERGE if merge
                                               else Gio.SubprocessFlags.STDERR_SILENCE)
    try:
        proc = Gio.Subprocess.new([PORTBENCH, *args], flags)
    except GLib.Error as e:
        if done:
            done(False, e.message)
        return

    def finished(p, res):
        try:
            _ok, out, _err = p.communicate_utf8_finish(res)
        except GLib.Error as e:
            out = e.message
        if done:
            done(p.get_successful(), out or "")

    proc.communicate_utf8_async(None, None, finished)


def last_line(text):
    lines = [ln for ln in text.strip().splitlines() if ln.strip()]
    return lines[-1] if lines else ""


def mb(n):
    return f"{max(round(n / 1048576), 1)} MB"


def fetch_components(lib, done):
    """portbench componentes --json para uma pasta das VMs (consulta as releases na rede, sem travar a janela).
    done({nome: componente}, motivo): motivo != "" quando não deu para ver as releases."""
    def finished(ok, out):
        try:
            data = json.loads(out)
            comps = {c["name"]: c for c in data["components"]}
        except (ValueError, KeyError, TypeError):
            done({}, last_line(out) or "não consegui consultar os componentes")
            return
        done(comps, data.get("source_error") or "")

    portbench(["componentes", "--json", "--pasta", lib], finished, merge=False)


def pick_folder(parent, title, initial, callback):
    """Seletor de pastas do GNOME; callback(caminho) se o usuário escolher."""
    dlg = Gtk.FileDialog(title=title, modal=True)
    if initial and os.path.isdir(initial):
        dlg.set_initial_folder(Gio.File.new_for_path(initial))

    def chosen(d, res):
        try:
            folder = d.select_folder_finish(res)
        except GLib.Error:
            return   # cancelado
        callback(folder.get_path())

    dlg.select_folder(parent, None, chosen)


class NewVmDialog(Adw.Dialog):
    """Nova VM: imagem (seletor de arquivos), CFW, nome, onde salvar e, para .img de fora, copiar ou não."""

    def __init__(self, win):
        super().__init__(title="Nova VM", content_width=600)
        self.win = win
        self.path = None
        self.name_edited = False
        st = win.state
        self.profiles = st["profiles"]
        self.taken = {v["name"] for v in st["vms"]}
        self.locs = locations(st)

        page = Adw.PreferencesPage()
        g1 = Adw.PreferencesGroup()
        self.img = Adw.ActionRow(title="Imagem oficial", subtitle="nenhuma escolhida (.img, .img.gz ou .img.xz)")
        pick = Gtk.Button(label="Escolher…", valign=Gtk.Align.CENTER)
        pick.connect("clicked", lambda _b: self.choose_image())
        self.img.add_suffix(pick)
        self.img.set_activatable_widget(pick)
        self.cfw = Adw.ComboRow(title="CFW e aparelho",
                                model=Gtk.StringList.new([p["name"] for p in self.profiles]))
        self.cfw.connect("notify::selected", lambda *_a: self.suggest_name())
        self.name = Adw.EntryRow(title="Nome da VM (vira o nome da pasta)")
        self.name.connect("changed", self.on_name_changed)
        for r in (self.img, self.cfw, self.name):
            g1.add(r)

        # onde salvar: as pastas das VMs conhecidas (PC, pendrive...) ou outra
        g2 = Adw.PreferencesGroup(title="Onde salvar")
        self.where = Adw.ComboRow(title="Pasta das VMs")
        other = Gtk.Button(label="Outra pasta…", valign=Gtk.Align.CENTER)
        other.connect("clicked", lambda _b: pick_folder(self.win, "Onde salvar a VM", os.path.expanduser("~"),
                                                         self.add_folder))
        self.where.add_suffix(other)
        self.fill_where(next((i for i, loc in enumerate(self.locs) if loc["default"]), 0))
        g2.add(self.where)

        # o aparelho virtual: memória (padrão: a do aparelho, 1 GB) e 2º cartão SD (nos CFWs que o montam na VM)
        g4 = Adw.PreferencesGroup(title="Aparelho virtual")
        self.ram = Adw.SpinRow.new_with_range(256, 4096, 256)
        self.ram.set_title("Memória (MB)")
        self.sd2 = Adw.SwitchRow(title="2º cartão SD")
        self.sd2_size = Adw.ComboRow(title="Tamanho do 2º SD", model=Gtk.StringList.new(["4G", "8G", "16G", "32G"]),
                                     selected=1)
        self.sd2.connect("notify::active", lambda *_a: self.sd2_size.set_visible(self.sd2.get_active()))
        for r in (self.ram, self.sd2, self.sd2_size):
            g4.add(r)

        # só para .img fora da pasta das VMs: o usuário escolhe a cada vez (nada marcado de início)
        self.how = Adw.PreferencesGroup(title="O que fazer com a imagem", visible=False)
        self.copy = Gtk.CheckButton()
        self.place = Gtk.CheckButton(group=self.copy)
        self.copy_row = Adw.ActionRow(title="Copiar para a pasta da VM", activatable_widget=self.copy)
        self.copy_row.add_prefix(self.copy)
        self.place_row = Adw.ActionRow(title="Usar onde está",
                                       subtitle="Não ocupa espaço; a VM só liga com o arquivo neste lugar",
                                       activatable_widget=self.place)
        self.place_row.add_prefix(self.place)
        for b in (self.copy, self.place):
            b.connect("toggled", lambda *_a: self.validate())
        self.how.add(self.copy_row)
        self.how.add(self.place_row)

        # componentes que faltam para este CFW (kernel, overlay comum, parte do overlay do perfil): vão para a pasta
        # escolhida antes do create. Baixados da release; compilar no PC só quando não há o que baixar
        self.prep = Adw.PreferencesGroup(title="Antes de criar")
        self.prep_rows = []
        self.comps, self.comps_why = None, ""      # None: a consulta às releases ainda não voltou
        self.new_kernel = Adw.SwitchRow(title="Atualizar o kernel", active=True)
        # depois do clique: validate() refaz a lista em que este próprio interruptor está
        self.new_kernel.connect("notify::active", lambda *_a: GLib.idle_add(lambda: (self.validate(), False)[1]))
        self.prep_key = None

        self.note = Gtk.Label(wrap=True, xalign=0, css_classes=["dim-label"], margin_top=6)
        g3 = Adw.PreferencesGroup()
        g3.add(self.note)
        self.network = redes_gui.Selecao()
        self.network.atualizar(st)
        g4.add(self.network)
        for g in (g1, g2, g4, self.how, self.prep, g3):
            page.add(g)

        self.ok = Gtk.Button(label="Criar", css_classes=["suggested-action"], sensitive=False)
        self.ok.connect("clicked", lambda _b: self.create())
        header = Adw.HeaderBar()
        header.pack_end(self.ok)
        tv = Adw.ToolbarView(content=page)
        tv.add_top_bar(header)
        self.set_child(tv)
        self.where.connect("notify::selected", lambda *_a: self.validate())   # só depois de tudo existir
        self.cfw.connect("notify::selected", lambda *_a: self.apply_profile())
        self.apply_profile()
        self.suggest_name()
        # consulta uma vez só; o que existe nas releases não depende da pasta nem do CFW escolhidos
        fetch_components(next((lib["path"] for lib in st["libs"] if lib["default"]), st["libs"][0]["path"]),
                         self.on_components)

    def needs(self):
        """[(nome do componente, rótulo, args para compilar, quanto demora)] do que falta para o perfil escolhido."""
        st, p = self.win.state, self.profile()
        out = []
        if not st["kernel_anywhere"] or (not st.get("kernel_current_anywhere", True) and self.new_kernel.get_active()):
            out.append(("kernel", "o kernel da VM", ["kernel"], "~10–20 min"))
        if not any(lib["overlay"] for lib in st["libs"]):
            out.append(("overlay", "o overlay comum (SDL, Mesa, gamepad)", ["overlay"], "~20–40 min, emulado"))
        if p and p["overlay_extra"] and not p["overlay_anywhere"]:
            out.append((p["overlay_extra"], f"o overlay do {p['name'].split(' (')[0]}", ["overlay", p["id"]],
                        "~20–60 min, emulado"))
        return out

    def steps(self):
        """Comandos do portbench que precisam rodar antes do create: [(args, título, detalhe)]."""
        out = []
        for name, what, build, took in self.needs():
            c = (self.comps or {}).get(name)
            av = c["available"] if c else None
            if av:
                args = ["baixar", name]
                note = f"{mb(av['size'])}, release {av['tag']}"
                if not av["current"]:
                    args.append("--mais-nova")
                    note += " (feita de outra revisão do portbench)"
                t = self.target()
                out.append((args + (["--pasta", t["path"]] if t else []), f"Baixar {what}", note))
            elif self.comps is not None:
                out.append((build, f"Compilar {what}", f"{'releases indisponíveis' if self.comps_why else 'sem versão para baixar'}; {took}, "
                                                           "precisa do setup --build"))
        return out

    def fill_prep(self):
        needs, st = self.needs(), self.win.state
        key = ([n[0] for n in needs], [(t, d) for _a, t, d in self.steps()], self.comps is None, self.comps_why)
        if key == self.prep_key:
            return                       # o validate() roda a cada tecla do nome; a lista só muda com isto
        self.prep_key = key
        for r in self.prep_rows:
            self.prep.remove(r)
        self.prep_rows = []
        if st["kernel_anywhere"] and not st.get("kernel_current_anywhere", True):
            self.new_kernel.set_subtitle("O que está no PC é de antes de mudanças que alguns CFWs precisam")
            self.prep_rows.append(self.new_kernel)
        if needs and self.comps is None:
            self.prep_rows.append(Adw.ActionRow(title="Vendo o que há para baixar…", icon_name="content-loading-symbolic"))
        for args, title, sub in self.steps():
            icon = "folder-download-symbolic" if args[0] == "baixar" else "system-run-symbolic"
            self.prep_rows.append(Adw.ActionRow(title=title, subtitle=sub, icon_name=icon))
        for r in self.prep_rows:
            self.prep.add(r)
        self.prep.set_description(f"Releases indisponíveis: {GLib.markup_escape_text(self.comps_why)}" if self.comps_why
                                  else "Vai para a pasta das VMs escolhida; só na primeira vez")
        self.prep.set_visible(bool(self.prep_rows))

    def on_components(self, comps, why):
        self.comps, self.comps_why = comps, why
        self.validate()

    def apply_profile(self):
        """Memória e 2º SD do perfil escolhido: a memória volta ao padrão do aparelho."""
        p = self.profile()
        if p is None:
            return
        self.fill_prep()
        self.ram.set_value(p.get("ram", 1024))
        self.ram.set_subtitle(f"Padrão do aparelho: {p.get('ram', 1024)} MB")
        has_sd2 = bool(p.get("sd2_fs"))
        self.sd2.set_visible(has_sd2)
        self.sd2.set_subtitle(f"Disco à parte, já formatado em {FS_NAMES.get(p['sd2_fs'], p['sd2_fs'])}" if has_sd2 else "")
        if not has_sd2:
            self.sd2.set_active(False)
        self.sd2_size.set_visible(has_sd2 and self.sd2.get_active())

    # ---- onde salvar
    def fill_where(self, select):
        self.where.set_model(Gtk.StringList.new([location_text(loc) for loc in self.locs]))
        self.where.set_selected(select)

    def add_folder(self, path):
        path = os.path.realpath(path)
        for i, loc in enumerate(self.locs):
            if loc["path"] == path:
                self.where.set_selected(i)
                return
        try:
            st = os.statvfs(path)
            free = st.f_bavail * st.f_frsize
        except OSError:
            free = 0
        fstype = next((d["fstype"] for d in self.win.state.get("drives", [])
                       if path == d["mount"] or path.startswith(d["mount"].rstrip("/") + "/")), "")
        self.locs.append({"path": path, "label": "Pasta escolhida", "free": free, "fstype": fstype,
                          "default": False, "new": True})
        self.fill_where(len(self.locs) - 1)

    def target(self):
        i = self.where.get_selected()
        return self.locs[i] if i != Gtk.INVALID_LIST_POSITION and i < len(self.locs) else None

    # ---- CFW e nome
    def profile(self):
        i = self.cfw.get_selected()
        return self.profiles[i] if i != Gtk.INVALID_LIST_POSITION and i < len(self.profiles) else None

    def suggest_name(self):
        p = self.profile()
        if p and not self.name_edited:
            base, n, name = p["id"], 2, p["id"]
            while name in self.taken:
                name, n = f"{base}-{n}", n + 1
            self.name.set_text(name)
            self.name_edited = False   # o set_text acima não conta como edição do usuário
        self.validate()

    def on_name_changed(self, _row):
        self.name_edited = True
        self.validate()

    # ---- imagem
    def choose_image(self):
        dlg = Gtk.FileDialog(title="Imagem oficial do CFW", modal=True)
        f = Gtk.FileFilter(name="Imagens de firmware (.img, .img.gz, .img.xz)")
        for pat in ("*.img", "*.IMG", "*.img.gz", "*.img.xz", "*.gz", "*.xz"):
            f.add_pattern(pat)
        store = Gio.ListStore.new(Gtk.FileFilter)
        store.append(f)
        dlg.set_filters(store)
        dlg.set_default_filter(f)

        def chosen(d, res):
            try:
                gfile = d.open_finish(res)
            except GLib.Error:
                return   # cancelado
            self.set_image(gfile.get_path())

        dlg.open(self.win, None, chosen)

    def set_image(self, path):
        self.path = path
        size = os.path.getsize(path)
        base = os.path.basename(path)
        self.img.set_subtitle(f"{GLib.markup_escape_text(base)} ({gb(size)})")
        low = base.lower()
        for i, p in enumerate(self.profiles):   # sugere o CFW pelo nome do arquivo
            if any(k in low for k in IMAGE_HINTS.get(p["id"], (p["id"],))):
                self.cfw.set_selected(i)
                break
        self.copy.set_active(False)
        self.place.set_active(False)
        self.copy_row.set_subtitle(f"A VM fica autocontida; ocupa {gb(size)} na pasta das VMs")
        self.validate()

    def image_inside_target(self):
        t = self.target()
        return bool(t and self.path) and os.path.realpath(self.path).startswith(t["path"] + os.sep)

    def validate(self):
        name = self.name.get_text().strip()
        is_img = bool(self.path) and not self.path.lower().endswith((".gz", ".xz"))
        self.how.set_visible(is_img and not self.image_inside_target())
        problems = []
        if not self.path:
            problems.append("Escolha a imagem oficial do CFW.")
        if not VM_NAME.match(name):
            problems.append("Nome: minúsculas, números e hífen (ex.: muos-teste).")
        elif name in RESERVED:
            problems.append(f"“{name}” é reservado.")
        elif name in self.taken:
            problems.append(f"Já existe uma VM “{name}”.")
        if self.how.get_visible() and not (self.copy.get_active() or self.place.get_active()):
            problems.append("Escolha se a imagem é copiada ou usada onde está.")
        info = []
        self.fill_prep()
        if self.needs() and self.comps is None:
            problems.append("Espere a consulta do que há para baixar.")
        if self.steps() and any(k in ("build", "baixar") for k in self.win.jobs.values()):
            problems.append("Já há componentes sendo baixados ou compilados (aba Console); espere terminar.")
        t = self.target()
        if location_problem(t):
            problems.append(location_problem(t))
        if t and t.get("new"):
            info.append(f"A pasta {home_short(t['path'])} é criada e passa a aparecer na lista.")
        if location_note(t):
            info.append(location_note(t))
        if self.path and not is_img:
            info.append("A imagem compactada será descompactada na pasta da VM (ocupa o tamanho descompactado; "
                        "o muOS tem ~8 GB).")
        if self.steps():
            info.append("Os componentes vêm antes da criação; se uma etapa falhar, a VM não é criada e dá para tentar de novo.")
        info.append("Se a pasta ainda não tiver o kernel e o overlay, eles são copiados de outra (~260 MB, uma vez).")
        info.append("O sistema pede autorização de administrador para preparar o disco da VM.")
        self.note.set_label("\n".join(problems + info))
        self.ok.set_sensitive(not problems)

    def create(self):
        p = self.profile()
        args = ["create", self.name.get_text().strip(), p["id"], self.path, "--pasta", self.target()["path"]]
        if self.how.get_visible():
            args.append("--copiar" if self.copy.get_active() else "--no-lugar")
        ram = int(self.ram.get_value())
        if ram != p.get("ram", 1024):
            args += ["--ram", str(ram)]
        if self.sd2.get_visible() and self.sd2.get_active():
            args += ["--sd2", ["4G", "8G", "16G", "32G"][self.sd2_size.get_selected()]]
        self.close()
        # baixar (ou compilar) o que falta e criar, em sequência (para no primeiro erro)
        plan = [(t, a) for a, t, _s in self.steps()]
        plan.append((f"Criar a VM {args[1]} e preparar o disco", args))
        rede = self.network.escolha()
        if rede:
            plan.append((f"Conectar a {rede}", ["rede", "conectar", rede, f"{args[1]}@{args[5]}"]))
        self.win.run_steps("create", args[1], f"Criando a VM {args[1]}", plan)


class ComponentsDialog(Adw.Dialog):
    """Componentes da VM: o kernel, o overlay comum e os extras de uma pasta das VMs: o que está nela, o que há para
    baixar e as ações, separadas, de atualizar o kernel e os overlays escolhidos."""

    def __init__(self, win, lib=None):
        super().__init__(title="Componentes da VM", content_width=620, content_height=640)
        self.win = win
        self.libs = win.state["libs"]
        self.comps, self.why, self.asked = None, "", 0
        self.rows = []
        page = Adw.PreferencesPage()

        self.g_lib = Adw.PreferencesGroup()
        self.where = Adw.ComboRow(title="Pasta das VMs", model=Gtk.StringList.new(
            [f"{lib_label(x, win.state.get('drives', []))} — {home_short(x['path'])}" for x in self.libs]))
        self.where.set_selected(next((i for i, x in enumerate(self.libs)
                                      if (x["path"] == lib if lib else x["default"])), 0))
        self.where.connect("notify::selected", lambda *_a: self.load())
        self.source = Adw.ActionRow(title="Releases")
        self.retry = Gtk.Button(label="Consultar de novo", valign=Gtk.Align.CENTER)
        self.retry.connect("clicked", lambda _b: self.load())
        self.source.add_suffix(self.retry)
        self.newest = Adw.SwitchRow(title="Aceitar a release mais nova", visible=False,
                                    subtitle="Nenhuma release é desta revisão do portbench; a mais nova costuma servir, "
                                             "mas pode faltar alguma mudança recente")
        self.newest.connect("notify::active", lambda *_a: self.fill())
        for r in (self.where, self.source, self.newest):
            self.g_lib.add(r)

        self.g_kernel = Adw.PreferencesGroup(title="Kernel", description="Vale no próximo boot de cada VM desta pasta.")
        self.btn_kernel = Gtk.Button(label="Atualizar kernel", valign=Gtk.Align.CENTER)
        self.btn_kernel.connect("clicked", lambda _b: self.go(["kernel"], "Atualizando o kernel"))
        self.g_kernel.set_header_suffix(self.btn_kernel)
        self.g_overlay = Adw.PreferencesGroup(title="Overlays")
        self.btn_overlay = Gtk.Button(label="Atualizar overlays", valign=Gtk.Align.CENTER)
        self.btn_overlay.connect("clicked", lambda _b: self.go(self.picked(), "Atualizando os overlays"))
        self.g_overlay.set_header_suffix(self.btn_overlay)
        for g in (self.g_lib, self.g_kernel, self.g_overlay):
            page.add(g)
        tv = Adw.ToolbarView(content=page)
        tv.add_top_bar(Adw.HeaderBar())
        self.set_child(tv)
        self.connect("closed", lambda _d: self.win.components_closed(self))
        self.load()

    def lib(self):
        return self.libs[min(self.where.get_selected(), len(self.libs) - 1)]["path"]

    def load(self):
        """Consulta de novo. A resposta de uma consulta antiga (outra pasta) é descartada."""
        self.asked += 1
        n = self.asked
        self.comps, self.why = None, ""
        self.fill()

        def done(comps, why):
            if n == self.asked:
                self.comps, self.why = comps, why
                self.fill()

        fetch_components(self.lib(), done)

    def usable(self, c):
        """Dá para instalar a versão nova deste componente?"""
        av = c["available"]
        return not c["current"] and bool(c["other_lib"] or (av and (av["current"] or (
            self.newest.get_active() and av["id"] != c["installed"]))))

    def describe(self, c):
        have = {None: "não instalado", "": "build local, sem versão registrada"}.get(
            c["installed"], "em dia" if c["current"] else "de antes de mudanças no repositório")
        av = c["available"]
        if c["current"]:
            new = ""
        elif c["other_lib"]:
            new = "cópia em outra pasta das VMs, sem baixar"
        elif av:
            new = f"{mb(av['size'])} na release {av['tag']}" + ("" if av["current"] else ", feita de outra revisão")
        else:
            new = "não deu para consultar as releases" if self.why else "sem versão para baixar"
        return f"{have} · {new}" if new else f"{have} ({c['installed']})"

    def fill(self):
        for g, r in self.rows:
            g.remove(r)
        self.rows, self.checks = [], {}
        loading = self.comps is None
        comps = list((self.comps or {}).values())
        self.source.set_subtitle("Consultando…" if loading else GLib.markup_escape_text(self.why) if self.why
                                 else "consultadas agora")
        self.retry.set_sensitive(not loading)
        self.newest.set_visible(any(c["available"] and not c["available"]["current"] and not c["current"]
                                    and not c["other_lib"] for c in comps))
        vms = [v for v in self.win.state["vms"] if v["lib"] == self.lib()]
        used = {v["profile"] for v in vms}
        for c in comps:
            can = self.usable(c)
            if c["type"] == "kernel":
                row, g = Adw.ActionRow(title="Kernel da VM"), self.g_kernel
            else:
                g = self.g_overlay
                title = ("Comum a todos os CFWs (SDL, Mesa, gamepad)" if c["type"] == "overlay"
                         else self.win.prof(c["profile"])["name"].split(" (")[0])
                check = Gtk.CheckButton(valign=Gtk.Align.CENTER, sensitive=can)
                # já marcado o que esta pasta usa: o comum e os extras dos CFWs das VMs dela ou já instalados
                check.set_active(can and (c["type"] == "overlay" or c["profile"] in used or c["installed"] is not None))
                check.connect("toggled", lambda *_a: self.buttons())
                row = Adw.ActionRow(title=GLib.markup_escape_text(title), activatable_widget=check)
                row.add_prefix(check)
                self.checks[c["name"]] = check
            row.set_subtitle(GLib.markup_escape_text(self.describe(c)))
            g.add(row)
            self.rows.append((g, row))
        wait = [v["id"] for v in vms if v.get("overlay_pending")]
        self.g_overlay.set_description(
            f"Falta aplicar ao disco de: {GLib.markup_escape_text(', '.join(wait))} (Atualizar a VM, com ela desligada)."
            if wait else "Depois de atualizar, cada VM desta pasta precisa de Atualizar a VM, com ela desligada.")
        self.buttons()

    def picked(self):
        return [n for n, b in self.checks.items() if b.get_active()]

    def buttons(self):
        free = not any(k in ("build", "baixar", "create") for k in self.win.jobs.values())
        k = (self.comps or {}).get("kernel")
        self.btn_kernel.set_sensitive(free and bool(k) and self.usable(k))
        self.btn_overlay.set_sensitive(free and bool(self.picked()))
        for b in (self.btn_kernel, self.btn_overlay):
            b.set_css_classes(["suggested-action"] if b.get_sensitive() else [])

    def go(self, names, title):
        args = ["baixar", *names, "--pasta", self.lib()] + (["--mais-nova"] if self.newest.get_active() else [])
        self.win.run_job("baixar", GERAL, args, title=title, steps=[f"{title} em {home_short(self.lib())}"])
        self.buttons()


GERAL = "_geral"   # terminal do Console para comandos que não são de uma VM (compilar, migrar)
JOB_TITLES = {"create": "Criando a VM", "provision": "Atualizando o disco da VM", "migrar": "Migrando as VMs",
              "build": "Compilando", "baixar": "Baixando componentes", "portmaster": "Instalando o PortMaster", "mover": "Movendo a VM",
              "sd2": "Criando o 2º cartão SD", "reboot": "Reiniciando a VM", "delete": "Apagando a VM"}
RUNDIR = os.path.join(os.environ.get("XDG_RUNTIME_DIR") or f"/tmp/portbench-{os.getuid()}", "portbench")


def fmt_elapsed(sec):
    sec = int(sec)
    return f"{sec // 3600}:{sec // 60 % 60:02d}:{sec % 60:02d}" if sec >= 3600 else f"{sec // 60}:{sec % 60:02d}"


class Job:
    """Um comando longo (criar, compilar, mover...) rodando no Console de uma VM ou no geral. Os scripts escrevem o
    progresso em <RUNDIR>/progresso-<chave> (lib/progress.sh): cmd (começou o comando seguinte da sequência),
    stage (etapa), pct (quanto da etapa) e admin (começou a etapa que pede autorização ao sistema)."""

    def __init__(self, kind, key, title, steps):
        self.kind, self.key, self.title = kind, key, title
        self.steps = steps or [title]          # um rótulo por comando da sequência
        self.criacao_iniciada = False
        self.step = -1                         # comando atual (pelas linhas "cmd")
        self.stage, self.pct, self.admin = "Começando…", None, False
        self.start = time.monotonic()
        self.stage_start = self.start
        self.pid = None
        self.code = None                       # código de saída, quando terminar
        self.cancelled = False
        self.dialog = None
        self.again = None                      # argumentos do run_job, para "Tentar de novo"
        os.makedirs(RUNDIR, exist_ok=True)
        self.path = os.path.join(RUNDIR, "progresso-" + re.sub(r"[^A-Za-z0-9_.-]", "_", key))
        open(self.path, "w").close()
        self.offset = 0

    def poll(self):
        """Lê as linhas novas do arquivo de progresso; True se algo mudou."""
        try:
            with open(self.path) as f:
                f.seek(self.offset)
                data = f.read()
                self.offset = f.tell()
        except OSError:
            return False
        changed = False
        for line in data.splitlines():
            kind, _, val = line.partition("\t")
            if kind == "cmd":
                if val == "create":
                    self.criacao_iniciada = True
                self.step = min(self.step + 1, len(self.steps) - 1)
                self.stage, self.pct, self.admin = "Começando…", None, False
            elif kind in ("stage", "admin"):
                self.stage, self.pct = val, None
                self.admin = self.admin or kind == "admin"
                self.stage_start = time.monotonic()
            elif kind == "pct" and val.isdigit():
                self.pct = min(int(val), 100)
            else:
                continue
            changed = True
        if self.step < 0 and changed:
            self.step = 0
        return changed

    def can_retry(self):
        """Falhou num ponto que dá para repetir: um download, ou a preparação antes de criar a VM (o create em si
        pode ter parado com a pasta da VM já criada; para ele há o "Tentar de novo" da própria VM)."""
        return bool(self.again) and self.code not in (None, 0) and (
            self.kind == "baixar" or (self.kind == "create" and not self.criacao_iniciada and max(self.step, 0) < len(self.steps) - 1))

    def close(self):
        try:
            os.unlink(self.path)
        except OSError:
            pass


class ProgressDialog(Adw.Dialog):
    """O que está acontecendo, como num instalador: etapas, barra, tempo, o terminal em "Detalhes" e, no fim,
    o resultado. Fechar (Em segundo plano) não para nada: a lista e a aba Console continuam mostrando o trabalho."""

    def __init__(self, win, job):
        super().__init__(title=job.title, content_width=560)
        self.win, self.job = win, job
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14, margin_top=12, margin_bottom=18,
                      margin_start=18, margin_end=18)
        self.steps_box = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        self.step_rows = []
        for label in job.steps:
            row = Adw.ActionRow(title=GLib.markup_escape_text(label))
            icon = Gtk.Stack()
            icon.add_named(Gtk.Image(icon_name="content-loading-symbolic", css_classes=["dim-label"]), "wait")
            icon.add_named(Gtk.Spinner(spinning=True), "run")
            icon.add_named(Gtk.Image(icon_name="object-select-symbolic", css_classes=["success"]), "ok")
            icon.add_named(Gtk.Image(icon_name="dialog-error-symbolic", css_classes=["error"]), "fail")
            row.add_prefix(icon)
            row.icon = icon
            self.steps_box.append(row)
            self.step_rows.append(row)
        box.append(self.steps_box)
        self.stage = Gtk.Label(wrap=True, xalign=0, css_classes=["heading"])
        self.bar = Gtk.ProgressBar(show_text=True)
        self.info = Gtk.Label(xalign=0, css_classes=["dim-label", "caption"], wrap=True)
        for w in (self.stage, self.bar, self.info):
            box.append(w)
        self.expander = Gtk.Expander(label="Detalhes (o terminal do comando)")
        self.term_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.term_box.set_size_request(-1, 220)
        self.expander.set_child(self.term_box)
        box.append(self.expander)

        self.btn_bg = Gtk.Button(label="Em segundo plano")
        self.btn_bg.connect("clicked", lambda _b: self.close())
        self.btn_cancel = Gtk.Button(label="Cancelar", css_classes=["destructive-action"])
        self.btn_cancel.connect("clicked", lambda _b: self.win.cancel_job(self.job.key))
        self.btn_close = Gtk.Button(label="Fechar", visible=False)
        self.btn_close.connect("clicked", lambda _b: self.close())
        self.btn_go = Gtk.Button(label="Ligar a VM", css_classes=["suggested-action"], visible=False)
        self.btn_go.connect("clicked", lambda _b: (self.close(), self.win.start(job.key)))
        # botões numa barra fixa embaixo: com os Detalhes abertos, o conteúdo rola e eles continuam à vista
        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END, margin_top=8, margin_bottom=8, margin_start=12,
                          margin_end=12)
        self.btn_retry = Gtk.Button(label="Tentar de novo", css_classes=["suggested-action"], visible=False)
        self.btn_retry.connect("clicked", lambda _b: self.retry())
        for b in (self.btn_cancel, self.btn_bg, self.btn_close, self.btn_retry, self.btn_go):
            buttons.append(b)
        header = Adw.HeaderBar(show_end_title_buttons=False)
        tv = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=box, propagate_natural_height=True),
                             bottom_bar_style=Adw.ToolbarStyle.RAISED)
        tv.add_top_bar(header)
        tv.add_bottom_bar(buttons)
        self.set_child(tv)
        self.connect("closed", lambda _d: self.win.dialog_closed(self.job))
        self.update()

    def retry(self):
        again = self.job.again
        self.close()
        # depois de a janela fechar e devolver o terminal ao Console
        GLib.timeout_add(300, lambda: (self.win.run_job(**again), GLib.SOURCE_REMOVE)[1])

    def attach_terminal(self, sw):
        self.term_box.append(sw)   # quem chama já o tirou da aba Console

    def detach_terminal(self):
        sw = self.term_box.get_first_child()
        if sw is not None:
            self.term_box.remove(sw)
        return sw

    def update(self):
        j = self.job
        now = time.monotonic()
        cur = max(j.step, 0)
        for i, row in enumerate(self.step_rows):
            if j.code is not None:
                state = "ok" if (j.code == 0 or i < cur) else ("fail" if i == cur else "wait")
            else:
                state = "ok" if i < cur else ("run" if i == cur else "wait")
            row.icon.set_visible_child_name(state)
        if j.code is None:
            self.btn_cancel.set_visible(not j.admin and j.kind not in ("reboot", "delete"))
            self.stage.set_label(j.stage)
            if j.pct is None:
                self.bar.pulse()
                self.bar.set_text("")
            else:
                self.bar.set_fraction(j.pct / 100)
                self.bar.set_text(f"{j.pct}%")
            total = f"Tempo: {fmt_elapsed(now - j.start)}"
            if len(j.steps) > 1:
                total = f"Etapa {cur + 1} de {len(j.steps)} · " + total
            self.info.set_label(total)
        else:
            self.btn_cancel.set_visible(False)
            self.btn_bg.set_visible(False)
            self.btn_close.set_visible(True)
            self.bar.set_text("")
            if j.code == 0:
                self.stage.set_label("Pronto")
                self.bar.set_fraction(1)
                self.info.set_label(f"Concluído em {fmt_elapsed(now - j.start)}.")
                self.btn_go.set_visible(j.kind in ("create", "provision") and j.key in self.win.rows)
                self.btn_close.set_css_classes([] if self.btn_go.get_visible() else ["suggested-action"])
            else:
                failed = j.steps[min(cur, len(j.steps) - 1)]
                what = "Cancelado" if j.cancelled else "Falhou"
                self.stage.set_label(f"{what}: {failed}" if len(j.steps) > 1 else what)
                self.bar.set_fraction(0)
                why = "" if j.cancelled else self.win.job_last_line(j.key)
                self.info.set_label((f"{why}\n" if why else "") +
                                    ("Parado a pedido. " if j.cancelled else f"Código {j.code}. ") +
                                    "Veja os detalhes abaixo.")
                self.btn_retry.set_visible(j.can_retry())
                self.expander.set_expanded(True)


class Window(Adw.ApplicationWindow):
    """Várias VMs podem ficar ligadas: cada uma tem a sua tela, o seu Console (serial) e o seu Shell (SSH);
    as abas mostram a VM selecionada na lista."""

    def __init__(self, app):
        super().__init__(application=app, title="portbench")
        self.set_default_size(1080, 700)
        self.state = None          # último `portbench json`
        self.sel = None            # VM selecionada
        self.rows = {}             # VM -> Adw.ActionRow da lista
        self.jobs = {}             # chave (VM ou GERAL) -> tipo do comando no Console: vm, create, provision, migrar, build
        self.job_info = {}         # chave -> Job (progresso; não para "vm", cuja tela já é o retorno)
        self.terms = {}            # chave -> Vte.Terminal do Console
        self.shells = {}           # VM -> Vte.Terminal do Shell
        self.shell_live = set()    # VMs com sessão SSH aberta
        self.shell_end = {}        # VM -> código de saída da última sessão SSH
        self.screens = {}          # VM -> {"bus", "conn", "watch", "session", "display"}
        self.stopping = set()      # VMs com um "portbench stop" em andamento
        self.closing = False
        self.refreshing = False
        self.snap_rows = []
        self.select_after = None   # VM a selecionar quando aparecer na lista
        self._banner = None        # ação do aviso do topo
        self.vm_fullscreen = False
        self.fullscreen_keys = set()    # códigos físicos dos atalhos pressionados, para ignorar a repetição

        self.toasts = Adw.ToastOverlay()
        self.split = split = Adw.NavigationSplitView()
        self.toasts.set_child(split)
        self.set_content(self.toasts)

        # ---- barra lateral: VMs, agrupadas por pasta ----
        self.list = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.list.connect("row-selected", self.on_select)
        self.list.set_sort_func(self.sort_rows)
        self.list.set_header_func(self.row_header)
        side_header = Adw.HeaderBar()
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Nova VM")
        add.connect("clicked", lambda _b: self.new_vm())
        side_header.pack_start(add)
        # há trabalho rodando com a janela de progresso fechada: reabre a mais recente
        self.btn_jobs = Gtk.Button(child=Gtk.Spinner(spinning=True), visible=False,
                                   tooltip_text="Trabalho em andamento: ver o progresso")
        self.btn_jobs.connect("clicked", lambda _b: self.show_progress())
        side_header.pack_start(self.btn_jobs)
        menu = Gio.Menu()
        menu.append("Preparar o portbench…", "win.setup")
        menu.append("Componentes da VM…", "win.components")
        menu.append("Adicionar pasta de VMs…", "win.lib-add")
        side_header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu"))
        self.components = None     # a janela Componentes da VM, se aberta
        act = Gio.SimpleAction.new("setup", None)
        act.connect("activate", lambda *_a: self.show_setup())
        self.add_action(act)
        act = Gio.SimpleAction.new("components", None)
        act.connect("activate", lambda *_a: self.show_components())
        self.add_action(act)
        act = Gio.SimpleAction.new("lib-add", None)
        act.connect("activate", lambda *_a: self.lib_add())
        self.add_action(act)
        side = Adw.ToolbarView()
        side.add_top_bar(side_header)
        self.networks = None
        redes = Gtk.Button(child=Adw.ButtonContent(icon_name="network-wired-symbolic", label="Redes"),
                           css_classes=["flat"], margin_start=6, margin_end=6, margin_bottom=6)
        redes.connect("clicked", self.show_networks)
        side.add_bottom_bar(redes)
        side.set_content(Gtk.ScrolledWindow(child=self.list, vexpand=True))
        split.set_sidebar(Adw.NavigationPage(title="portbench", child=side))

        # ---- conteúdo ----
        self.stack = Adw.ViewStack()
        header = Adw.HeaderBar()
        header.set_title_widget(Adw.ViewSwitcher(stack=self.stack, policy=Adw.ViewSwitcherPolicy.WIDE))
        self.btn_start = Gtk.Button(icon_name="media-playback-start-symbolic", tooltip_text="Ligar",
                                    css_classes=["suggested-action"])
        self.btn_power = Gtk.Button(icon_name="system-shutdown-symbolic",
                                    tooltip_text="Botão de energia (como no aparelho)")
        self.btn_stop = Gtk.Button(icon_name="media-playback-stop-symbolic",
                                   tooltip_text="Desligar pelo próprio CFW")
        self.btn_start.connect("clicked", lambda _b: self.start())
        self.btn_power.connect("clicked", lambda _b: self.power())
        self.btn_stop.connect("clicked", lambda _b: self.stop())
        for b in (self.btn_start, self.btn_power, self.btn_stop):
            header.pack_start(b)
        vm_menu = Gio.Menu()
        vm_menu.append("Instalar/atualizar o PortMaster", "win.portmaster")
        vm_menu.append("Adicionar 2º cartão SD…", "win.sd2")
        vm_menu.append("Mover para…", "win.move")
        vm_menu.append("Atualizar os arquivos do portbench no disco", "win.update")
        lifecycle = Gio.Menu()
        lifecycle.append("Reiniciar a VM", "win.reboot")
        lifecycle.append("Apagar a VM…", "win.delete")
        vm_menu.append_section(None, lifecycle)
        self.btn_vm_menu = Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=vm_menu,
                                          tooltip_text="Mais ações da VM")
        header.pack_end(self.btn_vm_menu)
        self.btn_fullscreen = Gtk.Button(icon_name="view-fullscreen-symbolic", tooltip_text="Tela cheia (F11)",
                                         sensitive=False)
        self.btn_fullscreen.connect("clicked", lambda _b: self.set_vm_fullscreen(True))
        header.pack_end(self.btn_fullscreen)
        # teclas: o teclado do PC como o controle do aparelho e os atalhos do CFW (sair do jogo...)
        self.keys_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin_top=12, margin_bottom=12,
                                margin_start=12, margin_end=12)
        self.keys_profile = None
        self.btn_keys = Gtk.MenuButton(icon_name="input-keyboard-symbolic", tooltip_text="Teclas e atalhos",
                                       popover=Gtk.Popover(child=Gtk.ScrolledWindow(
                                           child=self.keys_box, propagate_natural_height=True,
                                           propagate_natural_width=True, max_content_height=560,
                                           hscrollbar_policy=Gtk.PolicyType.NEVER)))
        header.pack_end(self.btn_keys)
        self.act_portmaster = Gio.SimpleAction.new("portmaster", None)
        self.act_portmaster.connect("activate", lambda *_a: self.portmaster())
        self.add_action(self.act_portmaster)
        self.act_sd2 = Gio.SimpleAction.new("sd2", None)
        self.act_sd2.connect("activate", lambda *_a: self.add_sd2())
        self.add_action(self.act_sd2)
        self.act_update = Gio.SimpleAction.new("update", None)
        self.act_update.connect("activate", lambda *_a: self.update_vm())
        self.add_action(self.act_update)
        self.act_move = Gio.SimpleAction.new("move", None)
        self.act_move.connect("activate", lambda *_a: self.move_vm())
        self.add_action(self.act_move)
        self.act_reboot = Gio.SimpleAction.new("reboot", None)
        self.act_reboot.connect("activate", lambda *_a: self.reboot_vm())
        self.add_action(self.act_reboot)
        self.act_delete = Gio.SimpleAction.new("delete", None)
        self.act_delete.connect("activate", lambda *_a: self.delete_vm())
        self.add_action(self.act_delete)
        self.banner = Adw.Banner()
        self.banner.connect("button-clicked", lambda _b: self.banner_action())
        self.content_toolbar = content = Adw.ToolbarView()
        content.add_top_bar(header)
        content.add_top_bar(self.banner)
        content.set_content(self.stack)
        self.content_page = Adw.NavigationPage(title="portbench", child=content)
        split.set_content(self.content_page)

        self.stack.add_titled_with_icon(self.build_screen(), "tela", "Tela", "video-display-symbolic")
        self.stack.add_titled_with_icon(self.build_shell(), "shell", "Shell", "utilities-terminal-symbolic")
        self.stack.add_titled_with_icon(self.build_console(), "console", "Console", "dialog-information-symbolic")
        self.stack.add_titled_with_icon(self.build_snapshots(), "snapshots", "Snapshots", "document-save-symbolic")
        self.stack.add_titled_with_icon(self.build_battery(), "bateria", "Bateria", "battery-good-symbolic")
        self.stack.connect("notify::visible-child-name", self.on_tab)

        # Captura antes do libmks. O GTK também consome a soltura das teclas tratadas neste controlador.
        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self.on_fullscreen_key)
        keys.connect("key-released", lambda _c, _v, code, _s: self.fullscreen_keys.discard(code))
        self.add_controller(keys)
        self.connect("notify::is-active", lambda w, _p: self.fullscreen_keys.clear() if not w.is_active() else None)
        self.connect("notify::fullscreened", self.on_window_fullscreen)
        self.connect("close-request", self.on_close)
        self.connect("notify::suspended", self.on_suspended)
        GLib.timeout_add_seconds(3, self.tick)
        self.refresh()

    # ------------------------------------------------------------------ páginas
    def build_screen(self):
        self.screen_stack = Gtk.Stack()
        self.status_page = Adw.StatusPage(icon_name="computer-symbolic")
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, halign=Gtk.Align.CENTER)
        self.native_group = Adw.PreferencesGroup()
        self.native_row = Adw.SwitchRow(title="Abrir o menu do CFW",
                                        subtitle="Desligado: autoteste e autorun do portbench", active=True)
        self.native_group.add(self.native_row)
        box.append(self.native_group)
        # tamanho da tela da VM (portbench resolucao): grava no vm.conf, vale no próximo boot
        self.res_group = Adw.PreferencesGroup()
        self.res_row = Adw.ComboRow(title="Tamanho da tela", subtitle="Fora o do aparelho, o CFW pode não se adaptar")
        self.res_choices, self._res_key, self._res_guard = [], None, False
        self.res_row.connect("notify::selected", self.on_res)
        self.res_group.add(self.res_row)
        self.network = redes_gui.Selecao()
        self.res_group.add(self.network)
        box.append(self.res_group)
        self.big_start = self.pill("Ligar", self.start)
        self.btn_retry = self.pill("Tentar de novo", self.retry)
        self.btn_new = self.pill("Nova VM", self.new_vm)
        self.btn_progress = self.pill("Ver o progresso", lambda: self.show_progress(self.sel))
        for b in (self.big_start, self.btn_retry, self.btn_new, self.btn_progress):
            box.append(b)
        self.status_page.set_child(box)
        self.screen_stack.add_named(self.status_page, "status")
        self.display_holder = Gtk.Box(hexpand=True, vexpand=True)
        self.screen_stack.add_named(self.display_holder, "display")
        overlay = Gtk.Overlay(child=self.screen_stack)
        leave = Gtk.Button(label="Sair da tela cheia (F11 ou F12)", css_classes=["pill"])
        leave.connect("clicked", lambda _b: self.set_vm_fullscreen(False))
        self.fullscreen_bar = Gtk.Revealer(child=leave, halign=Gtk.Align.CENTER, valign=Gtk.Align.START,
                                          margin_top=10, visible=False,
                                          transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        overlay.add_overlay(self.fullscreen_bar)
        pointer = Gtk.EventControllerMotion()
        pointer.connect("enter", self.on_screen_pointer)
        pointer.connect("motion", self.on_screen_pointer)
        pointer.connect("leave", lambda _c: self.fullscreen_bar.set_reveal_child(False))
        overlay.add_controller(pointer)
        return overlay

    def on_screen_pointer(self, _controller, _x, y):
        if self.vm_fullscreen:
            self.fullscreen_bar.set_reveal_child(y < 64)

    def set_vm_fullscreen(self, active):
        if self.vm_fullscreen == active:
            return False
        display = self.display_holder.get_first_child()
        on_screen = self.stack.get_visible_child_name() == "tela"
        if active and (not on_screen or display is None):
            return False
        self.vm_fullscreen = active
        # Mantém o mesmo display do libmks no contêiner ao mudar a apresentação da janela.
        if active:
            self.split.set_show_content(True)
        self.split.set_collapsed(active)
        self.content_toolbar.set_reveal_top_bars(not active)
        self.fullscreen_bar.set_reveal_child(False)
        self.fullscreen_bar.set_visible(active)
        if active:
            self.fullscreen()
        else:
            self.unfullscreen()
        if display is not None and on_screen:
            display.grab_focus()
        return True

    def on_fullscreen_key(self, _controller, key, code, modifiers):
        if code in self.fullscreen_keys:
            return True
        if self.get_visible_dialog() or modifiers & Gtk.accelerator_get_default_mod_mask():
            return False
        if key == Gdk.KEY_F11:
            handled = self.set_vm_fullscreen(not self.vm_fullscreen)
        elif key == Gdk.KEY_F12:
            handled = self.set_vm_fullscreen(False)
        else:
            return False
        if handled:
            self.fullscreen_keys.add(code)
        return handled

    def on_window_fullscreen(self, window, _prop):
        if self.vm_fullscreen and not window.is_fullscreen():
            self.set_vm_fullscreen(False)

    RES_PRESETS = ["320x240", "480x320", "640x480", "720x480", "720x720", "960x544", "1024x768", "1280x720",
                   "1280x960", "1920x1080"]

    def fill_res(self, v, p):
        """Opções de tamanho: a do aparelho (perfil) primeiro, depois as comuns e a atual, se for outra."""
        dev = p.get("res") or "640x480"
        cur = v.get("res") or dev
        key = (v["id"], dev, cur)
        if key == self._res_key:
            return                       # o refresh a cada 3 s não mexe na lista enquanto ela está aberta
        self._res_key = key
        area = lambda r: int(r.split("x")[0]) * int(r.split("x")[1])
        rest = sorted({r for r in self.RES_PRESETS + [cur] if r != dev}, key=area)
        self.res_choices = [dev] + rest
        labels = [f"{dev} (do aparelho)"] + rest
        self._res_guard = True
        self.res_row.set_model(Gtk.StringList.new(labels))
        self.res_row.set_selected(self.res_choices.index(cur))
        self._res_guard = False

    def on_res(self, row, _pspec):
        v = self.vm()
        if self._res_guard or v is None or not self.res_choices:
            return
        new = self.res_choices[row.get_selected()]
        dev = self.res_choices[0]
        if new == (v.get("res") or dev):
            return
        portbench(["resolucao", v["id"], "perfil" if new == dev else new],
                  lambda ok, out: (self.toast(last_line(out)), self.refresh()))

    @staticmethod
    def pill(label, cb):
        b = Gtk.Button(label=label, halign=Gtk.Align.CENTER, css_classes=["pill", "suggested-action"])
        b.connect("clicked", lambda _b: cb())
        return b

    def build_shell(self):
        self.shell_stack = Gtk.Stack()
        self.shell_status = Adw.StatusPage(icon_name="utilities-terminal-symbolic", title="Shell da VM")
        self.btn_shell = self.pill("Abrir shell", self.open_shell)
        self.shell_status.set_child(self.btn_shell)
        self.shell_stack.add_named(self.shell_status, "status")
        return self.shell_stack

    def build_console(self):
        self.console_stack = Gtk.Stack()
        self.console_status = Adw.StatusPage(icon_name="dialog-information-symbolic", title="Console",
                                             description="O console serial da VM (boot do CFW) e os comandos longos "
                                                         "(criar, compilar) aparecem aqui.")
        self.console_progress = self.pill("Ver o progresso", lambda: self.show_progress(self.sel))
        self.console_progress.set_visible(False)
        self.console_status.set_child(self.console_progress)
        self.console_stack.add_named(self.console_status, "status")
        return self.console_stack

    def build_snapshots(self):
        page = Adw.PreferencesPage()
        self.snap_group = Adw.PreferencesGroup(title="Estados guardados",
                                               description="Voltar e guardar só com a VM desligada.")
        new = Adw.PreferencesGroup(title="Guardar o estado atual")
        self.snap_entry = Adw.EntryRow(title="Nome (ex.: com-portmaster)")
        save = Gtk.Button(label="Guardar", valign=Gtk.Align.CENTER, css_classes=["suggested-action"])
        save.connect("clicked", lambda _b: self.snapshot_save())
        self.snap_entry.add_suffix(save)
        self.snap_entry.connect("entry-activated", lambda _e: self.snapshot_save())
        new.add(self.snap_entry)
        page.add(self.snap_group)
        page.add(new)
        self.snap_page = page
        return page

    def build_battery(self):
        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup(title="Bateria virtual",
                                     description="O CFW e os ports a veem em /sys/class/power_supply. "
                                                 "Só com a VM ligada.")
        self.bat_level = Adw.SpinRow.new_with_range(0, 100, 1)
        self.bat_level.set_title("Carga (%)")
        self.bat_level.set_value(80)
        apply = Gtk.Button(label="Aplicar", valign=Gtk.Align.CENTER)
        apply.connect("clicked", lambda _b: self.battery([str(int(self.bat_level.get_value()))]))
        self.bat_level.add_suffix(apply)
        self.bat_charger = Adw.SwitchRow(title="Carregador ligado")
        self.bat_charger.connect("notify::active", self.on_charger)
        self.bat_status = Adw.ActionRow(title="Estado", subtitle="—")
        read = Gtk.Button(icon_name="view-refresh-symbolic", valign=Gtk.Align.CENTER, tooltip_text="Ler de novo")
        read.connect("clicked", lambda _b: self.battery([]))
        self.bat_status.add_suffix(read)
        for r in (self.bat_level, self.bat_charger, self.bat_status):
            group.add(r)
        page.add(group)
        self.bat_page = page
        self._charger_guard = False
        return page

    # ------------------------------------------------------------------ estado
    def tick(self):
        self.refresh()
        return GLib.SOURCE_CONTINUE

    def show_networks(self, *_):
        self.networks = redes_gui.Painel(self, portbench)
        self.networks.connect("closed", lambda *_: setattr(self, "networks", None))
        self.networks.present(self)

    def refresh(self):
        if self.refreshing:
            return
        self.refreshing = True

        def done(ok, out):
            self.refreshing = False
            if not ok:
                return
            try:
                self.state = json.loads(out)
            except ValueError:
                return
            if self.networks:
                self.networks.atualizar(self.state)
            self.update_list()
            self.sync_screens()
            self.update_view()

        portbench(["json", "--redes"], done, merge=False)   # só stdout: avisos vão para o stderr

    def vm(self, name=None):
        name = name or self.sel
        return next((v for v in (self.state or {}).get("vms", []) if v["id"] == name), None)

    def prof(self, pid):
        return next((p for p in self.state["profiles"] if p["id"] == pid),
                    {"id": pid, "name": pid, "ssh": False, "native": False, "battery": False,
                     "overlay_extra": "", "overlay_anywhere": True})

    def lib(self, path):
        return next((lib for lib in self.state["libs"] if lib["path"] == path), None)

    def running_vms(self):
        return [v for v in (self.state or {}).get("vms", []) if v["running"]]

    def lib_index(self, path):
        return next((i for i, lib in enumerate(self.state["libs"]) if lib["path"] == path), 99)

    def sort_rows(self, a, b):
        ka, kb = (self.lib_index(a.lib), a.vm), (self.lib_index(b.lib), b.vm)
        return (ka > kb) - (ka < kb)

    def row_header(self, row, before):
        if before is not None and before.lib == row.lib:
            row.set_header(None)
            return
        lib = self.lib(row.lib)
        text = (f"{lib_label(lib, self.state.get('drives', []))} · {gb(lib['free'])} livres"
                f"{' · ' + FS_NAMES.get(lib.get('fstype'), '') if lib.get('fstype') in ('exfat', 'ntfs3', 'fuseblk') else ''}"
                if lib else row.lib)
        label = Gtk.Label(label=text, xalign=0, css_classes=["caption-heading", "dim-label"],
                          margin_start=18, margin_top=12 if before else 6, margin_bottom=4,
                          tooltip_text=row.lib)
        row.set_header(label)

    def update_list(self):
        names = {v["id"] for v in self.state["vms"]}
        for name in list(self.rows):
            if name not in names:
                self.list.remove(self.rows.pop(name))
                if self.sel == name:
                    self.sel = None
        for v in self.state["vms"]:
            row = self.rows.get(v["id"])
            if row is None:
                row = Adw.ActionRow(title=v["name"])   # a lista já separa por pasta
                row.dot = Gtk.Image(icon_name="media-record-symbolic")
                row.add_prefix(row.dot)
                row.vm = v["id"]
                row.lib = v["lib"]   # antes do append: ele já chama a ordenação e o cabeçalho
                self.rows[v["id"]] = row
                self.list.append(row)
            row.lib = v["lib"]
            if v["running"]:
                sub, ok = "ligada", True
            elif v["id"] in self.jobs:
                j = self.job_info.get(v["id"])
                sub, ok = (self.job_summary(j) if j else "trabalhando…"), None
            elif v["disk"]:
                sub, ok = f"desligada · {mb(v['used'] or 0)}", None
            else:
                sub, ok = "criação incompleta", None
            pname = self.prof(v["profile"])["name"]
            row.set_subtitle(GLib.markup_escape_text(f"{pname}\n{sub}"))
            row.dot.set_css_classes(["success"] if ok else ["dim-label"])
        self.list.invalidate_sort()
        self.list.invalidate_headers()
        want = self.select_after if self.select_after in self.rows else None
        if want:
            self.select_after = None
            self.list.select_row(self.rows[want])
        elif self.sel is None and self.state["vms"]:
            run = self.running_vms()
            first = run[0] if run else self.state["vms"][0]
            self.list.select_row(self.rows[first["id"]])

    def update_banner(self):
        st = self.state
        self._banner = None
        button = None
        v = self.vm()
        has_overlay = any(lib["overlay"] for lib in st["libs"])
        if st["legacy"]:
            title, button, self._banner = "Há VMs no formato antigo (pasta build/).", "Migrar", "migrar"
        elif not st["kernel_anywhere"] or not has_overlay:
            falta = " e ".join(n for n, ok in (("o kernel", st["kernel_anywhere"]), ("o overlay", has_overlay)) if not ok)
            title = f"Falta {falta} para ligar as VMs. Prepare a bancada para começar."
            button, self._banner = "Preparar", "setup"
        elif not st.get("kernel_current_anywhere", True):
            title = "O kernel é de antes de mudanças que alguns CFWs precisam."
            button, self._banner = "Atualizar o kernel", "components"
        elif v and v["disk"] and not v["overlay_ok"]:
            p = self.prof(v["profile"])
            if p["overlay_anywhere"]:
                title = f"A pasta de {v['id']} ainda não tem todo o overlay; atualizar a VM copia o que falta."
                button, self._banner = "Atualizar a VM", "provision"
            else:
                title = f"Falta o overlay do {p['name'].split(' (')[0]}: sem ele, {v['id']} liga sem gráfico."
                button, self._banner = "Baixar componentes", "components"
        elif v and v["disk"] and not self.jobs.get(v["id"]) and (
                v.get("provision_current") is not True or v.get("overlay_pending")):
            if v.get("overlay_pending"):
                # baixado ou compilado para a pasta das VMs, mas o disco desta VM ainda tem o anterior
                title = (f"O gráfico novo ({', '.join(v['overlay_pending'])}) já está na pasta das VMs, mas falta "
                         f"aplicá-lo ao disco de {v['id']}" + (" (desligue-a antes)." if v["running"] else "."))
            elif v.get("provision_current") is False:
                title = (f"Os arquivos do portbench em {v['id']} são de antes de mudanças no repositório "
                         "(correções do perfil, scripts da VM).")
            else:
                title = f"Os arquivos do portbench em {v['id']} foram instalados por uma versão antiga do portbench."
            button, self._banner = "Atualizar a VM", "update"
        elif v and v.get("kernel_next_boot"):
            title, self._banner = f"O kernel foi atualizado: {v['id']} passa a usá-lo no próximo boot.", "info"
        elif st["warning"]:
            title, self._banner = st["warning"], "info"
        if self._banner:
            self.banner.set_title(GLib.markup_escape_text(title))
            self.banner.set_button_label(button)
        self.banner.set_revealed(self._banner is not None)

    def banner_action(self):
        v = self.vm()
        if self._banner == "migrar":
            if self.running_vms():
                self.toast("Desligue as VMs antes de migrar")
                return
            self.run_job("migrar", GERAL, ["migrar"], title="Migrando as VMs do formato antigo")
        elif self._banner == "components":
            self.show_components(v["lib"] if v else None)
        elif self._banner == "setup":
            self.show_setup()
        elif self._banner == "provision" and v:
            self.run_job("provision", v["id"], ["provision", v["id"]], title=f"Atualizando {v['id']}",
                         steps=["Copiar o que falta para o disco da VM"])
        elif self._banner == "update" and v:
            self.update_vm()

    def fill_keys(self, profile):
        """Monta o conteúdo do botão de teclas para o perfil (só quando ele muda)."""
        if profile == self.keys_profile:
            return
        self.keys_profile = profile
        while (c := self.keys_box.get_first_child()) is not None:
            self.keys_box.remove(c)

        def table(title, rows, note=None):
            self.keys_box.append(Gtk.Label(label=title, xalign=0, css_classes=["heading"]))
            if note:
                self.keys_box.append(Gtk.Label(label=note, xalign=0, wrap=True, max_width_chars=48,
                                               css_classes=["dim-label", "caption"]))
            grid = Gtk.Grid(column_spacing=18, row_spacing=4)
            for i, (a, b) in enumerate(rows):
                grid.attach(Gtk.Label(label=a, xalign=0, css_classes=["monospace"] if title.startswith("Controle") else []),
                            0, i, 1, 1)
                grid.attach(Gtk.Label(label=b, xalign=0, wrap=True, max_width_chars=34,
                                      css_classes=[] if title.startswith("Controle") else ["monospace"]), 1, i, 1, 1)
            self.keys_box.append(grid)

        table("Atalhos do portbench", [("Alternar tela cheia", "F11"), ("Sair da tela cheia", "F12")])
        cuts = read_shortcuts(profile) if profile else []
        if cuts:
            name = self.prof(profile)["name"].split(" (")[0]
            table(f"Atalhos do {name}", cuts)
        table("Controle (teclado do PC → botão)", read_keymap(),
              "Clique na tela da VM antes. Para mudar: keymap.conf na pasta do portbench dentro da VM.")

    def update_view(self):
        st = self.state
        self.update_banner()
        v = self.vm()
        self.update_console(v)
        self.update_shell(v)
        if v is None:
            self.content_page.set_title("portbench")
            for a in (self.act_portmaster, self.act_sd2, self.act_move, self.act_update, self.act_reboot, self.act_delete):
                a.set_enabled(False)
            for b in (self.btn_start, self.btn_stop, self.btn_power):
                b.set_sensitive(False)
            self.show_display(None)
            self.status_page.set_title("Nenhuma VM")
            self.status_page.set_description("Crie uma a partir da imagem oficial do CFW.")
            self.native_group.set_visible(False)
            self.res_group.set_visible(False)
            self.big_start.set_visible(False)
            self.btn_retry.set_visible(False)
            self.btn_new.set_visible(True)
            self.btn_progress.set_visible(False)
            self.snap_page.set_sensitive(False)
            self.bat_page.set_sensitive(False)
            return
        p = self.prof(v["profile"])
        self.fill_keys(v["profile"])
        self.content_page.set_title(v["id"])   # knulli@pc quando o nome se repete em outra pasta
        mine = self.jobs.get(v["id"])
        restarting = f"{v['id']}/reboot" in self.jobs
        can_start = v["disk"] and not v["running"] and not mine and not restarting and st["kernel_anywhere"]
        self.btn_start.set_sensitive(can_start)
        self.btn_stop.set_sensitive(v["running"] and not restarting)
        self.btn_stop.set_tooltip_text("Forçar o desligamento" if v["id"] in self.stopping
                                       else "Desligar pelo próprio CFW")
        self.btn_power.set_sensitive(v["running"] and not restarting)
        self.act_portmaster.set_enabled(v.get("ssh_ativo", False) and not restarting and p.get("portmaster", False) and
                                        f"{v['id']}/portmaster" not in self.jobs)
        idle = not v["running"] and not any(k == v["id"] or k.startswith(v["id"] + "/") for k in self.jobs)
        self.act_sd2.set_enabled(idle and v["disk"] and bool(p.get("sd2_fs")) and not v.get("sd2"))
        self.act_move.set_enabled(idle and v["disk"])
        self.act_update.set_enabled(idle and v["disk"])
        self.act_reboot.set_enabled(v["running"] and v.get("ssh_ativo", False) and v["id"] not in self.stopping and
                                    not any(k.startswith(v["id"] + "/") for k in self.jobs))
        self.act_delete.set_enabled(idle and v["id"] not in self.stopping)
        self.btn_new.set_visible(False)

        scr = self.screens.get(v["id"])
        if v["running"] and scr and scr.get("screen") is not None:
            self.show_display(v["id"])
        else:
            self.show_display(None)
            off = v["disk"] and not v["running"]
            self.native_group.set_visible(off and p["native"] and not mine)
            self.res_group.set_visible(off and not mine)
            self.network.atualizar(self.state, v, self)
            self.fill_res(v, p)
            self.big_start.set_visible(off and not mine)
            self.big_start.set_sensitive(can_start)
            self.btn_retry.set_visible(not v["disk"] and not mine)
            self.btn_progress.set_visible(v["id"] in self.job_info)
            self.btn_retry.set_sensitive(not mine and v["image_ok"])
            if mine == "vm" or (v["running"] and v["bus"]):
                title, desc = "Ligando…", ("A tela aparece quando o QEMU a publicar. "
                                           "O boot do CFW está na aba Console.")
            elif mine:
                j = self.job_info.get(v["id"])
                title = j.title if j else "Trabalhando…"
                desc = GLib.markup_escape_text(self.job_summary(j)) if j else "Acompanhe na aba Console."
            elif v["running"]:
                title, desc = ("Ligada fora da interface",
                               "Esta VM foi ligada pelo terminal, com a janela do próprio QEMU. "
                               "Para ver a tela aqui, desligue e ligue por esta janela.")
            elif not v["disk"]:
                title = "Criação incompleta"
                desc = ("A imagem está pronta, mas a preparação do disco ainda não terminou."
                        if v["image_ok"] else
                        f"A imagem de origem não está acessível:\n{GLib.markup_escape_text(v['image'] or '?')}")
            elif not st["kernel_anywhere"]:
                title, desc = "Desligada", "Falta o kernel (aviso acima)."
            else:
                where = self.lib(v["lib"])
                ssh = f"\nSSH: 127.0.0.1:{v['ssh_port']}" if v.get("ssh_port") else ""
                title = "Desligada"
                hw = f"\nMemória: {v.get('ram') or p.get('ram', 1024)} MB" + (" · 2º SD" if v.get("sd2") else "")
                desc = GLib.markup_escape_text(
                    f"{p['name']}\n{lib_label(where, st.get('drives', [])) if where else ''}: {v['lib']}{hw}{ssh}")
            self.status_page.set_title(title)
            self.status_page.set_description(desc)

        # snapshots
        for r in self.snap_rows:
            self.snap_group.remove(r)
        self.snap_rows = []
        off = v["disk"] and not v["running"]
        for s in v["snapshots"]:
            when = time.strftime("%d/%m/%Y %H:%M", time.localtime(s["date"])) if s.get("date") else ""
            row = Adw.ActionRow(title=GLib.markup_escape_text(s["name"]), subtitle=when)
            back = Gtk.Button(label="Voltar", valign=Gtk.Align.CENTER, sensitive=off)
            back.connect("clicked", lambda _b, n=s["name"]: self.snapshot_restore(n))
            row.add_suffix(back)
            self.snap_group.add(row)
            self.snap_rows.append(row)
        if not v["snapshots"]:
            empty = Adw.ActionRow(title="Nenhum estado guardado")
            self.snap_group.add(empty)
            self.snap_rows.append(empty)
        self.snap_page.set_sensitive(v["disk"])
        self.snap_entry.set_sensitive(off)
        self.bat_page.set_sensitive(v.get("ssh_ativo", False) and p["battery"])

    def on_select(self, _list, row):
        if row is None:
            return
        if self.sel != row.vm:
            self.set_vm_fullscreen(False)
        self.sel = row.vm
        if self.state:
            self.update_view()
            self.on_tab()

    # ------------------------------------------------------------------ tela (libmks), uma por VM
    def sync_screens(self):
        """Conecta a tela de cada VM ligada com barramento próprio; solta as das que desligaram."""
        live = {v["id"]: v["bus"] for v in self.state["vms"] if v["running"] and v["bus"]}
        for name in list(self.screens):
            if name not in live or self.screens[name]["bus"] != live[name]:
                self.drop_screen(name)
        for name, bus in live.items():
            if name not in self.screens:
                self.connect_screen(name, bus)

    def connect_screen(self, name, bus):
        entry = {"bus": bus, "conn": None, "watch": 0, "session": None, "display": None}
        self.screens[name] = entry
        flags = Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION

        def connected(_o, res):
            if self.screens.get(name) is not entry:
                return
            try:
                entry["conn"] = Gio.DBusConnection.new_for_address_finish(res)
            except GLib.Error:
                self.screens.pop(name, None)   # o barramento ainda não aceita conexões: tenta no próximo ciclo
                return
            entry["watch"] = Gio.bus_watch_name_on_connection(
                entry["conn"], "org.qemu", Gio.BusNameWatcherFlags.NONE,
                lambda conn, *_a: self.qemu_appeared(name, entry, conn),
                lambda *_a: self.qemu_vanished(name, entry))

        Gio.DBusConnection.new_for_address(f"unix:path={bus}", flags, None, None, connected)

    def qemu_appeared(self, name, entry, conn):
        def got(_o, res):
            if self.screens.get(name) is not entry:
                return
            try:
                session = Mks.Session.new_for_connection_finish(res)
            except GLib.Error as e:
                self.toast(f"Tela de {name}: não conectou ({e.message})")
                return
            screen = session.ref_screen()
            if screen is None:
                return
            entry["session"] = session   # manter a sessão viva
            entry["screen"] = screen     # o Mks.Display é criado quando a tela aparece (show_display)
            if self.state:
                self.update_view()
            if self.sel == name and self.stack.get_visible_child_name() == "tela" and entry["display"] is not None:
                entry["display"].grab_focus()

        Mks.Session.new_for_connection(conn, GLib.PRIORITY_DEFAULT, None, got)

    # A tela de uma VM só fica ligada ao QEMU enquanto está à vista. O QEMU espera cada ouvinte confirmar o quadro
    # antes de seguir, e um Mks.Display escondido (outra VM selecionada, outra aba, janela minimizada) não desenha nem
    # confirma: a imagem da VM travava para todos (o portbench tela via quadros velhos). Escondido, o Mks.Display é
    # descartado (o ouvinte dele no QEMU sai junto); ao aparecer, um novo se liga à tela.
    def make_display(self, entry):
        d = Mks.Display(hexpand=True, vexpand=True)
        d.set_auto_resize(False)   # o portbench fixa a resolução do aparelho
        d.set_screen(entry["screen"])
        d.connect("unmap", lambda _d, e=entry: GLib.idle_add(self.release_display, e, _d))
        entry["display"] = d
        return d

    def release_display(self, entry, d):
        """Descarta o Mks.Display que saiu de vista (se ainda for o da VM e continuar escondido)."""
        if entry.get("display") is d and not d.get_mapped():
            if d.get_parent() is not None:
                d.get_parent().remove(d)
            entry["display"] = None
            d.run_dispose()
        return GLib.SOURCE_REMOVE

    def on_suspended(self, *_a):
        """Janela minimizada: descarta as telas; ao voltar, a da VM selecionada se liga de novo."""
        if self.props.suspended:
            for entry in self.screens.values():
                d = entry.get("display")
                if d is not None:
                    if d.get_parent() is not None:
                        d.get_parent().remove(d)
                    entry["display"] = None
                    d.run_dispose()
        if self.state:
            self.update_view()

    def qemu_vanished(self, name, entry):
        if self.screens.get(name) is entry:
            self.hide_display(entry)
            if entry.get("display") is not None:
                entry["display"].run_dispose()
            entry["display"] = entry["session"] = entry["screen"] = None
            if self.state:
                self.update_view()

    def drop_screen(self, name):
        entry = self.screens.pop(name, None)
        if not entry:
            return
        self.hide_display(entry)
        if entry["watch"]:
            Gio.bus_unwatch_name(entry["watch"])
        if entry["conn"] is not None:
            entry["conn"].close(None, None, None)

    def hide_display(self, entry):
        d = entry.get("display")
        if d is not None and d.get_parent() is self.display_holder:
            self.display_holder.remove(d)

    def show_display(self, name):
        """Mostra a tela da VM <name> (ou a página de status, com None)."""
        entry = self.screens.get(name) if name else None
        has_screen = entry is not None and entry.get("screen") is not None
        on_screen = self.stack.get_visible_child_name() == "tela"
        if not has_screen or not on_screen:
            self.set_vm_fullscreen(False)
        want = None
        # só cria (e liga ao QEMU) se for aparecer de fato: aba Tela aberta e janela não minimizada. Criada escondida,
        # ela nunca receberia o unmap que a descarta e seguraria a imagem da VM
        if has_screen and on_screen and not self.props.suspended:
            want = entry["display"] or self.make_display(entry)
        child = self.display_holder.get_first_child()
        if child is not None and child is not want:
            self.display_holder.remove(child)
            # a que saiu é descartada já (se já estava escondida, o unmap não vem e ela seguiria ligada ao QEMU)
            for e in self.screens.values():
                if e.get("display") is child:
                    e["display"] = None
                    child.run_dispose()
        if want is not None and want.get_parent() is None:
            self.display_holder.append(want)
        self.screen_stack.set_visible_child_name("display" if want is not None else "status")
        self.btn_fullscreen.set_sensitive(want is not None)

    # ------------------------------------------------------------------ Console (serial e comandos longos)
    def term_for(self, key):
        t = self.terms.get(key)
        if t is None:
            t = Vte.Terminal(vexpand=True, hexpand=True, scrollback_lines=20000)
            t.connect("child-exited", lambda term, status, k=key: self.on_job_exited(k, status))
            self.terms[key] = t
            self.console_stack.add_named(Gtk.ScrolledWindow(child=t), key)
        return t

    def console_key(self, v):
        """O terminal do Console a mostrar: um comando auxiliar da VM rodando (ex.: <vm>/portmaster), o da VM
        selecionada (serial) ou, sem nenhum, o dos comandos gerais."""
        if v is not None:
            aux = next((k for k in self.jobs if k.startswith(v["id"] + "/")), None)
            if aux:
                return aux
        if v is not None and v["id"] in self.terms:
            return v["id"]
        return GERAL if GERAL in self.terms else None

    def update_console(self, v):
        key = self.console_key(v)
        j = self.job_info.get(key) if key else None
        in_dialog = j is not None and j.dialog is not None
        self.console_progress.set_visible(in_dialog)
        if in_dialog:
            self.console_status.set_description("O terminal deste comando está na janela de progresso (Detalhes).")
        else:
            self.console_status.set_description("O console serial da VM (boot do CFW) e os comandos longos "
                                                "(criar, compilar) aparecem aqui.")
        if key and not in_dialog and self.console_stack.get_child_by_name(key) is None:
            self.console_stack.add_named(self.terms[key].get_parent(), key)
        self.console_stack.set_visible_child_name(key if key and not in_dialog else "status")

    def run_steps(self, kind, key, title, steps):
        """Uma sequência de comandos do portbench (passos: [(rótulo, args)]), um depois do outro, parando no
        primeiro erro, com a janela de progresso mostrando cada um como uma etapa."""
        if len(steps) == 1:
            return self.run_job(kind, key, steps[0][1], title=title, steps=[steps[0][0]])
        chain = " && ".join(shlex.join([PORTBENCH, *a]) for _l, a in steps)
        return self.run_job(kind, key, ["sh", "-c", chain], raw=True, title=title, steps=[lb for lb, _a in steps])

    def run_job(self, kind, key, args, raw=False, title=None, steps=None):
        """Roda um comando no Console de <key> (uma VM ou GERAL). kind: vm, create, provision, migrar, build...
        Menos para "vm" (a tela já mostra o que acontece), abre a janela de progresso."""
        if key in self.jobs:
            self.toast("Já há um comando rodando para esta VM (aba Console)")
            return False
        admin = kind in ("create", "provision", "sd2")
        if admin and not GLib.find_program_in_path("pkexec"):
            self.toast("Para usar o diálogo de autorização, instale o pacote polkit com ./portbench setup.")
            return False
        argv = args if raw else [PORTBENCH, *args]
        t = self.term_for(key)
        t.reset(True, True)
        t.feed(f"$ {' '.join(argv)}\r\n\r\n".encode())
        if kind == "vm":
            argv = [sys.executable, "-I", os.path.join(ROOT, "lib", "console_vm.py"), *argv]
        self.jobs[key] = kind
        env = None
        if kind != "vm":
            job = Job(kind, key, title or JOB_TITLES.get(kind, "Trabalhando"), steps)
            job.again = {"kind": kind, "key": key, "args": args, "raw": raw, "title": title, "steps": steps}
            old = self.job_info.pop(key, None)
            if old is not None:
                old.close()
            self.job_info[key] = job
            env = [f"PORTBENCH_PROGRESS={job.path}"]
            if admin:
                env.append("PORTBENCH_GUI_AUTH=1")
            GLib.timeout_add(400, self.poll_job, job)
        t.spawn_async(Vte.PtyFlags.DEFAULT, ROOT, argv, env, GLib.SpawnFlags.DEFAULT,
                      None, None, -1, None, lambda term, pid, err, *_a, k=key: self.on_spawned(k, pid, err))
        vm_name = key.split("/")[0]
        if key != GERAL:
            self.select_after = vm_name
            if self.sel != vm_name and vm_name in self.rows:
                self.list.select_row(self.rows[vm_name])
        if kind == "vm":
            self.stack.set_visible_child_name("tela")
            self.shell_end.pop(key, None)   # nova sessão da VM: a aba Shell volta a abrir sozinha
        else:
            self.show_progress(key)   # o terminal vai junto, em Detalhes
        GLib.timeout_add(800, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])
        if self.state:
            self.update_view()
        return True

    def on_spawned(self, key, pid, error):
        if error is not None or pid == -1:
            self.jobs.pop(key, None)
            self.toast(f"Não consegui iniciar: {error.message if error else 'erro'}")
            return
        if key in self.job_info:
            self.job_info[key].pid = pid

    # ---- janela de progresso
    def poll_job(self, job):
        if self.job_info.get(job.key) is not job:
            return GLib.SOURCE_REMOVE
        changed = job.poll()
        if job.dialog is not None:
            job.dialog.update()          # mesmo sem mudança: tempo e barra pulsando
        if changed and job.key in self.rows:
            self.update_row_subtitle(job.key)
        if changed and self.sel == job.key and self.state:
            self.update_view()
        return GLib.SOURCE_CONTINUE if job.code is None else GLib.SOURCE_REMOVE

    @staticmethod
    def job_summary(job):
        if job.code is not None:
            return "pronto" if job.code == 0 else "falhou"
        step = f"{job.step + 1}/{len(job.steps)} · " if len(job.steps) > 1 else ""
        pct = f" · {job.pct}%" if job.pct is not None else ""
        return f"{step}{job.stage}{pct}"

    def update_row_subtitle(self, name):
        v, row = self.vm(name), self.rows.get(name)
        j = self.job_info.get(name)
        if v and row and j and name in self.jobs:
            pname = self.prof(v["profile"])["name"]
            row.set_subtitle(GLib.markup_escape_text(f"{pname}\n{self.job_summary(j)}"))

    def show_progress(self, key=None):
        """Abre a janela de progresso do trabalho <key> (ou o mais recente em andamento)."""
        if key not in self.job_info:
            live = [j for j in self.job_info.values() if j.code is None]
            if not live:
                return
            key = max(live, key=lambda j: j.start).key
        job = self.job_info[key]
        if job.dialog is None:
            job.dialog = ProgressDialog(self, job)
            sw = self.terms[key].get_parent()
            if sw.get_parent() is self.console_stack:
                self.console_stack.remove(sw)
            job.dialog.attach_terminal(sw)
        job.dialog.present(self)
        self.update_jobs_button()
        if self.state:
            self.update_view()

    def dialog_closed(self, job):
        """Em segundo plano (ou Fechar): o terminal volta para a aba Console."""
        sw = job.dialog.detach_terminal() if job.dialog else None
        job.dialog = None
        if sw is not None and self.console_stack.get_child_by_name(job.key) is None:
            self.console_stack.add_named(sw, job.key)
        if job.code is not None:          # terminou: a janela não volta mais
            if self.job_info.get(job.key) is job:
                self.job_info.pop(job.key)
            job.close()
        self.update_jobs_button()
        if self.state:
            self.update_view()

    def update_jobs_button(self):
        hidden = [j for j in self.job_info.values() if j.code is None and j.dialog is None]
        self.btn_jobs.set_visible(bool(hidden))
        if hidden:
            self.btn_jobs.set_tooltip_text("Em andamento: " + ", ".join(j.title for j in hidden))

    def job_last_line(self, key):
        """A última linha que explica algo no terminal (para a mensagem de erro)."""
        t = self.terms.get(key)
        if t is None:
            return ""
        try:
            text = t.get_text_format(Vte.Format.TEXT)
        except (AttributeError, TypeError):
            try:
                text = t.get_text(None)[0]
            except (AttributeError, TypeError):
                return ""
        for ln in reversed((text or "").splitlines()):
            ln = ln.strip()
            if ln and not ln.startswith("[portbench:") and not ln.startswith("$ "):
                return ln[:300]
        return ""

    def cancel_job(self, key):
        job = self.job_info.get(key)
        if job is None or job.pid is None:
            return
        # O próprio diálogo do sistema pode cancelar a autorização. Depois dela, o processo é do root.
        job.poll()
        if job.admin:
            return
        dlg = Adw.AlertDialog(heading=f"Cancelar “{job.title}”?",
                              body="Para o comando agora. O que já foi feito fica como está: uma VM no meio da criação "
                                   "fica incompleta (dá para tentar de novo ou apagá-la).")
        dlg.add_response("no", "Continuar")
        dlg.add_response("yes", "Cancelar o comando")
        dlg.set_response_appearance("yes", Adw.ResponseAppearance.DESTRUCTIVE)

        def chosen(d, res):
            if d.choose_finish(res) == "yes" and job.code is None:
                job.poll()
                if job.admin:
                    return
                try:
                    os.killpg(job.pid, signal.SIGTERM)   # o VTE cria uma sessão própria: o grupo é o comando inteiro
                except OSError:
                    return
                job.cancelled = True

        dlg.choose(job.dialog or self, None, chosen)

    def on_job_exited(self, key, status):
        try:
            code = os.waitstatus_to_exitcode(status)   # o VTE entrega o status cru do wait()
        except ValueError:
            code = status
        kind = self.jobs.pop(key, None)
        ok = code == 0
        job = self.job_info.get(key)
        if job is not None:
            job.poll()
            job.code = code
            if job.admin and code == 126:   # o usuário fechou o diálogo do polkit
                job.cancelled = True
            if job.dialog is not None:
                job.dialog.update()
            else:
                self.job_info.pop(key)
                job.close()
            self.update_jobs_button()
        who = "" if key == GERAL else f"{key.split('/')[0]}: "
        msgs = {
            "vm": ("desligada", "saiu com erro; veja a aba Console"),
            "create": ("VM criada", "a criação falhou; veja a aba Console"),
            "provision": ("VM atualizada", "a atualização do disco falhou; veja a aba Console"),
            "migrar": ("migração concluída", "a migração falhou; veja a aba Console"),
            "build": ("compilação concluída", "a compilação falhou; veja a aba Console"),
            "baixar": ("componentes atualizados", "o download falhou; veja a aba Console"),
            "portmaster": ("PortMaster instalado; aparece em Ports", "a instalação do PortMaster falhou; veja a aba Console"),
            "mover": ("VM movida", "a mudança falhou; a VM continua onde estava (veja a aba Console)"),
            "sd2": ("2º SD criado e formatado", "a criação do 2º SD falhou; veja a aba Console"),
            "rede": ("rede alterada", "falha ao alterar a rede, veja a aba Console"),
            "reboot": ("VM reiniciada", "o reinício falhou; veja a aba Console"),
            "delete": ("VM apagada", "não consegui apagar a VM; veja a aba Console"),
        }
        good, bad = msgs.get(kind, ("pronto", "falhou"))
        if job is not None and job.admin and job.cancelled:
            bad = "autorização cancelada"
        if kind == "vm" and code == 134:
            # SIGABRT do QEMU: visto no modo de tela embutida (ui/dbus-listener.c, "dbus_scanout_texture: Assertion
            # `tex_id' failed"), de vez em quando, ao abrir o menu do CFW. É do QEMU; ligar de novo costuma bastar.
            bad = ("o QEMU abortou (falha intermitente da tela embutida, veja a aba Console); ligue de novo. "
                   "Se repetir, ligue pelo terminal com a janela do QEMU: ./portbench run <vm>")
        self.terms[key].feed(f"\r\n[portbench: {'pronto' if ok else f'terminou com código {code}'}]\r\n".encode())
        if job is None or job.dialog is None:
            self.toast(who + (good if ok else bad))   # com a janela aberta, o resultado já aparece nela
        if ok and kind in ("create", "provision") and key != GERAL:
            self.select_after = key
            self.stack.set_visible_child_name("tela")
        self.refresh()
        if self.components is not None:
            self.components.load()        # o que acabou de mudar na pasta
        if self.closing and not any(k == "vm" for k in self.jobs.values()):
            self.close()

    # ------------------------------------------------------------------ Shell (SSH), um por VM
    def shell_for(self, name):
        t = self.shells.get(name)
        if t is None:
            t = Vte.Terminal(vexpand=True, hexpand=True, scrollback_lines=20000)
            t.connect("child-exited", lambda term, status, n=name: self.on_shell_exited(n, status))
            self.shells[name] = t
            self.shell_stack.add_named(Gtk.ScrolledWindow(child=t), name)
        return t

    def update_shell(self, v):
        if v is not None and v["id"] in self.shell_live:
            self.shell_stack.set_visible_child_name(v["id"])
            return
        self.shell_stack.set_visible_child_name("status")
        ssh = v is not None and v.get("ssh_ativo", False)
        if v is None or not v["running"]:
            self.shell_status.set_description("Ligue a VM para abrir um shell de root nela (por SSH).")
            self.btn_shell.set_visible(False)
        elif not ssh:
            self.shell_status.set_description("Esta VM está sem encaminhamento SSH ativo.")
            self.btn_shell.set_visible(False)
        else:
            end = self.shell_end.get(v["id"])
            if end is not None and end != 0:
                desc = (f"A última sessão terminou com o código {end}. "
                        "Se a VM acabou de ligar, espere o boot terminar e tente de novo.")
            elif end == 0:
                desc = "Sessão encerrada."
            else:
                port = f" na porta {v['ssh_port']} do PC" if v.get("ssh_port") else ""
                desc = f"Um shell de root na VM, por SSH{port} (como portbench ssh)."
            self.shell_status.set_description(desc)
            self.btn_shell.set_label("Abrir de novo" if end is not None else "Abrir shell")
            self.btn_shell.set_visible(True)

    def open_shell(self):
        v = self.vm()
        if v is None or not v["running"] or v["id"] in self.shell_live:
            return
        name = v["id"]
        t = self.shell_for(name)
        t.reset(True, True)
        t.feed(f"portbench: conectando por SSH a {name}…\r\n".encode())
        self.shell_live.add(name)
        self.shell_end.pop(name, None)

        def spawned(_term, pid, error, *_a):
            if error is not None or pid == -1:
                self.shell_live.discard(name)
                self.shell_end[name] = -1
                if self.state:
                    self.update_view()

        t.spawn_async(Vte.PtyFlags.DEFAULT, ROOT, [PORTBENCH, "ssh", name], None, GLib.SpawnFlags.DEFAULT,
                      None, None, -1, None, spawned)
        self.shell_stack.set_visible_child_name(name)
        t.grab_focus()

    def on_shell_exited(self, name, status):
        try:
            self.shell_end[name] = os.waitstatus_to_exitcode(status)
        except ValueError:
            self.shell_end[name] = status
        self.shell_live.discard(name)
        if self.state:
            self.update_view()

    def on_tab(self, *_a):
        if not self.state:
            return
        tab = self.stack.get_visible_child_name()
        v = self.vm()
        if tab != "tela":
            self.btn_fullscreen.set_sensitive(False)
            self.set_vm_fullscreen(False)
        if tab == "tela" and v and v["running"]:
            self.show_display(v["id"])     # a tela da VM se liga de novo ao voltar para a aba
        if tab == "shell" and v:
            # entrar na aba Shell com a VM ligada já abre o shell (uma vez; depois, pelo botão)
            if v["id"] in self.shell_live:
                self.shells[v["id"]].grab_focus()
            elif v["running"] and v["id"] not in self.shell_end and v.get("ssh_ativo", False):
                self.open_shell()
        elif tab == "console":
            key = self.console_key(v)
            if key:
                self.terms[key].grab_focus()
        elif tab == "tela" and v and v["id"] in self.screens and self.screens[v["id"]]["display"]:
            self.screens[v["id"]]["display"].grab_focus()

    # ------------------------------------------------------------------ VM
    def start(self, name=None):
        v = self.vm(name)
        if v is None:
            return
        args = ["run", v["id"], "--display", "dbus"]
        if self.prof(v["profile"])["native"] and self.native_row.get_active():
            args += ["--frontend", "native"]
        if self.run_job("vm", v["id"], args):
            self.btn_start.set_sensitive(False)

    def portmaster(self):
        v = self.vm()
        if v is None:
            return
        dlg = Adw.AlertDialog(heading="Instalar o PortMaster?",
                              body=f"Baixa o PortMaster oficial mais recente e instala em {v['id']} (atualiza, se já "
                                   "houver). No fim, o menu do CFW reinicia para ele aparecer em Ports: feche o jogo "
                                   "que estiver aberto.")
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("install", "Instalar")
        dlg.set_response_appearance("install", Adw.ResponseAppearance.SUGGESTED)

        def chosen(d, res):
            if d.choose_finish(res) == "install":
                self.run_job("portmaster", f"{v['id']}/portmaster", ["portmaster", v["id"]],
                             title=f"Instalando o PortMaster em {v['id']}", steps=["Baixar e instalar o PortMaster"])

        dlg.choose(self, None, chosen)

    def add_sd2(self):
        v = self.vm()
        if v is None:
            return
        p = self.prof(v["profile"])
        box = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        size = Adw.ComboRow(title="Tamanho", model=Gtk.StringList.new(["4G", "8G", "16G", "32G"]), selected=1)
        box.append(size)
        dlg = Adw.AlertDialog(heading=f"2º cartão SD para {v['id']}",
                              body=f"Um disco à parte, formatado em {FS_NAMES.get(p['sd2_fs'], p['sd2_fs'])}, que o CFW "
                                   "monta como o 2º cartão. O sistema pede autorização para formatar.",
                              extra_child=box)
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("add", "Criar")
        dlg.set_response_appearance("add", Adw.ResponseAppearance.SUGGESTED)

        def chosen(d, res):
            if d.choose_finish(res) == "add":
                sz = ["4G", "8G", "16G", "32G"][size.get_selected()]
                self.run_job("sd2", f"{v['id']}/sd2", ["sd2", v["id"], sz],
                             title=f"2º cartão SD para {v['id']}", steps=[f"Criar e formatar o 2º SD ({sz})"])

        dlg.choose(self, None, chosen)

    def move_vm(self):
        v = self.vm()
        if v is None:
            return
        locs = [loc for loc in locations(self.state) if loc["path"] != v["lib"]]
        if not locs:
            self.toast("Não há outro lugar conhecido: adicione um pendrive ou uma pasta (menu ☰)")
            return
        vdir = os.path.realpath(os.path.join(v["lib"], v["name"]))
        img = os.path.realpath(v["image"]) if v.get("image") else ""
        outside = bool(img) and not img.startswith(vdir + os.sep)
        box = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        where = Adw.ComboRow(title="Para", model=Gtk.StringList.new([location_text(loc) for loc in locs]))
        take = Adw.SwitchRow(title="Levar a imagem junto",
                             subtitle=f"A imagem está fora da pasta da VM ({home_short(img)}): sem ela, a VM só "
                                      "liga neste PC, com o arquivo nesse lugar", visible=outside)
        box.append(where)
        box.append(take)
        dlg = Adw.AlertDialog(heading=f"Mover {v['id']}",
                              body="Copia a VM para o novo lugar, confere o disco e só então apaga a original.",
                              extra_child=box)
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("move", "Mover")
        dlg.set_response_appearance("move", Adw.ResponseAppearance.SUGGESTED)

        def chosen(d, res):
            if d.choose_finish(res) != "move":
                return
            loc = locs[where.get_selected()]
            if location_problem(loc):
                self.toast(location_problem(loc))
                return
            args = ["mover", v["id"], loc["path"]] + (["--levar-imagem"] if outside and take.get_active() else [])
            self.run_job("mover", f"{v['id']}/mover", args, title=f"Movendo {v['id']}",
                         steps=[f"Copiar para {loc['label']}, conferir e apagar a original"])

        dlg.choose(self, None, chosen)

    def update_vm(self):
        """portbench provision numa VM que já existe: refaz os arquivos do portbench no disco (o que mudou no
        repositório ou no overlay), sem apagar nada do CFW."""
        v = self.vm()
        if v is None:
            return
        if v["running"]:
            self.toast(f"Desligue {v['id']} antes de atualizar (o provision mexe no disco dela)")
            return
        dlg = Adw.AlertDialog(heading=f"Atualizar {v['id']}?",
                              body="Copia de novo para o disco da VM os arquivos do portbench (gráfico, gamepad, "
                                   "scripts), com o que mudou no repositório ou no overlay. Jogos, configurações e o "
                                   "resto do CFW ficam como estão. O sistema pede autorização para aplicar.")
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("go", "Atualizar")
        dlg.set_response_appearance("go", Adw.ResponseAppearance.SUGGESTED)

        def chosen(d, res):
            if d.choose_finish(res) == "go":
                self.run_job("provision", v["id"], ["provision", v["id"]], title=f"Atualizando {v['id']}",
                             steps=["Atualizar os arquivos do portbench no disco"])

        dlg.choose(self, None, chosen)

    def retry(self):
        v = self.vm()
        if v:
            self.run_job("provision", v["id"], ["provision", v["id"]], title=f"Terminando de criar {v['id']}",
                         steps=["Criar o disco e preparar a VM"])

    def new_vm(self):
        if self.state:
            NewVmDialog(self).present(self)

    def reboot_vm(self):
        v = self.vm()
        if v is None or not self.act_reboot.get_enabled():
            return
        ref = f"{v['name']}@{v['lib']}"
        self.run_job("reboot", f"{v['id']}/reboot", ["reiniciar", ref], title=f"Reiniciando {v['id']}",
                     steps=["Reiniciar pelo CFW e aguardar o próximo boot"])

    def delete_vm(self):
        v = self.vm()
        if v is None or not self.act_delete.get_enabled():
            return
        path = os.path.join(v["lib"], v["name"])
        dlg = Adw.AlertDialog(heading=f"Apagar {v['id']}?",
                              body=f"A pasta {path} será apagada permanentemente. "
                                   "Isso inclui os discos, os snapshots e os arquivos guardados nela.")
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("delete", "Apagar VM")
        dlg.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dlg.set_default_response("cancel")
        dlg.set_close_response("cancel")

        def chosen(d, res):
            if d.choose_finish(res) == "delete":
                ref = f"{v['name']}@{v['lib']}"
                self.run_job("delete", v["id"], ["apagar", ref, "--sim"], title=f"Apagando {v['id']}",
                             steps=["Apagar os arquivos da VM"])

        dlg.choose(self, None, chosen)

    def stop(self, name=None):
        v = self.vm(name)
        if v is None:
            return
        vm = v["id"]
        if vm in self.stopping:
            # já está desligando: o segundo clique oferece forçar (VM travada, sem SSH nem botão)
            if name is None:
                self.force_stop(vm)
            return
        self.stopping.add(vm)
        self.toast(f"Desligando {vm}… (clique de novo no ■ para forçar)")

        def done(ok, out):
            self.stopping.discard(vm)
            self.toast(f"{vm}: {last_line(out) or 'pronto'}")
            self.refresh()

        portbench(["stop", vm], done)
        if self.state:
            self.update_view()

    def force_stop(self, vm):
        dlg = Adw.AlertDialog(heading=f"Desligar {vm} à força?",
                              body="Como tirar a bateria: o que não foi gravado se perde. Use quando a VM travou "
                                   "(ex.: parou no boot). Depois, se precisar: portbench fsck " + vm)
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("force", "Forçar")
        dlg.set_response_appearance("force", Adw.ResponseAppearance.DESTRUCTIVE)

        def chosen(d, res):
            if d.choose_finish(res) == "force":
                portbench(["stop", vm, "--forcar"], lambda ok, out: (self.toast(f"{vm}: {last_line(out)}"),
                                                                     self.refresh()))

        dlg.choose(self, None, chosen)

    def power(self):
        v = self.vm()
        self.toast(f"{v['id']}: apertando o botão de energia…")
        portbench(["power", v["id"]], lambda ok, out: self.toast(f"{v['id']}: {last_line(out)}"))

    # ------------------------------------------------------------------ pastas das VMs
    def show_setup(self):
        def closed(ok, out):
            if not ok:
                self.toast(last_line(out) or "Não consegui abrir o assistente de instalação")
            self.refresh()

        portbench(["setup", "--gui"], closed)

    def show_components(self, lib=None):
        if self.state and self.components is None:
            self.components = ComponentsDialog(self, lib)
            self.components.present(self)

    def components_closed(self, dlg):
        if self.components is dlg:
            self.components = None

    def lib_add(self):
        def chosen(path):
            portbench(["biblioteca", "adicionar", path], lambda ok, out: (self.toast(last_line(out)), self.refresh()))
        pick_folder(self, "Adicionar pasta de VMs", os.path.expanduser("~"), chosen)

    # ------------------------------------------------------------------ snapshots
    def snapshot_save(self):
        v = self.vm()
        name = self.snap_entry.get_text().strip()
        if not name or any(c.isspace() for c in name):
            self.toast("Dê um nome sem espaços")
            return
        self.toast(f"Guardando o estado “{name}”…")
        portbench(["snapshot", v["id"], name],
                  lambda ok, out: (self.toast(last_line(out)), self.snap_entry.set_text("") if ok else None,
                                   self.refresh()))

    def snapshot_restore(self, name):
        v = self.vm()
        dlg = Adw.AlertDialog(heading=f"Voltar para “{name}”?",
                              body="O que mudou no disco depois desse estado se perde.")
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("restore", "Voltar")
        dlg.set_response_appearance("restore", Adw.ResponseAppearance.DESTRUCTIVE)

        def chosen(d, res):
            if d.choose_finish(res) == "restore":
                self.toast(f"Voltando para “{name}”…")
                portbench(["restore", v["id"], name], lambda ok, out: (self.toast(last_line(out)), self.refresh()))

        dlg.choose(self, None, chosen)

    # ------------------------------------------------------------------ bateria
    def battery(self, args):
        v = self.vm()
        self.bat_status.set_subtitle("lendo…")

        def done(ok, out):
            text = [ln for ln in out.splitlines() if ln.strip()]
            self.bat_status.set_subtitle(GLib.markup_escape_text("\n".join(text[-3:])) if text else "sem resposta")
            for ln in text:   # "carga: 80% (...) | ... | carregador: ligado"
                if ln.startswith("carga:"):
                    self._charger_guard = True
                    self.bat_charger.set_active("carregador: ligado" in ln)
                    self._charger_guard = False

        portbench(["battery", v["id"], *args], done)

    def on_charger(self, row, _pspec):
        if not self._charger_guard:
            self.battery(["charger", "on" if row.get_active() else "off"])

    # ------------------------------------------------------------------ geral
    def toast(self, text):
        if text:
            self.toasts.add_toast(Adw.Toast(title=GLib.markup_escape_text(text), timeout=4))

    def on_close(self, _win):
        others = [k for k, kind in self.jobs.items() if kind != "vm"]
        if others:
            # matar create/provision no meio deixaria o disco conectado (qemu-nbd) e montado
            dlg = Adw.AlertDialog(heading="Ainda há um comando rodando",
                                  body="Espere terminar antes de fechar: parar no meio pode deixar o disco da VM "
                                       "conectado ou incompleto.")
            dlg.add_response("ok", "Entendi")
            dlg.add_response("see", "Ver o progresso")
            dlg.set_response_appearance("see", Adw.ResponseAppearance.SUGGESTED)
            dlg.choose(self, None, lambda d, res: self.show_progress() if d.choose_finish(res) == "see" else None)
            return True
        vms = [k for k, kind in self.jobs.items() if kind == "vm"]
        if not vms:
            return False
        names = ", ".join(vms)
        dlg = Adw.AlertDialog(heading="Sair do portbench?",
                              body=f"Em execução: {names}. Se mantiver as VMs ligadas, poderá voltar à tela "
                                   "e ao SSH ao reabrir o portbench. O console serial atual ficará indisponível.")
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("keep", "Manter ligadas e sair")
        dlg.add_response("stop", "Desligar e sair")
        dlg.set_response_appearance("stop", Adw.ResponseAppearance.SUGGESTED)

        def chosen(d, res):
            resposta = d.choose_finish(res)
            if resposta == "keep":
                self.destroy()
            elif resposta == "stop":
                self.closing = True
                for name in vms:
                    self.stop(name)

        dlg.choose(self, None, chosen)
        return True


def main():
    app = Adw.Application(application_id=desktop.BANCADA_ID)
    desktop.configure(app)
    app.connect("activate", lambda a: (a.get_active_window() or Window(a)).present())
    return app.run(sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""portbench: interface gráfica (GTK 4 + libadwaita). Abra com: ./portbench gui

É uma casca sobre o CLI: o estado vem de `portbench json` e cada ação chama um comando do portbench.
* VMs: cada uma é uma pasta <pasta das VMs>/<vm>/ (vm.conf, disco.qcow2...), criada com `portbench create`.
  Pode haver várias pastas das VMs (no PC, num pendrive...); a lista mostra as VMs de todas.
* Tela: a VM roda com `portbench run <vm> --display dbus`; o QEMU exporta a tela (org.qemu) num barramento
  D-Bus só dela ($XDG_RUNTIME_DIR/portbench/<vm>.bus) e o libmks a mostra aqui. Várias VMs ao mesmo tempo:
  cada uma tem a sua tela, o seu Console e o seu Shell; as abas mostram a VM selecionada.
* Console: comandos longos (ligar, criar, compilar, migrar) rodam num terminal (VTE); o console serial do
  CFW e a senha do sudo aparecem ali.
* Shell: `portbench ssh <vm>` num terminal por VM (um shell de root na VM ligada).
"""
import json
import os
import re
import sys
import time

# O libmks importa a tela da VM (dmabuf) com EGL; o GTK 4 recente desenha com Vulkan por padrão e aí não
# há contexto EGL ("No provider of eglCreateImageKHR"). Tem que ser definido antes de carregar o GTK.
os.environ.setdefault("GSK_RENDERER", "gl")

import gi  # noqa: E402

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
gi.require_version("Mks", "1")
gi.require_version("Vte", "3.91")
from gi.repository import Adw, Gio, GLib, Gtk, Mks, Vte  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PORTBENCH = os.path.join(ROOT, "portbench")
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


def lib_label(lib):
    """Nome curto de uma pasta das VMs: Pendrive PORTBENCH, Neste PC ou o caminho."""
    return {"cartucho": "Pendrive PORTBENCH", "pc": "Neste PC"}.get(lib["source"], home_short(lib["path"]))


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
        self.libs = [dict(lib) for lib in st["libs"]]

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
        self.fill_where(next((i for i, lib in enumerate(self.libs) if lib["default"]), 0))
        g2.add(self.where)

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

        self.note = Gtk.Label(wrap=True, xalign=0, css_classes=["dim-label"], margin_top=6)
        g3 = Adw.PreferencesGroup()
        g3.add(self.note)
        for g in (g1, g2, self.how, g3):
            page.add(g)

        self.ok = Gtk.Button(label="Criar", css_classes=["suggested-action"], sensitive=False)
        self.ok.connect("clicked", lambda _b: self.create())
        header = Adw.HeaderBar()
        header.pack_end(self.ok)
        tv = Adw.ToolbarView(content=page)
        tv.add_top_bar(header)
        self.set_child(tv)
        self.where.connect("notify::selected", lambda *_a: self.validate())   # só depois de tudo existir
        self.suggest_name()

    # ---- onde salvar
    def fill_where(self, select):
        labels = [f"{lib_label(lib)} — {home_short(lib['path'])} ({gb(lib['free'])} livres)" if lib.get("free")
                  else f"{home_short(lib['path'])} (nova)" for lib in self.libs]
        self.where.set_model(Gtk.StringList.new(labels))
        self.where.set_selected(select)

    def add_folder(self, path):
        path = os.path.realpath(path)
        for i, lib in enumerate(self.libs):
            if lib["path"] == path:
                self.where.set_selected(i)
                return
        try:
            st = os.statvfs(path)
            free = st.f_bavail * st.f_frsize
        except OSError:
            free = 0
        self.libs.append({"path": path, "source": "adicionada", "default": False, "free": free})
        self.fill_where(len(self.libs) - 1)

    def target(self):
        i = self.where.get_selected()
        return self.libs[i] if i != Gtk.INVALID_LIST_POSITION and i < len(self.libs) else None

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
        p = self.profile()
        if p and not p["overlay_anywhere"]:
            extra = f" do perfil (portbench overlay {p['id']})" if p["overlay_extra"] else " (portbench overlay)"
            problems.append(f"Falta compilar o overlay{extra}; sem ele, a VM ficaria sem gráfico.")
        info = []
        t = self.target()
        if t and not t.get("default") and t["source"] != "pc" and t["source"] != "cartucho":
            info.append(f"A pasta {home_short(t['path'])} passa a aparecer na lista.")
        if self.path and not is_img:
            info.append("A imagem compactada será descompactada na pasta da VM (ocupa o tamanho descompactado; "
                        "o muOS tem ~8 GB).")
        info.append("Se a pasta ainda não tiver o kernel e o overlay, eles são copiados de outra (~260 MB, uma vez).")
        info.append("A criação roda na aba Console e pede a senha do sudo lá.")
        self.note.set_label("\n".join(problems + info))
        self.ok.set_sensitive(not problems)

    def create(self):
        args = ["create", self.name.get_text().strip(), self.profile()["id"], self.path, "--pasta", self.target()["path"]]
        if self.how.get_visible():
            args.append("--copiar" if self.copy.get_active() else "--no-lugar")
        self.close()
        self.win.run_job("create", args[1], args)


GERAL = "_geral"   # terminal do Console para comandos que não são de uma VM (compilar, migrar)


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

        self.toasts = Adw.ToastOverlay()
        split = Adw.NavigationSplitView()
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
        menu = Gio.Menu()
        menu.append("Adicionar pasta de VMs…", "win.lib-add")
        side_header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu, tooltip_text="Menu"))
        act = Gio.SimpleAction.new("lib-add", None)
        act.connect("activate", lambda *_a: self.lib_add())
        self.add_action(act)
        side = Adw.ToolbarView()
        side.add_top_bar(side_header)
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
        self.btn_vm_menu = Gtk.MenuButton(icon_name="view-more-symbolic", menu_model=vm_menu,
                                          tooltip_text="Mais ações da VM")
        header.pack_end(self.btn_vm_menu)
        self.act_portmaster = Gio.SimpleAction.new("portmaster", None)
        self.act_portmaster.connect("activate", lambda *_a: self.portmaster())
        self.add_action(self.act_portmaster)
        self.banner = Adw.Banner()
        self.banner.connect("button-clicked", lambda _b: self.banner_action())
        content = Adw.ToolbarView()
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

        self.connect("close-request", self.on_close)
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
        self.big_start = self.pill("Ligar", self.start)
        self.btn_retry = self.pill("Tentar de novo", self.retry)
        self.btn_new = self.pill("Nova VM", self.new_vm)
        for b in (self.big_start, self.btn_retry, self.btn_new):
            box.append(b)
        self.status_page.set_child(box)
        self.screen_stack.add_named(self.status_page, "status")
        self.display_holder = Gtk.Box(hexpand=True, vexpand=True)
        self.screen_stack.add_named(self.display_holder, "display")
        return self.screen_stack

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
            self.update_list()
            self.sync_screens()
            self.update_view()

        portbench(["json"], done, merge=False)   # só stdout: avisos vão para o stderr

    def vm(self, name=None):
        name = name or self.sel
        return next((v for v in (self.state or {}).get("vms", []) if v["name"] == name), None)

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
        text = f"{lib_label(lib)} · {gb(lib['free'])} livres" if lib else row.lib
        label = Gtk.Label(label=text, xalign=0, css_classes=["caption-heading", "dim-label"],
                          margin_start=18, margin_top=12 if before else 6, margin_bottom=4,
                          tooltip_text=row.lib)
        row.set_header(label)

    def update_list(self):
        names = {v["name"] for v in self.state["vms"]}
        for name in list(self.rows):
            if name not in names:
                self.list.remove(self.rows.pop(name))
                if self.sel == name:
                    self.sel = None
        for v in self.state["vms"]:
            row = self.rows.get(v["name"])
            if row is None:
                row = Adw.ActionRow(title=v["name"])
                row.dot = Gtk.Image(icon_name="media-record-symbolic")
                row.add_prefix(row.dot)
                row.vm = v["name"]
                row.lib = v["lib"]   # antes do append: ele já chama a ordenação e o cabeçalho
                self.rows[v["name"]] = row
                self.list.append(row)
            row.lib = v["lib"]
            if v["running"]:
                sub, ok = "ligada", True
            elif v["name"] in self.jobs:
                sub, ok = "trabalhando…", None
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
            self.list.select_row(self.rows[first["name"]])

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
            title = f"Falta compilar {falta} (uma vez; leva de 20 a 60 min)."
            button, self._banner = "Compilar", "build"
        elif v and v["disk"] and not v["overlay_ok"]:
            p = self.prof(v["profile"])
            if p["overlay_anywhere"]:
                title = f"A pasta de {v['name']} ainda não tem todo o overlay; atualizar a VM copia o que falta."
                button, self._banner = "Atualizar a VM", "provision"
            else:
                title = f"Falta compilar o overlay do perfil {p['id']}: sem ele, {v['name']} liga sem gráfico."
                button, self._banner = "Compilar e atualizar a VM", "extra"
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
            self.run_job("migrar", GERAL, ["migrar"])
        elif self._banner == "build":
            st = self.state
            missing = [c for c, ok in (("kernel", st["kernel_anywhere"]),
                                       ("overlay", any(lib["overlay"] for lib in st["libs"]))) if not ok]
            self.run_job("build", GERAL, ["sh", "-c", " && ".join(f"'{PORTBENCH}' {c}" for c in missing)], raw=True)
        elif self._banner == "provision" and v:
            self.run_job("provision", v["name"], ["provision", v["name"]])
        elif self._banner == "extra" and v:
            # a parte do overlay do perfil e, em seguida, levá-la para o disco da VM (provision pede o sudo)
            self.run_job("build", v["name"],
                         ["sh", "-c", f"'{PORTBENCH}' overlay {v['profile']} && '{PORTBENCH}' provision {v['name']}"],
                         raw=True)

    def update_view(self):
        st = self.state
        self.update_banner()
        v = self.vm()
        self.update_console(v)
        self.update_shell(v)
        if v is None:
            self.content_page.set_title("portbench")
            self.act_portmaster.set_enabled(False)
            for b in (self.btn_start, self.btn_stop, self.btn_power):
                b.set_sensitive(False)
            self.show_display(None)
            self.status_page.set_title("Nenhuma VM")
            self.status_page.set_description("Crie uma a partir da imagem oficial do CFW.")
            self.native_group.set_visible(False)
            self.big_start.set_visible(False)
            self.btn_retry.set_visible(False)
            self.btn_new.set_visible(True)
            self.snap_page.set_sensitive(False)
            self.bat_page.set_sensitive(False)
            return
        p = self.prof(v["profile"])
        self.content_page.set_title(v["name"])
        mine = self.jobs.get(v["name"])
        can_start = v["disk"] and not v["running"] and not mine and st["kernel_anywhere"]
        self.btn_start.set_sensitive(can_start)
        self.btn_stop.set_sensitive(v["running"])
        self.btn_stop.set_tooltip_text("Forçar o desligamento" if v["name"] in self.stopping
                                       else "Desligar pelo próprio CFW")
        self.btn_power.set_sensitive(v["running"])
        self.act_portmaster.set_enabled(v["running"] and p.get("portmaster", False) and
                                        f"{v['name']}/portmaster" not in self.jobs)
        self.btn_new.set_visible(False)

        scr = self.screens.get(v["name"])
        if v["running"] and scr and scr.get("display") is not None:
            self.show_display(v["name"])
        else:
            self.show_display(None)
            off = v["disk"] and not v["running"]
            self.native_group.set_visible(off and p["native"] and not mine)
            self.big_start.set_visible(off and not mine)
            self.big_start.set_sensitive(can_start)
            self.btn_retry.set_visible(not v["disk"] and not mine)
            self.btn_retry.set_sensitive(not mine and v["image_ok"])
            if mine == "vm" or (v["running"] and v["bus"]):
                title, desc = "Ligando…", ("A tela aparece quando o QEMU a publicar. "
                                           "O boot do CFW está na aba Console.")
            elif mine:
                title, desc = "Trabalhando…", "Acompanhe na aba Console; a senha do sudo é pedida lá."
            elif v["running"]:
                title, desc = ("Ligada fora da interface",
                               "Esta VM foi ligada pelo terminal, com a janela do próprio QEMU. "
                               "Para ver a tela aqui, desligue e ligue por esta janela.")
            elif not v["disk"]:
                title = "Criação incompleta"
                desc = ("A imagem está pronta, mas o disco não foi criado (a senha do sudo foi cancelada?)."
                        if v["image_ok"] else
                        f"A imagem de origem não está acessível:\n{GLib.markup_escape_text(v['image'] or '?')}")
            elif not st["kernel_anywhere"]:
                title, desc = "Desligada", "Falta compilar o kernel (aviso acima)."
            else:
                where = self.lib(v["lib"])
                ssh = f"\nSSH: 127.0.0.1:{v['ssh_port']}" if v.get("ssh_port") else ""
                title = "Desligada"
                desc = GLib.markup_escape_text(f"{p['name']}\n{lib_label(where) if where else ''}: {v['lib']}{ssh}")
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
        self.bat_page.set_sensitive(v["running"] and p["battery"] and p["ssh"])

    def on_select(self, _list, row):
        if row is None:
            return
        self.sel = row.vm
        if self.state:
            self.update_view()
            self.on_tab()

    # ------------------------------------------------------------------ tela (libmks), uma por VM
    def sync_screens(self):
        """Conecta a tela de cada VM ligada com barramento próprio; solta as das que desligaram."""
        live = {v["name"]: v["bus"] for v in self.state["vms"] if v["running"] and v["bus"]}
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
            display = Mks.Display(hexpand=True, vexpand=True)
            display.set_auto_resize(False)   # o portbench fixa a resolução do aparelho
            display.set_screen(screen)
            entry["display"] = display
            if self.state:
                self.update_view()
            if self.sel == name and self.stack.get_visible_child_name() == "tela":
                display.grab_focus()

        Mks.Session.new_for_connection(conn, GLib.PRIORITY_DEFAULT, None, got)

    def qemu_vanished(self, name, entry):
        if self.screens.get(name) is entry:
            self.hide_display(entry)
            entry["display"] = entry["session"] = None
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
        want = self.screens[name]["display"] if name in self.screens else None
        child = self.display_holder.get_first_child()
        if child is not None and child is not want:
            self.display_holder.remove(child)
        if want is not None and want.get_parent() is None:
            self.display_holder.append(want)
        self.screen_stack.set_visible_child_name("display" if want is not None else "status")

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
            aux = next((k for k in self.jobs if k.startswith(v["name"] + "/")), None)
            if aux:
                return aux
        if v is not None and v["name"] in self.terms:
            return v["name"]
        return GERAL if GERAL in self.terms else None

    def update_console(self, v):
        key = self.console_key(v)
        self.console_stack.set_visible_child_name(key or "status")

    def run_job(self, kind, key, args, raw=False):
        """Roda um comando no Console de <key> (uma VM ou GERAL). kind: vm, create, provision, migrar, build."""
        if key in self.jobs:
            self.toast("Já há um comando rodando para esta VM (aba Console)")
            return False
        argv = args if raw else [PORTBENCH, *args]
        t = self.term_for(key)
        t.reset(True, True)
        t.feed(f"$ {' '.join(argv)}\r\n\r\n".encode())
        self.jobs[key] = kind
        t.spawn_async(Vte.PtyFlags.DEFAULT, ROOT, argv, None, GLib.SpawnFlags.DEFAULT,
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
            self.stack.set_visible_child_name("console")
            self.console_stack.set_visible_child_name(key)
            t.grab_focus()
        GLib.timeout_add(800, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])
        if self.state:
            self.update_view()
        return True

    def on_spawned(self, key, pid, error):
        if error is not None or pid == -1:
            self.jobs.pop(key, None)
            self.toast(f"Não consegui iniciar: {error.message if error else 'erro'}")

    def on_job_exited(self, key, status):
        try:
            code = os.waitstatus_to_exitcode(status)   # o VTE entrega o status cru do wait()
        except ValueError:
            code = status
        kind = self.jobs.pop(key, None)
        ok = code == 0
        who = "" if key == GERAL else f"{key.split('/')[0]}: "
        msgs = {
            "vm": ("desligada", "saiu com erro; veja a aba Console"),
            "create": ("VM criada", "a criação falhou; veja a aba Console"),
            "provision": ("VM atualizada", "a atualização do disco falhou; veja a aba Console"),
            "migrar": ("migração concluída", "a migração falhou; veja a aba Console"),
            "build": ("compilação concluída", "a compilação falhou; veja a aba Console"),
            "portmaster": ("PortMaster instalado; aparece em Ports", "a instalação do PortMaster falhou; veja a aba Console"),
        }
        good, bad = msgs.get(kind, ("pronto", "falhou"))
        self.terms[key].feed(f"\r\n[portbench: {'pronto' if ok else f'terminou com código {code}'}]\r\n".encode())
        self.toast(who + (good if ok else bad))
        if ok and kind in ("create", "provision") and key != GERAL:
            self.select_after = key
            self.stack.set_visible_child_name("tela")
        self.refresh()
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
        if v is not None and v["name"] in self.shell_live:
            self.shell_stack.set_visible_child_name(v["name"])
            return
        self.shell_stack.set_visible_child_name("status")
        ssh = v is not None and self.prof(v["profile"])["ssh"]
        if v is None or not v["running"]:
            self.shell_status.set_description("Ligue a VM para abrir um shell de root nela (por SSH).")
            self.btn_shell.set_visible(False)
        elif not ssh:
            self.shell_status.set_description("Este perfil não tem SSH.")
            self.btn_shell.set_visible(False)
        else:
            end = self.shell_end.get(v["name"])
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
        if v is None or not v["running"] or v["name"] in self.shell_live:
            return
        name = v["name"]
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
        if tab == "shell" and v:
            # entrar na aba Shell com a VM ligada já abre o shell (uma vez; depois, pelo botão)
            if v["name"] in self.shell_live:
                self.shells[v["name"]].grab_focus()
            elif v["running"] and v["name"] not in self.shell_end and self.prof(v["profile"])["ssh"]:
                self.open_shell()
        elif tab == "console":
            key = self.console_key(v)
            if key:
                self.terms[key].grab_focus()
        elif tab == "tela" and v and v["name"] in self.screens and self.screens[v["name"]]["display"]:
            self.screens[v["name"]]["display"].grab_focus()

    # ------------------------------------------------------------------ VM
    def start(self):
        v = self.vm()
        if v is None:
            return
        args = ["run", v["name"], "--display", "dbus"]
        if self.prof(v["profile"])["native"] and self.native_row.get_active():
            args += ["--frontend", "native"]
        if self.run_job("vm", v["name"], args):
            self.btn_start.set_sensitive(False)

    def portmaster(self):
        v = self.vm()
        if v is None:
            return
        dlg = Adw.AlertDialog(heading="Instalar o PortMaster?",
                              body=f"Baixa o PortMaster oficial mais recente e instala em {v['name']} (atualiza, se já "
                                   "houver). No fim, o menu do CFW reinicia para ele aparecer em Ports: feche o jogo "
                                   "que estiver aberto.")
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("install", "Instalar")
        dlg.set_response_appearance("install", Adw.ResponseAppearance.SUGGESTED)

        def chosen(d, res):
            if d.choose_finish(res) == "install":
                self.run_job("portmaster", f"{v['name']}/portmaster", ["portmaster", v["name"]])

        dlg.choose(self, None, chosen)

    def retry(self):
        v = self.vm()
        if v:
            self.run_job("provision", v["name"], ["provision", v["name"]])

    def new_vm(self):
        if self.state:
            NewVmDialog(self).present(self)

    def stop(self, name=None):
        v = self.vm(name)
        if v is None:
            return
        vm = v["name"]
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
        portbench(["power", v["name"]], lambda ok, out: self.toast(f"{v['name']}: {last_line(out)}"))

    # ------------------------------------------------------------------ pastas das VMs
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
        portbench(["snapshot", v["name"], name],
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
                portbench(["restore", v["name"], name], lambda ok, out: (self.toast(last_line(out)), self.refresh()))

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

        portbench(["battery", v["name"], *args], done)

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
                                  body="Espere terminar (aba Console) antes de fechar.")
            dlg.add_response("ok", "Entendi")
            dlg.choose(self, None, None)
            return True
        vms = [k for k, kind in self.jobs.items() if kind == "vm"]
        if not vms:
            return False
        names = ", ".join(vms)
        dlg = Adw.AlertDialog(heading=f"Desligar {'a VM' if len(vms) == 1 else f'as {len(vms)} VMs'} antes de sair?",
                              body=f"{names} {'roda' if len(vms) == 1 else 'rodam'} dentro desta janela. "
                                   "Fechar sem desligar seria como tirar a bateria.")
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("stop", "Desligar e sair")
        dlg.set_response_appearance("stop", Adw.ResponseAppearance.SUGGESTED)

        def chosen(d, res):
            if d.choose_finish(res) == "stop":
                self.closing = True
                for name in vms:
                    self.stop(name)

        dlg.choose(self, None, chosen)
        return True


def main():
    app = Adw.Application(application_id="games.portbench.Bancada")
    app.connect("activate", lambda a: (a.get_active_window() or Window(a)).present())
    return app.run(sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())

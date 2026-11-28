#!/usr/bin/env python3
"""portbench: interface gráfica (GTK 4 + libadwaita). Abra com: ./portbench gui

É uma casca sobre o CLI: o estado vem de `portbench json` e cada ação chama um comando do portbench.
* VMs: cada uma é uma pasta <pasta das VMs>/<vm>/ (vm.conf, disco.qcow2...), criada com `portbench create`.
* Tela: a VM roda com `portbench run <vm> --display dbus`; o QEMU exporta a tela no D-Bus da sessão
  (org.qemu) e o libmks a mostra aqui. Uma VM por vez (o nome org.qemu é único na sessão).
* Console: comandos longos (ligar, criar, compilar, migrar) rodam num terminal (VTE); o console serial do
  CFW e a senha do sudo aparecem ali.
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


class NewVmDialog(Adw.Dialog):
    """Nova VM: nome, CFW, imagem (seletor de arquivos) e, para .img de fora, copiar ou usar onde está."""

    def __init__(self, win):
        super().__init__(title="Nova VM", content_width=560)
        self.win = win
        self.path = None
        self.name_edited = False
        st = win.state
        self.profiles = st["profiles"]
        self.taken = {v["name"] for v in st["vms"]}

        page = Adw.PreferencesPage()
        g1 = Adw.PreferencesGroup(description=f"A VM fica numa pasta com o nome dela, em {st['lib']['path']} "
                                              f"({gb(st['lib']['free'])} livres).")
        self.cfw = Adw.ComboRow(title="CFW e aparelho",
                                model=Gtk.StringList.new([p["name"] for p in self.profiles]))
        self.cfw.connect("notify::selected", lambda *_a: self.suggest_name())
        self.name = Adw.EntryRow(title="Nome da VM (vira o nome da pasta)")
        self.name.connect("changed", self.on_name_changed)
        self.img = Adw.ActionRow(title="Imagem oficial", subtitle="nenhuma escolhida (.img, .img.gz ou .img.xz)")
        pick = Gtk.Button(label="Escolher…", valign=Gtk.Align.CENTER)
        pick.connect("clicked", lambda _b: self.choose_image())
        self.img.add_suffix(pick)
        self.img.set_activatable_widget(pick)
        for r in (self.img, self.cfw, self.name):
            g1.add(r)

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
        page.add(g1)
        page.add(self.how)
        g3 = Adw.PreferencesGroup()
        g3.add(self.note)
        page.add(g3)

        self.ok = Gtk.Button(label="Criar", css_classes=["suggested-action"], sensitive=False)
        self.ok.connect("clicked", lambda _b: self.create())
        header = Adw.HeaderBar()
        header.pack_end(self.ok)
        tv = Adw.ToolbarView(content=page)
        tv.add_top_bar(header)
        self.set_child(tv)
        self.suggest_name()
        self.validate()

    def profile(self):
        i = self.cfw.get_selected()
        return self.profiles[i] if i != Gtk.INVALID_LIST_POSITION and i < len(self.profiles) else None

    def suggest_name(self):
        if self.name_edited:
            self.validate()
            return
        p = self.profile()
        if p:
            base, n, name = p["id"], 2, p["id"]
            while name in self.taken:
                name, n = f"{base}-{n}", n + 1
            self.name.set_text(name)
            self.name_edited = False   # o set_text acima não conta como edição do usuário
        self.validate()

    def on_name_changed(self, _row):
        self.name_edited = True
        self.validate()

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
        # sugere o CFW pelo nome do arquivo
        low = base.lower()
        for i, p in enumerate(self.profiles):
            if any(k in low for k in IMAGE_HINTS.get(p["id"], (p["id"],))):
                self.cfw.set_selected(i)
                break
        lib = os.path.realpath(self.win.state["lib"]["path"])
        is_img = not low.endswith((".gz", ".xz"))
        inside = os.path.realpath(path).startswith(lib + os.sep)
        self.how.set_visible(is_img and not inside)
        self.copy.set_active(False)
        self.place.set_active(False)
        self.copy_row.set_subtitle(f"A VM fica autocontida; ocupa {gb(size)} na pasta das VMs")
        self.validate()

    def validate(self):
        name = self.name.get_text().strip()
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
        if self.path and self.path.lower().endswith((".gz", ".xz")):
            info.append("A imagem compactada será descompactada na pasta da VM (ocupa o tamanho descompactado; "
                        "o muOS tem ~8 GB).")
        info.append("A criação roda na aba Console e pede a senha do sudo lá.")
        self.note.set_label("\n".join(problems + info))
        self.ok.set_sensitive(not problems)

    def create(self):
        args = ["create", self.name.get_text().strip(), self.profile()["id"], self.path]
        if self.how.get_visible():
            args.append("--copiar" if self.copy.get_active() else "--no-lugar")
        self.close()
        self.win.run_job("create", args[1], args)


class Window(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="portbench")
        self.set_default_size(1060, 680)
        self.state = None          # último `portbench json`
        self.sel = None            # VM selecionada
        self.rows = {}             # VM -> Adw.ActionRow da lista
        self.job = None            # (tipo, vm) do comando rodando no terminal: vm, create, provision, migrar, build
        self.screen_vm = None      # VM da tela conectada (pelo -name portbench-<vm>)
        self.session = None
        self.display = None
        self.closing = False
        self.refreshing = False
        self.snap_rows = []
        self.select_after = None   # VM a selecionar quando aparecer na lista
        self._banner = None        # ação do aviso do topo: migrar, lib ou build

        self.toasts = Adw.ToastOverlay()
        split = Adw.NavigationSplitView()
        self.toasts.set_child(split)
        self.set_content(self.toasts)

        # ---- barra lateral: VMs ----
        self.list = Gtk.ListBox(css_classes=["navigation-sidebar"])
        self.list.connect("row-selected", self.on_select)
        side_header = Adw.HeaderBar()
        add = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="Nova VM")
        add.connect("clicked", lambda _b: self.new_vm())
        side_header.pack_start(add)
        menu = Gio.Menu()
        menu.append("Pasta das VMs…", "win.lib-choose")
        menu.append("Voltar à pasta padrão", "win.lib-default")
        side_header.pack_end(Gtk.MenuButton(icon_name="open-menu-symbolic", menu_model=menu,
                                            tooltip_text="Menu"))
        for name, cb in (("lib-choose", self.lib_choose), ("lib-default", self.lib_default)):
            act = Gio.SimpleAction.new(name, None)
            act.connect("activate", lambda *_a, f=cb: f())
            self.add_action(act)
        side = Adw.ToolbarView()
        side.add_top_bar(side_header)
        side.set_content(Gtk.ScrolledWindow(child=self.list, vexpand=True))
        self.cart = Gtk.Label(wrap=True, xalign=0, css_classes=["dim-label", "caption"],
                              margin_start=12, margin_end=12, margin_top=8, margin_bottom=8)
        side.add_bottom_bar(self.cart)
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
        self.banner = Adw.Banner()
        self.banner.connect("button-clicked", lambda _b: self.banner_action())
        content = Adw.ToolbarView()
        content.add_top_bar(header)
        content.add_top_bar(self.banner)
        content.set_content(self.stack)
        self.content_page = Adw.NavigationPage(title="portbench", child=content)
        split.set_content(self.content_page)

        self.stack.add_titled_with_icon(self.build_screen(), "tela", "Tela", "video-display-symbolic")
        self.stack.add_titled_with_icon(self.build_console(), "console", "Console", "utilities-terminal-symbolic")
        self.stack.add_titled_with_icon(self.build_snapshots(), "snapshots", "Snapshots", "document-save-symbolic")
        self.stack.add_titled_with_icon(self.build_battery(), "bateria", "Bateria", "battery-good-symbolic")

        self.connect("close-request", self.on_close)
        Gio.bus_watch_name(Gio.BusType.SESSION, "org.qemu", Gio.BusNameWatcherFlags.NONE,
                           self.qemu_appeared, self.qemu_vanished)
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

    def build_console(self):
        self.term = Vte.Terminal(vexpand=True, hexpand=True, scrollback_lines=20000)
        self.term.connect("child-exited", self.on_job_exited)
        return Gtk.ScrolledWindow(child=self.term)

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
            self.update_view()

        portbench(["json"], done, merge=False)   # só stdout: avisos vão para o stderr

    def vm(self, name=None):
        name = name or self.sel
        return next((v for v in (self.state or {}).get("vms", []) if v["name"] == name), None)

    def prof(self, pid):
        return next((p for p in self.state["profiles"] if p["id"] == pid),
                    {"id": pid, "name": pid, "ssh": False, "native": False, "battery": False})

    def running_vm(self):
        return next((v for v in (self.state or {}).get("vms", []) if v["running"]), None)

    def update_list(self):
        lib = self.state["lib"]
        src = {"cartucho": "pendrive PORTBENCH", "escolhida": "escolhida neste PC",
               "pc": "padrão deste PC", "variavel": "PORTBENCH_DATA"}.get(lib["source"], lib["source"])
        self.cart.set_label(f"{lib['path']}\n{src} · {gb(lib['free'])} livres de {gb(lib['total'])}")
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
                self.rows[v["name"]] = row
                self.list.append(row)
            if v["running"]:
                sub, ok = "ligada", True
            elif v["disk"]:
                sub, ok = f"desligada · {mb(v['used'] or 0)}", None
            else:
                sub, ok = "criação incompleta", None
            pname = self.prof(v["profile"])["name"]
            row.set_subtitle(GLib.markup_escape_text(f"{pname}\n{sub}"))
            row.dot.set_css_classes(["success"] if ok else ["dim-label"])
        want = self.select_after if self.select_after in self.rows else None
        if want:
            self.select_after = None
            self.list.select_row(self.rows[want])
        elif self.sel is None and self.state["vms"]:
            first = self.running_vm() or self.state["vms"][0]
            self.list.select_row(self.rows[first["name"]])

    def update_banner(self):
        st = self.state
        self._banner = None
        if st["legacy"]:
            self.banner.set_title("Há VMs no formato antigo (pasta build/).")
            self.banner.set_button_label("Migrar")
            self._banner = "migrar"
        elif st["lib"]["warning"]:
            self.banner.set_title(GLib.markup_escape_text(st["lib"]["warning"]))
            self.banner.set_button_label("Escolher pasta")
            self._banner = "lib"
        elif not (st["comum"]["kernel"] and st["comum"]["overlay"]):
            falta = " e ".join(n for n, ok in (("o kernel", st["comum"]["kernel"]),
                                               ("o overlay", st["comum"]["overlay"])) if not ok)
            self.banner.set_title(f"Falta compilar {falta} nesta pasta (uma vez; leva de 20 a 60 min).")
            self.banner.set_button_label("Compilar")
            self._banner = "build"
        self.banner.set_revealed(self._banner is not None)

    def banner_action(self):
        if self._banner == "migrar":
            self.run_job("migrar", None, ["migrar"])
        elif self._banner == "lib":
            self.lib_choose()
        elif self._banner == "build":
            missing = [c for c, ok in (("kernel", self.state["comum"]["kernel"]),
                                       ("overlay", self.state["comum"]["overlay"])) if not ok]
            self.run_job("build", None, ["sh", "-c", " && ".join(f"'{PORTBENCH}' {c}" for c in missing)], raw=True)

    def update_view(self):
        st = self.state
        self.update_banner()
        v = self.vm()
        job_busy = self.job is not None
        other = self.running_vm()
        if v is None:
            self.content_page.set_title("portbench")
            for b in (self.btn_start, self.btn_stop, self.btn_power):
                b.set_sensitive(False)
            self.screen_stack.set_visible_child_name("status")
            self.status_page.set_title("Nenhuma VM nesta pasta")
            self.status_page.set_description("Crie uma a partir da imagem oficial do CFW.")
            self.native_group.set_visible(False)
            self.big_start.set_visible(False)
            self.btn_retry.set_visible(False)
            self.btn_new.set_visible(True)
            self.btn_new.set_sensitive(not job_busy)
            self.snap_page.set_sensitive(False)
            self.bat_page.set_sensitive(False)
            return
        p = self.prof(v["profile"])
        self.content_page.set_title(v["name"])
        busy = other is not None and other["name"] != v["name"]
        can_start = v["disk"] and not v["running"] and not busy and not job_busy and st["comum"]["kernel"]
        self.btn_start.set_sensitive(can_start)
        self.btn_stop.set_sensitive(v["running"])
        self.btn_power.set_sensitive(v["running"])
        self.btn_new.set_visible(False)

        if v["running"] and self.screen_vm == v["name"] and self.display is not None:
            self.screen_stack.set_visible_child_name("display")
        else:
            self.screen_stack.set_visible_child_name("status")
            mine = self.job and self.job[1] == v["name"]
            off = v["disk"] and not v["running"]
            self.native_group.set_visible(off and p["native"] and not mine)
            self.big_start.set_visible(off and not mine)
            self.big_start.set_sensitive(can_start)
            self.btn_retry.set_visible(not v["disk"] and not mine)
            self.btn_retry.set_sensitive(not job_busy and v["image_ok"])
            if mine and self.job[0] == "vm":
                title, desc = "Ligando…", ("A tela aparece quando o QEMU a publicar. "
                                           "O boot e o shell do CFW estão na aba Console.")
            elif mine:
                title, desc = "Criando a VM…", "Acompanhe na aba Console; a senha do sudo é pedida lá."
            elif v["running"]:
                title, desc = ("Ligada fora da interface",
                               "Esta VM foi ligada pelo terminal, com a janela do próprio QEMU. "
                               "Para ver a tela aqui, desligue e ligue por esta janela.")
            elif not v["disk"]:
                title = "Criação incompleta"
                desc = ("A imagem está pronta, mas o disco não foi criado (a senha do sudo foi cancelada?)."
                        if v["image_ok"] else
                        f"A imagem de origem não está acessível:\n{GLib.markup_escape_text(v['image'] or '?')}")
            elif busy:
                title, desc = "Desligada", f"Desligue {other['name']} antes: uma VM por vez."
            elif not st["comum"]["kernel"]:
                title, desc = "Desligada", "Falta compilar o kernel (aviso acima)."
            else:
                title, desc = "Desligada", GLib.markup_escape_text(p["name"])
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

    # ------------------------------------------------------------------ terminal (comandos longos)
    def run_job(self, kind, vm, args, raw=False):
        """Roda um comando no terminal da aba Console. kind: vm, create, provision, migrar, build."""
        if self.job is not None:
            self.toast("Já há um comando rodando na aba Console")
            return False
        argv = args if raw else [PORTBENCH, *args]
        self.term.reset(True, True)
        self.term.feed(f"$ {' '.join(argv)}\r\n\r\n".encode())
        self.job = (kind, vm)
        self.term.spawn_async(Vte.PtyFlags.DEFAULT, ROOT, argv, None, GLib.SpawnFlags.DEFAULT,
                              None, None, -1, None, self.on_spawned)
        if kind == "vm":
            self.stack.set_visible_child_name("tela")
        else:
            self.stack.set_visible_child_name("console")
            self.term.grab_focus()
        if vm:
            self.select_after = vm
        GLib.timeout_add(800, lambda: (self.refresh(), GLib.SOURCE_REMOVE)[1])
        if self.state:
            self.update_view()
        return True

    def on_spawned(self, _term, pid, error, *_args):
        if error is not None or pid == -1:
            self.job = None
            self.toast(f"Não consegui iniciar: {error.message if error else 'erro'}")

    def on_job_exited(self, _term, status):
        try:
            code = os.waitstatus_to_exitcode(status)   # o VTE entrega o status cru do wait()
        except ValueError:
            code = status
        kind, vm = self.job or (None, None)
        self.job = None
        ok = code == 0
        msgs = {
            "vm": ("VM desligada", "A VM saiu com erro; veja a aba Console"),
            "create": ("VM criada", "A criação falhou; veja a aba Console"),
            "provision": ("Disco criado", "A criação do disco falhou; veja a aba Console"),
            "migrar": ("Migração concluída", "A migração falhou; veja a aba Console"),
            "build": ("Kernel e overlay compilados", "A compilação falhou; veja a aba Console"),
        }
        good, bad = msgs.get(kind, ("Pronto", "Falhou"))
        self.term.feed(f"\r\n[portbench: {'pronto' if ok else f'terminou com código {code}'}]\r\n".encode())
        self.toast(good if ok else bad)
        if ok and kind in ("create", "provision"):
            self.select_after = vm
            self.stack.set_visible_child_name("tela")
        self.refresh()
        if self.closing:
            self.close()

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

    def retry(self):
        v = self.vm()
        if v:
            self.run_job("provision", v["name"], ["provision", v["name"]])

    def new_vm(self):
        if self.state:
            NewVmDialog(self).present(self)

    def stop(self):
        v = self.vm()
        self.btn_stop.set_sensitive(False)
        self.toast(f"Desligando {v['name']}…")
        portbench(["stop", v["name"]], lambda ok, out: (self.toast(last_line(out) or "pronto"), self.refresh()))

    def power(self):
        v = self.vm()
        portbench(["power", v["name"]], lambda ok, out: self.toast(last_line(out)))

    # ------------------------------------------------------------------ pasta das VMs
    def lib_choose(self):
        dlg = Gtk.FileDialog(title="Pasta das VMs", modal=True)
        if self.state:
            dlg.set_initial_folder(Gio.File.new_for_path(self.state["lib"]["path"]))

        def chosen(d, res):
            try:
                folder = d.select_folder_finish(res)
            except GLib.Error:
                return
            self.set_lib([folder.get_path()])

        dlg.select_folder(self, None, chosen)

    def lib_default(self):
        self.set_lib(["--padrao"])

    def set_lib(self, args):
        if self.running_vm() or self.job:
            self.toast("Desligue a VM e espere o comando da aba Console antes de trocar de pasta")
            return

        def done(ok, out):
            self.toast(last_line(out))
            self.sel = None
            self.refresh()

        portbench(["biblioteca", *args], done)

    # ------------------------------------------------------------------ tela (libmks)
    def qemu_appeared(self, conn, _name, _owner):
        Mks.Session.new_for_connection(conn, GLib.PRIORITY_DEFAULT, None, self.on_session)

    def on_session(self, _obj, res):
        try:
            session = Mks.Session.new_for_connection_finish(res)
        except GLib.Error as e:
            self.toast(f"Tela: não conectou ({e.message})")
            return
        screen = session.ref_screen()
        if screen is None:
            return
        self.session = session   # manter a sessão viva
        name = session.get_name() or ""
        self.screen_vm = name[len("portbench-"):] if name.startswith("portbench-") else None
        self.drop_display()
        self.display = Mks.Display(hexpand=True, vexpand=True)
        self.display.set_auto_resize(False)   # o portbench fixa a resolução do aparelho
        self.display.set_screen(screen)
        self.display_holder.append(self.display)
        if self.state:
            self.update_view()
        self.display.grab_focus()

    def qemu_vanished(self, _conn, _name):
        self.session = None
        self.screen_vm = None
        self.drop_display()
        if self.state:
            self.update_view()

    def drop_display(self):
        if self.display is not None:
            self.display_holder.remove(self.display)
            self.display = None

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
        if self.job and self.job[0] != "vm":
            # matar create/provision no meio deixaria o disco conectado (qemu-nbd) e montado
            dlg = Adw.AlertDialog(heading="Ainda há um comando rodando",
                                  body="Espere terminar (aba Console) antes de fechar.")
            dlg.add_response("ok", "Entendi")
            dlg.choose(self, None, None)
            return True
        if not self.job:
            return False
        vm = self.job[1]
        dlg = Adw.AlertDialog(heading="Desligar a VM antes de sair?",
                              body=f"A VM {vm} roda dentro desta janela. "
                                   "Fechar sem desligar seria como tirar a bateria.")
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("stop", "Desligar e sair")
        dlg.set_response_appearance("stop", Adw.ResponseAppearance.SUGGESTED)

        def chosen(d, res):
            if d.choose_finish(res) == "stop":
                self.closing = True
                self.toast("Desligando pelo CFW…")
                portbench(["stop", vm])

        dlg.choose(self, None, chosen)
        return True


def main():
    app = Adw.Application(application_id="games.portbench.Bancada")
    app.connect("activate", lambda a: (a.get_active_window() or Window(a)).present())
    return app.run(sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())

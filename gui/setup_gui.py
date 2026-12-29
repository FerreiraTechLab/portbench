#!/usr/bin/env python3
"""Assistente de primeira instalação. Só precisa de GTK4 e PyGObject para abrir."""
import json
from pathlib import Path
import sys
import tempfile

try:
    import gi
    gi.require_version("Gtk", "4.0")
except (ImportError, ValueError):
    sys.exit("portbench: o assistente precisa de GTK4 e PyGObject. Instale python3-gobject e gtk4 (Fedora), "
             "python3-gi e gir1.2-gtk-4.0 (Debian e Ubuntu) ou python-gobject e gtk4 (Arch), "
             "ou rode ./portbench setup pelo terminal.")
from gi.repository import Gio, GLib, Gtk, Pango  # noqa: E402

import desktop  # noqa: E402
import libmks_local  # noqa: E402

try:
    gi.require_version("Adw", "1")
    from gi.repository import Adw
except (ImportError, ValueError):
    Adw = None
if Adw is not None and not hasattr(Adw, "ToolbarView"):
    Adw = None

PORTBENCH = str(Path(__file__).resolve().parents[1] / "portbench")
Application = Adw.Application if Adw else Gtk.Application
ApplicationWindow = Adw.ApplicationWindow if Adw else Gtk.ApplicationWindow

CSS = """
.setup-window .setup-emblem {
  min-height: 64px;
  min-width: 64px;
  border-radius: 20px;
  background-color: alpha(currentColor, 0.08);
}
.setup-window .setup-title { font-size: 1.6em; font-weight: 800; }
.setup-window .setup-row-title { font-weight: 700; }
.setup-window .setup-row { padding: 12px 16px; }
.setup-window .setup-progress { padding: 14px 16px; border-radius: 12px; background-color: alpha(currentColor, 0.05); }
.setup-window .setup-footer { padding: 10px 16px; }
.setup-window .setup-footer button { padding: 6px 16px; }
.setup-window .setup-log { border-radius: 10px; }
.setup-fallback .setup-summary {
  border-radius: 12px;
  border: 1px solid alpha(currentColor, 0.12);
  background-color: alpha(currentColor, 0.04);
}
.setup-fallback .setup-summary row + row { border-top: 1px solid alpha(currentColor, 0.10); }
"""


class SetupWindow(ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Preparar o portbench", default_width=660, default_height=520)
        self.work = None
        self.ready = False
        self.connect("close-request", lambda _w: self.work is not None)
        self.add_css_class("setup-window")
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS.encode())
        Gtk.StyleContext.add_provider_for_display(self.get_display(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=18, margin_top=24, margin_bottom=24,
                      margin_start=24, margin_end=24)
        hero = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.emblem = Gtk.Image(pixel_size=34, halign=Gtk.Align.CENTER, css_classes=["setup-emblem"])
        self.title = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, css_classes=["setup-title"])
        self.description = Gtk.Label(wrap=True, justify=Gtk.Justification.CENTER, css_classes=["dim-label"])
        for widget in (self.emblem, self.title, self.description):
            hero.append(widget)
        box.append(hero)

        self.summary = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE, visible=False,
                                   css_classes=["boxed-list", "setup-summary"])
        box.append(self.summary)
        self.progress = Gtk.ProgressBar(show_text=True)
        self.progress_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, visible=False, css_classes=["setup-progress"])
        self.progress_box.append(self.progress)
        box.append(self.progress_box)

        self.log = Gtk.TextView(editable=False, monospace=True, cursor_visible=False, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                                top_margin=10, bottom_margin=10, left_margin=12, right_margin=12)
        log_scroll = Gtk.ScrolledWindow(child=self.log, min_content_height=100, max_content_height=170,
                                        propagate_natural_height=True, has_frame=True, css_classes=["setup-log"])
        self.details = Gtk.ToggleButton(visible=False, halign=Gtk.Align.START, css_classes=["flat"])
        details_label = Gtk.Box(spacing=8)
        details_label.append(Gtk.Image(icon_name="utilities-terminal-symbolic"))
        self.details_text = Gtk.Label()
        details_label.append(self.details_text)
        self.details.set_child(details_label)
        self.log_revealer = Gtk.Revealer(child=log_scroll, transition_type=Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.details.connect("toggled", lambda b: self.log_revealer.set_reveal_child(b.get_active()))
        details_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        details_box.append(self.details)
        details_box.append(self.log_revealer)
        box.append(details_box)

        buttons = Gtk.Box(spacing=8, halign=Gtk.Align.END, css_classes=["setup-footer"])
        self.close_button = Gtk.Button(label="Fechar")
        self.close_button.connect("clicked", lambda _b: self.close())
        buttons.append(self.close_button)
        self.action = Gtk.Button(label="Preparar", sensitive=False, css_classes=["suggested-action"])
        self.action.connect("clicked", self.on_action)
        buttons.append(self.action)

        if Adw:
            content = Adw.Clamp(child=box, maximum_size=570, tightening_threshold=460)
            view = Adw.ToolbarView(content=Gtk.ScrolledWindow(child=content, hscrollbar_policy=Gtk.PolicyType.NEVER),
                                   bottom_bar_style=Adw.ToolbarStyle.RAISED)
            view.add_top_bar(Adw.HeaderBar())
            view.add_bottom_bar(buttons)
            self.set_content(view)
        else:
            self.add_css_class("setup-fallback")
            self.set_titlebar(Gtk.HeaderBar())
            view = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
            view.append(Gtk.ScrolledWindow(child=box, hscrollbar_policy=Gtk.PolicyType.NEVER, vexpand=True))
            view.append(Gtk.Separator())
            view.append(buttons)
            self.set_child(view)
        self.check()

    def heading(self, title, description, icon="system-software-install-symbolic"):
        self.emblem.set_from_icon_name(icon)
        self.title.set_label(title)
        self.description.set_label(description)

    def show_summary(self, state):
        rows = [("computer-symbolic", "Sistema", state["sistema"]),
                ("drive-harddisk-symbolic", "Biblioteca de VMs", state["biblioteca"])]
        rows.append(("network-wired-symbolic", "Redes virtuais", state["redes"]["resumo"]))
        count = len(state["pacotes"])
        if count:
            text = f"{count} pacotes serão instalados" if count > 1 else "1 pacote será instalado"
            rows.append(("package-x-generic-symbolic", "Pacotes do sistema", text + ". O sistema pedirá autorização."))
        if state["componentes"]:
            names = {"kernel": "Kernel", "overlay": "overlay comum", "libmks": "tela da interface (libmks)"}
            text = " e ".join(names[c] for c in state["componentes"])
            rows.append(("folder-download-symbolic", "Componentes da VM", text[0].upper() + text[1:]))
        app = {"falta": "A CLI (portbench no terminal) e o atalho no menu serão instalados para o seu usuário, "
                        "sem depender do clone ou da AppImage.",
               "antiga": "A instalação para o seu usuário (CLI e atalho no menu) será atualizada para esta versão.",
               "ok": "A CLI (portbench no terminal) e o atalho no menu estão instalados."}.get(state.get("aplicativo"))
        if app:
            rows.append(("utilities-terminal-symbolic", "portbench para o seu usuário", app))
        for icon, title, text in rows:
            row = Gtk.ListBoxRow(activatable=False, selectable=False, focusable=False)
            inner = Gtk.Box(spacing=12, css_classes=["setup-row"])
            inner.append(Gtk.Image(icon_name=icon, pixel_size=20))
            labels = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, hexpand=True)
            labels.append(Gtk.Label(label=title, xalign=0, css_classes=["setup-row-title"]))
            labels.append(Gtk.Label(label=text, xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                                    selectable=True, css_classes=["dim-label"]))
            inner.append(labels)
            row.set_child(inner)
            self.summary.append(row)
        self.summary.set_visible(True)

    def show_details(self, label, content, expanded=False):
        self.log.get_buffer().set_text(content)
        self.details_text.set_label(label)
        self.details.set_visible(bool(content))
        self.details.set_active(expanded)

    def call(self, args, done, progress=None):
        flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE
        launcher = Gio.SubprocessLauncher.new(flags)
        if progress is not None:
            launcher.setenv("PORTBENCH_GUI_AUTH", "1", True)
            launcher.setenv("PORTBENCH_PROGRESS", str(progress), True)
            launcher.unsetenv("PORTBENCH_NESTED")
        try:
            proc = launcher.spawnv([PORTBENCH, *args])
        except GLib.Error as e:
            done(1, e.message)
            return

        def finished(p, result):
            try:
                _ok, out, _err = p.communicate_utf8_finish(result)
            except GLib.Error as e:
                done(1, e.message)
                return
            done(p.get_exit_status() if p.get_if_exited() else 1, out or "")

        proc.communicate_utf8_async(None, None, finished)

    def check(self):
        self.heading("Verificando este computador", "Identificando o sistema e os componentes instalados…")

        def checked(code, output):
            try:
                if code:
                    raise ValueError
                state = json.loads(output)
            except ValueError:
                self.heading("Falha na verificação", "Confira os detalhes ou execute ./portbench setup no terminal.",
                             "dialog-error-symbolic")
                self.show_details("Ver detalhes", output, expanded=True)
                return
            if not state["disponivel"]:
                reason = state.get("motivo") or "a preparação automática atende Fedora, Debian, Ubuntu, Arch e derivadas"
                self.heading("Preparação indisponível", f"Sistema detectado: {state['sistema']}. "
                             f"{reason[0].upper()}{reason[1:]}.", "dialog-warning-symbolic")
                self.show_details("Ver o que a bancada usa", "\n".join(state.get("necessarios") or []))
                return
            packages = state["pacotes"]
            components = state["componentes"]
            # a instalação para o usuário (CLI e menu) também precisa estar em dia: sem isso, um computador que já
            # tinha tudo nunca rodaria o setup e a CLI não seria instalada
            self.ready = not packages and not components and state.get("aplicativo") in ("ok", "pacote")
            self.show_summary(state)
            if self.ready:
                self.heading("O portbench está pronto", "Abra a bancada para começar.", "object-select-symbolic")
                self.action.set_label("Abrir o portbench")
            else:
                self.heading("Revise a instalação", "Confira os pacotes e o destino dos componentes da bancada.")
                self.show_details("Ver pacotes do sistema", "\n".join(packages))
            self.action.set_sensitive(True)

        self.call(["setup", "--estado"], checked)

    def on_action(self, _button):
        if self.ready:
            try:
                for namespace, version in (("Adw", "1"), ("Vte", "3.91")):
                    gi.require_version(namespace, version)
                # a do sistema ou a baixada (portbench libmks baixar): a interface a põe no caminho ao abrir
                namespace, version = "Mks", "1"
                if not libmks_local.available():
                    raise ValueError
            except ValueError:
                self.heading("A interface principal requer mais dependências",
                             f"Falta a biblioteca {namespace} {version}. A CLI está disponível com portbench help.",
                             "dialog-warning-symbolic")
                return
            try:
                Gio.Subprocess.new([PORTBENCH, "gui"], Gio.SubprocessFlags.NONE)
            except GLib.Error as e:
                self.heading("Falha ao abrir o portbench", e.message, "dialog-error-symbolic")
                return
            self.close()
            return

        self.work = tempfile.TemporaryDirectory(prefix="portbench-setup-")
        progress = Path(self.work.name) / "progresso"
        self.heading("Preparando o portbench", "A instalação pode levar alguns minutos.")
        self.summary.set_visible(False)
        self.show_details("Ver detalhes", "")
        self.progress_box.set_visible(True)
        self.progress.set_text("Iniciando…")
        self.action.set_sensitive(False)
        self.close_button.set_sensitive(False)
        GLib.timeout_add(200, self.poll, progress)

        def finished(code, output):
            self.work.cleanup()
            self.work = None
            self.ready = code == 0
            self.progress_box.set_visible(False)
            self.close_button.set_sensitive(True)
            self.action.set_label("Abrir o portbench" if self.ready else "Tentar de novo")
            self.action.set_sensitive(True)
            if self.ready:
                self.heading("O portbench está pronto", "Abra a bancada para criar sua primeira VM.", "object-select-symbolic")
            elif code == 126:
                self.heading("Autorização cancelada", "Você pode retomar a instalação quando quiser.", "dialog-warning-symbolic")
            else:
                self.heading("A instalação parou", "Confira o erro abaixo e tente novamente.", "dialog-error-symbolic")
            self.show_details("Ver saída da instalação", output, expanded=code not in (0, 126))

        self.call(["setup"], finished, progress)

    def poll(self, path):
        if self.work is None or path.parent != Path(self.work.name):
            return GLib.SOURCE_REMOVE
        try:
            for line in reversed(path.read_text().splitlines()):
                kind, _, message = line.partition("\t")
                if kind == "pct" and message.isdigit():
                    percent = min(int(message), 100)
                    self.progress.set_fraction(percent / 100)
                    self.progress.set_text(f"{percent}%")
                    return GLib.SOURCE_CONTINUE
                if kind in ("stage", "admin"):
                    self.progress.set_text(message)
                    break
        except FileNotFoundError:
            pass
        self.progress.pulse()
        return GLib.SOURCE_CONTINUE


def main():
    app = Application(application_id=desktop.SETUP_ID)
    desktop.configure(app)
    app.connect("activate", lambda a: (a.get_active_window() or SetupWindow(a)).present())
    return app.run(sys.argv[:1])


if __name__ == "__main__":
    sys.exit(main())

"""Ícone e atalhos da bancada e do assistente no menu de aplicativos.

Também roda sozinho, para o lib/instalar.sh (sem abrir janela, sem precisar do GTK):
    desktop.py registrar <raiz>   cria ou atualiza os atalhos apontando para <raiz>/portbench
    desktop.py remover            remove os atalhos que o portbench gerou
"""
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

import gi

gi.require_version("GLib", "2.0")
from gi.repository import GLib  # noqa: E402


BANCADA_ID = "games.portbench.Bancada"
SETUP_ID = "games.portbench.Setup"
ICON = "games.portbench"
ROOT = Path(__file__).resolve().parents[1]
GENERATED = b"# Gerado pelo portbench\n"


def save(path, data, *, generated=False):
    try:
        previous = path.read_bytes()
    except FileNotFoundError:
        previous = None
    if previous == data:
        return
    if generated and previous is not None and not previous.startswith(GENERATED):
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        staged = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.close()
            staged.replace(path)
        finally:
            staged.unlink(missing_ok=True)


def installed_root(data_home):
    """A instalação do usuário (lib/instalar.sh), se houver: o caminho estável portbench-app/atual."""
    atual = data_home / "portbench-app" / "atual"
    return atual if (atual / "portbench").is_file() else None


def register(root, data_home):
    icon = data_home / "icons" / f"{ICON}.png"
    save(icon, (root / "image" / "icon.png").read_bytes())
    # O Exec tem escape próprio, além do escape que o KeyFile aplica ao gravar o valor.
    quoted = str(root / "portbench").replace("%", "%%").translate(str.maketrans({c: "\\" + c for c in '\\"`$'}))
    group = "Desktop Entry"
    for app_id, name, command in ((BANCADA_ID, "portbench", "gui"), (SETUP_ID, "Preparar o portbench", "setup --gui")):
        entry = GLib.KeyFile()
        entry.set_string(group, "Type", "Application")
        entry.set_string(group, "Name", name)
        entry.set_string(group, "Exec", f'/bin/bash "{quoted}" {command}')
        entry.set_string(group, "Icon", str(icon))
        entry.set_string(group, "StartupWMClass", app_id)
        entry.set_string(group, "Categories", "Utility;")
        entry.set_boolean(group, "StartupNotify", True)
        entry.set_boolean(group, "Terminal", False)
        if app_id == SETUP_ID:
            # Mantém a associação da janela ao ícone, sem uma entrada na grade de aplicativos.
            entry.set_boolean(group, "NoDisplay", True)
        text, _length = entry.to_data()
        save(data_home / "applications" / f"{app_id}.desktop", GENERATED + text.encode(),
             generated=True)
    return icon.parent


def unregister(data_home):
    """Remove só o que o portbench gerou (os atalhos com a marca GENERATED e o ícone)."""
    for app_id in (BANCADA_ID, SETUP_ID):
        path = data_home / "applications" / f"{app_id}.desktop"
        try:
            if path.read_bytes().startswith(GENERATED):
                path.unlink()
        except FileNotFoundError:
            pass
    (data_home / "icons" / f"{ICON}.png").unlink(missing_ok=True)


def configure(app):
    data_home = Path(GLib.get_user_data_dir())
    try:
        if (ROOT / ".pacote-sistema").is_file():
            # O pacote já fornece os atalhos. Retira só os que uma execução anterior gerou no perfil.
            share = ROOT.parent.parent / "share"
            icons = share / "pixmaps"
            for app_id in (BANCADA_ID, SETUP_ID):
                path = data_home / "applications" / f"{app_id}.desktop"
                if (share / "applications" / path.name).is_file() and path.is_file() and path.read_bytes().startswith(GENERATED):
                    path.unlink(missing_ok=True)
        else:
            # Com o portbench instalado para o usuário, os atalhos apontam para a instalação (portbench-app/atual),
            # mesmo que esta interface tenha sido aberta de um clone: o clone pode sumir ou mudar de lugar.
            icons = register(installed_root(data_home) or ROOT, data_home)
    except OSError as error:
        print(f"portbench: não consegui registrar o ícone e os atalhos: {error}", file=sys.stderr)
        return

    def startup(_app):
        gi.require_version("Gdk", "4.0")
        gi.require_version("Gtk", "4.0")
        from gi.repository import Gdk, Gtk
        display = Gdk.Display.get_default()
        if display is not None:
            theme = Gtk.IconTheme.get_for_display(display)
            theme.set_search_path([str(icons), *theme.get_search_path()])
            Gtk.Window.set_default_icon_name(ICON)

    app.connect("startup", startup)


def main(argv):
    data_home = Path(GLib.get_user_data_dir())
    if len(argv) == 2 and argv[0] == "registrar":
        register(Path(argv[1]), data_home)
        return 0
    if argv == ["remover"]:
        unregister(data_home)
        return 0
    print("uso: desktop.py registrar <raiz> | remover", file=sys.stderr)
    return 2


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except OSError as e:
        print(f"portbench: atalhos do menu: {e}", file=sys.stderr)
        sys.exit(1)

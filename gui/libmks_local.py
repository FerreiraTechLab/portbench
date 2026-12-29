"""gui/libmks_local.py — a libmks baixada pelo portbench, para as distros que não a empacotam (docs/plano-distros.md).

A do sistema tem preferência (o Fedora a empacota). Sem ela, a interface usa a de <pasta do PC>/comum/libmks
(portbench libmks baixar). O typelib pede a biblioteca pelo nome (libmks-1.so.0), e o carregador do sistema só lê o
LD_LIBRARY_PATH quando o processo começa: por isso o processo se reinicia uma vez com os caminhos definidos, antes de
carregar o GTK. Sem dependências além da biblioteca padrão e do PyGObject.
"""
import os
import sys

MARK = "PORTBENCH_LIBMKS"   # caminho da libmks local já em uso neste processo (evita reiniciar em laço)


def folder():
    """A pasta da libmks local, se estiver instalada; senão None. Mesma regra do "portbench libmks"."""
    data = os.environ.get("PORTBENCH_DATA")
    base = data or os.path.join(os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "portbench")
    d = os.path.join(base, "comum", "libmks")
    return d if os.path.isfile(os.path.join(d, "girepository-1.0", "Mks-1.typelib")) else None


def system_has():
    """O PyGObject acha um Mks 1 sem a ajuda daqui (a do sistema, ou a local já no caminho deste processo)."""
    try:
        import gi
        gi.require_version("Mks", "1")
        return True
    except (ImportError, ValueError):
        return False


def available():
    """Há uma libmks para a interface: a do sistema ou a local."""
    return system_has() or folder() is not None


def env_with(d, env=None):
    """O ambiente com a libmks local na frente do caminho de typelibs e de bibliotecas."""
    env = dict(os.environ if env is None else env)
    for var, sub in (("GI_TYPELIB_PATH", "girepository-1.0"), ("LD_LIBRARY_PATH", "lib")):
        env[var] = os.pathsep.join([os.path.join(d, sub)] + [p for p in env.get(var, "").split(os.pathsep) if p])
    env[MARK] = d
    return env


def ensure():
    """Chame antes de gi.require_version("Mks"): sem a do sistema e com a local instalada, reinicia este processo com
    ela no caminho. Volta normalmente quando não há o que fazer (a do sistema existe, ou não há nenhuma)."""
    if os.environ.get(MARK) or system_has():
        return
    d = folder()
    if d is None:
        return
    os.execve(sys.executable, [sys.executable] + sys.argv, env_with(d))

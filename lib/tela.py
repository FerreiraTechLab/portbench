#!/usr/bin/env python3
"""lib/tela.py: captura a tela de uma VM ligada com a tela por D-Bus (portbench run --display dbus, a da interface).

uso: tela.py <barramento da VM (<vm>.bus)> <saída.png> [--espera S]

O screendump do QEMU não serve aqui: com a placa virgl, a imagem fica só na GPU ("no surface"). Este script se
registra no QEMU como mais um ouvinte da tela (org.qemu.Display1.Console.RegisterListener), como a interface faz.
No Linux, o QEMU manda uma tela de GPU só como dmabuf (ScanoutDMABUF, o buffer da GPU do PC, a cada troca de buffer,
e UpdateDMABUF a cada quadro). O buffer é lido com mmap (linear ou X-tiled da Intel) dentro da resposta ao primeiro
UpdateDMABUF depois de 0,3 s: até responder, o QEMU segura a tela da VM, e um jogo que alterna 2-3 buffers não
desenha por cima durante a leitura. Tela parada (sem quadros): lê depois de --espera s (padrão 0,5). Máximo 5 s.
"""
import fcntl
import mmap
import os
import socket
import struct
import sys
import time
import zlib

import gi

gi.require_version("Gio", "2.0")
from gi.repository import Gio, GLib  # noqa: E402

LISTENER_XML = """
<node>
  <interface name="org.qemu.Display1.Listener">
    <method name="Scanout">
      <arg type="u" name="width" direction="in"/><arg type="u" name="height" direction="in"/>
      <arg type="u" name="stride" direction="in"/><arg type="u" name="pixman_format" direction="in"/>
      <arg type="ay" name="data" direction="in"><annotation name="org.gtk.GDBus.C.ForceGVariant" value="true"/></arg>
    </method>
    <method name="Update">
      <arg type="i" name="x" direction="in"/><arg type="i" name="y" direction="in"/>
      <arg type="i" name="width" direction="in"/><arg type="i" name="height" direction="in"/>
      <arg type="u" name="stride" direction="in"/><arg type="u" name="pixman_format" direction="in"/>
      <arg type="ay" name="data" direction="in"><annotation name="org.gtk.GDBus.C.ForceGVariant" value="true"/></arg>
    </method>
    <method name="ScanoutDMABUF">
      <arg type="h" name="dmabuf" direction="in"/><arg type="u" name="width" direction="in"/>
      <arg type="u" name="height" direction="in"/><arg type="u" name="stride" direction="in"/>
      <arg type="u" name="fourcc" direction="in"/><arg type="t" name="modifier" direction="in"/>
      <arg type="b" name="y0_top" direction="in"/>
    </method>
    <method name="UpdateDMABUF">
      <arg type="i" name="x" direction="in"/><arg type="i" name="y" direction="in"/>
      <arg type="i" name="width" direction="in"/><arg type="i" name="height" direction="in"/>
    </method>
    <method name="Disable"/>
    <method name="MouseSet">
      <arg type="i" name="x" direction="in"/><arg type="i" name="y" direction="in"/><arg type="i" name="on" direction="in"/>
    </method>
    <method name="CursorDefine">
      <arg type="i" name="width" direction="in"/><arg type="i" name="height" direction="in"/>
      <arg type="i" name="hot_x" direction="in"/><arg type="i" name="hot_y" direction="in"/>
      <arg type="ay" name="data" direction="in"><annotation name="org.gtk.GDBus.C.ForceGVariant" value="true"/></arg>
    </method>
    <property name="Interfaces" type="as" access="read"/>
  </interface>
</node>
"""
# formatos do pixman que o QEMU usa (32 bits, little-endian: bytes B G R X/A na memória)
FORMATS_BGRX = {0x20020888, 0x20028888}   # PIXMAN_x8r8g8b8, PIXMAN_a8r8g8b8
# fourcc do DRM (dmabuf): ordem dos bytes na memória
FOURCC_ORDER = {0x34324241: "RGBA", 0x34324258: "RGBX",     # AB24, XB24
                0x34325241: "BGRA", 0x34325258: "BGRX"}     # AR24, XR24
MOD_LINEAR, MOD_INVALID, MOD_I915_X = 0, 0x00FFFFFFFFFFFFFF, 0x0100000000000001
DMA_BUF_IOCTL_SYNC = 0x40086200            # _IOW('b', 0, struct dma_buf_sync)
DMA_BUF_SYNC_READ, DMA_BUF_SYNC_END = 1, 4


def read_dmabuf(fd, w, h, stride, fourcc, modifier, y0_top):
    """A imagem de um dmabuf (a tela da VM na GPU do PC) em RGB. Linear ou X-tiled da Intel (ladrilhos de 512 bytes
    x 8 linhas, um atrás do outro). Com o virgl, o QEMU manda y0_top falso (a textura no OpenGL tem a origem embaixo),
    mas na memória as linhas já vêm de cima para baixo: vira-se só com y0_top verdadeiro (conferido numa captura)."""
    order = FOURCC_ORDER.get(fourcc)
    if order is None:
        raise ValueError(f"formato de dmabuf não suportado: 0x{fourcc:08x}")
    if modifier not in (MOD_LINEAR, MOD_INVALID, MOD_I915_X):
        raise ValueError(f"organização de dmabuf não suportada (modifier 0x{modifier:016x})")
    rows = (h + 7) // 8 * 8 if modifier == MOD_I915_X else h
    size = stride * rows
    m = mmap.mmap(fd, size, mmap.MAP_SHARED, mmap.PROT_READ)
    fcntl.ioctl(fd, DMA_BUF_IOCTL_SYNC, (DMA_BUF_SYNC_READ).to_bytes(8, "little"))
    try:
        buf = m[:size]
    finally:
        fcntl.ioctl(fd, DMA_BUF_IOCTL_SYNC, (DMA_BUF_SYNC_READ | DMA_BUF_SYNC_END).to_bytes(8, "little"))
        m.close()
    if modifier == MOD_I915_X:
        tiles_x = stride // 512
        lin = bytearray(stride * rows)
        for y in range(rows):
            base = (y // 8) * tiles_x * 4096 + (y % 8) * 512
            for t in range(tiles_x):
                o = base + t * 4096
                lin[y * stride + t * 512: y * stride + t * 512 + 512] = buf[o:o + 512]
        buf = lin
    r, g, b = order.index("R"), order.index("G"), order.index("B")
    rgb = bytearray(w * h * 3)
    for y in range(h):
        sy = h - 1 - y if y0_top else y
        row = buf[sy * stride: sy * stride + w * 4]
        o = y * w * 3
        rgb[o:o + w * 3:3], rgb[o + 1:o + w * 3:3], rgb[o + 2:o + w * 3:3] = row[r::4], row[g::4], row[b::4]
    return rgb


class Capture:
    def __init__(self, idle):
        self.idle = idle
        self.w = self.h = 0
        self.rgb = None          # bytearray w*h*3
        self.frames = 0
        self.error = None
        self.loop = GLib.MainLoop()
        self.timer = 0
        self.dmabuf = None       # (fd, w, h, stride, fourcc, modifier, y0_top) da última ScanoutDMABUF
        self.after = time.monotonic() + 0.3   # o primeiro quadro depois disto é o capturado

    def mark(self, what=""):
        """Chegou quadro: espera --espera s sem novidade antes de gravar (tela parada)."""
        if os.environ.get("PORTBENCH_TELA_DEBUG"):
            print(f"tela: {what}", file=sys.stderr)
        self.frames += 1
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(int(self.idle * 1000), self.grab_and_quit)

    def grab_and_quit(self):
        """Lê o buffer anunciado por último e encerra. Chamado dentro do UpdateDMABUF (antes de responder: o QEMU
        segura a tela da VM até a resposta, então o buffer não muda durante a leitura) ou quando a tela fica parada."""
        if self.dmabuf is not None and self.rgb is None:
            try:
                self.rgb = read_dmabuf(*self.dmabuf)
            except (OSError, ValueError) as e:
                self.error = f"não consegui ler a tela da GPU: {e}"
        self.timer = 0
        self.loop.quit()
        return GLib.SOURCE_REMOVE

    def put(self, x, y, w, h, stride, fmt, data):
        if fmt not in FORMATS_BGRX:
            self.error = f"formato de pixel não suportado: 0x{fmt:08x}"
            self.loop.quit()
            return
        for row in range(h):
            src = data[row * stride: row * stride + w * 4]
            o = ((y + row) * self.w + x) * 3
            line = bytearray(w * 3)
            line[0::3], line[1::3], line[2::3] = src[2::4], src[1::4], src[0::4]
            self.rgb[o:o + w * 3] = line
        self.frames += 1
        if self.timer:
            GLib.source_remove(self.timer)
        self.timer = GLib.timeout_add(int(self.idle * 1000), self.loop.quit)

    def call(self, _conn, _sender, _path, _iface, method, params, inv):
        if method == "Scanout":
            w, h, stride, fmt, data = params.unpack()
            self.w, self.h = w, h
            self.rgb = bytearray(w * h * 3)
            self.put(0, 0, w, h, stride, fmt, bytes(data))
        elif method == "Update" and self.rgb is not None:
            x, y, w, h, stride, fmt, data = params.unpack()
            self.put(x, y, w, h, stride, fmt, bytes(data))
        elif method == "ScanoutDMABUF":
            # a tela na GPU (virgl): o buffer da vez. Um jogo rápido alterna 2-3 buffers (um ScanoutDMABUF por quadro);
            # só dá para ler o atual enquanto o QEMU espera a resposta do UpdateDMABUF que vem logo depois
            _h, w, h, stride, fourcc, mod, y0 = params.unpack()
            fds = inv.get_message().get_unix_fd_list()
            if fds and fds.get_length():
                if self.dmabuf:
                    os.close(self.dmabuf[0])
                self.dmabuf = (fds.get(0), w, h, stride, fourcc, mod, y0)
                self.w, self.h = w, h
                st = os.fstat(self.dmabuf[0])
                self.mark(f"ScanoutDMABUF ino={st.st_ino} {w}x{h} y0_top={y0}")
        elif method == "UpdateDMABUF":
            self.mark("UpdateDMABUF " + str(params.unpack()))
            if time.monotonic() >= self.after:     # já passou o tempo pedido: este quadro é o da captura
                self.grab_and_quit()
        elif method == "Disable":
            self.error = "a VM desligou a tela"
            self.loop.quit()
        inv.return_value(None)

    @staticmethod
    def prop(_conn, _sender, _path, _iface, name):
        return GLib.Variant("as", []) if name == "Interfaces" else None


def write_png(path, w, h, rgb):
    raw = b"".join(b"\x00" + bytes(rgb[r * w * 3:(r + 1) * w * 3]) for r in range(h))

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) +
                chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b""))
    os.replace(tmp, path)


def main():
    args = sys.argv[1:]
    idle = 0.5
    if "--espera" in args:
        i = args.index("--espera")
        idle = float(args[i + 1].replace(",", "."))
        del args[i:i + 2]
    if len(args) != 2:
        sys.exit(__doc__)
    bus_path, out = args
    if not os.path.exists(bus_path):
        sys.exit("tela: a VM não está com a tela por D-Bus (ligue pela interface, ou: portbench run <vm> --display dbus)")
    cap = Capture(idle)
    bus = Gio.DBusConnection.new_for_address_sync(
        f"unix:path={bus_path}",
        Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT | Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION, None, None)

    # conexão só entre nós e o QEMU, na qual ele chama os métodos do nosso ouvinte
    ours, theirs = socket.socketpair(socket.AF_UNIX, socket.SOCK_STREAM)
    stream = Gio.Socket.new_from_fd(ours.detach()).connection_factory_create_connection()
    fdlist = Gio.UnixFDList.new()
    fdlist.append(theirs.fileno())
    theirs.close()

    def registered(conn, res):
        try:
            conn.call_with_unix_fd_list_finish(res)
        except GLib.Error as e:
            cap.error = f"o QEMU recusou o ouvinte: {e.message}"
            cap.loop.quit()

    bus.call_with_unix_fd_list("org.qemu", "/org/qemu/Display1/Console_0", "org.qemu.Display1.Console",
                               "RegisterListener", GLib.Variant("(h)", (0,)), None, Gio.DBusCallFlags.NONE, 5000,
                               fdlist, None, registered)
    holder = {}

    def peer_ready(_src, res):
        try:
            peer = Gio.DBusConnection.new_finish(res)
        except GLib.Error as e:
            cap.error = f"a conexão com o QEMU falhou: {e.message}"
            cap.loop.quit()
            return
        holder["peer"] = peer
        info = Gio.DBusNodeInfo.new_for_xml(LISTENER_XML).interfaces[0]
        peer.register_object("/org/qemu/Display1/Listener", info, cap.call, cap.prop, None)
        peer.start_message_processing()

    # nesta conexão o QEMU é o servidor (autentica com um guid dele) e o ouvinte, o cliente (ui/dbus-console.c)
    Gio.DBusConnection.new(stream, None,
                           Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT |
                           Gio.DBusConnectionFlags.DELAY_MESSAGE_PROCESSING, None, None, peer_ready)
    GLib.timeout_add_seconds(5, cap.loop.quit)   # no máximo 5 s
    cap.loop.run()
    if "peer" in holder:
        holder["peer"].close_sync(None)          # o QEMU solta o ouvinte quando a conexão fecha
    if cap.dmabuf is not None:
        if cap.rgb is None and cap.error is None:   # 5 s sem chance de ler (raro): lê como estiver
            cap.grab_and_quit()
        os.close(cap.dmabuf[0])
    if cap.rgb is None:
        sys.exit(f"tela: {cap.error or 'o QEMU não mandou nenhum quadro em 5 s'}")
    write_png(out, cap.w, cap.h, cap.rgb)
    print(f"{out} ({cap.w}x{cap.h})")


if __name__ == "__main__":
    main()

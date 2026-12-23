"""Trânsito em memória, incluindo regras, isolamento e filtros do VR."""
import socket
import unittest
from unittest.mock import Mock

from test_interrupcoes import canal, ip, rede, vr

t = vr.transito


class Transito(unittest.TestCase):
    def casa(self, modo, i):
        r = vr.Roteador(None, dict(rede(50+i), cenario=modo))
        r.estado.estado = "ativa"
        r.qemu = Mock(pid=1)
        vm = next(iter(r.vms))
        r.clientes[vm] = canal()
        r.wan = canal()
        net = r.transito
        net.indice = i
        net.publico = t.PUBLICO if net.cgnat else f"192.0.2.{i+1}"
        net.wan = f"100.64.0.{i+1}" if net.cgnat else net.publico
        net.prefixo = "teste"
        net.canal = Mock()
        if modo in vr.ip6.CENARIOS:
            r.v6 = vr.ip6.Rede6(r, vr.enviar)  # o VR cria ao iniciar; sem ele o filtro por família não age
        return r, vm

    def test_duas_camadas(self):
        r, vm = self.casa("cgnat", 1)
        net = r.transito
        for proto in ("TCP", "UDP"):
            a = net.origem(vm, proto, 3400, t.SERVIDOR, 7000)
            b = net.origem(vm, proto, 3400, t.PUBLICO, t.BASE)
            self.assertNotEqual(a, b)
            self.assertEqual(t.casa(t.PUBLICO, a), 1)
            self.assertEqual(net.regras[proto, a]["wan"], net.regras[proto, b]["wan"])
            self.assertEqual(net.origem(vm, proto, 3400, t.PUBLICO, t.BASE), b)
        r.liberar(vm)
        self.assertFalse(net.regras or net.domesticas)

    def test_firewall_e_porta(self):
        for modo in t.CENARIOS:
            r, vm = self.casa(modo, 0)
            net = r.transito
            r.monitor = Mock()
            r.portas.cfg["upnp"] = True
            r.portas.mapear(vm, "upnp", "UDP", 3300, t.BASE, 60)
            r.monitor.assert_not_called()
            self.assertEqual(r.portas.externo, net.wan)
            q = bytes(12) + ip.IP + ip.ipv4_udp(ip.endereco("192.0.2.2"), ip.endereco(net.publico),
                                                 45000, t.BASE, b"ola")
            r.bloqueios.udp = True
            net.receber(q)
            r.clientes[vm].write.assert_not_called()
            r.bloqueios.udp = False
            net.receber(q)
            # Em dual-stack a casa tem IPv4 público como em casas; em ipv6 o IPv4 é só administração.
            publico = modo in ("casas", "dual-stack")
            self.assertEqual(r.clientes[vm].write.called, publico)
            if publico:
                entregue = r.clientes[vm].write.call_args.args[0][4:]
                self.assertEqual(socket.inet_ntoa(entregue[30:34]), r.vms[vm]["ipv4"])
                self.assertEqual(int.from_bytes(entregue[36:38], "big"), 3300)
            r.wan.write.assert_not_called()

    def test_refletor_sem_host(self):
        r, vm = self.casa("casas", 1)
        q = bytes(12) + ip.IP + ip.ipv4_udp(ip.endereco(r.vms[vm]["ipv4"]), ip.endereco(t.SERVIDOR),
                                            3300, 7000, b"teste")
        for online in (False, True):
            r.estado.permitida = online
            r.comutar(q, vm, r.clientes[vm], r.geracao_wan)
            self.assertIn(b"192.0.2.2:17408", r.clientes[vm].write.call_args.args[0])
            r.wan.write.assert_not_called()
        self.assertEqual(len(r.transito.regras), 1)
        self.assertFalse(t.valido(q[:42]))
        self.assertFalse(t.valido(q[:20] + b"\x20\x00" + q[22:]))

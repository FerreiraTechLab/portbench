"""Teste opcional em sessão GTK isolada com uma biblioteca descartável."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


@unittest.skipUnless(os.getenv("PORTBENCH_TESTE_GTK") == "1", "requer sessão GTK de teste")
class RedesGTK(unittest.TestCase):
    def test_painel(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        lib = Path(tmp.name) / "biblioteca"
        self.enterContext(patch.dict(os.environ, PORTBENCH_DATA=str(lib), XDG_CONFIG_HOME=tmp.name,
                                     XDG_CACHE_HOME=tmp.name, XDG_RUNTIME_DIR=tmp.name))
        pasta = lib / "muos"
        pasta.mkdir(parents=True)
        (pasta / "vm.conf").write_text("PROFILE=muos\nSSH_HOST_PORT=2222\n")
        (pasta / "disco.qcow2").touch()
        sys.path.insert(0, str(ROOT / "gui"))
        import portbench_gui as gui

        def esperar(condicao):
            fim = time.monotonic() + 10
            while not condicao():
                self.assertLess(time.monotonic(), fim)
                gui.GLib.MainContext.default().iteration(False)
                time.sleep(.005)

        def cli(*args):
            return json.loads(subprocess.check_output([ROOT / "portbench", *args], timeout=10))

        app = gui.Adw.Application(application_id="org.portbench.TesteE06")
        app.register()
        import setup_gui
        with patch.object(setup_gui.SetupWindow, "check"):
            assistente = setup_gui.SetupWindow(app)
            self.addCleanup(assistente.destroy)
            setup = cli("setup", "--estado")
            assistente.show_summary(setup)
            linha = assistente.summary.get_row_at_index(2)
            self.assertEqual(linha.get_child().get_last_child().get_last_child().get_label(),
                             setup["redes"]["resumo"])
        janela = gui.Window(app)
        self.addCleanup(janela.destroy)
        janela.present()
        esperar(lambda: janela.state)
        janela.show_networks()
        painel = janela.networks
        self.assertFalse(painel.dados[0])
        cli("rede", "criar", "casa", "--json")
        esperar(lambda: painel.dados[0])
        self.assertEqual(painel.dados[0][0]["rede"], "casa")
        painel.nova.emit("clicked")
        dlg = janela.get_visible_dialog()
        form = dlg.get_extra_child()
        form.get_row_at_index(0).set_text("local")
        form.get_row_at_index(1).set_selected(1)
        dlg.emit("response", "ok")
        esperar(lambda: len(painel.dados[0]) == 2)
        self.assertEqual(cli("agente", "rede", "estado", "local")["cenario"], "lan-offline")
        cli("rede", "conectar", "casa", "muos", "--json")
        painel.abrir("casa")
        esperar(lambda: janela.network.escolha() == "casa")
        r = next(r for r in painel.dados[0] if r["rede"] == "casa")
        self.assertEqual(r["vinculos"][0]["perfil"], "muos")
        painel.clonar(None, r)
        copia = janela.get_visible_dialog()
        copia.get_extra_child().get_row_at_index(0).set_text("copia")
        copia.emit("response", "ok")
        esperar(lambda: len(painel.dados[0]) == 3)
        self.assertEqual(cli("agente", "rede", "estado", "copia")["vinculos"], [])

        def widgets(pai):
            yield pai
            filho = pai.get_first_child()
            while filho:
                yield from widgets(filho)
                filho = filho.get_next_sibling()

        editor = painel.editar(None, r)
        controles = list(widgets(editor))
        next(w for w in controles if isinstance(w, gui.Adw.SwitchRow)
             and w.get_title() == "Isolar consoles").set_active(True)
        next(w for w in controles if isinstance(w, gui.Adw.EntryRow)
             and w.get_title() == "muos").set_text("192.168.50.24")
        next(w for w in controles if isinstance(w, gui.Gtk.Button) and w.get_label() == "Salvar").emit("clicked")
        esperar(lambda: any(v["isolamento"] for v in painel.dados[0]))
        editada = cli("agente", "rede", "estado", "casa")
        self.assertEqual(editada["vinculos"][0]["ipv4_reservado"], "192.168.50.24")
        v = dict(r["vinculos"][0], ligada=True, conectada=True)
        ativa = dict(r, estado="ativa", clientes=[v], vinculos=[v], internet_permitida=False)
        self.assertEqual(gui.redes_gui.situacao(ativa), "Queda simulada")
        self.assertEqual(gui.redes_gui.situacao(dict(ativa, falha="Falha no VR")), "Falha no VR")
        painel.atualizar(dict(janela.state, redes=[ativa]))
        with patch.object(painel, "enviar") as enviar:
            painel.confirmar(gui.Gtk.Button(label="Restaurar internet"), ativa)
            alerta = janela.get_visible_dialog()
            self.assertIn("muos", alerta.get_body())
            alerta.emit("response", "ok")
            enviar.assert_called_once_with(["internet", "casa", "on"])
        with patch.object(painel, "enviar") as enviar:
            dlg = painel.servicos(None, ativa)
            next(w for w in widgets(dlg) if isinstance(w, gui.Adw.SwitchRow)
                 and w.get_title() == "UPnP").set_active(True)
            next(w for w in widgets(dlg) if isinstance(w, gui.Gtk.Button)
                 and w.get_label() == "Aplicar").emit("clicked")
            enviar.assert_called_once_with([["servico", "casa", "upnp", "on"]], editor=dlg)
            dlg.close()
        # T08.4: os controles de teste da rede ativa só montam comandos da CLI.
        ref = f"muos@{lib}"
        transito = dict(wan="100.64.0.1", publico="198.51.100.1", nat="simetrico", servidor="203.0.113.1",
                        porta=7000, recusados=0, traducoes=[dict(vm="muos", protocolo="UDP", interna=3300,
                        externa=16384, porta_wan=40000, destino="203.0.113.1", porta_destino=7000)])
        operadora = dict(ativa, cenario="cgnat", transito=transito)
        painel.atualizar(dict(janela.state, redes=[operadora]))
        self.assertIn("Trânsito ativo", gui.redes_gui.situacao(operadora))
        self.assertTrue(any(isinstance(w, gui.Adw.ExpanderRow) and w.get_title() == "Traduções observadas"
                            for w in widgets(painel.vista)))
        familias = dict(ipv4=False, ipv6=True, prefixo="fd42::/64", dns="fd42::3", servidor="fd42::7000",
                        saida_ipv6=False, backend=True, rota_host=False)
        painel.atualizar(dict(janela.state, redes=[dict(ativa, cenario="ipv6", familias=familias)]))
        with patch.object(painel, "enviar") as enviar:
            next(w for w in widgets(painel.vista) if isinstance(w, gui.Gtk.Button)
                 and w.get_label() == "Cortar IPv6").emit("clicked")
            enviar.assert_called_once_with(["familia", "casa", "ipv6", "off"])
        cliente = dict(v, ponto="ap1")
        mesh = dict(ativa, cenario="easymesh", pontos=dict(ap1=True, ap2=True),
                    clientes=[cliente], vinculos=[cliente])
        painel.atualizar(dict(janela.state, redes=[mesh]))
        with patch.object(painel, "enviar") as enviar:
            dlg = painel.mover(None, mesh, cliente, "ap2")
            next(w for w in widgets(dlg) if isinstance(w, gui.Gtk.Button) and w.get_label() == "Mover").emit("clicked")
            enviar.assert_called_once_with(["mover", "casa", ref, "ap2", "--duracao", "0.5"], editor=dlg)
            dlg.close()
        v = dict(v, enlace={"envio": dict(latencia_ms=90, jitter_ms=5, perda_pct=0, banda_kbps=0)})
        ativa = dict(ativa, clientes=[v], vinculos=[v], internet_permitida=True,
                     bloqueios=dict(dns=True, udp=False, entrada=False, https=["example.org"]),
                     interrupcoes=[dict(id=1, alvo="internet", duracao_s=10, inicio="10:00:00",
                                        fim="10:00:10", estado="ativa")])
        painel.atualizar(dict(janela.state, redes=[ativa]))
        rotulos = {w.get_title(): w.get_subtitle() for w in widgets(painel.vista)
                   if isinstance(w, gui.Adw.ActionRow)}
        self.assertEqual(rotulos["Bloqueios seletivos"], "DNS, HTTPS example.org")
        self.assertIn("muos envio: 90 ms ±5, 0%, banda livre", rotulos["Atraso, perda e banda"])
        self.assertIn("internet por 10 s", rotulos["Quedas programadas"])

        def achar(dlg, tipo, titulo):
            return next(w for w in widgets(dlg) if isinstance(w, tipo) and w.get_title() == titulo)

        def botao(dlg, rotulo):
            return next(w for w in widgets(dlg) if isinstance(w, gui.Gtk.Button) and w.get_label() == rotulo)

        with patch.object(painel, "enviar") as enviar:
            dlg = painel.bloqueios(None, ativa)
            achar(dlg, gui.Adw.SwitchRow, "Só o DNS").set_active(False)
            achar(dlg, gui.Adw.SwitchRow, "Só o UDP").set_active(True)
            next(w for w in widgets(dlg) if isinstance(w, gui.Adw.EntryRow)).set_text("GitHub.com")
            botao(dlg, "Aplicar").emit("clicked")
            self.assertEqual(enviar.call_args.args[0], [
                ["bloqueio", "casa", "dns", "off"], ["bloqueio", "casa", "udp", "on"],
                ["bloqueio", "casa", "https", "github.com", "on"], ["bloqueio", "casa", "https", "example.org", "off"]])
            dlg.close()

            dlg = painel.enlace(None, ativa)
            alvo = achar(dlg, gui.Adw.ComboRow, "Alvo")
            alvo.set_selected(1)
            self.assertEqual(achar(dlg, gui.Adw.SpinRow, "Latência (ms)").get_value(), 90)
            achar(dlg, gui.Adw.SpinRow, "Perda (%)").set_value(2.5)
            botao(dlg, "Aplicar").emit("clicked")
            self.assertEqual(enviar.call_args.args[0], ["enlace", "casa", ref, "envio", "--latencia", "90",
                                                        "--jitter", "5", "--perda", "2.5", "--banda", "0"])
            achar(dlg, gui.Adw.ComboRow, "Sentido").set_selected(1)
            self.assertEqual(achar(dlg, gui.Adw.SpinRow, "Latência (ms)").get_value(), 0)
            alvo.set_selected(0)
            botao(dlg, "Limpar").emit("clicked")
            self.assertEqual(enviar.call_args.args[0], ["enlace", "casa", "wan", "recepcao", "limpar"])
            dlg.close()

            dlg = painel.queda(None, ativa)
            achar(dlg, gui.Adw.ComboRow, "O que cai").set_selected(1)
            achar(dlg, gui.Adw.SpinRow, "Duração (s)").set_value(8)
            achar(dlg, gui.Adw.SpinRow, "Começar daqui a (s)").set_value(5)
            botao(dlg, "Programar").emit("clicked")
            self.assertEqual(enviar.call_args.args[0], ["interromper", "casa", ref, "8", "--em", "5"])
            dlg.close()

            painel.restaurar(None, ativa)
            janela.get_visible_dialog().emit("response", "ok")
            self.assertEqual(enviar.call_args.args[0], ["restaurar", "casa"])

        resposta = dict(ok=True, eventos=[dict(n=1, hora="2026-12-23T10:00:00.123-03:00", t=1.5, tipo="internet",
                                               alvo="wan", valor=False, origem="agendada")],
                        metricas=dict(desde_s=9, trafego={}, descartes={"corte": 3}), interrupcoes=[])
        chamadas = []
        with patch.object(painel, "executar", side_effect=lambda args, pronto, merge: (
                chamadas.append(args), pronto(True, json.dumps(resposta)))):
            dlg = painel.eventos(None, ativa)
            texto = next(w for w in widgets(dlg) if isinstance(w, gui.Gtk.TextView)).get_buffer()
            conteudo = texto.get_text(texto.get_start_iter(), texto.get_end_iter(), False)
            self.assertIn("10:00:00.123", conteudo)
            self.assertIn("Descartes: corte 3", conteudo)
            dlg.close()
            # Uma sequência para no primeiro erro.
            chamadas.clear()
            respostas = iter([dict(ok=True), dict(ok=False, erro="falhou"), dict(ok=True)])
            painel.executar.side_effect = lambda args, pronto, merge: (
                chamadas.append(args), pronto(True, json.dumps(next(respostas))))
            with patch.object(gui.Adw.AlertDialog, "present"):
                painel.enviar([["a"], ["b"], ["c"]])
            self.assertEqual(chamadas, [["rede", "a", "--json"], ["rede", "b", "--json"]])
        with patch.object(gui, "fetch_components"):
            nova = gui.NewVmDialog(janela)
            self.assertIsNone(nova.network.escolha())
        job = gui.Job("create", "teste", "Teste", ["Preparar", "Criar", "Conectar"])
        self.addCleanup(job.close)
        job.again = {"kind": "create"}
        job.code = 1
        with open(job.path, "a") as f:
            f.write("cmd\tbaixar\ncmd\tcreate\n")
        job.poll()
        self.assertFalse(job.can_retry())
        with open(job.path, "a") as f:
            f.write("cmd\trede\n")
        job.poll()
        self.assertFalse(job.can_retry())
        with patch.object(janela, "run_job") as executar:
            janela.network.set_selected(0)
            self.assertEqual(executar.call_args.args[2], ["rede", "desconectar", "casa", f"muos@{lib}"])
        # A consulta periódica ainda pode recriar biblioteca/comum durante a limpeza.
        esperar(lambda: not janela.refreshing)

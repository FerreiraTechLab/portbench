"""Controles GTK das redes. Somente a CLI consulta e altera o cadastro."""
import json

from gi.repository import Adw, Gtk


def situacao(r):
    if r["falha"] or r["estado"] == "falha":
        return r["falha"] or "Falha no roteador"
    if any(v["ligada"] and not v["conectada"] for v in r["vinculos"]):
        return "Console ligado sem conexão com o roteador"
    if r["estado"] != "ativa":
        return "Rede " + r["estado"]
    if not r["internet_permitida"]:
        return "Queda simulada" if r["cenario"] == "domestica" else "LAN sem internet"
    if r["rotas_disponiveis"] is False:
        return "Falha ao consultar rotas do host"
    if r["internet_observada"] is False:
        return "Saída permitida, mas sem conectividade"
    return "Saída permitida" if r["internet_observada"] is None else "Internet verificada"


class Selecao(Adw.ComboRow):
    def __init__(self):
        super().__init__(title="Rede", use_markup=False)
        self.opcoes = []
        self.destino = None
        self.connect("notify::selected", self.trocar)

    def atualizar(self, st, vm=None, janela=None):
        self.destino = None
        redes = st.get("redes", [])
        atual = next((r for r in redes if vm and any(
            v["vm"] == vm["id"] and v["biblioteca"] == vm["lib"] for v in r["vinculos"])), None)
        nomes = [r["rede"] for r in redes if r == atual or r["estado"] == "parada"]
        erro = st.get("erro_redes")
        opcoes = ["Indisponível" if erro else "NAT individual", *nomes]
        if self.opcoes != opcoes:
            self.opcoes = opcoes
            self.set_model(Gtk.StringList.new(opcoes))
        self.set_selected(opcoes.index(atual["rede"]) if atual else 0)
        bloqueada = (vm and vm["running"]) or (atual and atual["estado"] != "parada")
        self.set_sensitive(bool(nomes and not bloqueada and not erro))
        self.set_subtitle(erro or ("Desligue os consoles da rede para mudar" if bloqueada else
                                  "Só redes paradas aparecem aqui" if len(nomes) < len(redes) else
                                  "Crie uma rede em Redes" if not nomes else ""))
        if vm:
            self.destino = janela, vm, atual

    def escolha(self):
        i = self.get_selected()
        return self.opcoes[i] if 0 < i < len(self.opcoes) else None

    def trocar(self, *_):
        if not self.destino or not self.get_sensitive():
            return
        janela, vm, atual = self.destino
        nome = self.escolha()
        if nome == (atual and atual["rede"]):
            return
        ref = f'{vm["name"]}@{vm["lib"]}'
        args = ["conectar", nome] if nome else ["desconectar", atual["rede"]]
        self.set_sensitive(False)
        janela.run_job("rede", vm["id"], ["rede", *args, ref], title="Alterar rede da VM")


def linha(titulo, texto):
    return Adw.ActionRow(title=titulo, subtitle=texto, use_markup=False)


def diagrama(r):
    caixa = Gtk.Box(spacing=8, halign=Gtk.Align.CENTER, margin_top=12)
    for icone, nome in (("computer-symbolic", "Host"), ("network-wired-symbolic", "Roteador virtual"),
                        ("input-gaming-symbolic", f'Consoles ({len(r["clientes"])})')):
        if caixa.get_first_child():
            caixa.append(Gtk.Image(icon_name="go-next-symbolic"))
        item = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        item.append(Gtk.Image(icon_name=icone, pixel_size=30, css_classes=["accent"]))
        item.append(Gtk.Label(label=nome, wrap=True, justify=Gtk.Justification.CENTER))
        caixa.append(item)
    return caixa


class Painel(Adw.Dialog):
    def __init__(self, janela, executar):
        super().__init__(title="Redes", content_width=640, content_height=640)
        self.janela, self.executar = janela, executar
        self.rede = self.dados = None
        self.vista = Adw.ToolbarView()
        barra = Adw.HeaderBar()
        self.voltar = Gtk.Button(icon_name="go-previous-symbolic", tooltip_text="Todas as redes")
        self.voltar.connect("clicked", lambda *_: self.abrir(None))
        barra.pack_start(self.voltar)
        self.nova = Gtk.Button(label="Nova rede", css_classes=["suggested-action"])
        self.nova.connect("clicked", self.criar)
        barra.pack_end(self.nova)
        self.vista.add_top_bar(barra)
        self.set_child(self.vista)
        self.atualizar(janela.state or {})

    def abrir(self, nome):
        self.rede = nome
        self.dados = None
        self.atualizar(self.janela.state or {})

    def atualizar(self, st):
        dados = (st.get("redes", []), st.get("cenarios", []), st.get("erro_redes"))
        if self.dados == dados:
            return
        self.dados = dados
        redes, cenarios, erro = dados
        atual = next((r for r in redes if r["rede"] == self.rede), None)
        self.voltar.set_visible(bool(atual))
        self.nova.set_visible(not atual)
        self.nova.set_sensitive(bool(cenarios and not erro))
        self.set_title(self.rede if atual else "Redes")
        pagina = Adw.PreferencesPage()
        self.vista.set_content(pagina)
        if erro or not cenarios:
            pagina.add(Adw.PreferencesGroup(title="Redes indisponíveis" if erro else "Consultando redes…",
                                            description=erro or ""))
        elif atual:
            self.detalhes(pagina, atual)
        else:
            grupo = Adw.PreferencesGroup(title="Redes virtuais",
                description="Para conectar uma VM, escolha a rede nos detalhes da VM desligada.")
            pagina.add(grupo)
            for r in redes:
                item = linha(r["rede"], f'{r["cenario"]} · {r["subrede"]} · {situacao(r)}')
                item.add_suffix(Gtk.Image(icon_name="go-next-symbolic"))
                item.set_activatable(True)
                item.connect("activated", lambda _, nome=r["rede"]: self.abrir(nome))
                grupo.add(item)
            if not redes:
                grupo.add(linha("Nenhuma rede criada", "As VMs usam NAT individual por padrão."))

    def detalhes(self, pagina, r):
        cab = Adw.PreferencesGroup(title=f'{r["cenario"]} · {r["subrede"]}',
                                   description=f'Gateway {r["gateway"]} · DNS {r["dns"]}')
        pagina.add(cab)
        cab.add(diagrama(r))
        politica = linha(situacao(r), "A política de internet vale até o último console sair."
                         if r["estado"] == "ativa" else "O roteador inicia com o primeiro console.")
        cab.add(politica)
        if r["estado"] == "ativa":
            botao = Gtk.Button(label="Cortar internet" if r["internet_permitida"] else "Restaurar internet",
                               valign=Gtk.Align.CENTER)
            botao.connect("clicked", self.confirmar, r)
            politica.add_suffix(botao)
        for ativo, titulo in ((True, "Clientes ativos"), (False, "Vínculos offline")):
            lista = [v for v in r["vinculos"] if v["conectada"] == ativo]
            grupo = Adw.PreferencesGroup(title=f"{titulo} ({len(lista)})")
            pagina.add(grupo)
            if not lista:
                grupo.set_description("Nenhum console neste grupo.")
            for v in lista:
                if ativo:
                    ip = v["ipv4"] or "Aguardando DHCP"
                    estado = "Suspensa" if v["suspensa"] else "Conectada"
                else:
                    ip = "Reserva " + v["ipv4_reservado"]
                    estado = "Sem conexão" if v["ligada"] else "Desligada" if v["disponivel"] else "Indisponível"
                grupo.add(linha(v["vm"], f'{v["perfil"] or "Perfil desconhecido"} · {ip} · {estado}'))

    def criar(self, *_):
        cenarios = self.dados[1]
        form = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        nome = Adw.EntryRow(title="Nome da rede")
        opcoes = [c["nome"] + (" · com internet" if c["internet_permitida"] else " · sem internet")
                  for c in cenarios]
        escolha = Adw.ComboRow(title="Cenário", model=Gtk.StringList.new(opcoes))
        form.append(nome)
        form.append(escolha)
        dlg = Adw.AlertDialog(heading="Nova rede", extra_child=form)
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("ok", "Criar")
        dlg.set_response_appearance("ok", Adw.ResponseAppearance.SUGGESTED)
        dlg.set_response_enabled("ok", False)
        nome.connect("changed", lambda *_: dlg.set_response_enabled("ok", bool(nome.get_text().strip())))
        dlg.connect("response", lambda _, resp: resp == "ok" and self.enviar(
            ["criar", nome.get_text().strip(), "--cenario", cenarios[escolha.get_selected()]["nome"]]))
        dlg.present(self)

    def confirmar(self, botao, r):
        nomes = ", ".join(v["vm"] for v in r["clientes"]) or "nenhum"
        dlg = Adw.AlertDialog(heading=botao.get_label() + "?",
            body=f'Afeta toda a rede {r["rede"]}. Consoles ativos agora — {nomes}. A LAN e o SSH continuam disponíveis.')
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("ok", botao.get_label())
        dlg.connect("response", lambda _, resp: resp == "ok" and self.enviar(
            ["internet", r["rede"], "off" if r["internet_permitida"] else "on"]))
        dlg.present(self)

    def enviar(self, args):
        self.vista.set_sensitive(False)

        def pronto(ok, saida):
            self.vista.set_sensitive(True)
            try:
                resposta = json.loads(saida)
            except ValueError:
                resposta = {"erro": saida}
            if not ok or not resposta.get("ok"):
                alerta = Adw.AlertDialog(heading="Falha na operação de rede",
                                         body=resposta.get("erro") or "Sem resposta da CLI")
                alerta.add_response("close", "Fechar")
                alerta.present(self.janela)
            self.janela.refresh()

        self.executar(["rede", *args, "--json"], pronto, merge=False)

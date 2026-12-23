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
    if r.get("transito") and not r["internet_permitida"]:
        return "Trânsito ativo · sem saída pelo PC"
    if not r["internet_permitida"]:
        return "Queda simulada" if r["saida_padrao"] else "LAN sem internet"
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


def numero(x):
    # A CLI aceita decimal com ponto ou vírgula; inteiros vão sem ".0".
    return f"{x:g}"


def referencia(v):
    # Nome@biblioteca resolve homônimas (o mesmo formato da edição de reservas).
    return v["vm"].partition("@")[0] + "@" + v["biblioteca"]


def resumo_bloqueios(b):
    nomes = [rotulo for chave, rotulo in (("dns", "DNS"), ("udp", "UDP"), ("entrada", "entrada"))
             if b.get(chave)] + [f"HTTPS {d}" for d in b.get("https", [])]
    return ", ".join(nomes) or "Nenhum"


def resumo_enlaces(r):
    partes = []
    alvos = [("WAN", r.get("enlace_wan", {}))] + [(v["vm"], v.get("enlace", {})) for v in r["vinculos"]]
    for alvo, config in alvos:
        for sentido, c in sorted(config.items()):
            banda = f'{c["banda_kbps"]} kbit/s' if c["banda_kbps"] else "banda livre"
            partes.append(f'{alvo} {sentido}: {c["latencia_ms"]} ms ±{c["jitter_ms"]}, '
                          f'{numero(c["perda_pct"])}%, {banda}')
    return "; ".join(partes) or "Nenhum efeito"


def resumo_quedas(r):
    return "; ".join(f'{i["alvo"]} por {numero(i["duracao_s"])} s, {i["inicio"]}–{i["fim"]} ({i["estado"]})'
                     for i in r.get("interrupcoes", [])) or "Nenhuma agendada"


def texto_eventos(d):
    linhas = []
    for e in d["eventos"]:
        valor = e["valor"]
        if isinstance(valor, dict):
            valor = " ".join(f"{k}={v}" for k, v in valor.items())
        linhas.append(f'{e["hora"][11:23]}  +{e["t"]:9.3f} s  {e["tipo"]:<11} {e["alvo"] or "":<14} '
                      f'{"" if valor is None else valor}  ({e["origem"]})')
    m = d["metricas"]
    linhas += ["", f'Métricas desde que o roteador subiu ({m["desde_s"]:.0f} s):']
    for alvo, sentidos in sorted(m["trafego"].items()):
        linhas.append(f"  {alvo:<14} " + "  ".join(f'{sent} {c["quadros"]} quadros / {c["bytes"]} bytes'
                                                for sent, c in sorted(sentidos.items())))
    linhas.append("  Descartes: " + (", ".join(f"{k} {v}" for k, v in sorted(m["descartes"].items()))
                                     or "nenhum"))
    return "\n".join(linhas) if d["eventos"] else "Nenhum evento ainda."


def formulario(titulo, acao, largura=520, altura=520):
    """Diálogo com barra, um botão de ação e uma página de preferências."""
    dlg = Adw.Dialog(title=titulo, content_width=largura, content_height=altura)
    vista = Adw.ToolbarView()
    barra = Adw.HeaderBar()
    botao = Gtk.Button(label=acao, css_classes=["suggested-action"])
    barra.pack_end(botao)
    vista.add_top_bar(barra)
    pagina = Adw.PreferencesPage()
    vista.set_content(pagina)
    dlg.set_child(vista)
    return dlg, pagina, botao, barra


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
        familias = r.get("familias")
        if familias:
            cab.add(linha(f'IPv6 · {familias["prefixo"]}', f'DNS {familias["dns"]} · '
                          f'servidor [{familias["servidor"]}]:7000'))
            capacidade = ("Saída habilitada" if familias["saida_ipv6"] else
                          "Sem suporte no QEMU" if not familias["backend"] else
                          "Sem rota IPv6 no PC" if not familias["rota_host"] else "Saída desativada")
            cab.add(linha("IPv6 externo", capacidade))
            for chave, titulo in (("ipv4", "IPv4"), ("ipv6", "IPv6")):
                ativo = familias[chave]
                fixo = chave == "ipv4" and r["cenario"] == "ipv6"
                item = linha(titulo, "Ativo" if ativo else "Só administração" if chave == "ipv4" else "Cortado")
                if not fixo:
                    botao = Gtk.Button(label=("Cortar " if ativo else "Restaurar ") + titulo,
                                       valign=Gtk.Align.CENTER)
                    args = ["familia", r["rede"], chave, "off" if ativo else "on"]
                    botao.connect("clicked", lambda _, comando: self.enviar(comando), args)
                    item.add_suffix(botao)
                cab.add(item)
        transito = r.get("transito")
        externo = "127.0.0.1"
        if transito:
            externo = transito["wan"]
            cab.add(linha(f'Trânsito · NAT {transito["nat"]}',
                          f'WAN {externo} · saída {transito["publico"]} · servidor '
                          f'{transito["servidor"]}:{transito["porta"]} · recusados {transito["recusados"]}'))
            if transito.get("laboratorio"):
                cab.add(linha("Laboratório KMP · catálogo de teste",
                              f'{transito["laboratorio"]} · HTTPS 8443 · tracker 6969 · seed 6881'))
            if transito["traducoes"]:
                traducoes = Adw.ExpanderRow(title="Traduções observadas")
                for t in transito["traducoes"]:
                    salto = f' → {externo}:{t["porta_wan"]}' if externo != transito["publico"] else ""
                    traducoes.add_row(linha(f'{t["vm"]} · {t["protocolo"]} · {t["interna"]}{salto} → '
                                            f'{transito["publico"]}:{t["externa"]}',
                                            f'Destino {t["destino"]}:{t["porta_destino"]}'))
                cab.add(traducoes)
        for ponto, ligado in r.get("pontos", {}).items():
            papel = "controlador" if ponto == "ap1" else "agente"
            nomes = [v["vm"] for v in r["clientes"] if v.get("ponto") == ponto]
            estado = "ligado" if ligado else "desligado"
            item = linha(f"{ponto} · {papel} · {estado}", ", ".join(nomes) or "Sem consoles")
            if r["estado"] == "ativa":
                botao = Gtk.Button(label="Desligar ponto" if ligado else "Ligar ponto", valign=Gtk.Align.CENTER)
                args = ["ponto", r["rede"], ponto, "off" if ligado else "on"]
                botao.connect("clicked", lambda _, comando: self.enviar(comando), args)
                item.add_suffix(botao)
            cab.add(item)
        dhcp = r["dhcp"]
        isolamento = "Consoles isolados" if r["isolamento"] else "Comunicação entre consoles"
        saida = "com internet" if r["saida_padrao"] else "sem internet"
        config = linha(isolamento, f'DHCP {dhcp["inicio"]} a {dhcp["fim"]} · Inicia {saida}')
        clonar = Gtk.Button(label="Clonar", valign=Gtk.Align.CENTER)
        clonar.connect("clicked", self.clonar, r)
        config.add_suffix(clonar)
        editar = Gtk.Button(label="Editar", valign=Gtk.Align.CENTER, sensitive=r["estado"] == "parada")
        editar.set_tooltip_text("Desligue os consoles antes de editar")
        editar.connect("clicked", self.editar, r)
        config.add_suffix(editar)
        cab.add(config)
        srv = r.get("servicos", {})
        rotulos = [nome for k, nome in (("upnp", "UPnP"), ("natpmp", "NAT-PMP e PCP")) if srv.get(k)]
        resumo = ", ".join(rotulos) or "Serviços desligados"
        if srv.get("ssdp", "off") != "off":
            resumo += " · SSDP simulado " + srv["ssdp"]
        item = linha("Mapeamento de portas", resumo)
        if r["estado"] == "ativa":
            botao = Gtk.Button(label="Configurar", valign=Gtk.Align.CENTER)
            botao.connect("clicked", self.servicos, r)
            item.add_suffix(botao)
        cab.add(item)
        for m in r.get("mapeamentos", []):
            cab.add(linha(f'{m["vm"]} · {m["protocolo"]} · {m["metodo"]}',
                          f'{externo}:{m["externa"]} → {m["ipv4"]}:{m["interna"]} · {m["restante_s"]} s'))
        politica = linha(situacao(r), "A política de internet vale até o último console sair."
                         if r["estado"] == "ativa" else "O roteador inicia com o primeiro console.")
        cab.add(politica)
        if r["estado"] == "ativa":
            botao = Gtk.Button(label="Cortar internet" if r["internet_permitida"] else "Restaurar internet",
                               valign=Gtk.Align.CENTER)
            botao.connect("clicked", self.confirmar, r)
            politica.add_suffix(botao)
            testes = Adw.PreferencesGroup(title="Testes de rede",
                description="Valem para a rede ativa até o último console sair. O SSH administrativo não é afetado.")
            pagina.add(testes)
            for titulo, texto, rotulo, acao in (
                    ("Bloqueios seletivos", resumo_bloqueios(r.get("bloqueios", {})), "Alterar", self.bloqueios),
                    ("Atraso, perda e banda", resumo_enlaces(r), "Ajustar", self.enlace),
                    ("Quedas programadas", resumo_quedas(r), "Programar", self.queda),
                    ("Eventos e métricas", "Linha do tempo e contadores desde que o roteador subiu",
                     "Abrir", self.eventos),
                    ("Valores do cenário", "Cancela as quedas e remove bloqueios, efeitos e pausas",
                     "Restaurar", self.restaurar)):
                item = linha(titulo, texto)
                botao = Gtk.Button(label=rotulo, valign=Gtk.Align.CENTER)
                botao.connect("clicked", acao, r)
                item.add_suffix(botao)
                testes.add(item)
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
                    if v.get("enlace"):
                        estado += " · enlace alterado"
                else:
                    ip = "Reserva " + v["ipv4_reservado"]
                    estado = "Sem conexão" if v["ligada"] else "Desligada" if v["disponivel"] else "Indisponível"
                texto = f'{v["perfil"] or "Perfil desconhecido"} · {ip} · {estado}'
                if ativo and familias:
                    texto += "\nIPv6 " + (", ".join(v.get("ipv6", [])) or "ainda não observado")
                item = linha(v["vm"], texto)
                if ativo and v.get("ponto"):
                    destino = "ap2" if v["ponto"] == "ap1" else "ap1"
                    texto += " · " + v["ponto"]
                    t = v.get("troca")
                    em_curso = t and t["interrupcao_ms"] is None
                    if t:
                        app = t["recuperacao_aplicacao_ms"]
                        tempo = "sem confirmação" if app is None else f"{app} ms"
                        queda = "em curso" if em_curso else f'{t["interrupcao_ms"]} ms'
                        texto += (f'\nInterrupção {queda} · perdidos {t["perdidos"]}'
                                  f' · recuperação da aplicação {tempo}')
                    item.set_subtitle(texto)
                    botao = Gtk.Button(label=f"Mover para {destino}", valign=Gtk.Align.CENTER,
                                       sensitive=r["pontos"][destino] and not em_curso)
                    botao.connect("clicked", self.mover, r, v, destino)
                    item.add_suffix(botao)
                grupo.add(item)

    def mover(self, _, r, v, destino):
        dlg, pagina, mover, _barra = formulario(f'Mover {v["vm"]} para {destino}', "Mover", altura=280)
        grupo = Adw.PreferencesGroup(description="A VM mantém o IP e o SSH. Use zero para trocar sem pausa.")
        pagina.add(grupo)
        duracao = Adw.SpinRow.new_with_range(0, 86400, .1)
        duracao.set_title("Interrupção (s)")
        duracao.set_digits(3)
        duracao.set_value(.5)
        grupo.add(duracao)
        mover.connect("clicked", lambda _: self.enviar(
            ["mover", r["rede"], referencia(v), destino, "--duracao", numero(round(duracao.get_value(), 3))],
            editor=dlg))
        dlg.present(self)
        return dlg

    def clonar(self, _, r):
        form = Gtk.ListBox(css_classes=["boxed-list"], selection_mode=Gtk.SelectionMode.NONE)
        nome = Adw.EntryRow(title="Nome da nova rede")
        form.append(nome)
        dlg = Adw.AlertDialog(heading="Clonar rede", extra_child=form,
                              body="A cópia terá outra sub-rede e manterá as configurações. "
                                   "Os consoles e suas reservas ficam na rede original.")
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("ok", "Clonar")
        dlg.set_response_enabled("ok", False)
        nome.connect("changed", lambda *_: dlg.set_response_enabled("ok", bool(nome.get_text().strip())))
        dlg.connect("response", lambda _, resp: resp == "ok" and
                    self.enviar(["clonar", r["rede"], nome.get_text().strip()]))
        dlg.present(self)

    def servicos(self, _, r):
        dlg, pagina, salvar, _ = formulario("Mapeamento de portas", "Aplicar", altura=420)
        local = ("Portas no VR doméstico, atrás do CGNAT." if r["cenario"] == "cgnat" else
                 "Portas no trânsito virtual." if r["cenario"] == "casas" else "Portas em 127.0.0.1 no PC.")
        grupo = Adw.PreferencesGroup(description=local + " Desligar um serviço remove seus mapeamentos. "
                                                "Para mudar o padrão, edite a rede parada.")
        pagina.add(grupo)
        cfg = r["servicos"]
        upnp = Adw.SwitchRow(title="UPnP", active=cfg["upnp"])
        nat = Adw.SwitchRow(title="NAT-PMP e PCP", active=cfg["natpmp"])
        modos = ["off", "segundo", "externo", "malformado", "grande", "inesperado"]
        ssdp = Adw.ComboRow(title="Aparelho SSDP simulado", model=Gtk.StringList.new(
            ["Desligado", "Segundo IGD", "Fora da LAN", "XML inválido", "XML grande", "Outro serviço"]))
        ssdp.set_selected(modos.index(cfg["ssdp"]))
        for campo in (upnp, nat, ssdp):
            grupo.add(campo)

        def aplicar(_):
            novos = dict(upnp=upnp.get_active(), natpmp=nat.get_active(), ssdp=modos[ssdp.get_selected()])
            fila = [["servico", r["rede"], k, v if k == "ssdp" else "on" if v else "off"]
                    for k, v in novos.items() if cfg[k] != v]
            if fila:
                self.enviar(fila, editor=dlg)
            else:
                dlg.close()

        salvar.connect("clicked", aplicar)
        dlg.present(self)
        return dlg

    def editar(self, _, r):
        dlg = Adw.Dialog(title="Editar rede", content_width=540, content_height=590)
        vista = Adw.ToolbarView()
        barra = Adw.HeaderBar()
        salvar = Gtk.Button(label="Salvar", css_classes=["suggested-action"])
        barra.pack_end(salvar)
        vista.add_top_bar(barra)
        pagina = Adw.PreferencesPage()
        vista.set_content(pagina)
        dlg.set_child(vista)
        grupo = Adw.PreferencesGroup(title=r["subrede"],
            description="Até 16 IPs consecutivos entre .4 e .254. Use auto para o DNS virtual ou um IPv4 público.")
        pagina.add(grupo)
        inicio = Adw.EntryRow(title="Início do DHCP", text=r["dhcp"]["inicio"])
        fim = Adw.EntryRow(title="Fim do DHCP", text=r["dhcp"]["fim"])
        dns = Adw.EntryRow(title="DNS", text=r["dns_configurado"])
        isolar = Adw.SwitchRow(title="Isolar consoles", active=r["isolamento"])
        saida = Adw.SwitchRow(title="Iniciar com internet", active=r["saida_padrao"])
        srv = r.get("servicos", {})
        upnp = Adw.SwitchRow(title="Iniciar com UPnP", active=srv.get("upnp", False))
        nat = Adw.SwitchRow(title="Iniciar com NAT-PMP e PCP", active=srv.get("natpmp", False))
        for campo in (inicio, fim, dns, isolar, saida, upnp, nat):
            grupo.add(campo)
        reservas = []
        if r["vinculos"]:
            ips = Adw.PreferencesGroup(title="Reservas", description="Cada IP deve pertencer à faixa DHCP.")
            pagina.add(ips)
            for v in r["vinculos"]:
                campo = Adw.EntryRow(title=v["vm"], use_markup=False, text=v["ipv4_reservado"],
                                     sensitive=v["disponivel"])
                ips.add(campo)
                reservas.append((v, campo))

        def gravar(_):
            args = ["editar", r["rede"]]
            faixa = [inicio.get_text().strip(), fim.get_text().strip()]
            if faixa != [r["dhcp"]["inicio"], r["dhcp"]["fim"]]:
                args += ["--dhcp", *faixa]
            if dns.get_text().strip() != r["dns_configurado"]:
                args += ["--dns", dns.get_text().strip()]
            for chave, campo, antigo in (("--isolamento", isolar, r["isolamento"]),
                                         ("--saida", saida, r["saida_padrao"]),
                                         ("--upnp", upnp, srv.get("upnp", False)),
                                         ("--natpmp", nat, srv.get("natpmp", False))):
                if campo.get_active() != antigo:
                    args += [chave, "on" if campo.get_active() else "off"]
            for v, campo in reservas:
                if campo.get_text().strip() != v["ipv4_reservado"]:
                    ref = v["vm"].partition("@")[0] + "@" + v["biblioteca"]
                    args += ["--reserva", ref, campo.get_text().strip()]
            if len(args) > 2:
                self.enviar(args, editor=dlg)
            else:
                dlg.close()

        salvar.connect("clicked", gravar)
        dlg.present(self)
        return dlg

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

    def enviar(self, args, editor=None):
        """Um comando da CLI, ou uma lista deles em sequência; para no primeiro erro."""
        fila = list(args) if args and isinstance(args[0], list) else [args]
        vista = editor.get_child() if editor else self.vista
        vista.set_sensitive(False)

        def pronto(ok, saida):
            try:
                resposta = json.loads(saida)
            except ValueError:
                resposta = {"erro": saida}
            if ok and resposta.get("ok") and fila:
                self.executar(["rede", *fila.pop(0), "--json"], pronto, merge=False)
                return
            vista.set_sensitive(True)
            if not ok or not resposta.get("ok"):
                alerta = Adw.AlertDialog(heading="Falha na operação de rede",
                                         body=resposta.get("erro") or "Sem resposta da CLI")
                alerta.add_response("close", "Fechar")
                alerta.present(self.janela)
            elif editor:
                editor.close()
            self.janela.refresh()

        self.executar(["rede", *fila.pop(0), "--json"], pronto, merge=False)

    def alvos(self, r, primeiro):
        """Opções de alvo: a casa inteira e cada console conectado, com a referência para a CLI."""
        return [(primeiro, None)] + [(v["vm"], referencia(v)) for v in r["clientes"]]

    def bloqueios(self, _, r):
        b = r.get("bloqueios", {})
        dlg, pagina, salvar, _barra = formulario("Bloqueios seletivos", "Aplicar")
        grupo = Adw.PreferencesGroup(description="Cada bloqueio derruba só uma parte da saída. "
                                                 "A LAN e o SSH administrativo continuam.")
        pagina.add(grupo)
        chaves = {}
        for chave, titulo, texto in (
                ("dns", "Só o DNS", "Porta 53 para qualquer servidor; conexões por IP continuam"),
                ("udp", "Só o UDP", "Trackers UDP, DHT, uTP e QUIC caem; o TCP e o DNS da LAN seguem"),
                ("entrada", "Conexões de entrada", "Nada aberto de fora chega aos consoles")):
            chaves[chave] = Adw.SwitchRow(title=titulo, subtitle=texto, active=b.get(chave, False))
            grupo.add(chaves[chave])
        dominios = Adw.EntryRow(title="HTTPS bloqueado (domínios separados por vírgula)",
                                text=", ".join(b.get("https", [])))
        grupo.add(dominios)

        def aplicar(_):
            cmds = [["bloqueio", r["rede"], k, "on" if w.get_active() else "off"]
                    for k, w in chaves.items() if w.get_active() != b.get(k, False)]
            novos = {d.strip().lower() for d in dominios.get_text().split(",") if d.strip()}
            atuais = set(b.get("https", []))
            cmds += [["bloqueio", r["rede"], "https", d, "on"] for d in sorted(novos - atuais)]
            cmds += [["bloqueio", r["rede"], "https", d, "off"] for d in sorted(atuais - novos)]
            if cmds:
                self.enviar(cmds, editor=dlg)
            else:
                dlg.close()

        salvar.connect("clicked", aplicar)
        dlg.present(self)
        return dlg

    def enlace(self, _, r):
        dlg, pagina, aplicar, barra = formulario("Atraso, perda e banda", "Aplicar", altura=560)
        limpar = Gtk.Button(label="Limpar")
        barra.pack_start(limpar)
        opcoes = self.alvos(r, "WAN (saída da casa)")
        grupo = Adw.PreferencesGroup(description="Um console sente o efeito na LAN e na internet; "
                                                 "a WAN só no que sai da casa ou volta dela.")
        pagina.add(grupo)
        alvo = Adw.ComboRow(title="Alvo", model=Gtk.StringList.new([o[0] for o in opcoes]))
        sentido = Adw.ComboRow(title="Sentido", model=Gtk.StringList.new(["Envio", "Recepção"]))
        campos = {}
        for chave, titulo, maximo, passo, casas in (
                ("latencia_ms", "Latência (ms)", 60000, 1, 0), ("jitter_ms", "Jitter (± ms)", 60000, 1, 0),
                ("perda_pct", "Perda (%)", 100, .5, 1), ("banda_kbps", "Banda (kbit/s, 0 = livre)", 10000000, 100, 0)):
            campo = Adw.SpinRow.new_with_range(0, maximo, passo)
            campo.set_title(titulo)
            campo.set_digits(casas)
            campos[chave] = campo
        for w in (alvo, sentido, *campos.values()):
            grupo.add(w)

        def escolhido():
            nome, ref = opcoes[alvo.get_selected()]
            config = r.get("enlace_wan", {}) if ref is None else next(
                (v.get("enlace", {}) for v in r["clientes"] if referencia(v) == ref), {})
            return ref or "wan", ("envio", "recepcao")[sentido.get_selected()], config

        def preencher(*_):
            _, direcao, config = escolhido()
            atual = config.get(direcao, {})
            for chave, campo in campos.items():
                campo.set_value(atual.get(chave, 0))

        alvo.connect("notify::selected", preencher)
        sentido.connect("notify::selected", preencher)
        preencher()

        def enviar(limpo):
            ref, direcao, _ = escolhido()
            args = ["enlace", r["rede"], ref, direcao]
            if limpo:
                args.append("limpar")
            else:
                for chave, opcao in (("latencia_ms", "--latencia"), ("jitter_ms", "--jitter"),
                                     ("perda_pct", "--perda"), ("banda_kbps", "--banda")):
                    valor = campos[chave].get_value()
                    args += [opcao, numero(valor if chave == "perda_pct" else round(valor))]
            self.enviar(args, editor=dlg)

        aplicar.connect("clicked", lambda *_: enviar(False))
        limpar.connect("clicked", lambda *_: enviar(True))
        dlg.present(self)
        return dlg

    def queda(self, _, r):
        dlg, pagina, programar, _barra = formulario("Queda programada", "Programar", altura=420)
        opcoes = self.alvos(r, "Internet da casa")
        grupo = Adw.PreferencesGroup(description="Depois da duração, a rede volta sozinha ao estado de antes. "
                                                 "Com o cabo de um console desligado, o SSH administrativo continua.")
        pagina.add(grupo)
        alvo = Adw.ComboRow(title="O que cai", model=Gtk.StringList.new(
            [o[0] if o[1] is None else f"Cabo de {o[0]}" for o in opcoes]))
        duracao = Adw.SpinRow.new_with_range(.1, 86400, 1)
        duracao.set_title("Duração (s)")
        duracao.set_digits(1)
        duracao.set_value(10)
        inicio = Adw.SpinRow.new_with_range(0, 86400, 1)
        inicio.set_title("Começar daqui a (s)")
        for w in (alvo, duracao, inicio):
            grupo.add(w)

        def agendar(_):
            ref = opcoes[alvo.get_selected()][1] or "internet"
            self.enviar(["interromper", r["rede"], ref, numero(round(duracao.get_value(), 1)),
                         "--em", numero(round(inicio.get_value(), 1))], editor=dlg)

        programar.connect("clicked", agendar)
        dlg.present(self)
        return dlg

    def eventos(self, _, r):
        dlg, pagina, atualizar, _barra = formulario(f'Eventos de {r["rede"]}', "Atualizar", largura=760, altura=560)
        texto = Gtk.TextView(editable=False, monospace=True, wrap_mode=Gtk.WrapMode.WORD_CHAR,
                             top_margin=12, bottom_margin=12, left_margin=12, right_margin=12)
        rolagem = Gtk.ScrolledWindow(child=texto, vexpand=True)
        dlg.get_child().set_content(rolagem)

        def carregar(*_):
            atualizar.set_sensitive(False)

            def pronto(ok, saida):
                atualizar.set_sensitive(True)
                try:
                    d = json.loads(saida)
                except ValueError:
                    d = {"erro": saida}
                texto.get_buffer().set_text(texto_eventos(d) if ok and d.get("ok") else
                                            d.get("erro") or "Sem resposta da CLI")

            self.executar(["rede", "eventos", r["rede"], "--json"], pronto, merge=False)

        atualizar.connect("clicked", carregar)
        carregar()
        dlg.present(self)
        return dlg

    def restaurar(self, _, r):
        dlg = Adw.AlertDialog(heading="Restaurar os valores do cenário?",
            body=f'A rede {r["rede"]} volta a {"ter" if r["saida_padrao"] else "ficar sem"} internet, as quedas '
                 "agendadas são canceladas e saem os bloqueios, os efeitos de enlace e as pausas.")
        dlg.add_response("cancel", "Cancelar")
        dlg.add_response("ok", "Restaurar")
        dlg.connect("response", lambda _, resp: resp == "ok" and self.enviar(["restaurar", r["rede"]]))
        dlg.present(self)

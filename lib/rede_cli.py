"""Contratos das redes virtuais compartilhados pela CLI, pelo agente e pela GUI."""
import ipaddress
import json
from pathlib import Path
import subprocess
import sys

if __package__:
    from . import redes, roteador
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import redes
    import roteador

PORTBENCH = Path(__file__).resolve().parents[1] / "portbench"
USO = {
    "cenarios": "",
    "listar": "",
    "criar": "<rede> [--cenario domestica|lan-offline|visitantes|easymesh|casas|cgnat|dual-stack|ipv6] [--subrede IPv4/24]",
    "clonar": "<origem> <nova> [--subrede IPv4/24]",
    "editar": "<rede> [--dhcp INÍCIO FIM] [--reserva VM IPv4] [--dns auto|IPv4] "
              "[--isolamento on|off] [--saida on|off] [--upnp on|off] [--natpmp on|off]",
    "estado": "<rede>",
    "conectar": "<rede> <vm>",
    "desconectar": "<rede> <vm>",
    "internet": "<rede> on|off",
    "bloqueio": "<rede> dns|udp|entrada on|off | <rede> https <domínio> on|off | <rede> limpar",
    "familia": "<rede> ipv4|ipv6 on|off",
    "servico": "<rede> upnp|natpmp on|off | <rede> ssdp off|segundo|externo|malformado|grande|inesperado",
    "mover": "<rede> <VM> ap1|ap2 [--duracao SEGUNDOS]",
    "ponto": "<rede> ap1|ap2 on|off",
    "interromper": "<rede> internet|<VM> <segundos> [--em SEGUNDOS]",
    "restaurar": "<rede>",
    "eventos": "<rede> [--desde N]",
    "enlace": "<rede> <wan|VM> <envio|recepcao> limpar|[--latencia MS] [--jitter MS] "
              "[--perda PCT] [--banda KBIT/S]",
    "remover": "<rede>",
}


SEM_BLOQUEIOS = dict(dns=False, udp=False, entrada=False, https=[])


def descrever_bloqueios(b):
    nomes = [k for k in ("dns", "udp", "entrada") if b.get(k)] + [f"https {d}" for d in b.get("https", [])]
    return "bloqueios: " + (", ".join(nomes) if nomes else "nenhum")


def descrever_interrupcao(i):
    return f"interrupção {i['id']}: {i['alvo']} por {i['duracao_s']} s, {i['inicio']} a {i['fim']} ({i['estado']})"


def texto_eventos(d):
    linhas = []
    for e in d["eventos"]:
        valor = e["valor"]
        if isinstance(valor, dict):
            valor = " ".join(f"{k}={v}" for k, v in valor.items())
        linhas.append(f"{e['n']:>4}  {e['hora'][11:23]}  +{e['t']:.3f}s  {e['tipo']}  {e['alvo'] or ''}  "
                      f"{'' if valor is None else valor}  ({e['origem']})")
    m = d["metricas"]
    linhas.append(f"Métricas em {m['desde_s']} s:")
    for alvo, sentidos in sorted(m["trafego"].items()):
        linhas.append(f"  {alvo}  " + "  ".join(f"{s} {c['quadros']} quadros/{c['bytes']} bytes"
                                               for s, c in sorted(sentidos.items())))
    linhas.append("  descartes: " + (", ".join(f"{k} {v}" for k, v in sorted(m["descartes"].items())) or "nenhum"))
    linhas.extend(descrever_interrupcao(i) for i in d["interrupcoes"])
    return "\n".join(linhas)


def inventario():
    try:
        proc = subprocess.run([PORTBENCH, "json"], capture_output=True, text=True, timeout=30)
    except FileNotFoundError as erro:
        raise redes.ErroRede("dependencia_ausente", f"programa ausente: {erro.filename}") from erro
    except subprocess.TimeoutExpired as erro:
        raise redes.ErroRede("tempo_esgotado", "inventário das VMs demorou mais de 30 s") from erro
    if proc.returncode:
        raise redes.ErroRede("inventario", proc.stderr.strip() or "não foi possível listar as VMs")
    return json.loads(proc.stdout)


def parada(r):
    estado = roteador.Gerente(r).comando("estado")
    redes.exigir(estado["estado"] == "parada", f"desligue os clientes da rede {r['nome']} antes de editar",
                 "rede_em_uso")


def resumo(r, encontrados, estado=None):
    if estado is None:
        estado = roteador.Gerente(r).comando("estado")
    ativos = {c["id"]: c for c in estado["clientes"]}
    vinculos = []
    for v in r["vinculos"]:
        vm = encontrados.get(v["id"])
        cliente = ativos.get(v["id"], {})
        vinculos.append(dict(id=v["id"], vm=vm["id"] if vm else v["nome"],
                             ipv6=cliente.get("ipv6", []),
                             ponto=cliente.get("ponto"), troca=cliente.get("troca"),
                             enlace=estado.get("enlaces", {}).get(v["id"], {}),
                             perfil=vm["profile"] if vm else None,
                             biblioteca=vm["lib"] if vm else v["biblioteca"],
                             disponivel=bool(vm and vm["disk"]), ligada=bool(vm and vm["running"]),
                             conectada=bool(cliente), suspensa=cliente.get("suspensa", False),
                             mac=v["mac"], ipv4_reservado=v["ipv4"], ipv4=cliente.get("ipv4"),
                             ssh_porta=cliente.get("ssh_porta"), ssh_configurada=v["ssh_porta"],
                             ssh_ativo=bool(cliente.get("ssh_porta"))))
    net = ipaddress.IPv4Network(r["subrede"])
    cfg = redes.opcoes(r)
    return dict(id=r["id"], rede=r["nome"], isolamento=cfg["isolamento"], saida_padrao=cfg["saida"],
                enlace_wan=estado.get("enlace_wan", {}), bloqueios=estado.get("bloqueios", SEM_BLOQUEIOS),
                familias=estado.get("familias"),
                transito=estado.get("transito"),
                servicos=estado.get("servicos", dict(upnp=cfg.get("upnp", False),
                                                      natpmp=cfg.get("natpmp", False), ssdp="off")),
                mapeamentos=estado.get("mapeamentos", []),
                pontos=estado.get("pontos", {"ap1": True, "ap2": True} if r["cenario"] == "easymesh" else {}),
                interrupcoes=estado.get("interrupcoes", []),
                dns_configurado=cfg["dns"], cenario=r["cenario"], subrede=r["subrede"],
                gateway=str(net[2]), dns=redes.dns_dhcp(r), dhcp=r["dhcp"], estado=estado["estado"],
                internet_permitida=estado["internet_permitida"], internet_observada=estado["internet_observada"],
                rotas_disponiveis=estado.get("rotas_disponiveis"), falha=estado["falha"],
                vinculos=vinculos, clientes=[v for v in vinculos if v["conectada"]])


def redes_das_vms():
    """Um índice por identidade preserva homônimas na resposta de agente estado."""
    return {v["id"]: dict(id=r["id"], nome=r["nome"], cenario=r["cenario"], ipv4_reservado=v["ipv4"])
            for r, v in redes.vinculos(redes.Cadastro().ler())}


def edicao(params, uso):
    redes.exigir(len(params) >= 3, uso, "uso")
    _, *resto = params
    ajustes, faixa, reservas = {}, None, []
    while resto:
        chave = resto.pop(0)
        if chave in ("--dhcp", "--reserva"):
            redes.exigir(len(resto) >= 2, uso, "uso")
            par, resto = resto[:2], resto[2:]
            if chave == "--dhcp":
                redes.exigir(faixa is None, uso, "uso")
                faixa = par
            else:
                reservas.append(par)
        else:
            redes.exigir(chave in ("--dns", "--isolamento", "--saida", "--upnp", "--natpmp") and resto, uso, "uso")
            campo, valor = chave[2:], resto.pop(0)
            redes.exigir(campo not in ajustes, uso, "uso")
            if campo != "dns":
                redes.exigir(valor in ("on", "off"), uso, "uso")
                valor = valor == "on"
            ajustes[campo] = valor
    return ajustes, faixa, reservas


def alterar_enlace(params, uso):
    redes.exigir(len(params) >= 4, uso, "uso")
    nome, alvo, direcao, *opcoes = params
    redes.exigir(direcao in roteador.enlace.DIRECOES, uso, "uso")
    ajustes = {}
    campos = {"--latencia": "latencia_ms", "--jitter": "jitter_ms",
              "--perda": "perda_pct", "--banda": "banda_kbps"}
    if opcoes != ["limpar"]:
        redes.exigir(len(opcoes) % 2 == 0, uso, "uso")
        for chave, valor in zip(opcoes[::2], opcoes[1::2]):
            campo = campos.get(chave)
            redes.exigir(campo and campo not in ajustes, uso, "uso")
            try:
                numero = float(valor.replace(",", ".")) if campo == "perda_pct" else int(valor)
            except ValueError as erro:
                raise redes.ErroRede("uso", uso) from erro
            redes.exigir(0 <= numero <= roteador.enlace.LIMITES[campo], f"valor inválido para {chave}")
            ajustes[campo] = numero
    r = redes.rede(redes.Cadastro().ler(), nome)
    vm = None
    if alvo != "wan":
        atual = inventario()
        redes.por_id(atual)
        vm = redes.identidade(redes.resolver(atual, alvo))
        redes.exigir(vm and any(v["id"] == vm for v in r["vinculos"]),
                     "VM sem vínculo com a rede", "vinculo_diferente")
    resultado = roteador.Gerente(r).comando("enlace", vm, dict(direcao=direcao, ajustes=ajustes))
    config = resultado["enlace_wan"] if vm is None else resultado["enlaces"][vm]
    return dict(rede=nome, alvo=alvo, enlace=config)


def alterar_bloqueio(params, uso):
    if len(params) == 2 and params[1] == "limpar":
        valor = dict(tipo="limpar")
    elif len(params) == 3 and params[1] in roteador.bloqueios.TIPOS and params[2] in ("on", "off"):
        valor = dict(tipo=params[1], ativo=params[2] == "on", dominio=None)
    elif len(params) == 4 and params[1] == "https" and params[3] in ("on", "off"):
        dominio = params[2].lower().rstrip(".")
        redes.exigir(roteador.bloqueios.dominio_valido(dominio), f"domínio inválido: {params[2]}")
        valor = dict(tipo="https", ativo=params[3] == "on", dominio=dominio)
    else:
        raise redes.ErroRede("uso", uso)
    r = redes.rede(redes.Cadastro().ler(), params[0])
    estado = roteador.Gerente(r).comando("bloqueio", valor=valor)
    return dict(rede=r["nome"], id=r["id"], bloqueios=estado["bloqueios"],
                internet_permitida=estado["internet_permitida"])


def segundos(texto, uso):
    try:
        valor = float(texto.replace(",", "."))
    except ValueError as erro:
        raise redes.ErroRede("uso", uso) from erro
    return int(valor) if valor.is_integer() else valor


def vm_da_rede(r, referencia):
    atual = inventario()
    redes.por_id(atual)
    vm = redes.identidade(redes.resolver(atual, referencia))
    redes.exigir(vm and any(v["id"] == vm for v in r["vinculos"]), "VM sem vínculo com a rede", "vinculo_diferente")
    return vm


def interromper(params, uso):
    redes.exigir(len(params) in (3, 5) and (len(params) == 3 or params[3] == "--em"), uso, "uso")
    nome, alvo, duracao = params[:3]
    valor = dict(duracao=segundos(duracao, uso), em=segundos(params[4], uso) if len(params) == 5 else 0)
    r = redes.rede(redes.Cadastro().ler(), nome)
    vm = None if alvo == "internet" else vm_da_rede(r, alvo)
    estado = roteador.Gerente(r).comando("interromper", vm, valor)
    return dict(rede=nome, id=r["id"], interrupcoes=estado["interrupcoes"],
                internet_permitida=estado["internet_permitida"])


def listar_eventos(params, uso):
    redes.exigir(len(params) in (1, 3) and (len(params) == 1 or params[1] == "--desde"), uso, "uso")
    try:
        desde = int(params[2]) if len(params) == 3 else 0
    except ValueError as erro:
        raise redes.ErroRede("uso", uso) from erro
    r = redes.rede(redes.Cadastro().ler(), params[0])
    estado = roteador.Gerente(r).comando("eventos", valor=desde)
    return dict(rede=r["nome"], id=r["id"], eventos=estado["eventos"], metricas=estado["metricas"],
                interrupcoes=estado["interrupcoes"])


def executar(args, agente=False, *, inventario_atual=None):
    permitidos = {k: v for k, v in USO.items() if not agente or k != "remover"}
    if not args or args[0] in ("-h", "--help", "ajuda", "help"):
        ajuda = [f"rede {k} {v}".rstrip() for k, v in permitidos.items()]
        if not agente:
            ajuda.append("rede laboratorio <pasta-do-KMP> (interativo)")
        return dict(ajuda=ajuda)
    acao, *params = args
    if acao not in permitidos:
        raise redes.ErroRede("uso", "operação indisponível. Consulte rede ajuda")
    uso = f"uso: rede {acao} {permitidos[acao]}".rstrip()
    c = redes.Cadastro()
    if acao == "enlace":
        return alterar_enlace(params, uso)
    if acao == "bloqueio":
        return alterar_bloqueio(params, uso)
    if acao == "familia":
        redes.exigir(len(params) == 3 and params[1] in ("ipv4", "ipv6") and params[2] in ("on", "off"), uso, "uso")
        r = redes.rede(c.ler(), params[0])
        estado = roteador.Gerente(r).comando(acao, valor=dict(nome=params[1], ativa=params[2] == "on"))
        return resumo(r, redes.por_id(inventario()), estado)
    if acao == "servico":
        redes.exigir(len(params) == 3, uso, "uso")
        nome, k, valor = params
        redes.exigir((k == "ssdp" and valor in roteador.portas.MODOS) or
                     (k in ("upnp", "natpmp") and valor in ("on", "off")), uso, "uso")
        r = redes.rede(c.ler(), nome)
        estado = roteador.Gerente(r).comando(acao, valor=dict(nome=k, estado=valor if k == "ssdp" else valor == "on"))
        return resumo(r, redes.por_id(inventario()), estado)
    if acao in ("mover", "ponto"):
        redes.exigir(len(params) == 3 or (acao == "mover" and len(params) == 5 and params[3] == "--duracao"),
                     uso, "uso")
        r = redes.rede(c.ler(), params[0])
        if acao == "mover":
            vm = vm_da_rede(r, params[1])
            valor = dict(ponto=params[2], duracao=segundos(params[4], uso) if len(params) == 5 else 0.5)
        else:
            redes.exigir(params[2] in ("on", "off"), uso, "uso")
            vm = None
            valor = dict(ponto=params[1], ativo=params[2] == "on")
        estado = roteador.Gerente(r).comando(acao, vm, valor)
        return resumo(r, redes.por_id(inventario()), estado)
    if acao == "interromper":
        return interromper(params, uso)
    if acao == "eventos":
        return listar_eventos(params, uso)
    if acao == "restaurar":
        redes.exigir(len(params) == 1, uso, "uso")
        r = redes.rede(c.ler(), params[0])
        estado = roteador.Gerente(r).comando("restaurar")
        return dict(rede=r["nome"], id=r["id"], restaurada=True, internet_permitida=estado["internet_permitida"],
                    bloqueios=estado["bloqueios"], interrupcoes=estado["interrupcoes"])
    if acao == "clonar":
        redes.exigir(len(params) == 2 or len(params) == 4 and params[2] == "--subrede", uso, "uso")
        nova = c.criar(params[1], origem=params[0], subrede=params[3] if len(params) == 4 else None)
        return dict(rede=nova["nome"], id=nova["id"], cenario=nova["cenario"], subrede=nova["subrede"])
    if acao == "editar":
        ajustes, faixa, reservas = edicao(params, uso)
        r = c.editar(params[0], ajustes, faixa, reservas, inventario, parada)
        cfg = redes.opcoes(r)
        return dict(rede=r["nome"], id=r["id"], editada=True, dhcp=r["dhcp"],
                    dns=redes.dns_dhcp(r), dns_configurado=cfg["dns"],
                    isolamento=cfg["isolamento"], saida_padrao=cfg["saida"])
    if acao == "criar":
        redes.exigir(len(params) in (1, 3, 5), uso, "uso")
        nome = params[0]
        opcoes = dict(zip(params[1::2], params[2::2]))
        redes.exigir(len(opcoes) == len(params)//2 and set(opcoes) <= {"--cenario", "--subrede"}, uso, "uso")
        criada = c.criar(nome, opcoes.get("--cenario", "domestica"), opcoes.get("--subrede"))
        return dict(rede=nome, id=criada["id"], cenario=criada["cenario"], subrede=criada["subrede"])
    redes.exigir(len(params) == len(permitidos[acao].split()), uso, "uso")
    if acao == "cenarios":
        return dict(cenarios=[dict(nome=k, internet_permitida=v, isolamento=k == "visitantes") for k, v in redes.CENARIOS.items()])
    if acao == "listar":
        lista = c.ler()["redes"]
        encontrados = redes.por_id(inventario_atual if inventario_atual is not None else inventario()) if any(r["vinculos"] for r in lista) else {}
        return dict(redes=[resumo(r, encontrados) for r in lista])
    nome = params[0]
    if acao == "remover":
        c.remover(nome, verificar=parada)
        return dict(rede=nome, removida=True)
    if acao in ("conectar", "desconectar"):
        conectar = acao == "conectar"
        v = c.vincular(nome if conectar else None, params[1], inventario,
                       desconectar_de=None if conectar else nome, verificar=parada)
        return dict(rede=nome, vm=params[1], vinculada=conectar,
                    ipv4_reservado=v["ipv4"] if v else None, mac=v["mac"] if v else None)
    if acao == "internet":
        redes.exigir(params[1] in ("on", "off"), uso, "uso")
    r = redes.rede(c.ler(), nome)
    if acao == "internet":
        estado = roteador.Gerente(r).comando("internet", valor=params[1] == "on")
        return dict(rede=nome, id=r["id"], estado=estado["estado"],
                    internet_permitida=estado["internet_permitida"],
                    internet_observada=estado["internet_observada"])
    return resumo(r, redes.por_id(inventario()) if r["vinculos"] else {})


def resposta(args, agente=False):
    try:
        return {"ok": True, **executar(args, agente)}, 0
    except redes.ErroRede as erro:
        return erro.resposta(), 2 if erro.codigo == "uso" else 1
    except (OSError, ValueError) as erro:
        return redes.ErroRede("erro_io", str(erro)).resposta(), 1


def politica(r):
    return "saída permitida" if r["internet_permitida"] else "saída bloqueada"


def descrever_enlace(alvo, config):
    return [f"{alvo} {sentido}  latência {v['latencia_ms']} ms  jitter {v['jitter_ms']} ms  "
            f"perda {v['perda_pct']}%  banda " +
            (f"{v['banda_kbps']} kbit/s" if v["banda_kbps"] else "livre")
            for sentido, v in config.items()]


def texto(d):
    if "ajuda" in d:
        return "\n".join("portbench " + linha for linha in d["ajuda"]) + "\nUse --json para automação."
    if "cenarios" in d:
        return "\n".join(f"{c['nome']}  {politica(c)}" + ("  consoles isolados" if c["isolamento"] else "")
                         for c in d["cenarios"])
    if "redes" in d:
        return "\n".join(f"{r['rede']}  {r['cenario']}  {r['subrede']}  {r['estado']}  "
                         f"{len(r['clientes'])}/{len(r['vinculos'])} conectadas  {politica(r)}"
                         for r in d["redes"]) or "Nenhuma rede cadastrada."
    nome = d["rede"]
    if "eventos" in d:
        return texto_eventos(d)
    if d.get("restaurada"):
        return f"{nome} restaurada aos valores do cenário ({politica(d)}, sem bloqueios, enlaces nem pausas)."
    if "interrupcoes" in d and "vinculos" not in d:
        return "\n".join(descrever_interrupcao(i) for i in d["interrupcoes"]) or f"{nome} sem interrupções"
    if "enlace" in d:
        return "\n".join(descrever_enlace(d["alvo"], d["enlace"])) or f"{d['alvo']} sem efeitos"
    if "bloqueios" in d and "vinculos" not in d:
        return f"{nome}  {descrever_bloqueios(d['bloqueios'])}"
    if d.get("editada"):
        return f"Rede {nome} atualizada."
    if "vinculos" in d:
        medicao = {None: "desconhecida", True: "disponível", False: "indisponível"}
        linhas = [f"{nome}  {d['cenario']}  {d['estado']}  {politica(d)}",
                  f"Internet observada: {medicao[d['internet_observada']]}",
                  f"ID {d['id']}  {d['subrede']}  gateway {d['gateway']}  DNS {d['dns']}",
                  f"DHCP {d['dhcp']['inicio']} a {d['dhcp']['fim']}  "
                  f"isolamento {'on' if d['isolamento'] else 'off'}  saída padrão {'on' if d['saida_padrao'] else 'off'}"]
        servicos = d["servicos"]
        linhas.append("Serviços " + " · ".join(f"{k} {v if k == 'ssdp' else 'on' if v else 'off'}"
                                               for k, v in servicos.items()))
        f = d.get("familias")
        if f:
            linhas.append(f"IPv4 {'ativo' if f['ipv4'] else 'só administração'} · IPv6 {'ativo' if f['ipv6'] else 'cortado'}"
                          f" · {f['prefixo']} · DNS {f['dns']} · servidor [{f['servidor']}]:7000")
            linhas.append(f"IPv6 externo · rota no PC {f['rota_host']} · QEMU {f['backend']} · saída {f['saida_ipv6']}")
        transito = d.get("transito")
        externo = "127.0.0.1"
        if transito:
            externo = transito["wan"]
            linhas.append(f"Trânsito WAN {externo} · saída {transito['publico']} · NAT {transito['nat']} · "
                          f"servidor {transito['servidor']}:{transito['porta']} · recusados {transito['recusados']}")
            if transito.get("laboratorio"):
                linhas.append(f"Laboratório KMP · catálogo https://{transito['laboratorio']}:8443/ · tracker 6969 · seed 6881")
            for t in transito["traducoes"]:
                salto = f" → {externo}:{t['porta_wan']}" if externo != transito["publico"] else ""
                linhas.append(f"  {t['vm']} {t['protocolo']} {t['interna']}{salto} → {transito['publico']}:{t['externa']}"
                              f" para {t['destino']}:{t['porta_destino']}")
        for m in d["mapeamentos"]:
            linhas.append(f"{m['vm']} {m['metodo']} {m['protocolo']} {externo}:{m['externa']} → "
                          f"{m['ipv4']}:{m['interna']} ({m['restante_s']} s)")
        for ponto, ativo in d.get("pontos", {}).items():
            papel = "controlador" if ponto == "ap1" else "agente"
            linhas.append(f"{ponto} ({papel}) {'on' if ativo else 'off'}")
        linhas.append(descrever_bloqueios(d["bloqueios"]))
        linhas.extend(descrever_interrupcao(i) for i in d["interrupcoes"])
        linhas.extend(descrever_enlace("WAN", d["enlace_wan"]))
        for v in d["vinculos"]:
            situacao = "conectada" if v["conectada"] else "desligada" if v["disponivel"] else "indisponível"
            if v["ligada"] and not v["conectada"]:
                situacao = "ligada sem conexão ao VR"
            if v["suspensa"]:
                situacao = "suspensa"
            if v.get("ponto"):
                situacao += " em " + v["ponto"]
            ssh = f"127.0.0.1:{v['ssh_porta']}" if v["ssh_porta"] else "—"
            linhas.append(f"{v['vm']}  {situacao}  {v['mac']}  reserva {v['ipv4_reservado']}  "
                          f"IP {v['ipv4'] or '—'}  SSH {ssh}")
            if f:
                linhas.append("  IPv6 " + (", ".join(v["ipv6"]) or "ainda não observado"))
            if v.get("troca"):
                t = v["troca"]
                tempo = "em curso" if t["interrupcao_ms"] is None else f"{t['interrupcao_ms']} ms"
                app = t["recuperacao_aplicacao_ms"]
                retorno = "sem confirmação" if app is None else f"{app} ms"
                linhas.append(f"  {t['origem']} → {t['destino']} · interrupção {tempo} · "
                              f"perdidos {t['perdidos']} · recuperação da aplicação {retorno}")
            linhas.extend(descrever_enlace(v["vm"], v["enlace"]))
        return "\n".join(linhas)
    if "removida" in d:
        return f"Rede {nome} removida."
    if "vinculada" in d:
        return (f"{d['vm']} vinculada a {nome}, reserva {d['ipv4_reservado']}."
                if d["vinculada"] else f"{d['vm']} em NAT individual.")
    if "internet_permitida" in d:
        return f"{nome}  {politica(d)}"
    return f"Rede {nome} criada em {d['subrede']} ({d['cenario']})."


if __name__ == "__main__":
    args = sys.argv[1:]
    maquina = "--json" in args
    if maquina:
        args.remove("--json")
    dados, codigo = resposta(args)
    if maquina:
        print(json.dumps(dados, ensure_ascii=False))
    elif codigo:
        print(dados["erro"], file=sys.stderr)
    else:
        print(texto(dados))
    sys.exit(codigo)

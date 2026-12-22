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
    "criar": "<rede> [--cenario domestica|lan-offline] [--subrede IPv4/24]",
    "estado": "<rede>",
    "conectar": "<rede> <vm>",
    "desconectar": "<rede> <vm>",
    "internet": "<rede> on|off",
    "remover": "<rede>",
}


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
                             perfil=vm["profile"] if vm else None,
                             biblioteca=vm["lib"] if vm else v["biblioteca"],
                             disponivel=bool(vm and vm["disk"]), ligada=bool(vm and vm["running"]),
                             conectada=bool(cliente), suspensa=cliente.get("suspensa", False),
                             mac=v["mac"], ipv4_reservado=v["ipv4"], ipv4=cliente.get("ipv4"),
                             ssh_porta=cliente.get("ssh_porta"), ssh_configurada=v["ssh_porta"],
                             ssh_ativo=bool(cliente.get("ssh_porta"))))
    net = ipaddress.IPv4Network(r["subrede"])
    return dict(id=r["id"], rede=r["nome"], cenario=r["cenario"], subrede=r["subrede"],
                gateway=str(net[2]), dns=str(net[3]), dhcp=r["dhcp"], estado=estado["estado"],
                internet_permitida=estado["internet_permitida"], internet_observada=estado["internet_observada"],
                rotas_disponiveis=estado.get("rotas_disponiveis"), falha=estado["falha"],
                vinculos=vinculos, clientes=[v for v in vinculos if v["conectada"]])


def redes_das_vms():
    """Um índice por identidade preserva homônimas na resposta de agente estado."""
    return {v["id"]: dict(id=r["id"], nome=r["nome"], cenario=r["cenario"], ipv4_reservado=v["ipv4"])
            for r, v in redes.vinculos(redes.Cadastro().ler())}


def executar(args, agente=False, *, inventario_atual=None):
    permitidos = {k: v for k, v in USO.items() if not agente or k != "remover"}
    if not args or args[0] in ("-h", "--help", "ajuda", "help"):
        return dict(ajuda=[f"rede {k} {v}".rstrip() for k, v in permitidos.items()])
    acao, *params = args
    if acao not in permitidos:
        raise redes.ErroRede("uso", "operação indisponível. Consulte rede ajuda")
    uso = f"uso: rede {acao} {permitidos[acao]}".rstrip()
    c = redes.Cadastro()
    if acao == "criar":
        redes.exigir(len(params) in (1, 3, 5), uso, "uso")
        nome = params[0]
        opcoes = dict(zip(params[1::2], params[2::2]))
        redes.exigir(len(opcoes) == len(params)//2 and set(opcoes) <= {"--cenario", "--subrede"}, uso, "uso")
        criada = c.criar(nome, opcoes.get("--cenario", "domestica"), opcoes.get("--subrede"))
        return dict(rede=nome, id=criada["id"], cenario=criada["cenario"], subrede=criada["subrede"])
    redes.exigir(len(params) == len(permitidos[acao].split()), uso, "uso")
    if acao == "cenarios":
        return dict(cenarios=[dict(nome=k, internet_permitida=v) for k, v in redes.CENARIOS.items()])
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


def texto(d):
    if "ajuda" in d:
        return "\n".join("portbench " + linha for linha in d["ajuda"]) + "\nUse --json para automação."
    if "cenarios" in d:
        return "\n".join(f"{c['nome']}  {politica(c)}" for c in d["cenarios"])
    if "redes" in d:
        return "\n".join(f"{r['rede']}  {r['cenario']}  {r['subrede']}  {r['estado']}  "
                         f"{len(r['clientes'])}/{len(r['vinculos'])} conectadas  {politica(r)}"
                         for r in d["redes"]) or "Nenhuma rede cadastrada."
    nome = d["rede"]
    if "vinculos" in d:
        medicao = {None: "desconhecida", True: "disponível", False: "indisponível"}
        linhas = [f"{nome}  {d['cenario']}  {d['estado']}  {politica(d)}",
                  f"Internet observada: {medicao[d['internet_observada']]}",
                  f"ID {d['id']}  {d['subrede']}  gateway {d['gateway']}  DNS {d['dns']}"]
        for v in d["vinculos"]:
            situacao = "conectada" if v["conectada"] else "desligada" if v["disponivel"] else "indisponível"
            if v["ligada"] and not v["conectada"]:
                situacao = "ligada sem conexão ao VR"
            if v["suspensa"]:
                situacao = "suspensa"
            ssh = f"127.0.0.1:{v['ssh_porta']}" if v["ssh_porta"] else "—"
            linhas.append(f"{v['vm']}  {situacao}  {v['mac']}  reserva {v['ipv4_reservado']}  "
                          f"IP {v['ipv4'] or '—'}  SSH {ssh}")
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

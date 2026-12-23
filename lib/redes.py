"""Cadastro de redes do portbench. Não inicia processos nem configura o host."""
import fcntl
import hashlib
import ipaddress
import json
import os
from pathlib import Path
import re
import tempfile
import time
import uuid
from contextlib import contextmanager, ExitStack

CENARIOS = {"domestica": True, "lan-offline": False, "visitantes": True, "easymesh": True, "casas": False, "cgnat": False,
            "dual-stack": False, "ipv6": False}
TRANSICOES = {
    "parada": {"iniciando"},
    "iniciando": {"ativa", "falha", "encerrando"},
    "ativa": {"encerrando", "falha"},
    "encerrando": {"parada", "falha"},
    "falha": {"iniciando", "encerrando"},
}
PRIVADAS = tuple(map(ipaddress.ip_network, ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16")))
NOME = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")
ID = re.compile(r"[0-9a-f]{32}")
MAC = re.compile(r"(?:[0-9a-f]{2}:){5}[0-9a-f]{2}")


class ErroRede(Exception):
    def __init__(self, codigo, mensagem):
        self.codigo = codigo
        super().__init__(mensagem)

    def resposta(self):
        return {"ok": False, "codigo_erro": self.codigo, "erro": str(self)}


def exigir(condicao, mensagem, codigo="configuracao_invalida"):
    if not condicao:
        raise ErroRede(codigo, mensagem)


def opcoes(r):
    """Cadastros v1 sem personalização seguem o perfil original."""
    c = r["cenario"]
    return r.get("opcoes", dict(dns="auto", isolamento=c == "visitantes", saida=CENARIOS[c]))


def dns_dhcp(r):
    dns = opcoes(r)["dns"]
    return str(ipaddress.IPv4Network(r["subrede"])[3]) if dns == "auto" else dns


class Execucao:
    """Observações efêmeras. Uma troca de política invalida a última medição."""
    def __init__(self, cenario, saida=None):
        exigir(cenario in CENARIOS, "cenário desconhecido", "cenario_invalido")
        self.estado = "parada"
        self.padrao = CENARIOS[cenario] if saida is None else saida
        self.permitida = self.padrao
        self.observada = None
        self.falha = None

    def transitar(self, destino, falha=None):
        exigir(destino in TRANSICOES[self.estado], f"transição inválida de {self.estado} para {destino}",
               "transicao_invalida")
        exigir((destino == "falha" and isinstance(falha, str) and falha) or
               (destino != "falha" and falha is None), "informe o motivo apenas em falhas")
        self.estado, self.falha, self.observada = destino, falha, None
        if destino == "parada":
            self.permitida = self.padrao

    def internet(self, permitir):
        exigir(self.estado == "ativa" and type(permitir) is bool, "rede inativa ou valor inválido",
               "operacao_invalida")
        if permitir != self.permitida:
            self.permitida, self.observada = permitir, None

    def observar(self, resultado):
        exigir(self.estado == "ativa" and type(resultado) is bool, "medição inválida", "operacao_invalida")
        self.observada = resultado

    def resumo(self):
        return dict(estado=self.estado, internet_permitida=self.permitida,
                    internet_observada=self.observada, falha=self.falha)


def unico(conjunto, valor, campo):
    exigir(valor not in conjunto, f"{campo} duplicado: {valor}", "conflito")
    conjunto.add(valor)


def campos(obj, nomes):
    exigir(isinstance(obj, dict) and set(obj) == set(nomes.split()), f"esperados os campos {nomes}")


def validar(dados):
    campos(dados, "versao redes")
    exigir(type(dados["versao"]) is int and dados["versao"] == 1, "versão de redes desconhecida",
           "versao_incompativel")
    exigir(isinstance(dados["redes"], list), "redes deve ser uma lista")
    nomes, ids, macs, portas = set(), set(), set(), set()
    subredes = []
    try:
        for r in dados["redes"]:
            campos(r, "id nome cenario subrede dhcp vinculos" +
                   (" opcoes" if isinstance(r, dict) and "opcoes" in r else ""))
            exigir(ID.fullmatch(r["id"]), "ID de rede inválido")
            unico(ids, r["id"], "ID")
            exigir(NOME.fullmatch(r["nome"]), "nome de rede inválido", "nome_invalido")
            unico(nomes, r["nome"], "nome")
            exigir(r["cenario"] in CENARIOS, "cenário desconhecido", "cenario_invalido")
            cfg = opcoes(r)
            exigir(isinstance(cfg, dict) and {"dns", "isolamento", "saida"} <= cfg.keys()
                   <= {"dns", "isolamento", "saida", "upnp", "natpmp"}, "opções inválidas")
            exigir(all(type(cfg.get(k, False)) is bool for k in ("upnp", "natpmp")), "serviço inválido")
            exigir(type(cfg["isolamento"]) is bool and type(cfg["saida"]) is bool, "política inválida")
            if cfg["dns"] != "auto":
                exigir(isinstance(cfg["dns"], str), "DNS inválido")
                dns = ipaddress.IPv4Address(cfg["dns"])
                exigir(dns.is_global and not dns.is_multicast and not dns.is_reserved,
                       "use DNS auto ou um endereço IPv4 público")
            net = ipaddress.IPv4Network(r["subrede"])
            exigir(str(net) == r["subrede"] and net.prefixlen == 24 and any(net.subnet_of(p) for p in PRIVADAS),
                   "use uma sub-rede IPv4 privada /24")
            exigir(not any(net.overlaps(n) for n in subredes), "sub-redes sobrepostas", "conflito")
            subredes.append(net)
            campos(r["dhcp"], "inicio fim")
            inicio, fim = (ipaddress.IPv4Address(r["dhcp"][k]) for k in ("inicio", "fim"))
            exigir(all(isinstance(x, str) for x in r["dhcp"].values()), "endereços DHCP inválidos")
            exigir(net[4] <= inicio <= fim <= net[254] and int(fim) - int(inicio) < 16,
                   "use até 16 endereços consecutivos da sub-rede entre .4 e .254")
            exigir(isinstance(r["vinculos"], list), "vínculos devem formar uma lista")
            ips = set()
            for v in r["vinculos"]:
                campos(v, "id nome biblioteca mac ipv4 ssh_porta")
                exigir(ID.fullmatch(v["id"]) and NOME.fullmatch(v["nome"]), "VM inválida")
                unico(ids, v["id"], "ID")
                exigir(isinstance(v["biblioteca"], str) and Path(v["biblioteca"]).is_absolute()
                       and "\0" not in v["biblioteca"], "biblioteca inválida")
                exigir(MAC.fullmatch(v["mac"]) and not int(v["mac"][:2], 16) & 1
                       and v["mac"] != "00:00:00:00:00:00", "MAC inválido")
                unico(macs, v["mac"], "MAC")
                exigir(isinstance(v["ipv4"], str) and inicio <= ipaddress.IPv4Address(v["ipv4"]) <= fim,
                       "IP fora da faixa DHCP")
                unico(ips, v["ipv4"], "IP")
                porta = v["ssh_porta"]
                if porta is not None:
                    exigir(type(porta) is int and 1 <= porta <= 65535, "porta SSH inválida")
                    unico(portas, porta, "porta SSH")
    except (TypeError, ValueError) as erro:
        raise ErroRede("configuracao_invalida", f"valor inválido no cadastro: {erro}") from erro


def gravar(arquivo, texto):
    # A trava fica em outro inode para continuar valendo depois do rename.
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=arquivo.parent, delete=False) as tmp:
        try:
            tmp.write(texto)
            tmp.flush()
            os.fsync(tmp.fileno())
            os.replace(tmp.name, arquivo)
        finally:
            Path(tmp.name).unlink(missing_ok=True)


def resolver(inventario, referencia):
    nome, sep, alvo = referencia.partition("@")
    candidatos = [v for v in inventario["vms"] if v["name"] == nome]
    if sep:
        if alvo in ("pc", "cartucho"):
            pastas = {l["path"] for l in inventario["libs"] if l["source"] == alvo}
        else:
            pastas = {os.path.realpath(alvo)} if alvo else set()
        candidatos = [v for v in candidatos if v["lib"] in pastas]
    exigir(candidatos, f"VM indisponível: {referencia}", "vm_indisponivel")
    exigir(len(candidatos) == 1, "escolha " + " ou ".join(v["id"] for v in candidatos), "vm_ambigua")
    return candidatos[0]


@contextmanager
def travar_vm(vm):
    """Mesmo arquivo de lock_vm no Bash, inclusive o NUL de realpath -z."""
    pasta = os.path.realpath(os.path.join(vm["lib"], vm["name"]))
    chave = hashlib.sha256(os.fsencode(pasta) + b"\0").hexdigest()
    base = Path(os.environ.get("XDG_RUNTIME_DIR") or "/tmp") / "portbench" / f"travas-{os.getuid()}"
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    with (base / chave).open("a") as trava:
        try:
            fcntl.flock(trava, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as erro:
            raise ErroRede("vm_ocupada", "VM em uso, aguarde o fim da operação") from erro
        yield


def marcador(vm):
    return Path(vm["lib"]) / vm["name"] / "rede.id"


def identidade(vm):
    arquivo = marcador(vm)
    try:
        valor = arquivo.read_text(encoding="ascii").strip()
    except FileNotFoundError:
        return None
    except (OSError, UnicodeError) as erro:
        raise ErroRede("erro_io", f"não foi possível ler {arquivo}: {erro}") from erro
    exigir(ID.fullmatch(valor), f"identificador inválido em {arquivo}")
    return valor


def por_id(inventario):
    encontrados = {}
    for vm in inventario["vms"]:
        chave = identidade(vm)
        if chave:
            exigir(chave not in encontrados, f"identidade de VM duplicada: {chave}", "vm_duplicada")
            encontrados[chave] = vm
    return encontrados


def rede(dados, nome):
    for item in dados["redes"]:
        if item["nome"] == nome:
            return item
    raise ErroRede("rede_inexistente", f"rede inexistente: {nome}")


def vinculos(dados):
    for r in dados["redes"]:
        for v in r["vinculos"]:
            yield r, v


def aguardar_trava(arquivo, limite=10):
    """Não deixar um agente ou janela aguardando para sempre outro processo."""
    prazo = time.monotonic() + limite
    while True:
        try:
            fcntl.flock(arquivo, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return
        except BlockingIOError as erro:
            if time.monotonic() >= prazo:
                raise ErroRede("tempo_esgotado", "outro processo ainda está alterando a rede") from erro
            time.sleep(.05)


class Cadastro:
    def __init__(self, pasta=None):
        base = os.getenv("XDG_CONFIG_HOME") or Path.home() / ".config"
        self.pasta = Path(pasta) if pasta is not None else Path(base) / "portbench"
        self.arquivo = self.pasta / "redes.json"

    def ler(self):
        try:
            dados = json.loads(self.arquivo.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {"versao": 1, "redes": []}
        except ValueError as erro:
            raise ErroRede("configuracao_invalida", f"não foi possível ler {self.arquivo}: {erro}") from erro
        except OSError as erro:
            raise ErroRede("erro_io", str(erro)) from erro
        validar(dados)
        return dados

    @contextmanager
    def alterar(self):
        try:
            self.pasta.mkdir(mode=0o700, parents=True, exist_ok=True)
            with (self.pasta / "redes.lock").open("a") as trava:
                aguardar_trava(trava)
                dados = self.ler()
                yield dados
                validar(dados)
                gravar(self.arquivo, json.dumps(dados, ensure_ascii=False, indent=2) + "\n")
        except OSError as erro:
            raise ErroRede("erro_io", str(erro)) from erro

    def criar(self, nome, cenario="domestica", subrede=None, *, origem=None):
        with self.alterar() as dados:
            if subrede is None:
                usadas = {r["subrede"] for r in dados["redes"]}
                subrede = next((f"192.168.{i}.0/24" for i in range(50, 256)
                                if f"192.168.{i}.0/24" not in usadas), None)
                exigir(subrede, "informe uma sub-rede livre", "sem_subrede")
            try:
                net = ipaddress.IPv4Network(subrede)
                exigir(net.prefixlen == 24, "use uma sub-rede /24")
            except (ValueError, TypeError) as erro:
                raise ErroRede("configuracao_invalida", "sub-rede IPv4 inválida") from erro
            nova = dict(id=uuid.uuid4().hex, nome=nome, cenario=cenario, subrede=subrede,
                        dhcp=dict(inicio=str(net[15]), fim=str(net[30])), vinculos=[])
            if origem is not None:
                modelo = rede(dados, origem)
                nova["cenario"] = modelo["cenario"]
                nova["opcoes"] = opcoes(modelo).copy()
                nova["dhcp"] = {k: str(net[int(ipaddress.IPv4Address(ip)) % 256])
                                for k, ip in modelo["dhcp"].items()}
            dados["redes"].append(nova)
        return nova

    def editar(self, nome, ajustes, faixa, reservas, inventario, verificar):
        """Validar uma única alteração, inclusive permutas de IP entre duas VMs."""
        with self.alterar() as dados:
            r = rede(dados, nome)
            verificar(r)
            r["opcoes"] = {**opcoes(r), **ajustes}
            if faixa is not None:
                r["dhcp"] = dict(inicio=faixa[0], fim=faixa[1])
            if reservas:
                atual = inventario()
                por_id(atual)  # Recusar UUID duplicado em cópias manuais.
                alvos = {v["id"]: v for v in r["vinculos"]}
                alteradas = set()
                for referencia, ipv4 in reservas:
                    vm = resolver(atual, referencia)
                    chave = identidade(vm)
                    exigir(chave in alvos, f"{referencia} não pertence a {nome}", "vinculo_diferente")
                    exigir(not vm["running"], "desligue a VM antes de editar", "vm_ligada")
                    unico(alteradas, chave, "reserva")
                    alvos[chave]["ipv4"] = ipv4
        return r

    def remover(self, nome, verificar=None):
        with self.alterar() as dados:
            alvo = rede(dados, nome)
            exigir(not alvo["vinculos"], "rede com VMs vinculadas", "rede_em_uso")
            if verificar:
                verificar(alvo)
            dados["redes"].remove(alvo)

    def vincular(self, nome, referencia, inventario, *, desconectar_de=None, verificar=None):
        """nome=None devolve a VM ao NAT individual. Ler inventário sob a trava."""
        # Manter a trava da VM até a substituição atômica do cadastro.
        with ExitStack() as pilha, self.alterar() as dados:
            atual = inventario()
            vm = resolver(atual, referencia)
            exigir(not vm["running"], "desligue a VM antes de trocar a rede", "vm_ligada")
            exigir(vm["disk"], "VM sem disco disponível", "vm_indisponivel")
            pilha.enter_context(travar_vm(vm))
            alvo = rede(dados, nome) if nome is not None else None
            encontrados = por_id(atual)
            chave = next((k for k, item in encontrados.items() if item is vm), None)
            if desconectar_de is not None:
                rede(dados, desconectar_de)
            anterior = origem = None
            for r, v in vinculos(dados):
                if v["id"] == chave:
                    anterior, origem = v, r
                    break
            if desconectar_de is not None and origem and origem["nome"] != desconectar_de:
                raise ErroRede("vinculo_diferente", f"VM vinculada a {origem['nome']}")
            if origem is alvo and anterior and anterior["biblioteca"] == vm["lib"] and (
                    str(anterior["ssh_porta"] or "") == str(vm["ssh_port"] or "")):
                return anterior
            if verificar:
                if origem:
                    verificar(origem)
                if alvo and alvo is not origem:
                    verificar(alvo)
            if origem:
                origem["vinculos"].remove(anterior)
            if alvo is None:
                return None
            usados = {v["ipv4"] for v in alvo["vinculos"]}
            ini, fim = (int(ipaddress.IPv4Address(alvo["dhcp"][k])) for k in ("inicio", "fim"))
            ip = next((str(ipaddress.IPv4Address(i)) for i in range(ini, fim+1)
                       if str(ipaddress.IPv4Address(i)) not in usados), None)
            exigir(ip, "faixa DHCP esgotada", "sem_endereco")
            if origem is alvo:
                ip = anterior["ipv4"]
            try:
                porta = int(vm["ssh_port"]) if vm["ssh_port"] else None
            except ValueError as erro:
                raise ErroRede("configuracao_invalida", "porta SSH inválida") from erro
            novo = dict(id=chave or uuid.uuid4().hex, nome=vm["name"], biblioteca=vm["lib"],
                        mac=anterior["mac"] if anterior else "52:54:00:" + uuid.uuid4().bytes[:3].hex(":"),
                        ipv4=ip, ssh_porta=porta)
            alvo["vinculos"].append(novo)
            validar(dados)
            if chave is None:
                gravar(marcador(vm), novo["id"] + "\n")
        return novo

    def plano(self, inventario, referencia):
        """Dados para o futuro backend. A consulta nunca cria uma identidade."""
        vm = resolver(inventario, referencia)
        dados = self.ler()
        if dados["redes"]:
            encontrados = por_id(inventario)
            for r, v in vinculos(dados):
                if encontrados.get(v["id"]) is not vm:
                    continue
                exigir(vm["disk"], "VM sem disco disponível", "vm_indisponivel")
                exigir(str(v["ssh_porta"] or "") == str(vm["ssh_port"] or ""),
                       "porta SSH mudou, atualize o vínculo com a VM desligada", "conflito")
                net = ipaddress.IPv4Network(r["subrede"])
                return dict(modo="compartilhada", rede=r["nome"], rede_id=r["id"],
                            cenario=r["cenario"], subrede=r["subrede"],
                            gateway=str(net[2]), dns=str(net[3]), mac=v["mac"],
                            ipv4=v["ipv4"], ssh_porta=v["ssh_porta"])
        return {"modo": "nat-individual"}

    def situacao(self, inventario):
        """A ausência no inventário nunca comprova exclusão."""
        encontrados = por_id(inventario)
        resultado = []
        for r, v in vinculos(self.ler()):
            vm = encontrados.get(v["id"])
            resultado.append(dict(rede=r["nome"], **v, disponivel=bool(vm and vm["disk"]),
                                  referencia=vm["id"] if vm else None,
                                  biblioteca_atual=vm["lib"] if vm else None))
        return resultado

    def confirmar_exclusao(self, chave):
        """O fluxo de apagar chama isto somente após excluir com sucesso."""
        with self.alterar() as dados:
            for r, v in vinculos(dados):
                if v["id"] == chave:
                    r["vinculos"].remove(v)
                    return

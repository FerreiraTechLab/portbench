"""Integração do boot e da administração com o cadastro de redes."""
import os
from pathlib import Path
import sys

if __package__:
    from . import redes, roteador
else:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import redes
    import roteador


def vm_da_pasta(pasta):
    return dict(name=pasta.name, lib=str(pasta.parent))


def vinculo(pasta, dados):
    chave = redes.identidade(vm_da_pasta(pasta))
    for r, v in redes.vinculos(dados):
        if v["id"] == chave:
            return r, v
    return None, None


def preparar(pasta, porta, ssh, bibliotecas):
    dados = redes.Cadastro().ler()
    r, v = vinculo(pasta, dados)
    if not r:
        for _, anterior in redes.vinculos(dados):
            if anterior["biblioteca"] == str(pasta.parent) and anterior["nome"] == pasta.name:
                raise redes.ErroRede("identidade_ausente", "identidade diferente da cadastrada, confira rede.id")
        return ""
    # Uma cópia manual de uma pasta não pode tomar a identidade de outra VM.
    for base in bibliotecas:
        for conf in Path(base).glob("*/vm.conf"):
            outra = conf.parent
            if outra != pasta and redes.identidade(vm_da_pasta(outra)) == v["id"]:
                raise redes.ErroRede("vm_duplicada", f"identidade duplicada em {pasta} e {outra}")
    redes.exigir(str(v["ssh_porta"] or "") == porta, "porta SSH alterada, atualize o vínculo", "conflito")
    gerente = roteador.Gerente(r)
    resultado = gerente.comando("iniciar", v["id"], ssh)
    caminho = resultado["socket"].replace(",", ",,")
    return f"{v['mac']}\tstream,id=n0,server=off,addr.type=unix,addr.path={caminho}"


def ssh_ativo(pasta, porta, args):
    """Conferir o backend do processo que usa o disco, inclusive após reabrir a GUI."""
    if not porta or not args:
        return False
    for i, arg in enumerate(args[:-1]):
        if arg != "-netdev":
            continue
        opcoes = args[i+1].split(",")
        if "id=n0" not in opcoes:
            continue
        if opcoes[0] == "user":
            return f"hostfwd=tcp:127.0.0.1:{porta}-:22" in opcoes
        if opcoes[0] == "stream":
            if os.getenv("PORTBENCH_ENSAIO_REDE") == "1" and (pasta / "lan.sock").is_socket():
                return True  # compatibilidade com o ensaio avulso do E01
            r, v = vinculo(pasta, redes.Cadastro().ler())
            if not r:
                return False
            gerente = roteador.Gerente(r)
            estado = gerente.comando("estado")
            return any(c["id"] == v["id"] and str(c["ssh_porta"]) == str(porta)
                       for c in estado["clientes"])
    return False


def main():
    acao, caminho, *args = sys.argv[1:]
    pasta = Path(caminho)
    if acao == "preparar":
        print(preparar(pasta, args[0], args[1] == "1", args[2:]))
    elif acao == "cancelar":
        r, v = vinculo(pasta, redes.Cadastro().ler())
        if r:
            gerente = roteador.Gerente(r)
            if gerente.comando("estado")["estado"] == "ativa":
                gerente.comando("cancelar", v["id"])
    elif acao == "ssh":
        import status
        processo = status.running_qmp_sockets().get(args[1], [])
        if not any(a.startswith(f"file={pasta}/disco.qcow2,") for a in processo):
            sys.exit(1)
        sys.exit(0 if ssh_ativo(pasta, args[0], processo) else 1)
    elif acao == "excluida":
        redes.Cadastro().confirmar_exclusao(caminho)
    else:
        sys.exit("operação de rede desconhecida")


if __name__ == "__main__":
    try:
        main()
    except (redes.ErroRede, OSError) as erro:
        sys.exit(f"portbench: rede: {erro}")

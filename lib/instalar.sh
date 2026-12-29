#!/bin/bash
# lib/instalar.sh — instala o portbench para o usuário: uma cópia do código, a CLI no PATH e os atalhos do menu.
# Carregado pelo portbench (comandos instalar, desinstalar e o fim do setup) e pelo dist/linux/empacotar.sh (só a
# lista de arquivos). Assim quem baixou a AppImage ou clonou o repositório uma vez tem "portbench" no terminal e no
# menu, sem depender do clone nem da AppImage montada.
#
#   ~/.local/share/portbench-app/<versão>/    o código (uma pasta por versão; a AppImage já usava este lugar)
#   ~/.local/share/portbench-app/atual        link para a versão em uso
#   ~/.local/bin/portbench                    link para atual/portbench (no Fedora, ~/.local/bin já está no PATH)
#   ~/.local/share/applications/*.desktop     atalhos do menu, apontando para atual (gui/desktop.py)
#
# As VMs, as pastas das VMs e os componentes (kernel, overlays) ficam onde sempre ficaram: nada disto os toca.

# O que forma o app: a mesma lista para os pacotes do sistema, a AppImage e a instalação a partir do clone.
PORTBENCH_ARQUIVOS=(portbench LICENSE README.md AGENTS.md gui lib profiles guest examples kernel overlay libmks docs image/icon.png)

app_base() { printf '%s\n' "${XDG_DATA_HOME:-$HOME/.local/share}/portbench-app"; }
app_bin() { printf '%s\n' "$HOME/.local/bin"; }

# hash curto dos arquivos do app em <raiz> (a versão de uma instalação feita a partir do clone)
app_hash() {
  ( cd "$1" && find "${PORTBENCH_ARQUIVOS[@]}" -type f ! -name '*.pyc' ! -path '*/__pycache__/*' ! -name local.conf \
      -print0 2>/dev/null | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-16 )
}

# copia os arquivos do app de <raiz> para <destino> (que não pode existir), sem caches nem ajustes locais
app_copiar() {
  local src=$1 dest=$2 stage
  stage=$(mktemp -d "$(dirname "$dest")/.instalando-XXXXXX")
  chmod 755 "$stage"   # o mktemp cria com 700; a cópia instalada fica como a de um pacote
  if ! tar -C "$src" --exclude=__pycache__ --exclude='*.pyc' --exclude=local.conf -cf - "${PORTBENCH_ARQUIVOS[@]}" \
      | tar -C "$stage" -xf -; then
    rm -rf -- "$stage"; return 1
  fi
  # duas instalações ao mesmo tempo: a primeira ganha, a outra descarta a sua cópia
  mv -nT -- "$stage" "$dest" 2>/dev/null || true
  rm -rf -- "$stage"
  [ -x "$dest/portbench" ]
}

# troca um link de uma vez só (um link temporário renomeado por cima do antigo)
app_link() {
  local alvo=$1 link=$2 tmp
  tmp="$(dirname "$link")/.$(basename "$link").$$"
  ln -sfn -- "$alvo" "$tmp" && mv -fT -- "$tmp" "$link"
}

# a versão em uso por algum processo (uma interface aberta, uma VM ligada): não pode ser apagada
app_em_uso() {
  local dir=$1 p
  for p in /proc/[0-9]*; do
    [ "${p#/proc/}" = "$$" ] && continue           # o próprio portbench que está instalando/desinstalando
    # o processo pode terminar no meio da varredura: o erro do "<" também vai para /dev/null
    { tr '\0' '\n' < "$p/cmdline"; } 2>/dev/null | grep -F -- "$dir/" >/dev/null && return 0
  done
  return 1
}

# Estado da instalação para o usuário, para o "setup --estado" (o assistente GTK):
#   pacote   instalado por RPM/DEB (o sistema cuida)   ok       a CLI e o menu apontam para esta versão
#   falta    nunca instalado, ou sem a CLI             antiga   instalado, mas de outra versão do código
app_estado() {
  local base bin atual
  if [ -f "$ROOT/.pacote-sistema" ]; then echo pacote; return; fi
  base=$(app_base); bin=$(app_bin)
  atual=$(readlink -- "$base/atual" 2>/dev/null) || { echo falta; return; }
  [ -x "$base/atual/portbench" ] || { echo falta; return; }
  # sem a CLI é pendência; um ~/.local/bin/portbench de outra origem não (o instalar não o troca, e o assistente
  # pediria para instalar toda vez)
  [ -e "$bin/portbench" ] || [ -L "$bin/portbench" ] || { echo falta; return; }
  case "$ROOT/" in
    "$base"/*) [ "$atual" = "$(basename "$ROOT")" ] && echo ok || echo antiga ;;
    *) [ "$atual" = "local-$(app_hash "$ROOT")" ] && echo ok || echo antiga ;;
  esac
}

instalar_app() {
  local base bin dest nome atual_ant d n=0
  if [ -f "$ROOT/.pacote-sistema" ]; then
    echo "portbench: instalado pelo pacote do sistema ($(cat "$ROOT/.pacote-sistema")); a CLI e os atalhos já vêm dele"
    return 0
  fi
  base=$(app_base); bin=$(app_bin)
  mkdir -p -- "$base" "$bin"
  case "$ROOT/" in
    "$base"/*)
      dest=$ROOT                                     # já é uma cópia instalada (ex.: a que a AppImage fez)
      ;;
    *)
      nome="local-$(app_hash "$ROOT")"               # a partir de um clone: uma pasta por versão do código
      dest="$base/$nome"
      if [ ! -x "$dest/portbench" ]; then
        pb_stage "Copiando o portbench para $dest"
        app_copiar "$ROOT" "$dest" || die "não consegui copiar o portbench para $dest"
      fi
      ;;
  esac
  atual_ant=$(readlink -- "$base/atual" 2>/dev/null || true)
  app_link "$(basename "$dest")" "$base/atual"

  # a CLI: só troca o que é dele (um link para dentro de portbench-app) ou um lugar vazio
  local cli="$bin/portbench"
  if [ -e "$cli" ] || [ -L "$cli" ]; then
    case "$(readlink -- "$cli" 2>/dev/null)" in
      "$base"/*) ;;
      *) echo "portbench: aviso: $cli já existe e não é do portbench; deixei como está" >&2; cli="" ;;
    esac
  fi
  [ -z "$cli" ] || app_link "$base/atual/portbench" "$cli"

  # atalhos do menu (e o ícone), apontando para atual
  if ! python3 -I "$base/atual/gui/desktop.py" registrar "$base/atual"; then
    echo "portbench: aviso: não consegui criar os atalhos do menu (falta o PyGObject?)" >&2
  fi

  # versões antigas: fica a atual e a anterior (uma interface aberta pode estar rodando dela); as outras saem se
  # nenhum processo as usar
  for d in "$base"/*/; do
    d=${d%/}
    [ -L "$d" ] && continue                          # o próprio link "atual" (o */ também casa com ele)
    case "$(basename "$d")" in "$(basename "$dest")"|"$atual_ant") continue ;; esac
    [ -x "$d/portbench" ] || continue
    app_em_uso "$d" && continue
    rm -rf -- "$d" && n=$((n + 1))
  done

  echo "portbench: instalado em $base/atual -> $(basename "$dest")"
  [ -z "$cli" ] || echo "portbench: CLI em $cli"
  [ "$n" = 0 ] || echo "portbench: $n versão(ões) antiga(s) removida(s)"
  case ":$PATH:" in
    *":$bin:"*) ;;
    *) echo "portbench: aviso: $bin não está no PATH deste terminal; abra outro terminal ou acrescente ao ~/.bashrc:" \
            "export PATH=\"\$HOME/.local/bin:\$PATH\"" >&2 ;;
  esac
}

desinstalar_app() {
  local base bin cli d
  base=$(app_base); bin=$(app_bin); cli="$bin/portbench"
  if [ -L "$cli" ]; then
    case "$(readlink -- "$cli")" in "$base"/*) rm -f -- "$cli"; echo "portbench: removida a CLI $cli" ;; esac
  fi
  python3 -I "$ROOT/gui/desktop.py" remover || echo "portbench: aviso: não consegui remover os atalhos do menu" >&2
  if [ -d "$base" ]; then
    for d in "$base"/*/; do
      d=${d%/}
      [ -L "$d" ] && continue                        # o link "atual" sai depois, com rm -f
      if app_em_uso "$d"; then
        echo "portbench: $d está em uso (feche a interface e as VMs); ficou" >&2
      else
        rm -rf -- "$d"
      fi
    done
    rm -f -- "$base/atual"
    rmdir -- "$base" 2>/dev/null || true
  fi
  echo "portbench: desinstalado. As VMs e os componentes (kernel, overlays) ficaram nas pastas das VMs;" \
       "veja-as com: portbench bibliotecas"
}

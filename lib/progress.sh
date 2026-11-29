#!/bin/bash
# lib/progress.sh — progresso para a interface (carregado pelo portbench e pelos scripts que ele chama).
# Com PORTBENCH_PROGRESS=<arquivo>, cada etapa vira uma linha nele, que a interface lê para a janela de progresso:
#   stage<TAB><texto>     etapa atual (a barra pulsa até chegar um pct)
#   pct<TAB><0-100>       quanto da etapa atual já foi
#   sudo                  o próximo comando pede a senha do sudo no terminal (a interface o mostra)
# Sem a variável (terminal), só imprime a etapa, como antes.

pb_stage() {
  echo "== $*"
  if [ -n "${PORTBENCH_PROGRESS:-}" ]; then printf 'stage\t%s\n' "$*" >> "$PORTBENCH_PROGRESS" 2>/dev/null || true; fi
}
pb_pct() {
  if [ -n "${PORTBENCH_PROGRESS:-}" ]; then printf 'pct\t%s\n' "$1" >> "$PORTBENCH_PROGRESS" 2>/dev/null || true; fi
}
pb_sudo() {
  if [ -n "${PORTBENCH_PROGRESS:-}" ] && ! sudo -n true 2>/dev/null; then
    printf 'sudo\n' >> "$PORTBENCH_PROGRESS" 2>/dev/null || true
  fi
}

# Filtro para a saída do ninja (Mesa) e afins: repassa tudo e transforma "[n/N]" em pct.
# uso: ninja -C build | pb_ninja
pb_ninja() {
  local line n t last=-1 p
  while IFS= read -r line; do
    printf '%s\n' "$line"
    if [[ $line =~ ^\[([0-9]+)/([0-9]+)\] ]]; then
      n=${BASH_REMATCH[1]}; t=${BASH_REMATCH[2]}
      p=$((n * 100 / t))
      if [ "$p" != "$last" ]; then pb_pct "$p"; last=$p; fi
    fi
  done
}

# Filtro por contagem de linhas, para builds sem total (make do kernel): o total é o do build anterior,
# guardado em <arquivo de contagem>; sem ele, o padrão dado (ou 0: só repassa, e a barra pulsa).
# uso: make ... | pb_lines <arquivo de contagem> [total padrão]
pb_lines() {
  local f=$1 line n=0 total last=-1 p
  total=$(cat "$f" 2>/dev/null || echo "${2:-0}")
  while IFS= read -r line; do
    printf '%s\n' "$line"
    n=$((n + 1))
    if [ "$total" -gt 0 ]; then
      p=$((n * 100 / total)); [ "$p" -gt 99 ] && p=99
      if [ "$p" != "$last" ]; then pb_pct "$p"; last=$p; fi
    fi
  done
  { echo "$n" > "$f"; } 2>/dev/null || true
}

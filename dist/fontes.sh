#!/bin/bash
# dist/fontes.sh — o código-fonte correspondente dos pacotes de uma release (docs/formato-pacotes.md, licenças).
# Roda depois do dist/empacotar.sh, na mesma <saída>: lê o manifest.json e grava, por componente,
# portbench-fontes-<nome>-<id>.tar, e acrescenta cada um ao manifesto ("sources") e ao SHA256SUMS.
#
# uso: dist/fontes.sh <comum> <saída> [--so kernel,overlay,knulli-mesa,...]
#
#   kernel    o tarball do Linux da versão usada (conferido pelo sha256sums.asc do kernel.org), o virt.config, os
#             patches e os scripts de kernel/: o bastante para refazer o Image-virt (GPL-2.0)
#   overlay   os pacotes-fonte do Debian de que saíram os arquivos (licencas/fontes-debian.tsv, gravado no build),
#   e extras  baixados do snapshot.debian.org na mesma data do build, e a receita (os scripts de overlay/). O que é
#             compilado aqui (Mesa: MIT; SDL: zlib) fica referenciado pela versão e pelo SHA-256 em fontes.sha256.
#   libmks    o tarball oficial da libmks (LGPL-2.1-or-later, conferido pelo SHA-256 de libmks/versao.conf) e a
#             receita (libmks/): o bastante para refazer a biblioteca
#
# Baixa bastante coisa (as fontes do LLVM sozinhas passam de 100 MB): rode só ao preparar uma release.
set -euo pipefail
ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
die() { echo "fontes: $*" >&2; exit 1; }
COMUM=${1:-}; OUT=${2:-}
[ -n "$COMUM" ] && [ -n "$OUT" ] || die "uso: dist/fontes.sh <comum> <saída> [--so a,b]"
shift 2; ONLY=""
while [ $# -gt 0 ]; do
  case "$1" in --so) ONLY=${2:?--so kernel,overlay,...}; shift ;; *) die "opção desconhecida: $1" ;; esac
  shift
done
COMUM=$(realpath "$COMUM"); OUT=$(realpath "$OUT")
[ -f "$OUT/manifest.json" ] || die "sem $OUT/manifest.json: rode antes o dist/empacotar.sh"
want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }
STAGE=$(mktemp -d "$OUT/.fontes.XXXXXX"); trap 'rm -rf "$STAGE"' EXIT
EPOCH=$(git -C "$ROOT" log -1 --format=%ct 2>/dev/null || echo 0)
. "$ROOT/overlay/imagens.conf"
DONE="$STAGE/feitos.tsv"; : > "$DONE"     # nome, id, arquivo

mktar() {   # <nome> <id> <raiz>: tar sem compressão (o conteúdo já vem comprimido), reprodutível
  local file="portbench-fontes-$1-$2.tar"
  tar --format=posix --owner=0 --group=0 --numeric-owner --sort=name --mtime="@$EPOCH" -C "$3" -cf "$STAGE/$file" .
  printf '%s\t%s\t%s\n' "$1" "$2" "$file" >> "$DONE"
  echo "fontes: $file ($(du -h "$STAGE/$file" | cut -f1))"
}

# pacotes-fonte do Debian (lista "pacote<TAB>versão") do snapshot da data do build, num container da mesma base
debian_sources() {   # <imagem> <snapshot> <lista> <destino>
  mkdir -p "$4"
  podman run --rm --platform linux/arm64 -v "$ROOT/overlay":/work:ro,Z -v "$3":/lista:ro,Z -v "$4":/out:Z \
    -e DEBIAN_SNAPSHOT="$2" "$1" bash -c '
      set -euo pipefail
      sh /work/apt-snapshot.sh >/dev/null
      sed -i "s/^Types: deb\$/Types: deb deb-src/" /etc/apt/sources.list.d/*.sources
      apt-get update -qq
      cd /out
      while IFS=$(printf "\t") read -r p v; do
        [ -n "$p" ] || continue
        apt-get source -qq -o APT::Sandbox::User=root --download-only "$p=$v" >/dev/null || { echo "ERRO: fonte de $p=$v não encontrada no snapshot"; exit 1; }
      done < /lista'
}

# ---- kernel ----
KID=$(python3 -I -c 'import json,sys; print(next((c["id"] for c in json.load(open(sys.argv[1]))["components"] if c["type"]=="kernel"), ""))' "$OUT/manifest.json")
if [ -n "$KID" ] && want kernel; then
  VER=$(sed -n 's/^VER=\${KERNEL_VERSION:-\(.*\)}$/\1/p' "$ROOT/kernel/build.sh")
  r="$STAGE/kernel"; mkdir -p "$r"
  curl -fsSL -o "$r/linux-$VER.tar.xz" "https://cdn.kernel.org/pub/linux/kernel/v${VER%%.*}.x/linux-$VER.tar.xz"
  want_sum=$(curl -fsSL "https://cdn.kernel.org/pub/linux/kernel/v${VER%%.*}.x/sha256sums.asc" | awk -v f="linux-$VER.tar.xz" '$2==f{print $1}')
  [ -n "$want_sum" ] && [ "$(sha256sum "$r/linux-$VER.tar.xz" | cut -d' ' -f1)" = "$want_sum" ] \
    || die "o SHA-256 de linux-$VER.tar.xz não confere com o sha256sums.asc do kernel.org"
  mkdir -p "$r/portbench"; cp -a "$ROOT/kernel/." "$ROOT/LICENSE" "$r/portbench/"
  cat > "$r/LEIA-ME.txt" <<EOF
Fontes do Image-virt do portbench (identidade $KID): Linux $VER de kernel.org (linux-$VER.tar.xz, conferido pelo
sha256sums.asc) com a configuração e os patches de portbench/ (virt.config, patches/). portbench/build.sh refaz o
kernel a partir deles. Licença: GPL-2.0 (COPYING dentro do tarball).
EOF
  mktar kernel "$KID" "$r"
fi

# ---- libmks do PC ----
LMID=$(python3 -I -c 'import json,sys; print(next((c["id"] for c in json.load(open(sys.argv[1]))["components"] if c["type"]=="libmks"), ""))' "$OUT/manifest.json")
if [ -n "$LMID" ] && want libmks; then
  . "$ROOT/libmks/versao.conf"
  r="$STAGE/libmks"; mkdir -p "$r/receita/overlay"
  curl -fsSL -o "$r/libmks-$LIBMKS_VERSION.tar.xz" "$LIBMKS_URL"
  [ "$(sha256sum "$r/libmks-$LIBMKS_VERSION.tar.xz" | cut -d' ' -f1)" = "$LIBMKS_SHA256" ] \
    || die "o SHA-256 de libmks-$LIBMKS_VERSION.tar.xz não confere com libmks/versao.conf"
  cp -a "$ROOT/libmks" "$ROOT/LICENSE" "$r/receita/"
  cp "$ROOT/overlay/apt-snapshot.sh" "$r/receita/overlay/"
  [ ! -d "$COMUM/libmks/licencas" ] || cp -a "$COMUM/libmks/licencas" "$r/"
  cat > "$r/LEIA-ME.txt" <<LEIAME
Fontes da libmks do portbench (identidade $LMID): libmks $LIBMKS_VERSION do GNOME (libmks-$LIBMKS_VERSION.tar.xz, o
tarball oficial, sem modificações, conferido pelo SHA-256 de receita/libmks/versao.conf). Licença: LGPL-2.1-or-later
(COPYING dentro do tarball e em licencas/). receita/libmks/build.sh refaz a biblioteca num container Debian 13 (a
imagem e o snapshot do apt estão fixados em versao.conf). A receita é do portbench (GPL-2.0-only, receita/LICENSE).
LEIAME
  mktar libmks "$LMID" "$r"
  rm -rf "$r"
fi

# ---- overlay comum e extras ----
python3 -I -c '
import json, sys
for c in json.load(open(sys.argv[1]))["components"]:
    if c["type"] in ("overlay", "extra"):
        print(c["type"], c["name"], c["id"], ",".join(c.get("profiles", [])))' "$OUT/manifest.json" |
while read -r type name id profs; do
  want "$name" || continue
  if [ "$type" = overlay ]; then
    dirs=("$COMUM/overlay/licencas" "$COMUM/overlay/opt/portbench-mesa/licencas"); img=$DEBIAN_TRIXIE
  else
    dirs=("$COMUM/overlay/$name/licencas")
    base=$(OVERLAY_EXTRA=""; . "$ROOT/profiles/${profs%%,*}/profile.conf"; IFS=: read -r _ _ _ _ b _ <<<"$OVERLAY_EXTRA"; echo "${b:-trixie}")
    v="DEBIAN_${base^^}"; img=${!v}
  fi
  r="$STAGE/$name"; mkdir -p "$r/licencas" "$r/receita"
  : > "$STAGE/lista-$name"; snap=""
  [ -s "${dirs[0]}/arquivos.tsv" ] || die "$name sem licencas/arquivos.tsv em $COMUM (build de antes do registro de licenças: recompile)"
  for d in "${dirs[@]}"; do
    [ -d "$d" ] || continue
    mkdir -p "$r/licencas/$(basename "$(dirname "$d")")"
    cp -a "$d/." "$r/licencas/$(basename "$(dirname "$d")")/"
    cat "$d/fontes-debian.tsv" >> "$STAGE/lista-$name"
    [ -f "$d/snapshot-debian.txt" ] && snap=$(cat "$d/snapshot-debian.txt")
  done
  LC_ALL=C sort -u -o "$STAGE/lista-$name" "$STAGE/lista-$name"
  # lista vazia é normal: um extra pode ser só o Mesa compilado aqui (AmberELEC, Arch R, ROCKNIX)
  deb="nada: este componente não leva nenhum arquivo do Debian"
  if [ -s "$STAGE/lista-$name" ]; then
    deb="os pacotes-fonte do Debian de que saíram os arquivos (snapshot.debian.org, ${snap:-$DEBIAN_SNAPSHOT})"
    echo "fontes: $name: $(wc -l < "$STAGE/lista-$name") pacotes-fonte do Debian (snapshot ${snap:-$DEBIAN_SNAPSHOT})"
    debian_sources "$img" "${snap:-$DEBIAN_SNAPSHOT}" "$STAGE/lista-$name" "$r/debian"
  else
    echo "fontes: $name: sem arquivos do Debian, só o que é compilado aqui"
  fi
  cp -a "$ROOT/overlay/." "$ROOT/LICENSE" "$r/receita/"
  cat > "$r/LEIA-ME.txt" <<EOF
Fontes do componente $name do portbench (identidade $id).
  debian/    $deb
  licencas/  de onde veio cada arquivo (arquivos.tsv) e as licenças (copyright do Debian, Mesa, SDL)
  receita/   os scripts de overlay/ que montam o componente (portbench, GPL-2.0-only, LICENSE); o Mesa e o SDL compilados aqui são baixados pela
             versão e conferidos pelo SHA-256 de receita/fontes.sha256
$([ "$type" != overlay ] || cat <<'GLIBC'

O studio-pad é ligado estaticamente com a glibc (LGPL-2.1). Para refazê-lo com outra glibc, compile-a (fontes em
debian/) e ligue receita/src/studio-pad.c com ela: gcc -O2 -static -o studio-pad studio-pad.c
GLIBC
)
EOF
  mktar "$name" "$id" "$r"
  rm -rf "$r"
done

[ -s "$DONE" ] || die "nada a fazer (confira o --so)"
# manifesto ("sources" em cada componente) e SHA256SUMS
python3 -I - "$OUT" "$STAGE" "$DONE" <<'PY'
import hashlib, json, os, sys
out, stage, done = sys.argv[1:4]
man = json.load(open(os.path.join(out, "manifest.json")))
sums = os.path.join(out, "SHA256SUMS")
lines = [l for l in open(sums).read().splitlines() if l.strip()] if os.path.exists(sums) else []
for row in open(done):
    name, cid, fname = row.rstrip("\n").split("\t")
    p = os.path.join(stage, fname)
    hh = hashlib.sha256()
    with open(p, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            hh.update(b)
    h = hh.hexdigest()
    for c in man["components"]:
        if c["name"] == name and c["id"] == cid:
            c["sources"] = {"file": fname, "size": os.path.getsize(p), "sha256": h}
    lines = [l for l in lines if not l.endswith("  " + fname)] + [f"{h}  {fname}"]
    os.replace(p, os.path.join(out, fname))
json.dump(man, open(os.path.join(out, "manifest.json"), "w"), indent=2, ensure_ascii=False)
open(sums, "w").write("\n".join(lines) + "\n")
print("fontes: manifest.json e SHA256SUMS atualizados")
PY
echo "fontes: pronto em $OUT"

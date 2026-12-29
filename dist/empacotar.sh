#!/bin/bash
# dist/empacotar.sh — gera os pacotes da distribuição (kernel, overlay comum, extras e a libmks do PC) e o
# manifest.json, no formato
# de docs/formato-pacotes.md, a partir de uma pasta comum/ já compilada (portbench kernel / overlay).
#
# uso: dist/empacotar.sh <comum> <saída> [--tag v0.1.0] [--so kernel,overlay,extra-knulli-mesa,...] [--teste]
#   <comum>   a pasta comum/ de uma pasta das VMs (ex.: ~/.local/share/portbench/comum)
#   <saída>   onde gravar os .tar.zst, o manifest.json e o SHA256SUMS (criada se não existir)
#   --tag     a tag da release (padrão: "dev")
#   --so      só estes componentes (padrão: todos os que existirem em <comum>): kernel, overlay, extra-<destino>,
#             libmks
#   --teste   aceita componente sem identidade gravada ou com identidade diferente da do checkout: grava a do
#             checkout e marca "test_build": true no manifesto. Só para experimentar o fluxo; uma release de
#             verdade sai de um build novo, que grava a identidade (overlay/build.sh, kernel/build.sh).
#
# Cada pacote leva só os arquivos do seu componente, copiados para uma área isolada; links que apontem para fora
# do pacote (absolutos ou com ..) são recusados. A chave SSH (comum/ssh), o comum.tar e os dados das VMs nunca
# entram: só os caminhos listados abaixo são copiados.
set -euo pipefail

ROOT=$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)
die() { echo "empacotar: $*" >&2; exit 1; }

COMUM=${1:-}; OUT=${2:-}
[ -n "$COMUM" ] && [ -n "$OUT" ] || die "uso: dist/empacotar.sh <comum> <saída> [--tag T] [--so a,b] [--teste]"
shift 2
TAG=dev; ONLY=""; TEST=0
while [ $# -gt 0 ]; do
  case "$1" in
    --tag) TAG=${2:?--tag v0.1.0}; shift ;;
    --so) ONLY=${2:?--so kernel,overlay,...}; shift ;;
    --teste) TEST=1 ;;
    *) die "opção desconhecida: $1" ;;
  esac
  shift
done
COMUM=$(realpath "$COMUM"); [ -d "$COMUM" ] || die "não existe: $COMUM"
command -v zstd >/dev/null || die "falta o zstd (sudo dnf install zstd)"
mkdir -p "$OUT"; OUT=$(realpath "$OUT")
case "$OUT/" in "$COMUM/"*) die "a saída não pode ficar dentro de $COMUM" ;; esac

STAGE=$(mktemp -d "$OUT/.empacotando.XXXXXX")
trap 'rm -rf "$STAGE"' EXIT
PKG="$STAGE/pacotes"; mkdir -p "$PKG"   # os pacotes só vão para <saída> se tudo der certo
LIST="$STAGE/componentes.tsv"      # tipo, nome, id, arquivo, tamanho extraído, extra (json), teste
: > "$LIST"

# data fixa nos arquivos do tar: o mesmo conteúdo dá o mesmo pacote (a do último commit)
EPOCH=$(git -C "$ROOT" log -1 --format=%ct 2>/dev/null || echo 0)
COMMIT=$(git -C "$ROOT" rev-parse HEAD 2>/dev/null || echo desconhecido)
git -C "$ROOT" diff --quiet HEAD 2>/dev/null || COMMIT="$COMMIT-modificado"

want() { [ -z "$ONLY" ] || [[ ",$ONLY," == *",$1,"* ]]; }

# confere a identidade gravada contra a do checkout; devolve a que vai no pacote
check_id() {   # <nome> <arquivo .id> <id do checkout>
  local got=""
  [ -f "$2" ] && got=$(tr -d '[:space:]' < "$2")
  if [ "$got" = "$3" ]; then echo "$3"; return 0; fi
  if [ "$TEST" = 1 ]; then
    echo "empacotar: AVISO: $1 ${got:+com identidade $got}${got:-sem identidade gravada}; usando a do checkout ($3) por causa do --teste" >&2
    echo "$3"; return 0
  fi
  if [ -z "$got" ]; then
    die "$1 não tem identidade gravada ($2): foi compilado antes do registro. Recompile, ou use --teste para experimentar"
  fi
  die "$1 tem identidade $got, mas o checkout pede $3: o build é de antes de mudanças no repositório. Recompile, ou use --teste"
}

# recusa links para fora da área do pacote (absolutos ou que sobem com ..)
check_links() {   # <raiz do pacote>
  local bad
  bad=$(cd "$1" && find . -type l \( -lname '/*' -o -lname '*..*' \) -printf '%p -> %l\n')
  [ -z "$bad" ] || die "links para fora do pacote (não podem ir na distribuição):"$'\n'"$bad"
}

# empacota a área <raiz> (já com os arquivos do componente e o .id anunciado) como portbench-<nome>-<id>.tar.zst
pack() {   # <tipo> <nome> <id> <json extra> <teste 0|1> <raiz> <caminho>...
  local type=$1 name=$2 id=$3 extra=$4 test=$5 root=$6; shift 6
  local file="portbench-$name-$id.tar.zst"
  check_links "$root"
  tar --format=posix --pax-option=exthdr.name=%d/PaxHeaders/%f,delete=atime,delete=ctime \
      --owner=0 --group=0 --numeric-owner --sort=name --mtime="@$EPOCH" \
      -C "$root" -cf - "$@" | zstd -19 -T0 -q -f -o "$PKG/$file"
  printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$type" "$name" "$id" "$file" "$(du -sb "$root" | cut -f1)" "$extra" "$test" >> "$LIST"
  rm -rf "$root"
  echo "empacotar: $file ($(du -h "$PKG/$file" | cut -f1))"
}

# glibc mínima pela base do container do build (o studio-pad é estático e não conta)
glibc_of() { case "${1:-trixie}" in bookworm) echo 2.36 ;; trixie) echo 2.41 ;; *) echo "" ;; esac; }
# 1 quando o --teste vai anunciar uma identidade que não é a gravada
is_test() {
  local got=""; [ -f "$1" ] && got=$(tr -d '[:space:]' < "$1")
  [ "$TEST" = 1 ] && [ "$got" != "$2" ] && echo 1 || echo 0
}

# ---- kernel ----
if want kernel && [ -f "$COMUM/Image-virt" ]; then
  KID=$("$ROOT/kernel/id.sh")
  KVER=$(sed -n 's/^VER=\${KERNEL_VERSION:-\(.*\)}$/\1/p' "$ROOT/kernel/build.sh")
  t=$(is_test "$COMUM/Image-virt.id" "$KID")
  id=$(check_id kernel "$COMUM/Image-virt.id" "$KID")
  root="$STAGE/kernel"; mkdir -p "$root"
  cp -a "$COMUM/Image-virt" "$root/"; echo "$id" > "$root/Image-virt.id"
  cat > "$root/Image-virt.licenca.txt" <<EOF
Image-virt: kernel Linux $KVER (kernel.org), licença GPL-2.0, com a configuração e os patches do portbench
(kernel/virt.config, kernel/patches/). O código-fonte correspondente está em portbench-fontes-kernel-$id.tar, na
mesma release (dist/fontes.sh). O texto da licença vem a seguir.

EOF
  cat "$ROOT/LICENSE" >> "$root/Image-virt.licenca.txt"
  pack kernel kernel "$id" "{\"kernel_version\": \"$KVER\"}" "$t" "$root" Image-virt Image-virt.id Image-virt.licenca.txt
fi

# ---- overlay comum: opt/ e usr/ (os extras moram ao lado e não entram) ----
if want overlay && [ -d "$COMUM/overlay/usr" ]; then
  OID=$("$ROOT/overlay/id.sh")
  t=$(is_test "$COMUM/overlay/.id" "$OID")
  id=$(check_id "overlay comum" "$COMUM/overlay/.id" "$OID")
  root="$STAGE/overlay"; mkdir -p "$root/overlay"
  for d in opt usr; do [ -d "$COMUM/overlay/$d" ] && cp -a "$COMUM/overlay/$d" "$root/overlay/"; done
  # de onde veio cada arquivo e as licenças (overlay/licencas.sh); um build de antes disso não tem
  if [ -d "$COMUM/overlay/licencas" ]; then cp -a "$COMUM/overlay/licencas" "$root/overlay/"
  elif [ "$TEST" = 1 ]; then echo "empacotar: AVISO: overlay comum sem licencas/ (build antigo); aceito pelo --teste" >&2
  else die "o overlay comum não tem licencas/ (build de antes do registro de licenças): recompile, ou use --teste"; fi
  echo "$id" > "$root/overlay/.id"
  pack overlay overlay "$id" "{\"requires\": {\"glibc_min\": \"$(glibc_of trixie)\"}}" "$t" "$root" overlay
fi

# ---- extras dos perfis (OVERLAY_EXTRA) ----
for c in "$ROOT"/profiles/*/profile.conf; do
  prof=$(basename "$(dirname "$c")")
  X=$(OVERLAY_EXTRA=""; . "$c"; echo "${OVERLAY_EXTRA:-}")
  [ -n "$X" ] || continue
  IFS=: read -r dest _ver _prefix _plat base _rest <<<"$X"
  want "extra-$dest" || continue
  [ -d "$COMUM/overlay/$dest" ] || { echo "empacotar: sem $dest em $COMUM/overlay (portbench overlay $prof); pulando"; continue; }
  EID=$("$ROOT/overlay/id.sh" "$prof")
  t=$(is_test "$COMUM/overlay/$dest/.id" "$EID")
  id=$(check_id "extra $dest" "$COMUM/overlay/$dest/.id" "$EID")
  root="$STAGE/extra-$dest"; mkdir -p "$root/overlay"
  cp -a "$COMUM/overlay/$dest" "$root/overlay/"
  echo "$id" > "$root/overlay/$dest/.id"
  if [ ! -d "$root/overlay/$dest/licencas" ]; then
    [ "$TEST" = 1 ] || die "o extra $dest não tem licencas/ (build de antes do registro de licenças): recompile, ou use --teste"
    echo "empacotar: AVISO: extra $dest sem licencas/ (build antigo); aceito pelo --teste" >&2
  fi
  pack extra "extra-$dest" "$id" "{\"profiles\": [\"$prof\"], \"requires\": {\"glibc_min\": \"$(glibc_of "$base")\"}}" \
    "$t" "$root" "overlay/$dest"
done

# ---- libmks do PC (portbench libmks): a tela embutida da interface fora do Fedora; binário x86-64 do host ----
if want libmks && [ -d "$COMUM/libmks/lib" ]; then
  LID=$("$ROOT/libmks/id.sh")
  t=$(is_test "$COMUM/libmks/.id" "$LID")
  id=$(check_id libmks "$COMUM/libmks/.id" "$LID")
  root="$STAGE/libmks"; mkdir -p "$root"
  cp -a "$COMUM/libmks" "$root/"
  echo "$id" > "$root/libmks/.id"
  [ -f "$root/libmks/licencas/COPYING" ] || die "a libmks não tem licencas/COPYING: recompile (portbench libmks)"
  GTKMIN=$(. "$ROOT/libmks/versao.conf"; echo "$LIBMKS_GTK_MIN")
  pack libmks libmks "$id" "{\"arch\": \"x86_64\", \"requires\": {\"gtk_min\": \"$GTKMIN\"}}" "$t" "$root" libmks
fi

[ -s "$LIST" ] || die "nada para empacotar em $COMUM (kernel e overlay compilados?)"

# ---- manifesto e SHA256SUMS ----
python3 -I - "$LIST" "$PKG" "$TAG" "$COMMIT" <<'PY'
import hashlib, json, os, sys
lst, out, tag, commit = sys.argv[1:5]
comps = []
for line in open(lst):
    typ, name, cid, fname, unpacked, extra, test = line.rstrip("\n").split("\t")
    path = os.path.join(out, fname)
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for b in iter(lambda: f.read(1 << 20), b""):
            h.update(b)
    if typ == "extra" and name.startswith("extra-"):
        name = name[len("extra-"):]
    c = {"type": typ, "name": name, "id": cid, "file": fname, "size": os.path.getsize(path),
         "unpacked_size": int(unpacked), "sha256": h.hexdigest()}
    c.update(json.loads(extra))
    # o mesmo extra pode servir a mais de um perfil: junta os perfis numa entrada só
    same = next((x for x in comps if x["type"] == typ and x["name"] == name and x["id"] == cid), None)
    if same:
        same["profiles"] = sorted(set(same.get("profiles", []) + c.get("profiles", [])))
        continue
    if test == "1":
        c["test_build"] = True
    comps.append(c)
man = {"format": 1, "tag": tag, "commit": commit, "guest_arch": "aarch64", "components": comps}
with open(os.path.join(out, "manifest.json"), "w") as f:
    json.dump(man, f, indent=2, ensure_ascii=False)
    f.write("\n")
with open(os.path.join(out, "SHA256SUMS"), "w") as f:
    for c in comps:
        f.write(f"{c['sha256']}  {c['file']}\n")
print(f"empacotar: manifest.json com {len(comps)} componentes ({sum(c['size'] for c in comps) / 1048576:.1f} MB)")
PY

# ---- conferência: cada pacote só tem caminhos do seu componente ----
python3 -I - "$PKG" <<'PY'
import json, os, subprocess, sys
out = sys.argv[1]
man = json.load(open(os.path.join(out, "manifest.json")))
for c in man["components"]:
    names = subprocess.run(["tar", "--zstd", "-tf", os.path.join(out, c["file"])], check=True,
                           capture_output=True, text=True).stdout.split()
    if c["type"] == "kernel":
        ok = lambda n: n in ("Image-virt", "Image-virt.id", "Image-virt.licenca.txt")
    elif c["type"] == "libmks":
        ok = lambda n: n.rstrip("/") == "libmks" or n.startswith("libmks/")
    elif c["type"] == "overlay":
        ok = lambda n: n == "overlay/.id" or n.split("/")[:2] in (["overlay", "opt"], ["overlay", "usr"], ["overlay", "licencas"]) or n.rstrip("/") == "overlay"
    else:
        ok = lambda n, d=c["name"]: n.rstrip("/") == "overlay" or n.startswith(f"overlay/{d}/") or n.rstrip("/") == f"overlay/{d}"
    bad = [n for n in names if n.startswith("/") or ".." in n.split("/") or not ok(n)]
    if bad:
        sys.exit(f"empacotar: {c['file']} tem caminhos de fora do componente: {bad[:5]}")
print("empacotar: conferido: cada pacote tem só o seu componente")
PY
# tudo conferido: os pacotes, o manifest.json e o SHA256SUMS vão para a saída
mv -f "$PKG"/* "$OUT/"
echo "empacotar: pronto em $OUT"

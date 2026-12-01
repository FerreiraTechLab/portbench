#!/bin/sh
# guest/battery.sh — bateria virtual da VM, sobre o driver test_power do kernel.
# O sistema vê test_battery/test_usb em /sys/class/power_supply como uma bateria real.
#
# Estado (sobrevive a reinícios, como uma bateria de verdade): <pasta do portbench>/battery.state
#   carga em milésimos de %, ex.: 80000 = 80%
# Configuração (o portbench battery grava aqui pelo SSH): <pasta do portbench>/battery.conf
# (a pasta é a deste script: /opt/studio, ou /storage/.portbench/studio no AmberELEC)
#   DRAIN=0.5      % por minuto descarregando
#   CHARGE=2       % por minuto no carregador
#   CHARGER=0      1 = carregador ligado
#   CUTOFF=1       1 = desliga a VM na hora ao chegar a 0% (bateria morta)
#   CURVE="..."    tensões em mV de 100% a 0%, em passos iguais
# Pedido pontual: /run/portbench/battery.set com a nova carga em % (é consumido)
#
# battery.sh --once: uma volta só, sem gastar carga: põe no test_power a carga e a tensão do estado salvo e sai.
# Para o init da VM rodar antes dos serviços do CFW: quem lê a bateria cedo (o batteryplus do KNULLI) não vê os
# valores padrão do test_power (3300 = "4%").

P=/sys/module/test_power/parameters
S=$(cd "$(dirname "$0")" && pwd)
STATE=$S/battery.state
CONF=$S/battery.conf
SET=/run/portbench/battery.set
TICK=5
ONCE=0; [ "${1:-}" = --once ] && ONCE=1

[ -d "$P" ] || { echo "[studio] bateria: kernel sem test_power" >/dev/ttyAMA0; exit 0; }
mkdir -p /run/portbench

# milésimos de % por tick, a partir de "% por minuto" com até uma casa decimal
per_tick() {
	whole=${1%%.*}; frac=0
	case "$1" in *.*) frac=${1#*.}; frac=${frac%"${frac#?}"} ;; esac
	echo $(( (${whole:-0} * 10 + ${frac:-0}) * 100 * TICK / 60 ))
}

# tensão em mV para uma carga em milésimos de %, interpolando a curva
voltage_mv() {
	c=$1
	set -- $CURVE
	n=$#; [ "$n" -ge 2 ] || { echo 3700; return; }
	pos=$(( (100000 - c) * (n - 1) ))
	i=$(( pos / 100000 )); r=$(( pos % 100000 ))
	shift "$i"; a=$1; b=${2:-$1}
	echo $(( a + (b - a) * r / 100000 ))
}

cap=$(cat "$STATE" 2>/dev/null)
case "$cap" in '' | *[!0-9]*) cap=80000 ;; esac
last_status=""

while :; do
	DRAIN=0.5 CHARGE=2 CHARGER=0 CUTOFF=1 CURVE="4200 3300"
	[ -f "$CONF" ] && . "$CONF"

	if [ -f "$SET" ]; then
		v=$(cat "$SET"); rm -f "$SET"
		case "$v" in '' | *[!0-9]*) ;; *) [ "$v" -le 100 ] && cap=$(( v * 1000 )) ;; esac
	fi

	if [ "$CHARGER" = 1 ]; then
		[ "$ONCE" = 1 ] || cap=$(( cap + $(per_tick "$CHARGE") )); [ "$cap" -gt 100000 ] && cap=100000
		status=charging; [ "$cap" -ge 100000 ] && status=full
	else
		[ "$ONCE" = 1 ] || cap=$(( cap - $(per_tick "$DRAIN") )); [ "$cap" -lt 0 ] && cap=0
		status=discharging
	fi

	on=off; [ "$CHARGER" = 1 ] && on=on
	echo "$on" >"$P/usb_online"
	echo off >"$P/ac_online"
	echo "$status" >"$P/battery_status"
	echo $(( (cap + 500) / 1000 )) >"$P/battery_capacity"
	echo $(( $(voltage_mv "$cap") * 1000 )) >"$P/battery_voltage"   # voltage_now em µV, como no aparelho
	echo "$cap" >"$STATE"
	[ "$ONCE" = 1 ] && exit 0

	if [ "$status" != "$last_status" ]; then
		echo "[studio] bateria: $(( cap / 1000 ))% $status" >/dev/ttyAMA0
		last_status=$status
	fi

	if [ "$cap" -le 0 ] && [ "$CHARGER" != 1 ] && [ "$CUTOFF" = 1 ]; then
		echo "[studio] bateria: 0% — desligando como um aparelho sem carga" >/dev/ttyAMA0
		echo 5000 >"$STATE"   # volta com 5% para não desligar de novo no próximo boot
		sync
		poweroff -f
	fi
	sleep "$TICK"
done

#!/bin/ash
# lib/knulli-init.sh — /init do initramfs do KNULLI na VM (o provision o põe no lugar do init do ramdisk dele,
# junto com o busybox do próprio ramdisk). Faz o mesmo que o init do aparelho, sem o que só existe nele:
#   * o squashfs do kernel da VM é embutido (o do aparelho carrega o squashfs.ko do kernel 4.9);
#   * não abre um shell no console antes de montar (no aparelho ele sai sozinho; no console serial, espera);
#   * a partição de boot vem de portbench.boot= (a VM vê /dev/vda3, não /dev/mmcblk0p3).
# E a raiz ganha a camada do portbench (/.portbench/root da SHARE: Mesa, SDL, libdrm e o /etc/init.d/S30portbench)
# entre o overlay em RAM e o squashfs. Fica tudo no lugar antes do /sbin/init: o rcS do KNULLI roda o S30 e o
# S31emulationstation em segundo plano, um logo atrás do outro, e uma montagem feita no S30 chegaria tarde.
# A SHARE fica montada (rw) também em /overlay/portbench-share; o S11share a monta de novo em /userdata.
PATH=/bin:/sbin:/usr/bin:/usr/sbin

do_root() {
    mkdir -p /boot_root /new_root /overlay_root /sys /proc || return 1
    mount -t proc  -o nodev,noexec,nosuid proc  /proc || return 1
    mount -t sysfs -o nodev,noexec,nosuid sysfs /sys  || return 1
    mount -t devtmpfs none /dev 2>/dev/null

    boot=/dev/vda3; share=/dev/vda4
    read -r cmdline < /proc/cmdline
    for param in ${cmdline}; do
        case ${param} in
            portbench.boot=*)  boot=${param#portbench.boot=} ;;
            portbench.share=*) share=${param#portbench.share=} ;;
        esac
    done

    n=0
    while ! mount -o ro "${boot}" /boot_root 2>/dev/null; do
        n=$((n + 1))
        [ "$n" -gt 30 ] && { echo "portbench: não consegui montar ${boot}"; return 1; }
        echo "portbench: esperando ${boot}"
        sleep 1
    done

    # atualização do sistema (knulli.update), como no aparelho
    if test -e /boot_root/boot/knulli.update; then
        mount -o remount,rw /boot_root || return 1
        mv /boot_root/boot/knulli.update /boot_root/boot/knulli || return 1
        if test -e /boot_root/boot/overlay; then
            mv /boot_root/boot/overlay /boot_root/boot/overlay.old || return 1
        fi
        mount -o remount,ro /boot_root || return 1
    fi

    # overlay em RAM, preenchido com o guardado (boot/overlay), como no aparelho
    mount -t tmpfs -o size=256M tmpfs /overlay_root || return 1
    mkdir /overlay_root/base /overlay_root/overlay /overlay_root/work /overlay_root/saved || return 1
    if test -f /boot_root/boot/overlay; then
        if mount -o ro /boot_root/boot/overlay /overlay_root/saved; then
            cp -pr /overlay_root/saved/* /overlay_root/overlay || return 1
            umount /overlay_root/saved || return 1
        fi
    fi

    mount /boot_root/boot/knulli /overlay_root/base || return 1

    # camada do portbench (se o provision já a pôs na SHARE; sem ela, o KNULLI sobe como no aparelho)
    lower=/overlay_root/base
    mkdir -p /overlay_root/portbench-share
    if mount -t ext4 -o rw,noatime "${share}" /overlay_root/portbench-share 2>/dev/null; then
        # bateria virtual já com a carga salva: o rcS do KNULLI roda os serviços em paralelo, e o batteryplus
        # (S21) leria os valores padrão do test_power antes do battery.sh do launch.sh (S30), mostraria ~4% e
        # guardaria isso (profiles/knulli/provision.sh)
        b=/overlay_root/portbench-share/.portbench/studio/battery.sh
        [ -f "$b" ] && sh "$b" --once >/dev/null 2>&1
        if [ -d /overlay_root/portbench-share/.portbench/root ]; then
            lower=/overlay_root/portbench-share/.portbench/root:/overlay_root/base
        else
            echo "portbench: sem a camada do portbench em ${share} (rode portbench provision)"
        fi
    else
        echo "portbench: não consegui montar ${share}; seguindo sem a camada do portbench"
    fi

    mount -t overlay overlay -o rw,lowerdir=${lower},upperdir=/overlay_root/overlay,workdir=/overlay_root/work /new_root || return 1

    mount --move /boot_root    /new_root/boot    || return 1
    mount --move /overlay_root /new_root/overlay || return 1
    mount --move /sys          /new_root/sys     || return 1
    mount --move /proc         /new_root/proc    || return 1
    mount --move /dev          /new_root/dev     || return 1

    exec switch_root /new_root /sbin/init || return 1
}

if ! do_root; then
    echo "portbench: o init do KNULLI falhou; shell de emergência"
    /bin/ash
fi

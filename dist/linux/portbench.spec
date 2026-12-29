Name: portbench
Version: %{portbench_version}
Release: 1%{?dist}
Summary: Bancada de testes do PortMaster em VMs ARM64
License: GPL-2.0-only
URL: https://github.com/FerreiraTechLab/portbench-releases
BuildArch: noarch
Requires: %{portbench_requires}

# Estes scripts entram nas identidades dos componentes ou rodam dentro do CFW.
%global __brp_mangle_shebangs %{nil}
%global __brp_python_bytecompile %{nil}
%global source_date_epoch_from_changelog 0

%description
Interface GTK4 e CLI para criar e operar VMs com os firmwares de portáteis
suportados pelo portbench. Kernel e overlays são obtidos pelo assistente.

%install
mkdir -p "%{buildroot}"
cp -a "%{portbench_payload}/." "%{buildroot}/"

%files
%license /usr/lib/portbench/LICENSE
%dir /usr/lib/portbench
/usr/lib/portbench/.pacote-sistema
/usr/lib/portbench/README.md
/usr/lib/portbench/AGENTS.md
/usr/lib/portbench/portbench
/usr/lib/portbench/docs
/usr/lib/portbench/examples
/usr/lib/portbench/guest
/usr/lib/portbench/gui
/usr/lib/portbench/image
/usr/lib/portbench/kernel
/usr/lib/portbench/lib
/usr/lib/portbench/overlay
/usr/lib/portbench/libmks
/usr/lib/portbench/profiles
/usr/bin/portbench
/usr/share/applications/games.portbench.Bancada.desktop
/usr/share/applications/games.portbench.Setup.desktop
/usr/share/pixmaps/games.portbench.png

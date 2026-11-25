# Perfil ArkOS (planejado)

Perfil de **calibração**: o aparelho existe (R36H, RK3326), então dá para comparar a VM com o
hardware real e confirmar que o método é confiável antes de confiar nos perfis sem aparelho.

Diferenças esperadas em relação ao muOS:

* base Ubuntu, glibc ~2.30, OpenSSL 1.1.1
* init é systemd, não BusyBox: o ponto de corte da interface e o shell no serial mudam
* CPU Cortex-A35 (RK3326)

Para criar: copiar `profiles/muos/` e reescrever `profile.conf` e `provision.sh` a partir da
inspeção da imagem (mesma técnica de `docs/muos.md`).

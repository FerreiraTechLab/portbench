# Perfil ArkOS (planejado)

O R36H do autor roda dArkOS, então a calibração com aparelho real passou para o perfil `darkos`
(ver `docs/darkos.md`). Este perfil continua planejado para o ArkOS original.

Diferenças esperadas em relação ao muOS:

* base Ubuntu, glibc ~2.30, OpenSSL 1.1.1
* init é systemd, não BusyBox: o ponto de corte da interface e o shell no serial mudam
* CPU Cortex-A35 (RK3326)

Para criar: copiar `profiles/muos/` e reescrever `profile.conf` e `provision.sh` a partir da
inspeção da imagem (mesma técnica de `docs/muos.md`).

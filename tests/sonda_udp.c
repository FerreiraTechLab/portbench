// Sonda de UDP para fora (T08.5): uma consulta DNS a 1.1.1.1:53, direto, sem o DNS da LAN.
// Linux ARM64 sem libc, como o examples/rede/dupla.c, para o mesmo binário rodar nos seis CFWs.
// Sai 0 se a resposta chegou em 3 s e 1 se não chegou.
typedef unsigned int u32;
struct endereco { unsigned short familia, porta; u32 ip; char zeros[8]; };
static struct endereco dns = {2, 0x3500, 0x01010101, {0}};  // 1.1.1.1:53
static const char consulta[] = "\x12\x34\x01\x00\x00\x01\x00\x00\x00\x00\x00\x00"
                               "\x07" "example" "\x03" "org" "\x00\x00\x01\x00\x01";
static long chamada(long n, long a, long b, long c, long d, long e, long f) {
    register long x8 asm("x8") = n, x0 asm("x0") = a, x1 asm("x1") = b,
                  x2 asm("x2") = c, x3 asm("x3") = d, x4 asm("x4") = e, x5 asm("x5") = f;
    asm volatile("svc 0" : "+r"(x0) : "r"(x8),"r"(x1),"r"(x2),"r"(x3),"r"(x4),"r"(x5) : "memory","cc");
    return x0;
}
#define dizer(s) chamada(64,1,(long)(s),sizeof(s)-1,0,0,0)
static int executar(void) {
    long prazo[2] = {3, 0};
    unsigned char resposta[512];
    long udp = chamada(198,2,2,0,0,0,0);
    if (udp < 0) return 2;
    chamada(208,udp,1,20,(long)prazo,sizeof(prazo),0);  // SO_RCVTIMEO
    if (chamada(206,udp,(long)consulta,sizeof(consulta)-1,0,(long)&dns,16) != sizeof(consulta)-1) return 3;
    if (chamada(207,udp,(long)resposta,sizeof(resposta),0,0,0) < 12
            || resposta[0] != 0x12 || resposta[1] != 0x34) {
        dizer("UDP sem resposta\n");
        return 1;
    }
    dizer("UDP ok\n");
    return 0;
}
void inicio(long *pilha) {
    (void)pilha;
    chamada(93,executar(),0,0,0,0,0);
}
asm(".global _start\n_start: mov x0, sp\nb inicio");

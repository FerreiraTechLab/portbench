// Linux ARM64 sem libc, para usar o mesmo binário nos seis CFWs.
// O cliente descobre por broadcast e usa o endereço da resposta para TCP.
typedef unsigned int u32;
struct endereco { unsigned short familia, porta; u32 ip; char zeros[8]; };
static struct endereco par = {2, 0x357e, 0, {0}}; // porta 32309
static long chamada(long n, long a, long b, long c, long d, long e, long f) {
    register long x8 asm("x8") = n, x0 asm("x0") = a, x1 asm("x1") = b,
                  x2 asm("x2") = c, x3 asm("x3") = d, x4 asm("x4") = e, x5 asm("x5") = f;
    asm volatile("svc 0" : "+r"(x0) : "r"(x8),"r"(x1),"r"(x2),"r"(x3),"r"(x4),"r"(x5) : "memory","cc");
    return x0;
}
#define sys(n,a,b,c) chamada(n,a,(long)(b),c,0,0,0)
#define dizer(s) sys(64,1,s,sizeof(s)-1)
static int executar(int servidor) {
    int sim = 1, tamanho = sizeof(par);
    long udp = sys(198,2,2,0), tcp = sys(198,2,1,0);
    u32 msg = 0x374250;
    if (udp < 0 || tcp < 0) return 1;
    if (servidor) {
        chamada(208,tcp,1,2,(long)&sim,4,0); // SO_REUSEADDR
        if (sys(200,udp,&par,16) || sys(200,tcp,&par,16) || sys(201,tcp,1,0)) return 2;
        dizer("Aguardando descoberta UDP\n");
    } else {
        par.ip = ~0u;
        if (chamada(208,udp,1,6,(long)&sim,4,0)) return 3; // SO_BROADCAST
        if (chamada(206,udp,(long)&msg,4,0,(long)&par,16) != 4) return 4;
    }
    if (chamada(207,udp,(long)&msg,4,0,(long)&par,(long)&tamanho) != 4) return 5;
    if (servidor) {
        if (msg != 0x374250) return 6;
        msg++;
        if (chamada(206,udp,(long)&msg,4,0,(long)&par,16) != 4) return 7;
        tcp = sys(202,tcp,0,0);
        if (tcp < 0 || sys(63,tcp,&msg,4) != 4 || msg != 0x374252) return 8;
        msg++;
        if (sys(64,tcp,&msg,4) != 4) return 9;
    } else {
        if (msg != 0x374251 || sys(203,tcp,&par,16)) return 10;
        msg++;
        if (sys(64,tcp,&msg,4) != 4 || sys(63,tcp,&msg,4) != 4 || msg != 0x374253) return 11;
    }
    dizer("Descoberta UDP e troca TCP confirmadas\n");
    return 0;
}
// Eco da sonda de reassociação. Só devolve pedidos, nunca confirmações.
static int eco(void) {
    long fd = sys(198,2,2,0);
    unsigned char dados[10];
    if (fd < 0 || sys(200,fd,&par,16)) return 12;
    for (;;) {
        int tamanho = sizeof(par);
        long n = chamada(207,fd,(long)dados,sizeof(dados),0,(long)&par,(long)&tamanho);
        if (n < 0) return 13;
        if (n == 9 && dados[4] == '?')
            chamada(206,fd,(long)dados,n,0,(long)&par,16);
    }
}
void inicio(long *pilha) {
    if (pilha[0] == 2 && *(char *)pilha[2] == 'e') sys(93,eco(),0,0);
    int rc = executar(pilha[0] == 2 && *(char *)pilha[2] == 's');
    sys(93,rc,0,0);
}
asm(".global _start\n_start: mov x0, sp\nb inicio");

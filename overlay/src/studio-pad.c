// SPDX-License-Identifier: GPL-2.0-only
/*
 * studio-pad — gamepad virtual para a VM do kmp-studio.
 *
 * Lê o teclado do QEMU (virtio-keyboard) e publica, via uinput, um gamepad com
 * a MESMA identidade (nome, bus, vendor, product, version) e o MESMO número de
 * botões, eixos e hats descritos na linha do gamecontrollerdb do aparelho.
 * Assim o SDL do guest aplica o mapeamento original do muOS sem alteração.
 *
 * O SDL numera botões pela ordem crescente dos códigos evdev e eixos pela ordem
 * crescente dos códigos ABS (pulando os hats). Por isso o botão bN é publicado
 * como BTN_JOYSTICK+N e o eixo aN como o N-ésimo código ABS da tabela abaixo.
 *
 * uso: studio-pad "<linha do gamecontrollerdb>" keymap.conf [/dev/input/eventN]
 *      STUDIO_PAD_NOGRAB=1 deixa o teclado visível também para os programas.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <dirent.h>
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>
#include <sys/ioctl.h>
#include <unistd.h>

#define AXMAX 32767
#define MAXBTN 32 /* BTN_JOYSTICK (0x120) .. 0x13f: contíguos e crescentes */
#define MAXHAT 4

enum { T_BTN = 1, T_HAT, T_AXIS };

struct target {
	char name[40];
	int type, idx, hatbit, half, invert;
};

struct bind {
	int key, t, dir;
};

static const int axis_codes[] = {ABS_X,  ABS_Y,	       ABS_Z,	   ABS_RX,    ABS_RY, ABS_RZ,
				 ABS_THROTTLE, ABS_RUDDER, ABS_WHEEL, ABS_GAS, ABS_BRAKE};
#define NAXCODES ((int)(sizeof axis_codes / sizeof axis_codes[0]))

static const struct {
	const char *n;
	int c;
} keys[] = {
	{"A", KEY_A},	  {"B", KEY_B},		{"C", KEY_C},	      {"D", KEY_D},	     {"E", KEY_E},
	{"F", KEY_F},	  {"G", KEY_G},		{"H", KEY_H},	      {"I", KEY_I},	     {"J", KEY_J},
	{"K", KEY_K},	  {"L", KEY_L},		{"M", KEY_M},	      {"N", KEY_N},	     {"O", KEY_O},
	{"P", KEY_P},	  {"Q", KEY_Q},		{"R", KEY_R},	      {"S", KEY_S},	     {"T", KEY_T},
	{"U", KEY_U},	  {"V", KEY_V},		{"W", KEY_W},	      {"X", KEY_X},	     {"Y", KEY_Y},
	{"Z", KEY_Z},	  {"0", KEY_0},		{"1", KEY_1},	      {"2", KEY_2},	     {"3", KEY_3},
	{"4", KEY_4},	  {"5", KEY_5},		{"6", KEY_6},	      {"7", KEY_7},	     {"8", KEY_8},
	{"9", KEY_9},	  {"UP", KEY_UP},	{"DOWN", KEY_DOWN},   {"LEFT", KEY_LEFT},   {"RIGHT", KEY_RIGHT},
	{"ENTER", KEY_ENTER}, {"ESC", KEY_ESC}, {"SPACE", KEY_SPACE}, {"TAB", KEY_TAB},
	{"BACKSPACE", KEY_BACKSPACE}, {"LSHIFT", KEY_LEFTSHIFT}, {"RSHIFT", KEY_RIGHTSHIFT},
	{"LCTRL", KEY_LEFTCTRL}, {"RCTRL", KEY_RIGHTCTRL}, {"LALT", KEY_LEFTALT}, {"RALT", KEY_RIGHTALT},
	{NULL, 0}};

static struct target tg[64];
static int ntg, nbtn, naxis, nhat;
static struct bind binds[128];
static int nbind;
static int hatstate[MAXHAT][4];    /* cima, direita, baixo, esquerda */
static int axdir[NAXCODES][2];	   /* teclas segurando o eixo: [0]=negativo [1]=positivo */
static int ufd = -1, kfd = -1;

static void emit(int type, int code, int val)
{
	struct input_event e;
	memset(&e, 0, sizeof e);
	e.type = type;
	e.code = code;
	e.value = val;
	if (write(ufd, &e, sizeof e) < 0)
		perror("studio-pad: write uinput");
}

static void cleanup(int sig)
{
	(void)sig;
	if (kfd >= 0)
		ioctl(kfd, EVIOCGRAB, 0);
	if (ufd >= 0)
		ioctl(ufd, UI_DEV_DESTROY);
	_exit(0);
}

static int hexbyte(const char *s)
{
	unsigned v = 0;
	sscanf(s, "%2x", &v);
	return (int)v;
}

static void rtrim(char *s)
{
	size_t n = strlen(s);
	while (n && isspace((unsigned char)s[n - 1]))
		s[--n] = 0;
}

static int parse_mapping(char *line, char *guid, size_t gl, char *name, size_t nl)
{
	char *save = NULL, *tok;
	rtrim(line);
	if (!(tok = strtok_r(line, ",", &save)))
		return -1;
	snprintf(guid, gl, "%s", tok);
	if (!(tok = strtok_r(NULL, ",", &save)))
		return -1;
	snprintf(name, nl, "%s", tok);

	while ((tok = strtok_r(NULL, ",", &save)) && ntg < (int)(sizeof tg / sizeof tg[0])) {
		char *colon = strchr(tok, ':'), *v;
		struct target t;
		int half = 0;
		if (!colon)
			continue;
		*colon = 0;
		v = colon + 1;
		if (!strcmp(tok, "platform"))
			continue;
		memset(&t, 0, sizeof t);
		/* meia-faixa no nome (ex.: ROCKNIX: "+lefty:+a1,-lefty:-a1"): guarda "lefty" e o lado */
		int name_half = 0;
		if (*tok == '+' || *tok == '-') {
			name_half = *tok == '+' ? 1 : -1;
			tok++;
		}
		snprintf(t.name, sizeof t.name, "%s", tok);
		if (*v == '+') {
			half = 1;
			v++;
		} else if (*v == '-') {
			half = -1;
			v++;
		}
		if (*v == 'b') {
			t.type = T_BTN;
			t.idx = atoi(v + 1);
			if (t.idx >= MAXBTN)
				continue;
			if (t.idx + 1 > nbtn)
				nbtn = t.idx + 1;
		} else if (*v == 'h') {
			int h, m;
			if (sscanf(v + 1, "%d.%d", &h, &m) != 2 || h >= MAXHAT)
				continue;
			t.type = T_HAT;
			t.idx = h;
			t.hatbit = m;
			if (h + 1 > nhat)
				nhat = h + 1;
		} else if (*v == 'a') {
			t.type = T_AXIS;
			t.idx = atoi(v + 1);
			if (t.idx >= NAXCODES)
				continue;
			t.half = half ? half : name_half;
			t.invert = strchr(v, '~') != NULL;
			if (t.idx + 1 > naxis)
				naxis = t.idx + 1;
		} else {
			continue;
		}
		tg[ntg++] = t;
	}
	return 0;
}

/* dir: lado pedido no keymap (+1/-1, 0 = botão ou eixo inteiro). Entre meias-faixas do mesmo
   nome, fica a do lado pedido. */
static int find_target(const char *n, int dir)
{
	int any = -1;
	for (int i = 0; i < ntg; i++) {
		if (strcmp(tg[i].name, n))
			continue;
		if (tg[i].type != T_AXIS || !tg[i].half || !dir || tg[i].half == dir)
			return i;
		if (any < 0)
			any = i;
	}
	return any;
}

static int key_code(const char *n)
{
	for (int i = 0; keys[i].n; i++)
		if (!strcasecmp(keys[i].n, n))
			return keys[i].c;
	return -1;
}

static void load_keymap(const char *path)
{
	FILE *f = fopen(path, "r");
	char line[256];
	if (!f) {
		perror(path);
		exit(1);
	}
	while (fgets(line, sizeof line, f) && nbind < (int)(sizeof binds / sizeof binds[0])) {
		char kn[32], tn[48];
		int dir = 0, k, t;
		size_t L;
		if (sscanf(line, "%31s %47s", kn, tn) != 2 || kn[0] == '#')
			continue;
		L = strlen(tn);
		if (tn[L - 1] == '+') {
			dir = 1;
			tn[L - 1] = 0;
		} else if (tn[L - 1] == '-') {
			dir = -1;
			tn[L - 1] = 0;
		}
		if ((k = key_code(kn)) < 0) {
			fprintf(stderr, "studio-pad: tecla desconhecida '%s'\n", kn);
			continue;
		}
		if ((t = find_target(tn, dir)) < 0) {
			fprintf(stderr, "studio-pad: '%s' não existe no mapeamento do aparelho (ignorado)\n", tn);
			continue;
		}
		binds[nbind].key = k;
		binds[nbind].t = t;
		binds[nbind].dir = dir;
		nbind++;
	}
	fclose(f);
}

static int is_trigger(const struct target *t)
{
	return strstr(t->name, "trigger") != NULL;
}

static void apply(const struct bind *b, int pressed)
{
	const struct target *t = &tg[b->t];

	if (t->type == T_BTN) {
		emit(EV_KEY, BTN_JOYSTICK + t->idx, pressed);
	} else if (t->type == T_HAT) {
		int bi = t->hatbit == 1 ? 0 : t->hatbit == 2 ? 1 : t->hatbit == 4 ? 2 : t->hatbit == 8 ? 3 : -1;
		int *s = hatstate[t->idx];
		if (bi < 0)
			return;
		s[bi] = pressed;
		emit(EV_ABS, ABS_HAT0X + 2 * t->idx, s[1] - s[3]);
		emit(EV_ABS, ABS_HAT0Y + 2 * t->idx, s[2] - s[0]);
	} else if (t->type == T_AXIS) {
		int v;
		if (t->half) {
			v = pressed ? t->half * AXMAX : 0;
		} else if (is_trigger(t) && b->dir == 0) {
			v = pressed ? AXMAX : -AXMAX;
		} else {
			int *d = axdir[t->idx];
			d[b->dir < 0 ? 0 : 1] = pressed;
			v = (d[1] - d[0]) * AXMAX;
		}
		if (t->invert)
			v = -v;
		emit(EV_ABS, axis_codes[t->idx], v);
	}
	emit(EV_SYN, SYN_REPORT, 0);
}

static int open_keyboard(const char *forced, char *path, size_t pl)
{
	for (int tries = 0; tries < 60; tries++) {
		if (forced) {
			snprintf(path, pl, "%s", forced);
			int fd = open(path, O_RDONLY);
			if (fd >= 0)
				return fd;
		} else {
			DIR *d = opendir("/dev/input");
			struct dirent *e;
			while (d && (e = readdir(d))) {
				char nm[256] = "";
				int fd;
				if (strncmp(e->d_name, "event", 5))
					continue;
				snprintf(path, pl, "/dev/input/%s", e->d_name);
				if ((fd = open(path, O_RDONLY)) < 0)
					continue;
				ioctl(fd, EVIOCGNAME(sizeof nm), nm);
				if (strcasestr(nm, "keyboard")) {
					closedir(d);
					return fd;
				}
				close(fd);
			}
			if (d)
				closedir(d);
		}
		sleep(1);
	}
	return -1;
}

int main(int argc, char **argv)
{
	char guid[64] = "", name[UINPUT_MAX_NAME_SIZE] = "", kpath[300];
	struct uinput_setup us;
	struct input_event ev;

	if (argc < 3) {
		fprintf(stderr, "uso: %s \"<linha do gamecontrollerdb>\" keymap.conf [/dev/input/eventN]\n", argv[0]);
		return 2;
	}
	if (parse_mapping(argv[1], guid, sizeof guid, name, sizeof name) < 0 || strlen(guid) != 32) {
		fprintf(stderr, "studio-pad: linha de mapeamento inválida\n");
		return 1;
	}
	load_keymap(argv[2]);

	if (getenv("STUDIO_PAD_DRYRUN")) { /* só mostra o que entendeu, sem criar nada */
		printf("nome=%s botões=%d eixos=%d hats=%d teclas=%d\n", name, nbtn, naxis, nhat, nbind);
		for (int i = 0; i < ntg; i++)
			printf("  %-14s tipo=%d idx=%d hatbit=%d half=%d inv=%d\n", tg[i].name, tg[i].type, tg[i].idx,
			       tg[i].hatbit, tg[i].half, tg[i].invert);
		return 0;
	}

	if ((ufd = open("/dev/uinput", O_WRONLY | O_NONBLOCK)) < 0) {
		perror("/dev/uinput");
		return 1;
	}
	ioctl(ufd, UI_SET_EVBIT, EV_SYN);
	ioctl(ufd, UI_SET_EVBIT, EV_KEY);
	for (int i = 0; i < nbtn; i++)
		ioctl(ufd, UI_SET_KEYBIT, BTN_JOYSTICK + i);
	if (naxis || nhat)
		ioctl(ufd, UI_SET_EVBIT, EV_ABS);
	for (int i = 0; i < naxis; i++) {
		struct uinput_abs_setup a;
		memset(&a, 0, sizeof a);
		a.code = axis_codes[i];
		a.absinfo.minimum = -AXMAX;
		a.absinfo.maximum = AXMAX;
		ioctl(ufd, UI_SET_ABSBIT, a.code);
		ioctl(ufd, UI_ABS_SETUP, &a);
	}
	for (int h = 0; h < nhat; h++) {
		for (int c = ABS_HAT0X + 2 * h; c <= ABS_HAT0Y + 2 * h; c++) {
			struct uinput_abs_setup a;
			memset(&a, 0, sizeof a);
			a.code = c;
			a.absinfo.minimum = -1;
			a.absinfo.maximum = 1;
			ioctl(ufd, UI_SET_ABSBIT, c);
			ioctl(ufd, UI_ABS_SETUP, &a);
		}
	}

	memset(&us, 0, sizeof us);
	us.id.bustype = hexbyte(guid + 0) | hexbyte(guid + 2) << 8;
	us.id.vendor = hexbyte(guid + 8) | hexbyte(guid + 10) << 8;
	us.id.product = hexbyte(guid + 16) | hexbyte(guid + 18) << 8;
	us.id.version = hexbyte(guid + 24) | hexbyte(guid + 26) << 8;
	snprintf(us.name, sizeof us.name, "%s", name);
	if (ioctl(ufd, UI_DEV_SETUP, &us) < 0 || ioctl(ufd, UI_DEV_CREATE) < 0) {
		perror("studio-pad: criar dispositivo uinput");
		return 1;
	}
	signal(SIGTERM, cleanup);
	signal(SIGINT, cleanup);

	/* gatilhos analógicos em repouso ficam no mínimo, não no meio */
	for (int i = 0; i < ntg; i++)
		if (tg[i].type == T_AXIS && !tg[i].half && is_trigger(&tg[i]))
			emit(EV_ABS, axis_codes[tg[i].idx], tg[i].invert ? AXMAX : -AXMAX);
	emit(EV_SYN, SYN_REPORT, 0);

	if ((kfd = open_keyboard(argc > 3 ? argv[3] : NULL, kpath, sizeof kpath)) < 0) {
		fprintf(stderr, "studio-pad: teclado do QEMU não encontrado\n");
		cleanup(0);
	}
	if (!getenv("STUDIO_PAD_NOGRAB"))
		ioctl(kfd, EVIOCGRAB, 1);

	fprintf(stderr,
		"studio-pad: '%s' bus=%04x vendor=%04x product=%04x version=%04x | "
		"botões=%d eixos=%d hats=%d | teclado=%s | %d teclas ligadas\n",
		us.name, us.id.bustype, us.id.vendor, us.id.product, us.id.version, nbtn, naxis, nhat, kpath,
		nbind);

	while (read(kfd, &ev, sizeof ev) == (ssize_t)sizeof ev) {
		if (ev.type != EV_KEY || ev.value == 2)
			continue;
		for (int i = 0; i < nbind; i++)
			if (binds[i].key == ev.code)
				apply(&binds[i], ev.value ? 1 : 0);
	}
	perror("studio-pad: leitura do teclado");
	cleanup(0);
	return 0;
}

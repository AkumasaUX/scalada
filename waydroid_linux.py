#!/usr/bin/env python3
"""Peças do painel para Linux com Waydroid.

- Waydroid: saber se está ligado, achar o IP do adb, conectar o adb e abrir a janela.
- Teclas globais: lê o teclado direto em /dev/input (funciona no Wayland e no X11, com qualquer
  janela em foco). Precisa que o usuário esteja no grupo "input" (o instalador faz isso).

Só usa a biblioteca padrão do Python.
"""

import glob
import os
import re
import select
import shutil
import socket
import struct
import subprocess
import threading
import time

PORTA_ADB = 5555
# A tela do Android fica em 1080×2400 (as gravações são toques em pixels dessa tela).
TELA = (1080, 2400)
DENSIDADE = 420
# Janela do Waydroid em pé, com a mesma proporção da tela (cabe numa tela de 1080 de altura).
JANELA = (432, 960)


# ---------------------------------------------------------------- Waydroid

def instalado():
    return bool(shutil.which("waydroid"))


def status():
    """Saída do "waydroid status" como dicionário: {"Session": "RUNNING", "IP address": "192.168...", ...}."""
    try:
        r = subprocess.run(["waydroid", "status"], capture_output=True, text=True, timeout=15,
                           encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return {}
    dados = {}
    for linha in r.stdout.splitlines():
        chave, sep, valor = linha.partition(":")
        if sep:
            dados[chave.strip()] = valor.strip()
    return dados


def ligado(st=None):
    st = status() if st is None else st
    return st.get("Session", "").upper() == "RUNNING"


def serial(st=None):
    """"IP:5555" do adb do Waydroid, ou None se a sessão não estiver ligada."""
    st = status() if st is None else st
    ip = st.get("IP address", "")
    if ligado(st) and re.fullmatch(r"\d+\.\d+\.\d+\.\d+", ip):
        return f"{ip}:{PORTA_ADB}"
    return None


def conectar(adb, alvo):
    """adb connect; devolve True se conectou (o adb responde 0 mesmo quando falha)."""
    try:
        r = subprocess.run([adb, "connect", alvo], capture_output=True, text=True, timeout=15,
                           encoding="utf-8", errors="replace")
    except (OSError, subprocess.TimeoutExpired):
        return False
    saida = (r.stdout + r.stderr).lower()
    return "connected to" in saida and "failed" not in saida and "unable" not in saida


# Sessão X11 (padrão do Linux Mint Cinnamon): o Waydroid só desenha em Wayland, então roda dentro de um
# Weston numa janela comum do X11, já no tamanho do celular em pé.
SOCKET_WESTON = "wayland-painel"


def sessao_x11():
    return not os.environ.get("WAYLAND_DISPLAY")


def _caminho_socket():
    pasta = os.environ.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}"
    return os.path.join(pasta, SOCKET_WESTON)


def weston_vivo():
    s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    try:
        s.settimeout(1)
        s.connect(_caminho_socket())
        return True
    except OSError:
        return False  # não existe, ou sobrou de um Weston que caiu
    finally:
        s.close()


def _abrir_weston():
    if not shutil.which("weston"):
        raise OSError("falta o Weston para abrir o Waydroid numa sessão X11. Rode o instalador de novo")
    base = ["weston", f"--socket={SOCKET_WESTON}", f"--width={JANELA[0]}", f"--height={JANELA[1]}"]
    # kiosk-shell: o Android ocupa a janela inteira, sem barra do Weston. Versões velhas não têm: tenta sem.
    for cmd in (base + ["--shell=kiosk-shell.so"], base):
        proc = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL, start_new_session=True)
        fim = time.monotonic() + 15
        while time.monotonic() < fim:
            if weston_vivo():
                return
            if proc.poll() is not None:
                break  # fechou logo: tenta o próximo jeito
            time.sleep(0.3)
    raise OSError("o Weston não abriu")


def ambiente():
    """Variáveis para rodar comandos do Waydroid (na sessão X11, apontando para o Weston do painel)."""
    env = dict(os.environ)
    if sessao_x11():
        env["WAYLAND_DISPLAY"] = SOCKET_WESTON
        env["XDG_SESSION_TYPE"] = "wayland"
    return env


def abrir_janela():
    """Abre a janela do Waydroid (liga a sessão se precisar). Continua aberta se o painel fechar."""
    if sessao_x11() and not weston_vivo():
        if ligado():  # sessão presa num Weston que foi fechado: desliga para religar no novo
            subprocess.run(["waydroid", "session", "stop"], capture_output=True, timeout=60)
        _abrir_weston()
    return subprocess.Popen(["waydroid", "show-full-ui"], env=ambiente(), stdin=subprocess.DEVNULL,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)


def ajustar_props():
    """Clique do mouse = toque (jogos e TikTok) e, no Wayland de verdade, janela em pé. Vale na próxima vez
    que o Waydroid ligar. Devolve True se conseguiu."""
    props = [("persist.waydroid.fake_touch", "*")]
    if not sessao_x11():  # no X11 o tamanho é o da janela do Weston
        props += [("persist.waydroid.width", str(JANELA[0])), ("persist.waydroid.height", str(JANELA[1]))]
    ok = True
    for chave, valor in props:
        try:
            r = subprocess.run(["waydroid", "prop", "set", chave, valor], env=ambiente(), capture_output=True,
                               timeout=30)
            ok = ok and r.returncode == 0
        except (OSError, subprocess.TimeoutExpired):
            ok = False
    return ok


# ---------------------------------------------------------------- teclas globais (/dev/input)

# Códigos das teclas no Linux (linux/input-event-codes.h)
_F = {f"F{n}": c for n, c in zip(range(1, 13), (59, 60, 61, 62, 63, 64, 65, 66, 67, 68, 87, 88))}
_KP = {"0": 82, "1": 79, "2": 80, "3": 81, "4": 75, "5": 76, "6": 77, "7": 71, "8": 72, "9": 73,
       "Multiply": 55, "Add": 78, "Subtract": 74, "Decimal": 83, "Divide": 98, "Enter": 96,
       # com o Num Lock desligado o Tk dá outros nomes para as mesmas teclas
       "Insert": 82, "End": 79, "Down": 80, "Next": 81, "Left": 75, "Begin": 76, "Right": 77,
       "Home": 71, "Up": 72, "Prior": 73, "Delete": 83}
_SOZINHAS = {"Insert": 110, "Home": 102, "End": 107, "Prior": 104, "Next": 109, "Pause": 119,
             "Scroll_Lock": 70, "Delete": 111, "Return": 28, "space": 57, "BackSpace": 14, "Tab": 15,
             "Escape": 1, "Up": 103, "Down": 108, "Left": 105, "Right": 106}
_LETRAS = dict(zip("qwertyuiop", range(16, 26)))
_LETRAS.update(zip("asdfghjkl", range(30, 39)))
_LETRAS.update(zip("zxcvbnm", range(44, 51)))
_DIGITOS = {str(n): 1 + n for n in range(1, 10)}
_DIGITOS["0"] = 11

# Modificadores (mesmos bits do painel: Alt 1, Ctrl 2, Shift 4)
_MODS = {29: 2, 97: 2, 56: 1, 100: 1, 42: 4, 54: 4}


def codigo_tecla(atalho):
    """Código Linux da tecla de um atalho do painel (feito no Linux ou no Windows), ou None."""
    vk = int(atalho.get("vk") or 0)
    if vk:  # atalho criado no Windows: o código virtual (VK) é o mais confiável
        if 0x70 <= vk <= 0x7B:
            return _F.get(f"F{vk - 0x6F}")
        if 0x60 <= vk <= 0x69:
            return _KP[str(vk - 0x60)]
        extras = {0x6A: "Multiply", 0x6B: "Add", 0x6D: "Subtract", 0x6E: "Decimal", 0x6F: "Divide"}
        if vk in extras:
            return _KP[extras[vk]]
        if 0x30 <= vk <= 0x39:
            return _DIGITOS[chr(vk)]
        if 0x41 <= vk <= 0x5A:
            return _LETRAS[chr(vk).lower()]
        vks = {0x2D: "Insert", 0x24: "Home", 0x23: "End", 0x21: "Prior", 0x22: "Next", 0x13: "Pause",
               0x91: "Scroll_Lock"}
        if vk in vks:
            return _SOZINHAS[vks[vk]]
    ks = str(atalho.get("keysym") or "")
    if ks in _F:
        return _F[ks]
    if ks.startswith("KP_") and ks[3:] in _KP:
        return _KP[ks[3:]]
    if ks in _SOZINHAS:
        return _SOZINHAS[ks]
    k = ks.lower()
    return _LETRAS.get(k) or _DIGITOS.get(k)


_EVENTO = struct.Struct("llHHi")  # struct input_event (timeval, type, code, value)
EV_KEY = 1


def _e_teclado(caminho):
    """Só os aparelhos que têm teclas de letra (pula mouse, botão de energia, etc.)."""
    nome = os.path.basename(caminho)
    try:
        with open(f"/sys/class/input/{nome}/device/capabilities/key") as f:
            partes = f.read().split()
    except OSError:
        return True  # sem como saber: escuta mesmo assim
    bits = 0
    for p in partes:
        bits = (bits << 64) | int(p, 16)
    return bool(bits >> 30 & 1) and bool(bits >> 59 & 1)  # tecla A e F1


def teclados():
    return sorted(c for c in glob.glob("/dev/input/event*") if _e_teclado(c))


def pode_ler_teclado():
    return any(os.access(c, os.R_OK) for c in teclados())


class AtalhosLinux:
    """Mesma ideia do AtalhosGlobais do Windows: ao apertar uma tecla registrada, manda ("atalho", chave)
    para a janela. Escuta o teclado sem tirar a tecla do jogo (o Android ignora F1–F12)."""

    def __init__(self, ui, lista):
        """lista: [(chave, mod, atalho, nome)]."""
        self.ui = ui
        self.falhas = []
        self.mapa = {}
        for chave, mod, atalho, nome in lista:
            codigo = codigo_tecla(atalho)
            if codigo is None:
                self.falhas.append(nome)
            else:
                self.mapa.setdefault((codigo, mod), chave)
        if not teclados():
            raise OSError("não achei o teclado em /dev/input")
        if not pode_ler_teclado():
            raise PermissionError("sem permissão para ler o teclado. Rode o instalador de novo e "
                                  "depois saia e entre na sua conta (grupo input)")
        self._parar = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)
        self.thread.start()

    def _loop(self):
        abertos = {}  # fd -> caminho
        apertados = set()
        proxima_busca = 0.0
        try:
            while not self._parar.is_set():
                if time.monotonic() >= proxima_busca:  # teclado novo (USB, Bluetooth)
                    proxima_busca = time.monotonic() + 5
                    ja = set(abertos.values())
                    for c in teclados():
                        if c not in ja:
                            try:
                                abertos[os.open(c, os.O_RDONLY | os.O_NONBLOCK)] = c
                            except OSError:
                                pass
                if not abertos:
                    self._parar.wait(1)
                    continue
                prontos, _, _ = select.select(list(abertos), [], [], 0.5)
                for fd in prontos:
                    try:
                        dados = os.read(fd, _EVENTO.size * 64)
                    except BlockingIOError:
                        continue
                    except OSError:  # teclado desconectado
                        os.close(fd)
                        abertos.pop(fd, None)
                        continue
                    for i in range(0, len(dados) - _EVENTO.size + 1, _EVENTO.size):
                        _, _, tipo, codigo, valor = _EVENTO.unpack_from(dados, i)
                        if tipo != EV_KEY:
                            continue
                        if valor == 0:
                            apertados.discard(codigo)
                        elif valor == 1:  # 2 = repetição: ignora
                            apertados.add(codigo)
                            if codigo in _MODS:
                                continue
                            mod = 0
                            for m in apertados:
                                mod |= _MODS.get(m, 0)
                            chave = self.mapa.get((codigo, mod))
                            if chave is not None:
                                self.ui.put(("atalho", chave))
        finally:
            for fd in abertos:
                try:
                    os.close(fd)
                except OSError:
                    pass

    def parar(self):
        self._parar.set()
        self.thread.join(1)


# ---------------------------------------------------------------- área de transferência

def copiar_wayland(texto):
    """Põe o texto também na área de transferência do Wayland em que o Waydroid está (o do sistema ou o
    Weston do painel, na sessão X11), porque é dela que o Waydroid lê."""
    if not shutil.which("wl-copy") or (sessao_x11() and not weston_vivo()):
        return False
    try:
        subprocess.run(["wl-copy"], input=texto.encode("utf-8"), timeout=5, check=True, env=ambiente(),
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except (OSError, subprocess.SubprocessError):
        return False


# ---------------------------------------------------------------- acoplar no X11 (Linux Mint Cinnamon)

class AcopladorX11:
    """Igual ao Acoplador do Windows (mesmos métodos), mas pelo X11: acha a janela do Waydroid (o Weston
    que o painel abre) ou do emulador do Android Studio e diz onde ela está. No Wayland não dá: lá uma
    janela não pode saber onde está a outra."""

    TITULOS = ("Weston Compositor", "Waydroid", "Android Emulator")
    VAO = 6

    def __init__(self):
        import ctypes
        import ctypes.util
        c = self.c = ctypes
        nome = ctypes.util.find_library("X11")
        if not nome:
            raise OSError("libX11 não encontrada")
        X = self.X = ctypes.CDLL(nome)
        ul, vp = c.c_ulong, c.c_void_p
        X.XOpenDisplay.restype, X.XOpenDisplay.argtypes = vp, [c.c_char_p]
        X.XDefaultRootWindow.restype, X.XDefaultRootWindow.argtypes = ul, [vp]
        X.XInternAtom.restype, X.XInternAtom.argtypes = ul, [vp, c.c_char_p, c.c_int]
        X.XGetWindowProperty.argtypes = [vp, ul, ul, c.c_long, c.c_long, c.c_int, ul, c.POINTER(ul),
                                         c.POINTER(c.c_int), c.POINTER(ul), c.POINTER(ul), c.POINTER(vp)]
        X.XFree.argtypes = [vp]
        X.XGetGeometry.argtypes = [vp, ul, c.POINTER(ul), c.POINTER(c.c_int), c.POINTER(c.c_int),
                                   c.POINTER(c.c_uint), c.POINTER(c.c_uint), c.POINTER(c.c_uint),
                                   c.POINTER(c.c_uint)]
        X.XTranslateCoordinates.argtypes = [vp, ul, ul, c.c_int, c.c_int, c.POINTER(c.c_int),
                                            c.POINTER(c.c_int), c.POINTER(ul)]
        X.XSync.argtypes = [vp, c.c_int]
        X.XSetErrorHandler.restype, X.XSetErrorHandler.argtypes = vp, [vp]
        # Janela que some no meio da consulta dá BadWindow; o padrão do Xlib fecha o programa.
        # Este tratador ignora, e só vale durante as nossas consultas (o do Tk volta depois).
        self._tipo_erro = c.CFUNCTYPE(c.c_int, vp, vp)
        self._ignorar = self._tipo_erro(lambda d, e: 0)
        self.d = X.XOpenDisplay(None)
        if not self.d:
            raise OSError("não consegui abrir o X11 (DISPLAY)")
        self.raiz = X.XDefaultRootWindow(self.d)
        self._atomos = {}
        self.hwnd = None

    # --- Xlib

    def _protegido(self, func, *args):
        anterior = self.X.XSetErrorHandler(self.c.cast(self._ignorar, self.c.c_void_p))
        try:
            return func(*args)
        finally:
            self.X.XSync(self.d, 0)
            self.X.XSetErrorHandler(anterior)

    def _atomo(self, nome):
        if nome not in self._atomos:
            self._atomos[nome] = self.X.XInternAtom(self.d, nome.encode(), 0)
        return self._atomos[nome]

    def _prop(self, w, nome):
        """Lista de números (formato 32) ou bytes (formato 8) da propriedade, ou None."""
        c = self.c
        tipo, fmt, n, resto, dados = c.c_ulong(), c.c_int(), c.c_ulong(), c.c_ulong(), c.c_void_p()
        if self.X.XGetWindowProperty(self.d, w, self._atomo(nome), 0, 4096, 0, 0, c.byref(tipo), c.byref(fmt),
                                     c.byref(n), c.byref(resto), c.byref(dados)) != 0 or not dados.value:
            return None
        try:
            if fmt.value == 32:  # o Xlib entrega como long do C
                arr = c.cast(dados, c.POINTER(c.c_long))
                return [arr[i] for i in range(n.value)]
            if fmt.value == 8:
                return c.string_at(dados, n.value)
            return None
        finally:
            self.X.XFree(dados)

    def _clientes(self):
        return [w & 0xFFFFFFFF for w in (self._prop(self.raiz, "_NET_CLIENT_LIST") or [])]

    def _titulo(self, w):
        t = self._prop(w, "_NET_WM_NAME") or self._prop(w, "WM_NAME") or b""
        classe = self._prop(w, "WM_CLASS") or b""
        return (t if isinstance(t, bytes) else b"").decode("utf-8", "replace"), \
            (classe if isinstance(classe, bytes) else b"").decode("utf-8", "replace").lower()

    def _retangulo(self, w):
        """(esq, topo, dir, baixo) na tela, já com a moldura (barra de título) do gerenciador de janelas."""
        c = self.c
        raiz, x, y = c.c_ulong(), c.c_int(), c.c_int()
        larg, alt, borda, prof = c.c_uint(), c.c_uint(), c.c_uint(), c.c_uint()
        if not self.X.XGetGeometry(self.d, w, c.byref(raiz), c.byref(x), c.byref(y), c.byref(larg),
                                   c.byref(alt), c.byref(borda), c.byref(prof)):
            return None
        ax, ay, filho = c.c_int(), c.c_int(), c.c_ulong()
        self.X.XTranslateCoordinates(self.d, w, self.raiz, 0, 0, c.byref(ax), c.byref(ay), c.byref(filho))
        l, t, r, b = ax.value, ay.value, ax.value + larg.value, ay.value + alt.value
        ext = self._prop(w, "_NET_FRAME_EXTENTS")  # esquerda, direita, cima, baixo
        if ext and len(ext) >= 4:
            l, r, t, b = l - ext[0], r + ext[1], t - ext[2], b + ext[3]
        return l, t, r, b

    def _escondida(self, w):
        estados = self._prop(w, "_NET_WM_STATE") or []
        return self._atomo("_NET_WM_STATE_HIDDEN") in [e & 0xFFFFFFFF for e in estados]

    def _area_trabalho(self):
        wa = self._prop(self.raiz, "_NET_WORKAREA")
        if wa and len(wa) >= 4:
            return wa[0], wa[1], wa[0] + wa[2], wa[1] + wa[3]
        r = self._retangulo(self.raiz)
        return r or (0, 0, 1920, 1080)

    # --- mesma interface do Acoplador do Windows

    def visivel(self, h):
        return self._protegido(self._retangulo, h) or (0, 0, 0, 0)

    externo = visivel  # no X11 a posição do Tk já é a da moldura

    def emulador(self, proprios):
        return self._protegido(self._achar, proprios)

    def _achar(self, proprios):
        clientes = self._clientes()
        if self.hwnd in clientes:
            return self.hwnd
        self.hwnd = None
        for w in clientes:
            if w in proprios:
                continue
            titulo, classe = self._titulo(w)
            if titulo.startswith(self.TITULOS) or "weston" in classe:
                self.hwnd = w
                break
        return self.hwnd

    def area(self, proprios):
        return self._protegido(self._area, proprios)

    def _area(self, proprios):
        h = self._achar(proprios)
        if not h or self._escondida(h):
            return None
        r = self._retangulo(h)
        if not r:
            return None
        return (*r, self._area_trabalho())

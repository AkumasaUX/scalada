#!/usr/bin/env python3
"""Painel de textos prontos para emulador Android (acessibilidade, uso com uma mão).

Um clique (ou a tecla de atalho da mensagem) envia o texto para a caixa de texto em foco no emulador.
No Windows o painel pode ficar acoplado na lateral da janela do emulador.

Modos de envio:
  COLAR   - copia para a área de transferência do PC e manda KEYCODE_PASTE via adb.
  DIGITAR - digita direto pelo teclado ADBKeyBoard (para jogos que bloqueiam colar).

Sem dependências além do Python (com Tkinter) e do adb.
"""

import base64
import json
import os
import queue
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
import tkinter as tk
import tkinter.font as tkfont
from tkinter import filedialog, messagebox

# ---------------------------------------------------------------- configuração

PASTA = os.path.dirname(os.path.abspath(sys.argv[0]))
ARQUIVO = os.path.join(PASTA, "textos.json")
DIR_GRAV = os.path.join(PASTA, "gravacoes")  # uma subpasta por pasta de gravações
PASTA_PADRAO = "Geral"

KEYCODE_ENTER = 66
KEYCODE_PASTE = 279
IME_ADBKB = "com.android.adbkeyboard/.AdbIME"
MAX_ATALHOS = 11  # teclas automáticas F1..F11 (o Windows reserva F12)
ESPERA_MIN_MS, ESPERA_MAX_MS = 300, 6000  # limites da espera entre passos gravados
ESPERAS = [(300, "0,3 s (tempo da gravação)"), (500, "0,5 s"), (1000, "1 s"), (1500, "1,5 s"),
           (2000, "2 s"), (3000, "3 s"), (5000, "5 s")]
# Velocidade do replay em relação à gravação: (chave, rótulo, fator do tempo gravado, maior pausa em ms).
# "rapido" é o jeito antigo: a espera mínima entre passos (ESPERAS), com no máximo ESPERA_MAX_MS.
VELOCIDADES = [("igual", "Igual à gravação (dá para ver cada passo)", 1.0, 120000),
               ("2x", "2× mais rápido (gravou em 10 min, faz em 5)", 0.5, 60000),
               ("rapido", "Rápido (só a espera mínima entre passos)", 0.0, ESPERA_MAX_MS)]
VELOCIDADE_PADRAO = "2x"
# Botões do emulador que entram na gravação (nome no getevent -> KEYCODE do Android).
TECLAS_GRAVAVEIS = {"KEY_BACK": 4, "KEY_HOMEPAGE": 3, "KEY_APPSELECT": 187}
WINDOWS = sys.platform == "win32"
LINUX = sys.platform.startswith("linux")
import editor_blocos as eb  # editor de blocos das gravações (editor_blocos.py, ao lado do painel)

try:  # aba Caixinhas (pasta caixinhas_fofas/, ao lado do painel)
    from caixinhas_fofas import caixinhas as caixinhas_mod
except ImportError:
    caixinhas_mod = None

try:  # Waydroid e teclas globais no Linux (waydroid_linux.py, ao lado do painel)
    import waydroid_linux as wd
except ImportError:
    wd = None
try:  # Akmgen (pasta akmgen/, ao lado do painel): aparelho novo, bateria simulada, proxy SOCKS5
    import akmgen
except ImportError:  # sem a pasta akmgen/ o painel continua funcionando, só sem essas partes
    akmgen = None
# Linux numa sessão X11 (Linux Mint Cinnamon): dá para grudar o painel na janela do Waydroid
X11 = bool(LINUX and wd and os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"))

VK_F1 = 0x70
MOD_ALT, MOD_CONTROL, MOD_SHIFT = 1, 2, 4
TECLAS_MODIFICADORAS = {
    "Shift_L", "Shift_R", "Control_L", "Control_R", "Alt_L", "Alt_R", "Meta_L", "Meta_R",
    "Win_L", "Win_R", "Super_L", "Super_R", "Caps_Lock", "Num_Lock", "ISO_Level3_Shift", "App",
}
# Teclas que podem ser atalho sem Ctrl/Alt porque não atrapalham a digitação.
TECLAS_SOZINHAS = {"Insert", "Home", "End", "Prior", "Next", "Pause", "Scroll_Lock"}


def atalho_f(n):
    return {"nome": f"F{n}", "vk": VK_F1 + n - 1, "mod": 0, "keysym": f"F{n}"}


def nome_tecla(vk, keysym):
    if WINDOWS:  # no Windows o Tk entrega o código virtual da tecla (VK) em event.keycode
        if 0x70 <= vk <= 0x87:
            return f"F{vk - 0x6F}"
        if 0x60 <= vk <= 0x69:
            return f"Num {vk - 0x60}"
        extras = {0x6A: "Num *", 0x6B: "Num +", 0x6D: "Num -", 0x6E: "Num .", 0x6F: "Num /"}
        if vk in extras:
            return extras[vk]
        if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
            return chr(vk)
    if keysym.startswith("KP_"):
        return "Num " + keysym[3:]
    nomes = {"Prior": "PgUp", "Next": "PgDn", "Scroll_Lock": "Scroll Lock", "space": "Espaço",
             "Return": "Enter", "BackSpace": "Backspace"}
    if keysym in nomes:
        return nomes[keysym]
    return keysym.upper() if len(keysym) == 1 else keysym


def tecla_sozinha_ok(vk, keysym):
    if WINDOWS and (0x70 <= vk <= 0x87 or 0x60 <= vk <= 0x6F):
        return True
    return ((keysym.startswith("F") and keysym[1:].isdigit()) or keysym.startswith("KP_")
            or keysym in TECLAS_SOZINHAS)


def atalho_do_evento(e):
    """Converte um evento de tecla do Tk em atalho. Retorna (atalho, erro)."""
    ks = e.keysym
    if ks in TECLAS_MODIFICADORAS:
        return None, None  # ainda esperando a tecla de verdade
    mod = 0
    if e.state & 0x4:
        mod |= MOD_CONTROL
    if e.state & (0x20000 if WINDOWS else 0x8):
        mod |= MOD_ALT
    if e.state & 0x1:
        mod |= MOD_SHIFT
    vk = e.keycode if WINDOWS else 0
    base = nome_tecla(vk, ks)
    if not mod & (MOD_CONTROL | MOD_ALT) and not tecla_sozinha_ok(vk, ks):
        return None, (f"{base} sozinha atrapalharia a digitação no jogo. Use junto com Ctrl ou Alt, "
                      "ou escolha F1–F11, o teclado numérico, Insert, Home, End, PgUp ou PgDn.")
    if WINDOWS and mod == 0 and vk == 0x7B:
        return None, "F12 é reservada pelo Windows. Escolha outra."
    partes = [n for bit, n in ((MOD_CONTROL, "Ctrl"), (MOD_ALT, "Alt"), (MOD_SHIFT, "Shift")) if mod & bit]
    return {"nome": "+".join(partes + [base]), "vk": vk, "mod": mod, "keysym": ks}, None


def atalho_valido(a):
    return isinstance(a, dict) and all(k in a for k in ("nome", "vk", "mod", "keysym"))


# Ações com tecla de atalho própria (além das mensagens e gravações).
ACOES = (("assistente", "Próximo passo do assistente de conta"),
         ("codigo", "Colar o último código de e-mail"),
         ("senha", "Colar a senha da última conta"),
         ("email", "Colar o e-mail da última conta"),
         ("bio", "Sortear e colar uma bio"),
         ("curtir", "Curtir automático no TikTok (liga/desliga)"))
NOMES_ACOES = dict(ACOES)
# Tecla sugerida para cada ação (F11, F10...), dada uma vez só e só se estiver livre.
ACOES_PADRAO = {"assistente": 11, "codigo": 10, "senha": 9, "bio": 8, "curtir": 7}

CONFIG_PADRAO = {
    "serial": "",               # vazio = escolhe o emulador sozinho
    "adb": "",                  # vazio = procura no PATH e no Android SDK
    "emulador": "",             # caminho do emulator.exe; vazio = procura no Android SDK
    "avd": "",                  # aparelho virtual que o botão Ligar emulador abre (vazio = o primeiro)
    "app_ao_ligar": "com.ss.android.tt.creator",  # app aberto quando o emulador liga (padrão: TikTok Studio)
    "ram_emulador_mb": 4096,   # RAM do emulador ao ligar pelo painel (0 = a do config.ini do aparelho)
    "gpu_emulador": "swiftshader_indirect",  # GPU do emulador ao ligar pelo painel ("" = a do config.ini)
    "emulador_leve": True,      # antes de ligar, deixa o aparelho leve (CONFIG_LEVE) e, uma vez, o Android
    "leve_android": [],         # aparelhos em que as animações e os apps pesados já foram desligados
    "nucleos_emulador": 4 if (os.cpu_count() or 0) >= 8 else 2,  # núcleos do emulador (0 = os do config.ini)
    "nucleos_4": False,         # já passou de 2 para 4 núcleos (uma vez só, em 04/12/2026)
    "senhas_listas": None,      # {"nomes": [...], "datas": [...], "animais": [...]}; None = SENHA_LISTAS_PADRAO
    "senhas": [],               # senhas já geradas, a mais nova primeiro: [{"senha": ..., "quando": ...}]
    "contas": [],               # contas criadas: [{"email", "senha", "onde", "quando"}], a mais nova primeiro
    "emails_ocultos": [],       # contas de e-mail escondidas na aba E-mails
    "emails_so_livres": True,   # aba E-mails mostra só os e-mails que ainda não viraram conta
    "bios": None,               # frases para a bio; None = BIOS_PADRAO
    "fotos_usadas": {},         # nome do arquivo em fotos/ -> quando foi mandado ao emulador
    "atalhos_acoes": None,      # {ação: atalho} das ACOES; None = ainda não escolhidas (usa as padrão)
    "achar_campos": True,       # assistente e teclas das ações procuram o campo certo na tela antes de colar
    "avancar_sozinho": True,    # assistente toca em Continue/Next depois de colar
    "perfil_automatico": True,  # assistente vai sozinho em Editar perfil para pôr a bio e a foto (TikTok)
    "fonte": 16,
    "tema": "claro",            # "claro", "escuro" ou "alto contraste"
    "modo": "colar",            # "colar" ou "digitar"
    "atalhos_globais": True,    # F1-F11 funcionam mesmo com o emulador em foco (Windows; Linux pelo /dev/input)
    "acoplar": True,            # gruda o painel na lateral do emulador (Windows e Linux X11)
    "lado": "direita",          # "direita" ou "esquerda" do emulador
    "atraso_colar_ms": 400,     # tempo para o emulador sincronizar a área de transferência
    "gravacao_ativa": None,     # [pasta, nome] da gravação feita antes de cada mensagem
    "espera_passos_ms": 1000,   # espera mínima entre um passo e outro no replay (modo Rápido)
    "velocidade_replay": "2x",  # replay em relação à gravação: "igual", "2x" ou "rapido"
    "painel_gravacoes": True,   # mostra a janela de gravações do outro lado do emulador
    "geometria_gravacoes": "",
    "pastas_fechadas": [],
    "aba_direita": "gravacoes",  # "gravacoes" ou "emails"
    "email_api": "",            # endereço da API do painel de e-mails (Caixa de Recebimento)
    "email_token": "",          # token de acesso da API (fica salvo só neste PC)
    "atraso_toque_ms": 500,     # tempo para a caixa abrir depois do último passo
    "curtir_auto_s": 30,        # curtir automático (F7): segundos entre uma curtida e outra
    "proxies": [],              # proxies HTTP que funcionaram (botão Trocar proxy), "ip:porta"
    "proxy_atual": "",          # proxy posto no emulador pelo painel ("" = nenhum)
    "dns_emulador": "",         # emulador do Android Studio: DNS ao ligar (ex. "1.1.1.1,1.0.0.1"; "" = o do PC)
    # Akmgen no emulador do Android Studio (pasta akmgen/). No Waydroid quem faz isto são os scripts .sh
    # (as opções akmgen_* acima), por isso as chaves são outras.
    "emu_aparelho_novo": False,  # ao ligar, dar identidade nova ao celular (modelo, nº de série, Android ID)
    "emu_marca": "",            # marca do aparelho sorteado ("" = Samsung ou Pixel; "todas" = qualquer uma)
    # 📱 Modelo fixo de Samsung/Pixel também na imagem com Play Store (akmgen/ramdisk.py): entra antes de o
    # Android subir, e é o mesmo a cada vez que liga (trocar = boot a frio, uns 2-3 minutos).
    "emu_modelo_fixo": True,
    "emu_perfil": "",           # aparelho em uso (nome em akmgen.PERFIS); "" = sorteia um na próxima vez
    "emu_serial_aparelho": "",  # número de série desse aparelho (fixo junto com ele)
    "emu_perfil_boot": "",      # "aparelho|série" com que o emulador ligou por último ("" = o modelo original)
    "vsync_emulador": 30,       # quadros por segundo da tela do emulador (0 = os 60 padrão); menos = mais leve
    "emu_aparelho_ultimo": "",  # último aparelho sorteado, para não repetir dois seguidos
    "emu_bateria": True,        # bateria simulada (sem isso o celular fica em 100%, na tomada, para sempre)
    "emu_acelerometro": True,   # acelerômetro com tremida de mão (sem isso fica parado, coisa de emulador)
    "emu_acel_ruido_g": 0.5,    # tamanho da tremida, em g por eixo (0.5 = ±0,5 g, igual ao waydroid-sensord)
    "geometria": "",
    "ime_anterior": "",
}

# Nome para mostrar no menu dos apps mais comuns (os outros aparecem pelo nome do pacote).
TIKTOK_STUDIO = "com.ss.android.tt.creator"
NOMES_APPS = {TIKTOK_STUDIO: "TikTok Studio", "com.zhiliaoapp.musically": "TikTok", "com.ss.android.ugc.trill": "TikTok (Ásia)",
              "com.instagram.android": "Instagram", "com.whatsapp": "WhatsApp", "com.discord": "Discord"}


# Limpar / reinstalar o TikTok e o TikTok Studio (botão ♻ do painel).
PASTA_APPS = os.path.join(PASTA, "apps")  # instaladores (.apk / .xapk) ao lado do painel
APPS_RESET = (TIKTOK_STUDIO, "com.zhiliaoapp.musically")
EXT_INSTALADOR = (".apk", ".xapk", ".apks", ".apkm")
DENSIDADES = ((120, "ldpi"), (160, "mdpi"), (213, "tvdpi"), (240, "hdpi"), (320, "xhdpi"), (480, "xxhdpi"),
              (640, "xxxhdpi"))


def achar_instalador(pacote):
    """O instalador mais novo do app: primeiro na pasta apps (ao lado do painel), depois em Downloads.
    Pelo nome do arquivo: com "studio" ou "creator" é o TikTok Studio; com "tiktok" é o TikTok."""
    studio = pacote == TIKTOK_STUDIO
    for pasta in (PASTA_APPS, os.path.join(os.path.expanduser("~"), "Downloads")):
        try:
            nomes = os.listdir(pasta)
        except OSError:
            continue
        achados = []
        for n in nomes:
            low = n.lower()
            if not low.endswith(EXT_INSTALADOR):
                continue
            e_studio = "studio" in low or "creator" in low
            if "lite" in low:  # TikTok Lite é outro app (com.zhiliaoapp.musically.go)
                continue
            if e_studio != studio or not (e_studio or "tiktok" in low or "musically" in low):
                continue
            c = os.path.join(pasta, n)
            try:
                achados.append((os.path.getmtime(c), c))
            except OSError:
                pass
        if achados:
            return max(achados)[1]
    return None


def escolher_partes(nomes, abis, densidade, idiomas):
    """Dos APKs de um .xapk/.apks, os que servem para este aparelho: o principal, os módulos e as
    partes "config" do processador, da densidade de tela e dos idiomas."""
    apks = [n for n in nomes if n.lower().endswith(".apk") and "/" not in n.strip("/")]
    partes = {}  # nome -> (módulo, qualificador) das partes config
    for n in apks:
        m = re.match(r"^(.*?)(?:\.|^|split_)?config\.([^.]+)\.apk$", n, re.I)
        if m:
            partes[n] = (re.sub(r"(^split_|\.$)", "", m.group(1)), m.group(2).lower())
    modulos = {n[:-4] for n in apks if n not in partes}
    quals = {q for _, q in partes.values()}
    abi = next((a for a in abis if a in quals), None)
    querer = {q for q in (abi, densidade, *idiomas) if q}
    escolhidos = [n for n in apks if n not in partes]
    for n, (mod, q) in partes.items():
        base = mod == "" or mod.lower() == "base" or mod not in modulos and not mod.startswith("df_")
        if q in querer and (base or mod in modulos):
            escolhidos.append(n)
    return escolhidos


def nome_app(pacote):
    return NOMES_APPS.get(pacote, pacote)


# ---------------------------------------------------------------- gerador de senhas

SENHA_PARTES = (("nomes", "Nomes"), ("datas", "Datas"), ("animais", "Bichos"))
SENHA_LISTAS_PADRAO = {
    "nomes": ["joao", "jona", "juca", "carlos", "marcos", "eurico", "melo", "julia", "patty"],
    "datas": ["1999", "2003", "2402", "1002", "1998", "1984", "1954", "1942"],
    "animais": ["pet", "gato", "peixe", "galinha", "cao"],
}
MAX_SENHAS = 30  # quantas senhas geradas ficam guardadas


def listas_senha(cfg):
    """As três listas do gerador (as do textos.json, ou as padrão se faltar alguma)."""
    salvas = cfg.get("senhas_listas")
    listas = {}
    for chave, _ in SENHA_PARTES:
        itens = salvas.get(chave) if isinstance(salvas, dict) else None
        itens = [str(x).strip() for x in itens if str(x).strip()] if isinstance(itens, list) else []
        listas[chave] = itens or list(SENHA_LISTAS_PADRAO[chave])
    return listas


RE_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
RE_ROTULO = re.compile(r"^\s*(senha|password|pass|pw|e-?mail|login|usu[aá]rio|user)\s*(?:[:=\-]\s*|\s+)", re.I)


def ler_contas_em_lote(texto):
    """Acha pares e-mail + senha num texto colado ou num bloco de notas.

    Aceita uma conta por linha ("email senha", "email|senha", "email:senha", "email;senha",
    com tab...) e também o e-mail numa linha com a senha na linha de baixo ("Senha: ...").
    Links (maildrop etc.) são ignorados. Devolve (contas, linhas_sem_senha)."""
    contas, sem_senha, pendente = [], [], None
    for bruta in texto.splitlines():
        linha = re.sub(r"https?://\S+", " ", bruta).strip()
        if not linha:
            continue
        m = RE_EMAIL.search(linha)
        if m:
            if pendente:
                sem_senha.append(pendente)
            email = m.group(0)
            resto = linha[m.end():]
            resto = re.sub(r"^[\s|;:,\t/\-]+", "", resto)
            resto = RE_ROTULO.sub("", resto)
            senha = re.split(r"[\s|;\t]+", resto, maxsplit=1)[0] if resto else ""
            if senha:
                contas.append({"email": email, "senha": senha})
                pendente = None
            else:
                pendente = email
        elif pendente:
            senha = re.split(r"[\s|;\t]+", RE_ROTULO.sub("", linha), maxsplit=1)[0]
            if senha:
                contas.append({"email": pendente, "senha": senha})
                pendente = None
    if pendente:
        sem_senha.append(pendente)
    vistos, unicas = set(), []
    for c in reversed(contas):  # e-mail repetido: vale o que vem por último
        if c["email"].lower() not in vistos:
            vistos.add(c["email"].lower())
            unicas.append(c)
    return list(reversed(unicas)), sem_senha


def gerar_senha(listas, evitar=()):
    """Nome + data + bicho, cada um com a inicial maiúscula (ex.: Julia2003Gato).
    Tenta não repetir as senhas de `evitar`."""
    senha = ""
    for _ in range(50):
        senha = "".join(secrets.choice(listas[chave]).capitalize() for chave, _ in SENHA_PARTES)
        if senha not in evitar:
            return senha
    if total_combinacoes(listas) <= 200_000:  # quase todas usadas: procura uma das que sobraram
        import itertools
        livres = [s for s in ("".join(x.capitalize() for x in c)
                              for c in itertools.product(*(listas[k] for k, _ in SENHA_PARTES)))
                  if s not in evitar]
        if livres:
            return secrets.choice(livres)
    return senha  # todas já usadas: repete


def total_combinacoes(listas):
    total = 1
    for chave, _ in SENHA_PARTES:
        total *= len(listas[chave])
    return total


# ---------------------------------------------------------------- perfil (bio e fotos)

BIO_MAX = 80  # limite de letras da bio do TikTok
BIOS_PADRAO = [
    "Vivendo um dia de cada vez",
    "Menos drama, mais risadas",
    "Aqui é só alegria",
    "Sonhando alto e trabalhando duro",
    "Café, jogo e boa música",
    "Quem tem fé vai longe",
    "Do meu jeito, no meu tempo",
    "Gratidão por tudo",
    "Simples assim",
    "Rindo até das minhas próprias piadas",
    "Fazendo da vida um bom vídeo",
    "Foco, força e fé",
    "Nem todo dia é bom, mas tem algo bom em todo dia",
    "Só vibes boas por aqui",
    "Colecionando momentos, não coisas",
    "Gamer nas horas vagas e nas não vagas também",
    "Se não for pra ser feliz, nem vou",
    "Sorriso no rosto e fone no ouvido",
    "Um pouco de tudo, muito de mim",
    "A vida é curta demais para conteúdo chato",
    "Sigo leve",
    "Aprendendo todo dia",
    "Mais um dia, mais uma conquista",
    "Pensando em comida desde sempre",
    "Treino, trabalho e diversão",
    "Família em primeiro lugar",
    "Bom humor é meu superpoder",
    "Devagar também se chega",
    "Feito com café e teimosia",
    "Aqui tem vídeo de tudo um pouco",
    "Sem filtro e sem roteiro",
    "Pausa para ser feliz",
    "Acredite no seu corre",
    "Sempre no modo jogo",
    "Amo meus pets mais que gente",
    "Contando histórias em 15 segundos",
    "Nunca é tarde para começar",
    "Respira e vai",
    "Tudo no seu tempo",
    "O melhor ainda está por vir",
    # jogos
    "Mais uma partida e eu paro, prometo",
    "Lag não me define",
    "Upando de nível na vida e no jogo",
    "Respawn todo dia às 8h",
    "Main suporte, coração de tanque",
    "GG é o meu sobrenome",
    "Controle na mão e pipoca do lado",
    "Farmando boas vibes",
    # bichos
    "Meu gato manda aqui, eu só moro",
    "Pai e mãe de pet com muito orgulho",
    "Patinhas e risadas",
    "Quem tem pet tem amor de sobra",
    "Cachorro no colo, série na tela",
    # humor
    "Especialista em cochilos de 5 minutos que viram 2 horas",
    "Fluente em ironia",
    "Meu talento é achar comida na geladeira vazia",
    "Atrasado, mas sempre com estilo",
    "Na dúvida, eu como",
    "Segunda-feira deveria ser opcional",
    "Profissional em começar dieta amanhã",
    # motivação
    "Pequenos passos também levam longe",
    "Hoje melhor que ontem",
    "Disciplina vence a preguiça, às vezes",
    "Coragem de ser quem eu sou",
    "Fé no processo",
    "O que é meu vai chegar",
    "Cada dia é uma nova chance",
    # música, comida, viagem
    "Trilha sonora no volume máximo",
    "Vivo de música e café",
    "Pão de queijo é amor",
    "Açaí resolve tudo",
    "Mochila nas costas e mapa na mão",
    "Colecionando pores do sol",
    "Praia, sol e paz",
    "Domingo é dia de churrasco",
    # curtas
    "Leve e solto",
    "Só sorrisos",
    "Modo avião ligado",
    "Paz, amor e wifi",
    "Sem pressa",
]
DIR_FOTOS = os.path.join(PASTA, "fotos")  # banco de fotos de perfil
EXT_FOTOS = (".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp")
PASTA_FOTOS_ANDROID = "/sdcard/Pictures/Perfil"  # onde a foto escolhida aparece na galeria do emulador
MINIATURA = 76

try:  # miniaturas de JPG/WEBP precisam do Pillow; sem ele só PNG/GIF aparecem como imagem
    from PIL import Image, ImageOps, ImageTk
except ImportError:
    Image = None


def bios_de(cfg):
    bios = cfg.get("bios")
    if isinstance(bios, list):
        return [str(b) for b in bios if str(b).strip()]
    return list(BIOS_PADRAO)


def listar_fotos():
    try:
        nomes = [n for n in os.listdir(DIR_FOTOS) if n.lower().endswith(EXT_FOTOS)
                 and os.path.isfile(os.path.join(DIR_FOTOS, n))]
    except FileNotFoundError:
        return []
    return sorted(nomes, key=lambda n: -os.path.getmtime(os.path.join(DIR_FOTOS, n)))  # as mais novas antes


def miniatura(caminho, lado=MINIATURA):
    """PhotoImage quadrada da foto, ou None se não der para mostrar."""
    try:
        if Image is not None:
            with Image.open(caminho) as img:
                img = ImageOps.exif_transpose(img).convert("RGB")
                return ImageTk.PhotoImage(ImageOps.fit(img, (lado, lado)))
        if caminho.lower().endswith((".png", ".gif")):
            img = tk.PhotoImage(file=caminho)
            fator = max(1, -(-max(img.width(), img.height()) // lado))
            return img.subsample(fator, fator)
    except Exception:
        pass
    return None


# ---------------------------------------------------------------- gerador de fotos de perfil (desenhos originais)

ESTILOS_FOTO = {"por_do_sol": "Pôr do sol", "noite": "Noite estrelada", "mar": "Mar", "montanhas": "Montanhas",
                "abstrato": "Abstrato", "gato": "Gatinho", "patinha": "Patinha", "flor": "Flor",
                "geometrico": "Geométrico", "bolhas": "Luzes"}


def _cor(rnd, h=None, s=(0.35, 0.8), v=(0.6, 1.0)):
    import colorsys
    h = rnd.random() if h is None else h % 1.0
    r, g, b = colorsys.hsv_to_rgb(h, rnd.uniform(*s), rnd.uniform(*v))
    return int(r * 255), int(g * 255), int(b * 255)


def _mistura(c1, c2, t):
    return tuple(int(a + (b - a) * t) for a, b in zip(c1, c2))


def _gradiente(img, cores, y0=0, y1=None):
    """Faixas de cor de cima para baixo (de y0 a y1), passando por todas as cores."""
    from PIL import ImageDraw
    d = ImageDraw.Draw(img)
    y1 = img.height if y1 is None else y1
    n = len(cores) - 1
    for y in range(y0, y1):
        t = (y - y0) / max(1, y1 - y0 - 1) * n
        i = min(int(t), n - 1)
        d.line([(0, y), (img.width, y)], fill=_mistura(cores[i], cores[i + 1], t - i))


def _serra(rnd, L, base, altura, picos):
    """Contorno de montanhas: lista de pontos de um lado ao outro, fechada embaixo."""
    pts = [(0, L)]
    xs = sorted(rnd.uniform(0, L) for _ in range(picos)) + [L]
    x_ant, y = 0, base - rnd.uniform(0, altura) * 0.5
    pts.append((0, y))
    for x in xs:
        meio = (x_ant + x) / 2
        pts.append((meio, base - rnd.uniform(0.35, 1) * altura))
        pts.append((x, base - rnd.uniform(0, 0.4) * altura))
        x_ant = x
    pts.append((L, L))
    return pts


def gerar_foto(caminho, estilo=None, semente=None, lado=720):
    """Desenha uma foto de perfil original (paisagem, bichinho ou arte) e salva em `caminho`.
    Cada semente dá um desenho diferente. Precisa do Pillow."""
    import math
    import random
    from PIL import ImageDraw, ImageFilter
    rnd = random.Random(semente if semente is not None else secrets.randbits(64))
    estilo = estilo or rnd.choice(list(ESTILOS_FOTO))
    L = lado * 2  # desenha no dobro do tamanho e reduz no fim: bordas lisas
    img = Image.new("RGB", (L, L))
    d = ImageDraw.Draw(img)
    h = rnd.random()

    if estilo in ("por_do_sol", "montanhas", "mar"):
        if estilo == "por_do_sol":
            ceu = [_cor(rnd, h + 0.7, (0.5, 0.7), (0.35, 0.5)), _cor(rnd, 0.95, (0.6, 0.8), (0.85, 1)),
                   _cor(rnd, 0.08, (0.6, 0.9), (0.95, 1)), _cor(rnd, 0.13, (0.4, 0.7), (1, 1))]
        else:
            ceu = [_cor(rnd, 0.58, (0.5, 0.7), (0.75, 0.9)), _cor(rnd, 0.55, (0.2, 0.35), (0.95, 1)),
                   _cor(rnd, 0.12, (0.05, 0.2), (1, 1))]
        horizonte = int(L * rnd.uniform(0.55, 0.68))
        _gradiente(img, ceu, 0, horizonte)
        sol_r = L * rnd.uniform(0.08, 0.14)
        sx, sy = L * rnd.uniform(0.3, 0.7), horizonte - sol_r * rnd.uniform(0.3, 1.6)
        sol = (255, 236, 180) if estilo == "por_do_sol" else (255, 250, 225)
        brilho = Image.new("L", (L, L), 0)
        ImageDraw.Draw(brilho).ellipse([sx - sol_r * 2.2, sy - sol_r * 2.2, sx + sol_r * 2.2, sy + sol_r * 2.2], fill=110)
        img.paste(sol, mask=brilho.filter(ImageFilter.GaussianBlur(L * 0.05)))
        d.ellipse([sx - sol_r, sy - sol_r, sx + sol_r, sy + sol_r], fill=sol)
        if estilo == "mar":
            mar = [_cor(rnd, 0.55, (0.5, 0.7), (0.65, 0.8)), _cor(rnd, 0.6, (0.6, 0.8), (0.3, 0.45))]
            _gradiente(img, mar, horizonte, L)
            for i in range(14):
                y = horizonte + (L - horizonte) * (i + 1) / 15
                amp, fase = L * 0.006 * (1 + i * 0.3), rnd.uniform(0, 6.3)
                pts = [(x, y + amp * math.sin(x / (L * 0.04) + fase)) for x in range(0, L + 1, 12)]
                d.line(pts, fill=_mistura(mar[0], (255, 255, 255), 0.35), width=max(2, int(L * 0.003 * (1 + i * 0.15))))
            d.line([(sx - sol_r * 1.5, horizonte + 8), (sx + sol_r * 1.5, horizonte + 8)], fill=sol, width=int(L * 0.006))
        else:
            camadas = 4 if estilo == "montanhas" else 3
            perto = (25, 20, 45) if estilo == "por_do_sol" else _cor(rnd, 0.6, (0.3, 0.5), (0.2, 0.3))
            longe = _mistura(ceu[-2], perto, 0.35)
            for i in range(camadas):
                t = i / max(1, camadas - 1)
                base = horizonte + (L - horizonte) * t * 0.9
                cor = _mistura(longe, perto, t)
                d.polygon(_serra(rnd, L, base, L * (0.28 - 0.05 * i), rnd.randint(3, 6)), fill=cor)
                if estilo == "montanhas" and i == 0:  # neblina leve entre as camadas
                    img = Image.blend(img, Image.new("RGB", (L, L), ceu[-1]), 0.12)
                    d = ImageDraw.Draw(img)
    elif estilo == "noite":
        _gradiente(img, [_cor(rnd, 0.66, (0.7, 0.9), (0.08, 0.15)), _cor(rnd, h * 0.2 + 0.68, (0.5, 0.7), (0.3, 0.45))])
        for _ in range(260):
            x, y, r = rnd.uniform(0, L), rnd.uniform(0, L * 0.8), rnd.choice((1.5, 2, 2.5, 3, 4, 5))
            c = int(rnd.uniform(150, 255))
            d.ellipse([x - r, y - r, x + r, y + r], fill=(c, c, min(255, c + 20)))
        mx, my, mr = L * rnd.uniform(0.25, 0.75), L * rnd.uniform(0.2, 0.38), L * rnd.uniform(0.09, 0.13)
        halo = Image.new("L", (L, L), 0)
        ImageDraw.Draw(halo).ellipse([mx - mr * 2, my - mr * 2, mx + mr * 2, my + mr * 2], fill=70)
        img.paste((255, 250, 220), mask=halo.filter(ImageFilter.GaussianBlur(L * 0.04)))
        d = ImageDraw.Draw(img)
        d.ellipse([mx - mr, my - mr, mx + mr, my + mr], fill=(252, 246, 215))
        if rnd.random() < 0.6:  # lua crescente
            dx = mr * rnd.uniform(0.45, 0.7)
            fundo = img.getpixel((int(min(L - 1, mx + mr * 1.6)), int(my)))
            d.ellipse([mx - mr + dx, my - mr - dx * 0.3, mx + mr + dx, my + mr - dx * 0.3], fill=fundo)
        d.polygon(_serra(rnd, L, L * 0.97, L * 0.22, 5), fill=(12, 10, 28))
    elif estilo in ("abstrato", "bolhas"):
        escuro = estilo == "bolhas"
        fundo = [_cor(rnd, h, (0.5, 0.8), (0.12, 0.22)), _cor(rnd, h + 0.1, (0.5, 0.8), (0.25, 0.35))] if escuro \
            else [_cor(rnd, h, (0.25, 0.45), (0.95, 1)), _cor(rnd, h + 0.15, (0.3, 0.5), (0.9, 1))]
        _gradiente(img, fundo)
        camada = Image.new("RGB", (L, L))
        camada.paste(img)
        dc = ImageDraw.Draw(camada)
        qtd = rnd.randint(20, 34) if escuro else rnd.randint(5, 8)
        for _ in range(qtd):
            r = L * (rnd.uniform(0.03, 0.12) if escuro else rnd.uniform(0.15, 0.35))
            x, y = rnd.uniform(0, L), rnd.uniform(0, L)
            cor = _cor(rnd, h + rnd.uniform(-0.2, 0.35), (0.35, 0.7) if escuro else (0.4, 0.8),
                       (0.9, 1) if escuro else (0.85, 1))
            dc.ellipse([x - r, y - r, x + r, y + r], fill=cor)
        if escuro:
            img = Image.blend(img, camada.filter(ImageFilter.GaussianBlur(L * 0.006)), 0.7)
        else:
            img = camada.filter(ImageFilter.GaussianBlur(L * 0.09))
    elif estilo == "geometrico":
        paleta = [_cor(rnd, h + k * 0.18, (0.45, 0.75), (0.75, 0.98)) for k in range(4)] + [(250, 244, 232), (40, 40, 52)]
        n = rnd.choice((2, 3, 4))
        t = -(-L // n)
        for i in range(n):
            for j in range(n):
                fundo, frente = rnd.sample(paleta, 2)
                q = Image.new("RGB", (t, t), fundo)  # cada quadrado à parte: nada vaza para o vizinho
                dq = ImageDraw.Draw(q)
                forma = rnd.randrange(5)
                if forma == 0:
                    dq.ellipse([t * 0.12, t * 0.12, t * 0.88, t * 0.88], fill=frente)
                elif forma == 1:
                    cx, cy = rnd.choice(((0, 0), (t, 0), (0, t), (t, t)))
                    dq.ellipse([cx - t, cy - t, cx + t, cy + t], fill=frente)
                elif forma == 2:
                    dq.polygon([(0, t), (t / 2, 0), (t, t)], fill=frente)
                elif forma == 3:
                    dq.pieslice([0, t * 0.1, t, t * 1.9], 180, 360, fill=frente)
                else:
                    for k in range(4):
                        dq.rectangle([0, k * t / 4, t, k * t / 4 + t / 9], fill=frente)
                img.paste(q, (i * t, j * t))
    elif estilo == "gato":
        _gradiente(img, [_cor(rnd, h, (0.2, 0.35), (0.95, 1)), _cor(rnd, h + 0.08, (0.25, 0.4), (0.88, 0.95))])
        pelo = rnd.choice([(240, 150, 70), (130, 130, 140), (45, 42, 50), (245, 240, 232), (215, 180, 140)])
        escuro = sum(pelo) < 300
        cx, cy, r = L / 2, L * 0.56, L * 0.3
        for lado_o in (-1, 1):  # orelhas
            d.polygon([(cx + lado_o * r * 0.95, cy - r * 0.35), (cx + lado_o * r * 0.75, cy - r * 1.25),
                       (cx + lado_o * r * 0.2, cy - r * 0.8)], fill=pelo)
            d.polygon([(cx + lado_o * r * 0.82, cy - r * 0.5), (cx + lado_o * r * 0.72, cy - r * 1.02),
                       (cx + lado_o * r * 0.38, cy - r * 0.78)], fill=(245, 170, 180))
        d.ellipse([cx - r, cy - r * 0.85, cx + r, cy + r * 0.85], fill=pelo)
        olho = rnd.choice([(110, 190, 90), (240, 190, 60), (90, 160, 220)])
        for lado_o in (-1, 1):
            ox, oy = cx + lado_o * r * 0.4, cy - r * 0.05
            d.ellipse([ox - r * 0.16, oy - r * 0.2, ox + r * 0.16, oy + r * 0.2], fill=olho)
            d.ellipse([ox - r * 0.06, oy - r * 0.17, ox + r * 0.06, oy + r * 0.17], fill=(20, 20, 20))
            d.ellipse([ox - r * 0.02 + r * 0.05, oy - r * 0.12, ox + r * 0.05 + r * 0.05, oy - r * 0.04], fill=(255, 255, 255))
        d.polygon([(cx - r * 0.09, cy + r * 0.22), (cx + r * 0.09, cy + r * 0.22), (cx, cy + r * 0.33)], fill=(240, 130, 150))
        linha = (235, 235, 235) if escuro else (60, 50, 50)
        lw = max(3, int(L * 0.004))
        d.arc([cx - r * 0.2, cy + r * 0.22, cx, cy + r * 0.45], 0, 180, fill=linha, width=lw)
        d.arc([cx, cy + r * 0.22, cx + r * 0.2, cy + r * 0.45], 0, 180, fill=linha, width=lw)
        for lado_o in (-1, 1):
            for k in (-1, 0, 1):
                d.line([(cx + lado_o * r * 0.3, cy + r * 0.3 + k * r * 0.07),
                        (cx + lado_o * r * 1.15, cy + r * 0.22 + k * r * 0.16)], fill=linha, width=lw)
    elif estilo == "patinha":
        fundo = _cor(rnd, h, (0.25, 0.45), (0.9, 1))
        d.rectangle([0, 0, L, L], fill=fundo)
        cor = _cor(rnd, h + 0.5, (0.45, 0.7), (0.45, 0.7))
        clara = _mistura(fundo, cor, 0.18)

        def pata(cx, cy, r, c, ang=0.0):
            def gira(x, y):
                return (cx + x * math.cos(ang) - y * math.sin(ang), cy + x * math.sin(ang) + y * math.cos(ang))
            px, py = gira(0, r * 0.35)
            d.ellipse([px - r * 0.55, py - r * 0.45, px + r * 0.55, py + r * 0.45], fill=c)
            for dx, dy in ((-0.62, -0.35), (-0.22, -0.72), (0.22, -0.72), (0.62, -0.35)):
                tx, ty = gira(dx * r, dy * r)
                d.ellipse([tx - r * 0.2, ty - r * 0.25, tx + r * 0.2, ty + r * 0.25], fill=c)
        for _ in range(18):
            pata(rnd.uniform(0, L), rnd.uniform(0, L), L * 0.05, clara, rnd.uniform(-0.6, 0.6))
        pata(L / 2, L / 2, L * 0.3, cor, rnd.uniform(-0.25, 0.25))
    else:  # flor
        _gradiente(img, [_cor(rnd, h, (0.2, 0.4), (0.92, 1)), _cor(rnd, h + 0.1, (0.3, 0.5), (0.8, 0.92))])
        for k in range(rnd.choice((1, 1, 3))):
            cx, cy = (L / 2, L / 2) if k == 0 else (rnd.uniform(0.15, 0.85) * L, rnd.uniform(0.15, 0.85) * L)
            r = L * (0.3 if k == 0 else rnd.uniform(0.1, 0.16))
            cor = _cor(rnd, h + 0.5 + rnd.uniform(-0.1, 0.1), (0.45, 0.75), (0.85, 1))
            borda = _mistura(cor, (255, 255, 255), 0.35)
            n = rnd.choice((5, 6, 7, 8))
            petala = Image.new("RGBA", (int(r * (2.6 / n + 0.12)), int(r * 0.95)), (0, 0, 0, 0))
            dp = ImageDraw.Draw(petala)
            dp.ellipse([0, 0, petala.width - 1, petala.height - 1], fill=cor + (255,), outline=borda + (255,),
                       width=max(2, int(r * 0.02)))
            dp.ellipse([petala.width * 0.35, petala.height * 0.12, petala.width * 0.65, petala.height * 0.55],
                       fill=borda + (255,))
            for i in range(n):
                ang = 360 * i / n
                p_rot = petala.rotate(-ang, expand=True, resample=Image.BICUBIC)
                dist = r * 0.52
                px = cx + dist * math.sin(math.radians(ang)) - p_rot.width / 2
                py = cy - dist * math.cos(math.radians(ang)) - p_rot.height / 2
                img.paste(p_rot, (int(px), int(py)), p_rot)
            d = ImageDraw.Draw(img)
            miolo = r * 0.28
            d.ellipse([cx - miolo, cy - miolo, cx + miolo, cy + miolo], fill=_cor(rnd, 0.12, (0.6, 0.9), (0.9, 1)))
    img = img.resize((lado, lado), Image.LANCZOS)
    img.save(caminho, quality=92)
    return estilo


def gerar_fotos(n, pasta=None):
    """Gera n fotos novas na pasta do banco (estilos variados). Devolve os nomes."""
    pasta = pasta or DIR_FOTOS
    os.makedirs(pasta, exist_ok=True)
    estilos = list(ESTILOS_FOTO)
    secrets.SystemRandom().shuffle(estilos)
    nomes = []
    for i in range(n):
        estilo = estilos[i % len(estilos)]
        nome = f"{estilo}_{time.strftime('%Y%m%d_%H%M%S')}_{secrets.token_hex(2)}.jpg"
        gerar_foto(os.path.join(pasta, nome), estilo)
        nomes.append(nome)
    return nomes


EMAIL_API_PADRAO ="https://mail.scalefleet.com.br/painel-api"
EMAIL_INTERVALO_S = 10  # igual ao site

TEXTOS_EXEMPLO = [
    {"texto": "{saudacao} família e amigos do nosso MMORPG favorito!", "enter": True},
]

TEMAS = {
    "claro": {
        "bg": "#f3f4f6", "surface": "#ffffff", "hover": "#eef3ff", "border": "#e1e4ea",
        "text": "#1d2433", "muted": "#6b7280", "accent": "#2563eb", "accent_hover": "#1d4ed8",
        "on_accent": "#ffffff", "badge_bg": "#e6edff", "badge_fg": "#1d4ed8",
        "flash": "#dcfce7", "ok": "#16a34a", "erro": "#dc2626", "input": "#ffffff",
    },
    "escuro": {
        "bg": "#14161b", "surface": "#1e2128", "hover": "#272b35", "border": "#2d313b",
        "text": "#e8eaef", "muted": "#9aa1ad", "accent": "#4f8cff", "accent_hover": "#6b9dff",
        "on_accent": "#ffffff", "badge_bg": "#24324d", "badge_fg": "#9cbcff",
        "flash": "#183d27", "ok": "#22c55e", "erro": "#f87171", "input": "#1e2128",
    },
    "alto contraste": {
        "bg": "#000000", "surface": "#000000", "hover": "#262600", "border": "#ffffff",
        "text": "#ffff00", "muted": "#ffffff", "accent": "#ffff00", "accent_hover": "#ffffff",
        "on_accent": "#000000", "badge_bg": "#ffff00", "badge_fg": "#000000",
        "flash": "#004400", "ok": "#00ff00", "erro": "#ff6666", "input": "#000000",
    },
}
NOMES_TEMA = [("claro", "Claro"), ("escuro", "Escuro"), ("alto contraste", "Alto contraste")]


def saudacao(agora=None):
    hora = (agora or time.localtime()).tm_hour
    if 5 <= hora < 12:
        return "Bom dia"
    if 12 <= hora < 18:
        return "Boa tarde"
    return "Boa noite"


def expandir(texto):
    """Troca as variáveis do texto pelo valor atual."""
    s = saudacao()
    for nome in ("{saudacao}", "{saudação}"):
        texto = texto.replace(nome, s)
    return texto


# Botões do painel que entram numa gravação (além dos toques no emulador).
NOMES_ACAO = {"entrar_app": "▶ Pelo app", "entrar_chrome": "Pelo navegador", "colar_email": "Colar e-mail",
              "colar_senha": "Colar senha", "gerenciador": "⇄ Gerenciador", "colar_codigo": "Colar código",
              "colar_texto": "Colar texto", "gerar_senha": "Gerar senha", "colar_senha_nova": "Colar senha nova",
              "bio_sortear": "Sortear bio", "bio": "Colar bio", "foto": "Mandar foto",
              "empresa_preencher": "✎ Preencher empresa", "empresa_galeria": "Imagem do CNPJ",
              "proxy": "Trocar proxy", "proxy_remover": "Remover proxy", "limpar_apps": "♻ Limpar app",
              "reinstalar_apps": "♻ Reinstalar app", "mensagem": "Mensagem", "botao_colar": "Colar",
              "botao_enter": "Enter", "curtir": "Curtir automático",
              # do editor de blocos: outra gravação como um passo só, e uma pausa
              "gravacao": "↪ Gravação", "esperar": "⏱ Esperar"}
ACOES_DA_CONTA = ("entrar_app", "entrar_chrome", "colar_email", "colar_senha")  # precisam de uma conta
MAX_NIVEIS_GRAVACAO = 8  # gravação dentro de gravação dentro de gravação… até aqui


def passo_valido(p):
    if not isinstance(p, dict):
        return False
    if p.get("texto") is True:
        return True
    if p.get("acao") in NOMES_ACAO:
        return True
    if isinstance(p.get("tecla"), int):
        return True
    return isinstance(p.get("x"), int) and isinstance(p.get("y"), int)


def dividir_passos(passos):
    """Separa os passos de antes e de depois do ponto onde o texto entra."""
    passos = passos or []
    i = next((n for n, p in enumerate(passos) if p.get("texto") is True), len(passos))
    return passos[:i], passos[i + 1:]


def descrever_passos(passos):
    nomes = {4: "Voltar", 3: "Início", 187: "Apps recentes"}
    partes = []
    for p in passos:
        if p.get("texto") is True:
            partes.append("TEXTO")
        elif p.get("acao") == "gravacao":
            vezes = vezes_gravacao(p)
            partes.append(f"↪ {p.get('nome', '?')}" + (f" ×{vezes}" if vezes > 1 else ""))
        elif p.get("acao") == "esperar":
            partes.append(f"⏱ {segundos_espera(p):g} s".replace(".", ","))
        elif "acao" in p:
            partes.append(NOMES_ACAO[p["acao"]])
        elif "tecla" in p:
            partes.append(nomes.get(p["tecla"], "Tecla"))
        else:
            partes.append("Toque")
    return " → ".join(partes)


MAX_REPETIR = 999          # um bloco ↪ Gravação roda a outra até 999 vezes seguidas
MAX_PASSOS_ABERTOS = 50000  # depois de abrir as gravações de dentro (e as repetições): mais que isso é engano


def vezes_gravacao(p):
    """Quantas vezes um bloco ↪ Gravação roda a outra (1 a MAX_REPETIR)."""
    try:
        return min(max(int(p.get("vezes", 1)), 1), MAX_REPETIR)
    except (TypeError, ValueError):
        return 1


def pausa_gravacao(p):
    """Segundos de pausa entre uma vez e outra de um bloco ↪ Gravação repetido (0 a 10 min)."""
    try:
        return min(max(float(p.get("pausa_s", 0)), 0.0), 600.0)
    except (TypeError, ValueError):
        return 0.0


def segundos_espera(p):
    """Quanto um bloco ⏱ Esperar segura o replay (0 a 10 min)."""
    try:
        return min(max(float(p.get("segundos", 1)), 0.0), 600.0)
    except (TypeError, ValueError):
        return 1.0


def rotulo_espera(ms):
    return next((r for v, r in ESPERAS if v == ms), f"{ms / 1000:g} s".replace(".", ","))


def nome_seguro(nome):
    """Nome que pode virar arquivo ou pasta no Windows."""
    nome = "".join(c for c in str(nome) if c not in '\\/:*?"<>|' and ord(c) >= 32)
    return nome.strip().strip(".").strip()[:60]


def listar_gravacoes():
    """[(pasta, [nomes das gravações])], em ordem alfabética. Cria a pasta Geral se faltar."""
    os.makedirs(os.path.join(DIR_GRAV, PASTA_PADRAO), exist_ok=True)
    pastas = []
    for pasta in sorted(os.listdir(DIR_GRAV), key=str.lower):
        caminho = os.path.join(DIR_GRAV, pasta)
        if os.path.isdir(caminho):
            nomes = [f[:-5] for f in os.listdir(caminho) if f.lower().endswith(".json")]
            pastas.append((pasta, sorted(nomes, key=str.lower)))
    return pastas


def arquivo_gravacao(pasta, nome):
    return os.path.join(DIR_GRAV, pasta, nome + ".json")


ACOES_GRAVACAO = ("replay", "usar")  # o que a tecla de uma gravação faz


def ler_gravacao(caminho):
    """{"passos": [...], "atalho": {...} ou None, "acao": "replay" ou "usar"}"""
    with open(caminho, encoding="utf-8-sig") as f:
        dados = json.load(f)
    passos = dados.get("passos") if isinstance(dados, dict) else dados
    if not (isinstance(passos, list) and all(passo_valido(p) for p in passos)
            and any("x" in p or "tecla" in p or "acao" in p for p in passos)):
        raise ValueError("não é uma gravação de passos")
    if not any(p.get("texto") is True for p in passos):
        passos.append({"texto": True})
    extra = dados if isinstance(dados, dict) else {}
    atalho = extra.get("atalho")
    acao = extra.get("acao")
    editor = extra.get("editor")
    return {"passos": passos, "atalho": atalho if atalho_valido(atalho) else None,
            "acao": acao if acao in ACOES_GRAVACAO else "replay",
            "editor": editor if isinstance(editor, dict) else None}


def ref_do_arquivo(caminho):
    """gravacoes/<pasta>/<nome>.json -> (pasta, nome)."""
    return os.path.basename(os.path.dirname(caminho)), os.path.basename(caminho)[:-5]


def expandir_passos(passos, pilha=()):
    """Troca cada passo "↪ Gravação" pelos passos daquela gravação (e as de dentro dela, até
    MAX_NIVEIS_GRAVACAO). O ponto do texto que vale é só o da gravação de fora. ValueError se uma
    gravação usada não existir mais ou se uma chamar a si mesma (direto ou por outra)."""
    saida = []
    for p in passos:
        if p.get("acao") != "gravacao":
            saida.append(p)
            continue
        ref = (str(p.get("pasta", "")), str(p.get("nome", "")))
        if ref in pilha:
            raise ValueError(f"\"{ref[1]}\" usa ela mesma como passo (" + " → ".join(n for _, n in pilha + (ref,)) + ")")
        if len(pilha) >= MAX_NIVEIS_GRAVACAO:
            raise ValueError(f"gravação dentro de gravação passou de {MAX_NIVEIS_GRAVACAO} níveis")
        try:
            filhos = ler_gravacao(arquivo_gravacao(*ref))["passos"]
        except OSError:
            raise ValueError(f"a gravação \"{ref[1]}\" (pasta {ref[0]}), usada como passo, não existe mais")
        abertos = expandir_passos([f for f in filhos if f.get("texto") is not True], pilha + (ref,))
        vezes, pausa = vezes_gravacao(p), pausa_gravacao(p)
        if len(saida) + len(abertos) * vezes > MAX_PASSOS_ABERTOS:
            raise ValueError(f"\"{ref[1]}\" repetida {vezes} vezes passa de {MAX_PASSOS_ABERTOS} passos. "
                             "Diminua as repetições.")
        for k in range(vezes):
            if k and pausa:  # pausa entre uma vez e a próxima (não depois da última)
                saida.append({"acao": "esperar", "segundos": pausa})
            saida.extend(abertos)
    return saida


def ler_passos(caminho):
    """Os passos prontos para rodar: com as gravações de dentro já abertas."""
    return expandir_passos(ler_gravacao(caminho)["passos"], (ref_do_arquivo(caminho),))


def trocar_referencias(de, para):
    """Uma gravação mudou de nome ou de pasta (ou a pasta mudou de nome): as outras que a usam como
    passo passam a apontar para o lugar novo. de/para: (pasta, nome); nome None = a pasta inteira."""
    for pasta, nomes in listar_gravacoes():
        for nome in nomes:
            caminho = arquivo_gravacao(pasta, nome)
            try:
                g = ler_gravacao(caminho)
            except (OSError, ValueError):
                continue
            mudou = False
            for p in g["passos"]:
                if p.get("acao") == "gravacao" and p.get("pasta") == de[0] and de[1] in (None, p.get("nome")):
                    p["pasta"] = para[0]
                    if de[1] is not None:
                        p["nome"] = para[1]
                    mudou = True
            if mudou:
                try:
                    escrever_passos(caminho, g["passos"], g["atalho"], g["acao"], g["editor"])
                except OSError:
                    pass


def quem_usa(refs):
    """[(nome, [gravações que a usam como passo])] para as gravações refs [(pasta, nome)]."""
    refs = {tuple(r) for r in refs}
    usos = {}
    for pasta, nomes in listar_gravacoes():
        for nome in nomes:
            if (pasta, nome) in refs:
                continue
            try:
                passos = ler_gravacao(arquivo_gravacao(pasta, nome))["passos"]
            except (OSError, ValueError):
                continue
            for p in passos:
                r = (p.get("pasta"), p.get("nome"))
                if p.get("acao") == "gravacao" and r in refs and nome not in usos.setdefault(r[1], []):
                    usos[r[1]].append(nome)
    return [(k, v) for k, v in usos.items() if v]


def escrever_passos(caminho, passos, atalho=None, acao="replay", editor=None):
    """editor: posição dos blocos no editor de blocos. Sem ele, fica o que o arquivo já tinha."""
    os.makedirs(os.path.dirname(caminho), exist_ok=True)
    if editor is None:
        try:
            with open(caminho, encoding="utf-8-sig") as f:
                antigo = json.load(f)
            editor = antigo.get("editor") if isinstance(antigo, dict) else None
        except (OSError, ValueError):
            editor = None
    dados = {"gravacao_painel_textos": 1, "passos": passos, "atalho": atalho, "acao": acao}
    if isinstance(editor, dict):
        dados["editor"] = editor
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    os.replace(tmp, caminho)


def nome_livre(pasta, base):
    """"Gravação 1", "Gravação 2"... ou "Nome (2)" se o nome já existir na pasta."""
    if base == "Gravação":
        n = 1
        while os.path.exists(arquivo_gravacao(pasta, f"Gravação {n}")):
            n += 1
        return f"Gravação {n}"
    nome, n = base, 2
    while os.path.exists(arquivo_gravacao(pasta, nome)):
        nome, n = f"{base} ({n})", n + 1
    return nome


def dar_teclas_padrao(textos):
    """Mensagens sem o campo "atalho" (arquivos antigos) ganham F1, F2... pela posição."""
    usados = {t["atalho"]["nome"] for t in textos if t.get("atalho")}
    for i, t in enumerate(textos):
        if "atalho" not in t:
            livre = i < MAX_ATALHOS and f"F{i + 1}" not in usados
            t["atalho"] = atalho_f(i + 1) if livre else None
            if livre:
                usados.add(f"F{i + 1}")
    return textos


def sugerir_teclas_acoes(dados):
    """Ações novas ganham a tecla sugerida (F11..F7) uma vez, se nenhuma mensagem ou ação já usa."""
    cfg = dados["config"]
    acoes, ja_sugeridas = cfg.get("atalhos_acoes"), cfg.get("acoes_sugeridas")
    if isinstance(acoes, dict):
        acoes = {k: a for k, a in acoes.items() if k in NOMES_ACOES and atalho_valido(a)}
        if not isinstance(ja_sugeridas, list):  # versão anterior: só existiam estas quatro
            ja_sugeridas = ["assistente", "codigo", "senha", "bio"]
    else:
        acoes, ja_sugeridas = {}, []
    usadas = {t["atalho"]["nome"] for t in dados["textos"] if t.get("atalho")} | {a["nome"] for a in acoes.values()}
    for k, n in ACOES_PADRAO.items():
        if k not in ja_sugeridas:
            if f"F{n}" not in usadas and k not in acoes:
                acoes[k] = atalho_f(n)
                usadas.add(f"F{n}")
            ja_sugeridas.append(k)
    cfg["atalhos_acoes"], cfg["acoes_sugeridas"] = acoes, list(ja_sugeridas)


def carregar():
    dados = {"config": dict(CONFIG_PADRAO), "textos": dar_teclas_padrao([dict(t) for t in TEXTOS_EXEMPLO])}
    try:
        with open(ARQUIVO, encoding="utf-8-sig") as f:  # aceita o BOM que o Bloco de Notas põe
            bruto = json.load(f)
    except FileNotFoundError:
        sugerir_teclas_acoes(dados)
        return dados
    except (OSError, ValueError) as e:
        messagebox.showwarning("textos.json", f"Não consegui ler textos.json ({e}).\nUsando valores padrão.")
        sugerir_teclas_acoes(dados)
        return dados

    if isinstance(bruto, list):  # formato antigo: lista de strings
        bruto = {"textos": bruto}
    dados["config"].update(bruto.get("config", {}))
    textos = []
    for t in bruto.get("textos", []):
        if isinstance(t, str):
            t = {"texto": t}
        if isinstance(t, dict) and str(t.get("texto", "")).strip():
            reg = {"texto": str(t["texto"]), "enter": bool(t.get("enter", False))}
            if "atalho" in t:
                reg["atalho"] = t["atalho"] if atalho_valido(t["atalho"]) else None
            textos.append(reg)
    dados["textos"] = dar_teclas_padrao(textos)
    cfg = dados["config"]
    if cfg["tema"] == "normal":  # nome antigo
        cfg["tema"] = "claro"
    if cfg["tema"] not in TEMAS:
        cfg["tema"] = "claro"
    if cfg["lado"] not in ("direita", "esquerda"):
        cfg["lado"] = "direita"
    # Versão anterior guardava um ponto só ("caixa"): vira um passo seguido do texto.
    caixa = cfg.pop("caixa", None)
    tocar = cfg.pop("tocar_caixa", True)
    if passo_valido(caixa) and not cfg.get("passos"):
        cfg["passos"] = [{"x": caixa["x"], "y": caixa["y"], "espera_ms": 0}, {"texto": True}]
        cfg["usar_passos"] = bool(tocar)
    passos = cfg.get("passos")
    cfg["passos"] = [p for p in passos if passo_valido(p)] if isinstance(passos, list) else []
    if cfg["passos"] and not any(p.get("texto") is True for p in cfg["passos"]):
        cfg["passos"].append({"texto": True})
    a = cfg.get("gravacao_ativa")
    if not (isinstance(a, list) and len(a) == 2 and all(isinstance(x, str) and x for x in a)):
        cfg["gravacao_ativa"] = None
    if not isinstance(cfg.get("pastas_fechadas"), list):
        cfg["pastas_fechadas"] = []
    senhas = cfg.get("senhas")
    cfg["senhas"] = [s for s in senhas if isinstance(s, dict) and isinstance(s.get("senha"), str)][:MAX_SENHAS] \
        if isinstance(senhas, list) else []
    contas = cfg.get("contas")
    cfg["contas"] = [{k: str(c.get(k) or "") for k in ("email", "senha", "onde", "quando", "nascimento")}
                     for c in contas if isinstance(c, dict) and (c.get("email") or c.get("senha"))] \
        if isinstance(contas, list) else []
    ocultos = cfg.get("emails_ocultos")
    cfg["emails_ocultos"] = [e for e in ocultos if isinstance(e, str)] if isinstance(ocultos, list) else []
    # 2026-12-06: as caixas passaram de nome.sobrenome@docs.scalefleet.com.br para nomesobrenome@scalefleet.com.br
    cfg["emails_ocultos"] = list(dict.fromkeys(
        e.split("@")[0].replace(".", "") + "@scalefleet.com.br" if e.lower().endswith("@docs.scalefleet.com.br") else e
        for e in cfg["emails_ocultos"]))
    if not isinstance(cfg.get("bios"), list):
        cfg["bios"] = None
    proxies = cfg.get("proxies")
    cfg["proxies"] = [p for p in proxies if isinstance(p, str) and p] if isinstance(proxies, list) else []
    fixos = proxies_fixos()  # os fixos vêm primeiro e voltam mesmo se alguém tirou do textos.json
    cfg["proxies"] = fixos + [p for p in cfg["proxies"] if p not in fixos]
    if not isinstance(cfg.get("proxy_atual"), str):
        cfg["proxy_atual"] = ""
    if not cfg.get("nucleos_4"):  # uma vez só: 2 núcleos deixavam o emulador lento com o PC sobrando
        if int(cfg.get("nucleos_emulador") or 0) == 2 and (os.cpu_count() or 0) >= 8:
            cfg["nucleos_emulador"] = 4
        cfg["nucleos_4"] = True
    leves = cfg.get("leve_android")
    cfg["leve_android"] = [a for a in leves if isinstance(a, str)] if isinstance(leves, list) else []
    sugerir_teclas_acoes(dados)
    if not cfg.get("studio_prioridade"):  # uma vez só: depois vale o que for escolhido no menu ⚙
        cfg["app_ao_ligar"] = TIKTOK_STUDIO
        cfg["studio_prioridade"] = True
    usadas = cfg.get("fotos_usadas")
    cfg["fotos_usadas"] = {str(k): str(v) for k, v in usadas.items()} if isinstance(usadas, dict) else {}
    try:
        cfg["espera_passos_ms"] = max(0, int(cfg.get("espera_passos_ms", 1000)))
    except (TypeError, ValueError):
        cfg["espera_passos_ms"] = 1000
    if cfg.get("velocidade_replay") not in [v[0] for v in VELOCIDADES]:
        cfg["velocidade_replay"] = VELOCIDADE_PADRAO
    return dados


def gravar(dados):
    tmp = ARQUIVO + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(dados, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ARQUIVO)


# ---------------------------------------------------------------- registro de erros

ARQUIVO_ERROS = os.path.join(PASTA, "erros.log")
_arquivo_falhas = None  # aberto o tempo todo para o faulthandler (quedas do próprio Python)


def registrar(texto, exc_info=None):
    """Acrescenta uma linha (e o traceback, se houver) em erros.log. Nunca levanta erro."""
    try:
        import traceback
        with open(ARQUIVO_ERROS, "a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')}  {texto}\n")
            if exc_info and exc_info[0]:
                f.write("".join(traceback.format_exception(*exc_info)))
    except Exception:
        pass


def instalar_registro_erros(root):
    """Todo erro não tratado (da janela, das threads e quedas do Python) vai para erros.log."""
    global _arquivo_falhas
    try:  # não deixa o arquivo crescer para sempre
        if os.path.getsize(ARQUIVO_ERROS) > 1_000_000:
            os.replace(ARQUIVO_ERROS, ARQUIVO_ERROS + ".antigo")
    except OSError:
        pass
    sys.excepthook = lambda *e: registrar("ERRO geral", e)
    threading.excepthook = lambda a: registrar(
        f"ERRO na thread {a.thread.name if a.thread else '?'}", (a.exc_type, a.exc_value, a.exc_traceback))
    root.report_callback_exception = lambda *e: registrar("ERRO na janela", e)
    try:
        import faulthandler
        _arquivo_falhas = open(ARQUIVO_ERROS, "a", encoding="utf-8")
        faulthandler.enable(_arquivo_falhas)
    except Exception:
        pass


def achar_adb(configurado=""):
    """O adb do Android SDK vem antes do que estiver no PATH: o emulador usa o do SDK, e dois adb de versões
    diferentes (ex.: o que vem com o scrcpy) derrubam o servidor um do outro, o que corta a gravação."""
    if configurado and os.path.isfile(configurado):
        return configurado
    candidatos = [
        os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk\platform-tools\adb.exe"),
        os.path.expanduser("~/Android/Sdk/platform-tools/adb"),
        os.path.expanduser("~/Library/Android/sdk/platform-tools/adb"),
    ]
    for raiz in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        if os.environ.get(raiz):
            candidatos.insert(0, os.path.join(os.environ[raiz], "platform-tools", "adb.exe" if WINDOWS else "adb"))
    for c in candidatos:
        if os.path.isfile(c):
            return c
    return shutil.which("adb") or "adb"


def achar_emulador(configurado="", adb=""):
    """Caminho do emulator do Android SDK, ou None."""
    if configurado and os.path.isfile(configurado):
        return configurado
    exe = "emulator.exe" if WINDOWS else "emulator"
    raizes = []
    if adb and os.path.isabs(adb):  # .../Sdk/platform-tools/adb -> .../Sdk
        raizes.append(os.path.dirname(os.path.dirname(adb)))
    raizes += [os.environ.get("ANDROID_HOME", ""), os.environ.get("ANDROID_SDK_ROOT", ""),
               os.path.expandvars(r"%LOCALAPPDATA%\Android\Sdk") if WINDOWS else "",
               os.path.expanduser("~/Android/Sdk"), os.path.expanduser("~/Library/Android/sdk")]
    for r in raizes:
        c = os.path.join(r, "emulator", exe) if r else ""
        if c and os.path.isfile(c):
            return c
    return shutil.which("emulator")


# ---------------------------------------------------------------- proxy do emulador

ARQ_PROXIES = "proxies_lista.txt"  # um proxy por linha (ip:porta, http://ip:porta ou socks5://ip:porta)


def arquivo_proxies():
    """Caminho do proxies_lista.txt: ao lado do painel ou na pasta de cima (quando roda do dist)."""
    for pasta in (PASTA, os.path.dirname(PASTA)):
        caminho = os.path.join(pasta, ARQ_PROXIES)
        if os.path.isfile(caminho):
            return caminho
    return None


ARQ_PROXIES_FIXOS = "proxies_fixos.txt"  # os proxies próprios (pagos): sempre na aba Proxies, não saem da lista


def proxies_fixos():
    """Proxies do proxies_fixos.txt (ao lado do painel ou na pasta de cima), na ordem do arquivo."""
    for pasta in (PASTA, os.path.dirname(PASTA)):
        caminho = os.path.join(pasta, ARQ_PROXIES_FIXOS)
        try:
            with open(caminho, encoding="utf-8-sig", errors="ignore") as f:
                return list(dict.fromkeys(p for p in map(proxy_http, f) if p))
        except OSError:
            continue
    return []


def ler_lista_proxies():
    """(proxies HTTP "ip:porta" do arquivo, caminho do arquivo ou None)."""
    caminho = arquivo_proxies()
    if not caminho:
        return [], None
    vistos = {}
    with open(caminho, "r", encoding="utf-8", errors="ignore") as f:
        for linha in f:
            p = proxy_http(linha)
            if p:
                vistos[p] = True
    return list(vistos), caminho


FONTES_PROXIES = (  # listas públicas de proxies HTTP grátis (texto, um ip:porta por linha)
    "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=5000&country=all&ssl=all&anonymity=all",
    "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
    "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
    "https://raw.githubusercontent.com/proxifly/free-proxy-list/main/proxies/protocols/http/data.txt",
    "https://raw.githubusercontent.com/clarketm/proxy-list/master/proxy-list-raw.txt",
)
MAX_PROXIES_ARQUIVO = 20000  # o arquivo não cresce para sempre: os HTTP mais antigos saem primeiro


SOCKS = "socks5://"  # como a lista do painel guarda um proxy SOCKS5: socks5://ip:porta[:usuário:senha]


def eh_socks(p):
    """Este proxy é SOCKS5? (só com a pasta akmgen/, que sabe falar SOCKS5)"""
    return bool(p) and p.lower().startswith(SOCKS)


def proxy_http(linha):
    """Proxy de uma linha, como "ip:porta" ou, com senha, "ip:porta:usuário:senha".
    Aceita também http://, "usuário:senha@ip:porta" e "http://usuário:senha@ip:porta", e os SOCKS5
    (socks5://ip:porta[:usuário:senha]), que voltam com o socks5:// na frente. None se a linha não servir."""
    from urllib.parse import unquote
    l = linha.strip()
    low = l.lower()
    if not l or l.startswith("#"):
        return None
    socks = ""
    if low.startswith("socks"):
        # SOCKS5 passa pela ponte do painel (o Akmgen fala SOCKS5); SOCKS4 não dá.
        if not akmgen or not low.startswith(("socks5://", "socks5h://", "socks://")):
            return None
        socks = SOCKS
        l = l.split("://", 1)[1]
        low = l.lower()
    for pref in ("http://", "https://"):
        if low.startswith(pref):
            l = l[len(pref):]
    l = l.split()[0] if l else l
    usuario = senha = ""
    if "@" in l:  # usuário:senha@ip:porta (um "@" dentro da senha não conta: o fim tem de ser ip:porta)
        cred, resto = l.rsplit("@", 1)
        fim = resto.split(":")
        if len(fim) == 2 and fim[1].isdigit() and fim[0].count(".") == 3:
            usuario, _, senha = cred.partition(":")
            usuario, senha = unquote(usuario), unquote(senha)
            l = resto
    partes = l.split(":")
    if len(partes) >= 4 and not usuario:  # ip:porta:usuário:senha
        usuario, senha, partes = partes[2], ":".join(partes[3:]), partes[:2]
    if len(partes) != 2 or not partes[1].isdigit() or partes[0].count(".") != 3:
        return None
    return socks + f"{partes[0]}:{partes[1]}" + (f":{usuario}:{senha}" if usuario else "")


def partes_proxy(p):
    """"[socks5://]ip:porta[:usuário:senha]" -> (ip, porta, usuário, senha)."""
    partes = (p[len(SOCKS):] if eh_socks(p) else p).split(":")
    return partes[0], int(partes[1]), (partes[2] if len(partes) > 2 else ""), ":".join(partes[3:])


def tem_senha(p):
    return bool(p) and bool(partes_proxy(p)[2])


def pela_ponte(p):
    """Este proxy precisa da ponte do painel? (o Android não aceita senha nem SOCKS5)"""
    return bool(p) and (tem_senha(p) or eh_socks(p))


def url_proxy(p):
    """Para o urllib: http://usuário:senha@ip:porta (a senha vai codificada). Não vale para SOCKS5."""
    from urllib.parse import quote
    ip, porta, usuario, senha = partes_proxy(p)
    cred = f"{quote(usuario, safe='')}:{quote(senha, safe='')}@" if usuario else ""
    return f"http://{cred}{ip}:{porta}"


def mostra_proxy(p):
    """Como o proxy aparece na tela e no erros.log: sem a senha."""
    if not p:
        return ""
    ip, porta, usuario, _ = partes_proxy(p)
    return f"{ip}:{porta}" + (" 🧦" if eh_socks(p) else "") + (" 🔒" if usuario else "")


DNS_EMULADOR = (("O do PC (padrão)", ""), ("Cloudflare", "1.1.1.1,1.0.0.1"), ("Google", "8.8.8.8,8.8.4.4"),
                ("Quad9", "9.9.9.9,149.112.112.112"))
PORTA_PONTE = 8899  # a ponte do painel (ver PonteProxy) escuta nesta porta


def alvo_do_pedido(metodo, alvo):
    """(site, porta) do pedido que chegou na ponte: "CONNECT site:443" ou "GET http://site/caminho"."""
    endereco = alvo.decode("utf-8", errors="replace")
    if metodo.upper() != b"CONNECT":
        endereco = endereco.split("://", 1)[-1].split("/")[0]
    if ":" in endereco:
        site, _, porta = endereco.rpartition(":")
        if porta.isdigit():
            return site, int(porta)
    return endereco, 443 if metodo.upper() == b"CONNECT" else 80


def pedido_relativo(primeira_linha):
    """"GET http://site/x HTTP/1.1" -> "GET /x HTTP/1.1": falando direto com o site, o caminho vai sem o http://."""
    partes = primeira_linha.split(b" ")
    if len(partes) >= 2 and b"://" in partes[1]:
        depois = partes[1].split(b"://", 1)[1]
        barra = depois.find(b"/")
        partes[1] = depois[barra:] if barra >= 0 else b"/"
    return b" ".join(partes)


class PonteProxy:
    """Proxy HTTP sem senha, no PC, que repassa tudo a um proxy COM senha — ou a um SOCKS5.

    O Android só aceita proxy "ip:porta" (sem usuário e senha, e nunca SOCKS). O celular usa a ponte e a
    ponte põe o Proxy-Authorization em cada pedido ao proxy de verdade; com SOCKS5 (🧦) ela abre a conexão
    pelo Akmgen e repassa os bytes. HTTPS passa por CONNECT (túnel, sem abrir nada).
    Só aceita conexões do próprio PC e de redes internas (emulador), nunca de fora."""

    def __init__(self, upstream, ip_escuta, porta=PORTA_PONTE):
        import socket
        self.upstream = upstream
        self.ip_escuta, self.porta = ip_escuta, porta
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self.sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self.sock.bind((ip_escuta, porta))
        self.sock.listen(128)
        self.ativa = True
        threading.Thread(target=self._aceitar, daemon=True, name="ponte-proxy").start()

    def trocar(self, upstream):
        self.upstream = upstream  # as próximas conexões já vão para o proxy novo

    def fechar(self):
        self.ativa = False
        try:
            self.sock.close()
        except OSError:
            pass

    def _aceitar(self):
        import ipaddress
        while self.ativa:
            try:
                cli, (origem, _) = self.sock.accept()
            except OSError:
                break
            ip = ipaddress.ip_address(origem)
            if not (ip.is_loopback or ip.is_private):
                cli.close()
                continue
            threading.Thread(target=self._atender, args=(cli,), daemon=True).start()

    def _atender(self, cli):
        import socket
        up = None
        try:
            cli.settimeout(30)
            dados = b""
            while b"\r\n\r\n" not in dados and len(dados) < 65536:
                pedaco = cli.recv(8192)
                if not pedaco:
                    return
                dados += pedaco
            cab, _, resto = dados.partition(b"\r\n\r\n")
            linhas = cab.split(b"\r\n")
            metodo, alvo = (linhas[0].split(b" ") + [b"", b""])[:2]
            ip, porta, usuario, senha = partes_proxy(self.upstream)
            auth = b"Proxy-Authorization: Basic " + base64.b64encode(f"{usuario}:{senha}".encode())
            if eh_socks(self.upstream):  # 🧦 SOCKS5: o Akmgen abre a conexão até o site
                if not akmgen:  # sem a pasta akmgen/ não há como falar SOCKS5
                    registrar("ponte: proxy SOCKS5 na lista, mas falta a pasta akmgen/")
                    cli.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                    return
                site, porta_site = alvo_do_pedido(metodo, alvo)
                try:
                    up = akmgen.conectar_socks5(ip, porta, usuario, senha, site, porta_site, timeout=20)
                except OSError as e:
                    registrar(f"ponte SOCKS5: {mostra_proxy(self.upstream)} não chegou em {site} ({e})")
                    cli.sendall(b"HTTP/1.1 502 Bad Gateway\r\n\r\n")
                    return
                if metodo.upper() == b"CONNECT":
                    cli.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
                else:  # HTTP comum: o pedido vai com o caminho relativo e sem os cabeçalhos de proxy
                    manter = [l for l in linhas[1:] if not l.lower().startswith((b"proxy-", b"connection:"))]
                    up.sendall(b"\r\n".join([pedido_relativo(linhas[0]), *manter, b"Connection: close", b"", b""]) + resto)
                cli.settimeout(None)
                up.settimeout(None)
                return self._repassar(cli, up)
            up = socket.create_connection((ip, porta), timeout=20)
            if metodo.upper() == b"CONNECT":
                up.sendall(b"CONNECT " + alvo + b" HTTP/1.1\r\nHost: " + alvo + b"\r\n" + auth + b"\r\n\r\n")
                resp = b""
                while b"\r\n\r\n" not in resp and len(resp) < 65536:
                    pedaco = up.recv(8192)
                    if not pedaco:
                        break
                    resp += pedaco
                cli.sendall(resp)  # o "200 Connection established" (ou o erro) volta para o celular
                if b" 200" not in resp.split(b"\r\n", 1)[0]:
                    return
            else:  # HTTP comum: um pedido por conexão, com a senha posta aqui
                manter = [l for l in linhas[1:] if not l.lower().startswith((b"proxy-", b"connection:"))]
                up.sendall(b"\r\n".join([linhas[0], *manter, auth, b"Connection: close", b"", b""]) + resto)
            cli.settimeout(None)
            up.settimeout(None)
            self._repassar(cli, up)
        except OSError:
            return
        finally:
            for s_ in (cli, up):
                try:
                    if s_:
                        s_.close()
                except OSError:
                    pass

    @staticmethod
    def _repassar(cli, up):
        """Leva os bytes de um lado para o outro até alguém fechar."""
        import select
        pares = {cli: up, up: cli}
        while True:
            prontos, _, erro = select.select(list(pares), [], list(pares), 300)
            if erro or not prontos:
                return
            for s_ in prontos:
                try:
                    pedaco = s_.recv(65536)
                except OSError:
                    return
                if not pedaco:
                    return
                pares[s_].sendall(pedaco)


def baixar_proxies_gratis(avisar=lambda m: None):
    """Baixa as listas de FONTES_PROXIES. Devolve a lista de "ip:porta" (sem repetir)."""
    import urllib.request
    achados = {}
    for url in FONTES_PROXIES:
        try:
            pedido = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(pedido, timeout=15) as r:
                for linha in r.read().decode(errors="ignore").splitlines():
                    p = proxy_http(linha)
                    if p:
                        achados[p] = True
            avisar(f"Baixando proxies grátis… {len(achados)} até agora.")
        except Exception as e:
            registrar(f"proxy: fonte {url.split('/')[2]} falhou ({e.__class__.__name__}: {e})")
    return list(achados)


def juntar_no_arquivo(novos):
    """Acrescenta ao proxies_lista.txt os proxies que ainda não estão lá. Devolve quantos entraram."""
    caminho = arquivo_proxies() or os.path.join(PASTA, ARQ_PROXIES)
    try:
        with open(caminho, "r", encoding="utf-8", errors="ignore") as f:
            linhas = [l.rstrip("\r\n") for l in f if l.strip()]
    except FileNotFoundError:
        linhas = []
    ja = {proxy_http(l) for l in linhas} - {None}
    entram = [p for p in novos if p not in ja]
    linhas += entram
    sobra = sum(1 for l in linhas if proxy_http(l)) - MAX_PROXIES_ARQUIVO
    if sobra > 0:  # tira os HTTP mais antigos (do começo do arquivo); socks e comentários ficam
        mantidas = []
        for l in linhas:
            if sobra > 0 and proxy_http(l):
                sobra -= 1
                continue
            mantidas.append(l)
        linhas = mantidas
    tmp = caminho + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write("\n".join(linhas) + "\n")
    os.replace(tmp, caminho)
    return len(entram)


_meu_ip = None


def meu_ip_real():
    """IP real do PC (sem proxy), consultado uma vez, para não aceitar proxy que não esconde nada."""
    global _meu_ip
    if _meu_ip is None:
        import urllib.request
        try:
            with urllib.request.urlopen("http://api.ipify.org", timeout=8) as r:
                _meu_ip = r.read(64).decode(errors="ignore").strip()
        except Exception:
            _meu_ip = ""
    return _meu_ip


def ip_pelo_proxy(proxy, timeout=6):
    """Testa o proxy pelo PC e devolve o IP público de saída, ou None se não funcionar."""
    import ipaddress
    import urllib.request
    if eh_socks(proxy):  # o urllib não fala SOCKS5: quem testa é o Akmgen
        ip = akmgen.testar_socks5(proxy, timeout=timeout) if akmgen else ""
        if not ip or ip == meu_ip_real():
            return None
        try:
            return ip if ipaddress.ip_address(ip).is_global else None
        except ValueError:
            return None
    abridor = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": url_proxy(proxy), "https": url_proxy(proxy)}))
    try:  # HTTPS: os apps (TikTok) usam HTTPS, e muito proxy grátis só passa HTTP
        with abridor.open("https://api.ipify.org", timeout=timeout) as r:
            ip = r.read(64).decode(errors="ignore").strip()
        if not ipaddress.ip_address(ip).is_global:
            return None
    except Exception:
        return None
    return ip if ip != meu_ip_real() else None


def ip_publico(proxy="", timeout=8):
    """IP com que o emulador aparece na internet: o do proxy (testado pelo PC) ou, sem proxy, o do PC."""
    import urllib.request
    if eh_socks(proxy):
        return akmgen.testar_socks5(proxy, timeout=timeout) if akmgen else ""
    abridor = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": url_proxy(proxy), "https": url_proxy(proxy)} if proxy else {}))
    try:
        with abridor.open("https://api.ipify.org", timeout=timeout) as r:
            return r.read(64).decode(errors="ignore").strip()
    except Exception:
        return ""


def testar_um_proxy(proxy, timeout=8):
    """{"ok", "ip", "ms"} de um proxy, testado pelo PC como os apps usam (HTTPS)."""
    inicio = time.monotonic()
    ip = ip_publico(proxy, timeout=timeout)
    return {"ok": bool(ip), "ip": ip, "ms": int((time.monotonic() - inicio) * 1000) if ip else None}


def testar_proxies(proxies, avisar=lambda m: None):
    """Testa vários de uma vez; os que funcionam ganham o país (até 40, pelo limite do ip-api)."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=min(30, max(1, len(proxies)))) as ex:
        res = dict(zip(proxies, ex.map(testar_um_proxy, proxies)))
    bons = [p for p, r in res.items() if r["ok"]]
    avisar(f"{len(bons)} de {len(proxies)} funcionam. Vendo o país de cada um…")
    for p in bons[:40]:
        g = geo_do_ip(res[p]["ip"], timeout=6)
        res[p]["pais"] = g.get("countryCode") or ""
        res[p]["lugar"] = ", ".join(x for x in (g.get("city"), g.get("country")) if x)
    res_t = time.time()
    for r in res.values():
        r["quando"] = res_t
    return res


def geo_do_ip(ip, timeout=8):
    """Cidade, região, país, fuso e provedor de um IP (ip-api.com; aproximado). {} se não der."""
    import urllib.request
    if not ip:
        return {}
    try:
        url = f"http://ip-api.com/json/{ip}?fields=status,country,countryCode,regionName,city,lat,lon,timezone,isp"
        with urllib.request.urlopen(url, timeout=timeout) as r:
            d = json.loads(r.read(4096).decode(errors="ignore"))
        return d if d.get("status") == "success" else {}
    except Exception:
        return {}


def imei_do_aparelho(sh):
    """IMEI pelo serviço de telefonia. Emulador sem chip (Waydroid, AVD sem rádio) não tem: devolve ""."""
    for cmd in (("service", "call", "iphonesubinfo", "1", "s16", "com.android.shell"),
                ("service", "call", "iphonesubinfo", "1")):
        saida = sh(*cmd)
        texto = "".join(re.findall(r"'([^']*)'", saida)).replace(".", "").replace(" ", "")
        if re.fullmatch(r"\d{14,16}", texto):
            return texto
    m = re.search(r"Device ID\s*=\s*(\d{14,16})", sh("dumpsys", "iphonesubinfo"))
    return m.group(1) if m else ""


def ler_aparelho(adb, proxy_painel=""):
    """Tudo da aba Status: o que o emulador diz de si (adb) e o IP/lugar com que ele aparece na internet."""
    d = {"lido_em": time.time(), "erro": ""}

    def sh(*a):
        try:
            return adb.shell(*a, timeout=10).strip()
        except AdbErro as e:
            d["erro"] = d["erro"] or str(e)
            return ""
        except Exception:
            return ""
    prop = lambda nome: sh("getprop", nome)
    d["android_id"] = sh("settings", "get", "secure", "android_id")
    if d["erro"]:  # nem respondeu: sem emulador
        return d
    d["imei"] = imei_do_aparelho(sh)
    ips = re.findall(r"inet (\d+\.\d+\.\d+\.\d+)/\d+", sh("ip", "-o", "-4", "addr", "show"))
    d["ip_local"] = ", ".join(i for i in ips if not i.startswith("127."))
    dns = [prop(f"net.dns{n}") for n in (1, 2)]
    dns = [x for x in dns if x]
    if not dns:  # Android 8+: o DNS fica no ConnectivityService
        for bloco in re.findall(r"DnsAddresses: \[([^\]]*)\]", sh("dumpsys", "connectivity")):
            dns += [x.strip().lstrip("/") for x in bloco.split(",") if x.strip()]
    d["dns"] = ", ".join(dict.fromkeys(dns))
    d["dns_privado"] = sh("settings", "get", "global", "private_dns_specifier")
    d["fingerprint"] = prop("ro.build.fingerprint")
    d["modelo"] = f"{prop('ro.product.manufacturer')} {prop('ro.product.model')}".strip()
    d["android"] = prop("ro.build.version.release")
    d["fuso"] = prop("persist.sys.timezone")
    d["idioma"] = prop("persist.sys.locale") or prop("ro.product.locale")
    px = sh("settings", "get", "global", "http_proxy")
    d["proxy_celular"] = "" if px in ("", "null", ":0") else px
    ponte = getattr(adb, "ponte", None)
    d["pela_ponte"] = bool(ponte and d["proxy_celular"] == getattr(ponte, "no_celular", None))
    if d["pela_ponte"]:
        d["proxy_celular"] = ponte.upstream  # o celular usa a ponte do painel; o proxy de verdade é este
    m = re.search(r"Location\[(\w+) (-?\d+[.,]\d+),(-?\d+[.,]\d+)", sh("dumpsys", "location"))
    d["gps"] = f"{m.group(2)}, {m.group(3)} ({m.group(1)})" if m else ""
    # Tempo ligado = uptime menos a hora em que o processo 1 (init) começou. No Waydroid o uptime é o do PC
    # (o Android roda num contêiner); no emulador comum o init começa no zero e dá o mesmo que o uptime.
    try:
        uptime, stat = sh("cat", "/proc/uptime", "/proc/1/stat").split("\n", 1)
        ticks = sh("getconf", "CLK_TCK")
        inicio = int(stat.rsplit(")", 1)[1].split()[19]) / (int(ticks) if ticks.isdigit() else 100)
        d["ligado_s"] = max(0.0, float(uptime.split()[0]) - inicio)
    except (ValueError, IndexError):
        d["ligado_s"] = None
    proxy = d["proxy_celular"] or proxy_painel
    d["ip_publico"] = ip_publico(proxy)
    d["proxy_ok"] = bool(d["ip_publico"]) if proxy else None
    d["geo"] = geo_do_ip(d["ip_publico"])
    return d


def duracao(seg):
    """3725 -> "1 h 2 min"; 50 -> "50 s"."""
    seg = int(seg or 0)
    dias, seg = divmod(seg, 86400)
    h, seg = divmod(seg, 3600)
    m, s = divmod(seg, 60)
    if dias:
        return f"{dias} d {h} h"
    if h:
        return f"{h} h {m:02d} min"
    return f"{m} min {s:02d} s" if m else f"{s} s"


MESES_INGLES = ("January", "February", "March", "April", "May", "June", "July", "August", "September",
                "October", "November", "December")


def data_ingles(dia, mes, ano):
    """Data como o TikTok mostra: "June 14, 1997" (mês pelo nome, em inglês)."""
    return f"{MESES_INGLES[mes - 1]} {dia}, {ano}"


def proxy_responde(proxy, timeout=8):
    """O proxy ainda deixa navegar? (diferente do ip_pelo_proxy, aceita proxy que não troca o IP)."""
    import urllib.request
    if eh_socks(proxy):
        return bool(akmgen and akmgen.testar_socks5(proxy, timeout=timeout))
    abridor = urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": url_proxy(proxy), "https": url_proxy(proxy)}))
    for _ in range(2):  # duas chances: proxy grátis às vezes só demora
        try:
            with abridor.open("https://api.ipify.org", timeout=timeout) as r:  # HTTPS, como os apps
                if r.read(64):
                    return True
        except Exception:
            pass
    return False


# ---------------------------------------------------------------- empresa (CNPJ)

DIR_EMPRESA = os.path.join(PASTA, "empresa")  # imagens do comprovante de CNPJ

# Leitor de texto que já vem no Windows 10/11 (Windows.Media.Ocr): lê o texto da imagem, sem internet.
OCR_PS = r'''param([string]$Caminho)
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Foundation, ContentType = WindowsRuntime]
$asTask = ([System.WindowsRuntimeSystemExtensions].GetMethods() | ? { $_.Name -eq 'AsTask' -and
  $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Esperar($op, $tipo) { $t = $asTask.MakeGenericMethod($tipo).Invoke($null, @($op)); $t.Wait(-1) | Out-Null; $t.Result }
$arq = Esperar ([Windows.Storage.StorageFile]::GetFileFromPathAsync($Caminho)) ([Windows.Storage.StorageFile])
$fluxo = Esperar ($arq.OpenAsync([Windows.Storage.FileAccessMode]::Read)) ([Windows.Storage.Streams.IRandomAccessStream])
$dec = Esperar ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($fluxo)) ([Windows.Graphics.Imaging.BitmapDecoder])
$bmp = Esperar ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
$motor = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$res = Esperar ($motor.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
$res.Lines | % { $_.Text }
'''


def ler_texto_imagem(caminho):
    """Texto da imagem por OCR. Windows: leitor nativo. Linux: Tesseract."""
    if LINUX:
        if not shutil.which("tesseract"):
            raise OSError("o Tesseract não está instalado (sudo apt install tesseract-ocr tesseract-ocr-por)")
        try:
            r = subprocess.run(["tesseract", os.path.abspath(caminho), "stdout", "-l", "por+eng"],
                               capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            raise OSError("o leitor de imagem demorou demais")
        if r.returncode != 0 and not r.stdout.strip():
            raise OSError("o Tesseract falhou: " + (r.stderr.strip().splitlines() or ["?"])[-1])
        return r.stdout
    if not WINDOWS:
        raise OSError("o leitor de imagem não é suportado neste sistema")
    script = os.path.join(tempfile.gettempdir(), "painel_ocr.ps1")
    with open(script, "w", encoding="utf-8-sig") as f:
        f.write(OCR_PS)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,
                            os.path.abspath(caminho)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=90, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise OSError("o leitor de imagem demorou demais")
    if r.returncode != 0 and not r.stdout.strip():
        raise OSError("o leitor de imagem do Windows falhou: " + (r.stderr.strip().splitlines() or ["?"])[-1])
    return r.stdout


# Igual ao OCR_PS, mas cada linha sai com a posição: "x1|y1|x2|y2|texto" (pixels da imagem).
OCR_POS_PS = OCR_PS.replace("$res.Lines | % { $_.Text }", r'''$res.Lines | % {
  $r = $_.Words | % { $_.BoundingRect }
  $x1 = ($r | % { $_.X } | Measure-Object -Minimum).Minimum
  $y1 = ($r | % { $_.Y } | Measure-Object -Minimum).Minimum
  $x2 = ($r | % { $_.X + $_.Width } | Measure-Object -Maximum).Maximum
  $y2 = ($r | % { $_.Y + $_.Height } | Measure-Object -Maximum).Maximum
  "{0}|{1}|{2}|{3}|{4}" -f [int]$x1, [int]$y1, [int]$x2, [int]$y2, $_.Text }''')


def ler_textos_com_posicao(caminho):
    """Linhas de texto da imagem com o retângulo de cada uma: [(x1, y1, x2, y2, texto)]."""
    if LINUX:
        if not shutil.which("tesseract"):
            raise OSError("o Tesseract não está instalado (sudo apt install tesseract-ocr tesseract-ocr-por)")
        try:
            r = subprocess.run(["tesseract", os.path.abspath(caminho), "stdout", "-l", "por+eng", "tsv"],
                               capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired:
            raise OSError("o leitor de imagem demorou demais")
        linhas_por_bloco = {}
        for row in r.stdout.splitlines()[1:]:
            cols = row.split("\t")
            if len(cols) < 12 or not cols[11].strip():
                continue
            bloco = (cols[1], cols[2], cols[3], cols[4])
            x, y, w, h = int(cols[6]), int(cols[7]), int(cols[8]), int(cols[9])
            linhas_por_bloco.setdefault(bloco, []).append((x, y, x + w, y + h, cols[11].strip()))
        resultado = []
        for palavras in linhas_por_bloco.values():
            x1 = min(p[0] for p in palavras)
            y1 = min(p[1] for p in palavras)
            x2 = max(p[2] for p in palavras)
            y2 = max(p[3] for p in palavras)
            texto = " ".join(p[4] for p in palavras)
            resultado.append((x1, y1, x2, y2, texto))
        return resultado
    if not WINDOWS:
        raise OSError("o leitor de imagem não é suportado neste sistema")
    script = os.path.join(tempfile.gettempdir(), "painel_ocr_pos.ps1")
    with open(script, "w", encoding="utf-8-sig") as f:
        f.write(OCR_POS_PS)
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,
                            os.path.abspath(caminho)], capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=60, creationflags=subprocess.CREATE_NO_WINDOW)
    except subprocess.TimeoutExpired:
        raise OSError("o leitor de imagem demorou demais")
    linhas = []
    for l in r.stdout.splitlines():
        partes = l.strip().split("|", 4)
        if len(partes) == 5 and all(p.lstrip("-").isdigit() for p in partes[:4]):
            linhas.append((*map(int, partes[:4]), partes[4]))
    return linhas


def cnpj_valido(d):
    """14 dígitos com os dois dígitos verificadores certos."""
    if not re.fullmatch(r"\d{14}", d) or len(set(d)) == 1:
        return False
    for n in (12, 13):
        pesos = list(range(n - 7, 1, -1)) + list(range(9, 1, -1))
        soma = sum(int(x) * w for x, w in zip(d[:n], pesos))
        if int(d[n]) != (0 if soma % 11 < 2 else 11 - soma % 11):
            return False
    return True


def achar_cnpjs(texto):
    """CNPJs válidos no texto lido da imagem (o leitor às vezes põe espaço no meio do número)."""
    achados = []
    for m in re.finditer(r"\d{2}\s?\.?\s?\d{3}\s?\.?\s?\d{3}\s?/?\s?\d{4}\s?-?\s?\d{2}", texto):
        d = re.sub(r"\D", "", m.group())
        if cnpj_valido(d) and d not in achados:
            achados.append(d)
    return achados


def formatar_cnpj(d):
    return f"{d[:2]}.{d[2:5]}.{d[5:8]}/{d[8:12]}-{d[12:]}"


def dados_do_cnpj(d, timeout=15):
    """Dados públicos do CNPJ (cadastro da Receita, pela BrasilAPI): [(rótulo, valor)].
    Levanta OSError sem internet ou se o CNPJ não existir."""
    import urllib.request
    import urllib.error
    try:
        pedido = urllib.request.Request(f"https://brasilapi.com.br/api/cnpj/v1/{d}",
                                        headers={"User-Agent": "PainelAcessivel/1.0", "Accept": "application/json"})
        with urllib.request.urlopen(pedido, timeout=timeout) as r:
            x = json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        raise OSError("CNPJ não encontrado na Receita" if e.code == 404 else f"a consulta respondeu {e.code}")
    except (urllib.error.URLError, OSError, ValueError) as e:
        raise OSError(f"sem internet para consultar o CNPJ ({getattr(e, 'reason', e)})")

    def junta(*partes, sep=", "):
        return sep.join(str(p).strip() for p in partes if p and str(p).strip())
    cep = re.sub(r"\D", "", str(x.get("cep") or ""))
    tel = re.sub(r"\D", "", str(x.get("ddd_telefone_1") or ""))
    abertura = str(x.get("data_inicio_atividade") or "")
    if re.fullmatch(r"\d{4}-\d\d-\d\d", abertura):
        abertura = "/".join(reversed(abertura.split("-")))
    campos = [("CNPJ", formatar_cnpj(d)), ("Razão social", x.get("razao_social")),
              ("Nome fantasia", x.get("nome_fantasia")),
              ("Endereço", junta(junta(x.get("descricao_tipo_de_logradouro"), x.get("logradouro"), sep=" "),
                                 x.get("numero"), x.get("complemento"))),
              ("Bairro", x.get("bairro")), ("Cidade", junta(x.get("municipio"), x.get("uf"), sep=" - ")),
              ("CEP", f"{cep[:5]}-{cep[5:]}" if len(cep) == 8 else cep),
              ("Telefone", f"({tel[:2]}) {tel[2:]}" if len(tel) >= 10 else tel), ("E-mail", x.get("email")),
              ("Abertura", abertura), ("Situação", x.get("descricao_situacao_cadastral")),
              ("Atividade", x.get("cnae_fiscal_descricao"))]
    return [(k, str(v).strip()) for k, v in campos if v and str(v).strip()]


def internet_no_pc(timeout=6):
    import urllib.request
    try:
        with urllib.request.urlopen("http://api.ipify.org", timeout=timeout) as r:
            return bool(r.read(64))
    except Exception:
        return False


# ---------------------------------------------------------------- emulador leve

# Ajustes do config.ini do aparelho virtual (o painel aplica antes de ligar, se "emulador_leve").
# A resolução fica como está: as gravações guardam toques em pixels da tela.
CONFIG_LEVE = {
    # Câmera simulada (leve). Sem câmera nenhuma ("none") a verificação de segurança do TikTok, que procura a
    # câmera, pode ficar em branco. A "virtualscene" (cena 3D) é a que pesava.
    "hw.camera.back": "emulated", "hw.camera.front": "emulated",
    "hw.audioInput": "no", "hw.gps": "no", "hw.gyroscope": "no",
    "hw.sensors.light": "no", "hw.sensors.magnetic_field": "no", "hw.sensors.pressure": "no",
    "hw.sensors.proximity": "no",
    "showDeviceFrame": "no",
    "fastboot.forceColdBoot": "no", "fastboot.forceFastBoot": "yes",  # Quick Boot: liga em segundos
    "vm.heapSize": "384",
}
# Apps do Google que ninguém usa no emulador: desativados (não apagados) na primeira vez que ele liga.
# Para reativar um: adb shell pm enable <pacote>
APPS_PESADOS = (
    "com.google.android.youtube", "com.google.android.gm", "com.google.android.apps.maps",
    "com.google.android.apps.youtube.music", "com.google.android.apps.messaging", "com.google.android.calendar",
    "com.google.android.apps.docs", "com.google.android.apps.wellbeing", "com.google.android.googlequicksearchbox",
    "com.google.android.apps.restore", "com.google.android.projection.gearhead", "com.google.android.apps.safetyhub",
    # desde 04/12/2026: rodam sozinhos em segundo plano e gastam CPU à toa
    "com.google.android.as", "com.google.android.as.oss", "com.google.android.apps.accessibility.voiceaccess",
    "com.google.android.marvin.talkback", "com.google.android.glasses.core", "com.google.android.feedback",
    "com.google.android.tts", "com.google.android.printservice.recommendation", "com.google.android.deskclock",
    # desde 07/12/2026: abriam sozinhos ao ligar (Fotos, Telefone) e a memória do Android ficava quase cheia
    # (143 MB livres de 4 GB, o kcompactd gastando quase um núcleo). O Chrome fica: é o plano B da verificação.
    "com.google.android.apps.photos", "com.google.android.dialer", "com.google.android.contacts",
    "com.google.android.healthconnect.controller", "com.google.android.settings.intelligence",
    "com.google.android.accessibility.switchaccess", "com.google.android.apps.wallpaper",
    "com.google.android.markup",
)
# Apps que uma versão anterior desligou e precisam ficar ligados: a Play Store (desligada na VERSAO_LEVE 2)
# fornece serviços que a verificação de segurança do TikTok pode usar; sem ela a página ficou em branco.
APPS_RELIGAR = ("com.android.vending", "org.lineageos.jelly")
# Ajustes globais do Android que tiram trabalho de fundo (Bluetooth e buscas de Wi-Fi/Bluetooth).
# Só as animações de janela (window e transition). A de animador (animator_duration_scale) fica no padrão:
# com ela em 0 o TikTok entra em "reduzir movimento" e páginas (verificação de segurança) não abrem.
AJUSTES_LEVES = (("bluetooth_on", "0"), ("ble_scan_always_enabled", "0"), ("wifi_scan_always_enabled", "0"),
                 ("window_animation_scale", "0"), ("transition_animation_scale", "0"),
                 ("activity_manager_constants", "max_cached_processes=8"),
                 # dados móveis ligados junto com o Wi-Fi e sugestões de redes: trabalho de rede à toa
                 ("mobile_data_always_on", "0"), ("network_recommendations_enabled", "0"))
# Sobe quando APPS_PESADOS ou AJUSTES_LEVES mudam: os aparelhos já deixados leves recebem a lista nova.
VERSAO_LEVE = 6


def ajustar_config_ini(caminho, valores):
    """Troca/acrescenta chaves no config.ini do aparelho. Guarda o original uma vez (config.ini.antes-leve).
    Devolve True se mudou algo."""
    with open(caminho, "r", encoding="utf-8", errors="replace") as f:
        linhas = f.read().splitlines()
    faltam, mudou, novas = dict(valores), False, []
    for l in linhas:
        chave = l.split("=", 1)[0].strip()
        if chave in faltam:
            nova = f"{chave}={faltam.pop(chave)}"
            mudou |= nova != l
            l = nova
        novas.append(l)
    if faltam:
        novas += [f"{k}={v}" for k, v in faltam.items()]
        mudou = True
    if mudou:
        copia = caminho + ".antes-leve"
        if not os.path.exists(copia):
            shutil.copy2(caminho, copia)
        with open(caminho, "w", encoding="utf-8") as f:
            f.write("\n".join(novas) + "\n")
    return mudou


# ---------------------------------------------------------------- adb

class AdbErro(Exception):
    pass


class Adb:
    """Executa comandos adb numa thread própria, em ordem, sem travar a janela."""

    def __init__(self, cfg, ui):
        self.cfg = cfg
        self.ui = ui  # fila de mensagens para a janela
        self.caminho = achar_adb(cfg.get("adb", ""))
        if akmgen:
            akmgen.definir_adb(self.caminho)  # o Akmgen fala com o celular pelo mesmo adb do painel
        self.bateria = None  # akmgen.Bateria: a bateria simulada, quando está ligada
        self.acelerometro = None  # akmgen.Acelerometro: a tremida de mão, quando está ligada
        self.waydroid = bool(LINUX and wd and wd.instalado())  # Linux: o "emulador" é o Waydroid
        self.serial_wd = None  # "IP:5555" do Waydroid quando ligado
        self.adbkb_ativo = False
        self._sem_wl_copy = bool(LINUX and wd and not shutil.which("wl-copy"))
        self._texto_fallback = None  # texto para digitar via input text quando wl-copy não está instalado
        self.parar = threading.Event()  # interrompe o replay dos passos
        self.fila_cmd = queue.Queue()
        self.codigos = queue.Queue()  # código do e-mail que a pessoa põe na caixinha do painel (login)
        self.ponte = None  # PonteProxy, quando o proxy em uso tem usuário e senha
        threading.Thread(target=self._loop, daemon=True).start()

    def avisar(self, msg, erro=False):
        self.ui.put(("status", msg, erro))

    def agendar(self, func, *args):
        self.fila_cmd.put((func, args))

    def _loop(self):
        while True:
            func, args = self.fila_cmd.get()
            try:
                func(*args)
            except AdbErro as e:
                self.avisar(str(e), erro=True)
                self.ui.put(("tarefa_falhou", str(e)))
            except Exception as e:  # nunca deixar a thread morrer
                registrar(f"ERRO no adb ({getattr(func, '__name__', func)})", sys.exc_info())
                self.avisar(f"Erro inesperado: {e} (detalhes em erros.log)", erro=True)
                self.ui.put(("tarefa_falhou", str(e)))

    def _rodar(self, args, timeout=15):
        flags = subprocess.CREATE_NO_WINDOW if WINDOWS else 0
        try:
            r = subprocess.run([self.caminho] + args, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout,
                               creationflags=flags)
        except FileNotFoundError:
            raise AdbErro("adb não encontrado. Instale o Android platform-tools "
                          "ou preencha \"adb\" no textos.json.")
        except subprocess.TimeoutExpired:
            raise AdbErro("O adb não respondeu a tempo.")
        if r.returncode != 0:
            raise AdbErro((r.stderr or r.stdout).strip() or "Falha no adb.")
        return r.stdout

    _serial_guardado = (None, 0.0)  # (serial, quando): poupa um "adb devices" antes de cada comando

    def _serial(self, novo=False):
        if self.cfg.get("serial"):
            return self.cfg["serial"]
        serial, quando = self._serial_guardado
        if serial and not novo and time.monotonic() - quando < 30:
            return serial
        saida = self._rodar(["devices"])
        devs = [l.split("\t")[0] for l in saida.splitlines()[1:] if l.strip().endswith("\tdevice")]
        if not devs and self.waydroid and self.conectar_waydroid():
            saida = self._rodar(["devices"])
            devs = [l.split("\t")[0] for l in saida.splitlines()[1:] if l.strip().endswith("\tdevice")]
        if not devs:
            self._serial_guardado = (None, 0.0)
            raise AdbErro("Nenhum emulador conectado. Ligue o emulador e tente de novo.")
        emuladores = [d for d in devs if d.startswith("emulator-") or d == self.serial_wd]
        self._serial_guardado = ((emuladores or devs)[0], time.monotonic())
        return self._serial_guardado[0]

    def shell(self, *args, timeout=15):
        try:
            return self._rodar(["-s", self._serial(), "shell", *args], timeout=timeout)
        except AdbErro as e:
            if not re.search(r"not found|offline|no devices", str(e), re.I) or self.cfg.get("serial"):
                raise
            # o emulador guardado sumiu (reiniciou ou trocou): pergunta de novo e tenta uma vez
            return self._rodar(["-s", self._serial(novo=True), "shell", *args], timeout=timeout)

    def tecla(self, codigo):
        self.shell("input", "keyevent", str(codigo))

    # --- passos gravados (toques no emulador antes e depois do texto)

    def _espera_minima(self):
        return max(ESPERA_MIN_MS, int(self.cfg.get("espera_passos_ms", 1000)))

    def _esperar(self, passo):
        ms = int(passo.get("espera_ms", 0))
        chave = self.cfg.get("velocidade_replay", VELOCIDADE_PADRAO)
        _, _, fator, maior = next((v for v in VELOCIDADES if v[0] == chave), VELOCIDADES[1])
        if fator:  # o tempo da gravação (ou a metade), sem pausas enormes (a pessoa foi buscar algo)
            espera = min(max(int(ms * fator), ESPERA_MIN_MS), maior)
        else:  # rápido: a gravação guarda o tempo real; a espera mínima deixa o replay mais calmo
            minimo = self._espera_minima()
            espera = min(max(ms, minimo), max(ESPERA_MAX_MS, minimo))
        self.parar.wait(espera / 1000)  # acorda se pedir para parar

    # Janelas que aparecem por cima sozinhas (escolher conta do Google, permissão…): no replay elas
    # "roubam" os toques que eram para o app. Se o toque gravado não foi nelas, o replay fecha (Voltar).
    PACOTES_INTRUSOS = ("com.google.android.gms", "com.android.credentialmanager",
                        "com.google.android.permissioncontroller", "com.android.permissioncontroller",
                        "com.google.android.gsf")

    def _app_em_foco(self):
        try:
            m = re.search(r"mCurrentFocus=Window\{\S+ \S+ ([\w.]+)", self.shell("dumpsys", "window", timeout=8))
        except AdbErro:
            return ""
        return m.group(1) if m else ""

    def _preparar_toque(self, passo):
        """Antes de um toque do replay: tira janela intrometida e espera o app certo aparecer."""
        esperado = passo.get("app", "")
        prazo = time.monotonic() + 10
        fechou = 0
        while not self.parar.is_set():
            app = self._app_em_foco()
            if not app or app == esperado:
                return
            if app in self.PACOTES_INTRUSOS and fechou < 3:
                fechou += 1
                if self._fechar_intrusa(app):
                    registrar(f"replay: fechei uma janela por cima ({app})")
                    self.ui.put(("status", "Apareceu uma janela por cima (Google/permissão): fechei e continuei.",
                                 False))
                self.parar.wait(1.5)
                continue
            if not esperado or time.monotonic() > prazo:
                return  # gravação antiga (sem o app) ou o app não veio: toca assim mesmo
            self.parar.wait(0.7)  # o app ainda está abrindo

    FECHAR_INTRUSA = ("close", "fechar", "cancel", "cancelar", "not now", "agora nao", "no thanks",
                      "nao, obrigado", "don't allow", "nao permitir", "deny", "negar", "dismiss", "dispensar")

    def _fechar_intrusa(self, app):
        """Toca no X/Fechar da própria janela. Nunca usa Voltar às cegas: se a janela já tiver sumido,
        o Voltar cairia no app e desandaria o resto do replay (ex.: voltar uma tela a mais no TikTok)."""
        nos = [n for n in self.ler_tela() if n.get("package") == app]
        if not nos:
            return False  # já fechou sozinha
        alvo = self._achar(nos, *self.FECHAR_INTRUSA)
        if alvo:
            self._tocar(alvo)
            return True
        if app == self._app_em_foco():  # sem botão de fechar, e ela continua na frente: aí sim Voltar
            self.tecla(4)
            return True
        return False

    def _executar(self, passos, esperar_primeiro):
        # botões do painel: quem faz é o painel (só a pausa ⏱ Esperar fica aqui, junto dos toques)
        passos = [p for p in passos if "acao" not in p or p["acao"] == "esperar"]
        for n, passo in enumerate(passos):
            if passo.get("acao") == "esperar":
                self.parar.wait(segundos_espera(passo))
                if self.parar.is_set():
                    return
                continue
            if n or esperar_primeiro:
                self._esperar(passo)
            if self.parar.is_set():
                return
            self._preparar_toque(passo)
            if self.parar.is_set():
                return
            if "tecla" in passo:
                self.tecla(passo["tecla"])
            else:
                self.shell("input", "tap", str(passo["x"]), str(passo["y"]))

    def antes_do_texto(self, passos):
        """Faz os passos até a caixa de texto e espera ela abrir."""
        antes = dividir_passos(passos)[0]
        if antes:
            self._executar(antes, esperar_primeiro=False)
            espera = max(int(self.cfg.get("atraso_toque_ms", 500)), self._espera_minima())
            self.parar.wait(espera / 1000)

    def depois_do_texto(self, passos):
        self._executar(dividir_passos(passos)[1], esperar_primeiro=True)

    def repetir_passos(self, passos):
        """Replay da gravação inteira, sem enviar texto."""
        self.parar.clear()
        try:
            self._executar([p for p in passos if p.get("texto") is not True], esperar_primeiro=False)
        finally:
            self.ui.put(("replay_fim", self.parar.is_set()))

    def testar_passos(self, passos):
        self.parar.clear()
        self.antes_do_texto(passos)
        n = len(dividir_passos(passos)[0])
        self.avisar(f"Fiz {n} passo{'s' if n != 1 else ''} até a caixa (sem enviar texto).")

    # --- gravar: escuta os toques de verdade na tela do emulador

    def _tamanho(self):
        saida = self.shell("wm", "size")
        tamanhos = dict(re.findall(r"(Physical|Override) size: (\d+x\d+)", saida))
        return tuple(map(int, (tamanhos.get("Override") or tamanhos["Physical"]).split("x")))

    def _rotacao(self):
        m = re.search(r"mCurrentRotation=ROTATION_(\d+)", self.shell("dumpsys", "window", "displays"))
        return (int(m.group(1)) // 90) if m else 0

    def _telas_toque(self):
        """Valor máximo de X e Y de cada tela de toque: {"/dev/input/eventN": {"X": max, "Y": max}}."""
        telas, atual = {}, None
        for linha in self.shell("getevent", "-lp").splitlines():
            m = re.match(r"add device \d+: (\S+)", linha)
            if m:
                atual = m.group(1)
                continue
            m = re.search(r"ABS_MT_POSITION_([XY])\s*: .*max (\d+)", linha)
            if m and atual:
                telas.setdefault(atual, {})[m.group(1)] = int(m.group(2))
        return {d: v for d, v in telas.items() if len(v) == 2}

    def _ultimas_posicoes(self):
        """Última posição tocada de cada tela, segundo o Android: {"/dev/input/eventN": {"X": .., "Y": ..}}."""
        try:
            saida = self.shell("dumpsys", "input")
        except AdbErro:
            return {}
        pos, atual = {}, None
        for linha in saida.splitlines():
            m = re.search(r"Path: (/dev/input/\S+)", linha)
            if m:
                atual = m.group(1)
                continue
            m = re.search(r"AbsState:.*ABS_MT_POSITION_X=(-?\d+), ABS_MT_POSITION_Y=(-?\d+)", linha)
            if m and atual:
                pos[atual] = {"X": int(m.group(1)), "Y": int(m.group(2))}
        return pos

    def gravar_toques(self, parar):
        """Roda numa thread própria até `parar` ser ligado. Manda para a janela:
        ("grav_pronto",), ("grav_toque", x, y, t), ("grav_tecla", codigo, t) e ("grav_erro", msg).
        Se a ligação com o emulador cair no meio (adb reiniciado, emulador lento), reconecta sozinha e
        continua: os passos já gravados ficam na janela."""
        try:
            serial = self._serial()
            telas = self._telas_toque()
            if not telas:  # Waydroid (mouse vira toque): lê os toques pelo Android, não pela tela
                return self._gravar_por_dumpsys(parar)
            larg, alt = self._tamanho()
            rot = [self._rotacao()]
        except (AdbErro, KeyError, ValueError, OSError) as e:
            if not parar.is_set():
                self.ui.put(("grav_erro", f"Não consegui gravar: {e}"))
            return

        def vigiar_rotacao():  # o jogo pode virar a tela no meio da gravação
            while not parar.wait(0.4):
                try:
                    rot[0] = self._rotacao()
                except Exception:
                    pass
        threading.Thread(target=vigiar_rotacao, daemon=True).start()

        flags = subprocess.CREATE_NO_WINDOW if WINDOWS else 0
        avisou, quedas = False, 0
        while not parar.is_set():
            try:
                if quedas:
                    serial = self._serial(novo=True)
                proc = subprocess.Popen([self.caminho, "-s", serial, "shell", "getevent", "-l"],
                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True,
                                        encoding="utf-8", errors="replace", creationflags=flags)
            except (AdbErro, OSError):
                proc = None
            if proc is not None:
                parar.proc = proc
                if parar.is_set():
                    proc.kill()
                    return
                # Começa da última posição conhecida: se o toque cair no mesmo ponto do anterior,
                # o Android não manda a posição de novo, só o "encostou".
                try:
                    ultimas = self._ultimas_posicoes()
                except Exception:
                    ultimas = {}
                pos = {d: dict(ultimas.get(d, {"X": None, "Y": None})) for d in telas}
                encostou = set()
                app_do_toque = ""
                try:
                    for linha in proc.stdout:
                        if not avisou:  # o getevent respondeu: já está escutando a tela
                            avisou = True
                            time.sleep(0.2)
                            self.ui.put(("grav_pronto",))
                        elif quedas:
                            quedas = 0
                            self.ui.put(("status", "Gravação reconectada: pode continuar.", False))
                        partes = linha.replace(":", " ").split()
                        if len(partes) < 4:
                            continue
                        dev, tipo, codigo, valor = partes[0], partes[1], partes[2], partes[3]
                        if tipo == "EV_KEY" and valor == "DOWN" and codigo in TECLAS_GRAVAVEIS:
                            self.ui.put(("grav_tecla", TECLAS_GRAVAVEIS[codigo], time.monotonic()))
                            continue
                        if dev not in telas:
                            continue
                        if codigo in ("ABS_MT_POSITION_X", "ABS_MT_POSITION_Y"):
                            pos[dev][codigo[-1]] = int(valor, 16)
                        elif codigo == "ABS_MT_TRACKING_ID" and valor != "ffffffff":
                            if dev not in encostou:  # em que app o dedo encostou (antes do toque fazer efeito)
                                app_do_toque = self._app_em_foco()
                            encostou.add(dev)
                        elif codigo == "SYN_REPORT" and dev in encostou:
                            encostou.discard(dev)
                            if None in pos[dev].values():
                                self.ui.put(("status", "Não peguei a posição desse toque. Toque de novo.", True))
                                continue
                            # Posição na orientação natural da tela (em pé)...
                            nx = round(pos[dev]["X"] * (larg - 1) / max(1, telas[dev]["X"]))
                            ny = round(pos[dev]["Y"] * (alt - 1) / max(1, telas[dev]["Y"]))
                            # ...girada para a orientação atual, que é a que o "input tap" usa.
                            x, y = {0: (nx, ny), 1: (ny, larg - 1 - nx), 2: (larg - 1 - nx, alt - 1 - ny),
                                    3: (alt - 1 - ny, nx)}[rot[0]]
                            self.ui.put(("grav_toque", x, y, time.monotonic(), app_do_toque))
                finally:
                    proc.kill()
            if parar.is_set():
                return
            quedas += 1
            if quedas > 20:  # ~1 minuto sem conseguir ligar de novo
                parar.set()
                self.ui.put(("grav_erro", "A conexão com o emulador caiu e não voltou. Salve o que já "
                                          "foi gravado (dê um nome) e continue numa gravação nova."))
                return
            if quedas == 1:
                registrar("gravação: a ligação com o emulador caiu; reconectando")
                self.ui.put(("status", "A ligação com o emulador caiu: reconectando a gravação… "
                                       "espere um instante antes de tocar.", True))
            parar.wait(3)

    _RE_TOQUE = re.compile(r"MotionEvent\(.*?action=DOWN\b.*?pointers=\[0: \((-?[\d.]+), (-?[\d.]+)\)")
    _RE_TECLA = re.compile(r"KeyEvent\(.*?action=DOWN\b.*?keyCode=(?:\w+\()?(\d+)")

    def _eventos_recentes(self):
        """Últimos eventos que o Android entregou (dumpsys input → RecentQueue), do mais velho ao mais novo:
        [(identidade, ("toque", x, y) ou ("tecla", codigo))]."""
        saida = self.shell("dumpsys", "input", timeout=10)
        eventos, dentro = [], False
        for linha in saida.splitlines():
            if "RecentQueue" in linha:
                dentro = True
                continue
            if dentro and not re.match(r"\s+(MotionEvent|KeyEvent|\w+Event)\(", linha):
                if linha.strip():
                    dentro = False
                continue
            if not dentro:
                continue
            ident = re.sub(r",?\s*age=[\d.]+\s*m?s", "", linha.strip())
            m = self._RE_TOQUE.search(linha)
            if m:
                eventos.append((ident, ("toque", round(float(m.group(1))), round(float(m.group(2))))))
                continue
            m = self._RE_TECLA.search(linha)
            if m and int(m.group(1)) in TECLAS_GRAVAVEIS.values():
                eventos.append((ident, ("tecla", int(m.group(1)))))
        return eventos

    def _gravar_por_dumpsys(self, parar):
        """Gravação para o Waydroid: o getevent não enxerga o mouse/toque dele, então pergunta ao Android,
        várias vezes por segundo, quais toques ele recebeu. As posições já vêm na orientação atual da tela."""
        try:
            vistos = {i for i, _ in self._eventos_recentes()}
        except AdbErro as e:
            if not parar.is_set():
                self.ui.put(("grav_erro", f"Não consegui gravar: {e}"))
            return
        self.ui.put(("grav_pronto",))
        falhas = 0
        while not parar.wait(0.3):
            try:
                eventos = self._eventos_recentes()
                falhas = 0
            except AdbErro:
                falhas += 1
                if falhas >= 5:
                    parar.set()
                    self.ui.put(("grav_erro", "A conexão com o emulador caiu durante a gravação."))
                    return
                continue
            for ident, ev in eventos:
                if ident in vistos:
                    continue
                vistos.add(ident)
                if ev[0] == "toque":
                    self.ui.put(("grav_toque", ev[1], ev[2], time.monotonic()))
                else:
                    self.ui.put(("grav_tecla", ev[1], time.monotonic()))
            if len(vistos) > 500:  # a fila do Android guarda só os últimos eventos
                vistos = {i for i, _ in eventos}

    # --- ações (rodam na thread do adb)

    def colar(self, enter, atraso_s, resumo, passos=None):
        self.parar.clear()
        inicio = time.monotonic()
        self.antes_do_texto(passos)  # esse tempo já conta para a área de transferência sincronizar
        time.sleep(max(0, atraso_s - (time.monotonic() - inicio)))
        fallback = getattr(self, "_texto_fallback", None)
        if fallback:
            self._texto_fallback = None
            self.shell("input", "text", self._texto_shell(self._sem_acento(fallback)))
        else:
            self.tecla(KEYCODE_PASTE)
        if enter:
            time.sleep(0.2)
            self.tecla(KEYCODE_ENTER)
        self.depois_do_texto(passos)
        self.ui.put(("enviado", resumo))

    def digitar(self, texto, enter, resumo, passos=None):
        self.parar.clear()
        if not self.adbkb_ativo:
            self.ativar_adbkeyboard()
        self.antes_do_texto(passos)
        b64 = base64.b64encode(texto.encode("utf-8")).decode("ascii")
        self.shell("am", "broadcast", "-a", "ADB_INPUT_B64", "--es", "msg", b64)
        if enter:
            time.sleep(0.2)
            self.tecla(KEYCODE_ENTER)
        self.depois_do_texto(passos)
        self.ui.put(("enviado", resumo))

    def ativar_adbkeyboard(self):
        pacotes = self.shell("pm", "list", "packages", "com.android.adbkeyboard")
        if "com.android.adbkeyboard" not in pacotes:
            self.ui.put(("voltar_colar",))
            raise AdbErro("ADBKeyBoard não está instalado no emulador. "
                          "Voltei para o modo Colar. Veja o README.")
        atual = self.shell("settings", "get", "secure", "default_input_method").strip()
        if atual and atual != "null" and atual != IME_ADBKB:
            self.cfg["ime_anterior"] = atual
            self.ui.put(("salvar",))
        self.shell("ime", "enable", IME_ADBKB)
        self.shell("ime", "set", IME_ADBKB)
        self.adbkb_ativo = True

    def ativar_digitar(self):
        self.ativar_adbkeyboard()
        self.avisar("Modo Digitar ativo (teclado ADBKeyBoard).")

    def restaurar_teclado(self, timeout=15):
        self.adbkb_ativo = False
        anterior = self.cfg.get("ime_anterior")
        if anterior:
            self.shell("ime", "set", anterior, timeout=timeout)

    # --- ligar o emulador do Android Studio

    def _emuladores_adb(self):
        """Emuladores que o adb vê, com o estado: {"emulator-5554": "device" ou "offline"}."""
        saida = self._rodar(["devices"])
        return dict(l.split("\t")[:2] for l in saida.splitlines()[1:]
                    if (l.startswith("emulator-") or (self.serial_wd and l.startswith(self.serial_wd + "\t")))
                    and "\t" in l)

    # --- Waydroid (Linux)

    def conectar_waydroid(self, st=None):
        """Se o Waydroid estiver ligado, conecta o adb nele. Devolve True se ficou conectado."""
        alvo = wd.serial(st)
        if not alvo:
            return False
        self.serial_wd = alvo
        try:
            for l in self._rodar(["devices"], timeout=10).splitlines()[1:]:
                if l.startswith(alvo + "\t"):
                    if l.endswith("\tdevice"):
                        return True
                    self._rodar(["disconnect", alvo], timeout=10)  # "offline": reconecta do zero
        except AdbErro:
            pass
        ok = wd.conectar(self.caminho, alvo)
        if ok:
            self._serial_guardado = (None, 0.0)
            registrar(f"adb conectado ao Waydroid ({alvo})")
        return ok

    def vigiar_waydroid(self):
        """Chamado de tempos em tempos: diz se o Waydroid está ligado e mantém o adb conectado."""
        st = wd.status()
        if not wd.ligado(st):
            return False
        self.conectar_waydroid(st)
        # Sessão X11: sem o Weston aberto não há janela; o botão Ligar emulador reabre.
        return not wd.sessao_x11() or wd.weston_vivo()

    def _ajustar_tela_waydroid(self, serial):
        """Tela de 1080×2400 (a das gravações), em pé, como no emulador do Windows."""
        if not self.cfg.get("tela_fixa", True):
            return
        larg, alt = wd.TELA
        for cmd in (["wm", "size", f"{larg}x{alt}"], ["wm", "density", str(wd.DENSIDADE)],
                    ["settings", "put", "system", "accelerometer_rotation", "0"],
                    ["settings", "put", "system", "user_rotation", "0"]):
            try:
                self._rodar(["-s", serial, "shell", *cmd], timeout=10)
            except AdbErro as e:
                registrar(f"Waydroid: não consegui {' '.join(cmd)} ({e})")

    def _pasta_akmgen(self):
        """Pasta dos scripts do Waydroid (fingerprint, bateria...): cfg "pasta_akmgen" ou ~/Documentos/Akmgen."""
        pasta = os.path.expanduser(self.cfg.get("pasta_akmgen") or "~/Documentos/Akmgen")
        return pasta if os.path.isdir(pasta) else ""

    def _akmgen_antes(self):
        """Waydroid desligado, antes de abrir (uma senha só, pelo pkexec):
        - aparelho novo (akmgen_aparelho): aplicar-agora.sh sorteia fingerprint, serial, Android ID e DNS, limpa os
          dados do TikTok e reinicia o container (o waydroid-net.sh sorteia o MAC e liga o proxy rotativo);
        - proxy rotativo (akmgen_proxy): desligado, para o redsocks do Akmgen (internet direta ou o proxy do painel);
          ligado e parado, liga de novo."""
        pasta = self._pasta_akmgen()
        if not pasta or not self.cfg.get("akmgen_ao_ligar", True):
            return
        script = os.path.join(pasta, "aplicar-agora.sh")
        aparelho = self.cfg.get("akmgen_aparelho", True) and os.path.isfile(script)
        proxy = "/usr/local/sbin/waydroid-proxy"
        rodando = os.path.exists("/run/waydroid-redsocks.pid")
        acao_proxy = ""
        if os.path.isfile(proxy):
            if not self.cfg.get("akmgen_proxy", True) and (aparelho or rodando):
                acao_proxy = "stop"
            elif self.cfg.get("akmgen_proxy", True) and not aparelho and not rodando:
                acao_proxy = "start"
        if not aparelho and not acao_proxy:
            return
        passos = (['bash "$1"'] if aparelho else []) + ([f'"$2" {acao_proxy} >/dev/null 2>&1; true'] if acao_proxy else [])
        o_que = ["aparelho novo"] * aparelho + (["proxy rotativo " + ("desligado" if acao_proxy == "stop" else "ligado")]
                                                 if acao_proxy else [])
        self.avisar(f"Akmgen: {' e '.join(o_que)}… digite a senha se pedir.")
        try:
            r = subprocess.run(["pkexec", "bash", "-c", " && ".join(passos), "akmgen", script, proxy],
                               capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.TimeoutExpired) as e:
            registrar(f"Akmgen: não rodou ({e})")
            return self.avisar("Não consegui rodar os scripts do Akmgen. Ligando assim mesmo.", True)
        if r.returncode in (126, 127):  # senha cancelada
            registrar("Akmgen: cancelado na senha")
            return self.avisar("Senha cancelada: ligando sem os scripts do Akmgen.", True)
        if r.returncode:
            registrar(f"Akmgen: saiu com {r.returncode}: {(r.stderr or r.stdout)[-300:]}")
            return self.avisar("Os scripts do Akmgen deram erro (veja o erros.log). Ligando mesmo assim.", True)
        # o modelo final só se sabe depois: o waydroid-fingerprint.service sorteia de novo quando o container sobe
        registrar(f"Akmgen: {', '.join(o_que)}")
        self.avisar(f"Akmgen: {' e '.join(o_que)}. Ligando o Waydroid…")

    def _akmgen_depois(self, serial):
        """Android ligado: os ajustes leves do waydroid-rapido.sh (menos a resolução: o painel usa a 1080×2400
        das gravações) e o simulador de bateria (waydroid-bateria.sh, em segundo plano)."""
        pasta = self._pasta_akmgen()
        if not pasta or not self.cfg.get("akmgen_ao_ligar", True):
            return subprocess.run(["pkill", "-f", "waydroid-bateria[.]sh"], capture_output=True)
        for cmd in () if not self.cfg.get("akmgen_leve", True) else (
                    ["settings", "put", "global", "window_animation_scale", "0"],
                    ["settings", "put", "global", "transition_animation_scale", "0"],
                    ["settings", "put", "global", "animator_duration_scale", "1"],
                    ["settings", "put", "global", "activity_manager_constants", "max_cached_processes=8"]):
            try:
                self._rodar(["-s", serial, "shell", *cmd], timeout=10)
            except AdbErro as e:
                registrar(f"Akmgen: não consegui {' '.join(cmd)} ({e})")
        try:
            modelo = self._rodar(["-s", serial, "shell", "getprop", "ro.product.model"], timeout=10).strip()
            registrar(f"Akmgen: aparelho em uso: {modelo}")
        except AdbErro:
            pass
        bateria = os.path.join(pasta, "waydroid-bateria.sh")
        subprocess.run(["pkill", "-f", "waydroid-bateria[.]sh"], capture_output=True)
        if not self.cfg.get("akmgen_bateria", True):
            try:  # volta a bateria de verdade (a do PC)
                self._rodar(["-s", serial, "shell", "dumpsys", "battery", "reset"], timeout=10)
            except AdbErro:
                pass
        elif os.path.isfile(bateria):
            try:
                with open("/tmp/waydroid-bateria.log", "w") as log:
                    subprocess.Popen(["bash", bateria], stdout=log, stderr=subprocess.STDOUT,
                                     stdin=subprocess.DEVNULL, start_new_session=True)
            except OSError as e:
                registrar(f"Akmgen: simulador de bateria não abriu ({e})")

    def _ligar_waydroid(self, limite_s=240):
        self.mexendo_emulador_ate = max(getattr(self, "mexendo_emulador_ate", 0), time.monotonic() + limite_s + 60)
        st = wd.status()
        ja_ligado = wd.ligado(st) and (not wd.sessao_x11() or wd.weston_vivo())
        if not ja_ligado and self._pasta_akmgen() and self.cfg.get("akmgen_ao_ligar", True):
            if wd.ligado(st) and self.cfg.get("akmgen_aparelho", True):  # sessão ligada sem janela (Android travado): fecha antes, o script reinicia o container
                subprocess.run(["waydroid", "session", "stop"], capture_output=True, timeout=60)
            self._akmgen_antes()
        try:
            wd.abrir_janela()  # abre a janela; se a sessão estiver desligada, liga também
        except OSError as e:
            raise AdbErro(f"Não consegui abrir o Waydroid: {e}")
        if not ja_ligado:
            self.avisar("Ligando o Waydroid… pode levar até 1 minuto.")
        self._serial_guardado = (None, 0.0)
        limite = time.monotonic() + limite_s
        while time.monotonic() < limite:
            st = wd.status()
            if self.conectar_waydroid(st):
                try:
                    if self._rodar(["-s", self.serial_wd, "shell", "getprop", "sys.boot_completed"],
                                   timeout=10).strip() == "1":
                        if ja_ligado:
                            self.ui.put(("emulador", "pronto", "O Waydroid já está ligado."))
                            return
                        self._ajustar_tela_waydroid(self.serial_wd)
                        self._akmgen_depois(self.serial_wd)
                        if not self.cfg.get("waydroid_props") and wd.ajustar_props():
                            self.cfg["waydroid_props"] = True  # uma vez só; vale a partir da próxima vez
                            self.ui.put(("salvar",))
                            registrar("Waydroid: mouse vira toque (fake_touch) a partir da próxima vez")
                        self.mexendo_emulador_ate = time.monotonic() + 30
                        self._depois_de_ligar("waydroid", self.serial_wd, "Waydroid ligado")
                        return
                except AdbErro:
                    pass  # ainda ligando
            time.sleep(2)
        raise AdbErro("O Waydroid demorou demais para ligar. Rode no terminal: waydroid show-full-ui")

    def listar_avds(self):
        """(caminho do emulator, [aparelhos virtuais criados no Android Studio])."""
        if self.waydroid:
            return "waydroid", ["Waydroid"]
        emu = achar_emulador(self.cfg.get("emulador", ""), self.caminho)
        if not emu:
            raise AdbErro("Não achei o emulador do Android Studio. Instale pelo Android Studio "
                          "(SDK Manager → Android Emulator) ou preencha \"emulador\" no textos.json.")
        try:
            r = subprocess.run([emu, "-list-avds"], capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=30,
                               creationflags=subprocess.CREATE_NO_WINDOW if WINDOWS else 0)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise AdbErro(f"Não consegui abrir o emulador: {e}")
        # Versões novas também escrevem linhas "INFO | ..." aqui; nome de AVD não tem espaço nem "|".
        return emu, [l.strip() for l in r.stdout.splitlines() if re.fullmatch(r"[\w.\-]+", l.strip())]

    def buscar_avds(self):
        try:
            avds = self.listar_avds()[1]
        except AdbErro:
            avds = []
        self.ui.put(("avds", avds))
        self.buscar_apps()

    def buscar_apps(self):
        """Apps instalados no emulador (fora os do sistema), para o menu "Abrir ao ligar o emulador"."""
        try:
            saida = self.shell("pm", "list", "packages", "-3", timeout=10)
        except AdbErro:
            return  # emulador desligado: a lista vem quando ele ligar
        self.ui.put(("apps", sorted((l[8:].strip() for l in saida.splitlines() if l.startswith("package:")),
                                    key=lambda p: nome_app(p).lower())))

    def abrir_app(self, pacote):
        saida = self.shell("monkey", "-p", pacote, "-c", "android.intent.category.LAUNCHER", "1", timeout=20)
        if "No activities found" in saida or "aborted" in saida.lower():
            raise AdbErro(f"Não consegui abrir {nome_app(pacote)}. Ele está instalado no emulador?")

    # --- limpar dados / desinstalar e reinstalar (botão ♻)

    def instalado(self, pacote):
        return f"package:{pacote}" in self.shell("pm", "list", "packages", pacote).split()

    def limpar_dados(self, pacote):
        self.shell("am", "force-stop", pacote)
        saida = self.shell("pm", "clear", pacote, timeout=60)
        if "Success" not in saida:
            raise AdbErro(f"Não consegui limpar {nome_app(pacote)}: {saida.strip() or 'sem resposta'}")

    def _densidade_aparelho(self):
        saida = self.shell("wm", "density")
        nums = re.findall(r"(\d+)", saida)
        dpi = int(nums[-1]) if nums else 320
        return next((nome for limite, nome in DENSIDADES if dpi <= limite), "xxxhdpi")

    def instalar_arquivo(self, caminho):
        serial = self._serial()
        if not zipfile.is_zipfile(caminho):
            raise AdbErro(f"{os.path.basename(caminho)} não é um instalador válido.")
        with zipfile.ZipFile(caminho) as z:
            nomes = z.namelist()
            if "AndroidManifest.xml" in nomes:  # .apk comum (um arquivo só)
                self._rodar(["-s", serial, "install", "-r", "-g", caminho], timeout=900)
                return
            abis = [a.strip().replace("-", "_") for a in self.shell("getprop", "ro.product.cpu.abilist").split(",")]
            local = (self.shell("getprop", "persist.sys.locale").strip() or "pt-BR").split("-")[0].lower()
            escolhidos = escolher_partes(nomes, abis, self._densidade_aparelho(), [local, "pt", "en"])
            if not escolhidos:
                raise AdbErro(f"{os.path.basename(caminho)} não tem APKs dentro.")
            tmp = tempfile.mkdtemp(prefix="painel_apk_")
            try:
                arquivos = []
                for n in escolhidos:
                    destino = os.path.join(tmp, os.path.basename(n))
                    with z.open(n) as orig, open(destino, "wb") as dest:
                        shutil.copyfileobj(orig, dest, 1 << 20)
                    arquivos.append(destino)
                self._rodar(["-s", serial, "install-multiple", "-r", "-g", *arquivos], timeout=900)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)

    def tem_play_store(self):
        """A Play Store do emulador está ligada e tem uma conta Google (então dá para instalar a versão mais nova
        por ela). O emulador leve desliga a Play Store: aí o ♻ usa o instalador da pasta apps."""
        if "com.android.vending" in self.shell("pm", "list", "packages", "-d", timeout=20):
            return False  # desativada (APPS_PESADOS)
        return "type=com.google" in self.shell("dumpsys", "account", timeout=20)

    def _instalar_pela_play(self, pacote, espera_s=900):
        """Abre a página do app na Play Store, toca em Instalar e espera. Devolve "" se instalou, ou o motivo."""
        self.shell("am", "start", "-a", "android.intent.action.VIEW", "-d", f"market://details?id={pacote}")
        tocou = False
        inicio = time.monotonic()
        while time.monotonic() - inicio < espera_s:
            time.sleep(4)
            if self.instalado(pacote):
                return ""
            nos = self.ler_tela()
            if self._achar(nos, "free up space to install", "liberar espaço para instalar"):
                self.tecla(4)
                return "falta espaço no emulador"
            if not tocou:
                botao = self._achar(nos, "install", "instalar")
                if botao:
                    self._tocar(botao)
                    tocou = True
                elif time.monotonic() - inicio > 60:
                    return "não achei o botão Instalar na Play Store"
        return "a Play Store demorou demais"

    def espaco_livre_mb(self):
        m = re.search(r"Data-Free: (\d+)K", self.shell("dumpsys", "diskstats", timeout=30))
        return int(m.group(1)) // 1024 if m else 0

    def reiniciar_android(self, motivo):
        """Reinicia o Android do emulador (apaga os restos de instalações que falharam) e espera ligar."""
        self.avisar(f"{motivo}: reiniciando o Android do emulador para limpar… (uns 2 minutos)")
        self.mexendo_emulador_ate = time.monotonic() + 360  # o vigia de travamento espera
        serial = self._serial()
        self._rodar(["-s", serial, "reboot"], timeout=60)
        time.sleep(20)
        inicio = time.monotonic()
        while time.monotonic() - inicio < 300:
            time.sleep(5)
            try:
                if self.shell("getprop", "sys.boot_completed", timeout=10).strip() == "1":
                    time.sleep(15)  # a Play Store e os serviços terminam de subir
                    return
            except AdbErro:
                pass  # ainda reiniciando
        raise AdbErro("O emulador demorou demais para voltar depois de reiniciar.")

    def _garantir_espaco(self, minimo_mb=1500):
        if self.espaco_livre_mb() < minimo_mb:
            self.reiniciar_android("Pouco espaço no emulador")

    def resetar_apps(self, pacotes, reinstalar):
        """Limpa dados e cache; com reinstalar, também desinstala e instala de novo: pela Play Store (versão
        mais nova) se ela tiver conta, senão pelo instalador da pasta apps."""
        feitos = []
        try:
            play = reinstalar and self.tem_play_store()
            if reinstalar and not play:  # confere os instaladores antes de apagar qualquer coisa
                faltando = [nome_app(p) for p in pacotes if not achar_instalador(p)]
                if faltando:
                    raise AdbErro("Não achei o instalador de " + " e ".join(faltando) + ". Ponha o .apk/.xapk na "
                                  "pasta apps (ao lado do painel) ou em Downloads.")
            for pacote in pacotes:
                nome = nome_app(pacote)
                tem = self.instalado(pacote)
                if tem and not reinstalar:
                    self.avisar(f"Limpando dados e cache do {nome}…")
                    self.limpar_dados(pacote)
                elif not reinstalar:
                    self.avisar(f"{nome} não está instalado: nada para limpar.", erro=True)
                    continue
                if reinstalar:
                    if tem:
                        self.avisar(f"Desinstalando {nome}…")
                        self._rodar(["-s", self._serial(), "uninstall", pacote], timeout=120)
                    motivo = "sem conta na Play Store"
                    if play:
                        self._garantir_espaco()
                        self.avisar(f"Instalando {nome} pela Play Store (versão mais nova)… pode levar uns minutos.")
                        motivo = self._instalar_pela_play(pacote)
                        if motivo == "falta espaço no emulador":
                            self.reiniciar_android("A Play Store pediu mais espaço")
                            self.avisar(f"Instalando {nome} pela Play Store de novo…")
                            motivo = self._instalar_pela_play(pacote)
                        if not motivo:
                            feitos.append(nome)
                            continue
                    arquivo = achar_instalador(pacote)
                    if not arquivo:
                        raise AdbErro(f"Não consegui instalar o {nome} pela Play Store ({motivo}) e não há "
                                      "instalador na pasta apps. Abra a Play Store do emulador e instale.")
                    self.avisar(f"Instalando {nome} ({os.path.basename(arquivo)})… pode levar uns minutos.")
                    try:
                        self.instalar_arquivo(arquivo)
                    except AdbErro as e:
                        if "INSUFFICIENT_STORAGE" in str(e):
                            raise AdbErro(f"Falta espaço no emulador para instalar o {nome}. Reinicie o emulador "
                                          "(isso apaga arquivos temporários de instalações que falharam) e instale "
                                          "pela Play Store do emulador.")
                        raise
                    if not self.instalado(pacote):
                        raise AdbErro(f"Instalei {os.path.basename(arquivo)}, mas o {nome} não apareceu no emulador. "
                                      "Esse arquivo é mesmo dele?")
                feitos.append(nome)
            if reinstalar and feitos and self.TIKTOK in pacotes and self.instalado(self.TIKTOK):
                self.shell("monkey", "-p", self.TIKTOK, "-c", "android.intent.category.LAUNCHER", "1")
                time.sleep(8)  # abre o TikTok já pronto para entrar na conta
                if self._achar(self.ler_tela(), "use your account for tiktok", "usar sua conta para o tiktok"):
                    self.tecla(4)  # a conta Google do emulador não é a conta do TikTok
        finally:
            self.ui.put(("apps_resetados", feitos, reinstalar))

    # --- achar o campo certo na tela (assistente de conta)

    def ler_tela(self):
        """Elementos da tela do emulador (uiautomator), como dicts com x/y do centro."""
        import xml.etree.ElementTree as ET
        saida = ""
        for _ in range(2):  # falha às vezes se a tela está animando
            try:
                # Uma chamada só (o XML vem direto, sem arquivo): ~0,9 s mais rápido que dump + cat.
                saida = self._rodar(["-s", self._serial(), "exec-out", "uiautomator", "dump", "/dev/tty"],
                                    timeout=20)
                if "<?xml" not in saida:  # Android antigo: pelo arquivo
                    self.shell("uiautomator", "dump", "/sdcard/painel_tela.xml", timeout=20)
                    saida = self.shell("cat", "/sdcard/painel_tela.xml", timeout=10)
                if "<?xml" in saida:
                    break
            except AdbErro:
                time.sleep(0.5)
        inicio = saida.find("<?xml")
        if inicio < 0:
            return []
        try:
            raiz = ET.fromstring(saida[inicio:saida.rfind(">") + 1])
        except ET.ParseError:
            return []
        nos = []
        for n in raiz.iter("node"):
            nums = [int(x) for x in re.findall(r"-?\d+", n.get("bounds", ""))]
            if len(nums) != 4 or nums[2] <= nums[0] or nums[3] <= nums[1]:
                continue
            d = dict(n.attrib)
            d["x"], d["y"] = (nums[0] + nums[2]) // 2, (nums[1] + nums[3]) // 2
            d["x1"], d["y1"], d["w"], d["h"] = nums[0], nums[1], nums[2] - nums[0], nums[3] - nums[1]
            nos.append(d)
        self.ultima_tela = saida[inicio:]
        return nos

    TIPOS_CAMPO = {"email": r"mail", "senha": r"senha|password|pass\b", "codigo": r"c[óo]digo|code|verif|otp",
                   "bio": r"\bbio|sobre|about|descri", "telefone": r"phone|telefone|celular"}

    @classmethod
    def de_outro_tipo(cls, n, tipo):
        """O campo diz que é de outra coisa (ex.: "Email address" quando se quer colar a senha)."""
        if n.get("password") == "true":
            return tipo != "senha"
        desc = " ".join(n.get(k, "") for k in ("hint", "resource-id", "content-desc")).lower()
        return any(re.search(p, desc) for k, p in cls.TIPOS_CAMPO.items() if k != tipo)

    @classmethod
    def achar_campo(cls, nos, tipo):
        """O campo de texto da tela que serve para o tipo (email, senha, codigo, bio), ou None."""
        campos = [n for n in nos if "EditText" in n.get("class", "") and n.get("enabled") != "false"]
        if not campos:
            return None
        todas = cls.TIPOS_CAMPO

        def descreve(n):
            return " ".join(n.get(k, "") for k in ("hint", "text", "resource-id", "content-desc")).lower()

        def de_outro_tipo(n):
            return cls.de_outro_tipo(n, tipo)
        senhas = [n for n in campos if n.get("password") == "true"]
        if tipo == "senha" and senhas:
            return senhas[0]
        certos = [n for n in campos if re.search(todas[tipo], descreve(n))]
        if certos:
            return certos[0]
        outros = [n for n in campos if not de_outro_tipo(n)]
        if tipo == "codigo" and outros:  # código em quadradinhos: o primeiro (mais acima e à esquerda)
            return min(outros, key=lambda n: (n["y"], n["x"]))
        if len(outros) == 1:
            return outros[0]
        focado = [n for n in outros if n.get("focused") == "true"]
        return focado[0] if focado else None

    def texto_no_campo(self, tipo, texto):
        time.sleep(0.4)
        campo = self.achar_campo(self.ler_tela(), tipo)
        return bool(campo) and texto.strip()[:20] in (campo.get("text") or "")

    BOTOES_AVANCAR = ("continue", "continuar", "next", "avançar", "avancar", "próximo", "proximo", "seguinte",
                      "save", "salvar")

    def tocar_avancar(self):
        """Toca no botão Continue/Next/Avançar da tela. Devolve o texto do botão ou ""."""
        for n in self.ler_tela():
            texto = (n.get("text") or n.get("content-desc") or "").strip()
            if texto.lower() in self.BOTOES_AVANCAR and n.get("enabled") != "false":
                self.shell("input", "touchscreen", "tap", str(n["x"]), str(n["y"]))
                return texto
        return ""

    # Cadastro sem número de celular: sai da tela de telefone e vai para a de e-mail.
    ROTULOS_EMAIL = {"usar": ("use phone or email", "usar telefone ou e-mail", "usar telefone ou email"),
                     "aba": ("email", "e-mail")}

    def ir_para_email(self, nos):
        """Na 1ª tela do cadastro toca em "Use phone or email"; na tela de telefone toca na aba Email.
        Devolve a tela nova (ou a mesma, se não havia nada a tocar)."""
        for etapa in ("usar", "aba"):
            alvo = next((n for n in nos if (n.get("text") or n.get("content-desc") or "").strip().lower()
                         in self.ROTULOS_EMAIL[etapa] and n.get("selected") != "true"
                         and n.get("package") in (self.TIKTOK, TIKTOK_STUDIO)), None)  # só no TikTok
            if alvo:
                self.shell("input", "touchscreen", "tap", str(alvo["x"]), str(alvo["y"]))
                time.sleep(2.0 if etapa == "usar" else 1.2)
                nos = self.ler_tela()
        return nos

    # --- entrar numa conta guardada (aba Contas → Entrar no TikTok)

    ROTULOS_LOGIN = (  # na ordem de prioridade: o primeiro que aparecer na tela é tocado
        ("ok", ("ok",)),  # aviso "Your account was logged out"
        ("aba", ("email / username", "email/username", "e-mail / nome de usuário", "e-mail/nome de usuário")),
        ("usar", ("use phone / email / username", "usar telefone / e-mail / nome de usuário")),
        ("outra", ("add another account", "adicionar outra conta")),
        ("entrar", ("already have an account? log in", "já tem uma conta? entrar", "log in", "entrar")),
        ("perfil", ("profile", "perfil")),
    )
    BOTOES_LOGIN = ("log in", "continue", "next", "entrar", "continuar", "avançar")

    @staticmethod
    def _texto_shell(texto):
        """Texto para `input text`, protegido do shell do Android (senhas com símbolos)."""
        return "'" + texto.replace(" ", "%s").replace("'", "'\\''") + "'"

    def _digitar_no_campo(self, campo, texto):
        self.shell("input", "touchscreen", "tap", str(campo["x"]), str(campo["y"]))
        time.sleep(0.5)
        if campo.get("text") and campo.get("text") != campo.get("hint"):  # já tinha algo: apaga
            self.shell("input", "keycombination", "113", "29")  # Ctrl+A
            self.tecla(67)
        if getattr(self, "adbkb_ativo", False) and not texto.isascii():  # com acento: pelo ADBKeyBoard
            b64 = base64.b64encode(texto.encode("utf-8")).decode("ascii")
            self.shell("am", "broadcast", "-a", "ADB_INPUT_B64", "--es", "msg", b64)
        else:
            self.shell("input", "text", self._texto_shell(self._sem_acento(texto)))
        time.sleep(0.6)
        if campo.get("password") == "true" or "@" not in texto:
            return  # só o e-mail é conferido (senha vira pontinhos; telefone/CEP/CNPJ o app formata sozinho)
        esperado = self._sem_acento(texto)
        for tentativa in range(2):  # emulador lento às vezes perde letras: confere e digita de novo, devagar
            atual = self._texto_perto(campo)
            if atual is None or atual == esperado:
                return
            registrar(f"campo ficou com {len(atual)} de {len(esperado)} letras: digitando de novo")
            self.avisar("O emulador perdeu letras ao digitar: apagando e digitando de novo, mais devagar…")
            self.shell("input", "touchscreen", "tap", str(campo["x"]), str(campo["y"]))
            time.sleep(0.4)
            self.shell("input", "keycombination", "113", "29")  # Ctrl+A
            self.tecla(67)
            time.sleep(0.4)
            for i in range(0, len(esperado), 6):  # em pedaços pequenos
                self.shell("input", "text", self._texto_shell(esperado[i:i + 6]))
                time.sleep(0.25 + 0.25 * tentativa)
            time.sleep(0.8)

    def _texto_perto(self, campo):
        """Texto do campo de digitar que está no lugar de `campo` (lido de novo da tela), ou None."""
        try:
            nos = [n for n in self.ler_tela() if "EditText" in n.get("class", "")]
        except AdbErro:
            return None
        if not nos:
            return None
        n = min(nos, key=lambda n: abs(n["x"] - campo["x"]) + abs(n["y"] - campo["y"]))
        if abs(n["y"] - campo["y"]) > 150:
            return None
        texto = n.get("text") or ""
        return "" if texto == (n.get("hint") or "") else texto

    def _tocar_botao_login(self):
        for n in self.ler_tela():
            texto = (n.get("text") or n.get("content-desc") or "").strip().lower()
            if texto in self.BOTOES_LOGIN and n.get("enabled") != "false" and "Button" in n.get("class", ""):
                self.shell("input", "touchscreen", "tap", str(n["x"]), str(n["y"]))
                return texto
        return ""

    def _foco(self):
        return (re.search(r"mCurrentFocus=.*", self.shell("dumpsys", "window", timeout=10)) or [""])[0]

    CHROME = "com.android.chrome"
    NAVEGADORES = ("com.android.chrome", "org.chromium.chrome", "org.chromium.webview_shell",
                   "com.brave.browser", "org.mozilla.firefox", "org.mozilla.fenix",
                   "com.opera.browser", "com.opera.mini.native", "com.microsoft.emmx",
                   "com.vivaldi.browser", "org.lineageos.jelly", "com.anthropic.nickel",
                   "com.anthropic.nickel.browser", "org.nickel.nickel")
    SITE_LOGIN = "https://www.tiktok.com/login/phone-or-email/email"
    SITE_SAIR = "https://www.tiktok.com/passport/web/logout/"

    _navegador_cache = None

    def _habilitar_pacote(self, pacote):
        """Habilita um app desabilitado no emulador. Devolve True se conseguiu."""
        try:
            self.shell("pm", "enable", pacote, timeout=10)
            return True
        except AdbErro:
            return False

    def _achar_navegador(self):
        """Detecta o navegador instalado no emulador, habilitando-o se preciso. Devolve o pacote ou None."""
        if self._navegador_cache:
            return self._navegador_cache
        try:
            habilitados = self.shell("pm", "list", "packages", timeout=15)
        except AdbErro:
            return None
        for pacote in self.NAVEGADORES:
            if f"package:{pacote}" in habilitados:
                self._navegador_cache = pacote
                return pacote
        for linha in habilitados.splitlines():
            p = linha.replace("package:", "").strip()
            if "browser" in p.lower() or "chrome" in p.lower():
                self._navegador_cache = p
                return p
        try:
            todos = self.shell("pm", "list", "packages", "-d", timeout=15)
        except AdbErro:
            todos = ""
        for pacote in self.NAVEGADORES:
            if f"package:{pacote}" in todos:
                registrar(f"Navegador {pacote} desabilitado: habilitando…")
                if self._habilitar_pacote(pacote):
                    self._navegador_cache = pacote
                    return pacote
        return None

    def _preparar_navegador(self):
        """Garante que há um navegador no emulador. Se não tiver, tenta habilitar ou avisa o usuário.
        Devolve o pacote do navegador ou None."""
        nav = self._achar_navegador()
        if nav:
            return nav
        self.avisar("Nenhum navegador encontrado. Tentando instalar…")
        try:
            self.shell("pm", "install-existing", "org.lineageos.jelly", timeout=15)
            self._navegador_cache = "org.lineageos.jelly"
            return "org.lineageos.jelly"
        except AdbErro:
            pass
        try:
            self.shell("pm", "install-existing", "com.android.chrome", timeout=15)
            self._navegador_cache = "com.android.chrome"
            return "com.android.chrome"
        except AdbErro:
            pass
        self.ui.put(("status", "Não achei nenhum navegador no emulador. "
                     "Para o login pelo site funcionar, instale um navegador:\n"
                     "• No terminal: sudo waydroid shell pm install-existing org.lineageos.jelly\n"
                     "• Ou instale o Chrome/Firefox por APK no emulador.", True))
        return None
    BOTOES_CODIGO = ("next", "continue", "verify", "submit", "confirm", "log in", "avançar", "avancar",
                     "continuar", "verificar", "enviar", "confirmar", "entrar")

    def _campo_codigo(self, nos):
        """O campo do código do e-mail na tela (um campo só, ou o 1º de vários quadradinhos), ou None."""
        campos = [n for n in nos if "EditText" in n.get("class", "") and n.get("password") != "true"
                  and not n.get("resource-id", "").endswith("url_bar")]
        for c in campos:
            nome = " ".join(c.get(k, "") for k in ("hint", "text", "resource-id", "content-desc"))
            rotulos = [n.get("text", "") for n in nos if n.get("text") and 0 <= c["y1"] - (n["y1"] + n["h"]) <= 160]
            if re.search(r"code|c[óo]digo|digit|verif|otp", (nome + " " + " ".join(rotulos)).lower()) \
                    and not re.search(r"e-?mail|username|usu[áa]rio|phone|telefone", nome.lower()):
                return c
        quadradinhos = [n for n in campos if n["w"] < 160]
        if len(quadradinhos) >= 4:
            return min(quadradinhos, key=lambda n: (n["y"], n["x"]))
        return None

    email_login = ""      # e-mail da conta que está entrando (para achar o código sozinho)
    emails_vistos = None  # mensagens que já estavam na caixa antes; None = essa caixa não está no painel

    def _mensagens_do_email(self, email):
        """[(data, assunto)] da caixa desse e-mail na Caixa de Recebimento, ou None se ela não estiver lá."""
        api, token = self.cfg.get("email_api"), self.cfg.get("email_token")
        if not (api and token and email):
            return None
        try:
            dados = pedir_api(api, token, "/status")
        except ApiErro:
            return None
        for c in dados.get("contas") or []:
            if str(c.get("email", "")).strip().lower() == email.strip().lower():
                return [(m.get("data") or "", m.get("assunto") or "") for m in c.get("mensagens") or []]
        return None

    def preparar_codigo_auto(self, email):
        """Guarda o que já está na caixa do e-mail: o código que chegar depois disso é o do login."""
        self.email_login = email
        msgs = self._mensagens_do_email(email)
        self.emails_vistos = set(msgs) if msgs is not None else None

    def _codigo_novo_no_email(self):
        for data, assunto in self._mensagens_do_email(self.email_login) or []:
            if (data, assunto) in self.emails_vistos:
                continue
            codigo = achar_codigo(assunto)
            if codigo:
                self.emails_vistos.add((data, assunto))
                return codigo
        return ""

    def _pedir_codigo(self, campo, onde):
        """Pega o código do e-mail sozinho (Caixa de Recebimento) ou pela caixinha do painel e digita no
        campo. Devolve True se pôs um código."""
        while not self.codigos.empty():  # descarta resposta velha
            self.codigos.get_nowait()
        auto = self.emails_vistos is not None
        self.ui.put(("pedir_codigo", onde, auto, self.email_login))
        codigo, fim, proxima = None, time.monotonic() + 900, 0.0  # 15 min: dá tempo de abrir o e-mail e colar
        while codigo is None and time.monotonic() < fim:
            try:
                codigo = self.codigos.get(timeout=2)
                break
            except queue.Empty:
                pass
            if auto and time.monotonic() >= proxima:
                proxima = time.monotonic() + 5
                achado = self._codigo_novo_no_email()
                if achado:
                    codigo = achado
                    self.ui.put(("codigo_auto", achado))
        if codigo is None:
            self.ui.put(("codigo_fechar",))
            return False
        codigo = re.sub(r"\s", "", codigo or "")
        if not codigo:
            return False
        self._tocar(campo)
        time.sleep(0.5)
        self.shell("input", "text", self._texto_shell(codigo))
        time.sleep(1.5)
        pacote = campo.get("package")
        botoes = [n for n in self.ler_tela() if n.get("package") == pacote and n.get("enabled") != "false"
                  and self._rotulo(n) in self.BOTOES_CODIGO and n["y"] > campo["y"]]
        if botoes:  # muitas telas já entram sozinhas ao completar o código
            self._tocar(min(botoes, key=lambda n: n["y"]))
        return True

    def _abrir_url(self, url):
        """Abre uma URL no navegador do emulador (qualquer um que estiver instalado)."""
        nav = self._achar_navegador()
        if nav:
            self.shell("am", "start", "-a", "android.intent.action.VIEW", "-d", url, nav)
        else:
            self.shell("am", "start", "-a", "android.intent.action.VIEW", "-d", url)

    def _entrar_pelo_site(self, email, senha, espera_s=300):
        """Entra na conta pelo site do TikTok no navegador do emulador (lá a verificação de segurança abre).
        Sai da conta que estiver no site, põe e-mail e senha, toca em Log in, pede o código na caixinha do
        painel e espera a pessoa (quebra-cabeça, se houver). Devolve (ok, detalhe)."""
        nav = self._preparar_navegador()
        if not nav:
            return False, ("não achei nenhum navegador no emulador. Instale um (Chrome, Firefox, Brave…) "
                           "para o login pelo site funcionar")
        self._abrir_url(self.SITE_SAIR)
        time.sleep(4)
        self._abrir_url(self.SITE_LOGIN)
        digitado = avisou = False
        pedidos, ultimo_pedido = 0, 0.0
        inicio = time.monotonic()
        while time.monotonic() - inicio < espera_s:
            time.sleep(2)
            nos = [n for n in self.ler_tela() if n.get("package") == nav]
            if not nos:
                nos = [n for n in self.ler_tela() if "WebView" in n.get("class", "")
                       or "browser" in n.get("package", "").lower()]
                if not nos:
                    continue
            pular = self._achar(nos, "stay signed out", "no thanks", "use without an account", "got it",
                                "accept & continue", "continuar sem conta", "não, obrigado",
                                "accept all", "aceitar tudo", "allow", "permitir")
            if pular:
                self._tocar(pular)
                continue
            url = next((n.get("text") or "" for n in nos if n.get("resource-id", "").endswith("url_bar")
                        or n.get("resource-id", "").endswith("url") or "url" in n.get("resource-id", "").lower()), "")
            if digitado and "tiktok.com" in url and "login" not in url and "logout" not in url:
                return True, ""
            if digitado:
                campo = self._campo_codigo(nos)
                if campo and pedidos < 3 and time.monotonic() - ultimo_pedido > 12:
                    pedidos += 1
                    ultimo_pedido = time.monotonic()
                    if not self._pedir_codigo(campo, "site"):
                        return False, "não veio o código. Clique de novo quando ele chegar"
                    continue
                if not avisou and time.monotonic() - inicio > 30:
                    avisou = True
                    self.ui.put(("login_aviso", "Se o site mostrar um quebra-cabeça, faça no navegador do emulador. "
                                                "O painel espera e depois entra no app sozinho."))
                continue
            campos = [n for n in nos if "EditText" in n.get("class", "")
                      and not n.get("resource-id", "").endswith("url_bar")
                      and "url" not in n.get("resource-id", "").lower()]
            senha_c = next((n for n in campos if n.get("password") == "true"), None)
            email_c = next((n for n in campos if senha_c and n is not senha_c and n["y"] < senha_c["y"]), None)
            if not (senha_c and email_c):
                if time.monotonic() - inicio > 60:
                    return False, "o site do TikTok não abriu a tela de login no navegador"
                continue
            self._digitar_no_campo(email_c, email)
            self._digitar_no_campo(senha_c, senha)
            self._fechar_teclado()
            botoes = [n for n in self.ler_tela() if n.get("package") == nav and self._rotulo(n) == "log in"]
            if not botoes:
                botoes = [n for n in self.ler_tela() if self._rotulo(n) == "log in"
                          and n.get("enabled") != "false" and "Button" in n.get("class", "")]
            if botoes:
                self._tocar(max(botoes, key=lambda n: n["y"]))
            digitado = True
        return False, "o login pelo site não terminou a tempo. Termine no navegador e clique de novo"

    MSG_VERIFICACAO = ("o TikTok pediu a verificação de segurança de \"login suspeito\", e no emulador essa "
                       "página fica em branco (é uma proteção do próprio TikTok). Tente de novo mais tarde; contas "
                       "que já entraram ficam entradas, não saia delas")

    def _resultado_login_app(self, espera_s=40):
        """Depois do Log in no app: "ok" (entrou), "branca" (verificação de segurança em branco) ou
        "sem_codigo" (pediu código e não veio). Pede o código na caixinha se o app pedir."""
        brancas, pedidos = 0, 0
        fim = time.monotonic() + espera_s
        while time.monotonic() < fim:
            time.sleep(2.5)
            foco = self._foco()
            if "MainActivity" in foco:
                return "ok"
            nos = [n for n in self.ler_tela() if n.get("package") == self.TIKTOK]
            if "SparkActivity" in foco and not any(n.get("text") or n.get("content-desc") for n in nos):
                brancas += 1
                if brancas >= 2:
                    return "branca"
                continue
            brancas = 0
            campo = self._campo_codigo(nos)
            if campo and pedidos < 2:
                pedidos += 1
                if not self._pedir_codigo(campo, "app"):
                    return "sem_codigo"
                fim = time.monotonic() + espera_s
        return "ok"

    def entrar_site_e_app(self, email, senha):
        """Conta que já existe: entra primeiro pelo site no navegador (onde a verificação de segurança abre) e
        depois no app. O código do e-mail vai pela caixinha do painel. Manda ("login", ok, detalhe)."""
        try:
            self.ui.put(("login_aviso", "Entrando pelo site no navegador do emulador…"))
            self.preparar_codigo_auto(email)
            self.shell("am", "force-stop", self.TIKTOK)
            ok, detalhe = self._entrar_pelo_site(email, senha)
            if not ok:
                return self.ui.put(("login", False, detalhe))
            self.ui.put(("login_aviso", "Entrou pelo site. Abrindo o app do TikTok…"))

            self.entrar_conta(email, senha, pelo_site=True)
        except AdbErro as e:
            self.ui.put(("login", False, str(e)))

    def entrar_conta(self, email, senha, pelo_site=False):
        """Abre o TikTok e entra na conta: Add another account → Use phone / email / username →
        Email / Username → e-mail → Continue → senha → Log in. Só pelo app: se a verificação de segurança
        ficar em branco (emulador), para e avisa, sem ir para o Chrome. Manda ("login", ok, detalhe)."""
        try:
            if not pelo_site:  # pelo site já preparou (e o código do site já foi usado)
                self.preparar_codigo_auto(email)
            if self.TIKTOK not in self._foco():
                self.shell("monkey", "-p", self.TIKTOK, "-c", "android.intent.category.LAUNCHER", "1")
                time.sleep(6)
            email_feito = False
            tocados = []
            sem_internet = 0
            for _ in range(24):
                nos = self.ler_tela()
                if not any(n.get("package") == self.TIKTOK for n in nos):
                    if self._achar(nos, "use your account for tiktok", "usar sua conta para o tiktok"):
                        self.tecla(4)  # "entrar com a conta Google do emulador?": não, é outra conta
                    time.sleep(1.5)
                    continue
                senha_campo = next((n for n in nos if "EditText" in n.get("class", "")
                                    and (n.get("password") == "true"
                                         or re.search(r"password|senha", (n.get("hint") or "").lower()))), None)
                if senha_campo:
                    self._digitar_no_campo(senha_campo, senha)
                    botao = self._tocar_botao_login()
                    resultado = self._resultado_login_app()
                    if resultado == "sem_codigo":
                        return self.ui.put(("login", False, "o app pediu o código e ele não veio"))
                    if resultado == "ok":
                        return self.ui.put(("login", True, botao))
                    self.shell("am", "force-stop", self.TIKTOK)  # a tela branca não deixa voltar
                    return self.ui.put(("login", False, self.MSG_VERIFICACAO + (
                        "" if pelo_site else ". Se quiser, tente pelo botão Pelo navegador")))
                email_campo = next((n for n in nos if "EditText" in n.get("class", "")
                                    and re.search(r"email|username|e-mail|usuário",
                                                  (n.get("hint") or "").lower())), None)
                if email_campo and not email_feito:
                    self._digitar_no_campo(email_campo, email)
                    email_feito = True
                    self._tocar_botao_login()
                    time.sleep(3)
                    continue
                if email_feito and self._achar(nos, "no internet connection", "sem conexao com a internet",
                                               "sem conexao", "network error", "erro de rede", inicio=True):
                    sem_internet += 1
                    if sem_internet > 3:
                        return self.ui.put(("login", False, "o TikTok diz \"No internet connection\" mesmo com a "
                                                            "internet funcionando. Troque o proxy (ou remova) e "
                                                            "tente de novo"))
                    self.avisar(f"O TikTok disse \"sem internet\": esperando e tentando de novo ({sem_internet} de 3)…")
                    time.sleep(5)
                    if email_campo:
                        self._digitar_no_campo(email_campo, email)  # confere o e-mail (pode ter perdido letras)
                    self._tocar_botao_login()
                    time.sleep(3)
                    continue
                if email_feito:  # esperando a tela da senha (ou do código, ou a verificação)
                    if "SparkActivity" in self._foco() and not any(
                            n.get("text") or n.get("content-desc") for n in nos if n.get("package") == self.TIKTOK):
                        return self.ui.put(("login", False, self.MSG_VERIFICACAO))
                    campo = self._campo_codigo([n for n in nos if n.get("package") == self.TIKTOK])
                    if campo:  # entrar com código do e-mail em vez da senha
                        if not self._pedir_codigo(campo, "app"):
                            return self.ui.put(("login", False, "o app pediu o código e ele não veio"))
                        resultado = self._resultado_login_app()
                        if resultado == "ok":
                            return self.ui.put(("login", True, ""))
                        return self.ui.put(("login", False, self.MSG_VERIFICACAO if resultado == "branca"
                                            else "o app pediu o código e ele não veio"))
                    time.sleep(1.5)
                    continue
                alvo = None
                for nome, rotulos in self.ROTULOS_LOGIN:
                    alvo = next((n for n in nos if (n.get("text") or n.get("content-desc") or "").strip().lower()
                                 in rotulos and n.get("selected") != "true" and n.get("enabled") != "false"), None)
                    if alvo:
                        break
                if not alvo:
                    if any((n.get("text") or "").strip().lower() in ("edit profile", "editar perfil") for n in nos):
                        return self.ui.put(("login", False, "o TikTok já está com uma conta entrada. "
                                                            "Saia dela antes (Perfil → ☰ → Sair)"))
                    time.sleep(1.5)
                    continue
                if tocados[-3:].count(nome) == 3:  # tocou 3 vezes no mesmo e não saiu do lugar
                    break
                tocados.append(nome)
                self.shell("input", "touchscreen", "tap", str(alvo["x"]), str(alvo["y"]))
                time.sleep(2.5)
            self.ui.put(("login", False, "pus o e-mail, mas o TikTok não pediu a senha. Veja o aviso na tela "
                                         "do emulador" if email_feito else "não achei a tela de login do TikTok"))
        except AdbErro as e:
            self.ui.put(("login", False, str(e)))

    # --- formulário de verificação da empresa (aba Empresa → Preencher sozinho)

    # Campo da tela → dado do CNPJ. Vale o primeiro padrão que bater no nome do campo
    # (dica, rótulo em cima dele, id). A ordem importa: "business name" antes de "name".
    CAMPOS_EMPRESA = (
        ("CNPJ", r"cnpj|registration|registro|inscri[çc][ãa]o|tax ?id|business (id|number)|company (number|id)"
                 r"|license number|n[úu]mero da empresa"),
        ("E-mail", r"e-?mail"),
        ("Telefone", r"phone|telefone|celular|contact number|n[úu]mero de contato"),
        ("CEP", r"\bcep\b|postal|zip"),
        ("Nome fantasia", r"fantasia|trade ?name|brand name|nome comercial|\bdba\b"),
        ("Razão social", r"raz[ãa]o social|legal (business |entity |company )?name|business name|company name"
                         r"|nome (da |de )?empresa|nome empresarial|entity name|registered name"),
        ("Bairro", r"bairro|district|neighbo"),
        ("Cidade", r"\bcity\b|cidade|munic[íi]pio"),
        ("UF", r"\bstate\b|estado|\buf\b|province|prov[íi]ncia"),
        ("Endereço", r"address|endere[çc]o|street|logradouro|\brua\b"),
    )

    @staticmethod
    def _sem_acento(texto):
        """O `input text` do Android não digita acento: "São Paulo" vira "Sao Paulo"."""
        import unicodedata
        return "".join(c for c in unicodedata.normalize("NFKD", texto) if not unicodedata.combining(c))

    def _nome_do_campo(self, campo, nos):
        """Dica, id e o rótulo escrito logo acima (ou à esquerda) do campo."""
        partes = [campo.get(k, "") for k in ("hint", "resource-id", "content-desc")]
        if campo.get("text") and campo.get("text") == campo.get("hint"):
            partes.append(campo["text"])
        rotulos = [n for n in nos if "TextView" in n.get("class", "") and n.get("text")
                   and 0 <= campo["y1"] - (n["y1"] + n["h"]) <= 120
                   and n["x1"] < campo["x1"] + campo["w"] and n["x1"] + n["w"] > campo["x1"]]
        if rotulos:
            partes.append(max(rotulos, key=lambda n: n["y1"])["text"])  # o mais perto, logo acima
        return " ".join(partes).lower()

    def _dado_do_campo(self, nome, dados):
        for chave, padrao in self.CAMPOS_EMPRESA:
            if re.search(padrao, nome):
                return chave, dados.get(chave, "")
        return None, ""

    @staticmethod
    def _dados_empresa(lista_dados):
        """Dados do CNPJ prontos para formulário: cidade e UF separadas, números sem pontuação."""
        dados = {k: v for k, v in lista_dados}
        if "Cidade" in dados and " - " in dados["Cidade"]:  # "SAO PAULO - SP": cidade e UF separadas
            dados["Cidade"], dados["UF"] = dados["Cidade"].rsplit(" - ", 1)
        for chave in ("CNPJ", "Telefone", "CEP"):  # formulário costuma querer só os números
            if chave in dados:
                dados[chave] = re.sub(r"\D", "", dados[chave])
        return dados

    def _fechar_teclado(self):
        if "mInputShown=true" in self.shell("dumpsys", "input_method", timeout=10):
            self.tecla(111)  # Esc fecha o teclado (só quando ele está aberto: senão vira Voltar)
            time.sleep(0.5)

    def _rolar(self, nos, para_baixo=True):
        alt = max((n["y1"] + n["h"] for n in nos), default=1600)
        meio = str(max((n["x1"] + n["w"] for n in nos), default=720) // 2)
        de, ate = (0.7, 0.35) if para_baixo else (0.35, 0.7)
        self.shell("input", "touchscreen", "swipe", meio, str(int(alt * de)), meio, str(int(alt * ate)), "500")
        time.sleep(0.8)

    def _preencher_formulario(self, dados, trocar=None):
        """Preenche os campos da tela (e até 3 roladas abaixo) que ele reconhece. Só mexe nos vazios, menos
        os de `trocar(chave, texto_atual)` que pedirem troca. Devolve (preenchidos, nao_reconhecidos)."""
        feitos, nao_sei, vistos = [], [], set()
        nos = []
        for volta in range(4):  # a tela e até 3 roladas para baixo
            novos = 0
            while True:
                nos = self.ler_tela()
                campos = [n for n in nos if "EditText" in n.get("class", "") and n.get("enabled") != "false"]
                pendente = None
                for c in sorted(campos, key=lambda n: (n["y1"], n["x1"])):
                    nome = self._nome_do_campo(c, nos)
                    if nome in vistos:
                        continue
                    vistos.add(nome)
                    novos += 1
                    chave, valor = self._dado_do_campo(nome, dados)
                    if not chave:
                        nao_sei.append(c.get("hint") or nome[:30])
                        continue
                    atual = c.get("text") if c.get("text") != c.get("hint") else ""
                    if atual and not (trocar and trocar(chave, atual)):
                        continue  # já preenchido: não mexe
                    if valor:
                        pendente = (c, chave, valor)
                        break
                if not pendente:
                    break
                c, chave, valor = pendente
                self._digitar_no_campo(c, valor)  # sem acento, a não ser no modo Digitar (ADBKeyBoard)
                feitos.append(chave)
            if not novos and volta:
                break  # rolou e não apareceu campo novo: chegou no fim
            self._fechar_teclado()
            self._rolar(nos)
        return feitos, nao_sei

    def preencher_empresa(self, lista_dados):
        """Preenche os campos do formulário que está na tela com os dados do CNPJ (só os vazios e só os
        que ele reconhece). Desce a tela para achar os de baixo. Não toca em Enviar.
        Manda ("empresa_form", preenchidos, nao_reconhecidos)."""
        try:
            feitos, nao_sei = self._preencher_formulario(self._dados_empresa(lista_dados))
            self.ui.put(("empresa_form", feitos, nao_sei))
        except AdbErro as e:
            self.ui.put(("empresa_form", None, str(e)))

    # --- ligar o Promover ao Gerenciador de Anúncios (aba Empresa → Conectar ao Gerenciador)
    # Caminho (conta em real/BRL): Promover → Meu → "Ads Manager" → marcar os termos → Vamos começar →
    # "TikTok For Business deseja acessar sua conta" → Continuar → site ads.tiktok.com: formulário da
    # empresa (Business Name, Phone…) → Continue → formulário do imposto (CNPJ, estado, endereço, CEP) →
    # Confirm → "O Promover está integrado com o Gerenciador de Anúncios".
    # Nos dois formulários ele preenche e PARA: quem confere toca em Continue / Confirm (o TikTok avisa
    # que o CNPJ não muda depois de enviado). Conta em euro fica de lado por enquanto.

    ESTADOS = {"AC": "Acre", "AL": "Alagoas", "AP": "Amapa", "AM": "Amazonas", "BA": "Bahia", "CE": "Ceara",
               "DF": "Distrito Federal", "ES": "Espirito Santo", "GO": "Goias", "MA": "Maranhao",
               "MT": "Mato Grosso", "MS": "Mato Grosso do Sul", "MG": "Minas Gerais", "PA": "Para",
               "PB": "Paraiba", "PR": "Parana", "PE": "Pernambuco", "PI": "Piaui", "RJ": "Rio de Janeiro",
               "RN": "Rio Grande do Norte", "RS": "Rio Grande do Sul", "RO": "Rondonia", "RR": "Roraima",
               "SC": "Santa Catarina", "SP": "Sao Paulo", "SE": "Sergipe", "TO": "Tocantins"}
    PACOTES_GERENCIADOR = ("com.zhiliaoapp.musically", TIKTOK_STUDIO, "com.android.chrome",
                           "org.chromium.chrome", "org.mozilla.firefox", "org.mozilla.fenix",
                           "com.brave.browser")

    @classmethod
    def _rotulo(cls, n):
        return cls._sem_acento((n.get("text") or n.get("content-desc") or "").strip()).lower()

    def _tocar(self, n):
        self.shell("input", "touchscreen", "tap", str(n["x"]), str(n["y"]))

    def _achar(self, nos, *textos, inicio=False):
        """O nó cujo texto é um dos textos (ou começa com um deles, se inicio=True)."""
        textos = [self._sem_acento(t).lower() for t in textos]
        for n in nos:
            r = self._rotulo(n)
            if r and n.get("enabled") != "false" and (r in textos or inicio and any(r.startswith(t) for t in textos)):
                return n
        return None

    def _marcar_termo(self, nos, *inicios):
        """Marca a caixinha dos termos cujo texto começa com um dos `inicios`. Devolve True se tocou."""
        texto = self._achar(nos, *inicios, inicio=True)
        if not texto:
            return False
        caixas = [n for n in nos if n.get("checkable") == "true"
                  and abs(n["y"] - texto["y"]) < max(texto["h"], 80) and n["x"] < texto["x1"] + 40]
        if caixas:
            caixa = min(caixas, key=lambda n: abs(n["y"] - texto["y"]))
            if caixa.get("checked") == "true":
                return False
            self._tocar(caixa)
        else:  # caixinha sem nó próprio: fica à esquerda da 1ª linha do texto
            self.shell("input", "touchscreen", "tap", str(max(texto["x1"] - 30, 10)), str(texto["y1"] + 22))
        time.sleep(0.8)
        return True

    def _escolher_na_lista(self, abrir, opcoes, busca):
        """Abre uma lista (toca em `abrir`), digita `busca` se aparecer campo de busca e toca na primeira
        opção que bater com `opcoes`. Rola a lista até 8 vezes. Devolve True se escolheu."""
        antes = {(n["x"], n["y"], self._rotulo(n)) for n in self.ler_tela()}  # o que já estava na página
        self._tocar(abrir)
        time.sleep(1.2)
        nos = self.ler_tela()
        busca_campo = next((n for n in nos if "EditText" in n.get("class", "") and n.get("focused") == "true"),
                           None)
        if busca_campo and busca:
            self.shell("input", "text", self._texto_shell(self._sem_acento(busca)))
            time.sleep(1.0)
        for _ in range(9):
            nos = self.ler_tela()
            alvo = next((n for n in nos if (n["x"], n["y"], self._rotulo(n)) not in antes
                         and any(re.search(p, self._rotulo(n)) for p in opcoes)), None)
            if alvo:
                self._tocar(alvo)
                time.sleep(1.0)
                return True
            self._rolar(nos)
        return False  # a lista fica aberta para a pessoa escolher

    TELA_STUDIO = ("analises", "monetizacao", "more tools", "mais ferramentas", "obter mais inspiracao",
                   "analytics", "monetization", "get more inspiration")
    BOTAO_COMECAR = ("vamos comecar", "get started", "let's get started", "lets get started")
    BOTAO_ADS = ("tenha mais vantagens com o ads manager", "get more with ads manager",
                 "get more benefits with ads manager", "unlock more with ads manager")
    MSG_PROMOVER_FORA = ("o TikTok diz que o Promover está indisponível nesta conta agora (\"Promote unavailable\" "
                         "/ manutenção). Isso é do TikTok, não do painel: conta nova, sem vídeos postados, costuma "
                         "ver isso. Poste alguns vídeos e tente de novo mais tarde")

    def _ler_tela_ocr(self):
        """Textos da tela do emulador lidos pela imagem (leitor do Windows), como nós com x/y do centro."""
        png = os.path.join(tempfile.gettempdir(), "painel_tela_ocr.png")
        try:
            self.shell("screencap", "-p", "/sdcard/painel_ocr.png", timeout=15)
            self._rodar(["-s", self._serial(), "pull", "/sdcard/painel_ocr.png", png], timeout=20)
            linhas = ler_textos_com_posicao(png)
        except (AdbErro, OSError):
            return []
        pacote = next((p for p in self.PACOTES_GERENCIADOR if p in self._foco()), "")
        return [{"text": t, "x": (x1 + x2) // 2, "y": (y1 + y2) // 2, "x1": x1, "y1": y1, "w": x2 - x1,
                 "h": y2 - y1, "package": pacote, "ocr": "1"} for x1, y1, x2, y2, t in linhas]

    ROTULOS_ANEXO = ("upload", "carregar", "enviar arquivo", "anexar", "selecionar arquivo", "select file",
                     "choose file", "escolher arquivo", "add file", "adicionar arquivo")
    PACOTES_SELETOR = ("photopicker", "documentsui", "providers.media", "android.intentresolver")

    def _anexar_cnpj(self):
        """Se o formulário tiver botão de enviar documento, toca nele e escolhe a imagem do CNPJ (que o painel
        pôs na galeria como cnpj_...). Devolve "anexada", "escolher" (abriu a lista mas não achei a imagem)
        ou "" (o formulário não pede imagem)."""
        alvo = None
        for volta in range(4):
            nos = self.ler_tela()
            alvo = self._achar(nos, *self.ROTULOS_ANEXO, inicio=True)
            if alvo or volta == 3:
                break
            self._rolar(nos)
        if not alvo:
            return ""
        self._tocar(alvo)
        escolheu = False
        for _ in range(8):
            time.sleep(2.5)
            foco = self._foco()
            nos = self.ler_tela()
            if not any(p in foco for p in self.PACOTES_SELETOR) and not any(
                    p in n.get("package", "") for n in nos[:3] for p in self.PACOTES_SELETOR):
                if escolheu:
                    return "anexada"
                opcao = self._achar(nos, "files", "arquivos", "browse", "procurar", "photos", "fotos",
                                    "gallery", "galeria")  # menu do Chrome: de onde pegar o arquivo
                if opcao:
                    self._tocar(opcao)
                continue
            confirmar = self._achar(nos, "done", "add", "concluido", "adicionar", "select", "selecionar",
                                    "ok", "open", "abrir")
            if escolheu and confirmar:
                self._tocar(confirmar)
                continue
            arquivo = next((n for n in nos if self._rotulo(n).startswith("cnpj_")), None)  # lista de arquivos
            fotos = [n for n in nos if re.match(r"(photo|foto|image|imagem)", self._rotulo(n))]  # seletor de fotos
            escolha = arquivo or (min(fotos, key=lambda n: (n["y"], n["x"])) if fotos else None)
            if escolha and not escolheu:
                self._tocar(escolha)
                escolheu = True
        return "anexada" if escolheu else "escolher"

    def conectar_gerenciador(self, lista_dados, imagem=""):
        """Vai sozinho pelas telas da ligação Promover → Gerenciador de Anúncios e preenche os formulários
        com os dados do CNPJ. Para antes de Continue/Confirm. Manda ("gerenciador", estado, detalhe)."""
        dados = self._dados_empresa(lista_dados)
        if imagem and os.path.isfile(imagem):  # deixa a imagem do CNPJ pronta (a mais nova da galeria)
            try:
                self.enviar_foto(imagem, prefixo="cnpj", avisar=False)
            except AdbErro:
                pass
        if self.email_login:
            self.preparar_codigo_auto(self.email_login)
        try:
            foco = self._foco()
            nav = self._achar_navegador() or self.CHROME
            if self.TIKTOK not in foco and TIKTOK_STUDIO not in foco and nav not in foco:
                self.avisar("Abrindo o TikTok…")  # emulador recém-ligado ou o TikTok fechado: abre sozinho
                self.shell("monkey", "-p", self.TIKTOK, "-c", "android.intent.category.LAUNCHER", "1")
                time.sleep(10)
        except AdbErro:
            pass
        razao = dados.get("Razão social", "")
        sem_acento = self._sem_acento(razao).lower()
        acento_perdido = razao != self._sem_acento(razao) and not getattr(self, "adbkb_ativo", False)
        try:
            tocados, ocr = [], False
            for _ in range(30):
                nos = [n for n in self.ler_tela() if n.get("package") in self.PACOTES_GERENCIADOR]
                foco = self._foco()
                usou_ocr = ocr or (not nos and any(p in foco for p in self.PACOTES_GERENCIADOR))
                if usou_ocr:  # botões que o app desenha sem nome (Promover do Studio, páginas do Promover)
                    nos = nos + self._ler_tela_ocr()
                ocr = False
                if not nos:
                    if TIKTOK_STUDIO in foco:  # a tela inicial do Studio anima sem parar e não deixa ler
                        return self.ui.put(("gerenciador", "erro", "não consigo ler a tela inicial do TikTok "
                                            "Studio. Abra o Promover pelo app TikTok (Perfil → ☰ → TikTok "
                                            "Studio → Promover) e clique de novo"))
                    return self.ui.put(("gerenciador", "erro", "o TikTok não está aberto no emulador"))
                todos = " | ".join(self._rotulo(n) for n in nos)
                if any(t in todos for t in ("promover esta integrado com o gerenciador",
                                            "promote is integrated with")):
                    return self.ui.put(("gerenciador", "pronto", ""))
                if any(t in todos for t in ("promote unavailable", "promover indisponivel", "scheduled maintenance",
                                            "manutencao programada")):
                    return self.ui.put(("gerenciador", "erro", self.MSG_PROMOVER_FORA))
                if any(t in todos for t in ("something went wrong", "algo deu errado")):
                    tentar = self._achar(nos, "retry", "tentar novamente", "tentar de novo")
                    if tentar and tocados.count("retry") < 2:
                        tocados.append("retry")
                        self._tocar(tentar)
                        time.sleep(4)
                        continue
                    return self.ui.put(("gerenciador", "erro", self.MSG_PROMOVER_FORA))
                web = "ads.tiktok.com" in todos or "tiktok for business" in todos
                if not web and "€" in todos:
                    return self.ui.put(("gerenciador", "euro", ""))
                if web and re.search(r"\| (eur|usd)( |$)", todos) and "| brl" not in todos:
                    return self.ui.put(("gerenciador", "euro", ""))

                campo = None if usou_ocr else self._campo_codigo(nos)
                if campo and "tax status" not in todos and "business name" not in todos:  # pediu código do e-mail
                    if tocados.count("codigo") >= 3 or not self._pedir_codigo(campo, "gerenciador"):
                        return self.ui.put(("gerenciador", "erro", "o TikTok pediu o código do e-mail e ele "
                                            "não chegou. Clique de novo para tentar outra vez"))
                    tocados.append("codigo")
                    time.sleep(4)
                    continue
                if "tax status" in todos or "postal code" in todos:  # 2º formulário: imposto
                    feitos, _ = self._preencher_formulario(dados)
                    estado = self._escolher_estado(dados.get("UF", ""))
                    anexo = self._anexar_cnpj() if imagem else ""
                    return self.ui.put(("gerenciador", "imposto", (feitos, estado, anexo)))
                if "integrate promote" in todos or "business name" in todos:  # 1º formulário: empresa
                    ddi = self._acertar_ddi()  # antes do número: trocar o país pode limpar o campo
                    for _ in range(4):  # volta ao topo do formulário
                        self._rolar(self.ler_tela(), para_baixo=False)
                    feitos, _ = self._preencher_formulario(
                        dados, trocar=lambda chave, atual: chave == "Razão social" and razao
                        and self._sem_acento(atual).strip().lower() != sem_acento)
                    termos = self._achar_rolando("by clicking here, you agree to tiktok commercial")
                    if termos:
                        self._marcar_termo(termos, "by clicking here, you agree to tiktok commercial")
                    acento = acento_perdido and "Razão social" in feitos
                    anexo = self._anexar_cnpj() if imagem else ""
                    return self.ui.put(("gerenciador", "empresa", (feitos, ddi, acento, anexo)))

                passo = None
                no_studio = (any(t in todos for t in self.TELA_STUDIO)  # ou o título "TikTok Studio" lá em cima
                             or any(self._rotulo(n) == "tiktok studio" and n["y"] < 160 for n in nos))
                if any(t in todos for t in ("deseja acessar sua conta", "wants to access your",
                                            "would like to access your")):
                    passo = ("continuar", self._achar(nos, "continuar", "continue"))
                elif self._achar(nos, *self.BOTAO_COMECAR):
                    self._marcar_termo(nos, "ao clicar aqui, voce concorda", "by clicking here, you agree")
                    passo = ("comecar", self._achar(self.ler_tela(), *self.BOTAO_COMECAR))
                elif self._achar(nos, "configurar", "set up") and "ads manager" in todos:
                    return self.ui.put(("gerenciador", "euro", ""))
                elif any(t in todos for t in ("welcome to promote", "boas-vindas ao promover", "bem-vindo ao promover")):
                    fechar = (self._achar(nos, "close", "fechar", "x")  # o "x" da janelinha de apresentação
                              or {"x": 50, "y": 140})
                    passo = ("fechar", fechar)
                else:
                    no_promover = (all(self._achar(nos, t) for t in ("criar", "painel", "meu"))
                                   or all(self._achar(nos, t) for t in ("create", "dashboard", "mine")))
                    pagador = "beneficiario e pagador" in todos or "beneficiary and payer" in todos
                    for nome, rotulos in (("ads", self.BOTAO_ADS), ("meu", ("meu", "mine")),
                                          ("promover", ("promover", "promote")), ("criar", ("criar promocao",)),
                                          ("studio", ("tiktok studio",)), ("menu", ("profile menu", "menu do perfil")),
                                          ("perfil", ("profile", "perfil"))):
                        if (nome == "promover" and (no_promover or "SparkActivity" in foco)) or (
                                nome == "studio" and no_studio):
                            continue  # é o título da tela em que já está
                        alvo = self._achar(nos, *rotulos, inicio=nome == "ads")
                        if nome == "meu" and (not alvo or alvo.get("selected") == "true" or pagador
                                              or tocados.count("meu") >= 2):
                            continue  # já está na aba Meu
                        if alvo:
                            passo = (nome, alvo)
                            break
                    if not passo and no_promover and "meu" in tocados:  # o aviso do Ads Manager com outro texto
                        alvo = next((n for n in nos if "ads manager" in self._rotulo(n)
                                     and n.get("enabled") != "false"), None)
                        if alvo:
                            passo = ("ads", alvo)
                    if not passo and no_promover and pagador and usou_ocr:
                        if "rolar_meu" not in tocados:  # o aviso pode estar mais abaixo
                            tocados.append("rolar_meu")
                            self._rolar(nos)
                            ocr = True
                            continue
                        return self.ui.put(("gerenciador", "erro", "cheguei na aba Meu do Promover, mas o TikTok "
                                                "não mostra o aviso \"Tenha mais vantagens com o Ads Manager\" "
                                                "nesta conta. Ele costuma aparecer só em conta profissional "
                                                "(Empresa). Se o aviso aparecer, toque nele e clique aqui de novo"))
                if not passo or not passo[1]:
                    if not usou_ocr:  # antes de desistir ou rolar, lê a tela pela imagem
                        ocr = True
                        continue
                    if no_studio:  # o botão Promover fica mais abaixo (More Tools)
                        self._rolar(nos)
                        tocados.append("rolar")
                        if tocados.count("rolar") > 5:
                            break
                        continue
                    if "SparkActivity" in foco and tocados[-2:] == ["nada", "nada"] and tocados.count("voltar") < 2:
                        self.tecla(4)  # página do Promover que ficou branca: volta e entra de novo
                        tocados.append("voltar")
                        time.sleep(2)
                        continue
                    time.sleep(2)
                    tocados.append("nada")
                    if tocados[-3:] == ["nada"] * 3:
                        break
                    continue
                if tocados[-3:].count(passo[0]) == 3:  # tocou 3 vezes no mesmo e não saiu do lugar
                    break
                tocados.append(passo[0])
                self._tocar(passo[1])
                time.sleep(4 if passo[0] in ("continuar", "comecar", "promover") else 2.5)  # o site demora a abrir
            self.ui.put(("gerenciador", "erro", "não achei a próxima tela. Abra o TikTok em Perfil → ☰ → "
                                                "TikTok Studio → Promover e tente de novo"))
        except AdbErro as e:
            self.ui.put(("gerenciador", "erro", str(e)))

    def _achar_rolando(self, inicio_texto):
        """Rola para baixo até aparecer um texto que começa com `inicio_texto`. Devolve a tela ou None."""
        for _ in range(5):
            nos = self.ler_tela()
            if self._achar(nos, inicio_texto, inicio=True):
                return nos
            self._fechar_teclado()
            self._rolar(nos)
        return None

    def _acertar_ddi(self):
        """O site começa o telefone com AE +971: troca para BR +55. Devolve True se ficou +55."""
        for para_baixo in (True, False):
            for _ in range(4):
                nos = self.ler_tela()
                ddi = next((n for n in nos if re.fullmatch(r"[a-z]{2} \+\d{1,4}", self._rotulo(n))), None)
                if ddi:
                    if self._rotulo(ddi) == "br +55":
                        return True
                    return self._escolher_na_lista(ddi, (r"^br \+55$", r"brazil|brasil"), "Brazil")
                self._rolar(nos, para_baixo)
        return False

    def _escolher_estado(self, uf):
        """Escolhe o estado (State/Province) pela UF do CNPJ. Devolve o nome do estado ou ""."""
        nome = self.ESTADOS.get(uf.strip().upper(), "")
        if not nome:
            return ""
        for _ in range(4):
            nos = self.ler_tela()
            rotulo = self._achar(nos, "state/province")
            if rotulo:
                caixa = next((n for n in sorted(nos, key=lambda n: n["y1"]) if n["y1"] > rotulo["y1"] + 10
                              and self._rotulo(n) in ("please select", "selecione", nome.lower())), None)
                if caixa and self._rotulo(caixa) == nome.lower():
                    return nome
                if caixa and self._escolher_na_lista(caixa, (rf"^{nome.lower()}$",), nome):
                    nos = self.ler_tela()  # confere: a caixa agora mostra o estado?
                    if any(self._rotulo(n) == nome.lower() and abs(n["y"] - caixa["y"]) < 300 for n in nos):
                        return nome
                return ""
            self._rolar(nos, para_baixo=False)
        return ""

    def preencher(self, tipo, texto, atraso_s, resumo, avancar):
        """Acha o campo do tipo, toca nele, apaga o que tiver e cola (ou digita) o texto."""
        self.parar.clear()
        nos = self.ler_tela()
        campo = self.achar_campo(nos, tipo)
        if tipo == "email" and not campo:
            nos = self.ir_para_email(nos)
            campo = self.achar_campo(nos, tipo)
        if not campo and any(n.get("focused") == "true" and "EditText" in n.get("class", "")
                             and self.de_outro_tipo(n, tipo) for n in nos):
            self.ui.put(("campo_errado", tipo))  # ex.: a senha iria parar no campo de e-mail
            return
        if campo:
            self.shell("input", "touchscreen", "tap", str(campo["x"]), str(campo["y"]))
            time.sleep(0.4)
            atual, dica = campo.get("text", ""), campo.get("hint", "")
            if atual and atual != dica:  # já tinha algo escrito: apaga tudo antes
                self.shell("input", "keycombination", "113", "29")  # Ctrl+A
                self.tecla(67)  # Delete
        if re.fullmatch(r"[A-Za-z0-9@._+-]+", texto):
            # E-mail, senha e código: digita direto. A área de transferência do PC nem sempre chega ao emulador.
            self._texto_fallback = None
            self.shell("input", "text", texto)
            self.ui.put(("enviado", resumo))
        elif self.cfg["modo"] == "digitar":
            self.digitar(texto, False, resumo)
        else:
            self.colar(False, atraso_s, resumo)
            if campo and tipo != "senha" and not self.texto_no_campo(tipo, texto):
                time.sleep(1.0)
                if getattr(self, "_sem_wl_copy", False):
                    self.shell("input", "text", self._texto_shell(self._sem_acento(texto)))
                else:
                    self.tecla(KEYCODE_PASTE)
                if not self.texto_no_campo(tipo, texto):
                    self.ui.put(("campo_vazio", tipo))
                    return
        botao = ""
        if avancar:
            time.sleep(0.8)
            botao = self.tocar_avancar()
        self.ui.put(("campo", tipo, bool(campo), botao))

    # --- data de nascimento (roleta de dia / mês / ano do cadastro)

    MESES = ("jan", ("feb", "fev"), "mar", ("apr", "abr"), ("may", "mai"), "jun", "jul", ("aug", "ago"),
             ("sep", "set"), ("oct", "out"), "nov", ("dec", "dez"))

    @classmethod
    def _valor_roleta(cls, texto):
        """("ano"|"mes"|"num", valor) de um item da roleta, ou None."""
        s = texto.strip().lower().rstrip(".")
        if re.fullmatch(r"(19|20)\d\d", s):
            return "ano", int(s)
        if re.fullmatch(r"\d{1,2}", s) and 1 <= int(s) <= 31:
            return "num", int(s)
        for i, m in enumerate(cls.MESES, 1):
            if any(s.startswith(x) for x in (m if isinstance(m, tuple) else (m,))) and s.isalpha():
                return "mes", i
        return None

    def _colunas_roleta(self, nos, xs=None, mes_primeiro=False):
        """Colunas da roleta: {"ano"|"mes"|"dia": {"x", "itens": [(y, valor)], "passo", "centro"}}.
        xs={"dia": x, ...}: usa as posições já descobertas (o tipo de cada coluna não muda ao girar)."""
        alt = max((n["y1"] + n["h"] for n in nos), default=0)
        itens = []
        for n in nos:
            v = self._valor_roleta(n.get("text") or n.get("content-desc") or "")
            if v and n["y"] > alt * 0.3:  # a roleta fica na parte de baixo da tela
                itens.append((n["x"], n["y"], v))
        grupos = []  # junta por coluna (mesmo x, com folga)
        for x, y, v in sorted(itens):
            if grupos and abs(grupos[-1]["x"] - x) < 40:
                grupos[-1]["itens"].append((y, v))
            else:
                grupos.append({"x": x, "itens": [(y, v)]})
        cols = {}
        for g in grupos:
            if len(g["itens"]) < 2:
                continue
            g["itens"].sort()
            tipos = {v[0] for _, v in g["itens"]}
            tipo = "ano" if tipos == {"ano"} else "mes" if "mes" in tipos else "num" if tipos == {"num"} else None
            if not tipo:
                continue
            ys = [y for y, _ in g["itens"]]
            difs = sorted(b - a for a, b in zip(ys, ys[1:]) if b > a)
            g["passo"] = difs[len(difs) // 2] if difs else 0
            g["centro"] = (ys[0] + ys[-1]) / 2
            g["itens"] = [(y, v[1]) for y, v in g["itens"]]
            g["tipo"] = tipo
            if g["passo"] > 5:
                cols.setdefault(tipo, []).append(g)
        todas = [g for gs in cols.values() for g in gs]
        if todas:  # as colunas dividem a mesma linha do meio; a mais cheia dá o meio certo
            centro = max(todas, key=lambda g: len(g["itens"]))["centro"]
            for g in todas:
                g["centro"] = centro
        if xs:
            return {k: min(todas, key=lambda g: abs(g["x"] - x)) for k, x in xs.items()
                    if todas and min(abs(g["x"] - x) for g in todas) < 60}
        out = {}
        if cols.get("ano"):
            out["ano"] = cols["ano"][0]
        if cols.get("mes"):
            out["mes"] = cols["mes"][0]
        nums = sorted(cols.get("num", []), key=lambda g: g["x"])
        if "mes" not in out and len(nums) >= 2:  # mês em número
            dias = [g for g in nums if max(v for _, v in g["itens"]) > 12]  # passou de 12: é o dia
            if len(dias) == 1:
                out["dia"] = dias[0]
                out["mes"] = next(g for g in nums if g is not dias[0])
            else:  # não dá para saber pelos números: vale a ordem do idioma (dia/mês ou mês/dia)
                out["mes"], out["dia"] = (nums[0], nums[1]) if mes_primeiro else (nums[1], nums[0])
        elif nums:
            out["dia"] = nums[0]
        return out

    def _girar_coluna(self, chave, alvo, x, tentativas=12):
        """Gira a coluna da roleta que fica em `x` até o valor do meio ser `alvo`."""
        for _ in range(tentativas):
            nos = self.ler_tela()
            col = self._colunas_roleta(nos, {chave: x}).get(chave)
            if not col:
                return False
            alt = max((n["y1"] + n["h"] for n in nos), default=2000)
            y_meio, atual = min(col["itens"], key=lambda it: abs(it[0] - col["centro"]))
            if atual == alvo:
                return True
            ys = [y for y, _ in col["itens"]]
            sobe = col["itens"][-1][1] > col["itens"][0][1]  # valores crescem para baixo?
            linhas = (alvo - atual) if sobe else (atual - alvo)
            # Começa na borda da roleta e arrasta (pode passar da roleta: o dedo continua arrastando).
            # Para cima traz os itens de baixo para o meio; para baixo, os de cima.
            if linhas > 0:
                y0 = ys[-1]
                k = min(linhas, max(1, (y0 - 60) // col["passo"]), 12)
                y1 = y0 - k * col["passo"]
            else:
                y0 = ys[0]
                k = min(-linhas, max(1, (alt - 60 - y0) // col["passo"]), 12)
                y1 = y0 + k * col["passo"]
            self.shell("input", "touchscreen", "swipe", str(col["x"]), str(int(y0)), str(col["x"]), str(int(y1)),
                       str(300 + 150 * k))  # devagar: sem embalo, para parar no lugar certo
            time.sleep(0.6)
        return False

    # Roleta desenhada, sem texto na tela (TikTok): só aparecem "Month picker", "Day picker", "Year picker"
    # e o campo de cima com a data escolhida ("November 30, 2006"). Gira pelo tamanho da roleta e confere
    # o valor no campo.
    SELETORES_DATA = (("mes", r"month|m[eê]s"), ("dia", r"\bday|\bdia"), ("ano", r"year|\bano"))

    @classmethod
    def _seletores_data(cls, nos, mes_primeiro=False):
        """{"dia"|"mes"|"ano": nó} das roletas sem texto, pelo nome (ou pela ordem do idioma)."""
        rolos = [n for n in nos if re.search(r"SeekBar|NumberPicker|Picker", n.get("class", ""))
                 and n.get("scrollable") == "true" and not n.get("text")]
        out = {}
        for n in rolos:
            desc = " ".join(n.get(k, "") for k in ("content-desc", "resource-id")).lower()
            for chave, padrao in cls.SELETORES_DATA:
                if chave not in out and re.search(padrao, desc):
                    out[chave] = n
                    break
        if not out and len(rolos) == 3:  # sem nome: vale a ordem da esquerda para a direita
            ordem = ("mes", "dia", "ano") if mes_primeiro else ("dia", "mes", "ano")
            out = dict(zip(ordem, sorted(rolos, key=lambda n: n["x"])))
        return out

    @classmethod
    def _campo_data(cls, nos):
        # Nunca o campo de telefone, e-mail, senha ou código (a data iria parar lá).
        campos = [n for n in nos if "EditText" in n.get("class", "") and n.get("enabled") != "false"
                  and not cls.de_outro_tipo(n, "data")]
        return next((n for n in campos if re.search(r"birth|nasc|anivers|date|data",
                     " ".join(n.get(k, "") for k in ("hint", "text", "resource-id")).lower())),
                    campos[0] if len(campos) == 1 else None)

    @classmethod
    def _data_do_texto(cls, texto, mes_primeiro=False):
        """(dia, mês, ano) de "November 30, 2006", "30 de novembro de 2006" ou "30/11/2006", ou None."""
        s = (texto or "").lower()
        achou = re.search(r"\b(?:19|20)\d\d\b", s)
        if not achou:
            return None
        resto = s[:achou.start()] + " " + s[achou.end():]
        mes = next((v[1] for p in re.findall(r"[^\W\d_]+", resto)
                    for v in [cls._valor_roleta(p)] if v and v[0] == "mes"), None)
        nums = [int(x) for x in re.findall(r"\b\d{1,2}\b", resto)]
        if mes:
            dia = nums[0] if nums else 0
        elif len(nums) >= 2:
            mes, dia = (nums[0], nums[1]) if mes_primeiro else (nums[1], nums[0])
        else:
            return None
        return (dia, mes, int(achou.group())) if 1 <= dia <= 31 and 1 <= mes <= 12 else None

    def _girar_seletor(self, chave, alvo, mes_primeiro, tentativas=15):
        """Gira a roleta sem texto até o campo da data mostrar `alvo` em `chave`."""
        indice = {"dia": 0, "mes": 1, "ano": 2}[chave]
        passo = antes = None
        for _ in range(tentativas):
            nos = self.ler_tela()
            rolo = self._seletores_data(nos, mes_primeiro).get(chave)
            campo = self._campo_data(nos)
            data = self._data_do_texto(campo.get("text", ""), mes_primeiro) if campo else None
            if not rolo or not data:
                return False
            valor = data[indice]
            if valor == alvo:
                return True
            if antes:  # acerta o tamanho da linha pelo que o último arrasto andou
                de, k, linhas = antes
                andou = valor - de
                if andou and (andou > 0) == (linhas > 0) and abs(andou) != k:
                    passo = max(10, passo * k / abs(andou))
            if passo is None:
                passo = rolo["h"] / 3  # mostra 3 linhas: a de cima, a escolhida e a de baixo
            alt = max((n["y1"] + n["h"] for n in nos), default=2000)
            linhas = alvo - valor  # os valores crescem para baixo: arrastar para cima aumenta
            if linhas > 0:
                y0 = rolo["y1"] + rolo["h"] - passo / 2
                k = min(linhas, max(1, int((y0 - 60) // passo)), 10)
                y1 = y0 - k * passo
            else:
                y0 = rolo["y1"] + passo / 2
                k = min(-linhas, max(1, int((alt - 60 - y0) // passo)), 10)
                y1 = y0 + k * passo
            self.shell("input", "touchscreen", "swipe", str(rolo["x"]), str(int(y0)), str(rolo["x"]), str(int(y1)),
                       str(300 + 150 * k))  # devagar: sem embalo, para parar no lugar certo
            time.sleep(0.6)
            antes = (valor, k, linhas)
        return False

    def _girar_rapido(self, alvos, mes_primeiro):
        """Gira as roletas sem texto de uma vez: lê a tela, calcula quantas linhas falta em cada
        roleta, faz todos os arrastos seguidos e só então confere (ler a tela leva ~2,5 s; arrastar, 0,1 s).
        alvos = {"ano": 1997, "mes": 6, "dia": 14}. Devolve True se o campo mostrar a data certa."""
        indice = {"dia": 0, "mes": 1, "ano": 2}
        passos = {}  # tamanho da linha de cada roleta, acertado pelo que andou
        plano = {}   # chave -> (valor antes, linhas pedidas) da última volta
        for _ in range(4):
            nos = self.ler_tela()
            rolos = self._seletores_data(nos, mes_primeiro)
            data = self._data_do_texto((self._campo_data(nos) or {}).get("text", ""), mes_primeiro)
            if not data:
                return False
            if all(data[indice[k]] == v for k, v in alvos.items()):
                return True
            for chave, (antes, pedidas) in plano.items():
                andou = data[indice[chave]] - antes
                if andou and (andou > 0) == (pedidas > 0) and andou != pedidas:
                    passos[chave] = max(10, passos[chave] * abs(pedidas) / abs(andou))
            plano = {}
            alt = max((n["y1"] + n["h"] for n in nos), default=2000)
            for chave in ("ano", "mes", "dia"):  # o dia por último (vale para todo mês até 28)
                rolo = rolos.get(chave)
                if not rolo or chave not in alvos:
                    continue
                linhas = alvos[chave] - data[indice[chave]]  # os valores crescem para baixo
                passo = passos.setdefault(chave, rolo["h"] / 2.9)  # 3 linhas, a do meio um pouco maior
                if linhas:
                    plano[chave] = (data[indice[chave]], linhas)
                while linhas:
                    if linhas > 0:  # arrasta para cima, da linha de baixo
                        y0 = rolo["y1"] + rolo["h"] - passo / 2
                        k = min(linhas, max(1, int((y0 - 60) // passo)))
                        y1 = y0 - k * passo
                    else:  # arrasta para baixo, da linha de cima
                        y0 = rolo["y1"] + passo / 2
                        k = min(-linhas, max(1, int((alt - 60 - y0) // passo)))
                        y1 = y0 + k * passo
                    self.shell("input", "touchscreen", "swipe", str(rolo["x"]), str(int(y0)), str(rolo["x"]),
                               str(int(y1)), str(300 + 150 * k))  # devagar: sem embalo, para no lugar certo
                    linhas -= k if linhas > 0 else -k
                    time.sleep(0.35)
            time.sleep(0.3)
        return False

    def por_data(self, dia, mes, ano, avancar):
        """Põe a data de nascimento: gira a roleta (dia/mês/ano) ou digita num campo de data.
        Manda ("data", ok, detalhe)."""
        try:
            nos = self.ler_tela()
            try:
                local = self.shell("getprop", "persist.sys.locale").strip() or \
                    self.shell("getprop", "ro.product.locale").strip()
            except AdbErro:
                local = ""
            mes_primeiro = local.replace("_", "-").lower() == "en-us"
            cols = self._colunas_roleta(nos, mes_primeiro=mes_primeiro)
            rolos = {} if cols else self._seletores_data(nos, mes_primeiro)
            campo_data = self._campo_data(nos)
            if rolos and campo_data:
                # O campo começa vazio ("Birthday") até mexer numa roleta, pode ter texto digitado à mão
                # (o TikTok não aceita) e só é reescrito quando uma roleta mexe. Desce o ano uma linha
                # antes de tudo: o campo passa a mostrar a data das roletas, e é ela que vale.
                if "mInputShown=true" in self.shell("dumpsys", "input_method", timeout=10):
                    self.tecla(111)  # Esc: fecha o teclado aberto (ele empurra a roleta de lugar)
                    time.sleep(0.6)
                    nos = self.ler_tela()
                    rolos = self._seletores_data(nos, mes_primeiro) or rolos
                rolo = rolos.get("ano") or next(iter(rolos.values()))
                passo = rolo["h"] / 3
                y0 = rolo["y1"] + passo / 2
                self.shell("input", "touchscreen", "swipe", str(rolo["x"]), str(int(y0)), str(rolo["x"]),
                           str(int(y0 + passo)), "450")
                time.sleep(0.8)
                nos = self.ler_tela()
                rolos = self._seletores_data(nos, mes_primeiro)
                campo_data = self._campo_data(nos)
            if rolos and campo_data and self._data_do_texto(campo_data.get("text", ""), mes_primeiro):
                faltou = [nome for chave, nome in (("ano", "ano"), ("mes", "mês"), ("dia", "dia"))
                          if chave not in rolos]
                if faltou:
                    return self.ui.put(("data", False, "não achei a roleta do " + ", ".join(faltou)))
                if not self._girar_rapido({"ano": ano, "mes": mes, "dia": dia}, mes_primeiro):
                    # o jeito rápido não acertou: volta ao devagar, uma roleta por vez, conferindo cada arrasto
                    faltou = [nome for chave, alvo, nome in (("ano", ano, "ano"), ("mes", mes, "mês"),
                                                             ("dia", dia, "dia"))
                              if not self._girar_seletor(chave, alvo, mes_primeiro)]
                    final = self._data_do_texto((self._campo_data(self.ler_tela()) or {}).get("text", ""),
                                                mes_primeiro)
                    if faltou or final != (dia, mes, ano):
                        return self.ui.put(("data", False, "não consegui acertar " + (", ".join(faltou) or "a data")))
            elif cols:
                xs = {k: g["x"] for k, g in cols.items()}
                faltou = [nome for chave, alvo, nome in (("ano", ano, "ano"), ("mes", mes, "mês"), ("dia", dia, "dia"))
                          if chave in cols and not self._girar_coluna(chave, alvo, xs[chave])]
                faltou += [nome for chave, nome in (("ano", "ano"), ("mes", "mês"), ("dia", "dia")) if chave not in cols]
                if faltou:
                    return self.ui.put(("data", False, "não consegui acertar " + ", ".join(faltou)))
            else:
                campo = campo_data
                if not campo:
                    return self.ui.put(("data", False, "esta não é a tela da data de nascimento"))
                self.shell("input", "touchscreen", "tap", str(campo["x"]), str(campo["y"]))
                time.sleep(0.4)
                # Primeiro com o mês pelo nome em inglês ("June 14, 1997"), como o TikTok pede;
                # se o campo não aceitar, só com números.
                depois = None
                for texto in (data_ingles(dia, mes, ano), f"{dia:02d}{mes:02d}{ano}"):
                    atual = (self._campo_data(self.ler_tela()) or {}).get("text", "")
                    if atual and atual != campo.get("hint", ""):  # já tinha algo escrito: apaga tudo antes
                        self.shell("input", "keycombination", "113", "29")  # Ctrl+A
                        self.tecla(67)  # Delete
                    self.shell("input", "text", texto.replace(" ", "%s"))
                    time.sleep(0.5)
                    escrito = (self._campo_data(self.ler_tela()) or {}).get("text", "")
                    depois = self._data_do_texto(escrito, mes_primeiro)
                    if depois == (dia, mes, ano) or (depois is None and escrito.strip()):
                        break  # certo (ou o campo escreve de um jeito que não dá para ler: aceita)
                else:
                    return self.ui.put(("data", False, "o campo de data não aceitou a data digitada"))
            botao = ""
            if avancar:
                time.sleep(0.8)
                botao = self.tocar_avancar()
            self.ui.put(("data", True, botao))
        except AdbErro as e:
            self.ui.put(("data", False, str(e)))

    def limpar_fotos_enviadas(self):
        """Apaga do emulador as fotos que o painel mandou (Pictures/Perfil). Não mexe em outras fotos."""
        try:
            self._rodar(["-s", self._serial(), "shell", "rm", "-rf", PASTA_FOTOS_ANDROID])
            try:
                self._rodar(["-s", self._serial(), "shell", "content", "delete", "--uri",
                             "content://media/external/images/media", "--where",
                             "\"_data LIKE '%/Pictures/Perfil/%'\""])
            except AdbErro:
                pass
            self.ui.put(("status_grav", "Fotos do celular limpas.", "ok"))
        except AdbErro as e:
            self.ui.put(("status_grav", f"Não consegui limpar as fotos do celular: {e}", "erro"))

    def enviar_foto(self, caminho, prefixo="perfil", avisar=True):
        """Copia a foto para a galeria do emulador (Pictures/Perfil), como a mais nova de todas."""
        serial = self._serial()
        ext = os.path.splitext(caminho)[1].lower() or ".jpg"
        destino = f"{PASTA_FOTOS_ANDROID}/{prefixo}_{time.strftime('%Y%m%d_%H%M%S')}{ext}"
        self._rodar(["-s", serial, "shell", "mkdir", "-p", PASTA_FOTOS_ANDROID])
        self._rodar(["-s", serial, "push", caminho, destino], timeout=60)
        self._rodar(["-s", serial, "shell", "touch", destino])  # data de agora: aparece primeiro na galeria
        try:  # avisa a galeria que tem foto nova
            self._rodar(["-s", serial, "shell", "am", "broadcast", "-a",
                         "android.intent.action.MEDIA_SCANNER_SCAN_FILE", "-d", "file://" + destino])
        except AdbErro:
            pass
        if avisar:
            self.ui.put(("foto_enviada", os.path.basename(caminho)))

    def curtir(self):
        """Toque duplo no meio do vídeo do TikTok ou do TikTok Studio (só curte, nunca tira a curtida)."""
        foco = (re.search(r"mCurrentFocus=.*", self.shell("dumpsys", "window", timeout=10)) or [""])[0]
        if self.TIKTOK not in foco and TIKTOK_STUDIO not in foco:
            raise AdbErro("Abra o TikTok Studio (ou o TikTok) num vídeo para curtir.")
        if re.search(r"(?i)signup|login", foco):
            raise AdbErro("Entre numa conta do TikTok Studio antes de curtir.")
        if not getattr(self, "_tam", None):
            self._tam = self._tamanho()
        x, y = self._tam[0] // 2, int(self._tam[1] * 0.45)
        # cmd input roda dentro do Android: os dois toques saem a ~75 ms um do outro (toque duplo)
        self.shell(f"cmd input tap {x} {y}; cmd input tap {x} {y}")
        self.ui.put(("curtido",))

    # --- bio e foto direto no perfil do TikTok (navega pelos botões da tela)

    TIKTOK = "com.zhiliaoapp.musically"
    ROTULOS = {
        "perfil": ("Profile", "Perfil", "Me", "Eu"),
        "editar": ("Edit profile", "Editar perfil", "Set up profile", "Configurar perfil"),
        "bio": ("Bio", "Add a bio", "Add bio", "Adicionar bio", "Adicionar biografia", "Biografia"),
        "salvar": ("Save", "Salvar", "Done", "Concluído", "Concluir", "Confirm", "Confirmar"),
        "trocar_foto": ("Change photo", "Alterar foto", "Trocar foto", "Mudar foto", "Change profile photo",
                        "Alterar foto de perfil"),
        "galeria": ("Select from gallery", "Choose from library", "Choose from gallery", "Upload photo",
                    "Select from album", "Select photo", "Selecionar da galeria", "Escolher da galeria",
                    "Escolher da biblioteca", "Carregar foto", "Galeria", "Gallery"),
        "confirmar_foto": ("Save", "Confirm", "Next", "Done", "Use photo", "Salvar", "Confirmar", "Avançar",
                           "Próximo", "Concluir", "Usar foto"),
        # janelas que aparecem no caminho: permissões e avisos
        "avisos": ("Allow", "Allow all", "While using the app", "Only this time", "Permitir", "Permitir tudo",
                   "Durante o uso do app", "Só esta vez", "Not now", "Agora não", "Skip", "Pular", "Got it",
                   "Entendi", "Maybe later", "Mais tarde"),
    }

    @staticmethod
    def _rotulo_de(n):
        return (n.get("text") or n.get("content-desc") or "").strip()

    def _achar_rotulo(self, nos, chave, so_embaixo=False):
        altura = max((n["y1"] + n["h"] for n in nos), default=1)
        rotulos = [r.lower() for r in self.ROTULOS[chave]]
        achados = []
        for n in nos:
            r = self._rotulo_de(n).lower()
            if not r or (so_embaixo and n["y"] < altura * 0.85):
                continue
            if r in rotulos:
                achados.append((rotulos.index(r), n))
        return min(achados, key=lambda x: x[0])[1] if achados else None

    def esperar_tocar(self, chave, segundos=10, so_embaixo=False):
        """Espera aparecer um botão do tipo `chave` e toca nele. Fecha avisos no caminho."""
        fim = time.monotonic() + segundos
        while time.monotonic() < fim and not self.parar.is_set():
            nos = self.ler_tela()
            n = self._achar_rotulo(nos, chave, so_embaixo)
            if n:
                self.shell("input", "touchscreen", "tap", str(n["x"]), str(n["y"]))
                time.sleep(1.2)
                return True
            aviso = self._achar_rotulo(nos, "avisos") if chave != "avisos" else None
            if aviso:
                self.shell("input", "touchscreen", "tap", str(aviso["x"]), str(aviso["y"]))
            time.sleep(1.0)
        return False

    def _falhou_perfil(self, tipo, o_que):
        """Guarda a tela onde travou (para ajustar depois) e avisa."""
        try:
            with open(os.path.join(PASTA, "tela_travou.xml"), "w", encoding="utf-8") as f:
                f.write(getattr(self, "ultima_tela", ""))
        except OSError:
            pass
        textos = [self._rotulo_de(n) for n in self.ler_tela()]
        registrar(f"perfil ({tipo}): não achei {o_que}. Na tela: {', '.join(t for t in textos if t)[:600]}")
        self.ui.put(("perfil", tipo, False, f"não achei \"{o_que}\""))

    def abrir_editar_perfil(self, tipo):
        foco = self.shell("dumpsys", "window", timeout=10)
        if self.TIKTOK not in (re.search(r"mCurrentFocus=.*", foco) or [""])[0]:
            self.abrir_app(self.TIKTOK)
            time.sleep(4)
        if self._achar_rotulo(self.ler_tela(), "editar"):
            return self.esperar_tocar("editar", 3)
        if not self.esperar_tocar("perfil", 7, so_embaixo=True):
            self._falhou_perfil(tipo, "Perfil (barra de baixo)")
            return False
        if not self.esperar_tocar("editar", 12):
            self._falhou_perfil(tipo, "Editar perfil")
            return False
        return True

    def perfil_bio(self, texto, atraso_s):
        """Perfil → Editar perfil → Bio → escreve → Salvar. O texto já deve estar copiado no PC."""
        self.parar.clear()
        if not self.abrir_editar_perfil("bio"):
            return
        if not self.esperar_tocar("bio", 10):
            return self._falhou_perfil("bio", "Bio")
        time.sleep(1)
        nos = self.ler_tela()
        campo = self.achar_campo(nos, "bio") or next((n for n in nos if "EditText" in n.get("class", "")), None)
        if not campo:
            return self._falhou_perfil("bio", "o campo da bio")
        self.shell("input", "touchscreen", "tap", str(campo["x"]), str(campo["y"]))
        time.sleep(0.4)
        self.shell("input", "keycombination", "113", "29")
        self.tecla(67)
        self.colar(False, atraso_s, "bio")
        if not self.texto_no_campo("bio", texto):
            time.sleep(1.0)
            if getattr(self, "_sem_wl_copy", False):
                self.shell("input", "text", self._texto_shell(self._sem_acento(texto)))
            else:
                self.tecla(KEYCODE_PASTE)
            if not self.texto_no_campo("bio", texto):
                return self.ui.put(("perfil", "bio", False, "o texto não chegou ao emulador"))
        if not self.esperar_tocar("salvar", 8):
            return self._falhou_perfil("bio", "Salvar")
        self.ui.put(("perfil", "bio", True, ""))

    @staticmethod
    def _primeira_foto(nos):
        """A primeira miniatura da grade da galeria (em cima à esquerda)."""
        largura = max((n["x1"] + n["w"] for n in nos), default=1)
        altura = max((n["y1"] + n["h"] for n in nos), default=1)
        celulas = [n for n in nos if largura * 0.15 <= n["w"] <= largura * 0.5 and abs(n["w"] - n["h"]) <= n["w"] * 0.25
                   and altura * 0.1 < n["y1"] < altura * 0.85 and not n.get("text")
                   and (n.get("clickable") == "true" or "Image" in n.get("class", ""))]
        return min(celulas, key=lambda n: (n["y1"] // 20, n["x1"])) if celulas else None

    def perfil_foto(self, caminho):
        """Manda a foto à galeria e troca a foto do perfil por ela (a mais nova da galeria)."""
        self.parar.clear()
        self.enviar_foto(caminho)
        time.sleep(1)
        if not self.abrir_editar_perfil("foto"):
            return
        if not self.esperar_tocar("trocar_foto", 10):
            return self._falhou_perfil("foto", "Trocar foto")
        if not self.esperar_tocar("galeria", 10):
            return self._falhou_perfil("foto", "Escolher da galeria")
        foto, fim = None, time.monotonic() + 12
        while not foto and time.monotonic() < fim:
            time.sleep(1.5)
            nos = self.ler_tela()
            aviso = self._achar_rotulo(nos, "avisos")
            if aviso:  # pedido de permissão para ver as fotos
                self.shell("input", "touchscreen", "tap", str(aviso["x"]), str(aviso["y"]))
                continue
            foto = self._primeira_foto(nos)
        if not foto:
            return self._falhou_perfil("foto", "a primeira foto da galeria")
        self.shell("input", "touchscreen", "tap", str(foto["x"]), str(foto["y"]))
        time.sleep(2)
        if not self.esperar_tocar("confirmar_foto", 10):  # tela de recorte
            return self._falhou_perfil("foto", "Salvar/Confirmar da foto")
        self.esperar_tocar("confirmar_foto", 4)  # às vezes tem uma segunda confirmação
        self.ui.put(("perfil", "foto", True, ""))

    def ligar_emulador(self, avd=None):
        self.ui.put(("emulador", "ligando", ""))
        try:
            self._ligar_emulador(avd)
        except AdbErro as e:
            self.ui.put(("emulador", "falhou", str(e)))

    # --- reinstalar o emulador do zero (apaga o aparelho virtual e liga com wipe data + cold boot)

    @staticmethod
    def pasta_avd(avd):
        """Pasta <avd>.avd do aparelho virtual, ou None."""
        homes = [os.environ.get("ANDROID_AVD_HOME", "")]
        if os.environ.get("ANDROID_USER_HOME"):
            homes.append(os.path.join(os.environ["ANDROID_USER_HOME"], "avd"))
        if os.environ.get("ANDROID_SDK_HOME"):
            homes.append(os.path.join(os.environ["ANDROID_SDK_HOME"], ".android", "avd"))
        homes.append(os.path.expanduser(os.path.join("~", ".android", "avd")))
        for h in filter(None, homes):
            ini = os.path.join(h, avd + ".ini")
            if os.path.isfile(ini):
                try:
                    with open(ini, encoding="utf-8", errors="replace") as f:
                        for linha in f:
                            chave, _, valor = linha.partition("=")
                            if chave.strip() == "path" and os.path.isdir(valor.strip()):
                                return valor.strip()
                except OSError:
                    pass
            pasta = os.path.join(h, avd + ".avd")
            if os.path.isdir(pasta):
                return pasta
        return None

    def desligar_emuladores(self, espera=40):
        """Fecha todos os emuladores (adb emu kill; se não fecharem, mata o processo)."""
        self.parar_bateria(devolver_real=False)  # o celular vai desligar: não há bateria para devolver
        self.parar_acelerometro(deixar_parado=False)
        try:
            ligados = self._emuladores_adb()
        except AdbErro:
            ligados = {}
        for s in ligados:
            try:
                self._rodar(["-s", s, "emu", "kill"], timeout=10)
            except AdbErro:
                pass
        fim = time.monotonic() + espera
        while ligados and time.monotonic() < fim:
            time.sleep(1.5)
            try:
                ligados = self._emuladores_adb()
            except AdbErro:
                break
        if WINDOWS:  # garante que nenhum processo do emulador segura os arquivos do aparelho
            for exe in ("qemu-system-x86_64.exe", "qemu-system-x86_64-headless.exe",
                        "qemu-system-aarch64.exe", "emulator.exe"):
                subprocess.run(["taskkill", "/F", "/T", "/IM", exe], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            time.sleep(2)

    def reinstalar_emulador(self, avd=None):
        self.mexendo_emulador_ate = time.monotonic() + 1200  # o vigia de travamento espera
        self.ui.put(("emulador", "ligando", ""))
        try:
            if self.waydroid:
                raise AdbErro("No Waydroid isso é feito pelo terminal: sudo waydroid init -f "
                              "(apaga tudo). Depois rode o instalador de novo.")
            emu, avds = self.listar_avds()
            self.ui.put(("avds", avds))
            if not avds:
                raise AdbErro("Nenhum aparelho virtual criado. Crie um no Android Studio (Device Manager).")
            avd = next((a for a in (avd, self.cfg.get("avd")) if a in avds), avds[0])
            pasta = self.pasta_avd(avd)
            if not pasta:
                raise AdbErro(f"Não achei a pasta do aparelho virtual {avd} (.android\\avd).")
            config = os.path.join(pasta, "config.ini")
            try:
                with open(config, "rb") as f:
                    conteudo = f.read()
            except OSError as e:
                raise AdbErro(f"Não consegui ler o config.ini de {avd}: {e}")

            self.avisar("Desligando o emulador…")
            self.desligar_emuladores()

            # "Desinstala": tira a pasta inteira do aparelho (dados, snapshots, sdcard, cache)...
            self.avisar(f"Apagando o aparelho virtual {avd}…")
            velha = f"{pasta}.apagando-{int(time.time())}"
            fim = time.monotonic() + 30
            while True:
                try:
                    os.rename(pasta, velha)
                    break
                except OSError as e:
                    if time.monotonic() > fim:
                        raise AdbErro(f"Não consegui apagar o aparelho (arquivo em uso?): {e}. "
                                      "Feche o emulador e o Android Studio e tente de novo.")
                    time.sleep(2)
            # ...e "reinstala": pasta nova só com a configuração do aparelho.
            try:
                os.makedirs(pasta)
                with open(config, "wb") as f:
                    f.write(conteudo)
            except OSError as e:
                try:  # devolve o aparelho antigo para não ficar sem nenhum
                    shutil.rmtree(pasta, ignore_errors=True)
                    os.rename(velha, pasta)
                except OSError:
                    pass
                raise AdbErro(f"Não consegui recriar o aparelho virtual: {e}")
            shutil.rmtree(velha, ignore_errors=True)
            if os.path.exists(velha):
                registrar(f"reinstalar emulador: sobrou a pasta antiga {velha}")
            registrar(f"emulador {avd} reinstalado do zero")
            # aparelho zerado: deixa leve de novo
            self.cfg["leve_android"] = [x for x in self.cfg.get("leve_android", []) if x.split("#")[0] != avd]

            self.adbkb_ativo = False
            self._ligar_emulador(avd, ["-wipe-data", "-no-snapshot-load"], limite_s=480,
                                 aviso=f"Ligando {avd} do zero (wipe data + cold boot)… "
                                       "o primeiro boot pode levar alguns minutos.")
        except AdbErro as e:
            self.ui.put(("emulador", "falhou", str(e)))

    def _valores_leves(self):
        """CONFIG_LEVE mais a memória, os núcleos e o vídeo escolhidos no ⚙."""
        valores = dict(CONFIG_LEVE)
        if int(self.cfg.get("ram_emulador_mb") or 0) > 0:
            valores["hw.ramSize"] = str(int(self.cfg["ram_emulador_mb"]))
        if int(self.cfg.get("nucleos_emulador") or 0) > 0:
            valores["hw.cpu.ncore"] = str(int(self.cfg["nucleos_emulador"]))
        if self.cfg.get("gpu_emulador"):
            valores["hw.gpu.mode"] = str(self.cfg["gpu_emulador"])
        return valores

    def _config_leve(self, avd):
        """Deixa o config.ini do aparelho leve (CONFIG_LEVE + RAM/núcleos/GPU do textos.json)."""
        if not self.cfg.get("emulador_leve", True):
            return
        pasta = self.pasta_avd(avd)
        if not pasta or not os.path.isfile(os.path.join(pasta, "config.ini")):
            return
        valores = self._valores_leves()
        try:
            if ajustar_config_ini(os.path.join(pasta, "config.ini"), valores):
                registrar(f"emulador {avd}: config.ini deixado leve")
        except OSError as e:
            registrar(f"emulador {avd}: não consegui deixar o config.ini leve ({e})")

    def _android_leve(self, avd, serial):
        """Uma vez por aparelho (e de novo quando VERSAO_LEVE sobe): desliga animações, Bluetooth e buscas
        de rede em segundo plano, e desativa os apps pesados do Google."""
        marca = f"{avd}#{VERSAO_LEVE}"
        if not self.cfg.get("emulador_leve", True) or marca in self.cfg.setdefault("leve_android", []):
            return
        self.avisar("Deixando o emulador leve (só desta vez)…")
        for chave, valor in AJUSTES_LEVES:
            try:
                self._rodar(["-s", serial, "shell", "settings", "put", "global", chave, valor])
            except AdbErro:
                pass
        try:
            self._rodar(["-s", serial, "shell", "svc", "bluetooth", "disable"])
        except AdbErro:
            pass
        for pacote in APPS_PESADOS:
            try:
                self._rodar(["-s", serial, "shell", "pm", "disable-user", "--user", "0", pacote], timeout=20)
            except AdbErro:
                pass  # app não existe nesta imagem
        for pacote in APPS_RELIGAR:
            try:
                self._rodar(["-s", serial, "shell", "pm", "enable", pacote], timeout=20)
            except AdbErro:
                pass
        self.cfg["leve_android"] = [x for x in self.cfg["leve_android"] if x.split("#")[0] != avd] + [marca]
        self.ui.put(("salvar",))
        registrar(f"emulador {avd}: animações e Bluetooth desligados, apps pesados desativados")

    # --- Akmgen no emulador do Android Studio (pasta akmgen/): aparelho novo e bateria simulada.
    # No Waydroid quem faz isto são os scripts .sh (_akmgen_antes / _akmgen_depois).

    def _modelo_ativo(self):
        """O 📱 modelo fixo (ramdisk) vale aqui? Só no emulador do Android Studio, com a pasta akmgen/."""
        return bool(akmgen) and not self.waydroid and self.cfg.get("emu_modelo_fixo", True)

    def _sortear_aparelho(self):
        """Escolhe outro Samsung/Pixel (ou a marca do ⚙) com número de série novo e guarda no textos.json."""
        anterior = self.cfg.get("emu_perfil") or self.cfg.get("emu_aparelho_ultimo") or ""
        try:
            nome, perfil = akmgen.fingerprint.escolher_perfil(self.cfg.get("emu_marca") or "", anterior)
        except akmgen.AkmgenErro:  # marca que não existe mais na lista: volta ao padrão
            nome, perfil = akmgen.fingerprint.escolher_perfil("", anterior)
        self.cfg.update(emu_perfil=nome, emu_aparelho_ultimo=nome,
                        emu_serial_aparelho=akmgen.fingerprint.gerar_serial())
        self.ui.put(("salvar",))
        registrar(f"Akmgen: aparelho sorteado -> {perfil['manufacturer']} {perfil['model']}")
        return nome, perfil

    def _modelo_fixo(self, avd, emu):
        """(argumentos do emulador, "aparelho|série") do 📱 modelo fixo (akmgen/ramdisk.py).
        ([], "") se estiver desligado ou se a imagem não servir: aí liga com o modelo original."""
        self.modelo_no_boot = False
        if not self._modelo_ativo():
            return [], ""
        pasta = self.pasta_avd(avd)
        if not pasta:
            return [], ""
        if self.cfg.get("emu_perfil") not in akmgen.PERFIS or self.cfg.get("emu_aparelho_novo"):
            self._sortear_aparelho()
            self.modelo_no_boot = bool(self.cfg.get("emu_aparelho_novo"))
        nome = self.cfg["emu_perfil"]
        serial = self.cfg.get("emu_serial_aparelho") or ""
        if not serial:
            serial = self.cfg["emu_serial_aparelho"] = akmgen.fingerprint.gerar_serial()
            self.ui.put(("salvar",))
        sdk = os.path.dirname(os.path.dirname(os.path.abspath(emu)))  # <sdk>\emulator\emulator.exe
        try:
            imagem = akmgen.ramdisk.pasta_imagem(pasta, sdk)
            release = (akmgen.ramdisk.release_da_imagem(imagem) if imagem else "") or akmgen.PERFIS[nome]["release"]
            props, _, _ = akmgen.fingerprint.props_do_perfil(akmgen.PERFIS[nome], release, serial)
            args = akmgen.ramdisk.preparar(pasta, sdk, props)
        except (akmgen.ramdisk.RamdiskErro, OSError, ValueError, IndexError) as e:
            registrar(f"emulador {avd}: modelo fixo não deu, liga com o original ({e})")
            return [], ""
        return args, f"{nome}|{serial}"

    def _numero_novo(self, serial):
        """Número de telefone novo pelo console do emulador. Devolve o número ("" se não deu)."""
        numero = akmgen.fingerprint.trocar_numero(serial)
        if numero:
            registrar(f"Akmgen: número novo {akmgen.fingerprint.mostra_numero(numero)}")
        return numero

    def trocar_modelo(self):
        """📱 Trocar o aparelho agora: sorteia outro Samsung/Pixel e religa o emulador a frio com ele."""
        if not self._modelo_ativo():
            return self.aparelho_novo()  # Waydroid / modelo fixo desligado: o jeito antigo (setprop com root)
        self.ui.put(("emulador", "ligando", ""))
        try:
            _, perfil = self._sortear_aparelho()
            modelo = f"{perfil['manufacturer'].capitalize()} {perfil['model']}"
            self.avisar(f"📱 Trocando para {modelo}: desligando o emulador…")
            self.desligar_emuladores()
            self._ligar_emulador(None, limite_s=480, aviso=f"📱 Ligando como {modelo}… com aparelho novo "
                                                           "o Android demora uns 2-3 minutos para subir.")
            serial = self._serial(novo=True)
            numero = self._numero_novo(serial)
            self.avisar(f"📱 Agora o celular é um {modelo}"
                        + (f", número {akmgen.fingerprint.mostra_numero(numero)}." if numero else "."))
            self.ui.put(("aparelho_novo", {"modelo": perfil["model"]}))
        except AdbErro as e:
            self.ui.put(("emulador", "falhou", str(e)))

    def _akmgen_emulador(self, serial):
        """Celular acabou de ligar: identidade nova (se o ⚙ pedir) e bateria simulada."""
        if not akmgen or self.waydroid:
            return
        if self.cfg.get("emu_aparelho_novo") and getattr(self, "modelo_no_boot", False):
            self._numero_novo(serial)  # o modelo novo já entrou no boot (ramdisk): falta só o número
        elif self.cfg.get("emu_aparelho_novo"):
            try:
                self.aparelho_novo(serial, avisar_fim=False)
            except AdbErro as e:
                self.avisar(f"Não consegui trocar o aparelho: {e}", erro=True)
            except Exception:
                registrar("Akmgen: aparelho novo falhou", sys.exc_info())
        try:
            self.cuidar_bateria(serial)
        except Exception:
            registrar("Akmgen: bateria simulada falhou", sys.exc_info())
        try:
            self.cuidar_acelerometro(serial)
        except Exception:
            registrar("Akmgen: acelerômetro falhou", sys.exc_info())

    def aparelho_novo(self, serial=None, avisar_fim=True):
        """📱 Aparelho novo: modelo, número de série e Android ID novos (akmgen/fingerprint.py).

        Na imagem com Play Store o Android não deixa trocar o modelo; aí só o Android ID muda, e o
        painel diz isso numa frase. Não apaga os dados do TikTok (isso é o botão ♻)."""
        if not akmgen:
            raise AdbErro("Falta a pasta akmgen/ ao lado do painel.")
        serial = serial or self._serial()
        try:
            r = akmgen.aparelho_novo(serial, pedido=self.cfg.get("emu_marca") or "",
                                     ultimo=self.cfg.get("emu_aparelho_ultimo") or "",
                                     avisar=self.avisar)
        except akmgen.AkmgenErro as e:
            raise AdbErro(str(e))
        self.cfg["emu_aparelho_ultimo"] = r["perfil"]
        self.ui.put(("salvar",))
        registrar(f"Akmgen: aparelho novo -> {r['modelo']}"
                  f" ({'modelo e Android ID' if r['props'] else 'só o Android ID'})")
        if avisar_fim:
            self.avisar(akmgen.resumo(r), erro=bool(r["aviso"]))
        self.ui.put(("aparelho_novo", r))
        return r

    def cuidar_bateria(self, serial=None):
        """🔋 Liga ou desliga a bateria simulada conforme o ⚙ (akmgen/bateria.py, numa thread)."""
        if not akmgen or self.waydroid:
            return
        if not self.cfg.get("emu_bateria", True):
            return self.parar_bateria()
        serial = serial or self._serial()
        if self.bateria and self.bateria.viva and self.bateria.serial == serial:
            return  # já está rodando neste celular
        self.parar_bateria(devolver_real=False)
        self.bateria = akmgen.Bateria(serial, avisar=self.avisar)
        self.bateria.comecar()
        registrar(f"Akmgen: bateria simulada ligada ({serial})")

    def parar_bateria(self, devolver_real=True):
        """Para a simulação. devolver_real=True põe de volta a bateria de verdade (a do PC)."""
        if self.bateria:
            self.bateria.parar(devolver_real=devolver_real)
            self.bateria = None
            registrar("Akmgen: bateria simulada parada" + (" (bateria real de volta)" if devolver_real else ""))

    def cuidar_acelerometro(self, serial=None):
        """🎢 Liga ou desliga a tremida de mão (±0,5 g) conforme o ⚙ (akmgen/acelerometro.py, numa thread)."""
        if not akmgen or self.waydroid:  # no Waydroid é o waydroid-sensord
            return
        if not self.cfg.get("emu_acelerometro", True):
            return self.parar_acelerometro()
        serial = serial or self._serial()
        if self.acelerometro and self.acelerometro.viva and self.acelerometro.serial == serial:
            return
        self.parar_acelerometro(deixar_parado=False)
        if self.cfg.get("tela_fixa", True):  # com a mão "tremendo", o Android poderia girar a tela sozinho
            for cmd in (["settings", "put", "system", "accelerometer_rotation", "0"],
                        ["settings", "put", "system", "user_rotation", "0"]):
                try:
                    self._rodar(["-s", serial, "shell", *cmd], timeout=10)
                except AdbErro:
                    pass
        try:
            ruido = min(max(float(self.cfg.get("emu_acel_ruido_g", 0.5)), 0.0), 2.0)
        except (TypeError, ValueError):
            ruido = 0.5
        self.acelerometro = akmgen.Acelerometro(serial, ruido_g=ruido)
        self.acelerometro.comecar()
        registrar(f"Akmgen: acelerômetro com tremida ±{ruido:g} g ligado ({serial})")

    def parar_acelerometro(self, deixar_parado=True):
        """Para a tremida. deixar_parado=True deixa só a gravidade no emulador (sem ruído)."""
        if self.acelerometro:
            self.acelerometro.parar(deixar_parado=deixar_parado)
            registrar(f"Akmgen: acelerômetro parado ({self.acelerometro.enviadas} leituras, "
                      f"pelo {self.acelerometro.modo or '?'})")
            self.acelerometro = None

    def criar_celular(self):
        """📲 Cria o celular virtual do painel quando não existe nenhum (akmgen/setup_emulador.py)."""
        if not akmgen:
            raise AdbErro("Falta a pasta akmgen/ ao lado do painel.")
        try:
            nome = akmgen.criar_aparelho(
                adb=self.caminho, avisar=self.avisar,
                ajustar_config=lambda c: ajustar_config_ini(c, self._valores_leves()))
        except akmgen.AkmgenErro as e:
            raise AdbErro(str(e))
        self.cfg["avd"] = nome
        self.ui.put(("salvar",))
        self.buscar_avds()
        self.avisar(f"📲 Celular virtual \"{nome}\" criado. Agora clique em Ligar emulador.")

    def aparelho_novo_de_verdade(self, avd=None):
        """📱 Aparelho novo de verdade: reinstala o emulador do zero e põe o TikTok e o Studio de volta.

        Na imagem com Play Store é o único jeito de o TikTok ver outro Android ID (desde o Android 8 cada
        app tem o seu, e ele só muda com o aparelho zerado). Depois do wipe a Play Store fica sem conta,
        então os apps voltam pelos instaladores da pasta apps (o painel confere antes de apagar)."""
        try:
            faltando = [nome_app(p) for p in APPS_RESET if not achar_instalador(p)]
            if faltando:  # confere de novo aqui: a pasta pode ter mudado depois da pergunta
                raise AdbErro("Não achei o instalador de " + " e ".join(faltando) + ". Ponha o .apk/.xapk na "
                              "pasta apps antes: depois de zerar, a Play Store fica sem conta.")
            modelo_junto = self._modelo_ativo()
            if modelo_junto:  # já vai ligar a frio: o modelo novo entra no mesmo boot
                self._sortear_aparelho()
            self.reinstalar_emulador(avd)  # avisa ("emulador", "pronto"/"falhou") sozinho
            try:
                serial = self._serial(novo=True)
                ligou = self._rodar(["-s", serial, "shell", "getprop", "sys.boot_completed"], timeout=10).strip() == "1"
            except AdbErro:
                ligou = False
            if ligou:
                registrar("aparelho novo de verdade: emulador zerado, reinstalando o TikTok e o Studio")
                if modelo_junto:
                    if not self.cfg.get("emu_aparelho_novo"):  # ligado no ⚙, isso já rodou ao ligar
                        self._numero_novo(serial)
                elif akmgen and not self.cfg.get("emu_aparelho_novo"):  # ligado no ⚙, isso já rodou ao ligar
                    try:
                        self.aparelho_novo(serial, avisar_fim=False)  # número novo (e modelo, se a imagem deixar)
                    except AdbErro as e:
                        registrar(f"aparelho novo de verdade: Akmgen não rodou ({e})")
                self.resetar_apps(APPS_RESET, True)  # avisa ("apps_resetados") sozinho, dando certo ou não
                return
            # não ligou: o reinstalar_emulador já disse o motivo no rodapé
        except AdbErro as e:
            self.ui.put(("emulador", "falhou", str(e)))
        self.ui.put(("apps_resetados", [], True))  # não chegou a reinstalar: o painel fica livre de novo

    def _ligar_emulador(self, avd, extra_args=(), limite_s=240, aviso=None):
        if self.waydroid:
            return self._ligar_waydroid(limite_s)
        try:
            ligados = self._emuladores_adb()
        except AdbErro:
            ligados = {}
        if ligados:
            self.ui.put(("emulador", "pronto", "O emulador já está ligado."))
            return
        emu, avds = self.listar_avds()
        self.ui.put(("avds", avds))
        if not avds:
            raise AdbErro("Nenhum aparelho virtual criado. Crie um no Android Studio (Device Manager).")
        avd = next((a for a in (avd, self.cfg.get("avd")) if a in avds), avds[0])
        self.mexendo_emulador_ate = max(getattr(self, "mexendo_emulador_ate", 0), time.monotonic() + limite_s + 60)
        self._tirar_travas_velhas(avd)
        self.avisar(aviso or f"Ligando o emulador ({avd})… pode levar até 1 minuto.")
        self._serial_guardado = (None, 0.0)
        self._config_leve(avd)
        modelo_args, modelo_boot = self._modelo_fixo(avd, emu)
        frio = []  # aparelho diferente do que está no Quick Boot: o modelo só entra num boot a frio
        if modelo_boot != (self.cfg.get("emu_perfil_boot") or "") and not {"-wipe-data", "-no-snapshot-load"} & set(extra_args):
            frio = ["-no-snapshot-load"]
            limite_s = max(limite_s, 480)  # boot a frio + o Android reprocessando os apps
            self.mexendo_emulador_ate = max(self.mexendo_emulador_ate, time.monotonic() + limite_s + 60)
            if not aviso:
                self.avisar(f"Ligando o emulador ({avd}) com o aparelho novo… desta vez demora uns 2-3 minutos.")
        if WINDOWS:  # continua aberto se o painel fechar. Console escondido (não DETACHED_PROCESS):
            # sem console, o crashpad_handler do emulador abre uma janela preta de console.
            extra = {"creationflags": subprocess.CREATE_NO_WINDOW | subprocess.CREATE_NEW_PROCESS_GROUP}
        else:
            extra = {"start_new_session": True}
        try:
            hw = []  # RAM e núcleos do emulador (textos.json); 0 = usa o config.ini do aparelho
            if int(self.cfg.get("ram_emulador_mb") or 0) > 0:
                hw += ["-memory", str(int(self.cfg["ram_emulador_mb"]))]
            if int(self.cfg.get("nucleos_emulador") or 0) > 0:
                hw += ["-cores", str(int(self.cfg["nucleos_emulador"]))]
            if self.cfg.get("gpu_emulador"):
                hw += ["-gpu", str(self.cfg["gpu_emulador"])]
            dns = re.sub(r"[^0-9.,]", "", str(self.cfg.get("dns_emulador") or ""))
            if dns:
                hw += ["-dns-server", dns]
            if self.cfg.get("emulador_leve", True):
                hw.append("-no-boot-anim")  # pula a animação do logo: liga mais rápido
                hw.append("-no-metrics")    # o emulador não fica mandando estatísticas de uso ao Google
                vsync = int(self.cfg.get("vsync_emulador") or 0)
                if 10 <= vsync < 60:  # a tela é desenhada pela CPU (SwiftShader): 30 quadros pesam metade
                    hw += ["-vsync-rate", str(vsync)]
            proc = subprocess.Popen([emu, "-avd", avd, *hw, *modelo_args, *frio, *extra_args], stdin=subprocess.DEVNULL,
                                    stdout=subprocess.DEVNULL,
                                    stderr=subprocess.DEVNULL, **extra)
        except OSError as e:
            raise AdbErro(f"Não consegui abrir o emulador: {e}")
        if self.cfg.get("avd") != avd:
            self.cfg["avd"] = avd
            self.ui.put(("salvar",))
        limite = time.monotonic() + limite_s
        while time.monotonic() < limite:
            if proc.poll() not in (None, 0):
                raise AdbErro("O emulador fechou logo ao abrir. Tente abrir pelo Android Studio para ver o erro.")
            time.sleep(2)
            try:
                prontos = [s for s, estado in self._emuladores_adb().items() if estado == "device"]
                if prontos and self._rodar(["-s", prontos[0], "shell", "getprop", "sys.boot_completed"],
                                           timeout=10).strip() == "1":
                    if modelo_boot != (self.cfg.get("emu_perfil_boot") or ""):
                        self.cfg["emu_perfil_boot"] = modelo_boot  # o Quick Boot agora guarda este aparelho
                        self.ui.put(("salvar",))
                        registrar(f"emulador {avd}: ligou como {modelo_boot.split('|')[0] or 'o modelo original'}")
                    self._depois_de_ligar(avd, prontos[0])
                    return
            except AdbErro:
                pass  # ainda ligando
        raise AdbErro("O emulador demorou demais para ligar. Veja se a janela dele abriu.")

    def _depois_de_ligar(self, avd, serial, ligado="Emulador ligado"):
        """Android acabou de ligar: deixa leve e abre o app escolhido."""
        self.adbkb_ativo = False  # aparelho novo: confere o teclado de novo no modo Digitar
        self._android_leve(avd, serial)
        self._akmgen_emulador(serial)  # 📱 aparelho novo e 🔋 bateria simulada (pasta akmgen/)
        texto = f"{ligado}. Toque na caixa de texto do jogo e clique numa mensagem."
        app = self.cfg.get("app_ao_ligar")
        if app:
            tentar = [app] + ([self.TIKTOK] if app == TIKTOK_STUDIO else [])
            for i, pacote in enumerate(tentar):
                try:
                    self.abrir_app(pacote)
                    texto = f"{ligado} e {nome_app(pacote)} aberto."
                    break
                except AdbErro as e:
                    if i == len(tentar) - 1:
                        texto = f"{ligado}. {e}"
        self.ui.put(("emulador", "pronto", texto))
        self.buscar_apps()

    # --- proxy (IP) do emulador: settings global http_proxy

    def proxy_no_emulador(self):
        """O proxy em uso. Se o celular aponta para a ponte do painel, devolve o proxy (com senha) por trás dela."""
        atual = self.shell("settings", "get", "global", "http_proxy").strip()
        atual = "" if atual in ("", "null", ":0") else atual
        if atual and self.ponte and atual == self.ponte.no_celular:
            return self.ponte.upstream
        return atual

    def _onde_ponte(self):
        """(ip onde a ponte escuta no PC, endereço do PC visto pelo celular)."""
        if not self.waydroid:  # emulador do Android Studio (Windows ou Linux): 10.0.2.2 é o 127.0.0.1 do PC
            return "127.0.0.1", "10.0.2.2"
        m = re.search(r"default via (\d+\.\d+\.\d+\.\d+)", self.shell("ip", "route"))
        gw = m.group(1) if m else ""
        if not gw or gw.startswith("10.0.2."):  # emulador do Android Studio: 10.0.2.2 é o 127.0.0.1 do PC
            return "127.0.0.1", "10.0.2.2"
        return gw, gw  # Waydroid e outros: o gateway do celular é o próprio PC

    def _ligar_ponte(self, proxy):
        if self.ponte and self.ponte.ativa:
            self.ponte.trocar(proxy)
            return self.ponte.no_celular
        escuta, no_pc = self._onde_ponte()
        try:
            ponte = PonteProxy(proxy, escuta)
        except OSError:  # o endereço não é do PC (outro emulador): escuta em todas, só aceita redes internas
            try:
                ponte = PonteProxy(proxy, "0.0.0.0")
            except OSError as e:
                raise AdbErro(f"Não consegui abrir a ponte do proxy na porta {PORTA_PONTE}: {e}")
        ponte.no_celular = f"{no_pc}:{PORTA_PONTE}"
        self.ponte = ponte
        registrar(f"ponte do proxy aberta em {escuta}:{PORTA_PONTE} (celular usa {ponte.no_celular})")
        return ponte.no_celular

    def _desligar_ponte(self):
        if self.ponte:
            self.ponte.fechar()
            self.ponte = None

    def retomar_ponte(self, proxy):
        """Painel aberto de novo com um proxy com senha em uso: a ponte volta a funcionar na mesma porta."""
        if not pela_ponte(proxy) or self.ponte:
            return
        try:
            atual = self.shell("settings", "get", "global", "http_proxy").strip()
            if atual.endswith(f":{PORTA_PONTE}"):
                self._ligar_ponte(proxy)
        except AdbErro:
            pass

    def _aplicar_proxy(self, proxy):
        if pela_ponte(proxy):  # o Android não aceita senha nem SOCKS5: o celular usa a ponte do painel
            no_celular = self._ligar_ponte(proxy)
        else:
            self._desligar_ponte()
            no_celular = proxy
        self.shell("settings", "put", "global", "http_proxy", no_celular)
        if self.proxy_no_emulador() != proxy:
            raise AdbErro("O emulador não aceitou o proxy.")

    def trocar_proxy(self, salvos, atual="", aleatorio=False, renovar=False, baixar=False):
        """Roda numa thread própria. Testa os proxies da lista (a partir do seguinte ao atual) e põe o
        primeiro que responder. Só usa a lista da aba Proxies (os grátis da internet saíram; renovar e
        baixar ficaram só para gravações antigas e fazem o mesmo que trocar). Manda ("proxy", "ok", proxy,
        ip, lista) ou ("proxy", "falhou", msg). Os que não respondem continuam na lista."""
        try:
            self._serial()  # confere o emulador antes de perder tempo testando
            if not salvos:
                raise AdbErro("Não há proxies na lista. Adicione os seus na aba Proxies (+ Adicionar meus).")
            ordem = list(salvos)
            if aleatorio:
                secrets.SystemRandom().shuffle(ordem)
            elif atual in ordem:
                i = ordem.index(atual) + 1
                ordem = ordem[i:] + ordem[:i]
            if len(ordem) > 1 and ordem[0] == atual:
                ordem.append(ordem.pop(0))  # sorteio: tenta trocar de verdade
            for p in ordem:
                self.avisar(f"Testando o proxy {mostra_proxy(p)}…")
                ip = ip_pelo_proxy(p)
                if ip:
                    self._aplicar_proxy(p)
                    return self.ui.put(("proxy", "ok", p, ip, list(salvos)))
            raise AdbErro("Nenhum proxy da lista respondeu agora. Teste na aba Proxies (⟳ Testar todos) "
                          "ou adicione outros.")
        except AdbErro as e:
            self.ui.put(("proxy", "falhou", str(e)))
        except Exception as e:
            registrar("ERRO ao trocar o proxy", sys.exc_info())
            self.ui.put(("proxy", "falhou", f"Erro inesperado: {e} (detalhes em erros.log)"))

    def _baixar_e_testar(self, excluir):
        """Baixa as listas grátis, junta no proxies_lista.txt e testa os baixados."""
        baixados = baixar_proxies_gratis(self.avisar)
        if not baixados:
            raise AdbErro("Não consegui baixar nenhuma lista de proxies. A internet do PC está funcionando?")
        try:
            entraram = juntar_no_arquivo(baixados)
            self.avisar(f"Baixei {len(baixados)} proxies ({entraram} novos no {ARQ_PROXIES}). Testando…")
        except OSError as e:
            registrar(f"proxy: não consegui gravar o {ARQ_PROXIES}: {e}")
        return self.buscar_proxies(excluir=excluir, candidatos=baixados)

    def buscar_proxies(self, excluir=(), quantos=10, max_testes=400, candidatos=None):
        """Testa proxies HTTP (do proxies_lista.txt, ou `candidatos`) pelo PC e devolve [(proxy, ip)]
        dos que funcionam."""
        from concurrent.futures import ThreadPoolExecutor, as_completed
        if candidatos is None:
            lista, caminho = ler_lista_proxies()
            if caminho is None:
                raise AdbErro(f"Não achei o {ARQ_PROXIES} (ponha ao lado do painel, um proxy ip:porta por linha).")
        else:
            lista = list(candidatos)
        lista = [p for p in lista if p not in excluir]
        if not lista:
            raise AdbErro("Não há proxies HTTP novos para testar (o Android só aceita proxy HTTP).")
        secrets.SystemRandom().shuffle(lista)
        lista = lista[:max_testes]
        meu_ip_real()  # consulta uma vez antes, sem proxy
        self.avisar(f"Procurando proxies que funcionam ({len(lista)} da lista)… pode levar até 1 minuto.")
        bons = []
        ex = ThreadPoolExecutor(max_workers=60)
        try:
            futs = {ex.submit(ip_pelo_proxy, p): p for p in lista}
            for f in as_completed(futs):
                ip = f.result()
                if ip:
                    bons.append((futs[f], ip))
                    self.avisar(f"Achei {len(bons)} proxy(s) que funcionam…")
                    if len(bons) >= quantos:
                        break
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
        return bons

    def usar_proxy(self, proxy, salvos):
        """Thread: põe no emulador o proxy escolhido na aba Proxies, se ele funcionar."""
        try:
            self._serial()
            self.avisar(f"Testando o proxy {mostra_proxy(proxy)}…")
            ip = ip_publico(proxy)
            if not ip:
                raise AdbErro(f"O proxy {proxy} não respondeu agora. Escolha outro.")
            self._aplicar_proxy(proxy)
            lista = list(salvos) if proxy in salvos else [proxy] + list(salvos)  # a lista não muda de ordem
            self.ui.put(("proxy", "ok", proxy, ip, lista))
        except AdbErro as e:
            self.ui.put(("proxy", "falhou", str(e)))
        except Exception as e:
            registrar("ERRO ao usar o proxy escolhido", sys.exc_info())
            self.ui.put(("proxy", "falhou", f"Erro inesperado: {e} (detalhes em erros.log)"))

    def _tirar_proxy(self):
        """Apaga o proxy de vez. (Antes gravava ":0", que o TikTok pode ler como um proxy na porta 0 e não carregar a página
        de verificação de segurança do app.)"""
        for chave in ("http_proxy", "global_http_proxy_host", "global_http_proxy_port",
                      "global_http_proxy_exclusion_list", "global_proxy_pac_url"):
            self.shell("settings", "delete", "global", chave)
        self._desligar_ponte()

    def remover_proxy(self):
        self._tirar_proxy()
        self.ui.put(("proxy", "removido"))

    @staticmethod
    def _qemu_rodando():
        if not WINDOWS:
            return False
        r = subprocess.run(["tasklist", "/FI", "IMAGENAME eq qemu-system-x86_64.exe", "/NH"], capture_output=True,
                           text=True, errors="replace", creationflags=subprocess.CREATE_NO_WINDOW)
        return "qemu-system" in r.stdout

    def _tirar_travas_velhas(self, avd):
        """Fechar o emulador à força (ou ele travar) deixa arquivos *.lock na pasta do aparelho: com eles o
        emulador acha que já está aberto e não liga. Só apaga se nenhum emulador estiver rodando."""
        pasta = self.pasta_avd(avd)
        if not pasta or self._qemu_rodando():
            return
        for nome in os.listdir(pasta):
            if nome.endswith(".lock"):
                caminho = os.path.join(pasta, nome)
                try:
                    shutil.rmtree(caminho) if os.path.isdir(caminho) else os.remove(caminho)
                except OSError:
                    pass

    falhas_resposta = 0
    mexendo_emulador_ate = 0.0  # ligando/reiniciando de propósito até esse momento: não é travamento

    branca_desde = 0.0  # quando a tela branca do TikTok foi vista (0 = não está)

    def vigiar_tela_branca(self):
        """Chamado a cada minuto: página do TikTok (SparkActivity) toda em branco há mais de 1 minuto = a
        verificação de segurança não carregou. Só avisa (não toca em nada)."""
        try:
            foco = self._foco()
        except AdbErro:
            return
        if "SparkActivity" not in foco or self.TIKTOK not in foco:
            self.branca_desde = 0.0
            return
        nos = [n for n in self.ler_tela() if n.get("package") == self.TIKTOK]
        if any(n.get("text") or n.get("content-desc") for n in nos):
            self.branca_desde = 0.0
            return
        if not self.branca_desde:
            self.branca_desde = time.monotonic()
            return
        if time.monotonic() - self.branca_desde >= 50:
            self.branca_desde = time.monotonic() + 600  # avisa de novo só daqui a ~10 min
            registrar("tela do TikTok em branco (verificação de segurança) há mais de 1 minuto")
            self.ui.put(("status", "A tela do TikTok ficou em branco (verificação de segurança que não carregou). "
                                   "Aperte Voltar no emulador e tente entrar nessa conta pelo botão Pelo navegador "
                                   "(aba Contas): no site a verificação abre normal.", True))

    def vigiar_travamento(self):
        """Chamado a cada minuto. O emulador ligado que não responde (o Android travou, ou o adb embolou):
        na 3ª vez reinicia o adb; na 5ª fecha o emulador e liga de novo. Manda ("emulador", ...)."""
        if time.monotonic() < self.mexendo_emulador_ate:
            self.falhas_resposta = 0
            return
        rodando = self._qemu_rodando() if not self.waydroid else (wd and wd.ligado(wd.status()))
        if not rodando:
            self.falhas_resposta = 0
            return
        try:
            ligados = self._emuladores_adb()
            serial = next(s for s, estado in ligados.items() if estado == "device")
            if self._rodar(["-s", serial, "shell", "echo", "ok"], timeout=20).strip() == "ok":
                self.falhas_resposta = 0
                return
        except (AdbErro, StopIteration):
            if self.waydroid:
                try:
                    self.conectar_waydroid()
                    serial = next(s for s, estado in self._emuladores_adb().items() if estado == "device")
                    if self._rodar(["-s", serial, "shell", "echo", "ok"], timeout=20).strip() == "ok":
                        self.falhas_resposta = 0
                        return
                except (AdbErro, StopIteration):
                    pass
        self.falhas_resposta += 1
        if self.falhas_resposta < 3:
            return
        if self.falhas_resposta == 3:
            registrar("emulador sem resposta: reiniciando o adb")
            if self.waydroid:
                subprocess.run([self.caminho, "kill-server"], capture_output=True, timeout=15)
                subprocess.run([self.caminho, "start-server"], capture_output=True, timeout=15)
            else:
                subprocess.run(["taskkill", "/F", "/IM", "adb.exe"], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            self._serial_guardado = (None, 0.0)
            return
        if self.falhas_resposta < 5:
            return
        self.falhas_resposta = 0
        registrar("emulador travado: fechando e ligando de novo")
        self.ui.put(("emulador", "ligando", ""))
        self.avisar("O emulador travou (não respondia). Estou fechando e ligando de novo… espere 1 minuto.",
                    erro=True)
        if self.waydroid:
            subprocess.run(["waydroid", "session", "stop"], capture_output=True, timeout=60)
            time.sleep(3)
        else:
            for exe in ("qemu-system-x86_64.exe", "emulator.exe", "adb.exe"):
                subprocess.run(["taskkill", "/F", "/T", "/IM", exe], capture_output=True,
                               creationflags=subprocess.CREATE_NO_WINDOW)
            time.sleep(3)
        try:
            self._ligar_emulador(self.cfg.get("avd"), ["-no-snapshot-load"],
                                 aviso="Ligando o emulador de novo (estava travado)…")
        except AdbErro as e:
            self.ui.put(("emulador", "falhou", str(e)))

    def vigiar_proxy(self):
        """Se o emulador está com um proxy que morreu, ele fica sem internet (o Android não avisa).
        Tira o proxy para voltar à internet do PC. Manda ("proxy", "caiu", proxy)."""
        try:
            atual = self.proxy_no_emulador()
        except AdbErro:
            return  # emulador desligado
        if not atual or proxy_responde(atual) or not internet_no_pc():
            return  # sem proxy, proxy vivo, ou o problema é a internet do PC
        try:
            if self.proxy_no_emulador() != atual:
                return  # trocaram o proxy enquanto testava
            self._tirar_proxy()
        except AdbErro:
            return
        registrar(f"proxy {mostra_proxy(atual)} parou de funcionar: tirado do emulador (voltou à internet do PC)")
        self.ui.put(("proxy", "caiu", atual))

    def ver_proxy(self):
        atual = self.proxy_no_emulador()
        self.ui.put(("proxy", "info", atual))


# ---------------------------------------------------------------- API do painel de e-mails

class ApiErro(Exception):
    def __init__(self, msg, auth=False):
        super().__init__(msg)
        self.auth = auth


def pedir_api(api, token, caminho, dados=None, timeout=10):
    """GET (ou POST com `dados`) na API do painel de e-mails, com o token. Devolve o JSON."""
    import urllib.error
    import urllib.request
    headers = {"Accept": "application/json", "User-Agent": "PainelTextos"}
    if token:
        headers["Authorization"] = "Bearer " + token
    corpo = None
    if dados is not None:
        corpo = json.dumps(dados).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(api.rstrip("/") + caminho, data=corpo, headers=headers,
                                 method="POST" if corpo is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 401:
            raise ApiErro("chave inválida", auth=True)
        if e.code in (502, 503, 504, 520, 521, 522, 523, 524, 530):  # 530 = túnel da Cloudflare desligado
            raise ApiErro(f"servidor de e-mails desligado (erro {e.code}). "
                          "Avise quem cuida do servidor. O painel tenta de novo sozinho.")
        raise ApiErro(f"o servidor respondeu HTTP {e.code}")
    except (urllib.error.URLError, OSError) as e:
        raise ApiErro(f"servidor fora do ar ({getattr(e, 'reason', e)})")
    except ValueError:
        raise ApiErro("a resposta não é da API do painel")


class ClienteEmail:
    """Busca o /status da API do painel de e-mails a cada 10 s, numa thread própria."""

    def __init__(self, ui, api, token):
        self.ui, self.api, self.token = ui, api, token
        self.parar = threading.Event()
        self.agora = threading.Event()
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        while not self.parar.is_set():
            try:
                dados = pedir_api(self.api, self.token, "/status")
                if not isinstance(dados, dict) or not isinstance(dados.get("contas"), list):
                    raise ApiErro("a resposta não é da API do painel")
                if not self.parar.is_set():
                    self.ui.put(("email_status", dados))
            except ApiErro as e:
                if not self.parar.is_set():
                    self.ui.put(("email_erro", str(e), e.auth))
            self.agora.wait(EMAIL_INTERVALO_S)
            self.agora.clear()

    def atualizar(self):
        self.agora.set()

    def fechar(self):
        self.parar.set()
        self.agora.set()


def achar_codigo(texto):
    """Código de verificação num assunto de e-mail (só os dígitos), ou "".
    Ordem: número logo depois de "código", "code", "PIN"...; 6 dígitos; "123 456" ou "123-456";
    5 a 8 dígitos; 4 dígitos que não pareçam um ano (19xx, 20xx)."""
    texto = str(texto or "")
    num = r"(?<!\d)(\d{3,4}[ -]\d{3,4}|\d{4,8})(?!\d)"
    padroes = (r"(?i)(?:c[óo]digo|code|pin|otp|token|senha)\D{0,30}?" + num,
               r"(?<!\d)(\d{6})(?!\d)", r"(?<!\d)(\d{3,4}[ -]\d{3,4})(?!\d)",
               r"(?<!\d)(\d{5,8})(?!\d)", r"(?<!\d)((?!19|20)\d{4})(?!\d)")
    for padrao in padroes:
        m = re.search(padrao, texto)
        if m:
            return re.sub(r"\D", "", m.group(1))
    return ""


def tempo_relativo(iso):
    """"agora", "5 min", "3 h" ou a data, como no site."""
    if not iso:
        return "—"
    import datetime as dt
    try:
        quando = dt.datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
    except ValueError:
        return str(iso)
    if quando.tzinfo is None:
        quando = quando.astimezone()
    seg = (dt.datetime.now(dt.timezone.utc) - quando).total_seconds()
    if seg < 45:
        return "agora"
    if seg < 3600:
        return f"{round(seg / 60)} min"
    if seg < 86400:
        return f"{round(seg / 3600)} h"
    return quando.astimezone().strftime("%d/%m")


# ---------------------------------------------------------------- Windows: atalhos e acoplamento

class AtalhosGlobais:
    """Registra as teclas das mensagens e gravações no Windows para funcionarem com o emulador em foco."""

    WM_HOTKEY = 0x0312
    WM_QUIT = 0x0012
    MOD_NOREPEAT = 0x4000

    def __init__(self, ui, lista):
        """lista: [(chave, mod, vk, nome)]; ao apertar, manda ("atalho", chave) para a janela."""
        import ctypes
        from ctypes import wintypes
        self.ctypes, self.wintypes = ctypes, wintypes
        self.ui = ui
        self.thread_id = None
        self.falhas = []
        pronto = threading.Event()
        self.thread = threading.Thread(target=self._loop, args=(lista, pronto), daemon=True)
        self.thread.start()
        pronto.wait(2)

    def _loop(self, lista, pronto):
        ctypes, wintypes = self.ctypes, self.wintypes
        user32 = ctypes.windll.user32
        self.thread_id = ctypes.windll.kernel32.GetCurrentThreadId()
        chaves = {}
        for n, (chave, mod, vk, nome) in enumerate(lista, start=1):
            if user32.RegisterHotKey(None, n, mod | self.MOD_NOREPEAT, vk):
                chaves[n] = chave
            else:
                self.falhas.append(nome)
        pronto.set()
        msg = wintypes.MSG()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == self.WM_HOTKEY and int(msg.wParam) in chaves:
                self.ui.put(("atalho", chaves[int(msg.wParam)]))
        for n in chaves:
            user32.UnregisterHotKey(None, n)

    def parar(self):
        if self.thread_id:
            self.ctypes.windll.user32.PostThreadMessageW(self.thread_id, self.WM_QUIT, 0, 0)
            self.thread.join(1)  # libera as teclas antes de alguém registrar de novo


class Acoplador:
    """Acha a janela do emulador e calcula onde o painel deve ficar ao lado dela."""

    # Início do título da janela de cada emulador conhecido.
    TITULOS = ("Android Emulator", "BlueStacks", "LDPlayer", "MuMu", "NoxPlayer", "MEmu")
    DWMWA_EXTENDED_FRAME_BOUNDS = 9
    VAO = 6  # espaço entre o emulador e o painel, em pixels

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.c, self.w = ctypes, wintypes
        self.u = ctypes.windll.user32
        self.dwm = ctypes.windll.dwmapi
        self.u.IsWindow.argtypes = [wintypes.HWND]
        self.u.IsWindowVisible.argtypes = [wintypes.HWND]
        self.u.IsIconic.argtypes = [wintypes.HWND]
        self.u.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.u.GetWindowTextW.argtypes = [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int]
        self.u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.u.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
        self.u.MonitorFromWindow.restype = wintypes.HANDLE
        self.hwnd = None

    def _janelas(self):
        lista = []
        tipo = self.c.WINFUNCTYPE(self.c.c_bool, self.w.HWND, self.w.LPARAM)

        def cb(h, _):
            if self.u.IsWindowVisible(h):
                lista.append(h)
            return True
        self.u.EnumWindows(tipo(cb), 0)
        return lista

    def _titulo(self, h):
        buf = self.c.create_unicode_buffer(256)
        self.u.GetWindowTextW(h, buf, 256)
        return buf.value

    def _pid(self, h):
        pid = self.w.DWORD()
        self.u.GetWindowThreadProcessId(h, self.c.byref(pid))
        return pid.value

    def visivel(self, h):
        """Retângulo visível da janela (sem a sombra invisível do Windows 10/11)."""
        r = self.w.RECT()
        if self.dwm.DwmGetWindowAttribute(self.w.HWND(h), self.DWMWA_EXTENDED_FRAME_BOUNDS,
                                          self.c.byref(r), self.c.sizeof(r)) != 0:
            self.u.GetWindowRect(h, self.c.byref(r))
        return r.left, r.top, r.right, r.bottom

    def externo(self, h):
        r = self.w.RECT()
        self.u.GetWindowRect(h, self.c.byref(r))
        return r.left, r.top, r.right, r.bottom

    def _monitor(self, h):
        class MONITORINFO(self.c.Structure):
            _fields_ = [("cbSize", self.w.DWORD), ("rcMonitor", self.w.RECT),
                        ("rcWork", self.w.RECT), ("dwFlags", self.w.DWORD)]
        mi = MONITORINFO()
        mi.cbSize = self.c.sizeof(mi)
        self.u.GetMonitorInfoW(self.u.MonitorFromWindow(h, 2), self.c.byref(mi))
        w = mi.rcWork
        return w.left, w.top, w.right, w.bottom

    def emulador(self, proprios):
        if self.hwnd and self.u.IsWindow(self.hwnd) and self.u.IsWindowVisible(self.hwnd):
            return self.hwnd
        self.hwnd = None
        for h in self._janelas():
            if h not in proprios and self._titulo(h).startswith(self.TITULOS):
                self.hwnd = h
                break
        return self.hwnd

    def area(self, proprios):
        """(esq, topo, dir, baixo, area_de_trabalho) visíveis do emulador, ou None se não há emulador."""
        h = self.emulador(proprios)
        if not h or self.u.IsIconic(h):
            return None
        esq, topo, dir_, baixo = self.visivel(h)
        # A barra de botões do emulador do Android Studio é outra janela do mesmo processo,
        # colada à direita. Soma ela para o painel não ficar por cima.
        pid = self._pid(h)
        for o in self._janelas():
            if o == h or o in proprios or self._pid(o) != pid:
                continue
            ol, ot, orr, ob = self.visivel(o)
            if dir_ - 30 <= ol <= dir_ + 40 and ot < baixo and ob > topo:
                dir_ = max(dir_, orr)
        return esq, topo, dir_, baixo, self._monitor(h)


# ---------------------------------------------------------------- janela

class Painel:
    def __init__(self, root, tudo=False):
        """tudo=True: abre também o painel de gravações e e-mails e liga o emulador (IniciarTudo)."""
        self.root = root
        self.dados = carregar()
        self.cfg = self.dados["config"]
        self.textos = self.dados["textos"]
        self.ui = queue.Queue()
        self.adb = Adb(self.cfg, self.ui)
        threading.Thread(target=self._vigiar_proxy, daemon=True).start()
        self.atalhos = None
        self.acoplador = None
        self.cartoes = []
        self.pg = None  # janela de gravações (PainelGravacoes)
        self.replay_solto = False  # replay pela tecla com a janela de gravações escondida
        self.email = None         # ClienteEmail conectado à API do painel de e-mails
        self.email_dados = None   # último /status recebido
        self.email_estado = ""    # "ao vivo 23:59:01", "servidor fora do ar"...
        self.email_ok = False
        self.rolaveis = {}  # janela -> canvas rolável, para a roda do mouse
        self.avds = []                 # aparelhos virtuais do Android Studio
        self.apps = []                 # apps instalados no emulador (menu "Abrir ao ligar")
        self.ligando_emulador = False
        self.trocando_proxy = False
        self.tem_emulador = None       # janela do emulador aberta? (None = não dá para saber)
        self.btn_ligar = None
        self._atalhos_grav = None      # cópia das teclas das gravações (ver atalhos_gravacoes)
        self.status_txt = "Toque na caixa de texto do emulador e clique numa mensagem."
        self.status_tipo = "info"
        self.familia = self._escolher_fonte()
        self._fontes = {}  # ver fonte()
        # Todo widget nasce com a fonte padrão do Tk antes de receber a sua: sem ninguém segurando, ela fecha e
        # reabre a cada widget criado (~8 ms cada no Linux). Rótulos invisíveis mantêm as fontes padrão abertas.
        self._seguram_fontes = [tk.Label(root, font=f) for f in tkfont.names(root)]
        self.aberto_em = time.time()  # aba Status: há quanto tempo o painel está aberto

        root.title("Painel")
        root.attributes("-topmost", True)
        root.minsize(340, 420)
        if not self.cfg.get("janela_unica"):  # uma vez: as duas janelas viraram uma, com Mensagens na 1ª aba
            self.cfg["janela_unica"] = True
            self.cfg["aba_direita"] = "mensagens"
            m = re.match(r"(\d+)x(\d+)(.*)", self.cfg.get("geometria") or "")
            if m and int(m.group(1)) < 380:  # as abas pedem um pouco mais de largura
                self.cfg["geometria"] = f"380x{m.group(2)}{m.group(3)}"
        try:
            root.geometry(self.cfg["geometria"] or "380x600")
        except tk.TclError:
            root.geometry("380x600")
        root.protocol("WM_DELETE_WINDOW", self.fechar)
        root.bind("<KeyPress>", self.tecla_local)
        root.bind_all("<MouseWheel>", self.rolar)
        root.bind_all("<Button-4>", self.rolar)
        root.bind_all("<Button-5>", self.rolar)

        self.ultima_bio = None
        self.auto_id = None        # after() do curtir automático (None = desligado)
        self.auto_falta = 0        # segundos até a próxima curtida automática
        self.auto_total = 0        # curtidas feitas desde que ligou
        self.auto_falhas = 0       # falhas seguidas (3 = desliga sozinho)
        self.barra_auto = None
        self.resetando = False     # limpando/reinstalando o TikTok (botão ♻)
        self.entrando_conta = ""   # e-mail da conta que está entrando (um login por vez)
        self.entrando_desde = 0.0
        self.assist = None  # assistente de criar conta (fica aqui para sobreviver se o painel da direita fechar)
        self.migrar_passos_antigos()
        if not self.cfg.get("ativa_revisada"):
            self.cfg["gravacao_ativa"] = None
            self.cfg["ativa_revisada"] = True
            self.salvar()
        self.conferir_acoes()
        if self.cfg.get("email_token"):
            self.conectar_email()
        self.construir()
        self.pg = PainelGravacoes(self)  # as outras abas (Gravações, E-mails, Contas…), na mesma janela
        self.registrar_atalhos()
        if WINDOWS or X11:
            try:
                self.acoplador = Acoplador() if WINDOWS else wd.AcopladorX11()
            except Exception:
                registrar("acoplar indisponível", sys.exc_info())
                self.acoplador = None
        self.waydroid_ligado = None
        if self.adb.waydroid:
            threading.Thread(target=self.vigiar_waydroid, daemon=True).start()
        if self.cfg["modo"] == "digitar":
            self.adb.agendar(self.adb.ativar_digitar)
        threading.Thread(target=self.adb.buscar_avds, daemon=True).start()
        if tudo:  # se já estiver ligado, só avisa
            self.root.after(500, self.ligar_emulador)
        self.saudacao_atual = saudacao()
        self.root.after(50, self.processar_fila)
        self.root.after(300, self.acompanhar_emulador)
        self.root.after(60_000, self.verificar_saudacao)

    # --- utilidades

    def _escolher_fonte(self):
        if WINDOWS:
            return "Segoe UI"
        disponiveis = set(tkfont.families(self.root))
        for f in ("Ubuntu", "Noto Sans", "Cantarell", "DejaVu Sans"):
            if f in disponiveis:
                return f
        return "Helvetica"

    @property
    def t(self):
        return TEMAS[self.cfg["tema"]]

    def fonte(self, delta=0, peso="normal"):
        """Nome de uma fonte que fica sempre aberta. No Linux o Tk leva ~8 ms para reabrir uma fonte que ficou sem
        nenhum widget usando, e trocar de aba destrói e recria tudo: um rótulo invisível segura cada uma."""
        tam = max(9, self.cfg["fonte"] + delta)
        nome = f"painel_{tam}_{peso.replace(' ', '_')}"
        if nome not in self._fontes:
            f = tkfont.Font(root=self.root, name=nome, font=(self.familia, tam, peso))
            self._fontes[nome] = (f, tk.Label(self.root, font=nome))
        return nome

    def salvar(self, mudou=True):
        if mudou and self.pg:  # páginas de aba guardadas podem estar mostrando dado velho
            self.pg.invalidar()
        try:
            gravar(self.dados)
        except OSError as e:
            self.status(f"Não consegui salvar: {e}", "erro")

    # --- fila vinda das threads

    def processar_fila(self):
        try:
            while True:
                msg = self.ui.get_nowait()
                if msg[0] == "status":
                    self.status(msg[1], "erro" if msg[2] else "info")
                elif msg[0] == "tarefa_falhou":  # a gravação rodando não fica esperando para sempre
                    ex = self.pg.rotina_exec if self.pg else None
                    if ex and ex.get("espera") in ("login", "gerenciador", "empresa_form", "toques", "apps"):
                        self.pg.rotina_evento(ex["espera"], False, msg[1].rstrip("."))
                elif msg[0] == "enviado":
                    self.status(f"Enviado: {msg[1]}", "ok")
                elif msg[0] == "atalho":
                    self.acionar(msg[1])
                elif msg[0] == "voltar_colar":
                    self.cfg["modo"] = "colar"
                    self.salvar()
                    self.construir()
                elif msg[0] == "salvar":
                    self.salvar()
                elif msg[0] == "avds":
                    self.avds = msg[1]
                elif msg[0] == "aparelho_novo":  # 📱 identidade nova: a aba 📱 Status mostra os dados novos
                    if self.pg and self.cfg.get("aba_direita") == "status":
                        self.pg.construir()
                elif msg[0] == "apps":
                    self.apps = msg[1]
                elif msg[0] == "emulador":
                    self.ligando_emulador = msg[1] == "ligando"
                    if msg[1] == "pronto":
                        self.status(msg[2], "ok")
                    elif msg[1] == "falhou":
                        self.status(msg[2], "erro")
                    self.atualizar_botao_ligar()
                elif msg[0].startswith(("grav_", "replay_")) and self.pg:
                    self.pg.mensagem(msg)
                elif msg[0] == "campo":
                    _, tipo, achou, botao = msg
                    nome = {"email": "e-mail", "senha": "senha", "codigo": "código", "bio": "bio"}[tipo]
                    if achou:
                        aviso, cor = f"Colado no campo de {nome}" + (f" e toquei em {botao}." if botao else "."), "ok"
                    else:
                        aviso, cor = f"Não achei o campo de {nome} na tela: colei no campo em foco.", "erro"
                    self.status(aviso, cor)
                    if self.pg:
                        self.pg.status(aviso, cor)
                elif msg[0] in ("campo_errado", "campo_vazio"):
                    nome = {"email": "e-mail", "senha": "senha", "codigo": "código", "bio": "bio"}[msg[1]]
                    aviso = (f"Esta tela não tem o campo de {nome}. Não colei nada. Vá para a tela certa e tente "
                             "de novo." if msg[0] == "campo_errado" else
                             "O texto não chegou ao emulador. Espere 2 segundos e tente de novo.")
                    if self.pg:
                        self.pg.assistente_falhou(msg[1])
                        self.pg.status(aviso, "erro")
                    self.status(aviso, "erro")
                elif msg[0] == "perfil":
                    _, tipo, ok, detalhe = msg
                    if ok:
                        aviso = "Bio salva no perfil." if tipo == "bio" else "Foto de perfil trocada."
                    else:
                        aviso = (f"Não consegui pôr a {'bio' if tipo == 'bio' else 'foto'} no perfil: {detalhe}. "
                                 "Tente de novo ou faça esse passo na mão.")
                    self.status(aviso, "ok" if ok else "erro")
                    if self.pg:
                        if not ok:
                            self.pg.assistente_falhou(tipo)
                        self.pg.status(aviso, "ok" if ok else "erro")
                elif msg[0] == "curtido":
                    if self.auto_id:
                        self.auto_total += 1
                        self.auto_falhas = 0
                        self.status(f"Curtido ♥ ({self.auto_total} no automático)", "ok")
                        self.atualizar_barra_auto()
                    else:
                        self.status("Curtido ♥", "ok")
                elif msg[0] == "apps_resetados":
                    self.resetando = False
                    _, feitos, reinstalar = msg
                    if self.pg:
                        self.pg.rotina_evento("apps", bool(feitos), "não consegui limpar/reinstalar o app")
                    if feitos:
                        self.status(" e ".join(feitos) + (" reinstalado(s) do zero." if reinstalar
                                                          else ": dados e cache limpos."), "ok")
                elif msg[0] == "curtir_falhou":
                    self.status(msg[1], "erro")
                    if self.auto_id:
                        self.auto_falhas += 1
                        if self.auto_falhas >= 3:
                            self.parar_curtir_auto(f"Curtir automático desligado: 3 falhas seguidas ({msg[1]})")
                elif msg[0] == "status_grav":
                    self.status(msg[1], msg[2])
                    if self.pg:
                        self.pg.status(msg[1], msg[2])
                elif msg[0] == "fotos_geradas" and self.pg:
                    self.pg.fotos_geradas(msg[1], msg[2])
                elif msg[0] == "foto_enviada":
                    aviso = ("Imagem do CNPJ na galeria do emulador: no TikTok, anexe a primeira da galeria."
                             if msg[1].startswith("cnpj_") else
                             "Foto no emulador. No app: trocar foto → Galeria, ela é a primeira.")
                    self.status(aviso, "ok")
                    if self.pg:
                        self.pg.status(aviso, "ok")
                elif msg[0] == "caixinhas_d1" and self.pg:
                    self.pg.cx_resultado_d1(*msg[1:])
                elif msg[0] == "email_status":
                    self.receber_emails(msg[1])
                elif msg[0] == "email_erro":
                    self.erro_emails(msg[1], msg[2])
                elif msg[0] == "email_ping" and self.pg:
                    self.pg.resposta_conexao(*msg[1:])
                elif msg[0] == "proxies_testados" and self.pg:
                    self.pg.proxies_testados(msg[1])
                elif msg[0] == "aparelho" and self.pg:
                    self.pg.aparelho_lido(msg[1])
                elif msg[0] == "empresa" and self.pg:
                    self.pg.empresa_lida(*msg[1:])
                elif msg[0] == "empresa_form":
                    _, feitos, resto = msg
                    if self.pg:
                        self.pg.rotina_evento("empresa_form", feitos is not None, resto)
                    if feitos is None:
                        self.status(f"Não consegui preencher: {resto}.", "erro")
                    elif feitos:
                        self.status(f"Preenchi {len(feitos)} campo{'s' if len(feitos) != 1 else ''}: "
                                    f"{', '.join(dict.fromkeys(feitos))}. Confira na tela e toque em Enviar.", "ok")
                    else:
                        self.status("Não achei campo da empresa vazio nesta tela. Abra o formulário de verificação "
                                    "do TikTok e tente de novo.", "erro")
                elif msg[0] == "gerenciador":
                    self.receber_gerenciador(msg[1], msg[2])
                    if self.pg:
                        self.pg.rotina_evento("gerenciador", msg[1] not in ("erro", "euro"),
                                              msg[2] if msg[1] == "erro" else "a conta está em euro")
                elif msg[0] == "proxy":
                    self.receber_proxy(msg)
                elif msg[0] == "pedir_codigo":
                    self.pedir_codigo(msg[1], msg[2] if len(msg) > 2 else False, msg[3] if len(msg) > 3 else "")
                elif msg[0] == "codigo_fechar":
                    self.fechar_jan_codigo()
                elif msg[0] == "codigo_auto":
                    self.codigo_automatico(msg[1])
                elif msg[0] == "login_aviso":
                    self.status(msg[1])
                    if self.pg:
                        self.pg.status(msg[1])
                elif msg[0] == "login":
                    _, ok, detalhe = msg
                    self.entrando_conta = ""
                    if ok:
                        self.status("E-mail e senha postos" + (f" e toquei em {detalhe.capitalize()}." if detalhe
                                                               else ". Toque em Log in."), "ok")
                    else:
                        self.status(f"Não consegui entrar: {detalhe}.", "erro")
                    if self.pg:
                        self.pg.rotina_evento("login", ok, detalhe)
                elif msg[0] == "data":
                    _, ok, detalhe = msg
                    if ok:
                        aviso, cor = "Data de nascimento posta" + (f" e toquei em {detalhe}." if detalhe else "."), "ok"
                    else:
                        aviso, cor = f"Não consegui pôr a data: {detalhe}. Ponha à mão e clique em Pular.", "erro"
                    self.status(aviso, cor)
                    if self.pg:
                        if not ok:
                            self.pg.assistente_falhou("data")
                        self.pg.status(aviso, cor)
                elif msg[0] == "replay_fim":  # replay pela tecla com o painel de gravações escondido
                    self.replay_solto = False
                    self.status("Replay interrompido." if msg[1] else "Replay terminado.", "info" if msg[1] else "ok")
        except queue.Empty:
            pass
        self.root.after(50, self.processar_fila)

    def status(self, texto, tipo="info"):
        self.status_txt, self.status_tipo = texto, tipo
        if getattr(self, "lbl_status", None) and self.lbl_status.winfo_exists():
            cor = {"ok": self.t["ok"], "erro": self.t["erro"]}.get(tipo, self.t["muted"])
            self.lbl_status.configure(text=texto, fg=self.t["erro"] if tipo == "erro" else self.t["muted"])
            self.lbl_ponto.configure(fg=cor)

    def verificar_saudacao(self):
        """Redesenha os cartões quando muda de Bom dia para Boa tarde etc."""
        if saudacao() != self.saudacao_atual:
            self.saudacao_atual = saudacao()
            self.construir()
        self.root.after(60_000, self.verificar_saudacao)

    # --- atalhos

    def todos_atalhos(self):
        """[(chave, atalho)] das mensagens e das gravações.
        chave = ("msg", índice) ou ("grav", pasta, nome)."""
        lista = [(("msg", i), t["atalho"]) for i, t in enumerate(self.textos) if t.get("atalho")]
        acoes = [(("acao", k), a) for k, a in (self.cfg.get("atalhos_acoes") or {}).items()]
        return lista + self.atalhos_gravacoes() + acoes

    def conferir_acoes(self):
        """Tira das ações as teclas que uma mensagem ou gravação já usa (elas têm prioridade)."""
        acoes = self.cfg.get("atalhos_acoes")
        if not isinstance(acoes, dict):
            acoes = self.cfg["atalhos_acoes"] = {}
        usadas = {a["nome"] for c, a in self.todos_atalhos() if c[0] != "acao"}
        for k in [k for k, a in acoes.items() if a["nome"] in usadas]:
            del acoes[k]

    def atalhos_gravacoes(self):
        """Teclas das gravações. Lê os arquivos uma vez e guarda: esta lista é usada a cada tecla
        apertada. Toda mudança nas gravações passa por registrar_atalhos, que limpa a cópia."""
        if self._atalhos_grav is None:
            lista = []
            try:
                for pasta, nomes in listar_gravacoes():
                    for nome in nomes:
                        try:
                            g = ler_gravacao(arquivo_gravacao(pasta, nome))
                        except (OSError, ValueError):
                            continue
                        if g["atalho"]:
                            lista.append((("grav", pasta, nome), g["atalho"]))
            except OSError:
                pass
            self._atalhos_grav = lista
        return self._atalhos_grav

    def dono_atalho(self, nome, exceto=None):
        return next((c for c, a in self.todos_atalhos() if a["nome"] == nome and c != exceto), None)

    @staticmethod
    def descrever_dono(chave):
        if chave[0] == "acao":
            return f"em \"{NOMES_ACOES[chave[1]]}\""
        return f"na mensagem {chave[1] + 1}" if chave[0] == "msg" else f"na gravação {chave[2]}"

    def tirar_atalho(self, chave):
        """Deixa a mensagem, gravação ou ação sem tecla (a tecla foi para outra)."""
        if chave[0] == "acao":
            self.cfg["atalhos_acoes"].pop(chave[1], None)
            self.salvar()
            return
        if chave[0] == "msg":
            self.textos[chave[1]]["atalho"] = None
            self.salvar()
            return
        self._atalhos_grav = None
        caminho = arquivo_gravacao(chave[1], chave[2])
        try:
            g = ler_gravacao(caminho)
            escrever_passos(caminho, g["passos"], None, g["acao"])
        except (OSError, ValueError):
            pass

    def acionar(self, chave):
        if chave[0] == "msg":
            self.enviar_indice(chave[1])
        elif chave[0] == "acao":
            self.acionar_acao(chave[1])
        else:
            self.acionar_gravacao(chave[1], chave[2])

    def acionar_gravacao(self, pasta, nome):
        try:
            g = ler_gravacao(arquivo_gravacao(pasta, nome))
        except (OSError, ValueError):
            self.status(f"A gravação {nome} não existe mais.", "erro")
            self.registrar_atalhos()
            return
        if g["acao"] == "usar":
            self.cfg["gravacao_ativa"] = [pasta, nome]
            self.salvar()
            self.construir()
            self.status(f"Em uso: {nome}.", "ok")
            if self.pg:
                self.pg.status(f"Em uso: {nome} (pela tecla {g['atalho']['nome']}).", "ok")
        elif self.pg:
            self.pg.repetir(pasta, nome)  # apertar de novo durante um replay para
        elif self.replay_solto:
            self.adb.parar.set()
        else:
            self.replay_solto = True
            self.status(f"Replay de {nome}…")
            self.adb.agendar(self.adb.repetir_passos, g["passos"])

    # --- ações com tecla própria (código, senha, bio, assistente)

    def ultimo_codigo(self, email=None, ignorar=None):
        """(código, conta) do e-mail mais novo que tem código, ou None.
        email: só dessa conta (senão, todas as não escondidas). ignorar: mensagens (data, assunto) que não contam."""
        d = self.email_dados
        if not d:
            return None
        achados = []
        for c in d["contas"]:
            if email and c.get("email") != email:
                continue
            if not email and c.get("email") in self.cfg["emails_ocultos"]:
                continue
            for m in c.get("mensagens") or []:
                if ignorar is not None and (m.get("data"), m.get("assunto")) in ignorar:
                    continue
                cod = achar_codigo(m.get("assunto"))
                if cod:
                    achados.append((m.get("data") or "", cod, c))
        if not achados:
            return None
        achados.sort(key=lambda x: x[0], reverse=True)
        return achados[0][1], achados[0][2]

    def colar_bio(self, frase, campo=None, avancar=False):
        self.ultima_bio = frase
        self.enviar_texto(frase, f"bio: {frase}", gravacao=False, campo=campo, avancar=avancar)

    def sortear_bio(self):
        bios = bios_de(self.cfg)
        if not bios:
            self.status("Não há frases de bio. Crie em Cadastro → Bio.", "erro")
            return None
        frase = secrets.choice([b for b in bios if b != self.ultima_bio] or bios)
        self.colar_bio(frase)
        return frase

    def acionar_acao(self, acao):
        if acao == "assistente":
            if not self.pg:
                self.mostrar_gravacoes()
            self.pg.assistente_tecla()
            return
        if acao == "curtir":
            self.anotar("curtir", ligar=not self.auto_id)
        if acao == "codigo":
            a = self.pg.assist if self.pg else None
            achado = self.ultimo_codigo(a["email"] if a and a.get("email") else None)
            if not achado:
                self.status("Nenhum código nos e-mails ainda." if self.email_dados
                            else "A aba E-mails não está conectada.", "erro")
                return
            cod, conta = achado
            self.enviar_texto(cod, f"código {cod} ({conta.get('email')})", gravacao=False, campo="codigo")
        elif acao in ("senha", "email"):
            contas = self.cfg["contas"]
            if not contas:
                self.status("Nenhuma conta guardada ainda (aba Contas).", "erro")
                return
            self.enviar_texto(contas[0][acao], "senha" if acao == "senha" else contas[0]["email"], gravacao=False,
                              campo=acao)
        elif acao == "curtir":
            if self.auto_id:
                self.parar_curtir_auto()
            else:
                self.iniciar_curtir_auto()
        elif acao == "bio":
            bios = bios_de(self.cfg)
            if bios:
                self.colar_bio(secrets.choice([b for b in bios if b != self.ultima_bio] or bios), campo="bio")
            else:
                self.status("Não há frases de bio. Crie em Cadastro → Bio.", "erro")

    # --- curtir automático (F7 liga e desliga)

    def tecla_curtir(self):
        a = (self.cfg.get("atalhos_acoes") or {}).get("curtir")
        return a["nome"] if a else ""

    def intervalo_curtir(self):
        try:
            return min(3600, max(3, int(self.cfg.get("curtir_auto_s") or 30)))
        except (TypeError, ValueError):
            return 30

    def _curtir_auto(self):
        """Roda na thread do adb: a falha volta como mensagem para contar as falhas seguidas."""
        try:
            self.adb.curtir()
        except AdbErro as e:
            self.ui.put(("curtir_falhou", str(e)))

    def iniciar_curtir_auto(self):
        self.auto_total, self.auto_falhas = 0, 0
        self.auto_falta = self.intervalo_curtir()
        self.adb.agendar(self._curtir_auto)  # a primeira curtida sai na hora
        self.auto_id = self.root.after(1000, self.tique_curtir)
        self.mostrar_barra_auto()
        tecla = self.tecla_curtir()
        self.status(f"Curtir automático ligado: a cada {self.intervalo_curtir()} s."
                    + (f" {tecla} desliga." if tecla else ""), "ok")

    def parar_curtir_auto(self, aviso=None):
        if self.auto_id:
            self.root.after_cancel(self.auto_id)
        self.auto_id = None
        self.mostrar_barra_auto()
        if aviso:
            self.status(aviso, "erro")
        else:
            self.status(f"Curtir automático desligado ({self.auto_total} curtidas).", "info")

    def tique_curtir(self):
        self.auto_falta -= 1
        if self.auto_falta <= 0:
            if not (self.pg and self.pg.gravacao):  # gravando: não toca na tela, tenta no próximo ciclo
                self.adb.agendar(self._curtir_auto)
            self.auto_falta = self.intervalo_curtir()
        self.atualizar_barra_auto()
        self.auto_id = self.root.after(1000, self.tique_curtir)

    def mostrar_barra_auto(self):
        """Mostra a barra do cronômetro (acima dos botões) só com o curtir automático ligado."""
        self.atualizar_botao_curtir()
        b = self.barra_auto
        if not b or not b.winfo_exists():
            return
        if self.auto_id:
            if not b.winfo_ismapped():
                b.pack(side="bottom", fill="x", padx=14, pady=(8, 0), before=self.sep_rodape)
            self.atualizar_barra_auto()
        else:
            b.pack_forget()

    def atualizar_botao_curtir(self):
        b = getattr(self, "btn_curtir", None)
        if not b or not b.winfo_exists():
            return
        t, lbl = self.t, b.label
        if self.auto_id:
            m, s = divmod(max(0, self.auto_falta), 60)
            lbl.cor_normal = t["accent"]
            lbl.configure(text=f"♥ {m:02d}:{s:02d}  ■", bg=t["accent"], fg=t["on_accent"])
        else:
            tecla = self.tecla_curtir()
            lbl.cor_normal = t["surface"]
            lbl.configure(text="♥ Curtir auto" + (f" · {tecla}" if tecla else ""), bg=t["surface"], fg=t["text"])

    def atualizar_barra_auto(self):
        self.atualizar_botao_curtir()
        lbl = getattr(self, "lbl_auto", None)
        if not lbl or not lbl.winfo_exists():
            return
        m, s = divmod(max(0, self.auto_falta), 60)
        lbl.configure(text=f"♥ Próxima em {m:02d}:{s:02d} · a cada {self.intervalo_curtir()} s"
                           + (f" · {self.auto_total} feitas" if self.auto_total else ""))

    def editar_tempo_curtir(self):
        """Janela para mudar o intervalo do curtir automático (aceita 30, 90s, 1:30 ou 2m)."""
        t = self.t
        d = tk.Toplevel(self.root, bg=t["bg"], padx=18, pady=16)
        d.title("Curtir automático")
        d.attributes("-topmost", True)
        d.transient(self.root)
        d.geometry(f"+{self.root.winfo_rootx() + 10}+{self.root.winfo_rooty() + 60}")
        tk.Label(d, text="Curtir automático", font=self.fonte(2, "bold"), bg=t["bg"], fg=t["text"],
                 anchor="w").pack(fill="x")
        tecla = self.tecla_curtir()
        tk.Label(d, text="Tempo entre uma curtida e outra (ex.: 30, 1:30 ou 2m)."
                         + (f"\n{tecla} liga e desliga." if tecla else ""),
                 font=self.fonte(-3), bg=t["bg"], fg=t["muted"], anchor="w", justify="left").pack(
            fill="x", pady=(8, 2))
        moldura = tk.Frame(d, bg=t["accent"])
        moldura.pack(fill="x")
        var = tk.StringVar(value=str(self.intervalo_curtir()))
        ent = tk.Entry(moldura, textvariable=var, font=self.fonte(), bg=t["input"], fg=t["text"], width=18,
                       insertbackground=t["text"], relief="flat", bd=0, highlightthickness=0)
        ent.pack(fill="x", padx=1, pady=1, ipady=6, ipadx=6)
        rapidos = tk.Frame(d, bg=t["bg"])
        rapidos.pack(fill="x", pady=(8, 0))
        for seg, rot in ((10, "10 s"), (30, "30 s"), (60, "1 min"), (120, "2 min")):
            self.botao(rapidos, rot, lambda seg=seg: var.set(str(seg)), fonte=self.fonte(-4), padx=6,
                       pady=3).pack(side="left", padx=(0, 4))
        erro = tk.Label(d, text="", font=self.fonte(-4), bg=t["bg"], fg=t["erro"], anchor="w", justify="left",
                        wraplength=280)
        erro.pack(fill="x", pady=(6, 8))

        def ler(txt):
            txt = txt.strip().lower().replace(" ", "").replace(",", ".")
            try:
                if ":" in txt:
                    mm, ss = txt.split(":", 1)
                    return int(mm or 0) * 60 + int(ss or 0)
                if txt.endswith("min"):
                    return round(float(txt[:-3]) * 60)
                if txt.endswith("m"):
                    return round(float(txt[:-1]) * 60)
                return round(float(txt.rstrip("s")))
            except ValueError:
                return None

        def salvar(e=None):
            seg = ler(var.get())
            if seg is None:
                erro.configure(text="Escreva um tempo, por exemplo 30 ou 1:30.")
                return "break"
            if not 3 <= seg <= 3600:
                erro.configure(text="Use de 3 segundos a 60 minutos.")
                return "break"
            self.cfg["curtir_auto_s"] = seg
            self.salvar()
            d.destroy()
            if self.auto_id:  # ligado: recomeça a contagem com o tempo novo
                self.auto_falta = seg
                self.atualizar_barra_auto()
            self.status(f"Curtir automático: a cada {seg} s.", "ok")
            return "break"

        def cancelar(e=None):
            d.destroy()
            return "break"

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x")
        self.botao(linha, "Cancelar", cancelar, pady=8).pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.botao(linha, "Salvar", salvar, "primario", fonte=self.fonte(0, "bold"), pady=8).pack(
            side="left", fill="x", expand=True)
        d.bind("<Return>", salvar)
        d.bind("<Escape>", cancelar)
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        ent.focus_set()
        ent.select_range(0, "end")

    # --- limpar / reinstalar o TikTok e o TikTok Studio

    def menu_resetar(self, widget):
        m = self.novo_menu()
        for p in APPS_RESET:
            m.add_command(label=f"Limpar dados e cache: {nome_app(p)}",
                          command=lambda p=p: self.resetar((p,), False))
        m.add_command(label="Limpar dados e cache: os dois", command=lambda: self.resetar(APPS_RESET, False))
        m.add_separator()
        for p in APPS_RESET:  # tudo automático: pela Play Store (ou pelo instalador da pasta apps)
            m.add_command(label=f"Desinstalar e reinstalar: {nome_app(p)}",
                          command=lambda p=p: self.resetar((p,), True))
        m.add_command(label="Desinstalar e reinstalar: os dois", command=lambda: self.resetar(APPS_RESET, True))
        m.add_separator()
        m.add_command(label="Abrir a pasta dos instaladores", command=self.abrir_pasta_apps)
        m.add_separator()
        m.add_command(label="Desinstalar e reinstalar o emulador (wipe data + cold boot)…",
                      command=self.reinstalar_emulador)
        if not self.adb.waydroid:
            m.add_command(label="📱 Aparelho novo de verdade (zera e reinstala o TikTok)…",
                          command=self.aparelho_novo_de_verdade)
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() - 10)

    # --- proxy (IP) do emulador

    def anotar(self, acao, **dados):
        """Botão deste painel clicado enquanto grava: entra na gravação (o replay faz igual)."""
        if self.pg:
            self.pg.rotina_anotar(acao, **dados)

    def gravando_ou_rodando(self):
        return bool(self.pg and (self.pg.gravacao or self.pg.rotina_exec))

    def remover_proxy_botao(self):
        self.anotar("proxy_remover")
        self.adb.agendar(self.adb.remover_proxy)

    def usar_proxy(self, proxy):
        """Aba Proxies: clicou num proxy da lista."""
        if self.trocando_proxy:
            self.status("Já estou trocando o proxy. Espere terminar.", "erro")
            return
        self.trocando_proxy = True
        self.atualizar_botao_proxy()
        self.status(f"Pondo o proxy {mostra_proxy(proxy)} no emulador…")
        threading.Thread(target=self.adb.usar_proxy, args=(proxy, list(self.cfg["proxies"])), daemon=True).start()
        if self.pg and self.cfg.get("aba_direita") == "proxies":
            self.pg.construir()

    def trocar_proxy(self, aleatorio=False, renovar=False, baixar=False):
        if self.trocando_proxy:
            self.status("Já estou trocando o proxy. Espere terminar.", "erro")
            return False
        self.anotar("proxy", aleatorio=aleatorio, renovar=renovar, baixar=baixar)
        self.trocando_proxy = True
        self.atualizar_botao_proxy()
        self.status("Baixando proxies grátis da internet…" if baixar else "Trocando o proxy do emulador…")
        if self.pg and self.cfg.get("aba_direita") == "proxies":
            self.pg.construir()
        threading.Thread(target=self.adb.trocar_proxy, daemon=True,
                         args=(list(self.cfg["proxies"]), self.cfg["proxy_atual"], aleatorio, renovar,
                               baixar)).start()
        return True

    def _vigiar_proxy(self):
        """Thread: a cada minuto confere se o proxy do emulador ainda funciona (tira se morreu)."""
        try:
            self.adb.retomar_ponte(self.cfg.get("proxy_atual") or "")  # proxy com senha: a ponte volta
        except Exception:
            registrar("ERRO ao retomar a ponte do proxy", sys.exc_info())
        time.sleep(15)
        while True:
            if not self.trocando_proxy:
                try:
                    self.adb.vigiar_proxy()
                except Exception:
                    registrar("ERRO ao conferir o proxy", sys.exc_info())
            try:
                self.adb.vigiar_travamento()
            except Exception:
                registrar("ERRO ao conferir se o emulador travou", sys.exc_info())
            try:
                if self.adb.waydroid or self.adb._qemu_rodando():
                    self.adb.vigiar_tela_branca()
            except Exception:
                registrar("ERRO ao conferir a tela branca", sys.exc_info())
            time.sleep(60)

    def menu_proxy(self, widget):
        m = self.novo_menu()
        m.add_command(label="Próximo proxy", command=self.trocar_proxy)
        m.add_command(label="Proxy aleatório", command=lambda: self.trocar_proxy(aleatorio=True))
        m.add_separator()
        m.add_command(label="Ver o proxy do emulador", command=lambda: self.adb.agendar(self.adb.ver_proxy))
        m.add_command(label="Remover proxy (voltar ao IP normal)",
                      command=self.remover_proxy_botao)
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() - 10)

    def abrir_arquivo(self, caminho):
        try:
            if WINDOWS:
                os.startfile(caminho)
            else:
                subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", caminho])
        except OSError as e:
            self.status(f"Não consegui abrir: {e}", "erro")

    def codigo_automatico(self, codigo):
        """O painel achou o código na Caixa de Recebimento e já digitou: fecha a caixinha."""
        self.fechar_jan_codigo()
        aviso = f"Código {codigo} pego no e-mail e colocado sozinho."
        self.status(aviso, "ok")
        if self.pg:
            self.pg.status(aviso, "ok")

    def fechar_jan_codigo(self):
        jan = getattr(self, "jan_codigo", None)
        self.jan_codigo = None
        if jan is not None:
            jan.respondeu.append(1)  # fechar daqui não conta como resposta
            try:
                jan.destroy()
            except tk.TclError:
                pass

    def pedir_codigo(self, onde, auto=False, email="", ao_enviar=None, sugestao=""):
        """Caixinha para colar o código do e-mail (login, criar conta, Gerenciador, gravação).
        auto: o e-mail está na Caixa de Recebimento (scalefleet) e o painel procura o código sozinho.
        ao_enviar(codigo): quem recebe o código ("" = fechou sem código); sem ele, vai para o adb."""
        self.fechar_jan_codigo()
        lugar = {"site": "site", "gerenciador": "Gerenciador"}.get(onde, "app")
        conta = f" ({email})" if email else ""
        aviso = (f"O {lugar} do TikTok pediu o código do e-mail{conta}. "
                 + ("Procurando o código na Caixa de Recebimento: ele entra sozinho." if auto
                    else "Este e-mail não é da Caixa de Recebimento: abra o e-mail, copie o código e cole "
                         "na caixinha. Depois a gravação continua sozinha."))
        self.status(aviso, "info" if auto else "erro")
        if self.pg:
            self.pg.status(aviso, "info" if auto else "erro")
        jan = tk.Toplevel(self.root)
        jan.title("Código do TikTok")
        jan.attributes("-topmost", True)
        jan.configure(bg=self.t["bg"], padx=16, pady=14)
        tk.Label(jan, text="Código que chegou no e-mail:", font=self.fonte(0, "bold"), bg=self.t["bg"],
                 fg=self.t["text"]).pack(anchor="w")
        if email:
            tk.Label(jan, text=email, font=self.fonte(-2, "bold"), bg=self.t["bg"], fg=self.t["accent"],
                     justify="left").pack(anchor="w")
        if not auto:
            tk.Label(jan, text="Abra esse e-mail (Gmail, Outlook…), copie o código do TikTok\n"
                               "e clique em Colar e depois em Enviar.", font=self.fonte(-4), bg=self.t["bg"],
                     fg=self.t["muted"], justify="left").pack(anchor="w")
        if auto:
            tk.Label(jan, text="Procurando sozinho no e-mail… não precisa fazer nada.\n"
                               "Se demorar, cole aqui.", font=self.fonte(-4), bg=self.t["bg"],
                     fg=self.t["muted"], justify="left").pack(anchor="w")
        var = tk.StringVar(value=sugestao)
        try:  # já vem com o que estiver copiado, se parecer um código
            copiado = self.root.clipboard_get().strip()
            if not sugestao and re.fullmatch(r"[A-Za-z0-9]{4,8}", copiado):
                var.set(copiado)
        except tk.TclError:
            pass
        campo = tk.Entry(jan, textvariable=var, font=self.fonte(6, "bold"), width=10, justify="center")
        campo.pack(fill="x", pady=(8, 10))
        respondeu = []
        jan.respondeu = respondeu
        self.jan_codigo = jan

        def enviar(codigo):
            if respondeu:
                return
            respondeu.append(1)
            if self.jan_codigo is jan:
                self.jan_codigo = None
            jan.destroy()
            if ao_enviar:
                ao_enviar(re.sub(r"\s", "", codigo or ""))
            else:
                self.adb.codigos.put(codigo)
        linha = tk.Frame(jan, bg=self.t["bg"])
        linha.pack(fill="x")
        def colar():
            try:
                var.set(self.root.clipboard_get().strip())
                campo.icursor("end")
            except tk.TclError:
                pass  # nada copiado
        self.botao(linha, "Colar", colar, "neutro", pady=6).pack(side="left", expand=True, fill="x", padx=(0, 6))
        self.botao(linha, "Enviar", lambda: enviar(var.get()), "primario", pady=6).pack(
            side="left", expand=True, fill="x")
        jan.protocol("WM_DELETE_WINDOW", lambda: enviar(""))
        campo.bind("<Return>", lambda e: enviar(var.get()))
        campo.focus_force()
        jan.lift()
        if not auto:
            jan.bell()  # chama a atenção: precisa de alguém colar o código

    def receber_gerenciador(self, estado, detalhe):
        """Resultado de Adb.conectar_gerenciador (aba Empresa → Conectar ao Gerenciador)."""
        nomes = {"Razão social": "nome da empresa", "Telefone": "telefone", "CNPJ": "CNPJ",
                 "Endereço": "endereço", "CEP": "CEP"}

        def lista(feitos):
            return ", ".join(nomes.get(f, f) for f in dict.fromkeys(feitos)) or "nada (já estava preenchido)"

        def anexo(det, i):
            a = det[i] if len(det) > i else ""
            return {"anexada": "; anexei a imagem do CNPJ",
                    "escolher": "; abri a escolha da imagem: toque na imagem do CNPJ (a mais nova)"}.get(a, "")
        if estado == "pronto":
            aviso, tipo = "Pronto: o Promover está ligado ao Gerenciador de Anúncios.", "ok"
        elif estado == "euro":
            aviso, tipo = ("Esta conta do Promover está em euro: por enquanto o painel só liga contas em "
                           "real (BRL)."), "erro"
        elif estado == "empresa":
            feitos, ddi, acento = detalhe[:3]
            aviso = (f"Formulário da empresa: pus {lista(feitos)}" + anexo(detalhe, 3)
                     + ("" if ddi else "; troque o código do telefone para BR +55")
                     + ("; o nome foi sem acento: ponha os acentos iguais ao comprovante (ou ligue o modo "
                        "Digitar e clique de novo)" if acento else "")
                     + ". Escolha o Industry, confira e toque em Continue. Depois clique aqui de novo.")
            tipo = "ok"
        elif estado == "imposto":
            feitos, estado_uf = detalhe[:2]
            aviso = (f"Formulário do CNPJ: pus {lista(feitos)}" + anexo(detalhe, 2)
                     + (f" e o estado {estado_uf}" if estado_uf else "; escolha o estado (State/Province)")
                     + ". Confira bem (o CNPJ não muda depois) e toque em Confirm.")
            tipo = "ok"
        else:
            aviso, tipo = f"Não consegui ligar ao Gerenciador: {detalhe}.", "erro"
        self.status(aviso, tipo)
        if self.pg:
            self.pg.status(aviso, tipo)

    def receber_proxy(self, msg):
        if msg[1] in ("ok", "falhou"):
            self.trocando_proxy = False
            if self.pg:  # gravação rodando esperando o proxy
                self.root.after(0, lambda: self.pg.rotina_evento(
                    "proxy", msg[1] == "ok", msg[2] if msg[1] == "falhou" else ""))
        if msg[1] == "ok":
            _, _, proxy, ip, lista = msg
            self.cfg["proxies"], self.cfg["proxy_atual"] = lista, proxy
            self.salvar()
            self.status(f"Proxy trocado: {mostra_proxy(proxy)} → IP {ip}. Reinicie o app para valer.", "ok")
        elif msg[1] == "falhou":
            self.status(msg[2], "erro")
        elif msg[1] == "removido":
            self.cfg["proxy_atual"] = ""
            self.salvar()
            self.status("Proxy removido: o emulador voltou ao IP normal.", "ok")
        elif msg[1] == "caiu":
            self.cfg["proxy_atual"] = ""
            self.salvar()
            self.status(f"O proxy {mostra_proxy(msg[2])} parou e o emulador ficou sem internet. Tirei o proxy: "
                        "agora ele usa a internet do PC.", "ok")
        elif msg[1] == "info":
            self.status(f"Proxy no emulador: {mostra_proxy(msg[2]) or 'nenhum (IP normal)'}.", "ok")
            if msg[2] != self.cfg["proxy_atual"]:
                self.cfg["proxy_atual"] = msg[2]
                self.salvar()
        self.atualizar_botao_proxy()
        if self.pg and self.cfg.get("aba_direita") == "proxies":
            self.pg.construir()

    def atualizar_botao_proxy(self):
        b = getattr(self, "btn_proxy", None)
        if not b or not b.winfo_exists():
            return
        if self.trocando_proxy:
            texto = "🌐 Trocando…"
        elif self.cfg["proxy_atual"]:
            texto = f"🌐 {self.cfg['proxy_atual'].split(':')[0]}{' 🔒' if tem_senha(self.cfg['proxy_atual']) else ''}"  # o IP em uso; clicar troca
        else:
            texto = "🌐 Proxy"
        b.label.configure(text=texto)

    def reinstalar_emulador(self):
        if self.ligando_emulador:
            self.status("O emulador já está ligando. Espere terminar.", "erro")
            return
        if self.resetando:
            self.status("Espere terminar a limpeza/instalação que está rodando.", "erro")
            return
        if self.pg and self.pg.gravacao:
            self.status("Termine ou cancele a gravação antes.", "erro")
            return
        avd = self.cfg.get("avd") or (self.avds[0] if self.avds else "")
        if not messagebox.askyesno(
                "Reinstalar o emulador",
                f"Desinstalar e reinstalar o emulador {avd or ''} do zero?\n\n"
                "• Fecha o emulador\n• Apaga o aparelho virtual inteiro (apps, contas, fotos, snapshots)\n"
                "• Recria com a mesma configuração e liga com wipe data + cold boot\n\n"
                "Não dá para desfazer.", icon="warning", parent=self.root):
            return
        if self.auto_id:
            self.parar_curtir_auto()
        self.ligando_emulador = True
        self.atualizar_botao_ligar()
        self.status("Reinstalando o emulador…")
        self.adb.agendar(self.adb.reinstalar_emulador, avd or None)

    def resetar(self, pacotes, reinstalar, confirmar=True):
        """confirmar=False: replay de uma gravação (a pessoa já confirmou quando gravou)."""
        if self.resetando:
            self.status("Espere terminar a limpeza/instalação que está rodando.", "erro")
            return False
        nomes = " e ".join(nome_app(p) for p in pacotes)
        if reinstalar:
            pergunta = (f"Desinstalar e reinstalar {nomes}?\n\nApaga tudo do app no emulador (a conta sai) e "
                        "instala a versão mais nova pela Play Store, tudo sozinho. Se faltar espaço, o emulador "
                        "reinicia sozinho para limpar. Leva uns minutos: não mexa no emulador.")
        else:
            pergunta = f"Limpar dados e cache de {nomes}?\n\nA conta sai e o app volta como recém-instalado."
        if confirmar and not messagebox.askyesno("Limpar / reinstalar", pergunta, parent=self.root):
            return False
        self.anotar("reinstalar_apps" if reinstalar else "limpar_apps", pacotes=list(pacotes))
        if self.auto_id:  # sem curtir no meio da reinstalação
            self.parar_curtir_auto()
        self.resetando = True
        self.status("Começando…")
        self.adb.agendar(self.adb.resetar_apps, tuple(pacotes), reinstalar)
        return True

    def abrir_pasta_apps(self):
        os.makedirs(PASTA_APPS, exist_ok=True)
        try:
            if WINDOWS:
                os.startfile(PASTA_APPS)
            else:
                subprocess.Popen(["xdg-open", PASTA_APPS])
        except OSError as e:
            self.status(f"Não consegui abrir: {e}", "erro")

    def registrar_atalhos(self):
        self._atalhos_grav = None  # as gravações podem ter mudado: lê de novo
        self.parar_atalhos()
        linux = LINUX and wd is not None
        if not (WINDOWS or linux) or not self.cfg.get("atalhos_globais"):
            return
        lista, vistos = [], set()
        for chave, a in self.todos_atalhos():
            if (a.get("vk") or linux) and a["nome"] not in vistos:  # tecla repetida (arquivo mexido à mão): vale a 1ª
                vistos.add(a["nome"])
                lista.append((chave, a["mod"], a if linux else a["vk"], a["nome"]))
        try:
            # Linux: lê o teclado em /dev/input (funciona no Wayland, com o Waydroid em foco)
            self.atalhos = wd.AtalhosLinux(self.ui, lista) if linux else AtalhosGlobais(self.ui, lista)
        except Exception as e:
            if not getattr(self, "_avisou_atalhos", False):  # só uma vez: as teclas ainda valem com o painel em foco
                self._avisou_atalhos = True
                registrar(f"atalhos globais indisponíveis: {e}")
                # o detalhe técnico fica no erros.log; na tela, uma frase só
                self.status("As teclas F só funcionam com o painel em foco. Para valerem sempre, rode o "
                            "instalador de novo." if isinstance(e, PermissionError)
                            else "As teclas F só funcionam com o painel em foco.", "erro")
            return
        if self.atalhos.falhas:
            self.status("Teclas em uso por outro programa: " + ", ".join(self.atalhos.falhas), "erro")

    def parar_atalhos(self):
        if self.atalhos:
            self.atalhos.parar()
            self.atalhos = None

    def tecla_local(self, e):
        """Atalhos com o painel em foco, quando os globais estão desligados (ou fora do Windows)."""
        if self.atalhos:
            return
        apertado, _ = atalho_do_evento(e)
        if not apertado:
            return
        for chave, a in self.todos_atalhos():
            if a["mod"] != apertado["mod"]:
                continue
            if (a["vk"] == apertado["vk"]) if WINDOWS else (a["keysym"].lower() == apertado["keysym"].lower()):
                self.acionar(chave)
                return "break"

    def tecla_livre(self):
        usados = {a["nome"] for _, a in self.todos_atalhos()}
        for n in range(1, MAX_ATALHOS + 1):
            if f"F{n}" not in usados:
                return atalho_f(n)
        return None

    def aplicar(self):
        """Depois de mudar a lista de mensagens: salva, registra as teclas e redesenha."""
        self.salvar()
        self.registrar_atalhos()
        self.construir()

    # --- acoplamento ao emulador

    def acompanhar_emulador(self):
        estado = "desligado"
        if self.acoplador and self.cfg.get("acoplar"):
            try:
                estado = "acoplado" if self.encaixar() else "procurando"
            except Exception:
                estado = "procurando"
        tem = None
        if self.acoplador:
            try:
                tem = bool(self.acoplador.emulador([h for _, h in self.janelas_proprias()]))
            except Exception:
                tem = None
        elif self.adb.waydroid:
            tem = self.waydroid_ligado
        if tem != self.tem_emulador:
            if tem is not None and self.tem_emulador is not None:  # ajuda a entender quedas do emulador
                registrar("janela do emulador apareceu" if tem else "janela do emulador sumiu")
            self.tem_emulador = tem
            self.atualizar_botao_ligar()
        self.atualizar_pilula(estado)
        self.root.after(250, self.acompanhar_emulador)

    def vigiar_waydroid(self):
        """Linux: a cada 3 s vê se o Waydroid está ligado e mantém o adb conectado nele (sozinho)."""
        while True:
            try:
                ligado = self.adb.vigiar_waydroid()
            except Exception:
                registrar("ERRO vigiando o Waydroid", sys.exc_info())
                ligado = None
            if ligado != self.waydroid_ligado and self.waydroid_ligado is not None:
                registrar("Waydroid ligou" if ligado else "Waydroid desligou")
            self.waydroid_ligado = ligado
            time.sleep(3)

    def janelas_proprias(self):
        return [(self.root, int(self.root.wm_frame(), 16))]  # uma janela só (as abas estão dentro dela)

    # --- ligar o emulador

    def ligar_emulador(self, avd=None):
        if self.ligando_emulador:
            self.status("O emulador já está ligando. Espere a janela dele abrir.")
            return
        if self.pg and self.pg.gravacao:
            self.status("Termine ou cancele a gravação antes.", "erro")
            return
        if avd:
            self.cfg["avd"] = avd
            self.salvar()
        self.ligando_emulador = True
        self.atualizar_botao_ligar()
        self.status("Procurando o emulador…")
        self.adb.agendar(self.adb.ligar_emulador, avd)

    def mudar_app_ao_ligar(self):
        self.cfg["app_ao_ligar"] = self.var_app.get()
        self.salvar()
        app = self.cfg["app_ao_ligar"]
        self.status(f"Ao ligar o emulador, o painel abre {nome_app(app)}." if app
                    else "Ao ligar o emulador, nenhum app é aberto.", "ok")

    def atualizar_botao_ligar(self):
        """Mostra o botão grande "Ligar emulador" quando não há janela de emulador aberta."""
        b = self.btn_ligar
        if not b or not b.winfo_exists():
            return
        mostrar = self.ligando_emulador or self.tem_emulador is False
        b.label.configure(text="Ligando o emulador…" if self.ligando_emulador else "▶  Ligar emulador")
        if mostrar and not b.visivel:
            b.pack(fill="x", padx=14, pady=(0, 10), before=self.area_lista)
        elif not mostrar and b.visivel:
            b.pack_forget()
        b.visivel = mostrar

    def encaixar(self):
        janelas = self.janelas_proprias()
        area = self.acoplador.area([h for _, h in janelas])
        if not area:
            return False
        esq, topo, dir_, baixo, tela = area
        vao = Acoplador.VAO

        def largura(h):
            l, _, r, _ = self.acoplador.visivel(h)
            return r - l

        def cabe(x, w):
            return x >= tela[0] and x + w <= tela[2]

        # Mensagens do lado escolhido (ou do outro, se não couber)...
        wm = largura(janelas[0][1])
        opcoes = [(dir_ + vao, "direita"), (esq - vao - wm, "esquerda")]
        if self.cfg["lado"] == "esquerda":
            opcoes.reverse()
        xm, lado_m = next((o for o in opcoes if cabe(o[0], wm)), opcoes[0])
        self.posicionar(*janelas[0], xm, topo, baixo - topo)
        # ...e gravações do lado oposto. Sem espaço, fica colada do lado de fora das mensagens.
        if len(janelas) > 1:
            wg = largura(janelas[1][1])
            if lado_m == "direita":
                candidatos = [esq - vao - wg, xm + wm + vao]
            else:
                candidatos = [dir_ + vao, xm - vao - wg]
            xg = next((x for x in candidatos if cabe(x, wg)), None)
            if xg is None:
                xg = min(max(candidatos[0], tela[0]), tela[2] - wg)
            self.posicionar(*janelas[1], xg, topo, baixo - topo)
        return True

    def posicionar(self, janela, h, x, y, altura_vis):
        if not janela.winfo_ismapped():  # ainda abrindo: o tamanho medido não vale
            return
        vl, vt, vr, vb = self.acoplador.visivel(h)
        el, et, er, eb = self.acoplador.externo(h)
        # Diferença entre a área visível e o que o Tk chama de posição/tamanho.
        x_ext, y_ext = x - (vl - el), y - (vt - et)
        extra_altura = (vb - vt) - janela.winfo_height()
        altura = max(320, altura_vis - extra_altura)
        if (el, et) != (x_ext, y_ext) or janela.winfo_height() != altura:
            largura = janela.geometry().split("x")[0]  # a largura pedida, não a medida no meio do desenho
            janela.geometry(f"{largura}x{altura}+{x_ext}+{y_ext}")

    def atualizar_pilula(self, estado):
        self.estado_pilula = estado  # o topo é redesenhado ao trocar de aba: o selo novo nasce já certo
        p = getattr(self, "pilula", None)
        if not p or not p.winfo_exists() or getattr(p, "estado", None) == estado:
            return
        p.estado = estado
        t = self.t
        texto, bg, fg = {
            "acoplado": ("● Acoplado", t["badge_bg"], t["badge_fg"]),
            "procurando": ("○ Sem emulador", t["surface"], t["muted"]),
            "desligado": ("○ Solto", t["surface"], t["muted"]),
        }[estado]
        p.label.configure(text=texto, bg=bg, fg=fg)
        p.label.cor_normal = bg

    def alternar_acoplar(self):
        self.cfg["acoplar"] = not self.cfg.get("acoplar")
        self.salvar()
        if self.cfg["acoplar"]:
            self.status("Painel acoplado ao emulador.")
        else:
            self.status("Painel solto: arraste para onde quiser.")

    def mudar_lado(self):
        self.cfg["lado"] = self.var_lado.get()
        self.cfg["acoplar"] = True
        self.salvar()

    # --- gravações

    def passos_ativos(self):
        ref = self.cfg.get("gravacao_ativa")
        if not ref:
            return None
        try:
            return ler_passos(arquivo_gravacao(*ref))
        except (OSError, ValueError):
            return None

    def migrar_passos_antigos(self):
        """A versão anterior guardava uma gravação só dentro do textos.json: vira um arquivo em Geral."""
        passos = self.cfg.pop("passos", None)
        usar = self.cfg.pop("usar_passos", True)
        if not passos:
            return
        try:
            if any(nomes for _, nomes in listar_gravacoes()):
                return
            nome = nome_livre(PASTA_PADRAO, "Gravação")
            escrever_passos(arquivo_gravacao(PASTA_PADRAO, nome), passos)
        except OSError:
            return
        if usar:
            self.cfg["gravacao_ativa"] = [PASTA_PADRAO, nome]
        self.salvar()

    def mostrar_gravacoes(self):
        """Antes abria a janela de gravações; agora ela é uma aba."""
        if self.pg and self.cfg.get("aba_direita") == "mensagens":
            self.pg.mudar_aba("gravacoes")

    def esconder_gravacoes(self):
        if self.pg:
            self.pg.mudar_aba("mensagens")

    def alternar_gravacoes(self):
        if self.cfg.get("aba_direita") == "mensagens":
            self.mostrar_gravacoes()
        else:
            self.esconder_gravacoes()

    def mudar_velocidade(self, chave):
        self.cfg["velocidade_replay"] = chave
        self.salvar()
        rotulo = next(v[1] for v in VELOCIDADES if v[0] == chave)
        if self.pg:
            self.pg.construir()
            self.pg.status(f"Velocidade do replay: {rotulo}.", "ok")

    def mudar_espera(self, ms):
        self.cfg["espera_passos_ms"] = ms
        self.salvar()
        if self.pg:
            self.pg.construir()
            self.pg.status(f"Espera mínima entre passos: {rotulo_espera(ms)}.", "ok")

    # --- rolagem com a roda do mouse (vale para as duas janelas)

    def rolar(self, e):
        w = self.root.winfo_containing(e.x_root, e.y_root)
        if not w:
            return
        canvas = None
        while w is not None and canvas is None:  # sobe até a área que tem lista rolável
            canvas = self.rolaveis.get(str(w))
            w = w.master
        if not canvas or not canvas.winfo_exists() or canvas.lista.winfo_reqheight() <= canvas.winfo_height():
            return
        if e.num == 4:
            canvas.yview_scroll(-1, "units")
        elif e.num == 5:
            canvas.yview_scroll(1, "units")
        elif e.delta:
            canvas.yview_scroll(int(-e.delta / 120) or (-1 if e.delta > 0 else 1), "units")

    def em_lotes(self, lista, itens, montar, primeiros=12, lote=3):
        """Monta os primeiros itens já e o resto aos poucos, com a janela respondendo entre um lote e outro
        (no Linux cada janela do X custa ~6 ms: uma lista grande travava mais de 1 s). Os itens vão num quadro
        próprio, para o que vier depois na lista (a nota de rodapé) continuar embaixo de tudo."""
        bloco = tk.Frame(lista, bg=self.t["bg"])
        bloco.pack(fill="x")
        itens = list(itens)

        def seguir(i):
            if not bloco.winfo_exists():  # a aba foi montada de novo ou fechada no meio
                return
            fim = i + (primeiros if i == 0 else lote)
            for item in itens[i:fim]:
                montar(bloco, item)
            if fim < len(itens):
                self.root.after(1, lambda: seguir(fim))
        seguir(0)
        return bloco

    def lista_rolavel(self, pai, ao_mudar_largura=None):
        """Área com rolagem que ocupa o resto da janela. Retorna o frame onde pôr os itens."""
        t = self.t
        area = tk.Frame(pai, bg=t["bg"])
        area.pack(fill="both", expand=True, padx=(14, 4))
        canvas = tk.Canvas(area, bg=t["bg"], highlightthickness=0, bd=0)
        barra_rolagem = tk.Scrollbar(area, orient="vertical", command=canvas.yview, width=10)
        lista = tk.Frame(canvas, bg=t["bg"])
        janela = canvas.create_window((0, 0), window=lista, anchor="nw")
        canvas.configure(yscrollcommand=barra_rolagem.set)
        canvas.pack(side="left", fill="both", expand=True)
        canvas.lista = lista

        def ajustar(_=None):
            canvas.configure(scrollregion=canvas.bbox("all"))
            precisa = lista.winfo_reqheight() > canvas.winfo_height()
            if precisa and not barra_rolagem.winfo_ismapped():
                barra_rolagem.pack(side="right", fill="y", before=canvas)
            elif not precisa and barra_rolagem.winfo_ismapped():
                barra_rolagem.pack_forget()

        def largura(e):
            canvas.itemconfigure(janela, width=e.width - 10)
            if ao_mudar_largura:
                ao_mudar_largura(e.width)
            ajustar()

        canvas.bind("<Configure>", largura)
        lista.bind("<Configure>", ajustar)
        self.rolaveis[str(pai)] = canvas
        return lista

    # --- painel de e-mails

    def conectar_email(self):
        self.desconectar_email()
        api = self.cfg.get("email_api") or EMAIL_API_PADRAO
        self.email = ClienteEmail(self.ui, api, self.cfg["email_token"])
        self.email_estado, self.email_ok = "conectando…", False

    def desconectar_email(self):
        if self.email:
            self.email.fechar()
            self.email = None
        self.email_dados, self.email_estado, self.email_ok = None, "", False

    def receber_emails(self, novo):
        antes = self.email_dados
        if antes:
            totais = {c.get("email"): c.get("total", 0) for c in antes["contas"]}
            for c in novo["contas"]:
                anterior = totais.get(c.get("email"))
                if anterior is not None and c.get("total", 0) > anterior:
                    assunto = (c.get("mensagens") or [{}])[0].get("assunto", "")
                    aviso = f"Novo e-mail para {c.get('nome') or c.get('email')}: {assunto}"
                    self.status(aviso, "ok")
                    if self.pg:
                        self.pg.status(aviso, "ok")
                    break
        mudou = antes is None or antes.get("contas") != novo.get("contas")
        self.email_dados, self.email_ok = novo, True
        hora = time.strftime("%H:%M:%S")
        self.email_estado = f"ao vivo · {hora}"
        if self.pg:
            self.pg.emails_atualizados(mudou)

    def erro_emails(self, msg, auth):
        self.email_ok = False
        self.email_estado = "chave inválida" if auth else msg
        if self.pg:
            self.pg.emails_atualizados(False)

    def enviar_texto(self, texto, resumo=None, enter=False, gravacao=True, campo=None, avancar=False):
        """Manda um texto qualquer para o emulador, do mesmo jeito que as mensagens.
        gravacao=False: cola direto no campo em foco, sem rodar a gravação em uso.
        campo="email"/"senha"/"codigo"/"bio": procura esse campo na tela, toca nele e cola (sem gravação);
        avancar=True: depois toca em Continue/Next."""
        if self.pg and (self.pg.gravacao or self.pg.rotina_exec):
            gravacao = False  # botão do painel no meio de uma gravação: cola direto, sem rodar outra gravação
        resumo = resumo or texto.replace("\n", " ")
        resumo = resumo[:40] + ("…" if len(resumo) > 40 else "")
        self.status("Enviando…")
        if campo and self.cfg.get("achar_campos", True):
            if self.cfg["modo"] != "digitar":
                self.copiar(texto)
            atraso = max(0, int(self.cfg.get("atraso_colar_ms", 400))) / 1000
            self.adb.agendar(self.adb.preencher, campo, texto, atraso, resumo, avancar)
            return
        passos = self.passos_ativos() if gravacao else None
        if self.cfg["modo"] == "digitar":
            self.adb.agendar(self.adb.digitar, texto, enter, resumo, passos)
        else:
            self.copiar(texto)
            atraso = max(0, int(self.cfg.get("atraso_colar_ms", 400))) / 1000
            self.adb.agendar(self.adb.colar, enter, atraso, resumo, passos)

    # --- envio

    def enviar_indice(self, i):
        if 0 <= i < len(self.textos):
            self.enviar(i)

    def enviar(self, i):
        item = self.textos[i]
        self.anotar("mensagem", texto=item["texto"], enter=bool(item.get("enter")))
        self.piscar(i)
        self.enviar_texto(expandir(item["texto"]), enter=item.get("enter", False))

    def copiar(self, texto):
        self.root.clipboard_clear()
        self.root.clipboard_append(texto)
        self.root.update()
        self.adb._texto_fallback = None
        if LINUX and wd:  # o painel roda no XWayland; o Waydroid lê a área de transferência do Wayland
            if not wd.copiar_wayland(texto):
                self.adb._texto_fallback = texto

    def botao_colar(self):
        if self.cfg["modo"] == "digitar":  # jogo que bloqueia colar: digita o que está copiado no PC
            try:
                texto = self.root.clipboard_get()
            except tk.TclError:
                texto = ""
            if not texto.strip():
                self.status("Não há texto copiado no PC para digitar.", "erro")
                return
            self.enviar_texto(texto)
            return
        self.anotar("botao_colar")
        passos = None if self.gravando_ou_rodando() else self.passos_ativos()
        precisa_fallback = LINUX and wd and not shutil.which("wl-copy")
        if precisa_fallback:
            try:
                texto = self.root.clipboard_get()
            except tk.TclError:
                texto = ""
            if not texto.strip():
                self.status("Não há texto copiado no PC.", "erro")
                return
            self.copiar(texto)
            self.adb.agendar(self.adb.colar, False, 0.4, "Colar", passos)
        else:
            self.adb.agendar(lambda: (self.adb.parar.clear(), self.adb.antes_do_texto(passos),
                                      self.adb.tecla(KEYCODE_PASTE),
                                      self.adb.avisar("Colar enviado.")))

    def botao_enter(self):
        self.anotar("botao_enter")
        self.adb.agendar(lambda: (self.adb.tecla(KEYCODE_ENTER), self.adb.avisar("Enter enviado.")))

    # --- opções

    def mudar_fonte(self, delta):
        self.cfg["fonte"] = max(11, min(36, self.cfg["fonte"] + delta))
        self.salvar()
        self.construir()

    def mudar_tema(self):
        self.cfg["tema"] = self.var_tema.get()
        self.salvar()
        self.construir()

    def mudar_modo(self):
        novo = self.var_modo.get()
        if novo == self.cfg["modo"]:
            return
        self.cfg["modo"] = novo
        if novo == "digitar":
            self.status("Ativando teclado ADBKeyBoard…")
            self.adb.agendar(self.adb.ativar_digitar)
        else:
            self.adb.agendar(self.adb.restaurar_teclado)
            self.status("Modo Colar ativo.")
        self.salvar()
        self.construir()

    def novo_menu(self):
        t = self.t
        return tk.Menu(self.root, tearoff=0, font=self.fonte(-2), bg=t["surface"], fg=t["text"],
                       activebackground=t["accent"], activeforeground=t["on_accent"],
                       selectcolor=t["accent"], bd=1, relief="solid")

    def menu_opcoes(self, widget):
        m = self.novo_menu()
        m.add_command(label="Letra maior   A+", command=lambda: self.mudar_fonte(2))
        m.add_command(label="Letra menor   A−", command=lambda: self.mudar_fonte(-2))
        m.add_separator()
        self.var_tema = tk.StringVar(value=self.cfg["tema"])
        for chave, nome in NOMES_TEMA:
            m.add_radiobutton(label=f"Tema {nome.lower()}", value=chave, variable=self.var_tema,
                              command=self.mudar_tema)
        m.add_separator()
        self.var_modo = tk.StringVar(value=self.cfg["modo"])
        m.add_radiobutton(label="Enviar colando", value="colar", variable=self.var_modo,
                          command=self.mudar_modo)
        m.add_radiobutton(label="Enviar digitando (ADBKeyBoard)", value="digitar",
                          variable=self.var_modo, command=self.mudar_modo)
        m.add_separator()
        if len(self.avds) > 1:  # mais de um aparelho virtual: escolhe qual ligar
            sub = self.novo_menu()
            self.var_avd = tk.StringVar(value=self.cfg.get("avd") or self.avds[0])
            for avd in self.avds:
                sub.add_radiobutton(label=avd, value=avd, variable=self.var_avd,
                                    command=lambda a=avd: self.ligar_emulador(a))
            m.add_cascade(label="Ligar emulador", menu=sub)
        else:
            m.add_command(label="Ligar emulador", command=self.ligar_emulador)
        apps = self.novo_menu()
        self.var_app = tk.StringVar(value=self.cfg.get("app_ao_ligar", ""))
        apps.add_radiobutton(label="Nenhum", value="", variable=self.var_app, command=self.mudar_app_ao_ligar)
        lista = list(self.apps)
        if self.cfg.get("app_ao_ligar") and self.cfg["app_ao_ligar"] not in lista:
            lista.insert(0, self.cfg["app_ao_ligar"])  # escolhido antes, mesmo com o emulador desligado
        if TIKTOK_STUDIO in lista:  # o Studio é a prioridade: fica no topo
            lista.remove(TIKTOK_STUDIO)
            lista.insert(0, TIKTOK_STUDIO)
        for pacote in lista:
            apps.add_radiobutton(label=nome_app(pacote), value=pacote, variable=self.var_app,
                                 command=self.mudar_app_ao_ligar)
        if not self.apps:
            apps.add_command(label="(ligue o emulador para ver os apps)", state="disabled")
        m.add_cascade(label="Abrir ao ligar o emulador", menu=apps)
        if self.adb.waydroid and self.adb._pasta_akmgen():
            m.add_cascade(label="Ao ligar o Waydroid (Akmgen)", menu=self.menu_akmgen(m))
        elif not self.adb.waydroid:
            m.add_cascade(label="Ao ligar o emulador (Android Studio)", menu=self.menu_emulador(m))
        m.add_separator()
        esperas = self.novo_menu()
        self.var_espera = tk.IntVar(value=self.cfg["espera_passos_ms"])
        for ms, rotulo in ESPERAS:
            esperas.add_radiobutton(label=rotulo, value=ms, variable=self.var_espera,
                                    command=lambda ms=ms: self.mudar_espera(ms))
        m.add_cascade(label="Espera mínima entre passos (no modo Rápido)", menu=esperas)
        velocidades = self.novo_menu()
        self.var_velocidade = tk.StringVar(value=self.cfg.get("velocidade_replay", VELOCIDADE_PADRAO))
        for chave, rotulo, _, _ in VELOCIDADES:
            velocidades.add_radiobutton(label=rotulo, value=chave, variable=self.var_velocidade,
                                        command=lambda c=chave: self.mudar_velocidade(c))
        m.add_cascade(label="Velocidade do replay", menu=velocidades)
        m.add_separator()
        tecla = self.tecla_curtir()
        m.add_command(label=f"Curtir automático: a cada {self.intervalo_curtir()} s…",
                      command=self.editar_tempo_curtir)
        m.add_command(label=("Desligar" if self.auto_id else "Ligar") + " curtir automático"
                            + (f"   {tecla}" if tecla else ""), command=lambda: self.acionar_acao("curtir"))
        if self.acoplador:
            m.add_separator()
            self.var_acoplar = tk.BooleanVar(value=self.cfg.get("acoplar"))
            m.add_checkbutton(label="Acoplar ao emulador", variable=self.var_acoplar,
                              command=self.alternar_acoplar)
            self.var_lado = tk.StringVar(value=self.cfg["lado"])
            m.add_radiobutton(label="   do lado direito", value="direita", variable=self.var_lado,
                              command=self.mudar_lado)
            m.add_radiobutton(label="   do lado esquerdo", value="esquerda", variable=self.var_lado,
                              command=self.mudar_lado)
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    AKMGEN_OPCOES = (
        ("akmgen_aparelho", "📱 Aparelho novo: fingerprint, Android ID, DNS, limpa o TikTok (pede senha)"),
        ("akmgen_proxy", "🌐 Proxy rotativo do Akmgen (desligado: internet direta ou o proxy do painel)"),
        ("akmgen_bateria", "🔋 Bateria simulada"),
        ("akmgen_leve", "⚡ Sem animações e menos apps em segundo plano"),
    )

    def menu_akmgen(self, pai):
        """Liga/desliga cada script do Akmgen que roda quando o painel liga o Waydroid."""
        m = tk.Menu(pai, tearoff=0)
        self.vars_akmgen = {"akmgen_ao_ligar": tk.BooleanVar(m, self.cfg.get("akmgen_ao_ligar", True))}
        m.add_checkbutton(label="Rodar os scripts do Akmgen ao ligar", variable=self.vars_akmgen["akmgen_ao_ligar"],
                          command=lambda: self.mudar_akmgen("akmgen_ao_ligar"))
        m.add_separator()
        ligado = self.cfg.get("akmgen_ao_ligar", True)
        for chave, rotulo in self.AKMGEN_OPCOES:
            self.vars_akmgen[chave] = tk.BooleanVar(m, self.cfg.get(chave, True))
            m.add_checkbutton(label=rotulo, variable=self.vars_akmgen[chave], state="normal" if ligado else "disabled",
                              command=lambda c=chave: self.mudar_akmgen(c))
        m.add_separator()
        m.add_command(label="MAC novo: sempre que o container reinicia (pelo sistema)", state="disabled")
        return m

    # opções do emulador do Android Studio: (chave do textos.json, rótulo, [(valor, nome)])
    EMULADOR_OPCOES = (
        ("ram_emulador_mb", "Memória (RAM)", [(0, "A do aparelho"), (2048, "2 GB"), (3072, "3 GB"), (4096, "4 GB"),
                                              (6144, "6 GB")]),
        ("nucleos_emulador", "Núcleos do processador", [(0, "Os do aparelho"), (2, "2"), (4, "4"), (6, "6")]),
        ("gpu_emulador", "Vídeo (GPU)", [("", "O do aparelho"), ("swiftshader_indirect", "Software (mais estável)"),
                                         ("host", "Placa de vídeo do PC (mais rápido)"), ("auto", "Automático")]),
    )

    def menu_emulador(self, pai):
        """Emulador do Android Studio: o que o painel faz ao ligar, cada coisa ligando/desligando sozinha."""
        m = tk.Menu(pai, tearoff=0)
        self.vars_emulador = {"emulador_leve": tk.BooleanVar(m, self.cfg.get("emulador_leve", True))}
        m.add_checkbutton(label="⚡ Modo leve: sem animações, sem Bluetooth, apps pesados do Google desligados",
                          variable=self.vars_emulador["emulador_leve"], command=self.mudar_emulador_leve)
        m.add_separator()
        for chave, rotulo, opcoes in self.EMULADOR_OPCOES:
            sub = tk.Menu(m, tearoff=0)
            self.vars_emulador[chave] = tk.StringVar(m, str(self.cfg.get(chave) or "padrao"))
            for valor, nome in opcoes:  # "padrao" no lugar de ""/0: valor vazio o Tk troca pelo rótulo
                sub.add_radiobutton(label=nome, value=str(valor or "padrao"), variable=self.vars_emulador[chave],
                                    command=lambda c=chave, v=valor, n=nome, r=rotulo: self.mudar_emulador(c, v, f"{r}: {n}"))
            m.add_cascade(label=rotulo, menu=sub)
        dns = tk.Menu(m, tearoff=0)
        self.vars_emulador["dns_emulador"] = tk.StringVar(m, self.cfg.get("dns_emulador") or "padrao")
        for nome, valor in DNS_EMULADOR:
            dns.add_radiobutton(label=nome, value=valor or "padrao", variable=self.vars_emulador["dns_emulador"],
                                command=lambda v=valor, n=nome: self.mudar_emulador("dns_emulador", v, f"DNS: {n}"))
        m.add_cascade(label="DNS", menu=dns)
        if akmgen:  # pasta akmgen/: aparelho novo e bateria simulada
            m.add_separator()
            for chave, rotulo in self.EMU_AKMGEN:
                self.vars_emulador[chave] = tk.BooleanVar(m, self.cfg.get(chave, chave != "emu_aparelho_novo"))
                m.add_checkbutton(label=rotulo, variable=self.vars_emulador[chave],
                                  command=lambda c=chave: self.mudar_emu_akmgen(c))
            marcas = tk.Menu(m, tearoff=0)
            self.vars_emulador["emu_marca"] = tk.StringVar(m, self.cfg.get("emu_marca") or "padrao")
            for valor in ["padrao", "todas"] + list(akmgen.MARCAS):  # "padrao" no lugar de "" (o Tk troca vazio)
                nome = {"padrao": "Samsung ou Pixel", "todas": "Qualquer marca", "google": "Google (Pixel)"}.get(
                    valor, valor.capitalize())
                marcas.add_radiobutton(label=nome, value=valor, variable=self.vars_emulador["emu_marca"],
                                       command=lambda v=valor, n=nome: self.mudar_emulador(
                                           "emu_marca", "" if v == "padrao" else v, f"Marca do aparelho: {n}"))
            m.add_cascade(label="      Marca do aparelho sorteado", menu=marcas)
            fixo = self._modelo_fixo_ligado()
            m.add_command(label="📱 Trocar o aparelho agora (religa o emulador, uns 2-3 minutos)" if fixo
                          else "📱 Trocar o aparelho agora (sem desligar o emulador)",
                          command=self.trocar_aparelho_agora)
            m.add_command(label="📱 Aparelho novo de verdade: zera o emulador e reinstala o TikTok…",
                          command=self.aparelho_novo_de_verdade)
            if not self.avds:
                m.add_command(label=f"📲 Criar o celular do painel ({akmgen.NOME_AVD})…",
                              command=self.criar_celular)
        m.add_separator()
        m.add_command(label="🔒 Proxy com senha ou 🧦 SOCKS5: escolha na aba Proxies (vale na hora, sem religar)",
                      command=lambda: self.ir_para_aba("proxies"))
        m.add_command(label="♻ Reinstalar o emulador do zero (wipe data + cold boot)…", command=self.reinstalar_emulador)
        return m

    def mudar_emulador_leve(self):
        self.cfg["emulador_leve"] = bool(self.vars_emulador["emulador_leve"].get())
        self.salvar()
        self.status(f"Modo leve {'ligado' if self.cfg['emulador_leve'] else 'desligado'}. "
                    "Vale na próxima vez que ligar o emulador.", "ok")

    def mudar_emulador(self, chave, valor, texto):
        self.cfg[chave] = valor
        self.salvar()
        self.status(f"{texto}. Vale na próxima vez que ligar o emulador.", "ok")

    # Akmgen no emulador do Android Studio: (chave do textos.json, o que aparece no ⚙)
    EMU_AKMGEN = (
        ("emu_modelo_fixo", "📱 Celular com modelo de Samsung/Pixel (o mesmo sempre, também com Play Store)"),
        ("emu_aparelho_novo", "📱 Aparelho novo a cada vez que liga: modelo e número (liga a frio, uns 2-3 min)"),
        ("emu_bateria", "🔋 Bateria simulada (sem isso o celular fica sempre em 100%, na tomada)"),
        ("emu_acelerometro", "🎢 Acelerômetro com tremida de mão (±0,5 g; sem isso fica parado)"),
    )

    def mudar_emu_akmgen(self, chave):
        self.cfg[chave] = bool(self.vars_emulador[chave].get())
        self.salvar()
        nome = dict(self.EMU_AKMGEN)[chave].split(":")[0].split(" (")[0]
        if chave == "emu_bateria":  # a bateria liga e desliga na hora
            self.adb.agendar(self.adb.cuidar_bateria)
            self.status(f"{nome}: {'ligada' if self.cfg[chave] else 'desligada (voltou a bateria real)'}.", "ok")
        elif chave == "emu_acelerometro":  # a tremida também
            self.adb.agendar(self.adb.cuidar_acelerometro)
            self.status(f"{nome}: {'ligado' if self.cfg[chave] else 'desligado (fica só a gravidade)'}.", "ok")
        else:
            self.status(f"{nome}: {'ligado' if self.cfg[chave] else 'desligado'}. "
                        "Vale na próxima vez que ligar o emulador.", "ok")

    def _modelo_fixo_ligado(self):
        return bool(akmgen) and not self.adb.waydroid and self.cfg.get("emu_modelo_fixo", True)

    def trocar_aparelho_agora(self):
        """📱 Dá uma identidade nova ao celular. Com o modelo fixo, religa o emulador com outro Samsung/Pixel."""
        if not self._modelo_fixo_ligado():
            self.status("Trocando o aparelho do celular…")
            self.adb.agendar(self.adb.aparelho_novo)
            return
        if self.ligando_emulador:
            self.status("O emulador já está ligando. Espere terminar.", "erro")
            return
        if self.pg and self.pg.gravacao:
            self.status("Termine ou cancele a gravação antes.", "erro")
            return
        self.ligando_emulador = True
        self.atualizar_botao_ligar()
        self.status("📱 Escolhendo outro aparelho… o emulador vai religar (uns 2-3 minutos).")
        self.adb.agendar(self.adb.trocar_modelo)

    def criar_celular(self):
        """📲 Cria o celular virtual do painel (demora: baixa o Android do Google)."""
        self.status(f"Criando o celular virtual \"{akmgen.NOME_AVD}\"… "
                    "demora bastante na primeira vez (baixa do Google). Deixe o painel aberto.")
        threading.Thread(target=self._criar_celular, daemon=True).start()

    def aparelho_novo_de_verdade(self):
        """📱 Zera o emulador (Android ID novo em cada app) e reinstala o TikTok e o TikTok Studio."""
        if self.ligando_emulador:
            self.status("O emulador já está ligando. Espere terminar.", "erro")
            return
        if self.resetando:
            self.status("Espere terminar a limpeza/instalação que está rodando.", "erro")
            return
        if self.pg and self.pg.gravacao:
            self.status("Termine ou cancele a gravação antes.", "erro")
            return
        faltando = [nome_app(p) for p in APPS_RESET if not achar_instalador(p)]
        if faltando:  # antes de apagar: sem eles, o celular ficaria sem TikTok
            self.status("Falta o instalador de " + " e ".join(faltando) + " na pasta apps. "
                        "Ponha lá antes (♻ → Abrir a pasta dos instaladores).", "erro")
            return
        if not messagebox.askyesno(
                "Aparelho novo de verdade",
                "Trocar por um celular novo de verdade?\n\n"
                "• Apaga o celular virtual inteiro: contas logadas, fotos e apps\n"
                "  (as contas guardadas aqui no painel continuam)\n"
                "• Liga do zero: o TikTok passa a ver outro aparelho (outro Android ID)\n"
                "• Instala de novo o TikTok e o TikTok Studio sozinho\n\n"
                "Leva uns 5 a 10 minutos. Não mexa no emulador. Não dá para desfazer.",
                icon="warning", parent=self.root):
            return
        if self.auto_id:
            self.parar_curtir_auto()
        self.ligando_emulador = True
        self.resetando = True
        self.atualizar_botao_ligar()
        self.status("📱 Aparelho novo de verdade: zerando o emulador…")
        avd = self.cfg.get("avd") or (self.avds[0] if self.avds else "")
        self.adb.agendar(self.adb.aparelho_novo_de_verdade, avd or None)

    def _criar_celular(self):
        try:
            self.adb.criar_celular()
        except AdbErro as e:
            self.ui.put(("status", str(e), True))
        except Exception as e:
            registrar("ERRO ao criar o celular virtual", sys.exc_info())
            self.ui.put(("status", f"Erro inesperado: {e} (detalhes em erros.log)", True))

    def mudar_akmgen(self, chave):
        self.cfg[chave] = bool(self.vars_akmgen[chave].get())
        self.salvar()
        nome = dict(self.AKMGEN_OPCOES).get(chave, "Scripts do Akmgen").split(":")[0].split(" (")[0]
        self.status(f"{nome}: {'ligado' if self.cfg[chave] else 'desligado'}. Vale na próxima vez que ligar o Waydroid.",
                    "ok")

    # --- edição dos textos

    def menu_texto(self, evento, i):
        item = self.textos[i]
        m = self.novo_menu()
        m.add_command(label="Editar", command=lambda: self.editar(i))
        m.add_command(label="Mudar tecla de atalho", command=lambda: self.editar(i, capturar=True))
        self.var_enter = tk.BooleanVar(value=item.get("enter", False))
        m.add_checkbutton(label="Apertar Enter depois", variable=self.var_enter,
                          command=lambda: self.alternar_enter(i))
        m.add_separator()
        if i > 0:
            m.add_command(label="Mover para cima", command=lambda: self.mover(i, -1))
        if i < len(self.textos) - 1:
            m.add_command(label="Mover para baixo", command=lambda: self.mover(i, 1))
        m.add_separator()
        m.add_command(label="Apagar", command=lambda: self.apagar(i))
        m.tk_popup(evento.x_root, evento.y_root)

    def alternar_enter(self, i):
        self.textos[i]["enter"] = not self.textos[i].get("enter", False)
        self.salvar()
        self.construir()

    def mover(self, i, d):
        j = i + d
        self.textos[i], self.textos[j] = self.textos[j], self.textos[i]
        self.aplicar()  # a tecla vai junto com a mensagem

    def apagar(self, i):
        resumo = self.textos[i]["texto"][:60]
        if messagebox.askyesno("Apagar", f"Apagar este texto?\n\n{resumo}", parent=self.root):
            del self.textos[i]
            self.aplicar()

    def editar(self, i=None, capturar=False):
        if i is not None:
            item = self.textos[i]
        else:
            item = {"texto": "", "enter": False, "atalho": self.tecla_livre()}
        t = self.t
        d = tk.Toplevel(self.root, bg=t["bg"], padx=18, pady=16)
        d.title("Nova mensagem" if i is None else "Editar mensagem")
        d.attributes("-topmost", True)
        d.transient(self.root)
        d.geometry(f"+{self.root.winfo_rootx() + 10}+{self.root.winfo_rooty() + 40}")  # em cima do painel

        tk.Label(d, text="Nova mensagem" if i is None else "Editar mensagem", font=self.fonte(2, "bold"),
                 bg=t["bg"], fg=t["text"], anchor="w").pack(fill="x")
        tk.Label(d, text="Use {saudacao} para Bom dia / Boa tarde / Boa noite.", font=self.fonte(-4),
                 bg=t["bg"], fg=t["muted"], anchor="w", justify="left", wraplength=340).pack(fill="x", pady=(2, 10))

        moldura = tk.Frame(d, bg=t["border"])
        moldura.pack(fill="both", expand=True)
        txt = tk.Text(moldura, font=self.fonte(), width=28, height=5, wrap="word", bg=t["input"],
                      fg=t["text"], insertbackground=t["text"], relief="flat", bd=0, padx=10, pady=8,
                      highlightthickness=0)
        txt.insert("1.0", item["texto"])
        txt.pack(fill="both", expand=True, padx=1, pady=1)
        txt.bind("<FocusIn>", lambda e: moldura.configure(bg=t["accent"]))
        txt.bind("<FocusOut>", lambda e: moldura.configure(bg=t["border"]))

        enter_var = tk.BooleanVar(value=item.get("enter", False))
        tk.Checkbutton(d, text="Apertar Enter depois de enviar", variable=enter_var,
                       font=self.fonte(-2), bg=t["bg"], fg=t["text"], selectcolor=t["input"],
                       activebackground=t["bg"], activeforeground=t["text"], bd=0,
                       highlightthickness=0).pack(anchor="w", pady=(10, 6))

        # --- tecla de atalho
        atalho = [item.get("atalho")]
        capturando = [False]
        linha_tecla = tk.Frame(d, bg=t["bg"])
        linha_tecla.pack(fill="x")
        tk.Label(linha_tecla, text="Tecla de atalho", font=self.fonte(-2), bg=t["bg"],
                 fg=t["text"]).pack(side="left")
        btn_tecla = self.botao(linha_tecla, "", lambda: iniciar_captura(), "neutro",
                               fonte=self.fonte(-2, "bold"), padx=12, pady=4)
        btn_tecla.pack(side="left", padx=(10, 4))
        self.botao(linha_tecla, "Nenhuma", lambda: limpar_tecla(), "icone",
                   fonte=self.fonte(-4), padx=6, pady=4).pack(side="left")
        aviso = tk.Label(d, text="", font=self.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w",
                         justify="left", wraplength=340)
        aviso.pack(fill="x", pady=(4, 12))

        def mostrar_tecla():
            btn_tecla.label.configure(text=atalho[0]["nome"] if atalho[0] else "Clique para escolher")

        def iniciar_captura():
            capturando[0] = True
            self.parar_atalhos()  # senão apertar F1 aqui enviaria a mensagem do F1
            btn_tecla.label.configure(text="Aperte a tecla…")
            aviso.configure(text="Aperte a tecla ou combinação (ex.: F5, Num 1, Ctrl+1). Esc cancela.",
                            fg=t["muted"])
            d.focus_force()

        def terminar_captura():
            capturando[0] = False
            self.registrar_atalhos()
            mostrar_tecla()

        def limpar_tecla():
            atalho[0] = None
            aviso.configure(text="Esta mensagem vai ficar sem tecla (só clique).", fg=t["muted"])
            if capturando[0]:
                terminar_captura()
            mostrar_tecla()

        def dono_da_tecla(nome):
            return self.dono_atalho(nome, exceto=("msg", i) if i is not None else None)

        def tecla_apertada(e):
            if not capturando[0]:
                return None
            if e.keysym == "Escape":
                aviso.configure(text="")
                terminar_captura()
                return "break"
            novo, erro = atalho_do_evento(e)
            if erro:
                aviso.configure(text=erro, fg=t["erro"])
            elif novo:
                atalho[0] = novo
                dono = dono_da_tecla(novo["nome"])
                aviso.configure(fg=t["muted"], text=(
                    f"{novo['nome']} estava {self.descrever_dono(dono)}. Ao salvar, ela fica sem tecla."
                    if dono is not None else f"Tecla escolhida: {novo['nome']}."))
                terminar_captura()
            return "break"

        mostrar_tecla()
        d.bind("<KeyPress>", tecla_apertada)
        def ao_fechar(e):
            if e.widget is d and capturando[0]:  # fechou no meio da escolha: religa os atalhos
                capturando[0] = False
                self.registrar_atalhos()
        d.bind("<Destroy>", ao_fechar)

        def salvar(e=None):
            if capturando[0] and e is not None:  # Ctrl+Enter durante a captura vira a tecla
                return tecla_apertada(e)
            novo = txt.get("1.0", "end-1c").strip()
            if not novo:
                messagebox.showwarning("Mensagem vazia", "Escreva alguma coisa.", parent=d)
                return "break"
            if atalho[0]:
                dono = dono_da_tecla(atalho[0]["nome"])
                if dono is not None:
                    self.tirar_atalho(dono)
            registro = {"texto": novo, "enter": enter_var.get(), "atalho": atalho[0]}
            if i is None:
                self.textos.append(registro)
            else:
                self.textos[i] = registro
            d.destroy()
            self.aplicar()
            return "break"

        def esc(e):
            if capturando[0]:
                return tecla_apertada(e)
            d.destroy()
            return "break"

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x")
        self.botao(linha, "Cancelar", d.destroy, "neutro", pady=8).pack(
            side="left", fill="x", expand=True, padx=(0, 6))
        self.botao(linha, "Salvar", salvar, "primario", fonte=self.fonte(0, "bold"), pady=8).pack(
            side="left", fill="x", expand=True)
        d.bind("<Control-Return>", salvar)
        d.bind("<Escape>", esc)
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        txt.focus_set()
        if capturar:
            d.after(150, iniciar_captura)

    # --- componentes

    def botao(self, pai, texto, comando, estilo="neutro", fonte=None, **extra):
        """Botão plano com borda fina e efeito ao passar o mouse."""
        t = self.t
        bg, fg, hv, borda = {
            "neutro": (t["surface"], t["text"], t["hover"], t["border"]),
            "primario": (t["accent"], t["on_accent"], t["accent_hover"], t["accent"]),
            "icone": (t["bg"], t["muted"], t["hover"], t["bg"]),
        }[estilo]
        # Uma janela só (a borda é o highlight do próprio Label): no Linux cada janela do X custa ~6 ms
        lbl = tk.Label(pai, text=texto, bg=bg, fg=fg, font=fonte or self.fonte(-1), cursor="hand2",
                       padx=extra.pop("padx", 12), pady=extra.pop("pady", 6), highlightthickness=1,
                       highlightbackground=borda, highlightcolor=borda, **extra)
        caixa = lbl
        lbl.cor_normal = bg
        lbl.bind("<Enter>", lambda e: lbl.configure(bg=hv))
        lbl.bind("<Leave>", lambda e: lbl.configure(bg=lbl.cor_normal))
        lbl.bind("<Button-1>", lambda e: comando())
        caixa.label = lbl
        return caixa

    def cartao(self, pai, i, item):
        t = self.t
        borda = tk.Frame(pai, bg=t["border"])
        borda.pack(fill="x", pady=(0, 8))
        corpo = tk.Frame(borda, bg=t["surface"], padx=12, pady=12, cursor="hand2")
        corpo.pack(fill="both", padx=1, pady=1)
        superficie = [corpo]

        if item.get("atalho"):
            tk.Label(corpo, text=item["atalho"]["nome"], font=self.fonte(-4, "bold"), bg=t["badge_bg"],
                     fg=t["badge_fg"], padx=6, pady=2, cursor="hand2").pack(side="left", anchor="n",
                                                                            padx=(0, 12), pady=(2, 0))
        if item.get("enter"):
            enter = tk.Label(corpo, text="⏎", font=self.fonte(-2), bg=t["surface"], fg=t["muted"],
                             cursor="hand2")
            enter.pack(side="right", anchor="n", padx=(8, 0))
            superficie.append(enter)
        texto = tk.Label(corpo, text=expandir(item["texto"]), font=self.fonte(), bg=t["surface"],
                         fg=t["text"], justify="left", anchor="w", wraplength=240, cursor="hand2")
        texto.pack(side="left", fill="x", expand=True)
        superficie.append(texto)

        todos = list(corpo.winfo_children()) + [corpo]

        def pintar(cor):
            for w in superficie:
                w.configure(bg=cor)

        def sair(e):
            if self.root.winfo_containing(e.x_root, e.y_root) not in todos:
                pintar(t["surface"])

        for w in todos:
            w.bind("<Enter>", lambda e: pintar(t["hover"]))
            w.bind("<Leave>", sair)
            w.bind("<Button-1>", lambda e, i=i: self.enviar(i))
            w.bind("<Button-3>", lambda e, i=i: self.menu_texto(e, i))
            w.bind("<Button-2>", lambda e, i=i: self.menu_texto(e, i))  # macOS
        self.cartoes.append((pintar, texto))

    def piscar(self, i):
        if i < len(self.cartoes):
            pintar = self.cartoes[i][0]
            pintar(self.t["flash"])
            self.root.after(350, lambda: pintar(self.t["surface"]))

    # --- montagem da interface

    def montar_janela(self):
        """Janela única: topo (selos, ⚙ e abas), a área da aba aberta e um rodapé de recados embaixo."""
        if getattr(self, "area_msg", None) and self.area_msg.winfo_exists():
            return
        self.topo = tk.Frame(self.root)
        self.topo.pack(side="top", fill="x")
        self.rodape = tk.Frame(self.root)
        self.rodape.pack(side="bottom", fill="x")
        # Mensagens e a área das outras abas ficam empilhadas aqui; a da frente é a que aparece. Trazer para a
        # frente é instantâneo; esconder e mostrar de novo (pack) refazia todas as janelas do X.
        self.meio = tk.Frame(self.root)
        self.meio.pack(fill="both", expand=True)
        self.area_msg = tk.Frame(self.root)  # a aba Mensagens

    def construir_rodape(self):
        t = self.t
        for c in self.rodape.winfo_children():
            c.destroy()
        self.rodape.configure(bg=t["bg"])
        tk.Frame(self.rodape, bg=t["border"], height=1).pack(fill="x")
        barra = tk.Frame(self.rodape, bg=t["bg"])
        barra.pack(fill="x", padx=14, pady=(6, 10))
        self.lbl_ponto = tk.Label(barra, text="●", font=self.fonte(-6), bg=t["bg"])
        self.lbl_ponto.pack(side="left", anchor="n", pady=(1, 0))
        self.lbl_status = tk.Label(barra, font=self.fonte(-5), bg=t["bg"], anchor="w", justify="left",
                                   wraplength=320)
        self.lbl_status.pack(side="left", fill="x", expand=True, padx=(6, 0))
        barra.bind("<Configure>", lambda e: self.lbl_status.configure(wraplength=max(100, e.width - 30)))

    def construir_topo(self):
        """Selos (emulador, curtir), ⋯ e ⚙ numa linha; embaixo as abas, em duas linhas de três."""
        topo = getattr(self, "topo", None)
        if not topo or not topo.winfo_exists():
            return
        t = self.t
        aba = self.cfg.get("aba_direita") or "mensagens"
        forma = (aba == "mensagens", id(t), self.cfg["fonte"])  # o que muda o desenho do topo, fora as cores das abas
        if getattr(self, "_topo_forma", None) == forma and all(l.winfo_exists() for l in self._topo_abas.values()):
            return self._pintar_abas(aba)
        for c in topo.winfo_children():
            c.destroy()
        self._topo_forma, self._topo_abas = forma, {}
        topo.configure(bg=t["bg"])
        cab = tk.Frame(topo, bg=t["bg"])
        cab.pack(fill="x", padx=14, pady=(10, 0))
        engrenagem = self.botao(cab, "⚙", lambda: self.menu_opcoes(engrenagem), "icone",
                                fonte=self.fonte(2), padx=6, pady=0)
        engrenagem.pack(side="right")
        if aba != "mensagens":  # menu da aba aberta (importar, pasta, desconectar…)
            mais = self.botao(cab, "⋯", lambda: self.pg and self.pg.menu_da_aba(mais), "icone",
                              fonte=self.fonte(2), padx=6, pady=0)
            mais.pack(side="right")
        self.pilula = None
        if WINDOWS or X11:
            self.pilula = self.botao(cab, "", self.alternar_acoplar, "neutro", fonte=self.fonte(-5),
                                     padx=8, pady=2)
            self.pilula.pack(side="left", padx=(0, 6), pady=4)
            if getattr(self, "estado_pilula", None):
                self.atualizar_pilula(self.estado_pilula)
        # Botão do curtir automático: clique liga/desliga, botão direito muda o tempo
        self.btn_curtir = self.botao(cab, "", lambda: self.acionar_acao("curtir"), "neutro",
                                     fonte=self.fonte(-5), padx=8, pady=2)
        self.btn_curtir.pack(side="left", pady=4)
        self.btn_curtir.label.bind("<Button-3>", lambda e: self.editar_tempo_curtir())
        self.atualizar_botao_curtir()

        abas = tk.Frame(topo, bg=t["border"], padx=1, pady=1)
        abas.pack(fill="x", padx=14, pady=(8, 0))
        abas.columnconfigure(tuple(range(6)), weight=1, uniform="aba")
        ultima = (len(ABAS) - 1) // 3 * 3  # a última linha começa aqui; as abas dela dividem a largura
        for n, (chave, nome) in enumerate(ABAS):
            lbl = tk.Label(abas, text=nome, padx=3, pady=6, cursor="hand2")
            larg = 6 // (len(ABAS) - ultima) if n >= ultima else 2
            lbl.grid(row=n // 3, column=(n % 3) * larg, columnspan=larg, sticky="nsew",
                     padx=(0 if n % 3 == 0 else 1, 0), pady=(0 if n < 3 else 1, 0))
            lbl.bind("<Button-1>", lambda e, c=chave: self.ir_para_aba(c))
            lbl.bind("<Enter>", lambda e, l=lbl: l.ligada or l.configure(bg=t["hover"]))
            lbl.bind("<Leave>", lambda e, l=lbl: l.ligada or l.configure(bg=t["surface"]))
            self._topo_abas[chave] = lbl
        self._pintar_abas(aba)

    def _pintar_abas(self, aba):
        t, no_cadastro = self.t, aba in dict(CADASTRO)
        for chave, lbl in self._topo_abas.items():
            on = lbl.ligada = chave == aba or (chave == "cadastro" and no_cadastro)
            lbl.configure(font=self.fonte(-3, "bold" if on else "normal"), bg=t["accent"] if on else t["surface"],
                          fg=t["on_accent"] if on else t["text"])

    def ir_para_aba(self, chave):
        if chave == "cadastro":
            chave = self.cfg.get("aba_cadastro") or "senhas"
        if self.pg:
            self.pg.mudar_aba(chave)

    def mostrar_area(self, pg=None):
        """Mostra a área da aba aberta: Mensagens (deste painel) ou a das outras abas."""
        pg = pg or self.pg
        msg = (self.cfg.get("aba_direita") or "mensagens") == "mensagens"
        areas = [self.area_msg] + ([pg.area] if pg else [])
        for a in areas:
            if not a.winfo_manager():
                a.place(in_=self.meio, x=0, y=0, relwidth=1, relheight=1)
        (self.area_msg if msg or not pg else pg.area).lift()

    def construir(self):
        self.montar_janela()
        for w in self.area_msg.winfo_children():
            if not isinstance(w, (tk.Toplevel, tk.Menu)):
                w.destroy()
        self.cartoes = []
        t = self.t
        self.root.configure(bg=t["bg"])
        self.meio.configure(bg=t["bg"])
        self.area_msg.configure(bg=t["bg"])
        self.construir_rodape()
        self.construir_topo()
        raiz = self.area_msg  # tudo da aba Mensagens entra aqui
        modo = "colando" if self.cfg["modo"] == "colar" else "digitando (ADBKeyBoard)"
        if self.passos_ativos():
            modo = modo.replace(" (ADBKeyBoard)", "") + " · " + self.cfg["gravacao_ativa"][1]
        tk.Label(raiz, text=f"Clique ou aperte a tecla · {modo}",
                 font=self.fonte(-5), bg=t["bg"], fg=t["muted"], anchor="w").pack(fill="x", padx=14,
                                                                                 pady=(2, 10))
        if self.pg:  # gravando ou rodando uma gravação: a faixa com Concluir/Parar aparece aqui também
            self.pg.faixa_rotina(raiz)
        # Botão grande para ligar o emulador (só aparece sem emulador aberto; ver atualizar_botao_ligar)
        self.btn_ligar = self.botao(raiz, "", self.ligar_emulador, "primario",
                                    fonte=self.fonte(0, "bold"), pady=10)
        self.btn_ligar.visivel = False

        # Ações embaixo (empacotadas antes da lista para nunca sumirem; o recado fica no rodapé da janela)

        acoes = tk.Frame(raiz, bg=t["bg"])
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        acoes.columnconfigure((0, 1, 2), weight=1, uniform="a")
        self.botao(acoes, "Colar", self.botao_colar, pady=8).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        self.botao(acoes, "Enter ⏎", self.botao_enter, pady=8).grid(row=0, column=1, sticky="ew", padx=(0, 6))
        self.botao(acoes, "+ Nova", lambda: self.editar(None), "primario",
                   fonte=self.fonte(-1, "bold"), pady=8).grid(row=0, column=2, sticky="ew")
        # Limpar/reinstalar o TikTok (o proxy fica só na aba Proxies)
        self.btn_proxy = None
        reset = self.botao(raiz, "♻ TikTok ▾", lambda: self.menu_resetar(reset), fonte=self.fonte(-3), pady=6)
        reset.pack(side="bottom", fill="x", padx=14, pady=(8, 0))

        # Cronômetro do curtir automático (aparece só ligado; ver mostrar_barra_auto)
        self.barra_auto = tk.Frame(raiz, bg=t["border"])
        dentro = tk.Frame(self.barra_auto, bg=t["flash"])
        dentro.pack(fill="both", expand=True, padx=1, pady=1)
        self.lbl_auto = tk.Label(dentro, font=self.fonte(-3, "bold"), bg=t["flash"], fg=t["text"], anchor="w",
                                 cursor="hand2", padx=8, pady=6)
        self.lbl_auto.pack(side="left", fill="x", expand=True)
        self.lbl_auto.bind("<Button-1>", lambda e: self.editar_tempo_curtir())
        self.botao(dentro, "Parar", self.parar_curtir_auto, fonte=self.fonte(-4), padx=8, pady=2).pack(
            side="right", padx=6, pady=4)
        self.botao(dentro, "Tempo", self.editar_tempo_curtir, fonte=self.fonte(-4), padx=8, pady=2).pack(
            side="right", pady=4)
        self.sep_rodape = tk.Frame(raiz, bg=t["border"], height=1)
        self.sep_rodape.pack(side="bottom", fill="x")
        self.mostrar_barra_auto()

        # Lista rolável de cartões
        def largura(w):
            sobra = int(self.cfg["fonte"] * 4.5) + 50
            for _, lbl in self.cartoes:
                lbl.configure(wraplength=max(80, w - sobra))
            self.lbl_status.configure(wraplength=max(100, w - 30))
            if self.lbl_dica:
                self.lbl_dica.configure(wraplength=max(100, w - 20))

        self.lbl_dica = None
        lista = self.lista_rolavel(raiz, largura)
        self.area_lista = lista.master.master  # moldura da lista: o botão Ligar entra antes dela
        self.atualizar_botao_ligar()

        if not self.textos:
            tk.Label(lista, text="Nenhuma mensagem ainda", font=self.fonte(0, "bold"), bg=t["bg"],
                     fg=t["text"]).pack(pady=(40, 4))
            tk.Label(lista, text="Clique em + Nova para criar a primeira.", font=self.fonte(-3),
                     bg=t["bg"], fg=t["muted"]).pack()
        for i, item in enumerate(self.textos):
            self.cartao(lista, i, item)
        if self.textos:
            self.lbl_dica = tk.Label(lista, text="Botão direito numa mensagem: editar, mudar a tecla, mover ou apagar.",
                                     font=self.fonte(-6), bg=t["bg"], fg=t["muted"], justify="left",
                                     anchor="w", wraplength=300)
            self.lbl_dica.pack(fill="x", pady=(2, 8))

        self.status(self.status_txt, self.status_tipo)
        self.mostrar_area()
        if self.pg:
            self.pg.construir()

    # --- saída

    def fechar(self):
        registrar("painel fechado normalmente")
        self.desconectar_email()
        if self.pg:
            self.pg.fechar()
        self.adb.parar_bateria(devolver_real=False)
        self.adb.parar_acelerometro()  # o emulador continua ligado: fica só a gravidade, sem tremida
        self.adb.parar.set()
        self.cfg["geometria"] = self.root.geometry()
        self.salvar()
        self.parar_atalhos()
        if self.cfg["modo"] == "digitar" and self.cfg.get("ime_anterior"):
            try:  # devolve o teclado normal ao emulador
                self.adb.restaurar_teclado(timeout=5)
            except Exception:
                pass
        self.root.destroy()


# ---------------------------------------------------------------- janela de gravações

ABAS = (("mensagens", "Mensagens"), ("gravacoes", "Gravações"), ("emails", "E-mails"),
        ("contas", "Contas"), ("cadastro", "Cadastro"), ("empresa", "Empresa"), ("status", "📱 Status"),
        ("proxies", "🌐 Proxies"), ("caixinhas", "✉️ Caixinhas"))
# A aba Cadastro junta três: o que fica salvo em aba_direita continua sendo uma delas
CADASTRO = (("senhas", "🔐 Senhas"), ("bio", "✍ Bio"), ("fotos", "📷 Fotos"))
DICAS_ABA = {
    "mensagens": "Toque na caixa de texto do emulador e clique numa mensagem.",
    "status": "Dados do emulador agora: clique num valor para copiar.",
    "proxies": "Clique num proxy para usar. Próximo e Aleatório testam antes de trocar.",
    "gravacoes": "Clique numa gravação para usá-la antes das mensagens. ▶ faz o replay.",
    "emails": "Colar e-mail, Colar código ou clique num e-mail para colar no emulador.",
    "senhas": "Gerar nova cria uma senha. Clique numa senha para colar no emulador.",
    "contas": "Guarde o e-mail e a senha de cada conta criada. Os botões colam no emulador.",
    "bio": "Clique numa frase para colar no emulador. Sortear escolhe uma para você.",
    "fotos": "Clique numa foto para mandá-la à galeria do emulador.",
    "empresa": "Ponha a imagem do comprovante de CNPJ: o painel lê os dados e cada um ganha um botão Colar.",
    "caixinhas": "Cada lote junta contas para mandar ao cliente pela nuvem.",
}


class Pagina(tk.Frame):
    """Uma aba montada. Fica empilhada com as outras na AreaAbas; a da frente é a que aparece.
    after() vai para a janela principal: um after preso a um widget morre com ele, e a página pode ser
    trocada por outra no meio de uma rotina que está esperando."""

    def after(self, ms, func=None, *args):
        return self._root().after(ms, func, *args)

    def after_idle(self, func, *args):
        return self._root().after_idle(func, *args)


# Abas que recebem dados por fora (API de e-mails, adb, testes de proxy) sem passar por construir():
# sempre montadas de novo ao abrir.
ABAS_AO_VIVO = {"emails", "status", "proxies"}
PAGINA_VALE_S = 120


class AreaAbas(tk.Frame):
    """Lugar das abas (Gravações, E-mails, Contas…) dentro da janela única. Antes era uma janela à parte:
    o que era só de janela (título, tamanho, por cima) agora vale para a janela principal ou não faz nada."""

    def title(self, *a):
        pass

    def attributes(self, *a):
        pass

    def minsize(self, *a):
        pass

    def protocol(self, *a):
        pass

    def geometry(self, *a):
        return None if a else self.winfo_toplevel().geometry()

    def wm_frame(self):
        return self.winfo_toplevel().wm_frame()


class PainelGravacoes:
    """Janela do outro lado do emulador: gravações de passos organizadas em pastas.

    Cada gravação é um arquivo gravacoes/<pasta>/<nome>.json. A gravação "em uso" roda antes de
    cada mensagem do painel principal.
    """

    def __init__(self, painel):
        self.p = painel
        # as abas, dentro da janela única. self.win é esta área; só enquanto uma aba é montada aponta para a
        # página nova (é onde os construir_* põem os widgets).
        self.area = self.win = AreaAbas(painel.root, bg=painel.t["bg"])
        self._paginas = {}   # aba -> Pagina já montada
        self._geracao = 0    # sobe a cada mudança: página de geração antiga não é reaproveitada
        self.win.title("Gravações e e-mails")
        self.win.attributes("-topmost", True)
        self.win.minsize(240, 320)
        geo = painel.cfg.get("geometria_gravacoes")
        if not geo:  # primeira vez: ao lado do painel de mensagens, sem ficar por cima
            r = painel.root
            r.update_idletasks()
            x = r.winfo_x() - 306
            if x < 0:
                x = r.winfo_x() + r.winfo_width() + 16
            geo = f"300x{max(320, r.winfo_height())}+{x}+{r.winfo_y()}"
        m = re.match(r"(\d+)x(.*)", geo)
        if m and int(m.group(1)) < 280:  # larguras apertadas demais de versões anteriores
            geo = "300x" + m.group(2)
        try:
            self.win.geometry(geo)
        except tk.TclError:
            self.win.geometry("300x600")
        self.win.protocol("WM_DELETE_WINDOW", painel.esconder_gravacoes)
        self.gravacao = None   # threading.Event (com os passos) enquanto grava
        self.repetindo = None  # [pasta, nome] em replay
        ativa = painel.cfg.get("gravacao_ativa")
        self.pasta_sel = ativa[0] if ativa else PASTA_PADRAO  # onde entram as gravações novas
        self.status_txt = ""          # o rodapé fica vazio até ter algo novo para dizer
        self.dicas_abertas = set()    # abas com "ⓘ Dicas desta aba" aberto
        self.status_tipo = "info"
        self.descricoes = []
        self.contas_abertas = set()   # contas de e-mail com as mensagens à mostra
        self.mostrar_ocultos = False  # aba E-mails: mostra as contas escondidas
        self.senhas_visiveis = set()  # aba Contas: índices com a senha à mostra
        self.rotina_exec = None       # gravação com botões do painel rodando: {"nome", "partes", "i", "conta", "espera"}
        self.conta_gravando = ""
        self.fila = None              # a mesma gravação em várias contas, uma por vez: {"pasta", "nome", "contas", "i", ...}
        for r in painel.cfg.pop("rotinas", None) or []:  # rotinas da versão anterior viram gravações
            try:
                nome = nome_seguro(r.get("nome")) or "Rotina"
                if not os.path.exists(arquivo_gravacao("Rotinas", nome)):
                    escrever_passos(arquivo_gravacao("Rotinas", nome),
                                    [x for x in r.get("passos") or [] if passo_valido(x)])
            except (OSError, TypeError, AttributeError):
                pass
        self.miniaturas = {}          # aba Fotos: caminho -> (data do arquivo, PhotoImage)
        self.gerando_fotos = False
        self.construido_em = 0.0
        self.construir()

    @property
    def cfg(self):
        return self.p.cfg

    @property
    def assist(self):
        return self.p.assist

    @assist.setter
    def assist(self, valor):
        self.p.assist = valor

    def mudou(self):
        """Depois de criar, mover, renomear ou apagar gravações: registra as teclas e redesenha tudo."""
        self.p.registrar_atalhos()
        self.p.construir()

    def status(self, texto, tipo="info"):
        """Recado no rodapé da janela (o mesmo das mensagens). Repetir o último recado não apaga um mais novo."""
        novo = (texto, tipo) != (self.status_txt, self.status_tipo)
        self.status_txt, self.status_tipo = texto, tipo
        if novo and texto:
            self.p.status(texto, tipo)

    @property
    def lbl_status(self):
        return self.p.lbl_status

    @property
    def lbl_ponto(self):
        return self.p.lbl_ponto

    def fechar(self):
        self.parar_gravacao()
        if self.repetindo:
            self.p.adb.parar.set()
        try:
            self.cfg["geometria_gravacoes"] = self.win.geometry()
            self.win.destroy()
        except tk.TclError:
            pass

    def mensagem(self, msg):
        """Mensagens das threads do adb sobre gravação e replay."""
        tipo = msg[0]
        if tipo == "grav_pronto" and self.gravacao:
            self.gravacao.pronto = True
            self.construir()
            self.mostrar_gravacao()
        elif tipo == "grav_toque":
            passo = {"x": msg[1], "y": msg[2]}
            if len(msg) > 4 and msg[4]:
                passo["app"] = msg[4]
            self.gravou(passo, msg[3])
        elif tipo == "grav_tecla":
            self.gravou({"tecla": msg[1]}, msg[2])
        elif tipo == "grav_erro":
            g = self.gravacao
            if g and any("x" in x or "tecla" in x or "acao" in x for x in g.passos):
                self.status(msg[1], "erro")
                self.concluir()  # não perde o que já foi gravado: pede o nome para salvar
                return
            self.parar_gravacao()
            self.construir()
            self.status(msg[1], "erro")
        elif tipo == "replay_fim" and self.rotina_exec and self.rotina_exec.get("espera") == "toques":
            self.rotina_evento("toques", not msg[1], "replay interrompido")
        elif tipo == "replay_fim":
            nome = self.repetindo[1] if self.repetindo else ""
            self.repetindo = None
            self.construir()
            if msg[1]:
                self.status("Replay interrompido.")
            elif self.p.status_tipo != "erro":
                self.status(f"Replay de {nome} terminado.", "ok")

    # --- usar, repetir

    def usar(self, pasta, nome):
        if self.cfg.get("gravacao_ativa") == [pasta, nome]:
            self.cfg["gravacao_ativa"] = None
            msg = f"{nome} não está mais em uso: as mensagens vão direto para a caixa em foco."
        else:
            self.cfg["gravacao_ativa"] = [pasta, nome]
            msg = f"Em uso: {nome}. Ela roda antes de cada mensagem."
        self.pasta_sel = pasta
        self.p.salvar()
        self.mudou()  # o subtítulo das mensagens mostra a gravação em uso
        self.status(msg, "ok")

    def ler(self, pasta, nome):
        try:
            return ler_passos(arquivo_gravacao(pasta, nome))
        except (OSError, ValueError) as e:
            self.status(f"Não consegui ler {nome}: {e}", "erro")
            return None

    def repetir(self, pasta, nome):
        if self.repetindo:
            self.p.adb.parar.set()
            self.status("Parando…")
            return
        if self.gravacao:
            self.status("Termine a gravação antes do replay.", "erro")
            return
        if self.rotina_exec:
            return self.parar_rotina()
        passos = self.ler(pasta, nome)
        if not passos:
            return
        if any("acao" in p for p in passos):
            return self.escolher_conta_para(pasta, nome, passos)
        self.repetindo = [pasta, nome]
        self.construir()
        self.status(f"Replay de {nome}: {descrever_passos(passos)} (sem enviar texto)…")
        self.p.adb.agendar(self.p.adb.repetir_passos, passos)

    def abrir_editor(self, pasta=None, nome=None):
        """Editor de blocos: monta a gravação ligando blocos (toques, botões do painel, outras gravações)."""
        if self.gravacao:
            return self.status("Conclua ou cancele a gravação antes de abrir o editor.", "erro")
        eb.EditorBlocos(self, sys.modules[__name__], pasta, nome)

    def testar(self, pasta, nome):
        passos = self.ler(pasta, nome)
        if passos:
            self.status(f"Testando {nome} até a caixa…")
            self.p.adb.agendar(self.p.adb.testar_passos, passos)

    # --- gravar

    def botao_gravar(self, pasta=None):
        if self.repetindo:
            self.status("Espere o replay terminar (ou clique em ■).", "erro")
            return
        if self.gravacao:  # clicou de novo: cancela
            self.parar_gravacao()
            self.construir()
            self.status("Gravação cancelada.")
            return
        if pasta:
            self.pasta_sel = pasta
        g = threading.Event()
        g.proc, g.pronto, g.passos, g.ultimo = None, False, [], None
        self.gravacao = g
        self.conta_gravando = ""  # e-mail da conta usada nesta gravação (para o 🔑 Código)
        self.construir()
        self.mostrar_gravacao()
        threading.Thread(target=self.p.adb.gravar_toques, args=(g,), daemon=True).start()

    def parar_gravacao(self):
        g, self.gravacao = self.gravacao, None
        if g:
            g.set()
            if g.proc:
                g.proc.kill()

    def mostrar_gravacao(self):
        g = self.gravacao
        if not g.pronto:
            self.status("Preparando… espere aparecer \"Gravando\".")
        elif not g.passos:
            self.status("Gravando. Grava os toques no emulador e também os botões do painel (▶ Pelo app, "
                        "Pelo navegador, ⇄ Gerenciador…): pode trocar de aba. No fim, clique em Concluir.")
        else:
            dica = ("Continue ou clique em Concluir." if any(p.get("texto") is True or "acao" in p for p in g.passos)
                    else "Na caixa de texto, clique em \"Texto aqui\" (ou continue e clique em Concluir).")
            self.status(f"{descrever_passos(g.passos)}\n{dica}")

    def gravou(self, passo, t):
        g = self.gravacao
        if not g:
            return
        if "x" in passo and g.passos and "x" in g.passos[-1] and g.ultimo and t - g.ultimo < 0.25:
            return  # rajada de toques colados (ninguém toca tão rápido): conta como um só
        passo["espera_ms"] = 0 if g.ultimo is None else int((t - g.ultimo) * 1000)
        g.ultimo = t
        g.passos.append(passo)
        self.mostrar_gravacao()

    def texto_aqui(self):
        g = self.gravacao
        if not g:
            return
        if any(p.get("texto") is True for p in g.passos):
            self.status("O ponto do texto já foi marcado. Continue ou clique em Concluir.", "erro")
            return
        g.passos.append({"texto": True})
        g.ultimo = time.monotonic()
        self.mostrar_gravacao()

    def desfazer(self):
        g = self.gravacao
        if g and g.passos:
            g.passos.pop()
            g.ultimo = time.monotonic()
            self.mostrar_gravacao()

    def concluir(self):
        g = self.gravacao
        if not g:
            return
        passos = list(g.passos)
        if not any("x" in p or "tecla" in p or "acao" in p for p in passos):
            self.status("Nada gravado ainda. Toque no emulador ou clique num botão do painel, ou cancele.",
                        "erro")
            return
        com_conta = any(p.get("acao") in ACOES_DA_CONTA for p in passos)
        if not any(p.get("texto") is True for p in passos) and not any("acao" in p for p in passos):
            passos.append({"texto": True})  # sem marcar: o texto entra depois do último toque
        self.parar_gravacao()
        self.construir()
        pastas = [pasta for pasta, _ in listar_gravacoes()]
        if self.pasta_sel not in pastas:
            self.pasta_sel = PASTA_PADRAO

        def aceitar(nome, pasta):
            nome = nome_seguro(nome)
            if not nome:
                return "Escreva um nome."
            if os.path.exists(arquivo_gravacao(pasta, nome)):
                return f"Já existe \"{nome}\" na pasta {pasta}. Escolha outro nome."
            escrever_passos(arquivo_gravacao(pasta, nome), passos)
            self.pasta_sel = pasta
            if com_conta:  # faz login etc.: não roda antes de cada mensagem; vira ⚡ em cada conta
                self.p.salvar()
                self.mudou()
                return self.status(f"{nome} salva: {descrever_passos(passos)}. Em cada conta (aba Contas) "
                                   f"aparece o botão ⚡ {nome}, que faz tudo com aquela conta.", "ok")
            self.p.salvar()
            self.mudou()
            self.status(f"{nome} salva em {pasta}: {descrever_passos(passos)}. Clique nela para rodar.", "ok")

        self.pedir_nome("Salvar gravação", "Nome da gravação", nome_livre(self.pasta_sel, "Gravação"),
                        aceitar, pastas=pastas, pasta_inicial=self.pasta_sel, txt_cancelar="Descartar",
                        ao_cancelar=lambda: self.status("Gravação descartada."))

    # --- pastas e arquivos

    def alternar_pasta(self, pasta):
        fechadas = self.cfg["pastas_fechadas"]
        if pasta in fechadas:
            fechadas.remove(pasta)
        else:
            fechadas.append(pasta)
        self.pasta_sel = pasta
        self.p.salvar()
        self.construir()

    def nova_pasta(self):
        def aceitar(nome, _):
            nome = nome_seguro(nome)
            if not nome:
                return "Escreva um nome."
            if os.path.exists(os.path.join(DIR_GRAV, nome)):
                return "Já existe uma pasta com esse nome."
            os.makedirs(os.path.join(DIR_GRAV, nome))
            self.pasta_sel = nome
            self.construir()
            self.status(f"Pasta {nome} criada. Gravações novas entram nela.", "ok")
        self.pedir_nome("Nova pasta", "Nome da pasta (ex.: nome do jogo ou do canal)", "", aceitar)

    def renomear_pasta(self, pasta):
        def aceitar(nome, _):
            nome = nome_seguro(nome)
            if not nome:
                return "Escreva um nome."
            if nome == pasta:
                return None
            if os.path.exists(os.path.join(DIR_GRAV, nome)):
                return "Já existe uma pasta com esse nome."
            os.rename(os.path.join(DIR_GRAV, pasta), os.path.join(DIR_GRAV, nome))
            trocar_referencias((pasta, None), (nome, None))
            ativa = self.cfg.get("gravacao_ativa")
            if ativa and ativa[0] == pasta:
                self.cfg["gravacao_ativa"] = [nome, ativa[1]]
            if pasta in self.cfg["pastas_fechadas"]:
                self.cfg["pastas_fechadas"].remove(pasta)
                self.cfg["pastas_fechadas"].append(nome)
            if self.pasta_sel == pasta:
                self.pasta_sel = nome
            self.p.salvar()
            self.mudou()
            self.status(f"Pasta renomeada para {nome}.", "ok")
        self.pedir_nome("Renomear pasta", "Novo nome da pasta", pasta, aceitar)

    def apagar_pasta(self, pasta, nomes):
        aviso = (f"Apagar a pasta {pasta} e as {len(nomes)} gravações dentro dela?" if nomes
                 else f"Apagar a pasta vazia {pasta}?")
        if not messagebox.askyesno("Apagar pasta", aviso, parent=self.win):
            return
        try:
            shutil.rmtree(os.path.join(DIR_GRAV, pasta))
        except OSError as e:
            self.status(f"Não consegui apagar a pasta: {e}", "erro")
            return
        ativa = self.cfg.get("gravacao_ativa")
        if ativa and ativa[0] == pasta:
            self.cfg["gravacao_ativa"] = None
        if self.pasta_sel == pasta:
            self.pasta_sel = PASTA_PADRAO
        self.p.salvar()
        self.mudou()
        self.status(f"Pasta {pasta} apagada.")

    def renomear(self, pasta, nome):
        def aceitar(novo, _):
            novo = nome_seguro(novo)
            if not novo:
                return "Escreva um nome."
            if novo == nome:
                return None
            if os.path.exists(arquivo_gravacao(pasta, novo)):
                return "Já existe uma gravação com esse nome nesta pasta."
            os.replace(arquivo_gravacao(pasta, nome), arquivo_gravacao(pasta, novo))
            trocar_referencias((pasta, nome), (pasta, novo))
            if self.cfg.get("gravacao_ativa") == [pasta, nome]:
                self.cfg["gravacao_ativa"] = [pasta, novo]
            self.p.salvar()
            self.mudou()
            self.status(f"Renomeada para {novo}.", "ok")
        self.pedir_nome("Renomear gravação", "Novo nome", nome, aceitar)

    def mover(self, pasta, nome, destino):
        if os.path.exists(arquivo_gravacao(destino, nome)):
            self.status(f"Já existe \"{nome}\" em {destino}. Renomeie antes de mover.", "erro")
            return
        try:
            os.replace(arquivo_gravacao(pasta, nome), arquivo_gravacao(destino, nome))
        except OSError as e:
            self.status(f"Não consegui mover: {e}", "erro")
            return
        trocar_referencias((pasta, nome), (destino, nome))
        if self.cfg.get("gravacao_ativa") == [pasta, nome]:
            self.cfg["gravacao_ativa"] = [destino, nome]
        self.p.salvar()
        self.mudou()
        self.status(f"{nome} movida para {destino}.", "ok")

    def duplicar(self, pasta, nome):
        novo = nome_livre(pasta, nome)
        try:
            g = ler_gravacao(arquivo_gravacao(pasta, nome))
            escrever_passos(arquivo_gravacao(pasta, novo), g["passos"], None, g["acao"], g["editor"])
        except (OSError, ValueError) as e:
            self.status(f"Não consegui duplicar: {e}", "erro")
            return
        self.construir()
        self.status(f"Cópia criada: {novo}.", "ok")

    def apagar(self, pasta, nome):
        if not messagebox.askyesno("Apagar gravação", f"Apagar a gravação {nome}?", parent=self.win):
            return
        try:
            os.remove(arquivo_gravacao(pasta, nome))
        except OSError as e:
            self.status(f"Não consegui apagar: {e}", "erro")
            return
        if self.cfg.get("gravacao_ativa") == [pasta, nome]:
            self.cfg["gravacao_ativa"] = None
        self.p.salvar()
        self.mudou()
        self.status(f"{nome} apagada.")

    def apagar_varias(self, marcar=None):
        """Janela para escolher várias gravações (ou todas) e apagar de uma vez. Pode limpar também as fotos
        que o painel já mandou para a galeria do emulador, que vão se acumulando."""
        p, t = self.p, self.p.t
        if self.gravacao:
            self.status("Termine ou cancele a gravação antes de apagar.", "erro")
            return
        try:
            itens = [(pasta, nome) for pasta, nomes in listar_gravacoes() for nome in nomes]
        except OSError as e:
            self.status(f"Não consegui ler as gravações: {e}", "erro")
            return
        d = self.dialogo("Apagar gravações")
        tk.Label(d, text="Clique nas gravações que quer apagar (pode escolher várias)." if itens
                 else "Não há gravações guardadas.", font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w",
                 justify="left", wraplength=320).pack(fill="x", pady=(2, 8))
        lb = None
        if itens:
            caixa = tk.Frame(d, bg=t["border"])
            caixa.pack(fill="both", expand=True)
            lb = tk.Listbox(caixa, selectmode="multiple", font=p.fonte(-3), height=min(12, max(4, len(itens))),
                            width=42, bg=t["surface"], fg=t["text"], selectbackground=t["accent"],
                            selectforeground=t["on_accent"], relief="flat", bd=0, highlightthickness=0,
                            activestyle="none", exportselection=False)
            barra = tk.Scrollbar(caixa, command=lb.yview)
            lb.configure(yscrollcommand=barra.set)
            barra.pack(side="right", fill="y")
            lb.pack(side="left", fill="both", expand=True, padx=1, pady=1)
            for k, (pasta, nome) in enumerate(itens):
                lb.insert("end", f"{pasta} / {nome}")
                if marcar == (pasta, nome):  # veio do botão direito numa gravação
                    lb.selection_set(k)
                    lb.see(k)
        contador = tk.Label(d, text="", font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w")
        contador.pack(fill="x", pady=(6, 0))
        rapidos = tk.Frame(d, bg=t["bg"])
        rapidos.pack(fill="x", pady=(4, 4))
        fotos = tk.BooleanVar(value=False)
        tk.Checkbutton(d, text="Limpar também as fotos que o painel mandou para o celular",
                       variable=fotos, font=p.fonte(-4), bg=t["bg"], fg=t["text"], selectcolor=t["surface"],
                       activebackground=t["bg"], activeforeground=t["text"], anchor="w", justify="left",
                       wraplength=320, command=lambda: atualizar()).pack(fill="x", pady=(0, 8))
        btn_apagar = None

        def escolhidas():
            return [itens[i] for i in lb.curselection()] if lb else []

        confirmar = [False]  # a confirmação é no próprio botão (uma janelinha do Windows pode ficar escondida)

        def atualizar(e=None):
            n = len(escolhidas())
            confirmar[0] = False
            contador.configure(text=f"{n} escolhida{'s' if n != 1 else ''}", fg=t["muted"])
            if btn_apagar:
                btn_apagar.label.configure(text=f"Apagar {n}" if n else "Apagar")

        if lb:
            p.botao(rapidos, "Todas", lambda: (lb.selection_set(0, "end"), atualizar()),
                    fonte=p.fonte(-4), padx=8, pady=2).pack(side="left")
            p.botao(rapidos, "Nenhuma", lambda: (lb.selection_clear(0, "end"), atualizar()),
                    fonte=p.fonte(-4), padx=8, pady=2).pack(side="left", padx=(6, 0))
            lb.bind("<<ListboxSelect>>", atualizar)

        def apagar():
            lista = escolhidas()
            if not lista and not fotos.get():
                contador.configure(text="Escolha pelo menos uma gravação.", fg=t["erro"])
                return
            n = len(lista)
            linhas = [f"{pa} / {no}" for pa, no in lista[:8]] + ([f"… e mais {n - 8}"] if n > 8 else [])
            pergunta = (f"Apagar {n} gravaç{'ões' if n != 1 else 'ão'}?\n\n" + "\n".join(linhas) if n else "")
            usadas = quem_usa(lista)
            if usadas:
                pergunta += ("\n\nAtenção: " + "; ".join(f"{de} é passo de {', '.join(em)}" for de, em in usadas[:4])
                             + ". Essas vão parar de rodar até tirar o bloco.")
            if fotos.get():
                pergunta += ("\n\n" if n else "") + "Apagar as fotos que o painel mandou para o celular " \
                            "(pasta Perfil da galeria)?"
            if not confirmar[0]:
                confirmar[0] = True
                contador.configure(text=pergunta.replace("\n\n", "\n") + "\nNão dá para desfazer. "
                                   "Clique de novo para confirmar.", fg=t["erro"], justify="left", wraplength=320)
                btn_apagar.label.configure(text=f"Sim, apagar {n}" if n else "Sim, apagar")
                return
            falhas = 0
            for pasta, nome in lista:
                try:
                    os.remove(arquivo_gravacao(pasta, nome))
                except OSError:
                    falhas += 1
                    continue
                if self.cfg.get("gravacao_ativa") == [pasta, nome]:
                    self.cfg["gravacao_ativa"] = None
                if self.rotina_exec and self.rotina_exec.get("nome") == nome:
                    self.parar_rotina(manter_status=True)
            for pasta in {pa for pa, _ in lista}:  # pasta que ficou vazia some (menos a Geral)
                caminho = os.path.join(DIR_GRAV, pasta)
                try:
                    if pasta != PASTA_PADRAO and not os.listdir(caminho):
                        os.rmdir(caminho)
                        if self.pasta_sel == pasta:
                            self.pasta_sel = PASTA_PADRAO
                except OSError:
                    pass
            if fotos.get():
                threading.Thread(target=self.p.adb.limpar_fotos_enviadas, daemon=True).start()
            registrar(f"gravações apagadas: {[f'{pa}/{no}' for pa, no in lista]} (falhas: {falhas})")
            self.p.salvar()
            d.destroy()
            self.mudou()
            msg = f"{n - falhas} gravaç{'ões apagadas' if n - falhas != 1 else 'ão apagada'}." if n else ""
            if fotos.get():
                msg += (" " if msg else "") + "Limpando as fotos do celular…"
            if falhas:
                msg += f" {falhas} não deu para apagar (feche o que estiver usando)."
            self.status(msg, "erro" if falhas else "ok")

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x")
        p.botao(linha, "Cancelar", d.destroy, "neutro", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 6))
        btn_apagar = p.botao(linha, "Apagar", apagar, "primario", fonte=p.fonte(0, "bold"), pady=8)
        btn_apagar.pack(side="left", fill="x", expand=True)
        atualizar()
        d.bind("<Escape>", lambda e: d.destroy())
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        (lb or d).focus_set()

    def exportar(self, pasta, nome):
        caminho = filedialog.asksaveasfilename(
            parent=self.win, title="Exportar gravação", initialfile=nome + ".json", defaultextension=".json",
            filetypes=[("Gravação de passos", "*.json"), ("Todos os arquivos", "*.*")])
        if not caminho:
            return
        try:
            shutil.copyfile(arquivo_gravacao(pasta, nome), caminho)
        except OSError as e:
            self.status(f"Não consegui exportar: {e}", "erro")
            return
        self.status(f"Cópia salva em {os.path.basename(caminho)}.", "ok")

    def importar(self):
        caminhos = filedialog.askopenfilenames(
            parent=self.win, title="Importar gravações",
            filetypes=[("Gravação de passos", "*.json"), ("Todos os arquivos", "*.*")])
        if not caminhos:
            return
        pastas = [pasta for pasta, _ in listar_gravacoes()]
        destino = self.pasta_sel if self.pasta_sel in pastas else PASTA_PADRAO
        ok, ruins = [], []
        for caminho in caminhos:
            try:
                passos = ler_passos(caminho)
                nome = nome_livre(destino, nome_seguro(os.path.splitext(os.path.basename(caminho))[0]) or "Gravação")
                escrever_passos(arquivo_gravacao(destino, nome), passos)
                ok.append(nome)
            except (OSError, ValueError):
                ruins.append(os.path.basename(caminho))
        self.construir()
        if ruins:
            self.status(f"Importadas em {destino}: {len(ok)}. Não são gravações: {', '.join(ruins)}.", "erro")
        else:
            self.status(f"Importadas em {destino}: {', '.join(ok)}.", "ok")

    def abrir_pasta(self):
        listar_gravacoes()  # garante que a pasta existe
        try:
            if WINDOWS:
                os.startfile(DIR_GRAV)
            else:
                subprocess.Popen(["xdg-open", DIR_GRAV])
        except OSError as e:
            self.status(f"Não consegui abrir a pasta: {e}", "erro")

    # --- aba de e-mails

    def menu_da_aba(self, widget):
        """O ⋯ do topo: o menu da aba que está aberta."""
        menus = {"proxies": self.menu_proxies_aba, "status": self.menu_status, "gravacoes": self.menu_geral, "emails": self.menu_emails, "senhas": self.menu_senhas,
                 "contas": self.menu_contas, "bio": self.menu_bio, "fotos": self.menu_fotos,
                 "empresa": self.menu_empresa, "caixinhas": self.menu_caixinhas}
        menus.get(self.cfg.get("aba_direita"), self.menu_geral)(widget)

    def mudar_aba(self, aba):
        if aba != self.cfg.get("aba_direita"):  # aba nova: o recado da outra aba não vale mais
            self.status_txt, self.status_tipo = "", "info"
        self.cfg["aba_direita"] = aba
        if aba in dict(CADASTRO):  # o Cadastro volta para a última das três que estava aberta
            self.cfg["aba_cadastro"] = aba
        self.p.salvar(mudou=False)
        if aba == "mensagens":  # aba do painel principal: só troca o que aparece
            self.p.construir_topo()
            self.p.mostrar_area(self)
        else:
            self.construir(trocando=True)

    def emails_atualizados(self, mudou):
        """Chegou /status (ou erro) da API: redesenha a aba se ela estiver à mostra."""
        if not self.win.winfo_exists():
            return
        if self.cfg.get("aba_direita") == "contas" and self.assist and mudou:  # pode ter chegado o código
            if self.assist["passo"] == "codigo" and self.p.ultimo_codigo(self.assist["email"] or None,
                                                                          self.assist["ignorar"]):
                self.status_txt, self.status_tipo = "O código chegou! Toque no campo do código e cole.", "ok"
            self.construir()
            return
        if self.cfg.get("aba_direita") != "emails":
            return
        if mudou or time.monotonic() - self.construido_em > 60:  # refaz os "há X min" de vez em quando
            self.construir()
        elif getattr(self, "lbl_email_sub", None) and self.lbl_email_sub.winfo_exists():
            self.lbl_email_sub.configure(text=self.texto_estado_email(),
                                         fg=self.p.t["muted"] if self.p.email_ok else self.p.t["erro"])

    def texto_estado_email(self):
        d = self.p.email_dados
        dominio = ""
        if d:
            dominio = d.get("dominio") or (d["contas"][0].get("email", "").split("@")[-1] if d["contas"] else "")
        partes = [f"@{dominio}" if dominio else "", self.p.email_estado]
        return " · ".join(x for x in partes if x)

    def colar(self, texto, resumo, direto=False):
        """direto=True: cola no campo em foco sem rodar a gravação em uso (assistente). Gravando ou rodando
        uma gravação com botões, sempre cola direto (os toques até o campo já estão na gravação)."""
        if not texto:
            return
        self.p.enviar_texto(texto, resumo, gravacao=not (direto or self.gravacao or self.rotina_exec))
        self.status(f"Colando no emulador: {resumo}")

    # --- aba de senhas

    def nova_senha(self):
        """Gera uma senha que ainda não saiu e guarda no histórico."""
        historico = self.cfg["senhas"]
        senha = gerar_senha(listas_senha(self.cfg), {s["senha"] for s in historico}
                            | {c["senha"] for c in self.cfg["contas"]})
        historico.insert(0, {"senha": senha, "quando": time.strftime("%d/%m %H:%M")})
        del historico[MAX_SENHAS:]
        self.p.salvar()
        return senha

    def gerar_senha(self):
        senha = self.nova_senha()
        self.construir()
        self.status(f"Senha nova: {senha}. Clique em Colar para mandar ao emulador.", "ok")

    def copiar_senha(self, senha):
        self.p.copiar(senha)
        self.status(f"{senha} copiada para a área de transferência do PC.", "ok")

    def menu_senhas(self, widget):
        m = self.p.novo_menu()
        m.add_command(label="Editar nomes, datas e bichos…", command=self.editar_listas)
        if self.cfg["senhas"]:
            m.add_command(label="Apagar senhas guardadas", command=self.limpar_senhas)
        self.menu_teclas(m)
        m.add_separator()
        m.add_command(label="Esconder este painel", command=self.p.esconder_gravacoes)
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def limpar_senhas(self):
        if not messagebox.askyesno("Apagar senhas", "Apagar a lista de senhas geradas deste PC?\n\n"
                                   "Anote antes as que estiver usando em alguma conta.", parent=self.win):
            return
        self.cfg["senhas"] = []
        self.p.salvar()
        self.construir()
        self.status("Senhas guardadas apagadas.")

    def editar_listas(self):
        p, t = self.p, self.p.t
        listas = listas_senha(self.cfg)
        d = tk.Toplevel(self.win, bg=t["bg"], padx=18, pady=16)
        d.title("Listas das senhas")
        d.attributes("-topmost", True)
        d.transient(self.win)
        d.geometry(f"+{self.win.winfo_rootx() + 10}+{self.win.winfo_rooty() + 60}")
        tk.Label(d, text="Listas das senhas", font=p.fonte(2, "bold"), bg=t["bg"], fg=t["text"],
                 anchor="w").pack(fill="x")
        tk.Label(d, text="Separe por vírgula. Cada senha junta um de cada lista.", font=p.fonte(-4), bg=t["bg"],
                 fg=t["muted"], anchor="w").pack(fill="x", pady=(2, 6))
        campos = {}
        for chave, rotulo in SENHA_PARTES:
            tk.Label(d, text=rotulo, font=p.fonte(-3, "bold"), bg=t["bg"], fg=t["text"], anchor="w").pack(
                fill="x", pady=(6, 2))
            moldura = tk.Frame(d, bg=t["border"])
            moldura.pack(fill="x")
            txt = tk.Text(moldura, font=p.fonte(-2), width=34, height=2, wrap="word", bg=t["input"], fg=t["text"],
                          insertbackground=t["text"], relief="flat", bd=0, padx=8, pady=6, highlightthickness=0)
            txt.insert("1.0", ", ".join(listas[chave]))
            txt.pack(fill="x", padx=1, pady=1)
            txt.bind("<FocusIn>", lambda e, m=moldura: m.configure(bg=t["accent"]))
            txt.bind("<FocusOut>", lambda e, m=moldura: m.configure(bg=t["border"]))
            campos[chave] = txt
        erro = tk.Label(d, text="", font=p.fonte(-4), bg=t["bg"], fg=t["erro"], anchor="w")
        erro.pack(fill="x", pady=(6, 8))

        def salvar(e=None):
            novas = {}
            for chave, rotulo in SENHA_PARTES:
                itens = [x.strip() for x in re.split(r"[,\n;]", campos[chave].get("1.0", "end")) if x.strip()]
                if not itens:
                    erro.configure(text=f"{rotulo}: escreva pelo menos um.")
                    return "break"
                novas[chave] = list(dict.fromkeys(itens))  # sem repetidos, na mesma ordem
            self.cfg["senhas_listas"] = novas
            self.p.salvar()
            d.destroy()
            self.construir()
            self.status(f"Listas salvas: {total_combinacoes(novas)} combinações.", "ok")
            return "break"

        def padrao():
            for chave, _ in SENHA_PARTES:
                campos[chave].delete("1.0", "end")
                campos[chave].insert("1.0", ", ".join(SENHA_LISTAS_PADRAO[chave]))

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x")
        p.botao(linha, "Cancelar", d.destroy, "neutro", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 6))
        p.botao(linha, "Salvar", salvar, "primario", fonte=p.fonte(0, "bold"), pady=8).pack(
            side="left", fill="x", expand=True)
        p.botao(d, "Voltar às listas padrão", padrao, "icone", fonte=p.fonte(-4), pady=2).pack(fill="x", pady=(6, 0))
        d.bind("<Control-Return>", salvar)
        d.bind("<Escape>", lambda e: d.destroy())
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        return d

    def construir_senhas(self):
        p, t, w = self.p, self.p.t, self.win
        listas = listas_senha(self.cfg)
        historico = self.cfg["senhas"]
        sub = tk.Label(w, text=f"Nome + data + bicho · {total_combinacoes(listas)} combinações", font=p.fonte(-5),
                       bg=t["bg"], fg=t["muted"], anchor="w", justify="left", wraplength=260)
        sub.pack(fill="x", padx=14, pady=(2, 8))

        self.rodape_status()

        acoes = tk.Frame(w, bg=t["bg"])
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        acoes.columnconfigure((0, 1), weight=1, uniform="s")
        p.botao(acoes, "Gerar nova", lambda: self.fazer("gerar_senha"), "primario", fonte=p.fonte(-1, "bold"),
                pady=8).grid(
            row=0, column=0, columnspan=2, sticky="ew")
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")

        # Senha atual em destaque (a última gerada)
        if historico:
            atual = historico[0]["senha"]
            borda = tk.Frame(w, bg=t["accent"])
            borda.pack(fill="x", padx=14)
            corpo = tk.Frame(borda, bg=t["surface"], padx=12, pady=10)
            corpo.pack(fill="both", padx=1, pady=1)
            tk.Label(corpo, text="Última gerada", font=p.fonte(-5), bg=t["surface"], fg=t["muted"],
                     anchor="w").pack(fill="x")
            tk.Label(corpo, text=atual, font=p.fonte(4, "bold"), bg=t["surface"], fg=t["text"],
                     anchor="w").pack(fill="x", pady=(2, 8))
            botoes = tk.Frame(corpo, bg=t["surface"])
            botoes.pack(fill="x")
            botoes.columnconfigure((0, 1), weight=1, uniform="b")
            p.botao(botoes, "Colar", lambda: self.fazer("colar_senha_nova"), "primario",
                    fonte=p.fonte(-3, "bold"), pady=5, padx=4).grid(row=0, column=0, sticky="ew", padx=(0, 4))
            p.botao(botoes, "Copiar", lambda: self.copiar_senha(atual), fonte=p.fonte(-3), pady=5, padx=4).grid(
                row=0, column=1, sticky="ew")
            p.botao(botoes, "Guardar com o e-mail…", lambda: self.editar_conta(senha=atual), "icone",
                    fonte=p.fonte(-5), pady=2, padx=4).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))

        def largura(lw):
            for lbl in self.descricoes:
                lbl.configure(wraplength=max(80, lw - 40))
            self.lbl_status.configure(wraplength=max(100, lw - 30))
            sub.configure(wraplength=max(100, lw - 20))

        lista = p.lista_rolavel(w, largura)
        if not historico:
            self.estado_vazio(lista, "Nenhuma senha ainda", "Clique em Gerar nova.")
        elif len(historico) > 1:
            tk.Label(lista, text="Geradas antes (clique para colar)", font=p.fonte(-3, "bold"), bg=t["bg"],
                     fg=t["text"], anchor="w").pack(fill="x", pady=(12, 4))
            for item in historico[1:]:
                senha = item["senha"]
                linha = tk.Frame(lista, bg=t["bg"], cursor="hand2")
                linha.pack(fill="x", pady=1)
                a = tk.Label(linha, text=senha, font=p.fonte(-2), bg=t["bg"], fg=t["text"], anchor="w",
                             cursor="hand2")
                a.pack(side="left")
                b = tk.Label(linha, text=item.get("quando", ""), font=p.fonte(-6), bg=t["bg"], fg=t["muted"],
                             cursor="hand2")
                b.pack(side="right")
                for wdg in (linha, a, b):
                    wdg.bind("<Button-1>", lambda e, s=senha: self.fazer("colar_texto", texto=s))
                    wdg.bind("<Button-3>", lambda e, s=senha: self.copiar_senha(s))
                    wdg.bind("<Enter>", lambda e, a=a: a.configure(fg=t["accent"]))
                    wdg.bind("<Leave>", lambda e, a=a: a.configure(fg=t["text"]))
        self.nota_rodape(lista, "As senhas geradas ficam guardadas neste PC (no textos.json) para você saber "
                                "qual usou. Botão direito numa senha: copiar.")
        self.status(self.status_txt, self.status_tipo)

    # --- partes comuns das abas novas

    def rodape_status(self):
        """Folga embaixo dos botões da aba (o recado fica no rodapé da janela, um só para todas as abas)."""
        tk.Frame(self.win, bg=self.p.t["bg"], height=6).pack(side="bottom", fill="x")

    def subtitulo(self, texto):
        t = self.p.t
        sub = tk.Label(self.win, text=texto, font=self.p.fonte(-5), bg=t["bg"], fg=t["muted"], anchor="w",
                       justify="left", wraplength=260)
        sub.pack(fill="x", padx=14, pady=(2, 8))
        return sub

    def ajuste_largura(self, sub, folga=40):
        def largura(lw):
            for lbl in self.descricoes:
                lbl.configure(wraplength=max(80, lw - folga))
            self.lbl_status.configure(wraplength=max(100, lw - 30))
            sub.configure(wraplength=max(100, lw - 20))
        return largura

    def nota_rodape(self, lista, texto):
        """Explicação longa da aba: fica escondida atrás de "ⓘ Dicas desta aba" (deixa a aba limpa)."""
        t = self.p.t
        aba = self.cfg.get("aba_direita", "gravacoes")
        aberta = aba in self.dicas_abertas
        link = tk.Label(lista, text="ⓘ  Esconder dicas" if aberta else "ⓘ  Dicas desta aba", cursor="hand2",
                        font=self.p.fonte(-5, "bold"), bg=t["bg"], fg=t["accent"], anchor="w")
        link.pack(fill="x", pady=(14, 4))

        def alternar(e=None):
            self.dicas_abertas.symmetric_difference_update({aba})
            self.construir()
        link.bind("<Button-1>", alternar)
        if aberta:
            lbl = tk.Label(lista, text=texto, font=self.p.fonte(-5), bg=t["bg"], fg=t["muted"], anchor="w",
                           justify="left", wraplength=240)
            lbl.pack(fill="x", pady=(0, 8))
            self.descricoes.append(lbl)

    def estado_vazio(self, lista, titulo, texto):
        """"Nenhuma … ainda": título e o que fazer, quebrando linha na largura da aba."""
        t = self.p.t
        tk.Label(lista, text=titulo, font=self.p.fonte(0, "bold"), bg=t["bg"], fg=t["text"]).pack(pady=(36, 4))
        lbl = tk.Label(lista, text=texto, font=self.p.fonte(-3), bg=t["bg"], fg=t["muted"], justify="center",
                       wraplength=240)
        lbl.pack(fill="x", padx=8)
        self.descricoes.append(lbl)

    def popup(self, m, widget):
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def dialogo(self, titulo):
        t = self.p.t
        d = tk.Toplevel(self.win, bg=t["bg"], padx=18, pady=16)
        d.title(titulo)
        d.attributes("-topmost", True)
        d.transient(self.win)
        d.geometry(f"+{self.win.winfo_rootx() + 10}+{self.win.winfo_rooty() + 60}")
        tk.Label(d, text=titulo, font=self.p.fonte(2, "bold"), bg=t["bg"], fg=t["text"], anchor="w").pack(fill="x")
        return d

    # --- aba de contas (e-mail + senha de cada conta criada)

    def editar_conta(self, i=None, senha=None):
        p, t = self.p, self.p.t
        contas = self.cfg["contas"]
        if i is not None:
            atual = dict(contas[i])
        else:
            if senha is None:
                senha = self.cfg["senhas"][0]["senha"] if self.cfg["senhas"] else ""
            atual = {"email": "", "senha": senha, "onde": "TikTok", "quando": ""}
        d = self.dialogo("Editar conta" if i is not None else "Guardar conta")
        tk.Label(d, text="Fica salvo só neste PC.", font=p.fonte(-4), bg=t["bg"], fg=t["muted"],
                 anchor="w").pack(fill="x")
        if i is None:
            varias = tk.Label(d, text="📋 Tem várias? Guardar todas de uma vez", font=p.fonte(-4, "underline"),
                              bg=t["bg"], fg=t["accent"], anchor="w", cursor="hand2")
            varias.pack(fill="x", pady=(4, 0))
            varias.bind("<Button-1>", lambda e: (d.destroy(), self.importar_contas()))
        campos = {}

        def campo(chave, rotulo):
            tk.Label(d, text=rotulo, font=p.fonte(-3, "bold"), bg=t["bg"], fg=t["text"], anchor="w").pack(
                fill="x", pady=(10, 2))
            linha = tk.Frame(d, bg=t["bg"])
            linha.pack(fill="x")
            moldura = tk.Frame(linha, bg=t["border"])
            moldura.pack(side="left", fill="x", expand=True)
            var = tk.StringVar(value=atual.get(chave, ""))
            ent = tk.Entry(moldura, textvariable=var, font=p.fonte(-1), width=28, bg=t["input"], fg=t["text"],
                           insertbackground=t["text"], relief="flat", bd=0, highlightthickness=0)
            ent.pack(fill="x", padx=1, pady=1, ipady=5, ipadx=6)
            ent.bind("<FocusIn>", lambda e: moldura.configure(bg=t["accent"]))
            ent.bind("<FocusOut>", lambda e: moldura.configure(bg=t["border"]))
            campos[chave] = var
            return linha, ent

        linha_email, ent_email = campo("email", "E-mail")
        emails = [c["email"] for c in self.emails_visiveis() if c.get("email")]
        if emails:  # os e-mails da aba E-mails (sem os escondidos)
            def escolher_email():
                m = p.novo_menu()
                for e in emails:
                    m.add_command(label=e, command=lambda e=e: campos["email"].set(e))
                self.popup(m, btn_email)
            btn_email = p.botao(linha_email, "▾", escolher_email, padx=8, pady=3)
            btn_email.pack(side="left", fill="y", padx=(4, 0))
        linha_senha, _ = campo("senha", "Senha")

        def gerar():
            campos["senha"].set(self.nova_senha())
        p.botao(linha_senha, "Gerar", gerar, fonte=p.fonte(-3), padx=8, pady=3).pack(side="left", fill="y", padx=(4, 0))
        campo("onde", "Onde usa (ex.: TikTok)")
        erro = tk.Label(d, text="", font=p.fonte(-4), bg=t["bg"], fg=t["erro"], anchor="w")
        erro.pack(fill="x", pady=(6, 8))

        def salvar(e=None):
            novo = {k: campos[k].get().strip() for k in ("email", "senha", "onde")}
            if not novo["email"] or not novo["senha"]:
                erro.configure(text="Preencha o e-mail e a senha.")
                return "break"
            novo["quando"] = atual.get("quando") or time.strftime("%d/%m/%Y %H:%M")
            novo["nascimento"] = atual.get("nascimento", "")
            if i is None:
                contas.insert(0, novo)
            else:
                contas[i] = novo
            self.senhas_visiveis.clear()
            if self.cfg.get("aba_direita") != "contas":
                self.cfg["aba_direita"] = "contas"
            self.p.salvar()
            d.destroy()
            self.construir()
            self.status(f"Conta guardada: {novo['email']}", "ok")
            return "break"

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x")
        p.botao(linha, "Cancelar", d.destroy, "neutro", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 6))
        p.botao(linha, "Salvar", salvar, "primario", fonte=p.fonte(0, "bold"), pady=8).pack(
            side="left", fill="x", expand=True)
        d.bind("<Return>", salvar)
        d.bind("<Escape>", lambda e: d.destroy())
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        ent_email.focus_set()
        return d

    def importar_contas(self):
        """Guarda várias contas de uma vez: colando o texto ou abrindo um bloco de notas (.txt)."""
        p, t = self.p, self.p.t
        d = self.dialogo("Guardar várias contas")
        tk.Label(d, text="Cole aqui as contas, uma por linha: e-mail e senha.\n"
                         "Ex.: fulano@gmail.com  Senha123   (pode ser com | ou : no meio)",
                 font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w", justify="left").pack(fill="x")
        moldura = tk.Frame(d, bg=t["border"])
        moldura.pack(fill="both", expand=True, pady=(8, 0))
        caixa = tk.Text(moldura, font=p.fonte(-3), width=40, height=10, bg=t["input"], fg=t["text"],
                        insertbackground=t["text"], relief="flat", bd=0, wrap="none", undo=True)
        caixa.pack(fill="both", expand=True, padx=1, pady=1, ipadx=6, ipady=4)
        botoes = tk.Frame(d, bg=t["bg"])
        botoes.pack(fill="x", pady=(6, 0))
        botoes.columnconfigure((0, 1), weight=1, uniform="i")
        resumo = tk.Label(d, text="", font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w", justify="left",
                          wraplength=380)
        resumo.pack(fill="x", pady=(8, 8))
        achadas = []

        def conferir(e=None):
            contas, sem_senha = ler_contas_em_lote(caixa.get("1.0", "end"))
            achadas[:] = contas
            ja = {c["email"].lower() for c in self.cfg["contas"]}
            novas = sum(c["email"].lower() not in ja for c in contas)
            partes = []
            if contas:
                partes.append(f"Achei {len(contas)} conta{'s' if len(contas) != 1 else ''}: "
                              f"{novas} nova{'s' if novas != 1 else ''}"
                              + (f", {len(contas) - novas} já guardada(s) (a senha será atualizada)"
                                 if len(contas) - novas else "") + ".")
            if sem_senha:
                partes.append("Sem senha (fica de fora): " + ", ".join(sem_senha[:3])
                              + ("…" if len(sem_senha) > 3 else ""))
            ruins = [c["email"] for c in contas if self.email_descartavel(c["email"])]
            if ruins:
                partes.append(f"⚠ {len(ruins)} com e-mail descartável: vão cair na tela branca do TikTok.")
            resumo.configure(text="\n".join(partes) or "Nenhuma conta achada ainda.",
                             fg=t["erro"] if (ruins or sem_senha) and contas else t["muted"])
            btn_salvar.label.configure(text=f"Guardar {len(contas)}" if contas else "Guardar")

        def colar():
            try:
                texto = d.clipboard_get()
            except tk.TclError:
                texto = ""
            if texto.strip():
                caixa.insert("end", ("\n" if caixa.get("1.0", "end").strip() else "") + texto)
                conferir()

        def abrir_arquivo():
            nome = filedialog.askopenfilename(parent=d, title="Escolha o bloco de notas com as contas",
                                              filetypes=[("Bloco de notas", "*.txt"), ("Todos", "*.*")])
            if not nome:
                return
            for cod in ("utf-8-sig", "cp1252"):
                try:
                    with open(nome, encoding=cod) as f:
                        texto = f.read()
                    break
                except UnicodeDecodeError:
                    continue
            else:
                return
            caixa.insert("end", ("\n" if caixa.get("1.0", "end").strip() else "") + texto)
            conferir()

        p.botao(botoes, "Colar", colar, fonte=p.fonte(-3), pady=4).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        p.botao(botoes, "Abrir bloco de notas…", abrir_arquivo, fonte=p.fonte(-3), pady=4).grid(
            row=0, column=1, sticky="ew")

        def salvar(e=None):
            if not achadas:
                resumo.configure(text="Cole as contas (e-mail e senha) primeiro.", fg=t["erro"])
                return "break"
            contas = self.cfg["contas"]
            por_email = {c["email"].lower(): c for c in contas}
            quando = time.strftime("%d/%m/%Y %H:%M")
            novas = []
            for c in achadas:
                velha = por_email.get(c["email"].lower())
                if velha:
                    velha["senha"] = c["senha"]
                else:
                    novas.append({"email": c["email"], "senha": c["senha"], "onde": "TikTok",
                                  "quando": quando, "nascimento": ""})
            contas[0:0] = novas
            self.senhas_visiveis.clear()
            self.cfg["aba_direita"] = "contas"
            self.cfg["contas_dominio"] = ""
            self.p.salvar()
            d.destroy()
            self.construir()
            self.status(f"{len(novas)} conta(s) nova(s) guardada(s)"
                        + (f", {len(achadas) - len(novas)} atualizada(s)" if len(achadas) - len(novas) else "")
                        + ".", "ok")
            return "break"

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x")
        p.botao(linha, "Cancelar", d.destroy, "neutro", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 6))
        btn_salvar = p.botao(linha, "Guardar", salvar, "primario", fonte=p.fonte(0, "bold"), pady=8)
        btn_salvar.pack(side="left", fill="x", expand=True)
        caixa.bind("<KeyRelease>", conferir)
        caixa.bind("<<Paste>>", lambda e: d.after(50, conferir))
        d.bind("<Escape>", lambda e: d.destroy())
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        caixa.focus_set()
        conferir()
        if RE_EMAIL.search(self._area_de_transferencia()):
            colar()  # já copiou a lista: aparece pronta
        return d

    def _area_de_transferencia(self):
        try:
            return self.win.clipboard_get()
        except tk.TclError:
            return ""

    def apagar_conta(self, i):
        c = self.cfg["contas"][i]
        if not messagebox.askyesno("Apagar conta", f"Apagar {c['email']} da lista?\n\n"
                                   "A senha some deste PC. Anote antes se ainda usa a conta.", parent=self.win):
            return
        del self.cfg["contas"][i]
        self.senhas_visiveis.clear()
        self.p.salvar()
        self.construir()
        self.status("Conta apagada da lista.")

    def excluir_contas(self):
        """Janela para escolher uma ou várias contas e apagar da lista."""
        p, t = self.p, self.p.t
        contas = self.cfg["contas"]
        if not contas:
            self.status("Não há contas para excluir.")
            return
        d = self.dialogo("Excluir contas")
        tk.Label(d, text="Clique nas contas que quer apagar (pode escolher várias).", font=p.fonte(-4),
                 bg=t["bg"], fg=t["muted"], anchor="w", justify="left", wraplength=320).pack(fill="x", pady=(2, 8))
        caixa = tk.Frame(d, bg=t["border"])
        caixa.pack(fill="both", expand=True)
        lb = tk.Listbox(caixa, selectmode="multiple", font=p.fonte(-3), height=min(12, max(4, len(contas))),
                        width=42, bg=t["surface"], fg=t["text"], selectbackground=t["accent"],
                        selectforeground=t["on_accent"], relief="flat", bd=0, highlightthickness=0,
                        activestyle="none", exportselection=False)
        barra = tk.Scrollbar(caixa, command=lb.yview)
        lb.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        lb.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        for c in contas:
            lb.insert("end", f"{c['email']}  ·  {c.get('onde') or 'Conta'}  ·  {c.get('quando', '')[:10]}")
        contador = tk.Label(d, text="", font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w")
        contador.pack(fill="x", pady=(6, 0))
        rapidos = tk.Frame(d, bg=t["bg"])
        rapidos.pack(fill="x", pady=(4, 8))
        btn_excluir = None

        def atualizar(e=None):
            n = len(lb.curselection())
            contador.configure(text=f"{n} escolhida{'s' if n != 1 else ''}")
            if btn_excluir:
                btn_excluir.label.configure(text=f"Excluir {n}" if n else "Excluir")

        def todas():
            lb.selection_set(0, "end")
            atualizar()

        def nenhuma():
            lb.selection_clear(0, "end")
            atualizar()
        p.botao(rapidos, "Todas", todas, fonte=p.fonte(-4), padx=8, pady=2).pack(side="left")
        p.botao(rapidos, "Nenhuma", nenhuma, fonte=p.fonte(-4), padx=8, pady=2).pack(side="left", padx=(6, 0))
        lb.bind("<<ListboxSelect>>", atualizar)

        def excluir():
            escolhidas = [contas[i] for i in lb.curselection()]
            if not escolhidas:
                contador.configure(text="Escolha pelo menos uma conta.", fg=t["erro"])
                return
            n = len(escolhidas)
            lista_txt = "\n".join(c["email"] for c in escolhidas[:8]) + (f"\n… e mais {n - 8}" if n > 8 else "")
            if not messagebox.askyesno("Excluir contas", f"Apagar {n} conta{'s' if n != 1 else ''} da lista?\n\n"
                                       f"{lista_txt}\n\nAs senhas somem deste PC. Anote antes se ainda usa.",
                                       parent=d):
                return
            self.cfg["contas"] = [c for c in contas if not any(c is x for x in escolhidas)]
            if self.assist and any(self.assist["conta"] is x for x in escolhidas):
                self.assist["conta"] = None
            self.senhas_visiveis.clear()
            self.p.salvar()
            d.destroy()
            self.construir()
            self.status(f"{n} conta{'s' if n != 1 else ''} apagada{'s' if n != 1 else ''} da lista.", "ok")

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x")
        p.botao(linha, "Cancelar", d.destroy, "neutro", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 6))
        btn_excluir = p.botao(linha, "Excluir", excluir, "primario", fonte=p.fonte(0, "bold"), pady=8)
        btn_excluir.pack(side="left", fill="x", expand=True)
        atualizar()
        d.bind("<Escape>", lambda e: d.destroy())
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        lb.focus_set()

    def alternar_senha_visivel(self, i, lbl, senha):
        if i in self.senhas_visiveis:
            self.senhas_visiveis.discard(i)
        else:
            self.senhas_visiveis.add(i)
        lbl.configure(text=senha if i in self.senhas_visiveis else "•" * len(senha))

    def menu_login(self, e, i):
        c = self.cfg["contas"][i]
        m = self.p.novo_menu()
        m.add_command(label="Entrar pelo navegador (site e depois o app)", command=lambda: self.entrar_pelo_chrome(c))
        m.add_command(label="Entrar direto pelo app", command=lambda: self.entrar_pelo_app(c))
        m.add_separator()
        m.add_command(label="Colar e-mail", command=lambda: self.colar(c["email"], c["email"]))
        m.add_command(label="Colar senha", command=lambda: self.colar(c["senha"], "senha"))
        m.add_separator()
        m.add_command(label="Copiar e-mail", command=lambda: self.copiar_senha(c["email"]))
        m.add_command(label="Copiar senha", command=lambda: self.copiar_senha(c["senha"]))
        m.add_separator()
        m.add_command(label="Editar…", command=lambda: self.editar_conta(i))
        m.add_command(label="Apagar", command=lambda: self.apagar_conta(i))
        m.tk_popup(e.x_root, e.y_root)

    def codigo_na_gravacao(self):
        """Botão 🔑 da gravação: pede o código (já preenchido se o e-mail for da Caixa de Recebimento), cola
        e anota "Colar código" na gravação. No replay, cada conta recebe o código dela."""
        email = getattr(self, "conta_gravando", "") or self.p.entrando_conta or ""
        auto = self.caixa_tem(email)
        sugestao = ""
        if auto:
            achado = self.p.ultimo_codigo(email)
            sugestao = achado[0] if achado else ""

        def recebeu(codigo):
            if codigo:
                self.fazer("colar_codigo", codigo=codigo, email=email)
        self.p.pedir_codigo("app", False, email, ao_enviar=recebeu, sugestao=sugestao)

    def _pode_entrar(self, c):
        if not (c.get("email") and c.get("senha")):
            self.status("Esta conta não tem e-mail e senha guardados. Clique com o botão direito → Editar.", "erro")
            return False
        if self.p.entrando_conta and time.monotonic() - self.p.entrando_desde < 600:
            self.status(f"Espere terminar o login de {self.p.entrando_conta}.", "erro")  # um por vez: sem misturar
            return False
        self.p.entrando_conta, self.p.entrando_desde = c["email"], time.monotonic()
        if self.gravacao:
            self.conta_gravando = c["email"]
        return True

    def entrar_pelo_chrome(self, c):
        """Site do TikTok no navegador do emulador e depois o app."""
        if not self._pode_entrar(c):
            return False
        self.p.adb.agendar(self.p.adb.entrar_site_e_app, c["email"], c["senha"])
        self.status(f"Entrando com {c['email']} pelo navegador e depois no app… não mexa no emulador. "
                    "O login pelo navegador evita a tela branca do TikTok. "
                    "Se pedir um quebra-cabeça, faça no emulador. "
                    "Quando o código do e-mail chegar, o painel abre uma caixinha para colar.")
        self.rotina_anotar("entrar_chrome")
        return True

    def entrar_pelo_app(self, c):
        """Só pelo app do TikTok (não abre o Chrome)."""
        if not self._pode_entrar(c):
            return False
        self.p.adb.agendar(self.p.adb.entrar_conta, c["email"], c["senha"])
        self.status(f"Entrando com {c['email']} direto pelo app do TikTok… não mexa no emulador.")
        self.rotina_anotar("entrar_app")
        return True

    def colar_da_conta(self, c, chave):
        if self.gravacao:
            self.conta_gravando = c["email"]  # o 🔑 Código da gravação já sabe de qual e-mail é
        self.colar(c[chave], c["email"] if chave == "email" else "senha")
        self.rotina_anotar("colar_" + chave)

    # --- gravações com botões do painel: o ● Gravar nova também anota os botões clicados (login, Gerenciador)

    NOMES_ROTINA = NOMES_ACAO

    def rotina_anotar(self, acao, **extra):
        if self.gravacao and not self.rotina_exec:
            self.gravou({"acao": acao, **extra}, time.monotonic())
            self.atualizar_faixa_rotina()

    def gravacoes_com_conta(self):
        """[(pasta, nome)] das gravações que fazem login etc.: viram botões ⚡ em cada conta."""
        achadas = []
        for pasta, nomes in listar_gravacoes():
            for nome in nomes:
                try:
                    passos = ler_passos(arquivo_gravacao(pasta, nome))
                except (OSError, ValueError):
                    continue
                if any(x.get("acao") in ACOES_DA_CONTA for x in passos):
                    achadas.append((pasta, nome))
        return achadas

    def escolher_conta_para(self, pasta, nome, passos):
        if not any(x.get("acao") in ACOES_DA_CONTA for x in passos):
            return self.rodar_gravacao(pasta, nome, None)  # só Gerenciador/toques: não precisa de conta
        contas = self.cfg.get("contas") or []
        if not contas:
            return self.status("Guarde uma conta na aba Contas antes.", "erro")
        m = self.p.novo_menu()
        m.add_command(label=f"▶▶ Fazer em todas as contas, uma por vez ({len(contas)})…",
                      command=lambda: self.dialogo_fila(pasta, nome))
        m.add_separator()
        m.add_command(label=f"Fazer \"{nome}\" com qual conta?", state="disabled")
        for c in contas:
            m.add_command(label=c["email"], command=lambda c=c: self.rodar_gravacao(pasta, nome, c))
        m.tk_popup(self.win.winfo_pointerx(), self.win.winfo_pointery())

    def rodar_gravacao(self, pasta, nome, c, da_fila=False):
        """Faz a gravação passo a passo: os toques pelo adb, os botões do painel com a conta `c`,
        esperando cada um terminar (o login entrar, o Gerenciador chegar aos formulários)."""
        if self.rotina_exec or self.repetindo or (self.fila and not da_fila):
            return self.status("Já tem uma gravação rodando. Espere ou clique em ■ Parar.", "erro")
        if self.gravacao:
            return self.status("Conclua ou cancele a gravação antes.", "erro")
        passos = self.ler(pasta, nome)
        if not passos:
            return
        partes = []  # ("toques", [passos]) ou ("acao", passo)
        for x in passos:
            if x.get("texto") is True:
                continue
            if "acao" in x and x["acao"] != "esperar":  # a pausa vai junto dos toques, no adb
                partes.append(("acao", x))
            elif partes and partes[-1][0] == "toques":
                partes[-1][1].append(x)
            else:
                partes.append(("toques", [x]))
        d = self.p.email_dados  # e-mails que já estavam: o código que chegar depois é o novo
        ignorar = {(m.get("data"), m.get("assunto")) for cx in (d["contas"] if d else [])
                   for m in (cx.get("mensagens") or [])}
        self.rotina_exec = {"nome": nome, "partes": partes, "i": 0, "conta": c, "espera": None,
                            "ignorar": ignorar, "fila": self.fila if da_fila else None}
        self.rotina_proximo()

    def rotina_proximo(self):
        ex = self.rotina_exec
        if not ex:
            return
        c = ex["conta"]
        if ex["i"] >= len(ex["partes"]):
            self.rotina_exec = None
            self.status(f"\"{ex['nome']}\" terminou" + (f" com {c['email']}." if c else "."), "ok")
            self.conta_terminou(ex, True)
            self.atualizar_faixa_rotina()
            return
        tipo, passo = ex["partes"][ex["i"]]
        ex["i"] += 1
        ex["espera"] = None
        if tipo == "toques":
            ex["espera"] = "toques"
            self.p.adb.agendar(self.p.adb.repetir_passos, passo)
        else:
            espera = self.fazer_acao(passo, c, ex)
            if espera is None:  # não deu para fazer: fazer_acao já avisou
                self.rotina_exec = None
                self.conta_terminou(ex, False, f"não deu para fazer {NOMES_ACAO[passo['acao']]}")
            elif isinstance(espera, str):
                ex["espera"] = espera
                limite = {"login": 1200, "gerenciador": 1500, "empresa_form": 300, "proxy": 900,
                          "apps": 2400}.get(espera)
                if limite:  # se o aviso de "terminou" nunca vier, não fica parado para sempre
                    i = ex["i"]
                    self.win.after(limite * 1000, lambda: self.rotina_exec is ex and ex["i"] == i
                                   and ex["espera"] == espera
                                   and self.rotina_evento(espera, False, "demorou demais"))
            else:
                self.win.after(int(espera * 1000), lambda: self.rotina_continuar(ex))
        self.atualizar_faixa_rotina()

    def rotina_continuar(self, ex):
        """Passo agendado: só segue se ainda é a mesma gravação (não foi parada nem trocada por outra)."""
        if self.rotina_exec is ex:
            self.rotina_proximo()

    # --- a mesma gravação em várias contas, uma depois da outra (o "estoque" da aba Contas)

    def escolher_fila(self, widget):
        gravs = self.gravacoes_com_conta()
        if len(gravs) == 1:
            return self.dialogo_fila(*gravs[0])
        m = self.p.novo_menu()
        m.add_command(label="Qual gravação fazer em todas?", state="disabled")
        for pasta, nome in gravs:
            m.add_command(label=nome, command=lambda pasta=pasta, nome=nome: self.dialogo_fila(pasta, nome))
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def dialogo_fila(self, pasta, nome):
        """Escolhe as contas (já vem marcado quem ainda não fez) e roda a gravação em cada uma."""
        p, t = self.p, self.p.t
        contas = [c for c in self.cfg.get("contas") or [] if c.get("email") and c.get("senha")]
        if not contas:
            return self.status("Guarde as contas (com e-mail e senha) na aba Contas antes.", "erro")
        if self.gravacao or self.rotina_exec or self.fila or self.repetindo:
            return self.status("Espere terminar o que está rodando (ou clique em ■ Parar).", "erro")
        d = self.dialogo("Fazer em várias contas")
        tk.Label(d, text=f"\"{nome}\" vai ser feita em cada conta marcada, uma depois da outra. Já vêm "
                 "marcadas as que ainda não fizeram (✓ = já fez). Se uma der problema, pula para a próxima.",
                 font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w", justify="left",
                 wraplength=320).pack(fill="x", pady=(2, 8))
        caixa = tk.Frame(d, bg=t["border"])
        caixa.pack(fill="both", expand=True)
        lb = tk.Listbox(caixa, selectmode="multiple", font=p.fonte(-3), height=min(12, max(4, len(contas))),
                        width=42, bg=t["surface"], fg=t["text"], selectbackground=t["accent"],
                        selectforeground=t["on_accent"], relief="flat", bd=0, highlightthickness=0,
                        activestyle="none", exportselection=False)
        barra = tk.Scrollbar(caixa, command=lb.yview)
        lb.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        lb.pack(side="left", fill="both", expand=True, padx=1, pady=1)
        for k, c in enumerate(contas):
            feita = (c.get("feitas") or {}).get(nome)
            lb.insert("end", f"{'✓ ' if feita else ''}{c['email']}" + (f"  ·  feita {feita[:10]}" if feita else ""))
            if not feita:
                lb.selection_set(k)
        contador = tk.Label(d, text="", font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w")
        contador.pack(fill="x", pady=(6, 0))
        rapidos = tk.Frame(d, bg=t["bg"])
        rapidos.pack(fill="x", pady=(4, 8))
        btn = None

        def atualizar(e=None):
            n = len(lb.curselection())
            contador.configure(text=f"{n} conta{'s' if n != 1 else ''} na fila", fg=t["muted"])
            if btn:
                btn.label.configure(text=f"Começar ({n})" if n else "Começar")

        def marcar(quais):
            lb.selection_clear(0, "end")
            for k, c in enumerate(contas):
                if quais == "todas" or (quais == "faltam" and not (c.get("feitas") or {}).get(nome)):
                    lb.selection_set(k)
            atualizar()
        for rotulo, quais in (("Todas", "todas"), ("Só as que faltam", "faltam"), ("Nenhuma", "")):
            p.botao(rapidos, rotulo, lambda q=quais: marcar(q), fonte=p.fonte(-4), padx=8, pady=2).pack(
                side="left", padx=(0, 6))
        lb.bind("<<ListboxSelect>>", atualizar)

        def comecar():
            escolhidas = [contas[k] for k in lb.curselection()]
            if not escolhidas:
                contador.configure(text="Escolha pelo menos uma conta.", fg=t["erro"])
                return
            d.destroy()
            self.fila = {"pasta": pasta, "nome": nome, "contas": escolhidas, "i": 0, "ok": [], "falhas": []}
            self.fila_seguir(self.fila)

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x")
        p.botao(linha, "Cancelar", d.destroy, "neutro", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 6))
        btn = p.botao(linha, "Começar", comecar, "primario", fonte=p.fonte(0, "bold"), pady=8)
        btn.pack(side="left", fill="x", expand=True)
        atualizar()
        d.bind("<Escape>", lambda e: d.destroy())
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        lb.focus_set()

    def fila_seguir(self, fila):
        if self.fila is not fila:  # parada (■ Parar) ou trocada
            return
        if fila["i"] >= len(fila["contas"]):
            self.fila = None
            n_ok, falhas = len(fila["ok"]), fila["falhas"]
            msg = f"▶▶ \"{fila['nome']}\" terminou: {n_ok} conta{'s' if n_ok != 1 else ''} feita{'s' if n_ok != 1 else ''}"
            if falhas:
                msg += f", {len(falhas)} com problema: " + "; ".join(f"{e} ({m})" for e, m in falhas[:4])
                msg += "…" if len(falhas) > 4 else ""
            self.status(msg + ".", "erro" if falhas else "ok")
            self.construir()
            return
        c = fila["contas"][fila["i"]]
        fila["i"] += 1
        if not any(c is x for x in self.cfg.get("contas") or []):  # apagada no meio do caminho
            fila["falhas"].append((c.get("email", "?"), "a conta foi apagada"))
            return self.win.after(500, lambda: self.fila_seguir(fila))
        self.rodar_gravacao(fila["pasta"], fila["nome"], c, da_fila=True)
        if not self.rotina_exec:  # nem começou (gravação apagada ou com erro): não adianta seguir
            self.fila = None
            self.atualizar_faixa_rotina()

    def conta_terminou(self, ex, ok, motivo=""):
        """Fim da gravação numa conta: marca ✓ na conta e, se for uma fila, vai para a próxima."""
        c = ex.get("conta")
        if ok and c is not None:
            c.setdefault("feitas", {})[ex["nome"]] = time.strftime("%Y-%m-%d %H:%M")
            self.p.salvar()
        fila = ex.get("fila")
        if not fila or self.fila is not fila:
            return
        if ok:
            fila["ok"].append(c["email"] if c else "?")
        else:
            fila["falhas"].append((c["email"] if c else "?", motivo))
        self.status(f"Conta {fila['i']} de {len(fila['contas'])} "
                    + ("pronta." if ok else f"com problema ({motivo}).") + " Indo para a próxima em 10 s…",
                    "ok" if ok else "erro")
        self.win.after(10000, lambda: self.fila_seguir(fila))

    def fazer(self, acao, _lbl=None, **dados):
        """Botão de qualquer aba que faz algo no emulador: faz e, se estiver gravando, anota na gravação."""
        if self.rotina_exec or self.fila:
            return self.status("Espere a gravação que está rodando terminar (ou clique em ■ Parar).", "erro")
        self.rotina_anotar(acao, **dados)
        self.fazer_acao({"acao": acao, **dados}, None, None, lbl=_lbl)

    def _empresa_por_cnpj(self, cnpj):
        empresas = self.cfg.get("empresas") or []
        if not empresas:
            self.status("Falta a empresa na aba Empresa (imagem do CNPJ).", "erro")
            return None
        return next((n for n, e in enumerate(empresas) if cnpj and e.get("cnpj") == cnpj), 0)

    def fazer_acao(self, passo, c, ex, lbl=None):
        """Faz um botão do painel. c: conta do ⚡ (ou None); ex: a gravação rodando (ou None: clique agora).
        Devolve quanto esperar antes do próximo passo: segundos, um evento ("login", "gerenciador",
        "empresa_form", "codigo") ou None se não deu para fazer."""
        acao = passo["acao"]
        if acao in ("entrar_app", "entrar_chrome", "colar_senha") and not c:
            self.status("Esta gravação precisa de uma conta: use o botão ⚡ na conta.", "erro")
            return None
        if acao in ("entrar_app", "entrar_chrome"):
            ok = (self.entrar_pelo_app if acao == "entrar_app" else self.entrar_pelo_chrome)(c)
            return "login" if ok else None
        if acao in ("colar_email", "colar_senha"):
            if c:
                self.colar_da_conta(c, acao[6:])
            elif passo.get("email"):
                self.colar(passo["email"], passo["email"])
            else:
                self.status("Esta gravação precisa de uma conta: use o botão ⚡ na conta.", "erro")
                return None
            return 4
        if acao == "colar_codigo":
            if ex is None:  # clique agora: cola o código da tela
                if passo.get("codigo"):
                    self.colar_codigo(passo["codigo"])
                return 4
            ex.pop("caixinha", None)
            ex.pop("codigo_ok", None)
            email = c["email"] if c else passo.get("email") or None
            self._esperar_codigo(email, ex, time.monotonic() + 180)
            return "codigo"
        if acao == "colar_texto":
            self.colar(passo.get("texto", ""), passo.get("texto", "")[:40], direto=passo.get("direto", False))
            return 4
        if acao == "gerar_senha":
            senha = self.nova_senha()
            if self.cfg.get("aba_direita") == "senhas":
                self.construir()
            self.status(f"Senha nova: {senha}. Clique em Colar para mandar ao emulador.", "ok")
            return 1
        if acao == "colar_senha_nova":
            if not self.cfg["senhas"]:
                self.nova_senha()
            atual = self.cfg["senhas"][0]["senha"]
            self.colar(atual, f"senha {atual}")
            return 4
        if acao == "bio_sortear":
            return 4 if self.p.sortear_bio() else None
        if acao == "bio":
            self.colar_bio(passo.get("frase", ""))
            return 4
        if acao == "foto":
            if not os.path.isfile(os.path.join(DIR_FOTOS, passo.get("nome", ""))):
                self.status(f"A foto {passo.get('nome', '')} não está mais em Cadastro → Fotos.", "erro")
                return None
            self.enviar_foto(passo["nome"], lbl)
            return 6
        if acao == "proxy":
            ok = self.p.trocar_proxy(aleatorio=passo.get("aleatorio", False), renovar=passo.get("renovar", False),
                                     baixar=passo.get("baixar", False))
            return "proxy" if ok else None
        if acao == "proxy_remover":
            self.p.remover_proxy_botao()
            return 4
        if acao in ("limpar_apps", "reinstalar_apps"):
            pacotes = tuple(x for x in passo.get("pacotes") or APPS_RESET if x in APPS_RESET) or APPS_RESET
            ok = self.p.resetar(pacotes, acao == "reinstalar_apps", confirmar=False)
            return "apps" if ok else None
        if acao == "mensagem":
            self.p.enviar_texto(expandir(passo.get("texto", "")), enter=passo.get("enter", False), gravacao=False)
            return 3
        if acao == "botao_colar":
            self.p.botao_colar()
            return 2
        if acao == "botao_enter":
            self.p.botao_enter()
            return 2
        if acao == "curtir":
            if bool(passo.get("ligar", True)) != bool(self.p.auto_id):
                self.p.acionar_acao("curtir")
            return 3
        if acao in ("empresa_preencher", "empresa_galeria", "gerenciador"):
            i = self._empresa_por_cnpj(passo.get("cnpj", ""))
            if i is None:
                return None
            if acao == "empresa_preencher":
                self.preencher_form_empresa(i)
                return "empresa_form"
            if acao == "empresa_galeria":
                self.mandar_cnpj_galeria(i)
                return 6
            self.conectar_gerenciador(i)
            return "gerenciador"
        return 2

    def caixa_tem(self, email):
        """O e-mail está na Caixa de Recebimento (scalefleet)? Aí o código chega sozinho."""
        d = self.p.email_dados
        email = (email or "").strip().lower()
        return bool(email and d and any(str(c.get("email", "")).strip().lower() == email for c in d["contas"]))

    def colar_codigo(self, codigo):
        """Digita o código no campo de código da tela (acha o campo sozinho)."""
        self.p.enviar_texto(codigo, f"código {codigo}", gravacao=False, campo="codigo")
        self.status(f"Colando o código {codigo} no emulador…")

    def _esperar_codigo(self, email, ex, prazo):
        """Replay de "Colar código". E-mail da Caixa de Recebimento (scalefleet): espera o código novo chegar
        e cola sozinho (a caixinha fica aberta para colar à mão se demorar). Outro e-mail (Gmail, Outlook…):
        abre a caixinha na hora; quando a pessoa cola o código, a gravação continua."""
        if self.rotina_exec is not ex or ex.get("codigo_ok"):
            return
        auto = self.caixa_tem(email)
        if not ex.get("caixinha"):
            ex["caixinha"] = True
            self.p.pedir_codigo("app", auto, email or "", ao_enviar=lambda cod: self._codigo_da_caixinha(ex, cod))
        if not auto:
            return  # espera a pessoa colar
        achado = self.p.ultimo_codigo(email, ex["ignorar"])
        if achado:
            ex["codigo_ok"] = True
            codigo = achado[0]
            self.p.fechar_jan_codigo()
            self.colar_codigo(codigo)
            self.win.after(2500, lambda: self.rotina_evento("codigo", True))
            return
        if time.monotonic() > prazo:  # não chegou sozinho: fica só a caixinha (cola à mão)
            return self.status("O código não chegou sozinho em 3 minutos: copie do e-mail e cole na caixinha.",
                               "erro")
        self.status("Esperando o código chegar no e-mail…")
        self.win.after(3000, lambda: self._esperar_codigo(email, ex, prazo))

    def _codigo_da_caixinha(self, ex, codigo):
        if self.rotina_exec is not ex or ex.get("codigo_ok"):
            return
        if not codigo:
            return self.rotina_evento("codigo", False, "a caixinha do código foi fechada sem código")
        ex["codigo_ok"] = True
        self.colar_codigo(codigo)
        self.win.after(2500, lambda: self.rotina_evento("codigo", True))

    def rotina_evento(self, tipo, ok, detalhe=""):
        """Um login, o Gerenciador ou os toques terminaram: segue para o próximo passo ou para."""
        ex = self.rotina_exec
        if not ex or ex.get("espera") != tipo:
            return
        ex["espera"] = None
        if (not ok and tipo == "login" and "verificação de segurança" in (detalhe or "") and ex.get("conta")
                and not ex.get("tentou_chrome")):
            ex["tentou_chrome"] = True  # plano B: no site a verificação abre normal
            self.p.entrando_conta = ""
            self.status("A verificação do TikTok ficou em branco no app: tentando entrar pelo navegador…", "erro")
            if self.entrar_pelo_chrome(ex["conta"]):
                ex["espera"] = "login"
                return
        if ok:
            self.win.after(3000, lambda: self.rotina_continuar(ex))
        else:
            tipo_parte, passo = ex["partes"][ex["i"] - 1]
            nome = "toques" if tipo_parte == "toques" else NOMES_ACAO[passo["acao"]]
            self.rotina_exec = None
            if tipo == "login":
                self.p.entrando_conta = ""  # libera o próximo login
            self.status(f"\"{ex['nome']}\" parou em {nome}: {detalhe}.", "erro")
            self.conta_terminou(ex, False, f"parou em {nome}: {detalhe}")
            self.atualizar_faixa_rotina()

    def parar_rotina(self, manter_status=False):
        self.rotina_exec = None
        self.fila = None
        self.p.adb.parar.set()
        self.atualizar_faixa_rotina()
        if not manter_status:
            self.status("Parado. O que já estava rodando no emulador termina sozinho.")

    def faixa_rotina(self, pai=None):
        """Faixa no topo das abas (e da aba Mensagens, em `pai`) enquanto grava ou roda uma gravação com botões."""
        self.lbl_rotina = None
        if not self.gravacao and not self.rotina_exec and not self.fila:
            return
        p, t, w = self.p, self.p.t, pai or self.win
        faixa = tk.Frame(w, bg=t["surface"], highlightthickness=1, highlightbackground=t["erro"], padx=8, pady=6)
        faixa.pack(fill="x", padx=14, pady=(0, 8))
        self.lbl_rotina = tk.Label(faixa, font=p.fonte(-4, "bold"), bg=t["surface"], fg=t["erro"], anchor="w",
                                   justify="left", wraplength=230)
        self.lbl_rotina.pack(fill="x")
        botoes = tk.Frame(faixa, bg=t["surface"])
        botoes.pack(fill="x", pady=(6, 0))
        if self.rotina_exec or self.fila:
            p.botao(botoes, "■ Parar", self.parar_rotina, fonte=p.fonte(-4), pady=3).pack(fill="x")
        else:
            botoes.columnconfigure((0, 1), weight=1, uniform="r")
            p.botao(botoes, "Concluir", self.concluir, "primario", fonte=p.fonte(-4, "bold"), pady=3).grid(
                row=0, column=0, sticky="ew", padx=(0, 4))
            p.botao(botoes, "Cancelar", self.botao_gravar, fonte=p.fonte(-4), pady=3).grid(
                row=0, column=1, sticky="ew")
            p.botao(botoes, "🔑 Colar código do e-mail", self.codigo_na_gravacao, "primario",
                    fonte=p.fonte(-4, "bold"), pady=3).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        self.atualizar_faixa_rotina()

    def redesenhar_aba(self):
        """Redesenha a aba aberta: Mensagens é do painel principal, as outras são daqui."""
        if self.cfg.get("aba_direita") == "mensagens":
            self.p.construir()
        else:
            self.construir()

    def atualizar_faixa_rotina(self):
        lbl = getattr(self, "lbl_rotina", None)
        precisa = bool(self.gravacao) or bool(self.rotina_exec) or bool(self.fila)
        if not lbl or not lbl.winfo_exists():
            if (precisa or lbl) and self.cfg.get("aba_direita", "gravacoes") != "gravacoes":
                self.redesenhar_aba()
            return
        if not precisa:
            return self.redesenhar_aba()
        if self.rotina_exec:
            ex = self.rotina_exec
            tipo, passo = ex["partes"][max(ex["i"] - 1, 0)]
            agora = "toques no emulador" if tipo == "toques" else NOMES_ACAO[passo["acao"]]
            texto = (f"▶ {ex['nome']}" + (f" com {ex['conta']['email']}" if ex["conta"] else "")
                     + f"\nPasso {max(ex['i'], 1)} de {len(ex['partes'])}: {agora}")
            if self.fila:
                texto = f"Conta {self.fila['i']} de {len(self.fila['contas'])} · " + texto
        elif self.fila:
            f = self.fila
            texto = (f"▶▶ {f['nome']}: indo para a próxima conta… ({len(f['ok'])} feitas, "
                     f"{len(f['falhas'])} com problema, faltam {len(f['contas']) - f['i']})")
        else:
            feitos = descrever_passos(self.gravacao.passos)
            texto = "● Gravando: " + (feitos or "toques no emulador e botões do painel (▶ Pelo app, ⇄ Gerenciador…)")
        lbl.configure(text=texto)

    def cartao_login(self, pai, i, c):
        p, t = self.p, self.p.t
        borda = tk.Frame(pai, bg=t["border"])
        borda.pack(fill="x", pady=(0, 8))
        corpo = tk.Frame(borda, bg=t["surface"], padx=10, pady=8)
        corpo.pack(fill="both", padx=1, pady=1)
        topo = tk.Frame(corpo, bg=t["surface"])
        topo.pack(fill="x")
        quando = tk.Label(topo, text=c.get("quando", "")[:10], font=p.fonte(-6), bg=t["surface"], fg=t["muted"])
        quando.pack(side="right", anchor="n")
        onde = tk.Label(topo, text=c.get("onde") or "Conta", font=p.fonte(-2, "bold"), bg=t["surface"],
                        fg=t["text"], anchor="w")
        onde.pack(fill="x")
        email = tk.Label(corpo, text=c["email"], font=p.fonte(-3), bg=t["surface"], fg=t["text"], anchor="w",
                         justify="left", wraplength=200)
        email.pack(fill="x", pady=(2, 0))
        self.descricoes.append(email)
        if self.email_descartavel(c["email"]):
            tk.Label(corpo, text="⚠ e-mail descartável: o TikTok pede uma verificação que fica em tela branca "
                                 "no emulador. Use Gmail ou Hotmail.", font=p.fonte(-6), bg=t["surface"],
                     fg=t["erro"], anchor="w", justify="left", wraplength=200).pack(fill="x")
        if c.get("nascimento"):
            tk.Label(corpo, text=f"nascimento {c['nascimento']}", font=p.fonte(-6), bg=t["surface"],
                     fg=t["muted"], anchor="w").pack(fill="x")
        linha = tk.Frame(corpo, bg=t["surface"])
        linha.pack(fill="x")
        visivel = i in self.senhas_visiveis
        senha = tk.Label(linha, text=c["senha"] if visivel else "•" * len(c["senha"]), font=p.fonte(-3),
                         bg=t["surface"], fg=t["muted"], anchor="w")
        senha.pack(side="left")
        olho = tk.Label(linha, text="ver / esconder", font=p.fonte(-6), bg=t["surface"], fg=t["accent"],
                        cursor="hand2")
        olho.pack(side="right")
        olho.bind("<Button-1>", lambda e: self.alternar_senha_visivel(i, senha, c["senha"]))
        botoes = tk.Frame(corpo, bg=t["surface"])
        botoes.pack(fill="x", pady=(6, 0))
        botoes.columnconfigure((0, 1), weight=1, uniform="b")
        p.botao(botoes, "Colar e-mail", lambda: self.colar_da_conta(c, "email"), "primario",
                fonte=p.fonte(-4, "bold"), pady=4, padx=4).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        p.botao(botoes, "Colar senha", lambda: self.colar_da_conta(c, "senha"), "primario",
                fonte=p.fonte(-4, "bold"), pady=4, padx=4).grid(row=0, column=1, sticky="ew")
        p.botao(botoes, "▶ Pelo navegador", lambda: self.entrar_pelo_chrome(c), "primario",
                fonte=p.fonte(-4, "bold"), pady=4, padx=4).grid(row=1, column=0, sticky="ew", padx=(0, 4),
                                                                 pady=(4, 0))
        p.botao(botoes, "Pelo app", lambda: self.entrar_pelo_app(c), "neutro",
                fonte=p.fonte(-4, "bold"), pady=4, padx=4).grid(row=1, column=1, sticky="ew", pady=(4, 0))
        p.botao(botoes, "→ Caixinhas", lambda: self._enviar_conta_para_caixinhas(c), "neutro",
                fonte=p.fonte(-4, "bold"), pady=4, padx=4).grid(row=2, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        if not self.gravacao:  # um botão ⚡ por gravação que faz login etc.: faz tudo com esta conta
            for k, (pasta, nome) in enumerate(getattr(self, "_grav_conta", [])[:3]):
                feita = nome in (c.get("feitas") or {})
                p.botao(botoes, f"⚡ {nome}" + ("  ✓ feita" if feita else ""),
                        lambda pasta=pasta, nome=nome: self.rodar_gravacao(pasta, nome, c),
                        "primario", fonte=p.fonte(-4, "bold"), pady=5, padx=4).grid(
                    row=3 + k, column=0, columnspan=2, sticky="ew", pady=(4, 0))
        for wdg in (corpo, topo, onde, quando, email, linha, senha):
            wdg.bind("<Button-3>", lambda e: self.menu_login(e, i))

    def menu_contas(self, widget):
        m = self.p.novo_menu()
        if self.assist:
            m.add_command(label="Fechar o assistente", command=self.assistente_concluir)
        else:
            m.add_command(label="Criar conta passo a passo", command=self.assistente_iniciar)
        m.add_command(label="Guardar conta pronta…", command=self.editar_conta)
        m.add_command(label="Guardar várias de uma vez…", command=self.importar_contas)
        m.add_command(label="Excluir contas…", command=self.excluir_contas)
        m.add_separator()
        self.var_achar = tk.BooleanVar(value=self.cfg.get("achar_campos", True))
        self.var_avancar = tk.BooleanVar(value=self.cfg.get("avancar_sozinho", True))
        m.add_checkbutton(label="Achar o campo sozinho antes de colar", variable=self.var_achar,
                          command=lambda: self.alternar_config("achar_campos"))
        m.add_checkbutton(label="Tocar em Continue/Next depois de colar", variable=self.var_avancar,
                          command=lambda: self.alternar_config("avancar_sozinho"))
        self.var_perfil = tk.BooleanVar(value=self.cfg.get("perfil_automatico", True))
        m.add_checkbutton(label="Pôr bio e foto sozinho em Editar perfil", variable=self.var_perfil,
                          command=lambda: self.alternar_config("perfil_automatico"))
        self.menu_teclas(m)
        m.add_separator()
        m.add_command(label="Esconder este painel", command=self.p.esconder_gravacoes)
        self.popup(m, widget)

    @staticmethod
    def dominio_de(email):
        """"gmail.com" de "fulano@gmail.com" ("sem e-mail" se não houver @)."""
        return email.rsplit("@", 1)[1].strip().lower() if "@" in email else "sem e-mail"

    # Domínios de e-mail temporário: o TikTok desconfia deles e pede a verificação de
    # "login suspeito", que não abre no emulador (fica em tela branca).
    DESCARTAVEIS = ("maildrop", "temp-mail", "tempmail", "tmpmail", "10minutemail", "guerrillamail",
                    "mailinator", "yopmail", "sharklasers", "dispostable", "throwawaymail", "getnada",
                    "mohmal", "emailondeck", "trashmail", "fakemail", "mail.tm", "mailnesia", "moakt")

    @classmethod
    def email_descartavel(cls, email):
        dominio = cls.dominio_de(email)
        return any(d in dominio for d in cls.DESCARTAVEIS)

    def filtrar_dominio(self, dominio):
        self.cfg["contas_dominio"] = dominio
        self.p.salvar()
        self.construir()

    def construir_contas(self):
        if self.assist:
            return self.construir_assistente()
        p, t, w = self.p, self.p.t, self.win
        contas = self.cfg["contas"]
        n = len(contas)
        sub = self.subtitulo(f"E-mail e senha de cada conta · {n} guardada{'s' if n != 1 else ''}")
        tk.Label(w, text="💡 Use \"Pelo navegador\" para entrar sem tela branca — "
                 "ele faz o login pelo site e depois abre o app.",
                 font=p.fonte(-5), bg=t["bg"], fg=t["muted"], anchor="w", wraplength=500,
                 justify="left").pack(fill="x", padx=16, pady=(0, 4))
        self.faixa_rotina()
        self._grav_conta = self.gravacoes_com_conta()
        self.rodape_status()
        acoes = tk.Frame(w, bg=t["bg"])
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        tecla = self.nome_tecla_acao("assistente")
        if self._grav_conta and contas and not self.gravacao and not self.rotina_exec and not self.fila:
            todas = p.botao(acoes, "▶▶ Fazer a gravação em todas as contas", lambda: self.escolher_fila(todas),
                            "primario", fonte=p.fonte(-1, "bold"), pady=8)
            todas.pack(fill="x", pady=(0, 6))
        p.botao(acoes, "Criar conta nova" + (f"  ({tecla})" if tecla else ""), self.assistente_iniciar,
                "primario", fonte=p.fonte(-1, "bold"), pady=8).pack(fill="x")
        linha2 = tk.Frame(acoes, bg=t["bg"])
        linha2.pack(fill="x", pady=(6, 0))
        linha2.columnconfigure((0, 1), weight=1, uniform="c")
        p.botao(linha2, "+ Guardar conta", self.editar_conta, fonte=p.fonte(-3), pady=4).grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        p.botao(linha2, "🗑 Excluir…", self.excluir_contas, fonte=p.fonte(-3), pady=4).grid(
            row=0, column=1, sticky="ew")
        p.botao(linha2, "📋 Guardar várias de uma vez", self.importar_contas,
                fonte=p.fonte(-3), pady=4).grid(row=1, column=0, columnspan=2, sticky="ew", pady=(6, 0))
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")
        # Separadas pelo fim do e-mail (gmail.com, outlook.com...): um botão por grupo.
        dominios = {}
        for c in contas:
            dominios.setdefault(self.dominio_de(c.get("email", "")), 0)
            dominios[self.dominio_de(c.get("email", ""))] += 1
        filtro = self.cfg.get("contas_dominio") or ""
        if filtro not in dominios:
            filtro = ""
        if len(dominios) > 1:
            grupos = tk.Frame(w, bg=t["bg"])
            grupos.pack(fill="x", padx=14, pady=(0, 6))
            grupos.columnconfigure((0, 1), weight=1, uniform="d")
            opcoes = [("", f"Todas ({n})")] + [(d, f"{d if len(d) <= 15 else d[:13] + '…'} ({q})") for d, q in sorted(dominios.items())]
            for k, (d, rotulo) in enumerate(opcoes):
                p.botao(grupos, rotulo, lambda d=d: self.filtrar_dominio(d),
                        "primario" if d == filtro else "neutro",
                        fonte=p.fonte(-4, "bold" if d == filtro else "normal"),
                        pady=3, padx=4).grid(row=k // 2, column=k % 2, sticky="ew", padx=(0, 4), pady=(0, 4))
        lista = p.lista_rolavel(w, self.ajuste_largura(sub, 60))
        if not contas:
            self.estado_vazio(lista, "Nenhuma conta ainda", "Depois de criar uma conta, clique em + Guardar conta.")
        p.em_lotes(lista, [(i, c) for i, c in enumerate(contas)
                           if not filtro or self.dominio_de(c.get("email", "")) == filtro],
                   lambda pai, ic: self.cartao_login(pai, *ic), primeiros=4, lote=1)
        teclas = self.resumo_teclas()
        self.nota_rodape(lista, (f"Teclas: {teclas}. " if teclas else "") +
                         "Ficam guardadas só neste PC, no textos.json, sem proteção: não mande esse arquivo "
                         "para ninguém. Botão direito numa conta: copiar, editar ou apagar.")
        self.status(self.status_txt, self.status_tipo)

    # --- teclas das ações

    def nome_tecla_acao(self, acao):
        a = (self.cfg.get("atalhos_acoes") or {}).get(acao)
        return a["nome"] if a else ""

    def resumo_teclas(self):
        curtos = {"assistente": "próximo passo", "codigo": "código", "senha": "senha", "email": "e-mail", "bio": "bio",
                  "curtir": "curtir auto"}
        return " · ".join(f"{self.nome_tecla_acao(k)} {curtos[k]}" for k, _ in ACOES if self.nome_tecla_acao(k))

    def menu_teclas(self, m):
        """Acrescenta ao menu ⋯ o submenu das teclas das ações."""
        sub = self.p.novo_menu()
        for k, nome in ACOES:
            tecla = self.nome_tecla_acao(k) or "sem tecla"
            sub.add_command(label=f"{nome}: {tecla}", command=lambda k=k: self.editar_tecla_acao(k))
        m.add_cascade(label="Teclas de atalho", menu=sub)

    def editar_tecla_acao(self, acao):
        p, t = self.p, self.p.t
        chave = ("acao", acao)
        atalho, capturando = [(self.cfg.get("atalhos_acoes") or {}).get(acao)], [False]
        d = self.dialogo("Tecla de atalho")
        tk.Label(d, text=NOMES_ACOES[acao], font=p.fonte(-3), bg=t["bg"], fg=t["muted"], anchor="w",
                 justify="left", wraplength=300).pack(fill="x", pady=(2, 10))
        linha_tecla = tk.Frame(d, bg=t["bg"])
        linha_tecla.pack(fill="x")
        btn = p.botao(linha_tecla, "", lambda: iniciar(), "neutro", fonte=p.fonte(-2, "bold"), padx=12, pady=4)
        btn.pack(side="left")
        p.botao(linha_tecla, "Nenhuma", lambda: limpar(), "icone", fonte=p.fonte(-4), padx=6, pady=4).pack(
            side="left", padx=(4, 0))
        aviso = tk.Label(d, text="", font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w", justify="left",
                         wraplength=300)
        aviso.pack(fill="x", pady=(4, 10))

        def mostrar():
            btn.label.configure(text=atalho[0]["nome"] if atalho[0] else "Clique para escolher")

        def iniciar():
            capturando[0] = True
            p.parar_atalhos()  # senão a própria tecla dispararia o que ela faz hoje
            btn.label.configure(text="Aperte a tecla…")
            aviso.configure(text="Aperte a tecla ou combinação (ex.: F9, Num 1, Ctrl+1). Esc cancela.", fg=t["muted"])
            d.focus_force()

        def terminar():
            capturando[0] = False
            p.registrar_atalhos()
            mostrar()

        def limpar():
            atalho[0] = None
            aviso.configure(text="Vai ficar sem tecla.", fg=t["muted"])
            if capturando[0]:
                terminar()
            mostrar()

        def tecla(e):
            if not capturando[0]:
                return None
            if e.keysym == "Escape":
                aviso.configure(text="")
                terminar()
                return "break"
            novo, erro = atalho_do_evento(e)
            if erro:
                aviso.configure(text=erro, fg=t["erro"])
            elif novo:
                atalho[0] = novo
                dono = p.dono_atalho(novo["nome"], exceto=chave)
                aviso.configure(fg=t["muted"], text=(
                    f"{novo['nome']} estava {p.descrever_dono(dono)}. Ao salvar, ela fica sem tecla."
                    if dono else f"Tecla escolhida: {novo['nome']}."))
                terminar()
            return "break"

        def ao_fechar(e):
            if e.widget is d and capturando[0]:
                capturando[0] = False
                p.registrar_atalhos()

        def salvar(e=None):
            if capturando[0] and e is not None:
                return tecla(e)
            if atalho[0]:
                dono = p.dono_atalho(atalho[0]["nome"], exceto=chave)
                if dono:
                    p.tirar_atalho(dono)
                self.cfg["atalhos_acoes"][acao] = atalho[0]
            else:
                self.cfg["atalhos_acoes"].pop(acao, None)
            d.destroy()
            p.aplicar()
            self.construir()
            self.status(f"{atalho[0]['nome']}: {NOMES_ACOES[acao].lower()}." if atalho[0]
                        else "Ficou sem tecla.", "ok")
            return "break"

        def esc(e):
            if capturando[0]:
                return tecla(e)
            d.destroy()
            return "break"

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x", pady=(4, 0))
        p.botao(linha, "Cancelar", d.destroy, "neutro", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 6))
        p.botao(linha, "Salvar", salvar, "primario", fonte=p.fonte(0, "bold"), pady=8).pack(
            side="left", fill="x", expand=True)
        mostrar()
        d.bind("<KeyPress>", tecla)
        d.bind("<Destroy>", ao_fechar)
        d.bind("<Return>", salvar)
        d.bind("<Escape>", esc)
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        d.after(150, iniciar if not atalho[0] else (lambda: None))
        return d

    # --- assistente de criar conta (passo a passo, uma tecla por passo)

    PASSOS_CONTA = (("data", "Data de nascimento"), ("email", "E-mail"), ("codigo", "Código do e-mail"),
                    ("senha", "Senha"), ("bio", "Bio"), ("foto", "Foto de perfil"))

    @staticmethod
    def data_nova():
        """Data de nascimento sorteada: maior de idade (19 a 32 anos), dia até 28 para valer em todo mês."""
        r = secrets.SystemRandom()
        return r.randint(1, 28), r.randint(1, 12), int(time.strftime("%Y")) - r.randint(19, 32)

    def foto_livre(self, depois=None):
        """Próxima foto do banco que ainda não foi usada. Se todas já foram, desenha uma nova
        (com o Pillow), para nenhuma conta repetir a foto de outra."""
        fotos = listar_fotos()
        livres = [f for f in fotos if f not in self.cfg["fotos_usadas"]]
        if (not livres or (depois in livres and len(livres) == 1)) and Image is not None:
            try:
                return gerar_fotos(1)[0]
            except Exception:
                registrar("ERRO ao gerar foto", sys.exc_info())
        if not fotos:
            return None
        livres = livres or fotos
        if depois in livres and len(livres) > 1:
            return livres[(livres.index(depois) + 1) % len(livres)]
        return livres[0]

    def bio_nova(self, evitar=None):
        bios = bios_de(self.cfg)
        return secrets.choice([b for b in bios if b not in (evitar, self.p.ultima_bio)] or bios) if bios else ""

    def assistente_iniciar(self):
        d = self.p.email_dados
        ja_estavam = {(m.get("data"), m.get("assunto")) for c in (d["contas"] if d else [])
                      for m in (c.get("mensagens") or [])}
        com_conta = {c["email"] for c in self.cfg["contas"]}
        livres = [c["email"] for c in self.emails_visiveis() if c.get("email") and c["email"] not in com_conta]
        self.assist = {"passo": self.PASSOS_CONTA[0][0], "feitos": [], "pulados": [],
                       "email": livres[0] if livres else "",
                       "senha": self.nova_senha(), "onde": "TikTok", "conta": None,
                       "ignorar": ja_estavam if d else None, "codigo": "", "bio": self.bio_nova(),
                       "foto": self.foto_livre(), "data": self.data_nova()}
        self.cfg["aba_direita"] = "contas"
        tecla = self.nome_tecla_acao("assistente")
        onde = "Abra a tela de data de nascimento do cadastro"
        self.status_txt, self.status_tipo = (
            f"{onde} e aperte {tecla} (ou o botão azul)." if tecla else f"{onde} e clique no botão azul."), "info"
        self.construir()

    def assistente_tecla(self):
        """A tecla do assistente: começa, ou faz o passo destacado."""
        if self.cfg.get("aba_direita") != "contas":
            self.cfg["aba_direita"] = "contas"
            self.construir()
        if not self.assist:
            self.assistente_iniciar()
        elif self.assist["passo"] == "fim":
            self.assistente_concluir()
        else:
            self.assistente_fazer(self.assist["passo"])

    def assistente_guardar(self):
        """Guarda (ou atualiza) a conta assim que tiver e-mail e senha."""
        a = self.assist
        if not (a["email"] and a["senha"]):
            return
        contas = self.cfg["contas"]
        conta = a["conta"]
        if conta is None or not any(c is conta for c in contas):
            conta = a["conta"] = {"email": "", "senha": "", "onde": "", "quando": time.strftime("%d/%m/%Y %H:%M")}
            contas.insert(0, conta)
            self.senhas_visiveis.clear()
        conta.update(email=a["email"], senha=a["senha"], onde=a["onde"])
        if "data" in a["feitos"]:
            conta["nascimento"] = data_ingles(*a["data"])
        self.p.salvar()

    def assistente_fazer(self, passo):
        a = self.assist
        if self.gravacao:
            self.status("Termine ou cancele a gravação antes.", "erro")
            return
        if passo == "data":
            dia, mes, ano = a["data"]
            self.p.adb.agendar(self.p.adb.por_data, dia, mes, ano, self.cfg.get("avancar_sozinho", True))
            self.status(f"Pondo a data {data_ingles(dia, mes, ano)}… não mexa no emulador.")
        elif passo == "email":
            if not a["email"].strip():
                self.status("Escolha ou escreva o e-mail primeiro.", "erro")
                return
            a["email"] = a["email"].strip()
            self.colar_campo(a["email"], a["email"], "email")
            self.assistente_guardar()
        elif passo == "senha":
            self.colar_campo(a["senha"], "senha", "senha")
            self.assistente_guardar()
        elif passo == "codigo":
            achado = self.p.ultimo_codigo(a["email"] or None, a["ignorar"])
            if not achado:
                self.atualizar_emails()
                self.status(f"O código ainda não chegou em {a['email'] or 'nenhum e-mail'}. "
                            "Espere o e-mail e tente de novo.", "erro")
                return
            a["codigo"] = achado[0]
            self.colar_campo(achado[0], f"código {achado[0]}", "codigo")
        elif passo == "bio":
            if not a["bio"]:
                self.status("Não há frases de bio (Cadastro → Bio).", "erro")
                return
            if self.cfg.get("perfil_automatico", True):
                self.p.ultima_bio = a["bio"]
                self.p.copiar(a["bio"])
                atraso = max(0, int(self.cfg.get("atraso_colar_ms", 400))) / 1000
                self.p.adb.agendar(self.p.adb.perfil_bio, a["bio"], atraso)
                self.status("Colocando a bio no perfil… não mexa no emulador.")
            else:
                self.p.colar_bio(a["bio"], campo="bio", avancar=self.cfg.get("avancar_sozinho", True))
                self.status(f"Procurando o campo da bio e colando: {a['bio']}")
        elif passo == "foto":
            if not a["foto"]:
                self.status("Não há fotos no banco. Adicione em Cadastro → Fotos ou pule este passo.", "erro")
                return
            if self.cfg.get("perfil_automatico", True):
                caminho = os.path.join(DIR_FOTOS, a["foto"])
                if not os.path.isfile(caminho):
                    self.status("A foto escolhida não existe mais. Clique em Outra foto.", "erro")
                    return
                self.cfg["fotos_usadas"][a["foto"]] = time.strftime("%d/%m %H:%M")
                self.p.salvar()
                self.p.adb.agendar(self.p.adb.perfil_foto, caminho)
                self.status("Trocando a foto do perfil… não mexa no emulador.")
            else:
                self.enviar_foto(a["foto"])
        self.assistente_marcar(passo, "feitos")

    def colar_campo(self, texto, resumo, campo):
        """Assistente: acha o campo na tela, cola e (se ligado) toca em Continue/Next."""
        self.p.enviar_texto(texto, resumo, gravacao=False, campo=campo,
                            avancar=self.cfg.get("avancar_sozinho", True))
        self.status(f"Procurando o campo e colando: {resumo}" if self.cfg.get("achar_campos", True)
                    else f"Colando no campo em foco: {resumo}")

    def alternar_config(self, chave):
        self.cfg[chave] = not self.cfg.get(chave, True)
        self.p.salvar()
        self.construir()

    def assistente_marcar(self, passo, lista):
        a = self.assist
        for l in ("feitos", "pulados"):
            if passo in a[l]:
                a[l].remove(passo)
        a[lista].append(passo)
        ordem = [k for k, _ in self.PASSOS_CONTA]
        resto = [k for k in ordem[ordem.index(passo) + 1:] + ordem[:ordem.index(passo)]
                 if k not in a["feitos"] and k not in a["pulados"]]
        a["passo"] = resto[0] if resto else "fim"
        if lista == "pulados" or a["passo"] == "fim":
            self.status_txt, self.status_tipo = ("Tudo feito. Clique em Concluir.", "ok") if a["passo"] == "fim" \
                else ("Passo pulado.", "info")
        self.construir()

    def assistente_falhou(self, passo):
        """O passo não colou (campo não achado): volta para ele."""
        a = self.assist
        if a and passo in a["feitos"]:
            a["feitos"].remove(passo)
            a["passo"] = passo
            if self.cfg.get("aba_direita") == "contas":
                self.construir()

    def assistente_ir(self, passo):
        self.assist["passo"] = passo
        self.construir()

    def assistente_concluir(self):
        a = self.assist
        self.assistente_guardar()
        self.assist = None
        self.construir()
        if a["conta"] is not None:
            self.status(f"Conta guardada: {a['email']}.", "ok")
        else:
            self.status("Assistente fechado.")

    def construir_assistente(self):
        p, t, w = self.p, self.p.t, self.win
        a = self.assist
        tecla = self.nome_tecla_acao("assistente")
        achar, avancar = self.cfg.get("achar_campos", True), self.cfg.get("avancar_sozinho", True)
        sub = self.subtitulo("Criar conta passo a passo · " + (
            f"{tecla} faz o passo destacado" if tecla else "o botão azul faz o passo destacado") + ". " + (
            ("Acha o campo sozinho" + (" e toca em Continue." if avancar else ".")) if achar
            else "Toque antes no campo certo do app."))
        self.rodape_status()
        acoes = tk.Frame(w, bg=t["bg"])
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        acoes.columnconfigure((0, 1), weight=1, uniform="a")
        fim = a["passo"] == "fim"
        p.botao(acoes, "Fechar", self.assistente_concluir, fonte=p.fonte(-2), pady=8).grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        p.botao(acoes, "Concluir", self.assistente_concluir, "primario" if fim else "neutro",
                fonte=p.fonte(-1, "bold"), pady=8).grid(row=0, column=1, sticky="ew")
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")
        lista = p.lista_rolavel(w, self.ajuste_largura(sub, 60))
        for n, (chave, nome) in enumerate(self.PASSOS_CONTA, 1):
            self.passo_assistente(lista, n, chave, nome)
        if fim:
            tk.Label(lista, text="Tudo feito! Clique em Concluir." if a["conta"] is not None else
                     "Passos terminados. Clique em Concluir.", font=p.fonte(-1, "bold"), bg=t["bg"], fg=t["ok"],
                     anchor="w").pack(fill="x", pady=(4, 0))
        self.nota_rodape(lista, "A conta é guardada sozinha na aba Contas assim que tiver e-mail e senha. "
                         "Clique no nome de um passo para voltar nele. O assistente não roda a gravação em uso. "
                         "⋯ liga e desliga achar o campo e tocar em Continue.")
        self.status(self.status_txt, self.status_tipo)

    def passo_assistente(self, pai, n, chave, nome):
        p, t = self.p, self.p.t
        a = self.assist
        atual = a["passo"] == chave
        feito, pulado = chave in a["feitos"], chave in a["pulados"]
        borda = tk.Frame(pai, bg=t["accent"] if atual else t["border"])
        borda.pack(fill="x", pady=(0, 6))
        corpo = tk.Frame(borda, bg=t["surface"], padx=10, pady=8 if atual else 5)
        corpo.pack(fill="both", padx=2 if atual else 1, pady=2 if atual else 1)
        topo = tk.Frame(corpo, bg=t["surface"], cursor="hand2")
        topo.pack(fill="x")
        titulo = tk.Label(topo, text=f"✓ {nome}" if feito else f"{n}. {nome}", font=p.fonte(-2 if atual else -3, "bold"), bg=t["surface"],
                          fg=t["ok"] if feito and not atual else t["text"], anchor="w", cursor="hand2")
        titulo.pack(side="left")
        if pulado:
            tk.Label(topo, text="pulado", font=p.fonte(-6), bg=t["surface"], fg=t["muted"]).pack(side="right")
        if not atual:
            resumo = {"email": a["email"], "senha": a["senha"] if feito else "", "codigo": a["codigo"],
                      "bio": a["bio"] if feito else "", "foto": a["foto"] if feito else "",
                      "data": data_ingles(*a["data"])}[chave]
            if resumo:
                r = tk.Label(corpo, text=resumo, font=p.fonte(-5), bg=t["surface"], fg=t["muted"], anchor="w",
                             justify="left", wraplength=200)
                r.pack(fill="x")
                self.descricoes.append(r)
            for wdg in (topo, titulo):
                wdg.bind("<Button-1>", lambda e: self.assistente_ir(chave))
            return
        principal, secundario = None, None
        if chave == "data":
            tk.Label(corpo, text=data_ingles(*a["data"]), font=p.fonte(3, "bold"), bg=t["surface"],
                     fg=t["text"], anchor="w").pack(fill="x", pady=(2, 2))
            dica = tk.Label(corpo, text="O painel gira a roleta de dia, mês e ano da tela de aniversário. "
                            "Se não der, ponha esta data à mão.", font=p.fonte(-6), bg=t["surface"],
                            fg=t["muted"], anchor="w", justify="left", wraplength=200)
            dica.pack(fill="x", pady=(0, 6))
            self.descricoes.append(dica)

            def outra_data():
                a["data"] = self.data_nova()
                self.construir()
            principal = ("Pôr data", lambda: self.assistente_fazer("data"))
            secundario = ("Outra data", outra_data)
        elif chave == "email":
            self.campo_email_assistente(corpo)
            principal = ("Colar e-mail", lambda: self.assistente_fazer("email"))
        elif chave == "senha":
            tk.Label(corpo, text=a["senha"], font=p.fonte(3, "bold"), bg=t["surface"], fg=t["text"],
                     anchor="w").pack(fill="x", pady=(2, 6))

            def outra_senha():
                a["senha"] = self.nova_senha()
                if a["conta"] is not None:
                    self.assistente_guardar()
                self.construir()
            principal = ("Colar senha", lambda: self.assistente_fazer("senha"))
            secundario = ("Gerar outra", outra_senha)
        elif chave == "codigo":
            achado = self.p.ultimo_codigo(a["email"] or None, a["ignorar"])
            if achado:
                tk.Label(corpo, text=achado[0], font=p.fonte(4, "bold"), bg=t["surface"], fg=t["text"],
                         anchor="w").pack(fill="x", pady=(2, 6))
                principal = (f"Colar {achado[0]}", lambda: self.assistente_fazer("codigo"))
            else:
                msg = (f"Esperando o e-mail com o código chegar em {a['email']}…" if self.p.email_dados else
                       "A aba E-mails não está conectada: o código não vai aparecer aqui.")
                lbl = tk.Label(corpo, text=msg, font=p.fonte(-4), bg=t["surface"], fg=t["muted"], anchor="w",
                               justify="left", wraplength=200)
                lbl.pack(fill="x", pady=(2, 6))
                self.descricoes.append(lbl)
                principal = ("Colar código", lambda: self.assistente_fazer("codigo"))
                secundario = ("Ver e-mails agora", self.atualizar_emails)
        elif chave == "bio":
            lbl = tk.Label(corpo, text=a["bio"] or "(sem frases em Cadastro → Bio)", font=p.fonte(-1), bg=t["surface"],
                           fg=t["text"], anchor="w", justify="left", wraplength=200)
            lbl.pack(fill="x", pady=(2, 6))
            self.descricoes.append(lbl)

            def outra_bio():
                a["bio"] = self.bio_nova(a["bio"])
                self.construir()
            auto = self.cfg.get("perfil_automatico", True)
            if auto:
                dica = tk.Label(corpo, text="O painel abre Editar perfil, escreve a bio e salva. Faça depois que "
                                "a conta estiver criada.", font=p.fonte(-6), bg=t["surface"], fg=t["muted"],
                                anchor="w", justify="left", wraplength=200)
                dica.pack(fill="x", pady=(0, 6))
                self.descricoes.append(dica)
            principal = ("Pôr bio no perfil" if auto else "Colar bio", lambda: self.assistente_fazer("bio"))
            secundario = ("Outra frase", outra_bio)
        elif chave == "foto":
            if a["foto"]:
                img = self.miniatura_de(os.path.join(DIR_FOTOS, a["foto"]))
                if img:
                    tk.Label(corpo, image=img, bg=t["border"], bd=0, padx=1, pady=1).pack(anchor="w", pady=(2, 2))
                tk.Label(corpo, text=a["foto"], font=p.fonte(-6), bg=t["surface"], fg=t["muted"], anchor="w").pack(
                    fill="x", pady=(0, 6))
            else:
                tk.Label(corpo, text="Nenhuma foto no banco (Cadastro → Fotos).", font=p.fonte(-4), bg=t["surface"],
                         fg=t["muted"], anchor="w").pack(fill="x", pady=(2, 6))

            def outra_foto():
                a["foto"] = self.foto_livre(a["foto"])
                self.construir()
            auto = self.cfg.get("perfil_automatico", True)
            principal = ("Pôr foto no perfil" if auto else "Mandar foto", lambda: self.assistente_fazer("foto"))
            secundario = ("Outra foto", outra_foto) if a["foto"] else None
        botoes = tk.Frame(corpo, bg=t["surface"])
        botoes.pack(fill="x")
        botoes.columnconfigure((0, 1), weight=1, uniform="b")
        tecla = self.nome_tecla_acao("assistente")
        p.botao(botoes, principal[0] + (f"  ({tecla})" if tecla else ""), principal[1], "primario",
                fonte=p.fonte(-3, "bold"), pady=6, padx=4).grid(row=0, column=0, columnspan=2, sticky="ew")
        if secundario:
            p.botao(botoes, secundario[0], secundario[1], fonte=p.fonte(-4), pady=4, padx=4).grid(
                row=1, column=0, sticky="ew", padx=(0, 4), pady=(4, 0))
        p.botao(botoes, "Pular", lambda: self.assistente_marcar(chave, "pulados"), "icone", fonte=p.fonte(-4),
                pady=4, padx=4).grid(row=1, column=0 if not secundario else 1, columnspan=1 if secundario else 2,
                                     sticky="ew", pady=(4, 0))

    def campo_email_assistente(self, pai):
        p, t = self.p, self.p.t
        a = self.assist
        com_conta = {c["email"] for c in self.cfg["contas"] if c is not a["conta"]}
        emails = [c["email"] for c in self.emails_visiveis() if c.get("email")]
        for e in emails[:8]:
            sel = e == a["email"]
            texto = ("● " if sel else "○ ") + e + ("  · já tem conta" if e in com_conta else "")
            lbl = tk.Label(pai, text=texto, font=p.fonte(-4, "bold" if sel else "normal"), bg=t["surface"],
                           fg=t["accent"] if sel else (t["muted"] if e in com_conta else t["text"]), anchor="w",
                           cursor="hand2")
            lbl.pack(fill="x")

            def escolher(ev, e=e):
                a["email"] = e
                self.construir()
            lbl.bind("<Button-1>", escolher)
        if len(emails) > 8:
            tk.Label(pai, text=f"… e mais {len(emails) - 8} (escreva abaixo)", font=p.fonte(-6), bg=t["surface"],
                     fg=t["muted"], anchor="w").pack(fill="x")
        tk.Label(pai, text="Ou escreva:" if emails else "E-mail:", font=p.fonte(-5), bg=t["surface"], fg=t["muted"],
                 anchor="w").pack(fill="x", pady=(4, 1))
        moldura = tk.Frame(pai, bg=t["border"])
        moldura.pack(fill="x", pady=(0, 6))
        var = tk.StringVar(value=a["email"])
        ent = tk.Entry(moldura, textvariable=var, font=p.fonte(-3), bg=t["input"], fg=t["text"],
                       insertbackground=t["text"], relief="flat", bd=0, highlightthickness=0)
        ent.pack(fill="x", padx=1, pady=1, ipady=4, ipadx=4)
        var.trace_add("write", lambda *_: a.__setitem__("email", var.get()))
        ent.bind("<Return>", lambda e: self.assistente_fazer("email"))

    # --- aba de bio (frases de efeito)

    def guardar_bios(self, bios):
        self.cfg["bios"] = bios
        self.p.salvar()
        self.construir()

    def editar_bio(self, i=None):
        bios = bios_de(self.cfg)

        def aceitar(texto, _pasta):
            texto = " ".join(texto.split())
            if not texto:
                return "Escreva a frase."
            if len(texto) > BIO_MAX:
                return f"Tem {len(texto)} letras. O TikTok aceita até {BIO_MAX}."
            if i is None:
                bios.insert(0, texto)
            else:
                bios[i] = texto
            self.guardar_bios(bios)
            self.status("Frase salva.", "ok")
            return None
        self.pedir_nome("Nova frase" if i is None else "Editar frase", f"Frase para a bio (até {BIO_MAX} letras)",
                        "" if i is None else bios[i], aceitar)

    def apagar_bio(self, i):
        bios = bios_de(self.cfg)
        del bios[i]
        self.guardar_bios(bios)
        self.status("Frase apagada.")

    def colar_bio(self, frase):
        self.p.colar_bio(frase)
        self.status(f"Colando no emulador: {frase}")

    def sortear_bio(self):
        frase = self.p.sortear_bio()
        if frase:
            self.status(f"Colando no emulador: {frase}")

    def padrao_bios(self):
        if messagebox.askyesno("Frases padrão", "Trocar a lista pelas frases que vieram com o painel?\n\n"
                               "As frases que você escreveu somem.", parent=self.win):
            self.guardar_bios(None)
            self.status("Frases padrão de volta.", "ok")

    def menu_frase(self, e, i, frase):
        m = self.p.novo_menu()
        m.add_command(label="Colar no emulador", command=lambda: self.colar_bio(frase))
        m.add_command(label="Copiar", command=lambda: self.copiar_senha(frase))
        m.add_separator()
        m.add_command(label="Editar…", command=lambda: self.editar_bio(i))
        m.add_command(label="Apagar", command=lambda: self.apagar_bio(i))
        m.tk_popup(e.x_root, e.y_root)

    def menu_bio(self, widget):
        m = self.p.novo_menu()
        m.add_command(label="Nova frase…", command=self.editar_bio)
        m.add_command(label="Voltar às frases padrão", command=self.padrao_bios)
        self.menu_teclas(m)
        m.add_separator()
        m.add_command(label="Esconder este painel", command=self.p.esconder_gravacoes)
        self.popup(m, widget)

    # --- aba Proxies

    def construir_proxies(self):
        p, t, w = self.p, self.p.t, self.win
        testes = getattr(self, "testes_proxy", {})
        lista = list(self.cfg.get("proxies") or [])
        atual = self.cfg.get("proxy_atual") or ""
        ocupado = p.trocando_proxy or getattr(self, "testando_proxies", False)
        sub = self.subtitulo(f"Proxies HTTP do emulador · {len(lista)} na lista"
                             + (" · trabalhando…" if ocupado else ""))
        acoes = tk.Frame(w, bg=t["bg"])
        self.rodape_status()
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        acoes.columnconfigure((0, 1), weight=1, uniform="px")
        p.botao(acoes, "⇆ Próximo", p.trocar_proxy, "primario", fonte=p.fonte(-1, "bold"), pady=8).grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        p.botao(acoes, "🎲 Aleatório", lambda: p.trocar_proxy(aleatorio=True), fonte=p.fonte(-1), pady=8).grid(
            row=0, column=1, sticky="ew")
        p.botao(acoes, "+ Adicionar meus", self.adicionar_proxies, fonte=p.fonte(-3), pady=5).grid(
            row=1, column=0, sticky="ew", padx=(0, 6), pady=(6, 0))
        p.botao(acoes, "Testando…" if getattr(self, "testando_proxies", False) else "⟳ Testar todos",
                self.testar_todos_proxies, fonte=p.fonte(-3), pady=5).grid(row=1, column=1, sticky="ew", pady=(6, 0))
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")

        # proxy em uso
        borda = tk.Frame(w, bg=t["accent"] if atual else t["border"])
        borda.pack(fill="x", padx=14, pady=(0, 8))
        card = tk.Frame(borda, bg=t["surface"], padx=10, pady=7)
        card.pack(fill="both", padx=1, pady=1)
        topo = tk.Frame(card, bg=t["surface"])
        topo.pack(fill="x")
        tk.Label(topo, text="EM USO NO EMULADOR", font=p.fonte(-6, "bold"), bg=t["surface"], fg=t["muted"],
                 anchor="w").pack(side="left")
        if atual:
            tirar = tk.Label(topo, text="✕ tirar", font=p.fonte(-5), bg=t["surface"], fg=t["erro"], cursor="hand2")
            tirar.pack(side="right")
            tirar.bind("<Button-1>", lambda e: p.remover_proxy_botao())
        r = testes.get(atual) if atual else None
        tk.Label(card, text=mostra_proxy(atual) or "Nenhum: saindo com o IP do PC", font=p.fonte(0, "bold") if atual else p.fonte(-2),
                 bg=t["surface"], fg=t["text"] if atual else t["muted"], anchor="w").pack(fill="x", pady=(2, 0))
        if r:
            tk.Label(card, text=self.resumo_teste(r), font=p.fonte(-4), bg=t["surface"],
                     fg=t["ok"] if r["ok"] else t["erro"], anchor="w").pack(fill="x")
        if p.trocando_proxy:
            tk.Label(card, text="Trocando… (testa antes de pôr)", font=p.fonte(-4), bg=t["surface"],
                     fg=t["accent"], anchor="w").pack(fill="x")

        cab = tk.Frame(w, bg=t["bg"])
        cab.pack(fill="x", padx=14, pady=(2, 4))
        tk.Label(cab, text="Meus proxies", font=p.fonte(-3, "bold"), bg=t["bg"], fg=t["text"]).pack(side="left")
        caixa = p.lista_rolavel(w, self.ajuste_largura(sub))
        if not lista:
            self.estado_vazio(caixa, "Nenhum proxy na lista",
                              "Clique em + Adicionar meus e cole os seus proxies.")
        p.em_lotes(caixa, lista, lambda pai, px: self.linha_proxy(pai, px, px == atual, testes.get(px)))
        self.nota_rodape(caixa, "Clique num proxy para pôr no emulador (ele é testado antes). Botão direito: "
                                "testar, copiar ou tirar da lista. Proxy HTTP: ip:porta ou ip:porta:usuário:senha; "
                                "SOCKS5: socks5://ip:porta[:usuário:senha]. "
                                "Os com senha (🔒) e os SOCKS5 (🧦) passam por uma ponte do painel, porque o Android "
                                "não aceita senha nem SOCKS: com o painel fechado o emulador fica sem internet até abrir de novo. "
                                "Depois de trocar, reinicie o app para ele usar o IP novo. O painel confere o "
                                "proxy a cada minuto e tira se ele cair.")
        self.status(self.status_txt, self.status_tipo)

    def resumo_teste(self, r):
        if not r["ok"]:
            return "✗ não respondeu no último teste"
        partes = [f"✓ {r['ms']} ms", f"IP {r['ip']}"]
        if r.get("lugar"):
            partes.append(r["lugar"])
        return " · ".join(partes)

    def linha_proxy(self, pai, px, em_uso, r):
        p, t = self.p, self.p.t
        linha = tk.Frame(pai, bg=t["bg"], cursor="hand2")
        linha.pack(fill="x", pady=1)
        cor = t["muted"] if not r else (t["ok"] if r["ok"] else t["erro"])
        bola = tk.Label(linha, text="●", font=p.fonte(-5), bg=t["bg"], fg=cor)
        bola.pack(side="left", padx=(0, 6))
        fixo = " 📌" if px in self.proxies_fixos() else ""
        a = tk.Label(linha, text=mostra_proxy(px) + fixo, font=p.fonte(-2, "bold" if em_uso else "normal"), bg=t["bg"],
                     fg=t["accent"] if em_uso else t["text"], anchor="w", cursor="hand2")
        a.pack(side="left")
        info = ("em uso" if em_uso else "") if not r else (
            (f"{r.get('pais') or ''} {r['ms']} ms".strip() if r["ok"] else "caiu") + (" · em uso" if em_uso else ""))
        b = tk.Label(linha, text=info, font=p.fonte(-5), bg=t["bg"], fg=t["muted"], cursor="hand2")
        b.pack(side="right")
        for wdg in (linha, a, b, bola):
            wdg.bind("<Button-1>", lambda e: None if em_uso else p.usar_proxy(px))
            wdg.bind("<Button-3>", lambda e: self.menu_linha_proxy(e, px))
            wdg.bind("<Enter>", lambda e: a.configure(fg=t["accent"]))
            wdg.bind("<Leave>", lambda e: a.configure(fg=t["accent"] if em_uso else t["text"]))

    def menu_linha_proxy(self, e, px):
        m = self.p.novo_menu()
        m.add_command(label="Usar este", command=lambda: self.p.usar_proxy(px),
                      state="disabled" if px == self.cfg.get("proxy_atual") else "normal")
        m.add_command(label="Testar", command=lambda: self.testar_todos_proxies([px]))
        m.add_command(label="Copiar", command=lambda: self.copiar_valor(px, "Proxy"))
        m.add_separator()
        if px in self.proxies_fixos():
            m.add_command(label="📌 Fixo (do proxies_fixos.txt): não sai da lista", state="disabled")
        else:
            m.add_command(label="Tirar da lista", command=lambda: self.tirar_da_lista([px]))
        m.tk_popup(e.x_root, e.y_root)

    def proxies_fixos(self):
        """Os do proxies_fixos.txt (relidos no máximo a cada 5 s: a aba chama isto em cada linha)."""
        agora = time.monotonic()
        cache = getattr(self, "_fixos_cache", (0.0, []))
        if agora - cache[0] > 5:
            cache = (agora, proxies_fixos())
            self._fixos_cache = cache
        return cache[1]

    def tirar_da_lista(self, quais):
        fixos = self.proxies_fixos()
        quais = [x for x in quais if x not in fixos]
        if not quais:
            return self.status("Os proxies 📌 fixos não saem da lista.", "erro")
        self.cfg["proxies"] = [x for x in self.cfg.get("proxies") or [] if x not in quais]
        self.p.salvar()
        self.construir()
        self.status(f"{len(quais)} proxy(s) tirado(s) da lista.", "ok")

    def testar_todos_proxies(self, quais=None):
        if getattr(self, "testando_proxies", False):
            return self.status("Já estou testando. Espere terminar.", "erro")
        quais = list(quais or self.cfg.get("proxies") or [])
        atual = self.cfg.get("proxy_atual")
        if atual and atual not in quais and len(quais) != 1:
            quais.insert(0, atual)
        if not quais:
            return self.status("Não há proxies para testar.", "erro")
        self.testando_proxies = True
        self.construir()
        self.status(f"Testando {len(quais)} proxy(s)… (até uns 20 segundos)")
        ui = self.p.ui

        def rodar():
            try:
                res = testar_proxies(quais, lambda m: ui.put(("status", m, False)))
            except Exception:
                registrar("ERRO testando os proxies", sys.exc_info())
                res = {}
            ui.put(("proxies_testados", res))
        threading.Thread(target=rodar, daemon=True).start()

    def proxies_testados(self, res):
        self.testando_proxies = False
        if not hasattr(self, "testes_proxy"):
            self.testes_proxy = {}
        self.testes_proxy.update(res)
        bons = sum(1 for r in res.values() if r["ok"])
        if self.cfg.get("aba_direita") == "proxies":
            self.construir()
        self.status(f"Teste: {bons} de {len(res)} funcionam." + (" Botão direito → Tirar da lista nos que caíram."
                                                                  if bons < len(res) else ""), "ok" if bons else "erro")

    def adicionar_proxies(self):
        """Colar os proxies próprios (pagos, de outro site): um por linha, ip:porta ou socks5://ip:porta."""
        p, t = self.p, self.p.t
        d = self.dialogo("Adicionar proxies")
        tk.Label(d, text="Cole um proxy por linha: ip:porta, ip:porta:usuário:senha ou socks5://ip:porta[:usuário:senha].",
                 font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w", justify="left", wraplength=320).pack(
            fill="x", pady=(4, 8))
        moldura = tk.Frame(d, bg=t["accent"])
        moldura.pack(fill="both", expand=True)
        txt = tk.Text(moldura, width=36, height=10, font=p.fonte(-2), bg=t["input"], fg=t["text"],
                      insertbackground=t["text"], relief="flat", bd=0, highlightthickness=0, padx=6, pady=5)
        txt.pack(fill="both", expand=True, padx=1, pady=1)
        try:
            copiado = self.win.clipboard_get()
            if any(proxy_http(l) for l in copiado.splitlines()):
                txt.insert("1.0", copiado)  # já tinha proxies copiados: vêm colados
        except tk.TclError:
            pass
        erro = tk.Label(d, text="", font=p.fonte(-4), bg=t["bg"], fg=t["erro"], anchor="w")
        erro.pack(fill="x", pady=(6, 6))

        def salvar():
            novos = list(dict.fromkeys(x for x in map(proxy_http, txt.get("1.0", "end").splitlines()) if x))
            if not novos:
                erro.configure(text="Nenhum proxy nas linhas (ip:porta, ip:porta:usuário:senha ou socks5://ip:porta).")
                return
            antes = self.cfg.get("proxies") or []
            self.cfg["proxies"] = antes + [x for x in novos if x not in antes]
            p.salvar()
            d.destroy()
            entraram = len(self.cfg["proxies"]) - len(antes)
            self.construir()
            self.status(f"{entraram} proxy(s) novo(s) na lista. Testando…", "ok")
            self.testar_todos_proxies(novos)
        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x")
        p.botao(linha, "Cancelar", d.destroy, "neutro", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 6))
        p.botao(linha, "Adicionar e testar", salvar, "primario", fonte=p.fonte(0, "bold"), pady=8).pack(
            side="left", fill="x", expand=True)
        d.bind("<Escape>", lambda e: d.destroy())
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        txt.focus_set()

    def mudar_dns(self, valor, nome):
        self.cfg["dns_emulador"] = valor
        self.p.salvar()
        self.status(f"DNS do emulador: {nome}. Vale na próxima vez que ligar o emulador.", "ok")

    def menu_proxies_aba(self, widget):
        p = self.p
        m = p.novo_menu()
        m.add_command(label="⟳ Testar todos", command=self.testar_todos_proxies)
        m.add_command(label="Ver o proxy do emulador", command=lambda: p.adb.agendar(p.adb.ver_proxy))
        if not p.adb.waydroid:  # no Waydroid o DNS vem da rede dele
            dns = tk.Menu(m, tearoff=0)
            self.var_dns = tk.StringVar(m, self.cfg.get("dns_emulador") or "padrao")  # guardada: senão o Tk perde a marca
            for nome, valor in DNS_EMULADOR:
                dns.add_radiobutton(label=nome, value=valor or "padrao", variable=self.var_dns,
                                    command=lambda v=valor, n=nome: self.mudar_dns(v, n))
            m.add_cascade(label="DNS do emulador (ao ligar)", menu=dns)
        caidos = [x for x, r in getattr(self, "testes_proxy", {}).items()
                  if not r["ok"] and x in (self.cfg.get("proxies") or []) and x not in self.proxies_fixos()]
        m.add_command(label=f"Tirar da lista os que caíram ({len(caidos)})", command=lambda: self.tirar_da_lista(caidos),
                      state="normal" if caidos else "disabled")
        self.popup(m, widget)

    # --- aba Status do emulador (IMEI, Android ID, IP, DNS, lugar, fingerprint, proxy, tempo de sessão)

    def ler_status(self):
        if getattr(self, "lendo_aparelho", False):
            return
        self.lendo_aparelho = True
        if self.cfg.get("aba_direita") == "status":
            self.construir()
        adb, proxy, ui = self.p.adb, self.cfg.get("proxy_atual") or "", self.p.ui

        def ler():
            try:
                d = ler_aparelho(adb, proxy)
            except Exception as e:
                registrar("ERRO lendo o status do emulador", sys.exc_info())
                d = {"lido_em": time.time(), "erro": f"Não consegui ler: {e}"}
            ui.put(("aparelho", d))
        threading.Thread(target=ler, daemon=True).start()

    def aparelho_lido(self, d):
        self.lendo_aparelho = False
        self.aparelho = d
        if self.cfg.get("aba_direita") == "status":
            self.construir()
        if d.get("erro"):
            self.status(d["erro"], "erro")
        else:
            self.status(f"Status lido às {time.strftime('%H:%M:%S', time.localtime(d['lido_em']))}.", "ok")

    def linhas_status(self):
        """[(ícone, título, valor, aviso)] da aba Status (valor "" = não tem)."""
        d = self.aparelho or {}
        geo = d.get("geo") or {}
        lugar = ", ".join(x for x in (geo.get("city"), geo.get("regionName"), geo.get("country")) if x)
        if lugar and geo.get("lat") is not None:
            lugar += f"\n{geo['lat']:.4f}, {geo['lon']:.4f}" + (f" · {geo['isp']}" if geo.get("isp") else "")
        aviso_lugar = ""
        if geo.get("timezone") and d.get("fuso") and geo["timezone"] != d["fuso"]:
            aviso_lugar = f"O fuso do celular ({d['fuso']}) não bate com o lugar do IP ({geo['timezone']})."
        proxy = d.get("proxy_celular") or ""
        aviso_proxy = ""
        if proxy and d.get("proxy_ok") is False:
            aviso_proxy = "O proxy não respondeu: os apps ficam sem internet. Troque o proxy."
        elif not proxy and self.cfg.get("proxy_atual"):
            aviso_proxy = "O painel tinha um proxy, mas o celular está sem: está saindo com o IP do PC."
        dns = d.get("dns") or ""
        if d.get("dns_privado") not in (None, "", "null"):
            dns += ("\n" if dns else "") + f"DNS privado: {d['dns_privado']}"
        sessao = ""
        if d.get("ligado_s") is not None:
            sessao = f"Celular ligado há {duracao(d['ligado_s'] + time.time() - d['lido_em'])}"
        sessao += ("\n" if sessao else "") + f"Painel aberto há {duracao(time.time() - self.p.aberto_em)}"
        modelo = " · ".join(x for x in (d.get("modelo"), f"Android {d['android']}" if d.get("android") else "") if x)
        aviso_fp = ""  # o fingerprint traz a versão do Android (…:11/…); se não bate com a do sistema, dá para notar
        m = re.search(r":(\d+)(?:\.\d+)*/", d.get("fingerprint") or "")
        if m and d.get("android") and m.group(1) != d["android"].split(".")[0]:
            aviso_fp = (f"O fingerprint diz Android {m.group(1)}, mas o sistema é Android {d['android']}: "
                        "um app que confira os dois percebe a diferença.")
        return [
            ("📱", "IMEI", d.get("imei") or "", "" if d.get("imei") else "Este emulador não tem chip de celular, "
                                                                     "então não tem IMEI."),
            ("🆔", "Android ID", d.get("android_id") or "", ""),
            ("🌐", "IP", "\n".join(x for x in (f"Na internet: {d['ip_publico']}" if d.get("ip_publico") else "",
                                              f"Na rede do PC: {d['ip_local']}" if d.get("ip_local") else "") if x),
             "" if d.get("ip_publico") else "Não consegui ver o IP de saída."),
            ("🧭", "DNS", dns, ""),
            ("📍", "Geolocalização (pelo IP)", lugar, aviso_lugar),
            ("🛰", "GPS do celular", d.get("gps") or "", "" if d.get("gps") else "Sem localização no celular "
                                                                                "(o GPS do emulador fica desligado)."),
            ("🔏", "Fingerprint", (d.get("fingerprint") or "") + (f"\n{modelo}" if modelo else ""), aviso_fp),
            ("🛡", "Proxy", (mostra_proxy(proxy) + ("  · pela ponte do painel" if d.get("pela_ponte") else ""))
             if proxy else "Nenhum (sai com o IP do PC)", aviso_proxy),
            ("🕒", "Fuso e idioma", " · ".join(x for x in (d.get("fuso"), d.get("idioma")) if x), ""),
            ("⏱", "Tempo de sessão", sessao, ""),
        ]

    def construir_status(self):
        p, t, w = self.p, self.p.t, self.win
        d = getattr(self, "aparelho", None)
        if d is None and not getattr(self, "lendo_aparelho", False):
            self.win.after(10, self.ler_status)  # primeira vez na aba: lê sozinho
        if getattr(self, "lendo_aparelho", False):
            sub = "Lendo o emulador… (uns 5 segundos)"
        elif d and not d.get("erro"):
            sub = f"Lido às {time.strftime('%H:%M:%S', time.localtime(d['lido_em']))} · clique num valor para copiar"
        else:
            sub = "Dados do emulador e de como ele aparece na internet."
        sub = self.subtitulo(sub)
        acoes = tk.Frame(w, bg=t["bg"])
        self.rodape_status()
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        acoes.columnconfigure((0, 1), weight=1, uniform="st")
        p.botao(acoes, "⟳ Atualizar", self.ler_status, "primario", fonte=p.fonte(-1, "bold"), pady=8).grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        p.botao(acoes, "Copiar tudo", self.copiar_status, fonte=p.fonte(-1), pady=8).grid(
            row=0, column=1, sticky="ew")
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")
        lista = p.lista_rolavel(w, self.ajuste_largura(sub))
        if d and d.get("erro") and not d.get("android_id"):
            self.estado_vazio(lista, "Sem emulador", "Ligue o emulador e clique em ⟳ Atualizar.")
            return self.status(self.status_txt, self.status_tipo)
        if not d:
            self.estado_vazio(lista, "Lendo o emulador…", "Os dados aparecem aqui em alguns segundos.")
            return self.status(self.status_txt, self.status_tipo)
        self.lbl_sessao = None
        for ic, titulo, valor, aviso in self.linhas_status():
            borda = tk.Frame(lista, bg=t["border"])
            borda.pack(fill="x", pady=(0, 4))
            corpo = tk.Frame(borda, bg=t["surface"], padx=10, pady=4)
            corpo.pack(fill="both", padx=1, pady=1)
            cab = tk.Frame(corpo, bg=t["surface"])
            cab.pack(fill="x")
            tk.Label(cab, text=f"{ic}  {titulo}", font=p.fonte(-5, "bold"), bg=t["surface"], fg=t["muted"],
                     anchor="w").pack(side="left")
            val = tk.Label(corpo, text=valor or "—", font=p.fonte(-3), bg=t["surface"],
                           fg=t["text"] if valor else t["muted"], anchor="w", justify="left", wraplength=280,
                           cursor="hand2" if valor else "")
            val.pack(fill="x", pady=(1, 0))
            self.descricoes.append(val)
            if titulo == "Tempo de sessão":
                self.lbl_sessao = val
            if valor:
                for wdg in (corpo, cab, val):
                    wdg.bind("<Button-1>", lambda e, v=valor, n=titulo: self.copiar_valor(v, n))
                val.bind("<Enter>", lambda e, l=val: l.configure(fg=t["accent"]))
                val.bind("<Leave>", lambda e, l=val: l.configure(fg=t["text"]))
            if aviso:
                a = tk.Label(corpo, text=("⚠ " if valor else "") + aviso, font=p.fonte(-5), bg=t["surface"],
                             fg=t["erro"] if valor else t["muted"], anchor="w", justify="left", wraplength=280)
                a.pack(fill="x", pady=(3, 0))
                self.descricoes.append(a)
        self.nota_rodape(lista, "IP e geolocalização: como os sites veem o emulador (pelo proxy, se tiver). "
                                "O lugar vem do IP e é aproximado (ip-api.com). Fingerprint e Android ID são "
                                "lidos do próprio emulador pelo adb. ⟳ Atualizar lê tudo de novo.")
        self.status(self.status_txt, self.status_tipo)
        self.relogio_sessao()

    def relogio_sessao(self):
        """Tempo de sessão andando sozinho enquanto a aba Status está aberta."""
        lbl, d = getattr(self, "lbl_sessao", None), getattr(self, "aparelho", None)
        if not lbl or not lbl.winfo_exists() or not d or self.cfg.get("aba_direita") != "status":
            return
        lbl.configure(text=next(v for _, n, v, _ in self.linhas_status() if n == "Tempo de sessão"))
        self.win.after(1000, self.relogio_sessao)

    def copiar_valor(self, valor, nome):
        self.win.clipboard_clear()
        self.win.clipboard_append(valor)
        self.status(f"{nome} copiado.", "ok")

    def copiar_status(self):
        if not getattr(self, "aparelho", None):
            return self.status("Clique em ⟳ Atualizar antes.", "erro")
        texto = "\n".join(f"{n}: {v.replace(chr(10), ' · ')}" for _, n, v, _ in self.linhas_status() if v)
        self.copiar_valor(texto, "Status")

    def menu_status(self, widget):
        m = self.p.novo_menu()
        m.add_command(label="⟳ Atualizar agora", command=self.ler_status)
        m.add_command(label="Copiar tudo", command=self.copiar_status)
        self.popup(m, widget)

    def construir_bio(self):
        p, t, w = self.p, self.p.t, self.win
        bios = bios_de(self.cfg)
        sub = self.subtitulo(f"Frases para a bio · {len(bios)} frases · o TikTok aceita até {BIO_MAX} letras")
        self.rodape_status()
        acoes = tk.Frame(w, bg=t["bg"])
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        acoes.columnconfigure(0, weight=2, uniform="a")
        acoes.columnconfigure(1, weight=1, uniform="a")
        p.botao(acoes, "Sortear e colar", lambda: self.fazer("bio_sortear"), "primario",
                fonte=p.fonte(-1, "bold"), pady=8).grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        p.botao(acoes, "+ Nova", self.editar_bio, fonte=p.fonte(-1), pady=8).grid(row=0, column=1, sticky="ew")
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")
        lista = p.lista_rolavel(w, self.ajuste_largura(sub))
        if not bios:
            tk.Label(lista, text="Nenhuma frase", font=p.fonte(0, "bold"), bg=t["bg"], fg=t["text"]).pack(pady=(40, 4))
        def frase_linha(pai, item):
            i, frase = item
            longa = len(frase) > BIO_MAX
            linha = tk.Frame(pai, bg=t["bg"], cursor="hand2") if longa else pai  # quadro só quando tem aviso
            if longa:
                linha.pack(fill="x", pady=(0, 6))
            a = tk.Label(linha, text=frase, font=p.fonte(-2), bg=t["bg"], fg=t["text"], anchor="w", justify="left",
                         wraplength=230, cursor="hand2")
            a.pack(fill="x", pady=0 if longa else (0, 6))
            self.descricoes.append(a)
            wdgs = [linha, a] if longa else [a]
            if longa:
                b = tk.Label(linha, text=f"longa demais: {len(frase)} letras", font=p.fonte(-6), bg=t["bg"],
                             fg=t["erro"], anchor="w")
                b.pack(fill="x")
                wdgs.append(b)
            for wdg in wdgs:
                wdg.bind("<Button-1>", lambda e, f=frase: self.fazer("bio", frase=f))
                wdg.bind("<Button-3>", lambda e, i=i, f=frase: self.menu_frase(e, i, f))
                wdg.bind("<Enter>", lambda e, a=a: a.configure(fg=t["accent"]))
                wdg.bind("<Leave>", lambda e, a=a: a.configure(fg=t["text"]))
        p.em_lotes(lista, enumerate(bios), frase_linha)
        self.nota_rodape(lista, "Clique na caixa da bio no app antes de colar. "
                         "Botão direito numa frase: copiar, editar ou apagar.")
        self.status(self.status_txt, self.status_tipo)

    # --- aba de fotos (banco de fotos de perfil)

    def miniatura_de(self, caminho):
        try:
            mtime = os.path.getmtime(caminho)
        except OSError:
            return None
        guardada = self.miniaturas.get(caminho)
        if guardada and guardada[0] == mtime:
            return guardada[1]
        img = miniatura(caminho)
        self.miniaturas[caminho] = (mtime, img)
        return img

    def enviar_foto(self, nome, lbl_usada=None):
        caminho = os.path.join(DIR_FOTOS, nome)
        if not os.path.isfile(caminho):
            self.construir()
            return
        quando = time.strftime("%d/%m %H:%M")
        self.cfg["fotos_usadas"][nome] = quando
        self.p.salvar()
        if lbl_usada is not None and lbl_usada.winfo_exists():
            lbl_usada.configure(text=f"usada {quando[:5]}")
        self.status(f"Mandando {nome} ao emulador…")
        self.p.adb.agendar(self.p.adb.enviar_foto, caminho)

    def gerar_fotos_banco(self, n=10):
        if self.gerando_fotos:
            return
        self.gerando_fotos = True
        self.construir()
        self.status(f"Desenhando {n} fotos…")
        ui = self.p.ui

        def trabalho():
            try:
                ui.put(("fotos_geradas", len(gerar_fotos(n)), ""))
            except Exception as e:
                registrar("ERRO ao gerar fotos", sys.exc_info())
                ui.put(("fotos_geradas", 0, str(e)))
        threading.Thread(target=trabalho, daemon=True).start()

    def fotos_geradas(self, n, erro):
        self.gerando_fotos = False
        self.construir()
        if erro:
            self.status(f"Não consegui gerar as fotos: {erro}", "erro")
        else:
            self.status(f"{n} fotos novas no banco. Clique numa para mandar ao emulador.", "ok")

    def adicionar_fotos(self):
        arquivos = filedialog.askopenfilenames(
            parent=self.win, title="Escolha as fotos de perfil",
            filetypes=[("Imagens", " ".join("*" + e for e in EXT_FOTOS)), ("Todos os arquivos", "*.*")])
        if not arquivos:
            return
        os.makedirs(DIR_FOTOS, exist_ok=True)
        copiadas = 0
        for origem in arquivos:
            if not origem.lower().endswith(EXT_FOTOS):
                continue
            base, ext = os.path.splitext(os.path.basename(origem))
            destino, n = os.path.join(DIR_FOTOS, base + ext), 2
            if os.path.abspath(origem) == os.path.abspath(destino):
                continue
            while os.path.exists(destino):
                destino, n = os.path.join(DIR_FOTOS, f"{base} ({n}){ext}"), n + 1
            try:
                shutil.copyfile(origem, destino)
                copiadas += 1
            except OSError as e:
                self.status(f"Não consegui copiar {os.path.basename(origem)}: {e}", "erro")
        self.construir()
        if copiadas:
            self.status(f"{copiadas} foto{'s' if copiadas != 1 else ''} no banco.", "ok")

    def abrir_pasta_fotos(self, arquivo=None):
        os.makedirs(DIR_FOTOS, exist_ok=True)
        alvo = os.path.join(DIR_FOTOS, arquivo) if arquivo else DIR_FOTOS
        try:
            if WINDOWS:
                os.startfile(alvo)
            else:
                subprocess.Popen(["xdg-open", alvo])
        except OSError as e:
            self.status(f"Não consegui abrir: {e}", "erro")

    def apagar_foto(self, nome):
        if not messagebox.askyesno("Tirar foto", f"Apagar {nome} do banco de fotos?", parent=self.win):
            return
        try:
            os.remove(os.path.join(DIR_FOTOS, nome))
        except OSError as e:
            self.status(f"Não consegui apagar: {e}", "erro")
            return
        self.cfg["fotos_usadas"].pop(nome, None)
        self.miniaturas.pop(os.path.join(DIR_FOTOS, nome), None)
        self.p.salvar()
        self.construir()
        self.status("Foto apagada do banco.")

    def esquecer_usadas(self):
        self.cfg["fotos_usadas"] = {}
        self.p.salvar()
        self.construir()

    def menu_foto(self, e, nome, lbl_usada):
        m = self.p.novo_menu()
        m.add_command(label="Mandar ao emulador", command=lambda: self.enviar_foto(nome, lbl_usada))
        m.add_command(label="Abrir no PC", command=lambda: self.abrir_pasta_fotos(nome))
        m.add_separator()
        m.add_command(label="Apagar do banco", command=lambda: self.apagar_foto(nome))
        m.tk_popup(e.x_root, e.y_root)

    def menu_fotos(self, widget):
        m = self.p.novo_menu()
        m.add_command(label="Adicionar fotos…", command=self.adicionar_fotos)
        m.add_command(label="Abrir a pasta das fotos", command=self.abrir_pasta_fotos)
        if self.cfg["fotos_usadas"]:
            m.add_command(label="Esquecer quais já foram usadas", command=self.esquecer_usadas)
        m.add_separator()
        m.add_command(label="Esconder este painel", command=self.p.esconder_gravacoes)
        self.popup(m, widget)

    def construir_fotos(self):
        p, t, w = self.p, self.p.t, self.win
        fotos = listar_fotos()
        texto = f"Fotos de perfil · {len(fotos)} foto{'s' if len(fotos) != 1 else ''}"
        if Image is None:
            texto += " · sem o Pillow só PNG e GIF aparecem em miniatura"
        sub = self.subtitulo(texto)
        self.rodape_status()
        acoes = tk.Frame(w, bg=t["bg"])
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        acoes.columnconfigure(0, weight=2, uniform="a")
        acoes.columnconfigure(1, weight=1, uniform="a")
        linha = 0
        if Image is not None:
            p.botao(acoes, "Gerando…" if self.gerando_fotos else "Gerar 10 fotos novas", self.gerar_fotos_banco,
                    "primario", fonte=p.fonte(-1, "bold"), pady=8).grid(row=0, column=0, columnspan=2, sticky="ew",
                                                                      pady=(0, 6))
            linha = 1
        p.botao(acoes, "+ Do PC", self.adicionar_fotos, "neutro" if Image is not None else "primario",
                fonte=p.fonte(-2), pady=6).grid(row=linha, column=0, sticky="ew", padx=(0, 6))
        p.botao(acoes, "Pasta", self.abrir_pasta_fotos, fonte=p.fonte(-2), pady=6).grid(
            row=linha, column=1, sticky="ew")
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")
        lista = p.lista_rolavel(w, self.ajuste_largura(sub))
        if not fotos:
            self.estado_vazio(lista, "Nenhuma foto ainda", "Clique em Gerar 10 fotos novas ou em + Do PC."
                              if Image is not None else "Clique em + Do PC e escolha imagens do computador.")
        grade = tk.Frame(lista, bg=t["bg"])
        grade.pack(fill="x")
        grade.columnconfigure((0, 1, 2), weight=1, uniform="f")
        for n, nome in enumerate(fotos):
            img = self.miniatura_de(os.path.join(DIR_FOTOS, nome))
            cel = tk.Frame(grade, bg=t["bg"], cursor="hand2")
            cel.grid(row=n // 3, column=n % 3, pady=(0, 6))
            if img:
                foto = tk.Label(cel, image=img, bg=t["border"], bd=0, padx=1, pady=1, cursor="hand2")
            else:
                foto = tk.Label(cel, text=os.path.splitext(nome)[0][:20], font=p.fonte(-6), bg=t["surface"],
                                fg=t["muted"], width=10, height=5, wraplength=MINIATURA - 6, cursor="hand2")
            foto.pack()
            usada = self.cfg["fotos_usadas"].get(nome, "")
            lbl = tk.Label(cel, text=f"usada {usada[:5]}" if usada else " ", font=p.fonte(-7), bg=t["bg"],
                           fg=t["muted"], cursor="hand2")
            lbl.pack()
            for wdg in (cel, foto, lbl):
                wdg.bind("<Button-1>", lambda e, nm=nome, l=lbl: self.fazer("foto", nome=nm, _lbl=l))
                wdg.bind("<Button-3>", lambda e, nm=nome, l=lbl: self.menu_foto(e, nm, l))
                wdg.bind("<Enter>", lambda e, f=foto, i=img: f.configure(bg=t["accent"]) if i else None)
                wdg.bind("<Leave>", lambda e, f=foto, i=img: f.configure(bg=t["border"]) if i else None)
        self.nota_rodape(lista, "Clique numa foto: ela vai para a galeria do emulador (pasta Perfil) como a mais "
                         "nova. No app, troque a foto de perfil e escolha a primeira da galeria. "
                         "Botão direito: abrir ou apagar do banco.")
        self.status(self.status_txt, self.status_tipo)

    # --- aba Empresa: comprovante de CNPJ (imagem) → dados com botão Colar

    def construir_empresa(self):
        p, t, w = self.p, self.p.t, self.win
        empresas = self.cfg.setdefault("empresas", [])
        lendo = getattr(self, "lendo_empresa", False)
        sub = self.subtitulo("Dados da empresa para a conta profissional · "
                             f"{len(empresas)} empresa{'s' if len(empresas) != 1 else ''}")
        self.faixa_rotina()  # gravação em andamento
        self.rodape_status()
        acoes = tk.Frame(w, bg=t["bg"])
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        p.botao(acoes, "Lendo a imagem…" if lendo else "+ Imagem do CNPJ", self.adicionar_empresa, "primario",
                fonte=p.fonte(-1, "bold"), pady=8).pack(fill="x")
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")
        lista = p.lista_rolavel(w, self.ajuste_largura(sub, 60))
        if not empresas:
            self.estado_vazio(lista, "Nenhuma empresa ainda",
                              "Clique em + Imagem do CNPJ e escolha o comprovante (PNG ou JPG).")
        for i, e in enumerate(empresas):
            borda = tk.Frame(lista, bg=t["border"])
            borda.pack(fill="x", pady=(0, 8))
            corpo = tk.Frame(borda, bg=t["surface"], padx=10, pady=8)
            corpo.pack(fill="both", padx=1, pady=1)
            dados = e.get("dados") or []
            nome = next((v for k, v in dados if k == "Razão social"), "") or formatar_cnpj(e.get("cnpj", ""))
            titulo = tk.Label(corpo, text=nome, font=p.fonte(-2, "bold"), bg=t["surface"], fg=t["text"],
                              anchor="w", justify="left", wraplength=220)
            titulo.pack(fill="x")
            self.descricoes.append(titulo)
            for wdg in (corpo, titulo):
                wdg.bind("<Button-3>", lambda ev, i=i: self.menu_uma_empresa(ev, i))
            if dados:
                p.botao(corpo, "✎ Preencher sozinho",
                        lambda i=i: self.fazer("empresa_preencher", cnpj=self.cfg["empresas"][i].get("cnpj", "")),
                        "primario", fonte=p.fonte(-2, "bold"), pady=6).pack(fill="x", pady=(6, 0))
                p.botao(corpo, "⇄ Conectar ao Gerenciador", lambda i=i: self.conectar_gerenciador(i),
                        "primario", fonte=p.fonte(-3, "bold"), pady=5).pack(fill="x", pady=(6, 0))
            if e.get("imagem") and os.path.exists(os.path.join(DIR_EMPRESA, e["imagem"])):
                p.botao(corpo, "Mandar a imagem para a galeria",
                        lambda i=i: self.fazer("empresa_galeria", cnpj=self.cfg["empresas"][i].get("cnpj", "")),
                        "primario", fonte=p.fonte(-4, "bold"), pady=4).pack(fill="x", pady=(6, 4))
            for rotulo, valor in dados:
                linha = tk.Frame(corpo, bg=t["surface"])
                linha.pack(fill="x", pady=(2, 0))
                p.botao(linha, "Colar", lambda v=valor: self.fazer("colar_texto", texto=v, direto=True), "primario",
                        fonte=p.fonte(-5, "bold"), pady=2, padx=6).pack(side="right", anchor="n", padx=(6, 0))
                tk.Label(linha, text=rotulo, font=p.fonte(-6), bg=t["surface"], fg=t["muted"],
                         anchor="w").pack(fill="x")
                v = tk.Label(linha, text=valor, font=p.fonte(-4), bg=t["surface"], fg=t["text"], anchor="w",
                             justify="left", wraplength=170)
                v.pack(fill="x")
                self.descricoes.append(v)
        self.nota_rodape(lista, "Use o comprovante verdadeiro (site da Receita Federal → Comprovante de Inscrição "
                         "e Situação Cadastral). Os dados vêm do cadastro público do CNPJ. ⇄ Conectar ao "
                         "Gerenciador liga o Promover (conta em real) ao Gerenciador de Anúncios: ele preenche "
                         "e para; você confere e toca em Continue / Confirm. Botão direito numa empresa: ler de "
                         "novo ou apagar.")
        self.status(self.status_txt, self.status_tipo)

    def menu_empresa(self, widget):
        m = self.p.novo_menu()
        m.add_command(label="+ Imagem do CNPJ…", command=self.adicionar_empresa)
        m.add_command(label="Abrir a pasta das imagens", command=lambda: self.p.abrir_arquivo(
            os.makedirs(DIR_EMPRESA, exist_ok=True) or DIR_EMPRESA))
        m.add_separator()
        m.add_command(label="Esconder este painel", command=self.p.esconder_gravacoes)
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def menu_uma_empresa(self, ev, i):
        m = self.p.novo_menu()
        m.add_command(label="Ler os dados de novo", command=lambda: self.ler_empresa(i))
        m.add_command(label="Apagar", command=lambda: self.apagar_empresa(i))
        m.tk_popup(ev.x_root, ev.y_root)

    def adicionar_empresa(self):
        if getattr(self, "lendo_empresa", False):
            return
        caminho = filedialog.askopenfilename(
            parent=self.win, title="Imagem do comprovante de CNPJ",
            filetypes=[("Imagens", "*.png *.jpg *.jpeg *.webp *.bmp"), ("Todos os arquivos", "*.*")])
        if not caminho:
            return
        os.makedirs(DIR_EMPRESA, exist_ok=True)
        nome = f"cnpj_{time.strftime('%Y%m%d_%H%M%S')}.png"  # o TikTok pede PNG
        destino = os.path.join(DIR_EMPRESA, nome)
        try:
            if Image is not None:
                with Image.open(caminho) as img:
                    img.convert("RGB").save(destino, "PNG")
            elif caminho.lower().endswith(".png"):
                shutil.copyfile(caminho, destino)
            else:
                self.status("Sem o Pillow só dá para usar imagem PNG.", "erro")
                return
        except Exception as e:
            self.status(f"Não consegui abrir a imagem: {e}", "erro")
            return
        self.cfg.setdefault("empresas", []).append({"imagem": nome, "cnpj": "", "dados": [],
                                                    "quando": time.strftime("%d/%m/%Y %H:%M")})
        self.p.salvar()
        self.ler_empresa(len(self.cfg["empresas"]) - 1)

    def ler_empresa(self, i):
        e = self.cfg["empresas"][i]
        self.lendo_empresa = True
        self.status("Lendo a imagem do CNPJ…")
        self.construir()
        fila = self.p.ui

        def trabalho():
            try:
                cnpjs = achar_cnpjs(ler_texto_imagem(os.path.join(DIR_EMPRESA, e["imagem"])))
                if not cnpjs:
                    return fila.put(("empresa", e, False, "Não achei o número do CNPJ na imagem. Use uma imagem "
                                                          "mais nítida do comprovante."))
                try:
                    dados = dados_do_cnpj(cnpjs[0])
                except OSError as erro:
                    dados = [("CNPJ", formatar_cnpj(cnpjs[0]))]
                    return fila.put(("empresa", e, (cnpjs[0], dados), f"Li o CNPJ, mas {erro}. "
                                                                      "Botão direito → Ler de novo."))
                fila.put(("empresa", e, (cnpjs[0], dados), ""))
            except Exception as erro:
                registrar("ERRO ao ler a imagem do CNPJ", sys.exc_info())
                fila.put(("empresa", e, False, f"Não consegui ler a imagem: {erro}"))
        threading.Thread(target=trabalho, daemon=True).start()

    def empresa_lida(self, e, resultado, aviso):
        self.lendo_empresa = False
        if resultado:
            e["cnpj"], e["dados"] = resultado[0], [list(x) for x in resultado[1]]
            self.p.salvar()
        self.status(aviso or "Dados da empresa prontos: cada um tem o seu botão Colar.", "erro" if aviso else "ok")
        if self.cfg.get("aba_direita") == "empresa":
            self.construir()

    def preencher_form_empresa(self, i):
        self.p.adb.agendar(self.p.adb.preencher_empresa, self.cfg["empresas"][i].get("dados") or [])
        self.status("Preenchendo o formulário com os dados do CNPJ… não mexa no emulador.")

    def conectar_gerenciador(self, i):
        e = self.cfg["empresas"][i]
        imagem = os.path.join(DIR_EMPRESA, e["imagem"]) if e.get("imagem") else ""
        self.p.adb.agendar(self.p.adb.conectar_gerenciador, e.get("dados") or [], imagem)
        self.rotina_anotar("gerenciador", cnpj=e.get("cnpj", ""))
        self.status("Ligando o Promover ao Gerenciador de Anúncios… não mexa no emulador.")

    def mandar_cnpj_galeria(self, i):
        caminho = os.path.join(DIR_EMPRESA, self.cfg["empresas"][i]["imagem"])
        self.p.adb.agendar(self.p.adb.enviar_foto, caminho)
        self.status("Mandando a imagem do CNPJ para a galeria do emulador…")

    def apagar_empresa(self, i):
        e = self.cfg["empresas"][i]
        nome = next((v for k, v in e.get("dados") or [] if k == "Razão social"), "") or "esta empresa"
        if not messagebox.askyesno("Apagar", f"Apagar {nome} do painel?", parent=self.win):
            return
        try:
            os.remove(os.path.join(DIR_EMPRESA, e["imagem"]))
        except OSError:
            pass
        del self.cfg["empresas"][i]
        self.p.salvar()
        self.construir()

    def menu_emails(self, widget):
        m = self.p.novo_menu()
        if self.cfg.get("email_token"):
            m.add_command(label="Atualizar agora", command=self.atualizar_emails)
            m.add_command(label="Trocar endereço ou chave…", command=self.trocar_servidor)
            m.add_command(label="Desconectar", command=self.desconectar)
            m.add_separator()
        if self.cfg["emails_ocultos"]:
            m.add_command(label=f"Mostrar contas escondidas ({len(self.cfg['emails_ocultos'])})",
                          command=self.mostrar_todos_emails)
        self.menu_teclas(m)
        m.add_separator()
        m.add_command(label="Esconder este painel", command=self.p.esconder_gravacoes)
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def atualizar_emails(self):
        if self.p.email:
            self.p.email.atualizar()
            self.status("Atualizando…")

    def emails_com_conta(self):
        """E-mails já usados numa conta guardada (menos o que o assistente está usando agora)."""
        atual = self.assist["conta"] if self.assist else None
        return {c["email"].strip().lower() for c in self.cfg["contas"] if c.get("email") and c is not atual}

    def atualizar_livres(self):
        """Botão ⟳: busca os e-mails de novo e mostra só os que ainda não viraram conta."""
        if not self.cfg.get("emails_so_livres", True):
            self.cfg["emails_so_livres"] = True
            self.p.salvar()
            self.construir()
        if self.p.email:
            self.atualizar_emails()
        else:
            self.status("A aba E-mails não está conectada.", "erro")

    def alternar_so_livres(self):
        self.cfg["emails_so_livres"] = not self.cfg.get("emails_so_livres", True)
        self.p.salvar()
        self.construir()

    def trocar_servidor(self):
        self.p.desconectar_email()
        self.cfg["email_token"] = ""
        self.p.salvar()
        self.construir()

    def desconectar(self):
        if not messagebox.askyesno("Desconectar", "Desconectar do painel de e-mails e apagar a chave deste PC?",
                                   parent=self.win):
            return
        self.trocar_servidor()
        self.status("Desconectado.")

    def form_email(self):
        p, t, w = self.p, self.p.t, self.win
        caixa = tk.Frame(w, bg=t["bg"], padx=14)
        caixa.pack(fill="both", expand=True)
        tk.Label(caixa, text="Conectar ao painel de e-mails", font=p.fonte(1, "bold"), bg=t["bg"], fg=t["text"],
                 anchor="w").pack(fill="x", pady=(14, 2))
        tk.Label(caixa, text="Use o mesmo endereço e a mesma chave do site Caixa de Recebimento.", font=p.fonte(-4),
                 bg=t["bg"], fg=t["muted"], anchor="w", justify="left", wraplength=250).pack(fill="x", pady=(0, 10))
        campos = {}
        for chave, rotulo, valor, oculto in (
                ("api", "Endereço do site", self.cfg.get("email_api") or EMAIL_API_PADRAO, False),
                ("tok", "Chave de acesso", "", True)):
            tk.Label(caixa, text=rotulo, font=p.fonte(-3, "bold"), bg=t["bg"], fg=t["text"], anchor="w").pack(
                fill="x", pady=(4, 2))
            moldura = tk.Frame(caixa, bg=t["border"])
            moldura.pack(fill="x")
            ent = tk.Entry(moldura, font=p.fonte(-2), bg=t["input"], fg=t["text"], insertbackground=t["text"],
                           relief="flat", bd=0, highlightthickness=0, show="•" if oculto else "")
            ent.insert(0, valor)
            ent.pack(fill="x", padx=1, pady=1, ipady=6, ipadx=6)
            ent.bind("<FocusIn>", lambda e, m=moldura: m.configure(bg=t["accent"]))
            ent.bind("<FocusOut>", lambda e, m=moldura: m.configure(bg=t["border"]))
            campos[chave] = ent
        self.lbl_conexao = tk.Label(caixa, text="", font=p.fonte(-4), bg=t["bg"], fg=t["erro"], anchor="w",
                                    justify="left", wraplength=250)
        self.btn_conectar = p.botao(caixa, "Conectar", lambda: self.conectar(campos), "primario",
                                    fonte=p.fonte(-1, "bold"), pady=8)
        self.btn_conectar.pack(fill="x", pady=(12, 0))
        self.lbl_conexao.pack(fill="x", pady=(6, 0))
        tk.Label(caixa, text="A chave fica salva só neste PC, ao lado do painel.", font=p.fonte(-5),
                 bg=t["bg"], fg=t["muted"], anchor="w", justify="left", wraplength=250).pack(fill="x", pady=(10, 0))
        for ent in campos.values():
            ent.bind("<Return>", lambda e: self.conectar(campos))
        campos["tok"].focus_set()

    def conectar(self, campos):
        api = campos["api"].get().strip().rstrip("/")
        tok = campos["tok"].get().strip()
        if not api or not tok:
            self.lbl_conexao.configure(text="Preencha o endereço e a chave.")
            return
        self.btn_conectar.label.configure(text="Conectando…")
        self.lbl_conexao.configure(text="")
        ui = self.p.ui

        def testar():
            try:
                pedir_api(api, tok, "/ping")
                ui.put(("email_ping", True, api, tok, ""))
            except ApiErro as e:
                ui.put(("email_ping", False, api, tok, "Chave inválida." if e.auth else f"Não foi possível: {e}."))
        threading.Thread(target=testar, daemon=True).start()

    def resposta_conexao(self, ok, api, tok, erro):
        if not ok:
            if getattr(self, "lbl_conexao", None) and self.lbl_conexao.winfo_exists():
                self.lbl_conexao.configure(text=erro)
                self.btn_conectar.label.configure(text="Conectar")
            return
        self.cfg["email_api"], self.cfg["email_token"] = api, tok
        self.p.salvar()
        self.p.conectar_email()
        self.construir()
        self.status("Conectado ao painel de e-mails.", "ok")

    def mensagem_email(self, pai, m, conta, mostrar_conta):
        """Uma linha de mensagem: clicar cola o código do assunto (ou o assunto, se não houver código)."""
        p, t = self.p, self.p.t
        linha = tk.Frame(pai, bg=pai["bg"], cursor="hand2")
        linha.pack(fill="x", pady=(4, 0))
        assunto = m.get("assunto") or "(sem assunto)"
        codigo = achar_codigo(m.get("assunto"))
        quando = tempo_relativo(m.get("data"))
        a = tk.Label(linha, text=("● " if not m.get("lida") else "") + assunto, font=p.fonte(-3, "normal" if m.get("lida") else "bold"),
                     bg=pai["bg"], fg=t["text"], anchor="w", justify="left", wraplength=200, cursor="hand2")
        a.pack(fill="x")
        detalhe = f"para {conta.get('nome') or conta.get('email')} · " if mostrar_conta else ""
        detalhe += f"de {m.get('de_email') or m.get('de') or '?'} · {quando}"
        anexos = m.get("anexos") or []
        if anexos:
            detalhe += " · " + ", ".join(anexos)
        if codigo:
            detalhe += f" · clique cola {codigo}"
        b = tk.Label(linha, text=detalhe, font=p.fonte(-6), bg=pai["bg"], fg=t["muted"], anchor="w",
                     justify="left", wraplength=200, cursor="hand2")
        b.pack(fill="x")
        self.descricoes.extend([a, b])
        if codigo:
            colar = lambda e: self.fazer("colar_codigo", codigo=codigo, email=conta.get("email", ""))
        else:
            colar = lambda e: self.fazer("colar_texto", texto=m.get("assunto", ""))
        for wdg in (linha, a, b):
            wdg.bind("<Button-1>", colar)
            wdg.bind("<Enter>", lambda e: a.configure(fg=t["accent"]))
            wdg.bind("<Leave>", lambda e: a.configure(fg=t["text"]))

    def cartao_conta(self, pai, c):
        p, t = self.p, self.p.t
        email = c.get("email", "")
        msgs = c.get("mensagens") or []
        borda = tk.Frame(pai, bg=t["border"])
        borda.pack(fill="x", pady=(0, 8))
        corpo = tk.Frame(borda, bg=t["surface"], padx=10, pady=8)
        corpo.pack(fill="both", padx=1, pady=1)
        topo = tk.Frame(corpo, bg=t["surface"])
        topo.pack(fill="x")
        if not c.get("ok"):
            est, cor = "offline", t["erro"]
        elif c.get("total"):
            est, cor = "recebendo", t["ok"]
        else:
            est, cor = "aguardando", t["muted"]
        oculto = email in self.cfg["emails_ocultos"]
        olho = tk.Label(topo, text="mostrar" if oculto else "esconder", font=p.fonte(-6), bg=t["surface"],
                        fg=t["accent"], cursor="hand2")
        olho.pack(side="right", anchor="n", padx=(6, 0))
        olho.bind("<Button-1>", lambda e: self.esconder_email(email, not oculto))
        tk.Label(topo, text=est, font=p.fonte(-6, "bold"), bg=t["surface"], fg=cor).pack(side="right", anchor="n")
        nome = tk.Label(topo, text=c.get("nome") or email, font=p.fonte(-1, "bold"), bg=t["surface"], fg=t["text"],
                        anchor="w", cursor="hand2")
        nome.pack(fill="x")
        tk.Label(corpo, text=email, font=p.fonte(-4), bg=t["surface"], fg=t["muted"], anchor="w").pack(fill="x")
        nl = c.get("nao_lidas", 0)
        tk.Label(corpo, text=f"{c.get('total', 0)} msgs · {nl} não lida{'s' if nl != 1 else ''} · {c.get('pdfs', 0)} PDF",
                 font=p.fonte(-5), bg=t["surface"], fg=t["muted"], anchor="w").pack(fill="x", pady=(2, 0))
        if c.get("erro"):
            tk.Label(corpo, text=c["erro"], font=p.fonte(-5), bg=t["surface"], fg=t["erro"], anchor="w",
                     justify="left", wraplength=200).pack(fill="x")
        botoes = tk.Frame(corpo, bg=t["surface"])
        botoes.pack(fill="x", pady=(6, 0))
        botoes.columnconfigure((0, 1), weight=1, uniform="b")
        p.botao(botoes, "Colar e-mail", lambda: self.fazer("colar_email", email=email), "primario",
                fonte=p.fonte(-4, "bold"),
                pady=4, padx=4).grid(row=0, column=0, sticky="ew", padx=(0, 4))
        ultimo = msgs[0].get("assunto", "") if msgs else ""
        codigo = achar_codigo(ultimo)
        if codigo:  # o código fica em destaque; o assunto inteiro vai para a linha de baixo
            p.botao(botoes, f"Colar {codigo}", lambda: self.fazer("colar_codigo", codigo=codigo, email=email),
                    "primario",
                    fonte=p.fonte(-4, "bold"), pady=4, padx=4).grid(row=0, column=1, sticky="ew")
            p.botao(botoes, "Colar assunto inteiro", lambda: self.fazer("colar_texto", texto=ultimo),
                    "icone", fonte=p.fonte(-5), pady=2, padx=4).grid(row=1, column=0, columnspan=2,
                                                                     sticky="ew", pady=(4, 0))
        elif ultimo:
            p.botao(botoes, "Colar assunto", lambda: self.fazer("colar_texto", texto=ultimo),
                    fonte=p.fonte(-4), pady=4, padx=4).grid(row=0, column=1, sticky="ew")
        else:
            tk.Label(botoes, text="sem e-mails", font=p.fonte(-5), bg=t["surface"], fg=t["muted"]).grid(
                row=0, column=1)
        if msgs:
            aberto = email in self.contas_abertas
            mostrar = msgs if aberto else msgs[:1]
            for m in mostrar:
                self.mensagem_email(corpo, m, c, False)
            if len(msgs) > 1:
                mais = tk.Label(corpo, text="Mostrar menos" if aberto else f"Ver mais {len(msgs) - 1}",
                                font=p.fonte(-5), bg=t["surface"], fg=t["accent"], anchor="w", cursor="hand2")
                mais.pack(fill="x", pady=(4, 0))
                mais.bind("<Button-1>", lambda e: self.alternar_conta(email))
        nome.bind("<Button-1>", lambda e: self.alternar_conta(email))

    def esconder_email(self, email, esconder=True):
        ocultos = self.cfg["emails_ocultos"]
        if esconder and email not in ocultos:
            ocultos.append(email)
            self.status(f"{email} escondido. Para ver de novo: ⋯ → Mostrar contas escondidas.", "ok")
        elif not esconder and email in ocultos:
            ocultos.remove(email)
            self.status(f"{email} voltou para a lista.", "ok")
        self.p.salvar()
        self.construir()

    def alternar_ocultos(self):
        self.mostrar_ocultos = not self.mostrar_ocultos
        self.construir()

    def mostrar_todos_emails(self):
        self.cfg["emails_ocultos"] = []
        self.mostrar_ocultos = False
        self.p.salvar()
        self.construir()
        self.status("Todas as contas de e-mail voltaram para a lista.", "ok")

    def emails_visiveis(self):
        """Contas de e-mail que não foram escondidas (as da API)."""
        d = self.p.email_dados
        if not d:
            return []
        return [c for c in d["contas"] if c.get("email") not in self.cfg["emails_ocultos"]]

    def alternar_conta(self, email):
        if email in self.contas_abertas:
            self.contas_abertas.discard(email)
        else:
            self.contas_abertas.add(email)
        self.construir()

    # ---------- aba Caixinhas ----------

    def _carregar_cloudflare_cfg(self):
        arq = os.path.join(PASTA, "caixinhas_fofas", "cloudflare.json")
        try:
            with open(arq, encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            return None

    def _carregar_caixinhas(self):
        if not caixinhas_mod:
            return {"abas": [{"nome": "Lote #1", "caixas": ["", "", ""]}], "mural": [], "aba_aberta": 0}
        dados = caixinhas_mod.carregar()
        dados["aba_aberta"] = min(max(dados.get("aba_aberta", 0), 0), len(dados["abas"]) - 1)
        for aba in dados["abas"]:
            while len(aba["caixas"]) % 3:
                aba["caixas"].append("")
            aba.setdefault("enviados", [])
        return dados

    def _salvar_caixinhas(self, dados):
        if caixinhas_mod:
            caixinhas_mod.ARQUIVO.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")

    @staticmethod
    def _cx_contas(aba):
        """(índice do bloco, e-mail, senha, app) de cada bloco, preenchido ou não."""
        c = aba["caixas"]
        return [(b // 3, c[b].strip(), c[b + 1].strip(), c[b + 2].strip()) for b in range(0, len(c) - 2, 3)]

    @staticmethod
    def _cx_chave(email, senha):
        return f"{email.lower()}|{senha}"

    def _cx_aba(self):
        return self._cx_dados["abas"][self._cx_dados["aba_aberta"]]

    def _cx_guardar_textos(self):
        ws = getattr(self, "_cx_widgets", None)
        if not ws or not all(e.winfo_exists() for _, e in ws):
            return
        caixas = self._cx_aba()["caixas"]
        for i, e in ws:
            if i < len(caixas):
                caixas[i] = e.get()

    def _cx_autosalvar(self, _=None):
        if getattr(self, "_cx_after", None):
            self.p.root.after_cancel(self._cx_after)

        def salvar():
            self._cx_after = None
            self._cx_guardar_textos()
            self._salvar_caixinhas(self._cx_dados)
        self._cx_after = self.p.root.after(500, salvar)

    def _cx_salvar_e_redesenhar(self):
        self._salvar_caixinhas(self._cx_dados)
        self.construir()

    # --- ações

    def _cx_colar(self, entry):
        texto = entry.get().strip()
        if texto:
            self._cx_guardar_textos()
            self._salvar_caixinhas(self._cx_dados)
            self.p.enviar_texto(texto, gravacao=False)

    def _cx_abrir(self, n):
        self._cx_guardar_textos()
        self._cx_abertas = {n}
        self._cx_foco = n
        self._cx_salvar_e_redesenhar()

    def _cx_adicionar_conta(self):
        self._cx_guardar_textos()
        aba = self._cx_aba()
        aba["caixas"].extend(["", "", ""])
        self._cx_abrir(len(aba["caixas"]) // 3 - 1)

    def _cx_excluir_conta(self, n):
        self._cx_guardar_textos()
        aba = self._cx_aba()
        _, email, senha, app = self._cx_contas(aba)[n]
        if (email or senha) and not messagebox.askyesno(
                "Excluir conta", f"Tirar {email or 'esta conta'} do {aba['nome']}?", parent=self.p.root):
            return
        if len(aba["caixas"]) <= 3:
            aba["caixas"] = ["", "", ""]
        else:
            del aba["caixas"][n * 3:n * 3 + 3]
        self._cx_salvar_e_redesenhar()

    def _cx_limpar_enviadas(self):
        self._cx_guardar_textos()
        aba = self._cx_aba()
        feitos = set(aba["enviados"])
        resto = [x for _, e, s, a in self._cx_contas(aba)
                 if (e or s) and self._cx_chave(e, s) not in feitos for x in (e, s, a)]
        aba["caixas"] = resto or ["", "", ""]
        self._cx_salvar_e_redesenhar()

    def _cx_mudar_aba(self, i):
        self._cx_guardar_textos()
        self._cx_dados["aba_aberta"] = i
        self._cx_abertas = set()
        self._cx_salvar_e_redesenhar()

    def _cx_nova_aba(self):
        from tkinter import simpledialog
        dados = self._cx_dados
        nome = simpledialog.askstring("Novo lote", "Nome do lote:", parent=self.p.root,
                                      initialvalue=f"Lote #{len(dados['abas']) + 1}")
        if not nome or not nome.strip():
            return
        self._cx_guardar_textos()
        dados["abas"].append({"nome": nome.strip(), "caixas": ["", "", ""], "enviados": []})
        dados["aba_aberta"] = len(dados["abas"]) - 1
        self._cx_salvar_e_redesenhar()

    def _cx_renomear_aba(self, i):
        from tkinter import simpledialog
        dados = self._cx_dados
        nome = simpledialog.askstring("Renomear lote", "Novo nome:", parent=self.p.root,
                                      initialvalue=dados["abas"][i]["nome"])
        if nome and nome.strip():
            self._cx_guardar_textos()
            dados["abas"][i]["nome"] = nome.strip()
            self._cx_salvar_e_redesenhar()

    def _cx_apagar_aba(self, i):
        dados = self._cx_dados
        if len(dados["abas"]) <= 1 or not messagebox.askyesno(
                "Apagar lote", f"Apagar o {dados['abas'][i]['nome']} e as contas dele?", parent=self.p.root):
            return
        self._cx_guardar_textos()
        del dados["abas"][i]
        if dados["aba_aberta"] >= i and dados["aba_aberta"] > 0:
            dados["aba_aberta"] -= 1
        self._cx_widgets = []
        self._cx_salvar_e_redesenhar()

    def _cx_menu_aba(self, evento, i):
        menu = tk.Menu(self.p.root, tearoff=0)
        menu.add_command(label="Renomear lote…", command=lambda: self._cx_renomear_aba(i))
        menu.add_command(label="Apagar lote", command=lambda: self._cx_apagar_aba(i),
                         state="normal" if len(self._cx_dados["abas"]) > 1 else "disabled")
        menu.tk_popup(evento.x_root, evento.y_root)

    def menu_caixinhas(self, widget):
        m = self.p.novo_menu()
        i = self._cx_dados["aba_aberta"]
        m.add_command(label="Novo lote…", command=self._cx_nova_aba)
        m.add_command(label="Renomear este lote…", command=lambda: self._cx_renomear_aba(i))
        m.add_command(label="Tirar as contas já enviadas", command=self._cx_limpar_enviadas)
        m.add_separator()
        m.add_command(label="Apagar este lote", command=lambda: self._cx_apagar_aba(i),
                      state="normal" if len(self._cx_dados["abas"]) > 1 else "disabled")
        self.popup(m, widget)

    # --- nuvem (Cloudflare D1)

    def _cx_enviar_lote_d1(self):
        self._cx_guardar_textos()
        aba = self._cx_aba()
        feitos = set(aba["enviados"])
        novas = [(aba["nome"], e, s, a) for _, e, s, a in self._cx_contas(aba)
                 if (e or s) and self._cx_chave(e, s) not in feitos]
        if not novas:
            self.status("Nada novo para enviar: as contas deste lote já estão na nuvem.", "erro")
            return
        cf = self._carregar_cloudflare_cfg()
        if not cf:
            self.status("Falta o arquivo caixinhas_fofas/cloudflare.json.", "erro")
            return
        self._salvar_caixinhas(self._cx_dados)
        self._cx_enviando = True
        self.status(f"Enviando {len(novas)} conta(s) para a nuvem…")
        self.construir()
        threading.Thread(target=self._cx_enviar_d1_thread, args=(cf, novas, aba["nome"]), daemon=True).start()

    def _cx_enviar_d1_thread(self, cf, contas, nome_lote):
        import urllib.request
        agora = time.strftime("%Y-%m-%d %H:%M:%S")
        params = [v for lote, e, s, a in contas for v in (lote, e, s, a, agora)]
        sql = ("INSERT INTO contas (lote, email, senha, onde, enviado_em) VALUES "
               + ", ".join(["(?, ?, ?, ?, ?)"] * len(contas)))
        url = f"https://api.cloudflare.com/client/v4/accounts/{cf['account_id']}/d1/database/{cf['d1_id']}/query"
        req = urllib.request.Request(url, data=json.dumps({"sql": sql, "params": params}).encode(), method="POST",
                                     headers={"Authorization": f"Bearer {cf['api_token']}",
                                              "Content-Type": "application/json"})
        chaves = [self._cx_chave(e, s) for _, e, s, _a in contas]
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                r = json.loads(resp.read())
            if r.get("success"):
                msg = f"{len(contas)} conta(s) do {nome_lote} na nuvem ✓"
                self.p.ui.put(("caixinhas_d1", "ok", msg, nome_lote, chaves))
            else:
                erro = (r.get("errors") or [{}])[0].get("message", "erro desconhecido")
                self.p.ui.put(("caixinhas_d1", "erro", f"Nuvem: {erro}", nome_lote, []))
        except Exception as e:
            self.p.ui.put(("caixinhas_d1", "erro", f"Não consegui enviar: {e}", nome_lote, []))

    def cx_resultado_d1(self, tipo, texto, nome_lote, chaves):
        self._cx_enviando = False
        if chaves:
            dados = self._carregar_caixinhas()
            for aba in dados["abas"]:
                if aba["nome"] == nome_lote:
                    aba["enviados"] = list(dict.fromkeys(aba["enviados"] + chaves))
            self._salvar_caixinhas(dados)
        self.status(texto, tipo)
        if self.cfg.get("aba_direita") == "caixinhas":
            self.construir()

    # --- tela

    def construir_caixinhas(self):
        p, t, w = self.p, self.p.t, self.win
        if getattr(self, "_cx_after", None):  # o que estava digitado entra antes de redesenhar
            p.root.after_cancel(self._cx_after)
            self._cx_after = None
            self._cx_guardar_textos()
            self._salvar_caixinhas(self._cx_dados)
        dados = self._carregar_caixinhas()
        self._cx_dados = dados
        self._cx_widgets = []
        aba = self._cx_aba()
        contas = self._cx_contas(aba)
        feitos = set(aba["enviados"])
        cheias = [c for c in contas if c[1] or c[2]]
        na_nuvem = sum(1 for _, e, s, _a in cheias if self._cx_chave(e, s) in feitos)
        pendentes = len(cheias) - na_nuvem

        lotes = tk.Frame(w, bg=t["bg"])
        lotes.pack(fill="x", padx=14, pady=(10, 0))
        for i, a in enumerate(dados["abas"]):
            on = i == dados["aba_aberta"]
            b = p.botao(lotes, a["nome"], lambda i=i: self._cx_mudar_aba(i), "primario" if on else "neutro",
                        fonte=p.fonte(-3, "bold" if on else "normal"), padx=8, pady=4)
            b.pack(side="left", padx=(0, 4))
            b.label.bind("<Button-3>", lambda e, i=i: self._cx_menu_aba(e, i))
        p.botao(lotes, "+ lote", self._cx_nova_aba, "icone", fonte=p.fonte(-3), padx=6, pady=4).pack(side="left")

        resumo = f"{len(cheias)} conta{'s' if len(cheias) != 1 else ''}"
        if cheias:
            resumo += f" · {na_nuvem} na nuvem · {pendentes} a enviar"
        sub = self.subtitulo(resumo)

        self.rodape_status()
        acoes = tk.Frame(w, bg=t["bg"])
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        acoes.columnconfigure((0, 1, 2), weight=1, uniform="cx")
        p.botao(acoes, "+ Conta", self._cx_adicionar_conta, fonte=p.fonte(-2), pady=8).grid(
            row=0, column=0, sticky="ew", padx=(0, 6))
        if getattr(self, "_cx_enviando", False):
            txt, cmd, estilo = "Enviando…", lambda: None, "neutro"
        elif pendentes:
            txt, cmd, estilo = f"☁ Enviar {pendentes} para a nuvem", self._cx_enviar_lote_d1, "primario"
        else:
            txt, cmd, estilo = ("✓ Tudo na nuvem" if cheias else "Nada para enviar"), lambda: None, "neutro"
        p.botao(acoes, txt, cmd, estilo, fonte=p.fonte(-2, "bold"), pady=8).grid(
            row=0, column=1, columnspan=2, sticky="ew")
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")

        lista = p.lista_rolavel(w, self.ajuste_largura(sub))
        rotulos = ("e-mail", "senha", "app")
        abertas = getattr(self, "_cx_abertas", set())
        foco, self._cx_foco = getattr(self, "_cx_foco", None), None
        for n, email, senha, app in contas:
            if not (email or senha or app) and n not in abertas:
                linha = tk.Frame(lista, bg=t["bg"], highlightthickness=1, highlightbackground=t["border"])
                linha.pack(fill="x", pady=(0, 6))
                tk.Label(linha, text=f"Conta {n + 1}  ·  vazia", font=p.fonte(-5), bg=t["bg"], fg=t["muted"],
                         padx=10, pady=5).pack(side="left")
                x = tk.Label(linha, text="✕", font=p.fonte(-4), bg=t["bg"], fg=t["muted"], cursor="hand2", padx=8)
                x.pack(side="right")
                x.bind("<Button-1>", lambda e, n=n: self._cx_excluir_conta(n))
                x.bind("<Enter>", lambda e, x=x: x.configure(fg=t["erro"]))
                x.bind("<Leave>", lambda e, x=x: x.configure(fg=t["muted"]))
                p.botao(linha, "Preencher", lambda n=n: self._cx_abrir(n), "icone", fonte=p.fonte(-5),
                        padx=8, pady=3).pack(side="right")
                continue
            enviada = (email or senha) and self._cx_chave(email, senha) in feitos
            borda = tk.Frame(lista, bg=t["ok"] if enviada else t["border"])
            borda.pack(fill="x", pady=(0, 8))
            corpo = tk.Frame(borda, bg=t["surface"], padx=10, pady=8)
            corpo.pack(fill="both", padx=1, pady=1)
            corpo.columnconfigure(1, weight=1)

            topo = tk.Frame(corpo, bg=t["surface"])
            topo.grid(row=0, column=0, columnspan=3, sticky="ew", pady=(0, 4))
            tk.Label(topo, text=f"Conta {n + 1}", font=p.fonte(-4, "bold"), bg=t["surface"],
                     fg=t["text"]).pack(side="left")
            if enviada:
                tk.Label(topo, text="✓ na nuvem", font=p.fonte(-6, "bold"), bg=t["surface"], fg=t["ok"],
                         padx=6).pack(side="left")
            elif not (email or senha):
                tk.Label(topo, text="vazia", font=p.fonte(-6), bg=t["surface"], fg=t["muted"],
                         padx=6).pack(side="left")
            x = tk.Label(topo, text="✕", font=p.fonte(-3), bg=t["surface"], fg=t["muted"], cursor="hand2", padx=4)
            x.pack(side="right")
            x.bind("<Button-1>", lambda e, n=n: self._cx_excluir_conta(n))
            x.bind("<Enter>", lambda e, x=x: x.configure(fg=t["erro"]))
            x.bind("<Leave>", lambda e, x=x: x.configure(fg=t["muted"]))

            for k, valor in enumerate((email, senha, app)):
                tk.Label(corpo, text=rotulos[k], font=p.fonte(-5), bg=t["surface"], fg=t["muted"],
                         anchor="w", width=6).grid(row=k + 1, column=0, sticky="w")
                ent = tk.Entry(corpo, font=p.fonte(-3), bg=t["bg"], fg=t["text"], insertbackground=t["text"],
                               relief="flat", highlightthickness=1, highlightbackground=t["border"],
                               highlightcolor=t["accent"], selectbackground=t["accent"],
                               selectforeground=t["on_accent"])
                ent.insert(0, aba["caixas"][n * 3 + k])
                ent.grid(row=k + 1, column=1, sticky="ew", pady=2, ipady=3)
                ent.bind("<KeyRelease>", self._cx_autosalvar)
                ent.bind("<Return>", lambda e: e.widget.tk_focusNext().focus_set())
                p.botao(corpo, "Colar", lambda ent=ent: self._cx_colar(ent), fonte=p.fonte(-5), padx=8,
                        pady=2).grid(row=k + 1, column=2, sticky="ew", padx=(6, 0), pady=2)
                self._cx_widgets.append((n * 3 + k, ent))
                if foco == n and k == 0:
                    p.root.after(50, ent.focus_set)

        self.nota_rodape(lista, "Na aba Contas, o botão → Caixinhas põe a conta na próxima vaga deste lote. "
                                "Colar manda o campo para o emulador. Contas com borda verde já estão na nuvem e "
                                "não são enviadas de novo. Botão direito num lote: renomear ou apagar.")
        self.status(self.status_txt, self.status_tipo)

    def _enviar_conta_para_caixinhas(self, conta):
        dados = self._carregar_caixinhas()
        aba = dados["abas"][dados["aba_aberta"]]
        email, senha, app = conta.get("email", ""), conta.get("senha", ""), conta.get("onde", "")
        contas = self._cx_contas(aba)
        if any(e.lower() == email.strip().lower() and e for _, e, _s, _a in contas):
            self.status(f"{email} já está no {aba['nome']}.", "erro")
            return
        livre = next((n for n, e, s, a in contas if not (e or s or a)), None)
        if livre is None:
            livre = len(contas)
            aba["caixas"].extend(["", "", ""])
        aba["caixas"][livre * 3:livre * 3 + 3] = [email, senha, app]
        self._salvar_caixinhas(dados)
        self.invalidar()
        self.status(f"{email} → {aba['nome']} (conta {livre + 1}).", "ok")

    def construir_emails(self):
        p, t, w = self.p, self.p.t, self.win
        if not self.cfg.get("email_token"):
            return self.form_email()
        self.lbl_email_sub = tk.Label(w, text=self.texto_estado_email(), font=p.fonte(-5), bg=t["bg"],
                                      fg=t["muted"] if p.email_ok else t["erro"], anchor="w", justify="left",
                                      wraplength=260)
        self.lbl_email_sub.pack(fill="x", padx=14, pady=(2, 6))
        so_livres = self.cfg.get("emails_so_livres", True)
        topo = tk.Frame(w, bg=t["bg"])
        topo.pack(fill="x", padx=14, pady=(0, 8))
        topo.columnconfigure((0, 1), weight=1, uniform="e")
        p.botao(topo, "⟳ Atualizar (sem conta)", self.atualizar_livres, "primario",
                fonte=p.fonte(-3, "bold"), pady=5).grid(row=0, column=0, sticky="ew", padx=(0, 6))
        p.botao(topo, "Mostrar todos" if so_livres else "Só sem conta", self.alternar_so_livres,
                fonte=p.fonte(-4), pady=5).grid(row=0, column=1, sticky="ew")

        self.rodape_status()
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")

        def largura(lw):
            for lbl in self.descricoes:
                lbl.configure(wraplength=max(80, lw - 60))
            self.lbl_status.configure(wraplength=max(100, lw - 30))
            self.lbl_email_sub.configure(wraplength=max(100, lw - 20))

        lista = p.lista_rolavel(w, largura)
        d = p.email_dados
        if d is None:
            tk.Label(lista, text="Carregando…" if p.email_estado in ("", "conectando…") else p.email_estado,
                     font=p.fonte(-2), bg=t["bg"], fg=t["muted"]).pack(pady=30)
            self.status(self.status_txt, self.status_tipo)
            return
        ocultas = [c for c in d["contas"] if c.get("email") in self.cfg["emails_ocultos"]]
        cs = [c for c in d["contas"] if c not in ocultas]
        todas = [(m, c) for c in cs for m in (c.get("mensagens") or [])]  # chegadas: de todos, por causa dos códigos
        usados = self.emails_com_conta()
        n_usados = sum(1 for c in cs if (c.get("email") or "").strip().lower() in usados)
        if so_livres:
            cs = [c for c in cs if (c.get("email") or "").strip().lower() not in usados]
        on = sum(1 for c in cs if c.get("ok"))
        total = sum(c.get("total", 0) for c in cs)
        nl = sum(c.get("nao_lidas", 0) for c in cs)
        tk.Label(lista, text=f"{on}/{len(cs)} online · {total} msgs · {nl} não lidas", font=p.fonte(-4, "bold"),
                 bg=t["bg"], fg=t["text"], anchor="w").pack(fill="x", pady=(0, 6))

        recentes = sorted((x for x in todas if x[0].get("data")), key=lambda x: x[0]["data"], reverse=True)[:5]
        tk.Label(lista, text="Chegadas recentes", font=p.fonte(-2, "bold"), bg=t["bg"], fg=t["text"],
                 anchor="w").pack(fill="x")
        if recentes:
            caixa = tk.Frame(lista, bg=t["bg"])
            caixa.pack(fill="x", pady=(0, 10))
            for m, c in recentes:
                self.mensagem_email(caixa, m, c, True)
        else:
            tk.Label(lista, text="Nenhuma chegada ainda", font=p.fonte(-5), bg=t["bg"], fg=t["muted"],
                     anchor="w").pack(fill="x", pady=(0, 10))

        titulo = (f"E-mails sem conta · {len(cs)}" + (f" ({n_usados} já usados escondidos)" if n_usados else "")
                  if so_livres else "Contas")
        tk.Label(lista, text=titulo, font=p.fonte(-2, "bold"), bg=t["bg"], fg=t["text"], anchor="w").pack(
            fill="x", pady=(0, 4))
        for c in cs:
            self.cartao_conta(lista, c)
        if not cs:
            vazio = ("Todos os e-mails já foram usados para criar conta. Toque em Mostrar todos para ver." if
                     so_livres and n_usados else
                     "Todas as contas estão escondidas." if ocultas else "Nenhuma conta.")
            tk.Label(lista, text=vazio, font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w", justify="left",
                     wraplength=240).pack(fill="x", pady=(0, 8))
        if ocultas:
            n = len(ocultas)
            link = tk.Label(lista, text=(f"Esconder de novo as {n} escondidas" if self.mostrar_ocultos else
                                         f"{n} conta{'s' if n != 1 else ''} escondida{'s' if n != 1 else ''} · ver"),
                            font=p.fonte(-5, "bold"), bg=t["bg"], fg=t["accent"], anchor="w", cursor="hand2")
            link.pack(fill="x", pady=(0, 6))
            link.bind("<Button-1>", lambda e: self.alternar_ocultos())
            if self.mostrar_ocultos:
                for c in ocultas:
                    self.cartao_conta(lista, c)
        tk.Label(lista, text="Colar e-mail e clicar numa mensagem colam no emulador, fazendo antes a gravação "
                 "em uso. Se o assunto tiver um código, o clique cola só o código.", font=p.fonte(-6), bg=t["bg"], fg=t["muted"], anchor="w", justify="left",
                 wraplength=240).pack(fill="x", pady=(4, 8))
        self.status(self.status_txt, self.status_tipo)

    # --- tecla de atalho da gravação

    def editar_atalho(self, pasta, nome):
        p, t = self.p, self.p.t
        caminho = arquivo_gravacao(pasta, nome)
        try:
            g = ler_gravacao(caminho)
        except (OSError, ValueError) as e:
            self.status(f"Não consegui ler {nome}: {e}", "erro")
            return
        chave = ("grav", pasta, nome)
        atalho, capturando = [g["atalho"]], [False]
        d = tk.Toplevel(self.win, bg=t["bg"], padx=18, pady=16)
        d.title("Tecla da gravação")
        d.attributes("-topmost", True)
        d.transient(self.win)
        d.geometry(f"+{self.win.winfo_rootx() + 10}+{self.win.winfo_rooty() + 60}")
        tk.Label(d, text="Tecla de atalho", font=p.fonte(2, "bold"), bg=t["bg"], fg=t["text"],
                 anchor="w").pack(fill="x")
        tk.Label(d, text=f"Gravação: {nome}  ·  pasta {pasta}", font=p.fonte(-4), bg=t["bg"], fg=t["muted"],
                 anchor="w", justify="left", wraplength=300).pack(fill="x", pady=(2, 10))

        linha_tecla = tk.Frame(d, bg=t["bg"])
        linha_tecla.pack(fill="x")
        btn_tecla = p.botao(linha_tecla, "", lambda: iniciar(), "neutro", fonte=p.fonte(-2, "bold"),
                            padx=12, pady=4)
        btn_tecla.pack(side="left")
        p.botao(linha_tecla, "Nenhuma", lambda: limpar(), "icone", fonte=p.fonte(-4), padx=6,
                pady=4).pack(side="left", padx=(4, 0))
        aviso = tk.Label(d, text="", font=p.fonte(-4), bg=t["bg"], fg=t["muted"], anchor="w", justify="left",
                         wraplength=300)
        aviso.pack(fill="x", pady=(4, 10))

        tk.Label(d, text="Ao apertar a tecla:", font=p.fonte(-2), bg=t["bg"], fg=t["text"],
                 anchor="w").pack(fill="x")
        var_acao = tk.StringVar(value=g["acao"])
        for valor, texto in (("replay", "Fazer o replay desta gravação (de novo = parar)"),
                             ("usar", "Usar esta gravação antes das mensagens")):
            tk.Radiobutton(d, text=texto, value=valor, variable=var_acao, font=p.fonte(-3), bg=t["bg"],
                           fg=t["text"], selectcolor=t["input"], activebackground=t["bg"],
                           activeforeground=t["text"], bd=0, highlightthickness=0, anchor="w",
                           justify="left", wraplength=300).pack(fill="x", pady=(2, 0))

        def mostrar():
            btn_tecla.label.configure(text=atalho[0]["nome"] if atalho[0] else "Clique para escolher")

        def iniciar():
            capturando[0] = True
            p.parar_atalhos()  # senão a própria tecla dispararia a mensagem ou gravação dela
            btn_tecla.label.configure(text="Aperte a tecla…")
            aviso.configure(text="Aperte a tecla ou combinação (ex.: F5, Num 1, Ctrl+1). Esc cancela.",
                            fg=t["muted"])
            d.focus_force()

        def terminar():
            capturando[0] = False
            p.registrar_atalhos()
            mostrar()

        def limpar():
            atalho[0] = None
            aviso.configure(text="Esta gravação vai ficar sem tecla.", fg=t["muted"])
            if capturando[0]:
                terminar()
            mostrar()

        def tecla(e):
            if not capturando[0]:
                return None
            if e.keysym == "Escape":
                aviso.configure(text="")
                terminar()
                return "break"
            novo, erro = atalho_do_evento(e)
            if erro:
                aviso.configure(text=erro, fg=t["erro"])
            elif novo:
                atalho[0] = novo
                dono = p.dono_atalho(novo["nome"], exceto=chave)
                aviso.configure(fg=t["muted"], text=(
                    f"{novo['nome']} estava {p.descrever_dono(dono)}. Ao salvar, ela fica sem tecla."
                    if dono else f"Tecla escolhida: {novo['nome']}."))
                terminar()
            return "break"

        def ao_fechar(e):
            if e.widget is d and capturando[0]:  # fechou no meio da escolha: religa os atalhos
                capturando[0] = False
                p.registrar_atalhos()

        def salvar(e=None):
            if capturando[0] and e is not None:
                return tecla(e)
            if atalho[0]:
                dono = p.dono_atalho(atalho[0]["nome"], exceto=chave)
                if dono:
                    p.tirar_atalho(dono)
            try:
                escrever_passos(caminho, g["passos"], atalho[0], var_acao.get())
            except OSError as ex:
                aviso.configure(text=f"Não consegui salvar: {ex}", fg=t["erro"])
                return "break"
            d.destroy()
            self.mudou()
            if atalho[0]:
                o_que = "faz o replay de" if var_acao.get() == "replay" else "coloca em uso"
                self.status(f"{atalho[0]['nome']} {o_que} {nome}.", "ok")
            else:
                self.status(f"{nome} ficou sem tecla.")
            return "break"

        def esc(e):
            if capturando[0]:
                return tecla(e)
            d.destroy()
            return "break"

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x", pady=(12, 0))
        p.botao(linha, "Cancelar", d.destroy, "neutro", pady=8).pack(side="left", fill="x", expand=True,
                                                                     padx=(0, 6))
        p.botao(linha, "Salvar", salvar, "primario", fonte=p.fonte(0, "bold"), pady=8).pack(
            side="left", fill="x", expand=True)
        mostrar()
        d.bind("<KeyPress>", tecla)
        d.bind("<Destroy>", ao_fechar)
        d.bind("<Control-Return>", salvar)
        d.bind("<Escape>", esc)
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        d.after(150, iniciar if not atalho[0] else (lambda: None))
        return d

    # --- menus e diálogo de nome

    def menu_geral(self, widget):
        m = self.p.novo_menu()
        m.add_command(label="Nova pasta…", command=self.nova_pasta)
        m.add_command(label="🧩 Montar gravação em blocos…", command=self.abrir_editor)
        m.add_command(label="Importar gravações…", command=self.importar)
        m.add_command(label="Abrir a pasta das gravações", command=self.abrir_pasta)
        m.add_command(label="Apagar gravações…", command=self.apagar_varias)
        m.add_separator()
        m.add_command(label="Esconder este painel", command=self.p.esconder_gravacoes)
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def menu_espera(self, widget):
        m = self.p.novo_menu()
        self.var_velocidade = tk.StringVar(value=self.cfg.get("velocidade_replay", VELOCIDADE_PADRAO))
        for chave, rotulo, _, _ in VELOCIDADES:
            m.add_radiobutton(label=rotulo, value=chave, variable=self.var_velocidade,
                              command=lambda c=chave: self.p.mudar_velocidade(c))
        m.add_separator()
        esperas = self.p.novo_menu()
        self.var_espera = tk.IntVar(value=self.cfg["espera_passos_ms"])
        for ms, rotulo in ESPERAS:
            esperas.add_radiobutton(label=rotulo, value=ms, variable=self.var_espera,
                                    command=lambda ms=ms: self.p.mudar_espera(ms))
        m.add_cascade(label="Espera mínima entre passos (no modo Rápido)", menu=esperas)
        m.tk_popup(widget.winfo_rootx(), widget.winfo_rooty() + widget.winfo_height())

    def menu_pasta(self, e, pasta, nomes):
        m = self.p.novo_menu()
        m.add_command(label="Gravar nova aqui", command=lambda: self.botao_gravar(pasta))
        m.add_command(label="🧩 Montar em blocos aqui", command=lambda: (setattr(self, "pasta_sel", pasta),
                                                                         self.abrir_editor()))
        m.add_command(label="Renomear pasta…", command=lambda: self.renomear_pasta(pasta))
        m.add_separator()
        m.add_command(label="Apagar pasta", command=lambda: self.apagar_pasta(pasta, nomes))
        m.tk_popup(e.x_root, e.y_root)

    def menu_gravacao(self, e, pasta, nome):
        m = self.p.novo_menu()
        em_uso = self.cfg.get("gravacao_ativa") == [pasta, nome]
        m.add_command(label="Parar de usar" if em_uso else "Usar antes das mensagens",
                      command=lambda: self.usar(pasta, nome))
        m.add_command(label="▶ Replay", command=lambda: self.repetir(pasta, nome))
        m.add_command(label="Testar até a caixa", command=lambda: self.testar(pasta, nome))
        m.add_separator()
        m.add_command(label="🧩 Editar em blocos…", command=lambda: self.abrir_editor(pasta, nome))
        m.add_command(label="Tecla de atalho…", command=lambda: self.editar_atalho(pasta, nome))
        m.add_command(label="Renomear…", command=lambda: self.renomear(pasta, nome))
        outras = [p for p, _ in listar_gravacoes() if p != pasta]
        if outras:
            sub = self.p.novo_menu()
            for destino in outras:
                sub.add_command(label=destino, command=lambda d=destino: self.mover(pasta, nome, d))
            m.add_cascade(label="Mover para", menu=sub)
        m.add_command(label="Duplicar", command=lambda: self.duplicar(pasta, nome))
        m.add_command(label="Exportar cópia…", command=lambda: self.exportar(pasta, nome))
        m.add_separator()
        m.add_command(label="Apagar…", command=lambda: self.apagar_varias((pasta, nome)))
        m.tk_popup(e.x_root, e.y_root)

    def pedir_nome(self, titulo, rotulo, inicial, aceitar, pastas=None, pasta_inicial=None,
                   txt_cancelar="Cancelar", ao_cancelar=None):
        """Pergunta um nome (e uma pasta). aceitar(nome, pasta) devolve um erro em texto ou None."""
        p, t = self.p, self.p.t
        d = tk.Toplevel(self.win, bg=t["bg"], padx=18, pady=16)
        d.title(titulo)
        d.attributes("-topmost", True)
        d.transient(self.win)
        d.geometry(f"+{self.win.winfo_rootx() + 10}+{self.win.winfo_rooty() + 60}")
        tk.Label(d, text=titulo, font=p.fonte(2, "bold"), bg=t["bg"], fg=t["text"], anchor="w").pack(fill="x")
        tk.Label(d, text=rotulo, font=p.fonte(-3), bg=t["bg"], fg=t["muted"], anchor="w").pack(fill="x", pady=(8, 2))
        moldura = tk.Frame(d, bg=t["accent"])
        moldura.pack(fill="x")
        var = tk.StringVar(value=inicial)
        ent = tk.Entry(moldura, textvariable=var, font=p.fonte(), bg=t["input"], fg=t["text"], width=24,
                       insertbackground=t["text"], relief="flat", bd=0, highlightthickness=0)
        ent.pack(fill="x", padx=1, pady=1, ipady=6, ipadx=6)
        var_pasta = None
        if pastas:
            tk.Label(d, text="Pasta", font=p.fonte(-3), bg=t["bg"], fg=t["muted"], anchor="w").pack(
                fill="x", pady=(10, 2))
            var_pasta = tk.StringVar(value=pasta_inicial)
            om = tk.OptionMenu(d, var_pasta, *pastas)
            om.configure(font=p.fonte(-1), bg=t["surface"], fg=t["text"], activebackground=t["hover"],
                         activeforeground=t["text"], highlightthickness=1, highlightbackground=t["border"],
                         relief="flat", anchor="w", bd=0)
            om["menu"].configure(font=p.fonte(-1), bg=t["surface"], fg=t["text"],
                                 activebackground=t["accent"], activeforeground=t["on_accent"])
            om.pack(fill="x")
        erro = tk.Label(d, text="", font=p.fonte(-4), bg=t["bg"], fg=t["erro"], anchor="w", justify="left",
                        wraplength=280)
        erro.pack(fill="x", pady=(6, 8))

        def ok(e=None):
            try:
                msg = aceitar(var.get(), var_pasta.get() if var_pasta else None)
            except OSError as ex:
                msg = f"Não consegui: {ex}"
            if msg:
                erro.configure(text=msg)
            else:
                d.destroy()
            return "break"

        def cancelar(e=None):
            d.destroy()
            if ao_cancelar:
                ao_cancelar()
            return "break"

        linha = tk.Frame(d, bg=t["bg"])
        linha.pack(fill="x")
        p.botao(linha, txt_cancelar, cancelar, "neutro", pady=8).pack(side="left", fill="x", expand=True, padx=(0, 6))
        p.botao(linha, "Salvar", ok, "primario", fonte=p.fonte(0, "bold"), pady=8).pack(
            side="left", fill="x", expand=True)
        d.bind("<Return>", ok)
        d.bind("<Escape>", cancelar)
        d.protocol("WM_DELETE_WINDOW", cancelar)
        d.update_idletasks()
        try:
            d.grab_set()
        except tk.TclError:
            d.after(100, lambda: d.grab_set() if d.winfo_exists() else None)
        ent.focus_set()
        ent.select_range(0, "end")
        return d

    # --- montagem

    def linha_pasta(self, pai, pasta, nomes):
        p, t = self.p, self.p.t
        fechada = pasta in self.cfg["pastas_fechadas"]
        sel = pasta == self.pasta_sel
        lbl = tk.Label(pai, text=f"{'▸' if fechada else '▾'}  {pasta}   ({len(nomes)})", cursor="hand2",
                       font=p.fonte(-2, "bold"), bg=t["bg"], fg=t["accent"] if sel else t["text"],
                       anchor="w", padx=4, pady=4)
        lbl.pack(fill="x", pady=(6, 2))
        lbl.bind("<Enter>", lambda e: lbl.configure(bg=t["hover"]))
        lbl.bind("<Leave>", lambda e: lbl.configure(bg=t["bg"]))
        lbl.bind("<Button-1>", lambda e: self.alternar_pasta(pasta))
        lbl.bind("<Button-3>", lambda e: self.menu_pasta(e, pasta, nomes))
        lbl.bind("<Button-2>", lambda e: self.menu_pasta(e, pasta, nomes))
        if not nomes and not fechada:
            tk.Label(pai, text="vazia: botão direito → Gravar nova aqui", font=p.fonte(-6), bg=t["bg"],
                     fg=t["muted"], anchor="w").pack(fill="x", padx=(22, 0))

    def linha_gravacao(self, pai, pasta, nome):
        p, t = self.p, self.p.t
        em_uso = self.cfg.get("gravacao_ativa") == [pasta, nome]
        tocando = self.repetindo == [pasta, nome]
        atalho, acao = None, "replay"
        try:
            g = ler_gravacao(arquivo_gravacao(pasta, nome))
            desc, atalho, acao = descrever_passos(g["passos"]), g["atalho"], g["acao"]
        except (OSError, ValueError):
            desc = "arquivo com problema"
        if atalho:
            desc = f"tecla {atalho['nome']}: {'replay' if acao == 'replay' else 'usar'} · " + desc
        borda = tk.Frame(pai, bg=t["accent"] if em_uso else t["border"])
        borda.pack(fill="x", pady=(0, 6), padx=(12, 0))
        corpo = tk.Frame(borda, bg=t["surface"], padx=10, pady=8, cursor="hand2")
        corpo.pack(fill="both", padx=1, pady=1)
        play = p.botao(corpo, "■" if tocando else "▶", lambda: self.repetir(pasta, nome),
                       "primario" if tocando else "neutro", fonte=p.fonte(-2), padx=10, pady=2)
        play.pack(side="right", anchor="n", padx=(8, 0))
        if atalho:
            tk.Label(corpo, text=atalho["nome"], font=p.fonte(-5, "bold"), bg=t["badge_bg"], fg=t["badge_fg"],
                     padx=5, pady=1).pack(side="right", anchor="n", padx=(6, 0), pady=(3, 0))
        titulo = tk.Label(corpo, text=("● " if em_uso else "○ ") + nome, cursor="hand2", anchor="w",
                          font=p.fonte(-1, "bold" if em_uso else "normal"), bg=t["surface"],
                          fg=t["accent"] if em_uso else t["text"], justify="left")
        titulo.pack(fill="x")
        sub = tk.Label(corpo, text=("em uso · " if em_uso else "") + desc, font=p.fonte(-6), bg=t["surface"],
                       fg=t["muted"], anchor="w", justify="left", wraplength=180, cursor="hand2")
        sub.pack(fill="x")
        self.descricoes.append(sub)
        superficie = [corpo, titulo, sub]

        def pintar(cor):
            for w in superficie:
                w.configure(bg=cor)

        def sair(e):
            if self.win.winfo_containing(e.x_root, e.y_root) not in superficie:
                pintar(t["surface"])

        for w in superficie:
            w.bind("<Enter>", lambda e: pintar(t["hover"]))
            w.bind("<Leave>", sair)
            w.bind("<Button-1>", lambda e: self.repetir(pasta, nome))  # clique = roda agora, ao vivo
            w.bind("<Button-3>", lambda e: self.menu_gravacao(e, pasta, nome))
            w.bind("<Button-2>", lambda e: self.menu_gravacao(e, pasta, nome))

    def invalidar(self):
        """Os dados mudaram: nenhuma página guardada vale mais (cada uma é montada de novo ao abrir)."""
        self._geracao += 1

    def _pagina_vale(self, aba):
        pag = self._paginas.get(aba)
        return (pag is not None and pag.winfo_exists() and pag.geracao == self._geracao
                and aba not in ABAS_AO_VIVO and not (aba == "contas" and self.assist)
                and time.monotonic() - pag.criada < PAGINA_VALE_S)

    @staticmethod
    def _e_widget(v):
        if isinstance(v, tk.Misc):
            return True
        return isinstance(v, (list, tuple)) and any(
            isinstance(x, tk.Misc) or (isinstance(x, tuple) and any(isinstance(y, tk.Misc) for y in x)) for x in v)

    def construir(self, trocando=False):
        """Monta a aba aberta numa página nova, escondida atrás da que está na tela, e só a traz para a frente
        pronta: a troca não pisca. trocando=True (clique numa aba): se a página dela já está montada e nada
        mudou desde então, só a traz para a frente."""
        p, area = self.p, self.area
        if not area.winfo_exists():
            return
        aba = self.cfg.get("aba_direita", "gravacoes")
        if not trocando and aba not in ABAS_AO_VIVO:  # as ao vivo se redesenham com dados só delas
            self.invalidar()
        p.construir_topo()  # as abas ficam no topo da janela única (mudar de aba por aqui também atualiza)
        p.mostrar_area(self)
        if aba == "mensagens":  # a aba Mensagens é do painel principal; esta área fica escondida
            return
        area.configure(bg=p.t["bg"])
        if trocando and self._pagina_vale(aba):
            pag = self._paginas[aba]
            self.__dict__.update(pag.estado)  # rótulos e listas que os construir_* guardaram desta página
            pag.lift()
            self.status(self.status_txt, self.status_tipo)
        else:
            antes = dict(self.__dict__)
            pag = Pagina(area, bg=p.t["bg"])
            pag.place(x=0, y=0, relwidth=1, relheight=1)
            pag.lower()  # monta escondida atrás da página que está na tela
            self.construido_em = time.monotonic()
            self.win = pag
            try:
                self._montar(aba)
            finally:
                self.win = area
            pag.estado = {k: v for k, v in self.__dict__.items()
                          if (k == "descricoes" or antes.get(k, pag) is not v) and self._e_widget(v)}
            pag.geracao, pag.criada = self._geracao, time.monotonic()
            area.update_idletasks()  # cria e desenha tudo ainda escondido
            pag.lift()
            self._paginas[aba], velha = pag, self._paginas.get(aba)
            if velha is not None and velha is not pag:
                p.root.after(30, velha.destroy)
        for k, outra in list(self._paginas.items()):  # as que não podem mais ser reaproveitadas saem
            if k != aba and not self._pagina_vale(k):
                del self._paginas[k]
                p.root.after(30, outra.destroy)
        p.root.after(60, self._limpar_rolaveis)

    def _limpar_rolaveis(self):
        for k, c in list(self.p.rolaveis.items()):  # listas roláveis de páginas que já saíram
            if not c.winfo_exists():
                del self.p.rolaveis[k]

    def _montar(self, aba):
        p, t, w = self.p, self.p.t, self.win
        self.descricoes = []
        no_cadastro = aba in dict(CADASTRO)
        if no_cadastro:  # Senhas · Bio · Fotos, como botões de troca embaixo das abas
            seg = tk.Frame(w, bg=t["bg"])
            seg.pack(fill="x", padx=14, pady=(10, 0))
            seg.columnconfigure(tuple(range(len(CADASTRO))), weight=1, uniform="seg")
            for k, (chave, nome) in enumerate(CADASTRO):
                on = chave == aba
                b = p.botao(seg, nome, lambda c=chave: self.mudar_aba(c), "primario" if on else "neutro",
                            fonte=p.fonte(-3, "bold" if on else "normal"), padx=2, pady=5)
                b.grid(row=0, column=k, sticky="ew", padx=(0 if k == 0 else 4, 0))
        construtores = {"proxies": self.construir_proxies, "status": self.construir_status, "emails": self.construir_emails, "senhas": self.construir_senhas,
                        "contas": self.construir_contas, "bio": self.construir_bio, "fotos": self.construir_fotos,
                        "empresa": self.construir_empresa, "caixinhas": self.construir_caixinhas}
        if aba in construtores:
            if aba not in ("contas", "empresa"):  # essas duas põem a faixa depois do subtítulo
                self.faixa_rotina()
            return construtores[aba]()
        ativa = self.cfg.get("gravacao_ativa")
        sub = (f"Em uso antes das mensagens: {ativa[1]} (botão direito → Parar de usar)" if ativa
               else "Clique numa gravação para ela rodar agora no emulador.")
        self.lbl_sub = tk.Label(w, text=sub, font=p.fonte(-5), bg=t["bg"], fg=t["muted"], anchor="w",
                                justify="left", wraplength=240)
        self.lbl_sub.pack(fill="x", padx=14, pady=(2, 10))

        self.rodape_status()

        acoes = tk.Frame(w, bg=t["bg"])
        acoes.pack(side="bottom", fill="x", padx=14, pady=(8, 4))
        acoes.columnconfigure((0, 1, 2), weight=1, uniform="a")
        g = self.gravacao
        if g:
            p.botao(acoes, ("● Gravando" if g.pronto else "Preparando…") + " · cancelar", self.botao_gravar,
                    pady=6).grid(row=0, column=0, columnspan=3, sticky="ew")
            p.botao(acoes, "Texto aqui", self.texto_aqui, "primario", fonte=p.fonte(-2, "bold"), pady=8).grid(
                row=1, column=0, sticky="ew", padx=(0, 6), pady=(6, 0))
            p.botao(acoes, "Desfazer", self.desfazer, fonte=p.fonte(-2), pady=8).grid(
                row=1, column=1, sticky="ew", padx=(0, 6), pady=(6, 0))
            p.botao(acoes, "Concluir", self.concluir, fonte=p.fonte(-2), pady=8).grid(
                row=1, column=2, sticky="ew", pady=(6, 0))
            p.botao(acoes, "🔑 Colar código do e-mail", self.codigo_na_gravacao, "primario",
                    fonte=p.fonte(-2, "bold"), pady=6).grid(row=3, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        else:
            p.botao(acoes, "● Gravar nova", lambda: self.botao_gravar(), "primario",
                    fonte=p.fonte(-1, "bold"), pady=8).grid(row=0, column=0, columnspan=2, sticky="ew",
                                                          padx=(0, 6))
            p.botao(acoes, "+ Pasta", self.nova_pasta, fonte=p.fonte(-1), pady=8).grid(
                row=0, column=2, sticky="ew")
            p.botao(acoes, "🧩 Montar em blocos", lambda: self.abrir_editor(), fonte=p.fonte(-2, "bold"),
                    pady=6).grid(row=1, column=0, columnspan=3, sticky="ew", pady=(6, 0))
            p.botao(acoes, "🗑 Apagar gravações…", self.apagar_varias, fonte=p.fonte(-3), pady=4).grid(
                row=2, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        chave = self.cfg.get("velocidade_replay", VELOCIDADE_PADRAO)
        curto = {"igual": "igual à gravação", "2x": "2× mais rápido", "rapido": "rápido"}.get(chave, chave)
        espera = p.botao(acoes, f"Velocidade do replay: {curto}  ▾",
                         lambda: self.menu_espera(espera), "icone", fonte=p.fonte(-4), pady=4)
        espera.grid(row=4, column=0, columnspan=3, sticky="ew", pady=(6, 0))
        tk.Frame(w, bg=t["border"], height=1).pack(side="bottom", fill="x")

        def largura(lw):
            for lbl in self.descricoes:
                lbl.configure(wraplength=max(80, lw - 90))
            self.lbl_status.configure(wraplength=max(100, lw - 30))
            self.lbl_sub.configure(wraplength=max(100, lw - 20))

        lista = p.lista_rolavel(w, largura)
        try:
            pastas = listar_gravacoes()
        except OSError as e:
            pastas = []
            self.status_txt, self.status_tipo = f"Não consegui ler as gravações: {e}", "erro"
        linhas = []
        for pasta, nomes in pastas:
            linhas.append((pasta, nomes, None))
            if pasta not in self.cfg["pastas_fechadas"]:
                linhas += [(pasta, nomes, nome) for nome in nomes]
        p.em_lotes(lista, linhas, lambda pai, l: self.linha_pasta(pai, l[0], l[1]) if l[2] is None
                   else self.linha_gravacao(pai, l[0], l[2]))
        self.nota_rodape(lista, "Clique ou ▶: roda agora, ao vivo. Botão direito: usar antes das mensagens, tecla "
                                "de atalho, editar em blocos, renomear, mover, duplicar, apagar.")
        self.status(self.status_txt, self.status_tipo)


def main(tudo=False):
    tudo = tudo or "--tudo" in sys.argv[1:]
    if WINDOWS:
        try:  # texto nítido em telas com escala > 100%
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            pass
    root = tk.Tk(className="PainelScalada")  # nome fixo da janela: casa com o ícone fixado na barra de tarefas
    instalar_registro_erros(root)
    registrar(f"painel aberto{' (IniciarTudo)' if tudo else ''}")
    try:
        Painel(root, tudo)
        root.mainloop()
    except Exception:
        registrar("ERRO fatal: o painel fechou", sys.exc_info())
        raise


if __name__ == "__main__":
    main()

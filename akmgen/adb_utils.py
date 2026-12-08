"""Fala com o celular pelo adb, do jeito que o painel precisa.

Diferenças do adb_utils.py solto do Akmgen-Win:
- o caminho do adb vem do painel (definir_adb), que já sabe achar o adb no PATH e no Android SDK;
- no Windows nada abre janela preta (CREATE_NO_WINDOW), porque o painel fica por cima do emulador;
- erro de adb vira AkmgenErro em vez de encerrar o programa (o painel mostra a frase no rodapé).
"""
import os
import re
import subprocess
import time

WINDOWS = os.name == "nt"
SEM_JANELA = subprocess.CREATE_NO_WINDOW if WINDOWS else 0

_adb = "adb"  # trocado por definir_adb(); "adb" = o do PATH


class AkmgenErro(Exception):
    """Algo não deu certo no celular. A mensagem é curta e em português, para o rodapé do painel."""


def definir_adb(caminho):
    """O painel diz qual adb usar (o mesmo que ele usa para tudo)."""
    global _adb
    if caminho:
        _adb = caminho


def caminho_adb():
    return _adb


def adb(*args, serial=None, timeout=30):
    """Roda o adb e devolve a saída. Levanta AkmgenErro se o adb falhar."""
    cmd = [_adb] + (["-s", serial] if serial else []) + [str(a) for a in args]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                           errors="replace", timeout=timeout, creationflags=SEM_JANELA)
    except FileNotFoundError:
        raise AkmgenErro("Não achei o adb (Android platform-tools).")
    except subprocess.TimeoutExpired:
        raise AkmgenErro("O celular não respondeu a tempo.")
    if r.returncode != 0:
        raise AkmgenErro((r.stderr or r.stdout).strip()[:200] or "Falha no adb.")
    return r.stdout


def shell(*args, serial=None, timeout=30):
    return adb("shell", *args, serial=serial, timeout=timeout).strip()


def tentar(*args, serial=None, timeout=30):
    """Como shell(), mas devolve "" em vez de levantar erro (para coisas que podem não existir)."""
    try:
        return shell(*args, serial=serial, timeout=timeout)
    except AkmgenErro:
        return ""


def celulares():
    """Seriais que o adb vê prontos ("device"), emulador primeiro."""
    try:
        saida = adb("devices", timeout=15)
    except AkmgenErro:
        return []
    prontos = [l.split("\t")[0] for l in saida.splitlines()[1:]
               if l.count("\t") and l.split("\t")[1].strip() == "device"]
    return sorted(prontos, key=lambda s: not s.startswith("emulator-"))


def um_celular(serial=None):
    """O serial a usar: o que o painel pediu, ou o primeiro emulador ligado. None se não há nenhum."""
    if serial:
        return serial
    achados = celulares()
    return achados[0] if achados else None


def ligado(serial=None, timeout=10):
    """O Android já terminou de iniciar?"""
    return tentar("getprop", "sys.boot_completed", serial=serial, timeout=timeout) == "1"


def esperar_boot(serial=None, limite_s=180):
    fim = time.monotonic() + limite_s
    while time.monotonic() < fim:
        if ligado(serial, timeout=5):
            return True
        time.sleep(2)
    return False


def props(serial=None):
    """Todas as propriedades do Android: {"ro.product.model": "Pixel 5", ...}."""
    bruto = tentar("getprop", serial=serial, timeout=20)
    return dict(re.findall(r"^\[([^\]]+)\]: \[([^\]]*)\]", bruto, re.M))


def virar_root(serial=None):
    """Tenta deixar o adb como root (precisa para mexer nas props do aparelho).

    Imagem "Play Store" do Android Studio não deixa: devolve False e o painel segue sem isso.
    """
    try:
        saida = adb("root", serial=serial, timeout=20).lower()
    except AkmgenErro:
        return False
    if "cannot run as root" in saida or "not allowed" in saida:
        return False
    if "restarting" in saida:  # o adbd reinicia: espera o celular voltar
        try:
            adb("wait-for-device", serial=serial, timeout=60)
        except AkmgenErro:
            return False
        time.sleep(1)
    return tentar("id", serial=serial, timeout=10).startswith("uid=0")


def pode_mudar_props(serial=None):
    """Dá para escrever propriedades ro.* neste celular? (testa numa propriedade de teste, sem estragar nada)"""
    teste = "ro.akmgen.teste"
    tentar("setprop", teste, "1", serial=serial, timeout=10)
    return tentar("getprop", teste, serial=serial, timeout=10) == "1"

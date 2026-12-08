"""📲 Criar o celular virtual do painel, quando não existe nenhum.

Veio do setup_emulador.py do Akmgen-Win. A primeira instalação no PC do cliente continua sendo o
instalador\\Instalar_Emulador.ps1 (ele baixa o SDK do zero, liga a aceleração do processador e avisa
quando precisa reiniciar o PC). Aqui ficam os passos que dão para fazer com o SDK já instalado:
instalar o que falta e criar o celular virtual — o caso de "o painel abriu e não há nenhum aparelho".

Os valores são os mesmos do instalador, de propósito: a tela 1080×2400 (420 dpi) é a das gravações.
"""
import os
import re
import shutil
import subprocess
from pathlib import Path

from .adb_utils import SEM_JANELA, WINDOWS, AkmgenErro

NOME_AVD = "Celular_Painel"          # o mesmo nome que o instalador cria
IMAGEM = "system-images;android-36.1;google_apis_playstore;x86_64"
APARELHO = "medium_phone"            # 1080×2400, 420 dpi: a tela que as gravações esperam
PACOTES = ("platform-tools", "emulator", IMAGEM)


def raizes_sdk():
    """Onde o Android SDK pode estar, na ordem em que vale procurar."""
    nomes = [os.environ.get("ANDROID_HOME"), os.environ.get("ANDROID_SDK_ROOT")]
    if WINDOWS:
        nomes.append(os.path.join(os.environ.get("LOCALAPPDATA", ""), "Android", "Sdk"))
    else:
        nomes += [os.path.expanduser("~/Android/Sdk"), os.path.expanduser("~/Library/Android/sdk")]
    return [Path(n) for n in nomes if n]


def achar_sdk(adb=""):
    """Pasta do SDK, deduzida do adb que o painel usa ou dos lugares de sempre. None se não achar."""
    if adb and os.path.isabs(adb):
        pasta = Path(adb).resolve().parent
        if pasta.name == "platform-tools":
            return pasta.parent
    for raiz in raizes_sdk():
        if raiz.exists() and (raiz / "platform-tools").exists():
            return raiz
    return None


def ferramenta(sdk, nome):
    """Caminho de sdkmanager/avdmanager/emulator dentro do SDK, ou "" se não estiver instalado."""
    exe = ".exe" if WINDOWS else ""
    bat = ".bat" if WINDOWS else ""
    tentativas = [sdk / "cmdline-tools" / "latest" / "bin" / f"{nome}{bat}",
                  sdk / "tools" / "bin" / f"{nome}{bat}",
                  sdk / "platform-tools" / f"{nome}{exe}",
                  sdk / "emulator" / f"{nome}{exe}"]
    achado = next((t for t in tentativas if t.exists()), None)
    return str(achado) if achado else (shutil.which(nome + bat) or shutil.which(nome) or "")


def _rodar(cmd, entrada="", timeout=3600):
    try:
        return subprocess.run(cmd, input=entrada, capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout, creationflags=SEM_JANELA)
    except FileNotFoundError:
        raise AkmgenErro(f"Não achei o {os.path.basename(cmd[0])} no Android SDK.")
    except subprocess.TimeoutExpired:
        raise AkmgenErro("O download do Android demorou demais. Dá para rodar de novo: ele continua de onde parou.")


def pasta_do_avd(nome=NOME_AVD):
    """Pasta <nome>.avd, se o celular virtual já existir."""
    homes = [os.environ.get("ANDROID_AVD_HOME"),
             os.path.join(os.environ.get("ANDROID_USER_HOME", ""), "avd") if os.environ.get("ANDROID_USER_HOME") else "",
             os.path.expanduser(os.path.join("~", ".android", "avd"))]
    for home in filter(None, homes):
        pasta = os.path.join(home, nome + ".avd")
        if os.path.isdir(pasta):
            return pasta
    return ""


def avds(sdk):
    """Nomes dos celulares virtuais já criados."""
    exe = ferramenta(sdk, "avdmanager")
    if not exe:
        return []
    r = _rodar([exe, "list", "avd", "-c"], entrada="no\n", timeout=120)
    return [l.strip() for l in r.stdout.splitlines() if re.fullmatch(r"[\w.\-]+", l.strip())]


def criar_aparelho(adb="", nome=NOME_AVD, avisar=lambda m: None, ajustar_config=None):
    """Instala o que falta no SDK e cria o celular virtual do painel.

    adb: o adb que o painel usa (serve para achar o SDK).
    ajustar_config: função que recebe o caminho do config.ini criado (o painel usa a dele, com o
                    CONFIG_LEVE e a memória/núcleos/vídeo escolhidos no ⚙).
    Devolve o nome do celular criado. Levanta AkmgenErro com uma frase simples quando não dá.
    """
    sdk = achar_sdk(adb)
    if not sdk:
        raise AkmgenErro("Não achei o emulador do Android no PC. Rode o \"1 - Instalar o emulador\".")
    sdkmanager = ferramenta(sdk, "sdkmanager")
    avdmanager = ferramenta(sdk, "avdmanager")
    if not sdkmanager or not avdmanager:
        raise AkmgenErro("Faltam as ferramentas do Android SDK (cmdline-tools). "
                         "Rode o \"1 - Instalar o emulador\" uma vez.")
    if nome in avds(sdk):
        avisar(f"O celular virtual \"{nome}\" já existe.")
        return nome

    sim = "y\n" * 40
    avisar("Aceitando as licenças do Android…")
    _rodar([sdkmanager, f"--sdk_root={sdk}", "--licenses"], entrada=sim, timeout=600)
    for pacote in PACOTES:
        avisar(f"Baixando {pacote.split(';')[0]}… (pode demorar, são uns 2,5 GB no total)")
        r = _rodar([sdkmanager, f"--sdk_root={sdk}", pacote], entrada=sim)
        if r.returncode != 0 and "Warning" not in (r.stderr or ""):
            raise AkmgenErro(f"O download de {pacote.split(';')[0]} não terminou. "
                             "Confira a internet e tente de novo.")

    avisar(f"Criando o celular virtual \"{nome}\"…")
    r = _rodar([avdmanager, "create", "avd", "-n", nome, "-k", IMAGEM, "-d", APARELHO, "--force"],
               entrada="no\n", timeout=600)
    pasta = pasta_do_avd(nome)
    if not pasta:
        raise AkmgenErro("Não consegui criar o celular virtual. "
                         "Rode o \"1 - Instalar o emulador\" para fazer tudo do zero.")
    config = os.path.join(pasta, "config.ini")
    if ajustar_config and os.path.isfile(config):
        ajustar_config(config)
    avisar(f"Celular virtual \"{nome}\" pronto.")
    return nome


def main(argv=None):
    """python -m akmgen.setup_emulador [--nome Celular_Painel]"""
    import argparse
    p = argparse.ArgumentParser(description="Criar o celular virtual do painel — Akmgen")
    p.add_argument("--nome", default=NOME_AVD)
    args = p.parse_args(argv)
    try:
        criar_aparelho(nome=args.nome, avisar=print)
    except AkmgenErro as e:
        print(f"ERRO: {e}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

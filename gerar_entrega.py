#!/usr/bin/env python3
"""Monta o pacote para o cliente: entrega\\PainelAcessivel.zip.

Uso:  python gerar_entrega.py           (Windows: precisa do dist\\IniciarTudo.exe, ver CONTEXTO_CLIENTE.md)
      python gerar_entrega.py --linux   (Linux + Waydroid: entrega\\PainelAcessivel-Linux.zip, vai o .py)

O pacote leva o painel, as gravações, as fotos, a lista de proxies e o instalador do emulador.
NÃO leva o emulador (licença do Android SDK) nem dados pessoais: do textos.json só passam as
preferências da lista PREFERENCIAS (contas, senhas, token de e-mail, proxies e caminhos deste PC ficam).
"""

import json
import os
import shutil
import sys
import zipfile

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.argv_original = list(sys.argv)
sys.argv =[os.path.join(AQUI, "painel_textos.py")]  # o painel calcula as pastas a partir daqui
import painel_textos as painel  # noqa: E402

DIST = os.path.join(AQUI, "dist")
SAIDA = os.path.join(AQUI, "entrega")
NOME = "PainelAcessivel"
AVD_CLIENTE = "Celular_Painel"  # o mesmo nome que o instalador cria

# Só estas chaves do textos.json vão para o cliente (o resto volta ao padrão do painel).
PREFERENCIAS = (
    "app_ao_ligar", "ram_emulador_mb", "gpu_emulador", "nucleos_emulador", "nucleos_4", "emulador_leve",
    "atalhos_acoes", "acoes_sugeridas", "achar_campos", "avancar_sozinho", "perfil_automatico",
    "fonte", "tema", "modo", "atalhos_globais", "acoplar", "lado", "atraso_colar_ms", "espera_passos_ms",
    "atraso_toque_ms", "painel_gravacoes", "aba_direita", "aba_cadastro", "curtir_auto_s", "emails_so_livres",
    "studio_prioridade", "senhas_listas", "bios", "dns_emulador", "akmgen_ao_ligar", "akmgen_aparelho", "akmgen_proxy", "akmgen_bateria",
    "akmgen_leve", "emu_aparelho_novo", "emu_marca", "emu_bateria", "emu_acelerometro", "emu_acel_ruido_g",
    "emu_modelo_fixo", "vsync_emulador",  # o aparelho sorteado (emu_perfil) não vai: o cliente sorteia o dele
)

BAT_INSTALAR = r"""@echo off
title Instalar o emulador
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0programa\Instalar_Emulador.ps1"
"""

BAT_ABRIR = r"""@echo off
start "" /D "%~dp0programa" "%~dp0programa\IniciarTudo.exe"
"""

LEIA_ME = """PAINEL ACESSÍVEL - COMO USAR
============================

SÓ NA PRIMEIRA VEZ
1. Clique duas vezes em "1 - Instalar o emulador.bat".
   Ele baixa o emulador de Android do Google (cerca de 2,5 GB) e cria o celular virtual.
   Demora. Pode deixar rodando. Precisa de internet.
2. Se ele pedir, clique em SIM e depois reinicie o computador.

TIKTOK
- Os instaladores do TikTok e do TikTok Studio já vêm na pasta programa\\apps.
- Com o celular ligado, use no painel o botão "♻ Limpar / reinstalar TikTok" e escolha
  "Desinstalar e reinstalar: os dois". O painel instala sozinho.

TODO DIA
- Clique duas vezes em "2 - Abrir o painel.bat".
  O painel abre e liga o celular sozinho. Na primeira vez o celular demora uns minutos.

SE O WINDOWS AVISAR "O Windows protegeu o computador"
- Clique em "Mais informações" e depois em "Executar assim mesmo".

TECLAS
- F1, F2, F3...: cada mensagem pronta tem a sua (aparece no canto da mensagem).
- F7: curtir automático liga/desliga.  F8: bio.  F9: senha.  F10: código do e-mail.
- F11: próximo passo para criar conta.

DÚVIDAS
- Os avisos aparecem embaixo do painel, em uma frase.
- Se algo der errado, mande o arquivo programa\\erros.log para quem instalou.
"""


def textos_limpos():
    with open(os.path.join(DIST, "textos.json"), encoding="utf-8-sig") as f:
        bruto = json.load(f)
    origem = bruto.get("config", {})
    config = {k: origem[k] for k in PREFERENCIAS if k in origem}
    config["avd"] = AVD_CLIENTE
    textos = painel.dar_teclas_padrao([dict(t) for t in painel.TEXTOS_EXEMPLO])
    return {"config": config, "textos": textos}


def copiar_pasta(origem, destino, extensoes=None):
    if not os.path.isdir(origem):
        return 0
    n = 0
    for raiz, _, arquivos in os.walk(origem):
        for a in arquivos:
            if extensoes and not a.lower().endswith(extensoes):
                continue
            rel = os.path.relpath(os.path.join(raiz, a), origem)
            alvo = os.path.join(destino, rel)
            os.makedirs(os.path.dirname(alvo), exist_ok=True)
            shutil.copy2(os.path.join(raiz, a), alvo)
            n += 1
    return n


def main():
    # python gerar_entrega.py [caminho\IniciarTudo.exe]  (padrão: dist\IniciarTudo.exe)
    exe = sys.argv_original[1] if len(sys.argv_original) > 1 else os.path.join(DIST, "IniciarTudo.exe")
    if not os.path.isfile(exe):
        sys.exit("Falta o dist\\IniciarTudo.exe. Gere com o PyInstaller antes.")
    pasta = os.path.join(SAIDA, NOME)
    shutil.rmtree(pasta, ignore_errors=True)
    prog = os.path.join(pasta, "programa")
    os.makedirs(prog)

    shutil.copy2(exe, prog)
    shutil.copy2(os.path.join(AQUI, "instalador", "Instalar_Emulador.ps1"), prog)  # com BOM: acentos no PS 5
    shutil.copy2(os.path.join(AQUI, painel.ARQ_PROXIES), prog)
    with open(os.path.join(prog, "textos.json"), "w", encoding="utf-8") as f:
        json.dump(textos_limpos(), f, ensure_ascii=False, indent=2)
    # Instaladores do TikTok e do TikTok Studio (os mesmos que o botão ♻ usa): vão para programa\apps,
    # a primeira pasta onde o painel procura.
    apps = []
    for pacote in painel.APPS_RESET:
        arq = painel.achar_instalador(pacote)
        if arq:
            os.makedirs(os.path.join(prog, "apps"), exist_ok=True)
            shutil.copy2(arq, os.path.join(prog, "apps"))
            apps.append(os.path.basename(arq))
        else:
            print(f"AVISO: sem instalador de {painel.nome_app(pacote)} (ponha em apps\\ ou Downloads).")
    n_grav = copiar_pasta(os.path.join(DIST, "gravacoes"), os.path.join(prog, "gravacoes"), (".json",))
    n_fotos = copiar_pasta(os.path.join(DIST, "fotos"), os.path.join(prog, "fotos"), (".jpg", ".jpeg", ".png"))
    for nome, conteudo in (("1 - Instalar o emulador.bat", BAT_INSTALAR), ("2 - Abrir o painel.bat", BAT_ABRIR)):
        with open(os.path.join(pasta, nome), "w", encoding="ascii", newline="\r\n") as f:
            f.write(conteudo)
    with open(os.path.join(pasta, "LEIA-ME.txt"), "w", encoding="utf-8-sig", newline="\r\n") as f:
        f.write(LEIA_ME)

    zip_caminho = os.path.join(SAIDA, NOME + ".zip")
    if os.path.exists(zip_caminho):
        os.remove(zip_caminho)
    with zipfile.ZipFile(zip_caminho, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for raiz, _, arquivos in os.walk(pasta):
            for a in arquivos:
                cheio = os.path.join(raiz, a)
                # APK/XAPK já são zip: comprimir de novo só gasta tempo
                modo = zipfile.ZIP_STORED if a.lower().endswith(painel.EXT_INSTALADOR) else zipfile.ZIP_DEFLATED
                z.write(cheio, os.path.relpath(cheio, SAIDA), compress_type=modo)
    print(f"Pronto: {zip_caminho} ({os.path.getsize(zip_caminho) / 1e6:.1f} MB) · "
          f"{n_grav} gravações, {n_fotos} fotos, apps: {', '.join(apps) or 'nenhum'}")


NOME_LINUX = "PainelAcessivel-Linux"

SH_INSTALAR = """#!/usr/bin/env bash
# Só na primeira vez: instala o Waydroid e o painel.
cd "$(dirname "$0")/programa" && bash instalar_linux.sh
read -r -p "Aperte Enter para fechar." _
"""

SH_ABRIR = """#!/usr/bin/env bash
cd "$HOME/PainelAcessivel" 2>/dev/null || cd "$(dirname "$0")/programa"
exec python3 painel_textos.py --tudo
"""

LEIA_ME_LINUX = """PAINEL ACESSÍVEL PARA LINUX (WAYDROID) - COMO USAR
===================================================

PRECISA
- Linux Mint, Ubuntu, Fedora ou Arch. No Linux Mint (Cinnamon, X11) o Waydroid abre numa janela
  em pé, que o painel cria sozinho. Numa sessão Wayland ele abre direto.
- Internet na primeira vez (o Android do Waydroid tem cerca de 1 GB).

SÓ NA PRIMEIRA VEZ (quem instala faz)
1. Abra um terminal nesta pasta e rode:   bash "1 - Instalar.sh"
   Ele pede a senha de administrador e instala tudo sozinho: Waydroid, adb, tradução ARM
   (para o TikTok abrir), janela em pé e o ícone "Painel Acessível".
2. No fim, saia da conta e entre de novo (ou reinicie). Assim as teclas F funcionam
   mesmo com o Waydroid em foco.

TODO DIA
- Clique duas vezes no ícone "Painel Acessível" da área de trabalho (ou abra pelo menu).
  O painel abre e liga o Waydroid sozinho, e conecta o adb sozinho.
  Se o GNOME perguntar, clique com o botão direito no ícone e escolha "Permitir executar".

TIKTOK
- Os instaladores vêm em ~/PainelAcessivel/apps. Com o Waydroid ligado, use no painel o botão
  "♻ Limpar / reinstalar TikTok" e escolha "Desinstalar e reinstalar: os dois".

TECLAS
- F1, F2, F3...: cada mensagem pronta tem a sua (aparece no canto da mensagem).
- F7: curtir automático liga/desliga.  F8: bio.  F9: senha.  F10: código do e-mail.
- F11: próximo passo para criar conta.

DIFERENÇAS PARA O WINDOWS
- No Linux Mint o painel gruda na lateral do Waydroid, como no Windows. Numa sessão Wayland
  ele não gruda: arraste as janelas para o lado uma vez.
- As gravações feitas no Windows servem (a tela do Waydroid fica em 1080×2400).

SE ALGO DER ERRADO
- Os avisos aparecem embaixo do painel, em uma frase.
- Mande o arquivo ~/PainelAcessivel/erros.log para quem instalou.
"""


def main_linux():
    """Pacote para Linux + Waydroid. Vai o .py (não há .exe), o instalador e os mesmos dados limpos."""
    pasta = os.path.join(SAIDA, NOME_LINUX)
    shutil.rmtree(pasta, ignore_errors=True)
    prog = os.path.join(pasta, "programa")
    os.makedirs(prog)
    copiar_pasta(os.path.join(AQUI, "akmgen"), os.path.join(prog, "akmgen"), (".py",))  # aparelho novo, bateria, SOCKS5
    for arq in ("painel_textos.py", "editor_blocos.py", "waydroid_linux.py", "iniciar_tudo.py", painel.ARQ_PROXIES,
                os.path.join("instalador", "instalar_linux.sh")):
        with open(os.path.join(AQUI, arq), "rb") as f:
            conteudo = f.read().replace(b"\r\n", b"\n")  # CRLF do Windows quebra o bash no Linux
        with open(os.path.join(prog, os.path.basename(arq)), "wb") as f:
            f.write(conteudo)
    limpos = textos_limpos()
    limpos["config"]["avd"] = "Waydroid"
    with open(os.path.join(prog, "textos.json"), "w", encoding="utf-8") as f:
        json.dump(limpos, f, ensure_ascii=False, indent=2)
    apps = []
    for pacote in painel.APPS_RESET:
        arq = painel.achar_instalador(pacote)
        if arq:
            os.makedirs(os.path.join(prog, "apps"), exist_ok=True)
            shutil.copy2(arq, os.path.join(prog, "apps"))
            apps.append(os.path.basename(arq))
        else:
            print(f"AVISO: sem instalador de {painel.nome_app(pacote)} (ponha em apps\\ ou Downloads).")
    n_grav = copiar_pasta(os.path.join(DIST, "gravacoes"), os.path.join(prog, "gravacoes"), (".json",))
    n_fotos = copiar_pasta(os.path.join(DIST, "fotos"), os.path.join(prog, "fotos"), (".jpg", ".jpeg", ".png"))
    for nome, conteudo in (("1 - Instalar.sh", SH_INSTALAR), ("2 - Abrir o painel.sh", SH_ABRIR),
                           ("LEIA-ME.txt", LEIA_ME_LINUX)):
        with open(os.path.join(pasta, nome), "w", encoding="utf-8", newline="\n") as f:
            f.write(conteudo)

    zip_caminho = os.path.join(SAIDA, NOME_LINUX + ".zip")
    if os.path.exists(zip_caminho):
        os.remove(zip_caminho)
    with zipfile.ZipFile(zip_caminho, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        for raiz, _, arquivos in os.walk(pasta):
            for a in arquivos:
                cheio = os.path.join(raiz, a)
                info = zipfile.ZipInfo.from_file(cheio, os.path.relpath(cheio, SAIDA))
                info.external_attr = (0o100755 if a.endswith((".sh", ".py")) else 0o100644) << 16  # permissão no Linux
                info.compress_type = (zipfile.ZIP_STORED if a.lower().endswith(painel.EXT_INSTALADOR)
                                      else zipfile.ZIP_DEFLATED)
                with open(cheio, "rb") as f:
                    z.writestr(info, f.read())
    print(f"Pronto: {zip_caminho} ({os.path.getsize(zip_caminho) / 1e6:.1f} MB) · "
          f"{n_grav} gravações, {n_fotos} fotos, apps: {', '.join(apps) or 'nenhum'}")


if __name__ == "__main__":
    if "--linux" in sys.argv_original[1:]:
        main_linux()
    else:
        main()

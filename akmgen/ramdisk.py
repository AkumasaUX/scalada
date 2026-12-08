"""📱 Modelo de Samsung/Pixel no emulador com Play Store, sem root.

Na imagem "Google Play" do Android Studio o adb não vira root, então o setprop do fingerprint.py não pega.
Aqui o modelo entra antes de o Android subir, pelo mecanismo oficial do Android de "ramdisk de debug":

- o painel monta uma cópia do ramdisk.img da imagem com dois arquivos a mais na raiz:
  /force_debuggable (vazio) e /adb_debug.prop (as propriedades do aparelho escolhido);
- o init do Android carrega o adb_debug.prop DEPOIS do build.prop, então o ro.product.model,
  o ro.build.fingerprint etc. passam a ser os do Samsung/Pixel para todos os apps, desde o boot;
- o Android só lê esse arquivo com o "bootloader destravado" (fs_mgr: verifiedbootstate=orange): o painel
  liga o emulador com -append-userspace-opt androidboot.verifiedbootstate=orange e -ramdisk <cópia>.
  (Com vbmeta.device_state=unlocked o Android 16 não lê; testado em 07/12/2026 na android-36.1 Play Store.)

Sem o arquivo userdebug_plat_sepolicy.cil o Android continua com a política de segurança normal
(o adb continua sem root): muda só o que está no adb_debug.prop.

O ramdisk.img da imagem nunca é alterado: a cópia fica na pasta do aparelho virtual. O original vem em
LZ4 ("legacy"); a cópia vai descompactada (o kernel aceita cpio puro), então não precisa de biblioteca.
O modelo só muda num boot a frio: o Quick Boot volta a memória do jeito que estava. O primeiro boot com um
fingerprint novo é mais lento (o Android acha que foi atualizado e reprocessa os apps); os seguintes, não.
"""
import hashlib
import os
import struct

LZ4_LEGACY = 0x184C2102
ARG_DESTRAVADO = "androidboot.verifiedbootstate=orange"
NOME_COPIA = "ramdisk-aparelho.img"


class RamdiskErro(Exception):
    """O ramdisk da imagem não está no formato esperado."""


def _lz4_bloco(src, saida):
    """Descompacta um bloco LZ4 (formato de bloco, sem cabeçalho) no fim de `saida` (bytearray)."""
    i, n = 0, len(src)
    while i < n:
        token = src[i]
        i += 1
        lit = token >> 4
        if lit == 15:
            while True:
                b = src[i]
                i += 1
                lit += b
                if b != 255:
                    break
        saida += src[i:i + lit]
        i += lit
        if i >= n:  # a última sequência só tem literais
            break
        desloc = src[i] | (src[i + 1] << 8)
        i += 2
        tam = token & 15
        if tam == 15:
            while True:
                b = src[i]
                i += 1
                tam += b
                if b != 255:
                    break
        tam += 4
        if desloc == 0 or desloc > len(saida):
            raise RamdiskErro("LZ4 com deslocamento inválido")
        ini = len(saida) - desloc
        if desloc >= tam:
            saida += saida[ini:ini + tam]
        else:  # cópia que se sobrepõe: o pedaço de `desloc` bytes se repete
            pedaco = bytes(saida[ini:])
            saida += (pedaco * (tam // desloc + 1))[:tam]


def descomprimir(dados):
    """ramdisk.img -> cpio puro. Aceita LZ4 legacy (o das imagens atuais) e cpio já descompactado."""
    if dados[:6] in (b"070701", b"070702"):
        return bytes(dados)
    if len(dados) < 4 or struct.unpack_from("<I", dados, 0)[0] != LZ4_LEGACY:
        raise RamdiskErro("ramdisk.img num formato que o painel não conhece (esperava LZ4)")
    saida = bytearray()
    i = 4
    while i + 4 <= len(dados):
        tam = struct.unpack_from("<I", dados, i)[0]
        i += 4
        if tam == LZ4_LEGACY:  # outro pedaço LZ4 emendado
            continue
        if tam == 0 or i + tam > len(dados):
            break  # fim (ou enchimento com zeros)
        _lz4_bloco(dados[i:i + tam], saida)
        i += tam
    if saida[:6] not in (b"070701", b"070702"):
        raise RamdiskErro("o ramdisk.img não tem um cpio dentro")
    return bytes(saida)


def _cpio_entrada(nome, dados, modo, ino):
    nome_b = nome.encode() + b"\0"
    campos = (ino, modo, 0, 0, 1, 0, len(dados), 0, 0, 0, 0, len(nome_b), 0)
    cab = b"070701" + b"".join(b"%08X" % c for c in campos)
    bloco = cab + nome_b
    bloco += b"\0" * (-len(bloco) % 4)
    bloco += dados + b"\0" * (-len(dados) % 4)
    return bloco


def cpio(arquivos):
    """Um cpio "newc" com arquivos na raiz: {nome: bytes}. Termina com o TRAILER!!!."""
    corpo = b"".join(_cpio_entrada(nome, dados, 0o100644, 0x7A6B0000 + k)
                     for k, (nome, dados) in enumerate(arquivos.items()))
    return corpo + _cpio_entrada("TRAILER!!!", b"", 0, 0)


# Nunca entram no ramdisk: o patch de segurança e a versão têm de ser os do Android que está rodando. Um patch
# mais velho (o SM-A605FN diz 2019-03-01 num Android 16) é "downgrade" para o KeyMint, que não libera as
# chaves da criptografia dos dados, e o Android não termina de ligar (visto em 07/12/2026).
PROIBIDAS = ("ro.build.version.security_patch", "ro.build.version.release", "ro.build.version.sdk",
             "ro.vendor.build.security_patch", "ro.debuggable", "ro.secure")


def texto_prop(props):
    """{"ro.product.model": "SM-A546B", ...} -> conteúdo do adb_debug.prop."""
    linhas = ["# Akmgen: aparelho do painel (lido pelo init depois do build.prop)"]
    linhas += [f"{k}={v}" for k, v in props.items() if k not in PROIBIDAS]
    return ("\n".join(linhas) + "\n").encode("utf-8")


def montar(original, destino, props):
    """Grava em `destino` o ramdisk original com /force_debuggable e /adb_debug.prop a mais.

    Não reescreve se o destino já é igual (mesmo original e mesmas props). Devolve True se gravou."""
    with open(original, "rb") as f:
        bruto = f.read()
    prop = texto_prop(props)
    # Nas imagens com /first_stage_ramdisk (Android 11+) o init troca de raiz para ela antes de procurar o
    # /force_debuggable: os arquivos vão nas duas raízes.
    extra = {}
    for raiz in ("", "first_stage_ramdisk/"):
        extra[raiz + "force_debuggable"] = b""
        extra[raiz + "adb_debug.prop"] = prop
    assinatura = hashlib.sha256(bruto + prop + b"v2").hexdigest()
    marca = destino + ".sha256"
    try:
        with open(marca, encoding="ascii") as f:
            if f.read().strip() == assinatura and os.path.isfile(destino):
                return False
    except OSError:
        pass
    base = descomprimir(bruto)
    base += b"\0" * (-len(base) % 4)  # o kernel quer o próximo cpio alinhado em 4 bytes
    temp = destino + ".novo"
    with open(temp, "wb") as f:
        f.write(base + cpio(extra))
    os.replace(temp, destino)
    with open(marca, "w", encoding="ascii") as f:
        f.write(assinatura)
    return True


def argumentos(caminho_ramdisk):
    """O que o emulador precisa receber para usar a cópia e o Android ler o adb_debug.prop."""
    return ["-ramdisk", caminho_ramdisk, "-append-userspace-opt", ARG_DESTRAVADO]


def _ler_ini(caminho):
    valores = {}
    try:
        with open(caminho, encoding="utf-8", errors="replace") as f:
            for linha in f:
                chave, igual, valor = linha.partition("=")
                if igual:
                    valores[chave.strip()] = valor.strip()
    except OSError:
        pass
    return valores


def pasta_imagem(pasta_avd, sdk):
    """Pasta da imagem do Android do aparelho (a do image.sysdir.1 do config.ini), ou None."""
    sysdir = _ler_ini(os.path.join(pasta_avd, "config.ini")).get("image.sysdir.1", "")
    if not sysdir:
        return None
    caminho = sysdir if os.path.isabs(sysdir) else os.path.join(sdk or "", sysdir)
    return caminho if os.path.isfile(os.path.join(caminho, "ramdisk.img")) else None


def release_da_imagem(pasta):
    """Versão do Android da imagem ("16"), lida do build.prop dela. "" se não achar."""
    return _ler_ini(os.path.join(pasta, "build.prop")).get("ro.build.version.release", "")


def preparar(pasta_avd, sdk, props):
    """Monta a cópia do ramdisk na pasta do aparelho e devolve os argumentos do emulador.

    Levanta RamdiskErro se a imagem não servir (o painel liga o emulador sem trocar o modelo)."""
    imagem = pasta_imagem(pasta_avd, sdk)
    if not imagem:
        raise RamdiskErro("não achei o ramdisk.img da imagem do aparelho")
    destino = os.path.join(pasta_avd, NOME_COPIA)
    montar(os.path.join(imagem, "ramdisk.img"), destino, props)
    return argumentos(destino)

"""📱 Aparelho novo: o celular passa a se apresentar como outro aparelho de verdade.

Veio do fingerprint.py do Akmgen-Win, corrigido em dois pontos que lá não funcionavam:

- Android ID: desde o Android 8 cada app vê o SEU Android ID, guardado no settings_ssaid.xml. O
  "settings put secure android_id" do script antigo não muda o que o TikTok vê. O jeito certo (o mesmo
  do waydroid-fingerprint.sh no Linux) é apagar o settings_ssaid.xml e reiniciar o Android: ele gera
  uma chave nova e todo app recebe um ID novo.
- Modelo: os apps leem o Build.MODEL guardado desde que o Android subiu. Sem reiniciar o Android,
  o setprop não aparece para eles. Por isso, depois das propriedades, o Android reinicia (stop/start:
  só o sistema, o emulador continua ligado, uns 30-60 s).

As duas coisas precisam do adb como root, ou seja, imagem "Google APIs". Na imagem "Play Store" (a do
Celular_Painel) o Android não deixa: aí o Android ID que os apps veem só muda reinstalando o emulador
do zero (wipe data), e o painel diz isso.

O número de telefone muda pelo console do emulador ("adb emu phonenumber"), sem root.
IMEI e MAC não são trocados porque os apps não conseguem lê-los: desde o Android 10 o IMEI exige uma
permissão que só apps do sistema têm, e o MAC que vai para a rede já é sorteado por rede Wi-Fi.

O release e o SDK do Android NÃO são trocados: eles têm de combinar com o sistema que está rodando,
senão o aparelho fica incoerente (Android 9 dizendo ser 13) e os apps desconfiam.
"""
import random
import secrets
import string
import time

from . import adb_utils as a
from .perfis import MARCAS, MARCAS_PADRAO, PERFIS

TIKTOK = ("com.zhiliaoapp.musically", "com.ss.android.tt.creator", "com.ss.android.ugc.trill")
SSAID = "/data/system/users/0/settings_ssaid.xml"  # o Android ID de cada app (Android 8+)
DDDS = ("11", "21", "31", "41", "48", "51", "61", "62", "71", "81", "85", "91", "92", "19", "27")


def listar_perfis(marca=""):
    """Nomes dos aparelhos da lista: de uma marca, de todas ("todas") ou, sem marca, de MARCAS_PADRAO."""
    if marca == "todas":
        return list(PERFIS)
    marcas = (marca,) if marca else MARCAS_PADRAO
    return [k for k, p in PERFIS.items() if p.get("marca") in marcas]


def escolher_perfil(pedido="", ultimo=""):
    """(nome, dados) de um aparelho: o pedido, um da marca pedida ("todas" = qualquer uma) ou, sem pedido,
    um Samsung ou Pixel sorteado (nunca o último usado)."""
    if pedido in PERFIS:
        return pedido, PERFIS[pedido]
    pool = listar_perfis(pedido)
    if not pool:
        raise a.AkmgenErro(f"Não tenho aparelho da marca \"{pedido}\". Tenho: {', '.join(MARCAS)}.")
    nome = random.choice([k for k in pool if k != ultimo] or pool)
    return nome, PERFIS[nome]


def gerar_serial():
    """Número de série do aparelho (letras e números, sem os que se confundem com 0 e 1)."""
    return "".join(secrets.choice(string.digits + "ABCDEFGHJKLMNPQRSTUVWXYZ") for _ in range(14))


def gerar_numero():
    """Celular brasileiro: 55 + DDD + 9 + 8 dígitos (só números, como o console do emulador quer)."""
    return "55" + random.choice(DDDS) + "9" + "".join(secrets.choice(string.digits) for _ in range(8))


def mostra_numero(n):
    """"5511987654321" -> "+55 11 98765-4321"."""
    return f"+{n[:2]} {n[2:4]} {n[4:9]}-{n[9:]}" if len(n) == 13 else n


def trocar_numero(serial):
    """Número de telefone novo pelo console do emulador (sem root). "" se não der (ex.: Waydroid)."""
    if not serial.startswith("emulator-"):
        return ""
    numero = gerar_numero()
    try:
        saida = a.adb("emu", "phonenumber", numero, serial=serial, timeout=15)
    except a.AkmgenErro:
        return ""
    return "" if "KO" in saida else numero


def reiniciar_android(serial, limite_s=150, avisar=lambda m: None):
    """Reinicia só o Android (o emulador continua ligado). Devolve True quando ele voltou."""
    avisar("Reiniciando o Android para o aparelho novo valer… (uns 30-60 s)")
    a.tentar("stop", serial=serial, timeout=60)
    a.tentar("start", serial=serial, timeout=60)
    time.sleep(5)
    fim = time.monotonic() + limite_s
    while time.monotonic() < fim:
        if (a.tentar("pm", "path", "android", serial=serial, timeout=10).startswith("package:")
                and a.tentar("service", "check", "settings", serial=serial, timeout=10).endswith(": found")):
            time.sleep(3)  # a tela inicial ainda está subindo
            return True
        time.sleep(2)
    return False


def props_do_perfil(perfil, release, serial=None):
    """As propriedades que descrevem o aparelho, já com o fingerprint montado.
    serial: número de série fixo (o painel guarda um por aparelho); None = sorteia."""
    brand, name = perfil["brand"], perfil["name"]
    device, model = perfil["device"], perfil["model"]
    bid, inc = perfil["id"], perfil["incremental"]
    fp = f"{brand}/{name}/{device}:{release}/{bid}/{inc}:user/release-keys"
    serial = serial or gerar_serial()
    props = {
        "ro.product.brand": brand,
        "ro.product.manufacturer": perfil["manufacturer"],
        "ro.product.name": name,
        "ro.product.device": device,
        "ro.product.model": model,
        "ro.build.product": device,
        "ro.build.description": f"{name}-user {release} {bid} {inc} release-keys",
        "ro.build.display.id": bid,
        "ro.build.id": bid,
        "ro.build.version.incremental": inc,
        "ro.build.tags": "release-keys",
        "ro.build.type": "user",
        "ro.build.fingerprint": fp,
        "ro.serialno": serial,
        "ro.boot.serialno": serial,
        "ro.debuggable": "0",   # o emulador se parece menos com emulador
        "ro.secure": "1",
    }
    if perfil.get("security_patch"):
        props["ro.build.version.security_patch"] = perfil["security_patch"]
    for parte in ("system", "vendor", "product", "odm"):  # as partições repetem os mesmos dados
        props[f"ro.product.{parte}.brand"] = brand
        props[f"ro.product.{parte}.manufacturer"] = perfil["manufacturer"]
        props[f"ro.product.{parte}.name"] = name
        props[f"ro.product.{parte}.device"] = device
        props[f"ro.product.{parte}.model"] = model
        props[f"ro.{parte}.build.fingerprint"] = fp
    return props, fp, serial


def limpar_tiktok(serial=None, pacotes=TIKTOK):
    """Apaga os dados do TikTok (como "Limpar armazenamento"). Devolve os pacotes limpos."""
    limpos = []
    instalados = a.tentar("pm", "list", "packages", serial=serial, timeout=30)
    for pkg in pacotes:
        if f"package:{pkg}" in instalados:
            a.tentar("pm", "clear", pkg, serial=serial, timeout=60)
            limpos.append(pkg)
    return limpos


def aparelho_novo(serial=None, pedido="", ultimo="", limpar=False, avisar=lambda m: None):
    """Dá uma identidade nova ao celular. Devolve o que mudou, para o painel contar numa frase.

    {"perfil", "modelo", "fingerprint", "serial_aparelho",
     "props": modelo novo valendo para os apps, "ids_por_app": Android ID novo para cada app,
     "numero": número de telefone novo ou "", "limpos": [pacotes], "aviso": "" ou a frase do que não deu}
    """
    serial = a.um_celular(serial)
    if not serial:
        raise a.AkmgenErro("Nenhum celular ligado.")
    nome, perfil = escolher_perfil(pedido, ultimo)
    release = a.tentar("getprop", "ro.build.version.release", serial=serial, timeout=10) or perfil["release"]
    props, fp, serial_aparelho = props_do_perfil(perfil, release)

    resultado = {"perfil": nome, "modelo": perfil["model"], "fingerprint": fp,
                 "serial_aparelho": serial_aparelho, "props": False, "ids_por_app": False,
                 "numero": "", "limpos": [], "aviso": ""}

    # 1. Modelo e Android ID de cada app: só com root (imagem Google APIs). As propriedades entram,
    #    o settings_ssaid.xml sai, e o Android reinicia para os apps verem as duas coisas.
    a.virar_root(serial)
    if a.pode_mudar_props(serial):
        avisar(f"Deixando o celular com cara de {perfil['model']}…")
        for chave, valor in props.items():
            a.tentar("setprop", chave, valor, serial=serial, timeout=10)
        a.tentar("rm", "-f", SSAID, SSAID + ".fallback", serial=serial, timeout=10)
        apagado = a.tentar("ls", SSAID, serial=serial, timeout=10) == ""  # arquivo sumiu = IDs novos ao reiniciar
        if reiniciar_android(serial, avisar=avisar):
            resultado["props"] = a.tentar("getprop", "ro.product.model", serial=serial, timeout=10) == perfil["model"]
            resultado["ids_por_app"] = apagado
        else:
            resultado["aviso"] = "O Android demorou para voltar depois da troca. Espere a tela inicial aparecer."
    else:
        resultado["aviso"] = ("Este celular virtual (com Play Store) não deixa trocar o modelo nem o Android ID "
                              "que os apps veem. Para isso: ♻ → 📱 Aparelho novo de verdade.")

    # 2. Número de telefone: pelo console do emulador, sem root.
    resultado["numero"] = trocar_numero(serial)

    # 3. Dados do TikTok (só se pedirem: o painel tem o botão ♻ para isso).
    if limpar:
        resultado["limpos"] = limpar_tiktok(serial)
    return resultado


def resumo(r):
    """Uma frase curta do que aconteceu, para o rodapé do painel."""
    partes = []
    if r["props"]:
        partes.append(f"aparelho agora é {r['modelo']}")
    if r["ids_por_app"]:
        partes.append("Android ID novo em cada app")
    if r["numero"]:
        partes.append(f"número {mostra_numero(r['numero'])}")
    if r["limpos"]:
        partes.append("dados do TikTok apagados")
    frase = "📱 " + ", ".join(partes) + "." if partes else "📱 Nada mudou no aparelho."
    return (frase + " " + r["aviso"]).strip()


def main(argv=None):
    """python -m akmgen.fingerprint [marca|aparelho] [--listar] [--limpar-tiktok]"""
    import argparse
    p = argparse.ArgumentParser(description="Aparelho novo (fingerprint) — Akmgen")
    p.add_argument("perfil", nargs="?", default="", help=f"aparelho ou marca ({', '.join(MARCAS)})")
    p.add_argument("--listar", action="store_true", help="mostra os aparelhos da lista")
    p.add_argument("--limpar-tiktok", action="store_true", help="apaga também os dados do TikTok")
    args = p.parse_args(argv)
    if args.listar:
        for k in sorted(PERFIS):
            print(f"  {k:16s} {PERFIS[k]['model']:16s} ({PERFIS[k].get('marca', '?')})")
        return 0
    try:
        r = aparelho_novo(pedido=args.perfil, limpar=args.limpar_tiktok, avisar=print)
    except a.AkmgenErro as e:
        print(f"ERRO: {e}")
        return 1
    print(resumo(r))
    print(f"  fingerprint: {r['fingerprint']}")
    print(f"  serial:      {r['serial_aparelho']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

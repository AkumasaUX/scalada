"""Akmgen dentro do painel: o que os scripts soltos do Akmgen-Win faziam no terminal.

| o que é | função daqui | onde o painel usa |
|---|---|---|
| 📱 aparelho novo (fingerprint) | `fingerprint.aparelho_novo` | ao ligar o emulador e no ⚙ |
| 📱 modelo Samsung/Pixel na imagem com Play Store | `ramdisk.preparar` | ao ligar o emulador (-ramdisk) |
| 🔋 bateria simulada | `bateria.Bateria` | ao ligar o emulador (thread) |
| 🎢 acelerômetro ±0,5 g | `acelerometro.Acelerometro` | ao ligar o emulador (thread, pelo console) |
| 🧦 proxy SOCKS5 | `proxy.conectar_socks5`, `proxy.testar_socks5` | ponte e aba 🌐 Proxies |
| 📲 criar o celular virtual | `setup_emulador.criar_aparelho` | quando não há nenhum aparelho |

Cada módulo também roda sozinho no terminal, para testar sem abrir o painel:

    python -m akmgen.fingerprint --listar
    python -m akmgen.bateria
    python -m akmgen.acelerometro
    python -m akmgen.proxy socks5://ip:porta:usuário:senha
    python -m akmgen.setup_emulador
    python -m akmgen.cli            # o fluxo inteiro, como o antigo akmgen.py

O painel passa o adb dele com `definir_adb()` antes de qualquer coisa.
"""
from . import acelerometro, bateria, fingerprint, proxy, ramdisk, setup_emulador
from .adb_utils import AkmgenErro, celulares, definir_adb, props, shell, tentar, um_celular
from .acelerometro import Acelerometro
from .bateria import Bateria, bateria_real
from .fingerprint import aparelho_novo, limpar_tiktok, listar_perfis, resumo
from .perfis import MARCAS, MARCAS_PADRAO, PERFIS
from .proxy import PREFIXO as PREFIXO_SOCKS
from .proxy import conectar_socks5, eh_socks, sem_prefixo, testar_socks5
from .setup_emulador import NOME_AVD, achar_sdk, criar_aparelho

__all__ = [
    "Acelerometro", "AkmgenErro", "Bateria", "acelerometro", "MARCAS", "MARCAS_PADRAO", "NOME_AVD", "PERFIS",
    "PREFIXO_SOCKS", "achar_sdk", "ramdisk",
    "aparelho_novo", "bateria", "bateria_real", "celulares", "conectar_socks5", "criar_aparelho",
    "definir_adb", "eh_socks", "fingerprint", "limpar_tiktok", "listar_perfis", "props", "proxy",
    "resumo", "sem_prefixo", "setup_emulador", "shell", "tentar", "testar_socks5", "um_celular",
]

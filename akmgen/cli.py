"""O fluxo inteiro no terminal, como o antigo akmgen.py: aparelho novo + bateria + resumo.

    python -m akmgen.cli              # aparelho novo e bateria simulada no celular ligado
    python -m akmgen.cli --perfil samsung
    python -m akmgen.cli --sem-bateria
    python -m akmgen.cli --parar      # devolve a bateria real

No dia a dia quem faz isso é o painel (⚙ → Ao ligar o emulador). Isto serve para testar sem abrir o painel.
"""
import argparse
import time

from . import adb_utils as a
from . import bateria as bt
from . import fingerprint as fp


def main(argv=None):
    p = argparse.ArgumentParser(description="Akmgen — aparelho novo + bateria")
    p.add_argument("--perfil", default="", help=f"aparelho ou marca ({', '.join(fp.MARCAS)})")
    p.add_argument("--sem-bateria", action="store_true", help="não simular a bateria")
    p.add_argument("--limpar-tiktok", action="store_true", help="apagar os dados do TikTok")
    p.add_argument("--parar", action="store_true", help="devolver a bateria real e sair")
    args = p.parse_args(argv)

    serial = a.um_celular()
    if not serial:
        print("ERRO: nenhum celular ligado (abra o emulador ou o Waydroid).")
        return 1
    if args.parar:
        bt.bateria_real(serial)
        print("Bateria real devolvida.")
        return 0

    print(f"Celular: {serial}")
    try:
        r = fp.aparelho_novo(serial, pedido=args.perfil, limpar=args.limpar_tiktok, avisar=print)
    except a.AkmgenErro as e:
        print(f"ERRO: {e}")
        return 1
    print(fp.resumo(r))
    print(f"  fingerprint: {r['fingerprint']}")

    if args.sem_bateria:
        return 0
    bateria = bt.Bateria(serial, avisar=print)
    bateria.comecar()
    print("Bateria simulada rodando. Ctrl+C para parar e devolver a real.")
    try:
        while bateria.viva:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        bateria.parar()
        print("\nBateria real devolvida.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

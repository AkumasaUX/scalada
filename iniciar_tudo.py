#!/usr/bin/env python3
"""Abre tudo de uma vez: o painel de mensagens, o painel de gravações e e-mails, e liga o emulador.

É o mesmo painel do painel_textos.py (mesmo textos.json e mesmas gravações, na mesma pasta).
"""

import painel_textos

if __name__ == "__main__":
    painel_textos.main(tudo=True)

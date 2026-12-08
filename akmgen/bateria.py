"""🔋 Bateria simulada: o celular virtual deixa de ficar eternamente em 100% na tomada.

Veio do bateria.py do Akmgen-Win, que era um processo à parte com arquivo de PID. Aqui é uma thread
dentro do painel: no PC do cliente o painel é um .exe sem Python, então não havia como abrir
"python bateria.py" em segundo plano. A thread morre junto com o painel (daemon) e o painel também a
para na mão (Bateria.parar) quando o emulador desliga ou quando a opção é desligada.

Comportamento igual ao do waydroid-bateria.sh: começa entre 40% e 95%, perde 1% a cada 2-5 min, e
quando chega perto de 20% "põe na tomada" até uns 80-95%, com a temperatura variando de leve.
"""
import random
import threading

from . import adb_utils as a


def bateria_real(serial=None):
    """Devolve a bateria de verdade (a do PC) ao celular."""
    a.tentar("dumpsys", "battery", "reset", serial=a.um_celular(serial), timeout=15)


class Bateria:
    """Simulador numa thread. Use: b = Bateria(serial); b.começar(); ... b.parar()."""

    def __init__(self, serial=None, avisar=lambda m: None):
        self.serial = serial
        self.avisar = avisar
        self.nivel = 0
        self.temp = 0
        self.carregando = False
        self._fim = threading.Event()
        self._thread = None

    @property
    def viva(self):
        return bool(self._thread and self._thread.is_alive())

    def comecar(self):
        if self.viva:
            return
        self._fim.clear()
        self._thread = threading.Thread(target=self._rodar, daemon=True, name="akmgen-bateria")
        self._thread.start()

    def parar(self, devolver_real=True):
        self._fim.set()
        if devolver_real:
            try:
                bateria_real(self.serial)
            except a.AkmgenErro:
                pass

    def _set(self, *args):
        a.tentar("dumpsys", "battery", *args, serial=self.serial, timeout=15)

    def _rodar(self):
        self.nivel = random.randint(40, 95)
        self.temp = random.randint(290, 319)   # décimos de grau: 29,0 °C a 31,9 °C
        alvo = 0
        try:
            self._set("unplug")
            self._aplicar()
        except Exception:
            return
        self.avisar(f"🔋 Bateria simulada: {self.nivel}%, {self.temp / 10:.1f} °C.")
        while not self._fim.is_set():
            if self.carregando:
                self._set("set", "ac", "1")
                self._set("set", "status", "2")          # 2 = carregando
                self.nivel = min(self.nivel + 1, 100)
                if self.nivel >= alvo:
                    self.carregando = False
                    self._set("unplug")
                espera = random.randint(50, 89)
                self.temp = self.temp + random.randint(0, 3) if self.temp < 360 else self.temp - 2
            else:
                self._set("set", "status", "3")          # 3 = fora da tomada
                self.nivel = max(self.nivel - 1, 0)
                if self.nivel <= random.randint(15, 25):
                    self.carregando = True
                    alvo = random.randint(80, 95)
                espera = random.randint(120, 299)
                self.temp = max(270, min(345, self.temp + random.randint(-3, 3)))
            self._aplicar()
            if not a.celulares():  # celular desligado: para sozinho
                return
            self._fim.wait(espera)

    def _aplicar(self):
        self._set("set", "level", self.nivel)
        self._set("set", "temp", self.temp)
        self._set("set", "counter", self.nivel * 30000)


def main(argv=None):
    """python -m akmgen.bateria [--parar]  (em primeiro plano, para testar no terminal)"""
    import argparse
    import time
    p = argparse.ArgumentParser(description="Bateria simulada — Akmgen")
    p.add_argument("--parar", action="store_true", help="devolve a bateria real e sai")
    args = p.parse_args(argv)
    serial = a.um_celular()
    if not serial:
        print("ERRO: nenhum celular ligado.")
        return 1
    if args.parar:
        bateria_real(serial)
        print("Bateria real devolvida.")
        return 0
    b = Bateria(serial, avisar=print)
    b.comecar()
    print("Ctrl+C para parar.")
    try:
        while b.viva:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        b.parar()
        print("\nBateria real devolvida.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

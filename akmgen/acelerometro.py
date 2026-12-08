"""🎢 Acelerômetro com tremida de mão (±0,5 g por eixo) no emulador do Android Studio.

No Waydroid quem faz isso é o waydroid-sensord (accel_ruido_g = 0.5 no sensores.conf). No emulador do
Android Studio o acelerômetro devolve sempre o mesmo valor, parado — coisa que celular de verdade, na
mão, nunca faz. Aqui uma thread manda leituras novas para o emulador ~10 vezes por segundo, com a mesma
conta do waydroid-sensord: gravidade do celular um pouco inclinado + "respiração" lenta da mão + ruído
fino + ruído uniforme de ±accel_ruido_g × 9,81 m/s² em cada eixo.

As leituras vão pelo console do emulador (TCP na porta do serial: emulator-5554 → 5554), numa conexão só,
com o token de ~/.emulator_console_auth_token — o mesmo caminho do "adb emu", sem abrir um processo a
cada leitura (o PC do cliente é fraco). Se o console não abrir, usa "adb emu" mais devagar (2 por segundo).
"""
import math
import os
import random
import socket
import threading
import time

from . import adb_utils as a

G = 9.80665
TOKEN = os.path.join(os.path.expanduser("~"), ".emulator_console_auth_token")


def leitura(t, pitch=15.0, roll=0.0, ruido_g=0.5, tremida=1.0):
    """(x, y, z) em m/s², como o waydroid-sensord calcula para o acelerômetro."""
    p = math.radians(pitch + 0.4 * math.sin(t * 0.7) * tremida)  # "respiração" lenta da mão
    r = math.radians(roll)
    gx = -G * math.cos(p) * math.sin(r)
    gy = G * math.sin(p)
    gz = G * math.cos(p) * math.cos(r)
    lim = ruido_g * G
    def eixo(g):
        return g + random.gauss(0, 0.03 * tremida) + (random.uniform(-lim, lim) if lim > 0 else 0.0)
    return eixo(gx), eixo(gy), eixo(gz)


class Console:
    """Conexão com o console do emulador (o mesmo do "adb emu"/telnet)."""

    def __init__(self, porta, timeout=5):
        self.s = socket.create_connection(("127.0.0.1", porta), timeout=timeout)
        self._buf = b""
        banner = self._ate_ok()
        if b"Authentication required" in banner:
            try:
                with open(TOKEN, encoding="utf-8") as f:
                    token = f.read().strip()
            except OSError:
                raise OSError("sem o token do console do emulador")
            if not self.comando(f"auth {token}"):
                raise OSError("o console do emulador recusou o token")

    def _ate_ok(self):
        while b"OK\r\n" not in self._buf and b"KO" not in self._buf:
            pedaco = self.s.recv(4096)
            if not pedaco:
                raise OSError("o console do emulador fechou")
            self._buf += pedaco
        resp, self._buf = self._buf, b""
        return resp

    def comando(self, texto):
        """Manda um comando e devolve True se o emulador respondeu OK."""
        self.s.sendall(texto.encode() + b"\n")
        return b"KO" not in self._ate_ok()

    def fechar(self):
        try:
            self.s.sendall(b"quit\n")
            self.s.close()
        except OSError:
            pass


class Acelerometro:
    """Use: ac = Acelerometro("emulator-5554"); ac.comecar(); ... ac.parar()."""

    def __init__(self, serial, ruido_g=0.5, pitch=15.0, roll=0.0, hz=10, avisar=lambda m: None):
        self.serial = serial
        self.ruido_g, self.pitch, self.roll = ruido_g, pitch, roll
        self.hz = hz
        self.avisar = avisar
        self.modo = ""          # "console" ou "adb", para o erros.log
        self.enviadas = 0
        self._fim = threading.Event()
        self._thread = None

    @property
    def viva(self):
        return bool(self._thread and self._thread.is_alive())

    def comecar(self):
        if self.viva or not str(self.serial).startswith("emulator-"):
            return  # só o emulador do Android Studio tem console (o Waydroid usa o waydroid-sensord)
        self._fim.clear()
        self._thread = threading.Thread(target=self._rodar, daemon=True, name="akmgen-acelerometro")
        self._thread.start()

    def parar(self, deixar_parado=True):
        """Para a tremida. deixar_parado=True deixa só a gravidade (sem ruído) no emulador."""
        self._fim.set()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=3)
        if deixar_parado and str(self.serial).startswith("emulator-"):
            x, y, z = leitura(0, self.pitch, self.roll, 0, 0)
            try:
                a.adb("emu", "sensor", "set", "acceleration", f"{x:.4f}:{y:.4f}:{z:.4f}",
                      serial=self.serial, timeout=10)
            except a.AkmgenErro:
                pass

    def _rodar(self):
        porta = int(str(self.serial).split("-")[1])
        console = None
        try:
            console = Console(porta)
            self.modo = "console"
        except OSError:
            self.modo = "adb"  # sem console: pelo adb, mais devagar
        intervalo = 1 / self.hz if console else 0.5
        self.avisar(f"🎢 Acelerômetro com tremida de mão (±{self.ruido_g:g} g).")
        inicio = time.monotonic()
        falhas = 0
        while not self._fim.is_set():
            x, y, z = leitura(time.monotonic() - inicio, self.pitch, self.roll, self.ruido_g)
            cmd = f"sensor set acceleration {x:.4f}:{y:.4f}:{z:.4f}"
            try:
                if console:
                    ok = console.comando(cmd)
                else:
                    ok = "KO" not in a.adb("emu", *cmd.split(), serial=self.serial, timeout=10)
            except (OSError, a.AkmgenErro):
                ok = False
            if ok:
                self.enviadas += 1
                falhas = 0
            else:
                falhas += 1
                if falhas >= 20:  # emulador desligou (ou não aceita): para sozinho
                    break
                if console:  # tenta abrir o console de novo
                    console.fechar()
                    try:
                        console = Console(porta)
                    except OSError:
                        console, self.modo, intervalo = None, "adb", 0.5
            self._fim.wait(intervalo)
        if console:
            console.fechar()


def main(argv=None):
    """python -m akmgen.acelerometro [--ruido 0.5]  (no emulador ligado, até Ctrl+C)"""
    import argparse
    p = argparse.ArgumentParser(description="Acelerômetro com tremida — Akmgen")
    p.add_argument("--ruido", type=float, default=0.5, help="ruído por eixo, em g (0.5 = ±0,5 g)")
    args = p.parse_args(argv)
    serial = next((s for s in a.celulares() if s.startswith("emulator-")), None)
    if not serial:
        print("ERRO: nenhum emulador do Android Studio ligado.")
        return 1
    ac = Acelerometro(serial, ruido_g=args.ruido, avisar=print)
    ac.comecar()
    try:
        while ac.viva:
            time.sleep(1)
            print(f"  {ac.enviadas} leituras enviadas ({ac.modo})", end="\r")
    except KeyboardInterrupt:
        pass
    finally:
        ac.parar()
        print("\nAcelerômetro parado (só a gravidade).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

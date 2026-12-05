"""Painel para trocar o IP (endereço ADB) do emulador e o Android ID.

Uso:  python painel_emulador.py
Requer: adb no PATH (ou informe o caminho no campo "ADB").
"""
import json
import os
import secrets
import subprocess
import threading
import tkinter as tk
from tkinter import ttk, messagebox

CONFIG = os.path.join(os.path.dirname(os.path.abspath(__file__)), "painel_emulador_config.json")
NO_WINDOW = 0x08000000 if os.name == "nt" else 0


def load_cfg():
    try:
        with open(CONFIG, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def save_cfg(data):
    try:
        with open(CONFIG, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
    except Exception:
        pass


class Painel(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("Painel do Emulador")
        self.resizable(False, False)
        cfg = load_cfg()

        self.adb = tk.StringVar(value=cfg.get("adb", "adb"))
        self.ip = tk.StringVar(value=cfg.get("ip", "127.0.0.1"))
        self.porta = tk.StringVar(value=cfg.get("porta", "5555"))
        self.android_id = tk.StringVar()
        self.usar_root = tk.BooleanVar(value=cfg.get("usar_root", True))

        pad = {"padx": 6, "pady": 4}

        # --- Conexão ---
        con = ttk.LabelFrame(self, text="Conexão (IP do emulador)")
        con.grid(row=0, column=0, sticky="ew", **pad)
        ttk.Label(con, text="ADB:").grid(row=0, column=0, sticky="w")
        ttk.Entry(con, textvariable=self.adb, width=40).grid(row=0, column=1, columnspan=3, sticky="ew")
        ttk.Label(con, text="IP:").grid(row=1, column=0, sticky="w")
        ttk.Entry(con, textvariable=self.ip, width=18).grid(row=1, column=1, sticky="w")
        ttk.Label(con, text="Porta:").grid(row=1, column=2, sticky="e")
        ttk.Entry(con, textvariable=self.porta, width=8).grid(row=1, column=3, sticky="w")
        bar = ttk.Frame(con)
        bar.grid(row=2, column=0, columnspan=4, pady=4)
        ttk.Button(bar, text="Conectar", command=lambda: self.bg(self.conectar)).pack(side="left", padx=2)
        ttk.Button(bar, text="Desconectar", command=lambda: self.bg(self.desconectar)).pack(side="left", padx=2)
        ttk.Button(bar, text="Listar dispositivos", command=lambda: self.bg(self.listar)).pack(side="left", padx=2)
        ttk.Button(bar, text="Detectar emulador", command=lambda: self.bg(self.detectar)).pack(side="left", padx=2)

        # --- Android ID ---
        aid = ttk.LabelFrame(self, text="Android ID")
        aid.grid(row=1, column=0, sticky="ew", **pad)
        ttk.Entry(aid, textvariable=self.android_id, width=24, font=("Consolas", 11)).grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Checkbutton(aid, text="Usar root (su) se necessário", variable=self.usar_root).grid(row=0, column=2, sticky="w", padx=6)
        bar2 = ttk.Frame(aid)
        bar2.grid(row=1, column=0, columnspan=3, pady=4)
        ttk.Button(bar2, text="Ler atual", command=lambda: self.bg(self.ler_id)).pack(side="left", padx=2)
        ttk.Button(bar2, text="Gerar aleatório", command=self.gerar_id).pack(side="left", padx=2)
        ttk.Button(bar2, text="Aplicar", command=lambda: self.bg(self.aplicar_id)).pack(side="left", padx=2)

        # --- IP (proxy) ---
        px = ttk.LabelFrame(self, text="IP novo (proxy) - um por linha: ip:porta")
        px.grid(row=2, column=0, sticky="ew", **pad)
        self.proxies = tk.Text(px, width=60, height=5, font=("Consolas", 9))
        self.proxies.grid(row=0, column=0, columnspan=2)
        self.proxies.insert("1.0", cfg.get("proxies", ""))
        self.proxy_idx = cfg.get("proxy_idx", -1)
        self.proxy_atual = tk.StringVar(value="Proxy atual: nenhum")
        ttk.Label(px, textvariable=self.proxy_atual).grid(row=1, column=0, columnspan=2, sticky="w")
        bar3 = ttk.Frame(px)
        bar3.grid(row=2, column=0, columnspan=2, pady=4)
        ttk.Button(bar3, text="Próximo IP", command=lambda: self.bg(self.proximo_proxy)).pack(side="left", padx=2)
        ttk.Button(bar3, text="IP aleatório", command=lambda: self.bg(lambda: self.proximo_proxy(aleatorio=True))).pack(side="left", padx=2)
        ttk.Button(bar3, text="Remover proxy", command=lambda: self.bg(self.remover_proxy)).pack(side="left", padx=2)
        ttk.Button(bar3, text="Ver proxy no emulador", command=lambda: self.bg(self.ver_proxy)).pack(side="left", padx=2)
        bar4 = ttk.Frame(px)
        bar4.grid(row=3, column=0, columnspan=2, pady=(0, 4))
        ttk.Button(bar4, text="Gerar da minha lista", command=lambda: self.bg(self.carregar_lista)).pack(side="left", padx=2)
        ttk.Button(bar4, text="Escolher arquivo...", command=self.escolher_lista).pack(side="left", padx=2)
        ttk.Button(bar4, text="Baixar proxies grátis (teste)", command=lambda: self.bg(self.baixar_gratis)).pack(side="left", padx=2)

        # --- Log ---
        self.log = tk.Text(self, width=62, height=12, state="disabled", font=("Consolas", 9))
        self.log.grid(row=3, column=0, **pad)

        self.protocol("WM_DELETE_WINDOW", self.fechar)

    # ---------- utilidades ----------
    def serial(self):
        return f"{self.ip.get().strip()}:{self.porta.get().strip()}"

    def escrever(self, msg):
        def _w():
            self.log.configure(state="normal")
            self.log.insert("end", msg + "\n")
            self.log.see("end")
            self.log.configure(state="disabled")
        self.after(0, _w)

    def bg(self, fn):
        threading.Thread(target=fn, daemon=True).start()

    def run(self, *args, device=True, timeout=15):
        cmd = [self.adb.get().strip() or "adb"]
        if device:
            cmd += ["-s", self.serial()]
        cmd += list(args)
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                               timeout=timeout, creationflags=NO_WINDOW)
            return (r.stdout + r.stderr).strip()
        except FileNotFoundError:
            return "ERRO: adb não encontrado. Informe o caminho completo no campo ADB."
        except subprocess.TimeoutExpired:
            return "ERRO: tempo esgotado."

    # ---------- ações ----------
    def conectar(self):
        self.escrever(f"> adb connect {self.serial()}")
        self.escrever(self.run("connect", self.serial(), device=False))

    def desconectar(self):
        self.escrever(f"> adb disconnect {self.serial()}")
        self.escrever(self.run("disconnect", self.serial(), device=False))

    def listar(self):
        self.escrever("> adb devices")
        self.escrever(self.run("devices", device=False))

    def dispositivos(self):
        out = self.run("devices", device=False)
        achados = []
        for linha in out.splitlines()[1:]:
            partes = linha.split()
            if len(partes) >= 2 and partes[1] == "device":
                achados.append(partes[0])
        return achados

    def conectado(self):
        if self.serial() in self.dispositivos():
            return True
        self.escrever(f"ERRO: {self.serial()} não está conectado. Use 'Detectar emulador' ou 'Conectar' antes.")
        return False

    def detectar(self):
        self.escrever("Procurando emulador...")
        achados = self.dispositivos()
        if not achados:
            # Portas padrão: LDPlayer/BlueStacks 5555.., MuMu 7555/16384.., Nox 62001.., MEmu 21503..
            portas = [5555, 5557, 5559, 5565, 7555, 16384, 16416, 62001, 62025, 21503]
            for p in portas:
                out = self.run("connect", f"127.0.0.1:{p}", device=False, timeout=5)
                if "connected to" in out and "cannot" not in out:
                    self.escrever(f"  encontrado em 127.0.0.1:{p}")
            achados = self.dispositivos()
        if not achados:
            self.escrever("Nenhum emulador encontrado. Confira se ele está aberto e com ADB/depuração ativada.")
            return
        self.escrever("Dispositivos conectados: " + ", ".join(achados))
        alvo = achados[0]
        if ":" in alvo:
            ip, porta = alvo.rsplit(":", 1)
            self.after(0, lambda: (self.ip.set(ip), self.porta.set(porta)))
            self.escrever(f"Usando {alvo}.")
        else:
            self.escrever(f"'{alvo}' é um serial local (ex.: emulator-5554); use o adb connect 127.0.0.1:<porta> do seu emulador.")

    def ler_id(self):
        if not self.conectado():
            return
        out = self.run("shell", "settings", "get", "secure", "android_id")
        self.escrever(f"Android ID atual: {out}")
        if out and "error" not in out.lower() and "ERRO" not in out:
            self.after(0, lambda: self.android_id.set(out.splitlines()[-1].strip()))

    def gerar_id(self):
        self.android_id.set(secrets.token_hex(8))

    def aplicar_id(self):
        novo = self.android_id.get().strip().lower()
        if len(novo) != 16 or any(c not in "0123456789abcdef" for c in novo):
            self.after(0, lambda: messagebox.showerror("Android ID", "Use 16 caracteres hexadecimais (0-9, a-f)."))
            return
        if not self.conectado():
            return
        self.escrever(f"Aplicando Android ID {novo} em {self.serial()}...")
        out = self.run("shell", "settings", "put", "secure", "android_id", novo)
        if out:
            self.escrever(out)
        atual = self.run("shell", "settings", "get", "secure", "android_id").strip()
        if atual != novo and self.usar_root.get():
            self.escrever("Sem efeito, tentando com root (su)...")
            out = self.run("shell", f"su -c 'settings put secure android_id {novo}'")
            if out:
                self.escrever(out)
            atual = self.run("shell", "settings", "get", "secure", "android_id").strip()
        if atual == novo:
            self.escrever("OK: Android ID alterado. Reinicie o app (ou o emulador) para ele ler o novo ID.")
        else:
            self.escrever(f"FALHOU: Android ID continua {atual}. Ative root no emulador e tente de novo.")

    # ---------- proxy ----------
    def lista_proxies(self):
        saida = []
        for l in self.proxies.get("1.0", "end").splitlines():
            l = l.strip()
            if not l or l.startswith("#") or l.lower().startswith("socks"):
                continue
            for pref in ("http://", "https://"):
                if l.lower().startswith(pref):
                    l = l[len(pref):]
            saida.append(l)
        return saida

    _meu_ip = None

    def meu_ip_real(self):
        """IP real do PC (sem proxy), consultado uma vez."""
        if self._meu_ip is None:
            import urllib.request
            try:
                with urllib.request.urlopen("http://api.ipify.org", timeout=8) as r:
                    Painel._meu_ip = r.read().decode().strip()
            except Exception:
                Painel._meu_ip = ""
        return self._meu_ip

    def ip_valido(self, ip):
        """Aceita só IP público de verdade e diferente do seu IP real."""
        import ipaddress
        try:
            end = ipaddress.ip_address(ip)
        except ValueError:
            return False
        return end.is_global and ip != self.meu_ip_real()

    def ip_publico(self, proxy):
        """Testa o proxy pelo PC e devolve o IP de saída (ou None)."""
        import urllib.request
        handler = urllib.request.ProxyHandler({"http": f"http://{proxy}", "https": f"http://{proxy}"})
        try:
            with urllib.request.build_opener(handler).open("http://api.ipify.org", timeout=8) as r:
                ip = r.read(64).decode(errors="ignore").strip()
        except Exception as e:
            self.escrever(f"  proxy {proxy} não respondeu ({e.__class__.__name__}).")
            return None
        if not self.ip_valido(ip):
            self.escrever(f"  proxy {proxy} devolveu IP inválido/falso ({ip[:20]}), pulando.")
            return None
        return ip

    FONTES_GRATIS = [
        "https://api.proxyscrape.com/v2/?request=displayproxies&protocol=http&timeout=5000&country=all&ssl=all&anonymity=all",
        "https://raw.githubusercontent.com/TheSpeedX/PROXY-List/master/http.txt",
        "https://raw.githubusercontent.com/monosans/proxy-list/main/proxies/http.txt",
    ]

    def baixar_gratis(self, quantos=15, max_testes=400):
        import urllib.request
        from concurrent.futures import ThreadPoolExecutor, as_completed
        self.escrever("Baixando listas de proxies grátis...")
        candidatos = set()
        for url in self.FONTES_GRATIS:
            try:
                with urllib.request.urlopen(url, timeout=15) as r:
                    for l in r.read().decode(errors="ignore").splitlines():
                        l = l.strip()
                        if l.count(":") == 1 and l.split(":")[1].isdigit():
                            candidatos.add(l)
            except Exception as e:
                self.escrever(f"  fonte falhou: {url.split('/')[2]} ({e.__class__.__name__})")
        if not candidatos:
            self.escrever("Nenhuma lista baixada.")
            return
        self.escrever(f"{len(candidatos)} proxies baixados.")
        self.testar_e_preencher(candidatos, quantos, max_testes)

    LISTA_PADRAO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "proxies_lista.txt")

    def escolher_lista(self):
        from tkinter import filedialog
        caminho = filedialog.askopenfilename(title="Lista de proxies",
                                             filetypes=[("Texto", "*.txt"), ("Todos", "*.*")])
        if caminho:
            self.bg(lambda: self.carregar_lista(caminho))

    def carregar_lista(self, caminho=None, quantos=15, max_testes=400):
        caminho = caminho or self.LISTA_PADRAO
        try:
            with open(caminho, "r", encoding="utf-8", errors="ignore") as f:
                linhas = [l.strip() for l in f if l.strip()]
        except FileNotFoundError:
            self.escrever(f"ERRO: arquivo não encontrado: {caminho}")
            return
        http, socks = set(), 0
        for l in linhas:
            low = l.lower()
            if low.startswith("socks"):
                socks += 1
                continue
            for pref in ("http://", "https://"):
                if low.startswith(pref):
                    l = l[len(pref):]
            if l.count(":") == 1 and l.split(":")[1].isdigit():
                http.add(l)
        self.escrever(f"Lista {os.path.basename(caminho)}: {len(http)} HTTP"
                      + (f", {socks} SOCKS ignorados (o Android só aceita proxy HTTP)." if socks else "."))
        if not http:
            return
        self.testar_e_preencher(http, quantos, max_testes)

    def testar_e_preencher(self, candidatos, quantos=15, max_testes=400):
        import urllib.request
        from concurrent.futures import ThreadPoolExecutor, as_completed
        lista = list(candidatos)
        secrets.SystemRandom().shuffle(lista)
        lista = lista[:max_testes]
        self.escrever(f"Testando {len(lista)} proxies (pode levar ~1 min)...")

        def testar(p):
            h = urllib.request.ProxyHandler({"http": f"http://{p}"})
            try:
                with urllib.request.build_opener(h).open("http://api.ipify.org", timeout=6) as r:
                    ip = r.read(64).decode(errors="ignore").strip()
                    return p if self.ip_valido(ip) else None
            except Exception:
                return None

        bons = []
        with ThreadPoolExecutor(max_workers=60) as ex:
            futs = [ex.submit(testar, p) for p in lista]
            for f in as_completed(futs):
                p = f.result()
                if p:
                    bons.append(p)
                    self.escrever(f"  OK {p}")
                    if len(bons) >= quantos:
                        for outro in futs:
                            outro.cancel()
                        break
        if not bons:
            self.escrever("Nenhum proxy grátis funcionou agora. Tente de novo daqui a pouco.")
            return

        def preencher():
            self.proxies.delete("1.0", "end")
            self.proxies.insert("1.0", "\n".join(bons))
            self.proxy_idx = -1
        self.after(0, preencher)
        self.escrever(f"{len(bons)} proxies funcionando colocados na lista. Agora use 'Próximo IP'.")

    def proximo_proxy(self, aleatorio=False):
        if not self.conectado():
            return
        lista = self.lista_proxies()
        if not lista:
            self.escrever("ERRO: cole pelo menos um proxy (ip:porta) na lista.")
            return
        ordem = list(range(len(lista)))
        if aleatorio:
            secrets.SystemRandom().shuffle(ordem)
        else:
            ordem = [(self.proxy_idx + 1 + i) % len(lista) for i in range(len(lista))]
        for i in ordem:
            proxy = lista[i]
            if ":" not in proxy:
                self.escrever(f"  ignorando '{proxy}' (use ip:porta).")
                continue
            self.escrever(f"Testando {proxy}...")
            ip = self.ip_publico(proxy)
            if not ip:
                continue
            self.run("shell", "settings", "put", "global", "http_proxy", proxy)
            aplicado = self.run("shell", "settings", "get", "global", "http_proxy").strip()
            if aplicado != proxy:
                self.escrever(f"FALHOU ao aplicar no emulador: {aplicado}")
                return
            self.proxy_idx = i
            self.after(0, lambda: self.proxy_atual.set(f"Proxy atual: {proxy}  ->  IP {ip}"))
            self.escrever(f"OK: emulador usando {proxy}. IP novo: {ip}. Reinicie o app para valer.")
            return
        self.escrever("Nenhum proxy da lista funcionou.")

    def remover_proxy(self):
        if not self.conectado():
            return
        self.run("shell", "settings", "put", "global", "http_proxy", ":0")
        self.after(0, lambda: self.proxy_atual.set("Proxy atual: nenhum"))
        self.escrever("Proxy removido: emulador voltou para o IP normal.")

    def ver_proxy(self):
        if not self.conectado():
            return
        out = self.run("shell", "settings", "get", "global", "http_proxy").strip()
        self.escrever(f"Proxy configurado no emulador: {out if out not in ('', 'null', ':0') else 'nenhum'}")

    def fechar(self):
        save_cfg({
            "proxies": self.proxies.get("1.0", "end").strip(),
            "proxy_idx": self.proxy_idx,
            "adb": self.adb.get(),
            "ip": self.ip.get(),
            "porta": self.porta.get(),
            "usar_root": self.usar_root.get(),
        })
        self.destroy()


if __name__ == "__main__":
    Painel().mainloop()

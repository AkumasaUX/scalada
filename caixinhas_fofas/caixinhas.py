"""Caixinhas fofas: escreva mensagens em caixinhas e envie para o mural.

- Abas próprias (Bom dia, Carinhos, Piadinhas...), cada uma com as suas caixinhas.
  "+ aba" cria outra; botão direito numa aba: renomear ou apagar.
- Cada aba começa com 2 caixinhas. "+ caixinha" aumenta o limite (até MAX_CAIXAS)
  e "- caixinha" tira a última.
- "Enviar" coloca a mensagem no mural e copia para a área de transferência.
- 📌 deixa a janela sempre por cima das outras.
Tudo fica salvo em caixinhas.json.
"""
import json
import time
import tkinter as tk
from tkinter import simpledialog
from pathlib import Path

ARQUIVO = Path(__file__).with_name("caixinhas.json")
CAIXAS_PADRAO = 2
MAX_CAIXAS = 300  # 100 contas de 3 campos
ABAS_PADRAO = ["Lote #1"]

ROSA = "#ffe4ef"
ROSA_FORTE = "#ff8fb8"
ROSA_ESCURO = "#ff6fa3"
LILAS = "#efe6ff"
TEXTO = "#5a3d55"
FONTE = ("Segoe UI", 11)


def carregar():
    try:
        dados = json.loads(ARQUIVO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        dados = {}
    abas = dados.get("abas")
    if not abas:
        abas = [{"nome": n, "caixas": []} for n in ABAS_PADRAO]
        if dados.get("caixas"):  # arquivo da versão sem abas
            abas[0]["caixas"] = list(dados["caixas"])
    for aba in abas:
        caixas = list(aba.get("caixas", []))[:MAX_CAIXAS]
        while len(caixas) < CAIXAS_PADRAO:
            caixas.append("")
        aba["caixas"] = caixas
    return {
        "abas": abas,
        "mural": list(dados.get("mural", [])),
        "por_cima": bool(dados.get("por_cima", True)),
        "aba_aberta": int(dados.get("aba_aberta", 0)),
    }


class Caixinhas(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("✉️ Caixinhas fofas")
        self.configure(bg=ROSA)
        self.minsize(400, 480)

        dados = carregar()
        self.abas = dados["abas"]           # [{"nome", "caixas": [str]}]
        self.mural_itens = dados["mural"]
        self.aberta = min(max(dados["aba_aberta"], 0), len(self.abas) - 1)
        self.caixas = []                    # widgets da aba aberta: [(quadro, Text)]
        self.por_cima = tk.BooleanVar(value=dados["por_cima"])

        # Topo
        topo = tk.Frame(self, bg=ROSA)
        topo.pack(fill="x", padx=12, pady=(12, 4))
        tk.Label(topo, text="Caixinhas fofas ✨", bg=ROSA, fg=TEXTO,
                 font=("Segoe UI", 14, "bold")).pack(side="left")
        tk.Checkbutton(topo, text="📌 por cima", variable=self.por_cima,
                       command=self._aplicar_por_cima, bg=ROSA, fg=TEXTO,
                       activebackground=ROSA, selectcolor="white",
                       font=FONTE).pack(side="right")

        # Barra de abas
        self.barra = tk.Frame(self, bg=ROSA)
        self.barra.pack(fill="x", padx=12, pady=(4, 0))

        # Botões das caixinhas
        botoes = tk.Frame(self, bg=ROSA)
        botoes.pack(fill="x", padx=12, pady=(8, 0))
        self.bt_mais = self._botao(botoes, "＋ caixinha", self.adicionar)
        self.bt_mais.pack(side="left", padx=(0, 6))
        self.bt_menos = self._botao(botoes, "－ caixinha", self.remover)
        self.bt_menos.pack(side="left")
        self.contador = tk.Label(botoes, bg=ROSA, fg=TEXTO, font=FONTE)
        self.contador.pack(side="right")

        self.area = tk.Frame(self, bg=ROSA)
        self.area.pack(fill="both", expand=True, padx=12, pady=8)

        # Mural
        tk.Label(self, text="🧸 Mural", bg=ROSA, fg=TEXTO,
                 font=("Segoe UI", 12, "bold")).pack(anchor="w", padx=12)
        self.mural = tk.Listbox(self, height=6, bg=LILAS, fg=TEXTO, font=FONTE,
                                borderwidth=0, highlightthickness=0)
        self.mural.pack(fill="both", padx=12, pady=(2, 4))
        for item in self.mural_itens:
            self.mural.insert("end", item)
        self.mural.see("end")
        self._botao(self, "Limpar mural", self.limpar_mural).pack(anchor="e", padx=12, pady=(0, 12))

        self._desenhar_barra()
        self._mostrar_aba(self.aberta)
        self._aplicar_por_cima()
        self.protocol("WM_DELETE_WINDOW", self.fechar)

    # ---------- helpers ----------
    def _botao(self, pai, texto, cmd, **kw):
        opts = dict(bg=ROSA_FORTE, fg="white", activebackground=ROSA_ESCURO,
                    activeforeground="white", relief="flat",
                    font=("Segoe UI", 10, "bold"), padx=10, pady=4, cursor="hand2")
        opts.update(kw)
        return tk.Button(pai, text=texto, command=cmd, **opts)

    def _aplicar_por_cima(self):
        self.attributes("-topmost", self.por_cima.get())
        self.salvar()

    # ---------- abas ----------
    def _desenhar_barra(self):
        for w in self.barra.winfo_children():
            w.destroy()
        for i, aba in enumerate(self.abas):
            ativa = i == self.aberta
            bt = self._botao(self.barra, aba["nome"], lambda i=i: self._trocar_aba(i),
                             bg=ROSA_ESCURO if ativa else "white",
                             fg="white" if ativa else TEXTO,
                             font=("Segoe UI", 10, "bold" if ativa else "normal"))
            bt.pack(side="left", padx=(0, 4), pady=2)
            bt.bind("<Button-3>", lambda e, i=i: self._menu_aba(e, i))
        self._botao(self.barra, "＋ aba", self.nova_aba, bg=LILAS, fg=TEXTO).pack(side="left", pady=2)

    def _guardar_aba_aberta(self):
        if self.caixas:
            self.abas[self.aberta]["caixas"] = [
                c.get("1.0", "end").rstrip("\n") for _, c in self.caixas]

    def _trocar_aba(self, i):
        if i == self.aberta:
            return
        self._guardar_aba_aberta()
        self.aberta = i
        self._desenhar_barra()
        self._mostrar_aba(i)
        self.salvar()

    def _mostrar_aba(self, i):
        for quadro, _ in self.caixas:
            quadro.destroy()
        self.caixas = []
        for texto in self.abas[i]["caixas"]:
            self._criar_caixa(texto)
        self._atualizar()

    def _menu_aba(self, evento, i):
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Renomear…", command=lambda: self.renomear_aba(i))
        menu.add_command(label="Apagar aba", command=lambda: self.apagar_aba(i),
                         state="normal" if len(self.abas) > 1 else "disabled")
        menu.tk_popup(evento.x_root, evento.y_root)

    def nova_aba(self):
        nome = simpledialog.askstring("Nova aba", "Nome da aba fofinha:", parent=self)
        if not nome or not nome.strip():
            return
        self._guardar_aba_aberta()
        self.abas.append({"nome": nome.strip(), "caixas": [""] * CAIXAS_PADRAO})
        self.aberta = len(self.abas) - 1
        self._desenhar_barra()
        self._mostrar_aba(self.aberta)
        self.salvar()

    def renomear_aba(self, i):
        nome = simpledialog.askstring("Renomear aba", "Novo nome:", parent=self,
                                      initialvalue=self.abas[i]["nome"])
        if nome and nome.strip():
            self.abas[i]["nome"] = nome.strip()
            self._desenhar_barra()
            self.salvar()

    def apagar_aba(self, i):
        if len(self.abas) <= 1:
            return
        self._guardar_aba_aberta()
        del self.abas[i]
        if self.aberta >= i and self.aberta > 0:
            self.aberta -= 1
        for quadro, _ in self.caixas:
            quadro.destroy()
        self.caixas = []  # para o salvar não gravar as caixinhas da aba apagada na outra
        self._desenhar_barra()
        self._mostrar_aba(self.aberta)
        self.salvar()

    # ---------- caixinhas ----------
    def _criar_caixa(self, texto=""):
        quadro = tk.Frame(self.area, bg=ROSA)
        quadro.pack(fill="x", pady=4)
        caixa = tk.Text(quadro, height=2, wrap="word", bg="white", fg=TEXTO, font=FONTE,
                        relief="flat", highlightthickness=2, highlightbackground=ROSA_FORTE,
                        highlightcolor=ROSA_ESCURO, padx=6, pady=4)
        caixa.insert("1.0", texto)
        caixa.pack(side="left", fill="x", expand=True)
        self._botao(quadro, "Enviar 💌", lambda c=caixa: self.enviar(c)).pack(side="left", padx=(6, 0))
        self.caixas.append((quadro, caixa))

    def adicionar(self):
        if len(self.caixas) >= MAX_CAIXAS:
            return
        self._criar_caixa()
        self._atualizar()
        self.salvar()

    def remover(self):
        if len(self.caixas) <= 1:
            return
        quadro, _ = self.caixas.pop()
        quadro.destroy()
        self._atualizar()
        self.salvar()

    def _atualizar(self):
        n = len(self.caixas)
        self.contador.configure(text=f"{n}/{MAX_CAIXAS} caixinhas")
        self.bt_mais.configure(state="normal" if n < MAX_CAIXAS else "disabled")
        self.bt_menos.configure(state="normal" if n > 1 else "disabled")

    # ---------- enviar / mural ----------
    def enviar(self, caixa):
        texto = caixa.get("1.0", "end").strip()
        if not texto:
            caixa.configure(highlightbackground="#c9a0ff")
            self.after(400, lambda: caixa.configure(highlightbackground=ROSA_FORTE))
            return
        item = f"{time.strftime('%H:%M')}  {texto}"
        self.mural_itens.append(item)
        self.mural.insert("end", item)
        self.mural.see("end")
        self.clipboard_clear()
        self.clipboard_append(texto)
        self.salvar()

    def limpar_mural(self):
        self.mural_itens.clear()
        self.mural.delete(0, "end")
        self.salvar()

    # ---------- salvar ----------
    def salvar(self):
        self._guardar_aba_aberta()
        dados = {
            "abas": self.abas,
            "mural": self.mural_itens[-200:],
            "por_cima": self.por_cima.get(),
            "aba_aberta": self.aberta,
        }
        ARQUIVO.write_text(json.dumps(dados, ensure_ascii=False, indent=2), encoding="utf-8")

    def fechar(self):
        self.salvar()
        self.destroy()


if __name__ == "__main__":
    Caixinhas().mainloop()

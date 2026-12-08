"""Editor de blocos das gravações: monta uma gravação ligando blocos com setas, como um fluxo.

Cada bloco é um passo da gravação (toque, tecla, botão do painel, pausa, o ponto do texto) ou uma
gravação inteira usada como um passo só ("↪ Gravação"). O fluxo sai do ▶ Início e segue as setas;
blocos sem seta chegando ficam "soltos": aparecem e são guardados, mas não rodam.

O arquivo continua o mesmo gravacoes/<pasta>/<nome>.json: os passos na ordem das setas e, em "editor",
onde cada bloco está na tela (as gravações feitas no ● Gravar nova abrem aqui também).

Só usa tkinter. O painel_textos passa ele mesmo como `pt` (o módulo), para não importar em círculo.
"""

import copy
import json
import os
import tkinter as tk
import tkinter.font as tkfont
from tkinter import messagebox

LARG, ALT = 210, 68          # tamanho de um bloco
INI_LARG, INI_ALT = 120, 48  # o ▶ Início
GRADE = 20
ESPACO_X, ESPACO_Y = 70, 46  # entre os blocos no ⟲ Organizar
TELA_PADRAO = (1080, 2400)

COR = {"inicio": "#22c55e", "tela": "#3b82f6", "tecla": "#8b5cf6", "espera": "#64748b",
       "texto": "#f59e0b", "conta": "#ec4899", "textos": "#10b981", "apps": "#f97316",
       "empresa": "#06b6d4", "gravacao": "#14b8a6"}
TECLAS = {4: ("◀", "Voltar"), 3: ("⌂", "Início do celular"), 187: ("▣", "Apps recentes")}

# (título, cor, [(ícone, rótulo, passo modelo)])
PALETA = [
    ("Tela do celular", "tela", [
        ("👆", "Toque", {"x": 540, "y": 1200, "espera_ms": 1000}),
        ("◀", "Voltar", {"tecla": 4, "espera_ms": 1000}),
        ("⌂", "Início do celular", {"tecla": 3, "espera_ms": 1000}),
        ("▣", "Apps recentes", {"tecla": 187, "espera_ms": 1000}),
        ("⏱", "Esperar", {"acao": "esperar", "segundos": 2}),
        ("✎", "Ponto do texto", {"texto": True}),
    ]),
    ("Conta e login", "conta", [
        ("▶", "Entrar pelo app", {"acao": "entrar_app"}),
        ("🌐", "Entrar pelo Chrome", {"acao": "entrar_chrome"}),
        ("@", "Colar e-mail", {"acao": "colar_email"}),
        ("🔒", "Colar senha", {"acao": "colar_senha"}),
        ("🔑", "Colar código do e-mail", {"acao": "colar_codigo"}),
    ]),
    ("Textos", "textos", [
        ("📋", "Colar texto", {"acao": "colar_texto", "texto": ""}),
        ("💬", "Mensagem", {"acao": "mensagem", "texto": "", "enter": False}),
        ("⎘", "Botão Colar", {"acao": "botao_colar"}),
        ("⏎", "Botão Enter", {"acao": "botao_enter"}),
        ("✱", "Gerar senha", {"acao": "gerar_senha"}),
        ("🔐", "Colar senha nova", {"acao": "colar_senha_nova"}),
        ("🎲", "Sortear bio", {"acao": "bio_sortear"}),
        ("✍", "Colar bio", {"acao": "bio", "frase": ""}),
    ]),
    ("Apps e internet", "apps", [
        ("⇆", "Trocar proxy", {"acao": "proxy"}),
        ("⊘", "Remover proxy", {"acao": "proxy_remover"}),
        ("♻", "Limpar app", {"acao": "limpar_apps"}),
        ("⟳", "Reinstalar app", {"acao": "reinstalar_apps"}),
        ("♥", "Curtir automático", {"acao": "curtir", "ligar": True}),
    ]),
    ("Empresa e fotos", "empresa", [
        ("⇄", "Gerenciador", {"acao": "gerenciador", "cnpj": ""}),
        ("✎", "Preencher empresa", {"acao": "empresa_preencher", "cnpj": ""}),
        ("🖼", "Imagem do CNPJ", {"acao": "empresa_galeria", "cnpj": ""}),
        ("📷", "Mandar foto", {"acao": "foto", "nome": ""}),
    ]),
]
MODELO_POR_ACAO = {m["acao"]: (ic, rot, cor) for _, cor, itens in PALETA for ic, rot, m in itens if "acao" in m}

# Campos que dá para mudar em cada botão do painel: (chave, rótulo, tipo)
CAMPOS = {
    "colar_texto": [("texto", "Texto", "multi"), ("direto", "Digitar direto (sem colar)", "bool")],
    "mensagem": [("texto", "Mensagem ({saudacao} vira Bom dia/Boa tarde)", "multi"),
                 ("enter", "Apertar Enter depois", "bool")],
    "bio": [("frase", "Frase da bio (vazio = a de Cadastro → Bio)", "multi")],
    "proxy": [("aleatorio", "Escolher um aleatório da lista", "bool")],
    "curtir": [("ligar", "Ligar (desmarcado = desligar)", "bool")],
    "foto": [("nome", "Arquivo da foto (de Cadastro → Fotos)", "linha")],
    "gerenciador": [("cnpj", "CNPJ da empresa (vazio = a primeira)", "linha")],
    "empresa_preencher": [("cnpj", "CNPJ da empresa (vazio = a primeira)", "linha")],
    "empresa_galeria": [("cnpj", "CNPJ da empresa (vazio = a primeira)", "linha")],
    "colar_email": [("email", "E-mail fixo (vazio = o da conta do ⚡)", "linha")],
    "colar_codigo": [("email", "E-mail do código (vazio = o da conta do ⚡)", "linha")],
    "limpar_apps": [("pacotes", "Apps, separados por vírgula (vazio = todos)", "lista")],
    "reinstalar_apps": [("pacotes", "Apps, separados por vírgula (vazio = todos)", "lista")],
}
DICAS = {
    "toque": "Toca neste ponto da tela. Clique no celular abaixo para escolher o lugar.",
    "tecla": "Aperta um botão do celular.",
    "esperar": "Segura o replay por um tempo (para uma tela carregar, um vídeo terminar…).",
    "texto": "Aqui entra a mensagem quando esta gravação roda antes das mensagens. "
             "Os blocos antes dele abrem a caixa; os de depois enviam.",
    "gravacao": "Roda outra gravação inteira como se fosse um passo só, quantas vezes quiser (🔁). "
                "Mudou a outra? Esta já usa a nova.",
    "entrar_app": "Faz o login pelo app com a conta escolhida no ⚡ (espera o login terminar).",
    "entrar_chrome": "Faz o login pelo Chrome com a conta escolhida no ⚡.",
    "colar_senha": "Cola a senha da conta do ⚡.",
    "colar_codigo": "Espera o código chegar no e-mail e cola sozinho.",
    "gerar_senha": "Gera uma senha nova (fica em Cadastro → Senhas).",
    "colar_senha_nova": "Cola a última senha gerada.",
    "bio_sortear": "Sorteia uma bio e cola.",
    "botao_colar": "O mesmo que o botão Colar do painel.",
    "botao_enter": "O mesmo que o botão Enter do painel.",
    "proxy_remover": "Tira o proxy do celular.",
    "limpar_apps": "Apaga os dados do app (espera terminar).",
    "reinstalar_apps": "Desinstala e instala o app de novo (espera terminar).",
}


def misturar(c1, c2, f):
    """Cor entre c1 e c2 (f=0 → c1, f=1 → c2)."""
    a = [int(c1[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(c2[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x + (y - x) * f):02x}" for x, y in zip(a, b))


def categoria(p):
    if p.get("texto") is True:
        return "texto"
    if "tecla" in p:
        return "tecla"
    if "x" in p:
        return "tela"
    a = p.get("acao")
    if a == "esperar":
        return "espera"
    if a == "gravacao":
        return "gravacao"
    return MODELO_POR_ACAO.get(a, ("", "", "textos"))[2]


def tipo(p):
    if p.get("texto") is True:
        return "texto"
    if "tecla" in p:
        return "tecla"
    if "x" in p:
        return "toque"
    return p.get("acao", "")


def retangulo_redondo(cv, x1, y1, x2, y2, r, **kw):
    pts = [x1 + r, y1, x2 - r, y1, x2, y1, x2, y1 + r, x2, y2 - r, x2, y2, x2 - r, y2, x1 + r, y2,
           x1, y2, x1, y2 - r, x1, y1 + r, x1, y1]
    return cv.create_polygon(pts, smooth=True, **kw)


class EditorBlocos:
    def __init__(self, pg, pt, pasta=None, nome=None):
        self.pg, self.pt, self.p = pg, pt, pg.p
        self.pasta, self.nome = pasta, nome
        self.atalho, self.acao_tecla = None, "replay"
        self.nos = {}    # id -> {"passo": {...} ou None no Início, "x", "y"}
        self.prox = {}   # id -> id: a seta que sai de cada bloco
        self.seq = 0
        self.sel = None        # bloco escolhido
        self.sel_seta = None   # id do bloco de onde sai a seta escolhida
        self.hist, self.futuro = [], []
        self.sujo = False
        self.arrasto = None    # {"modo": "mover"/"ligar"/"rolar", ...}
        self.editando = None   # bloco cujo inspetor já guardou o "desfazer" desta edição
        self.busca = tk.StringVar()
        tela = getattr(getattr(pt, "wd", None), "TELA", None)
        self.tela = tela if tela else TELA_PADRAO

        t = self.t
        self.win = tk.Toplevel(self.p.root, bg=t["bg"])
        self.win.attributes("-topmost", True)
        self.win.minsize(900, 540)
        geo = self.p.cfg.get("geometria_editor") or "1240x760"
        try:
            self.win.geometry(geo)
        except tk.TclError:
            self.win.geometry("1240x760")
        self.win.protocol("WM_DELETE_WINDOW", self.fechar)
        self.montar()
        try:
            self.carregar()
        except (OSError, ValueError) as e:
            messagebox.showerror("Editor de blocos", f"Não consegui abrir {nome}: {e}", parent=self.win)
            self.win.destroy()
            return
        self.atualizar_titulo()
        self.win.after(60, self.redesenhar)
        self.win.after(80, self.centralizar)

    @property
    def t(self):
        return self.p.t

    def fonte(self, d=0, peso="normal"):
        return self.p.fonte(d, peso)

    # ------------------------------------------------------------------ montagem da janela

    def montar(self):
        t, p = self.t, self.p
        topo = tk.Frame(self.win, bg=t["surface"], padx=14, pady=10)
        topo.pack(fill="x")
        tk.Label(topo, text="🧩", font=self.fonte(6), bg=t["surface"], fg=t["accent"]).pack(side="left")
        caixa_nome = tk.Frame(topo, bg=t["surface"])
        caixa_nome.pack(side="left", padx=(8, 0))
        self.lbl_nome = tk.Label(caixa_nome, text="", font=self.fonte(3, "bold"), bg=t["surface"], fg=t["text"],
                                 anchor="w")
        self.lbl_nome.pack(fill="x")
        self.lbl_sub = tk.Label(caixa_nome, text="", font=self.fonte(-4), bg=t["surface"], fg=t["muted"], anchor="w")
        self.lbl_sub.pack(fill="x")
        for texto, cmd, estilo in (("💾 Salvar", self.salvar, "primario"), ("▶ Testar", self.testar, "neutro"),
                                   ("⟲ Organizar", self.organizar, "neutro"), ("↷", self.refazer, "neutro"),
                                   ("↶ Desfazer", self.desfazer, "neutro")):
            p.botao(topo, texto, cmd, estilo, fonte=self.fonte(-1, "bold" if estilo == "primario" else "normal"),
                    pady=7).pack(side="right", padx=(8, 0))
        tk.Frame(self.win, bg=t["border"], height=1).pack(fill="x")

        corpo = tk.Frame(self.win, bg=t["bg"])
        corpo.pack(fill="both", expand=True)
        self.montar_paleta(corpo)
        tk.Frame(corpo, bg=t["border"], width=1).pack(side="left", fill="y")
        self.inspetor = tk.Frame(corpo, bg=t["surface"], width=300)
        self.inspetor.pack(side="right", fill="y")
        self.inspetor.pack_propagate(False)
        tk.Frame(corpo, bg=t["border"], width=1).pack(side="right", fill="y")
        self.cv = tk.Canvas(corpo, bg=t["bg"], highlightthickness=0, bd=0,
                            scrollregion=(-3000, -3000, 8000, 8000))
        self.cv.pack(side="left", fill="both", expand=True)

        tk.Frame(self.win, bg=t["border"], height=1).pack(fill="x")
        rodape = tk.Frame(self.win, bg=t["surface"], padx=14, pady=6)
        rodape.pack(fill="x")
        self.lbl_status = tk.Label(rodape, text="", font=self.fonte(-3), bg=t["surface"], fg=t["muted"], anchor="w")
        self.lbl_status.pack(side="left", fill="x", expand=True)
        tk.Label(rodape, text="Arraste do ● para ligar  ·  Del apaga  ·  Ctrl+D duplica  ·  arraste o fundo para andar",
                 font=self.fonte(-5), bg=t["surface"], fg=t["muted"]).pack(side="right")

        cv = self.cv
        cv.bind("<ButtonPress-1>", self.apertou)
        cv.bind("<B1-Motion>", self.arrastou)
        cv.bind("<ButtonRelease-1>", self.soltou)
        cv.bind("<Double-Button-1>", self.duplo)
        cv.bind("<Button-3>", self.menu_contexto)
        cv.bind("<Configure>", lambda e: self.desenhar_grade())
        self.win.bind("<MouseWheel>", self.roda)
        self.win.bind("<Button-4>", self.roda)
        self.win.bind("<Button-5>", self.roda)
        self.win.bind("<Delete>", self.tecla_apagar)
        self.win.bind("<BackSpace>", self.tecla_apagar)
        self.win.bind("<Control-z>", lambda e: self.desfazer())
        self.win.bind("<Control-y>", lambda e: self.refazer())
        self.win.bind("<Control-Z>", lambda e: self.refazer())
        self.win.bind("<Control-s>", lambda e: self.salvar())
        self.win.bind("<Control-d>", lambda e: self.duplicar(self.sel) if self.sel not in (None, "inicio") else None)
        self.win.bind("<Escape>", lambda e: self.escolher(None))
        self.mostrar_inspetor()

    def montar_paleta(self, corpo):
        t = self.t
        lado = tk.Frame(corpo, bg=t["surface"], width=236)
        lado.pack(side="left", fill="y")
        lado.pack_propagate(False)
        tk.Label(lado, text="Blocos", font=self.fonte(0, "bold"), bg=t["surface"], fg=t["text"], anchor="w",
                 padx=14).pack(fill="x", pady=(12, 0))
        tk.Label(lado, text="Clique num bloco para pôr depois do que está escolhido.", font=self.fonte(-5),
                 bg=t["surface"], fg=t["muted"], anchor="w", justify="left", wraplength=200, padx=14).pack(fill="x")
        moldura = tk.Frame(lado, bg=t["border"])
        moldura.pack(fill="x", padx=12, pady=(8, 6))
        ent = tk.Entry(moldura, textvariable=self.busca, font=self.fonte(-2), bg=t["input"], fg=t["text"],
                       insertbackground=t["text"], relief="flat", bd=0, highlightthickness=0)
        ent.pack(fill="x", padx=1, pady=1, ipady=5, ipadx=6)
        dica = tk.Label(moldura, text="🔍 Buscar bloco ou gravação", font=self.fonte(-3), bg=t["input"],
                        fg=t["muted"], cursor="xterm")
        dica.bind("<Button-1>", lambda e: ent.focus_set())

        def dica_aparece(e=None):
            if self.busca.get() or self.win.focus_get() is ent:
                dica.place_forget()
            else:
                dica.place(x=8, rely=0.5, anchor="w")
        ent.bind("<FocusIn>", lambda e: (moldura.configure(bg=t["accent"]), dica_aparece()))
        ent.bind("<FocusOut>", lambda e: (moldura.configure(bg=t["border"]), dica_aparece()))
        dica_aparece()
        self.busca.trace_add("write", lambda *a: (self.encher_paleta(), dica_aparece()))
        caixa = tk.Frame(lado, bg=t["surface"])
        caixa.pack(fill="both", expand=True)
        self.cv_paleta = tk.Canvas(caixa, bg=t["surface"], highlightthickness=0, bd=0, width=220)
        barra = tk.Scrollbar(caixa, command=self.cv_paleta.yview)
        self.cv_paleta.configure(yscrollcommand=barra.set)
        barra.pack(side="right", fill="y")
        self.cv_paleta.pack(side="left", fill="both", expand=True)
        self.lista_paleta = tk.Frame(self.cv_paleta, bg=t["surface"])
        self.id_lista = self.cv_paleta.create_window(0, 0, anchor="nw", window=self.lista_paleta)
        self.lista_paleta.bind("<Configure>", lambda e: self.cv_paleta.configure(
            scrollregion=self.cv_paleta.bbox("all")))
        self.cv_paleta.bind("<Configure>", lambda e: self.cv_paleta.itemconfigure(self.id_lista, width=e.width))
        self.encher_paleta()

    def encher_paleta(self):
        t = self.t
        for w in self.lista_paleta.winfo_children():
            w.destroy()
        busca = self.busca.get().strip().lower()
        secoes = [(tit, cor, [(ic, rot, m) for ic, rot, m in itens if busca in rot.lower()])
                  for tit, cor, itens in PALETA]
        gravs = []
        for pasta, nomes in self.pt.listar_gravacoes():
            for nome in nomes:
                if (pasta, nome) != (self.pasta, self.nome) and (busca in nome.lower() or busca in pasta.lower()):
                    gravs.append(("↪", f"{nome}", {"acao": "gravacao", "pasta": pasta, "nome": nome}, pasta))
        for tit, cor, itens in secoes:
            if itens:
                self.titulo_paleta(tit)
                for ic, rot, modelo in itens:
                    self.item_paleta(ic, rot, modelo, COR[cor])
        if gravs:
            self.titulo_paleta("Gravações (como um passo)")
            for ic, rot, modelo, pasta in gravs:
                self.item_paleta(ic, rot, modelo, COR["gravacao"], sub=pasta)
        if not any(i for _, _, i in secoes) and not gravs:
            tk.Label(self.lista_paleta, text="Nada com esse nome.", font=self.fonte(-3), bg=t["surface"],
                     fg=t["muted"], padx=14).pack(anchor="w", pady=8)

    def titulo_paleta(self, texto):
        t = self.t
        tk.Label(self.lista_paleta, text=texto.upper(), font=self.fonte(-5, "bold"), bg=t["surface"],
                 fg=t["muted"], anchor="w", padx=14).pack(fill="x", pady=(12, 4))

    def item_paleta(self, icone, rotulo, modelo, cor, sub=None):
        t = self.t
        linha = tk.Frame(self.lista_paleta, bg=t["surface"], cursor="hand2", padx=10, pady=3)
        linha.pack(fill="x", padx=4)
        bolinha = tk.Label(linha, text=icone, font=self.fonte(-2), width=2, bg=misturar(cor, t["surface"], 0.78),
                           fg=cor, cursor="hand2")
        bolinha.pack(side="left", ipady=2)
        textos = tk.Frame(linha, bg=t["surface"], cursor="hand2")
        textos.pack(side="left", fill="x", expand=True, padx=(8, 0))
        partes = [linha, textos, bolinha]
        lbl = tk.Label(textos, text=rotulo, font=self.fonte(-2), bg=t["surface"], fg=t["text"], anchor="w",
                       cursor="hand2")
        lbl.pack(fill="x")
        partes.append(lbl)
        if sub:
            s = tk.Label(textos, text=sub, font=self.fonte(-6), bg=t["surface"], fg=t["muted"], anchor="w",
                         cursor="hand2")
            s.pack(fill="x")
            partes.append(s)

        def cor_fundo(c):
            for w in partes:
                if w is not bolinha:
                    w.configure(bg=c)
        for w in partes:
            w.bind("<Enter>", lambda e: cor_fundo(t["hover"]))
            w.bind("<Leave>", lambda e: cor_fundo(t["surface"]))
            w.bind("<Button-1>", lambda e, m=modelo: self.adicionar(m))

    # ------------------------------------------------------------------ dados

    def novo_id(self):
        self.seq += 1
        return f"b{self.seq}"

    def carregar(self):
        passos, ed = [], {}
        if self.nome:
            caminho = self.pt.arquivo_gravacao(self.pasta, self.nome)
            with open(caminho, encoding="utf-8-sig") as f:
                dados = json.load(f)
            bruto = dados.get("passos") if isinstance(dados, dict) else dados
            passos = [p for p in bruto or [] if self.pt.passo_valido(p)]
            if isinstance(dados, dict):
                ed = dados.get("editor") if isinstance(dados.get("editor"), dict) else {}
                self.atalho = dados.get("atalho") if self.pt.atalho_valido(dados.get("atalho")) else None
                self.acao_tecla = dados.get("acao") if dados.get("acao") in self.pt.ACOES_GRAVACAO else "replay"
        ini = ed.get("inicio")
        ok_pos = lambda v: isinstance(v, list) and len(v) == 2 and all(isinstance(n, (int, float)) for n in v)
        self.nos["inicio"] = {"passo": None, "x": ini[0] if ok_pos(ini) else 40, "y": ini[1] if ok_pos(ini) else 40}
        pos = ed.get("pos") if isinstance(ed.get("pos"), list) else []
        anterior, sem_lugar = "inicio", False
        for n, p in enumerate(passos):
            i = self.novo_id()
            v = pos[n] if n < len(pos) and ok_pos(pos[n]) else None
            sem_lugar = sem_lugar or v is None
            self.nos[i] = {"passo": copy.deepcopy(p), "x": v[0] if v else 0, "y": v[1] if v else 0}
            self.prox[anterior] = i
            anterior = i
        for s in ed.get("soltos") or []:
            if isinstance(s, dict) and self.pt.passo_valido(s.get("passo")) and ok_pos(s.get("pos")):
                self.nos[self.novo_id()] = {"passo": copy.deepcopy(s["passo"]), "x": s["pos"][0], "y": s["pos"][1]}
        if sem_lugar:  # gravação do ● Gravar nova (ou de antes do editor): põe em fileiras
            self.organizar(guardar=False)
        if not passos:
            self.status("Gravação nova: clique nos blocos da esquerda para montar o caminho.")
        elif not any(p.get("texto") is True for p in passos):
            self.status(f"{len(passos)} blocos. Sem ✎ Ponto do texto: se usada antes das mensagens, o texto entra no fim.")
        else:
            self.status(f"{len(passos)} blocos.")

    def estado(self):
        return json.dumps({"nos": self.nos, "prox": self.prox, "seq": self.seq})

    def guardar(self):
        """Antes de mudar algo: guarda como estava (para o ↶ Desfazer)."""
        self.hist.append(self.estado())
        del self.hist[:-150]
        self.futuro.clear()
        self.sujo = True
        self.atualizar_titulo()

    def voltar_estado(self, txt):
        d = json.loads(txt)
        self.nos, self.prox, self.seq = d["nos"], d["prox"], d["seq"]
        if self.sel not in self.nos:
            self.sel = None
        self.sel_seta = None
        self.editando = None
        self.sujo = True
        self.atualizar_titulo()
        self.redesenhar()
        self.mostrar_inspetor()

    def desfazer(self):
        if not self.hist:
            return self.status("Nada para desfazer.")
        self.futuro.append(self.estado())
        self.voltar_estado(self.hist.pop())

    def refazer(self):
        if not self.futuro:
            return self.status("Nada para refazer.")
        self.hist.append(self.estado())
        self.voltar_estado(self.futuro.pop())

    def ordem(self):
        """Os blocos na ordem em que rodam: do Início, seguindo as setas."""
        saida, vistos, i = [], set(), "inicio"
        while i and i not in vistos and i in self.nos:
            vistos.add(i)
            saida.append(i)
            i = self.prox.get(i)
        return saida

    def anterior(self, i):
        return next((k for k, v in self.prox.items() if v == i), None)

    def atualizar_titulo(self):
        nome = self.nome or "Gravação nova"
        self.win.title(f"{'● ' if self.sujo else ''}{nome} · Editor de blocos")
        self.lbl_nome.configure(text=nome + ("  ●" if self.sujo else ""))
        self.lbl_sub.configure(text=(f"Pasta {self.pasta}" if self.nome else "Ainda não salva")
                               + ("  ·  mudanças não salvas" if self.sujo else ""))

    def status(self, texto, tipo="info"):
        t = self.t
        self.lbl_status.configure(text=texto, fg={"erro": t["erro"], "ok": t["ok"]}.get(tipo, t["muted"]))

    def resumo_status(self):
        ordem = self.ordem()[1:]
        soltos = len(self.nos) - 1 - len(ordem)
        seg = 0.0
        for i in ordem:
            p = self.nos[i]["passo"]
            seg += self.pt.segundos_espera(p) if p.get("acao") == "esperar" else p.get("espera_ms", 0) / 1000
        txt = f"{len(ordem)} bloco{'s' if len(ordem) != 1 else ''} no caminho"
        if soltos:
            txt += f"  ·  {soltos} solto{'s' if soltos != 1 else ''} (não roda{'m' if soltos != 1 else ''})"
        if seg >= 1:
            txt += f"  ·  esperas somam ~{seg:.0f} s"
        self.status(txt)

    # ------------------------------------------------------------------ desenho

    def desenhar_grade(self):
        cv, t = self.cv, self.t
        cv.delete("grade")
        x0, y0 = int(cv.canvasx(0)), int(cv.canvasy(0))
        x1, y1 = x0 + cv.winfo_width(), y0 + cv.winfo_height()
        cor = misturar(t["bg"], t["muted"], 0.35)
        for x in range(x0 - x0 % GRADE, x1 + GRADE, GRADE):
            for y in range(y0 - y0 % GRADE, y1 + GRADE, GRADE):
                cv.create_rectangle(x, y, x + 1, y + 1, outline="", fill=cor, tags="grade")
        cv.tag_lower("grade")

    def redesenhar(self):
        self.cv.delete("no", "seta")
        ordem = self.ordem()
        self.numeros = {i: n for n, i in enumerate(ordem)}
        for i in self.nos:
            self.desenhar_no(i)
        self.desenhar_setas()
        self.desenhar_grade()
        self.resumo_status()

    def tamanho(self, i):
        return (INI_LARG, INI_ALT) if i == "inicio" else (LARG, ALT)

    def porta(self, i, saida):
        x, y = self.nos[i]["x"], self.nos[i]["y"]
        w, h = self.tamanho(i)
        return (x + w, y + h / 2) if saida else (x, y + h / 2)

    def titulo_e_sub(self, p):
        tp = tipo(p)
        if tp == "texto":
            return "✎", "Ponto do texto", "a mensagem entra aqui"
        if tp == "tecla":
            ic, nome = TECLAS.get(p["tecla"], ("⌨", f"Tecla {p['tecla']}"))
            return ic, nome, f"espera {p.get('espera_ms', 0) / 1000:g} s antes".replace(".", ",")
        if tp == "toque":
            app = p.get("app", "")
            sub = f"x {p['x']} · y {p['y']}" + (f" · {app.split('.')[-1]}" if app else "")
            return "👆", "Toque", sub
        if tp == "esperar":
            return "⏱", "Esperar", f"{self.pt.segundos_espera(p):g} segundos".replace(".", ",")
        if tp == "gravacao":
            existe = os.path.exists(self.pt.arquivo_gravacao(p.get("pasta", ""), p.get("nome", "")))
            vezes, pausa = self.pt.vezes_gravacao(p), self.pt.pausa_gravacao(p)
            repete = (f"🔁 {vezes}×" + (f", pausa {pausa:g} s".replace(".", ",") if pausa else "") + " · ") if vezes > 1 else ""
            return "↪", p.get("nome", "?"), (f"{repete}gravação · {p.get('pasta', '')}" if existe else "⚠ não existe mais")
        ic, rot, _ = MODELO_POR_ACAO.get(tp, ("•", self.pt.NOMES_ACAO.get(tp, tp), ""))
        sub = "botão do painel"
        for chave, _, tipo_campo in CAMPOS.get(tp, []):
            v = p.get(chave)
            if tipo_campo != "bool" and v:
                sub = ", ".join(v) if isinstance(v, list) else str(v).replace("\n", " ")
                break
        return ic, rot, sub

    def cortar(self, texto, fonte, largura):
        cache = self.__dict__.setdefault("_fontes", {})
        f = cache.get(fonte) or cache.setdefault(fonte, tkfont.Font(root=self.win, font=fonte))
        if f.measure(texto) <= largura:
            return texto
        while texto and f.measure(texto + "…") > largura:
            texto = texto[:-1]
        return texto + "…"

    def desenhar_no(self, i):
        cv, t, no = self.cv, self.t, self.nos[i]
        x, y = no["x"], no["y"]
        w, h = self.tamanho(i)
        tag = ("no", f"n{i}")
        escolhido = self.sel == i
        if i == "inicio":
            cor = COR["inicio"]
            retangulo_redondo(cv, x + 2, y + 3, x + w + 2, y + h + 3, 22, fill=misturar(t["bg"], "#000000", 0.12),
                              outline="", tags=tag)
            retangulo_redondo(cv, x, y, x + w, y + h, 22, fill=cor, outline=t["accent"] if escolhido else cor,
                              width=2, tags=tag)
            cv.create_text(x + w / 2, y + h / 2, text="▶  Início", font=self.fonte(0, "bold"), fill="#ffffff", tags=tag)
            self.desenhar_porta(i, True)
            return
        p = no["passo"]
        cor = COR[categoria(p)]
        ligado = i in self.numeros
        fundo = t["surface"] if ligado else misturar(t["surface"], t["bg"], 0.6)
        retangulo_redondo(cv, x + 2, y + 4, x + w + 2, y + h + 4, 14, fill=misturar(t["bg"], "#000000", 0.10),
                          outline="", tags=tag)
        retangulo_redondo(cv, x, y, x + w, y + h, 14, fill=fundo,
                          outline=t["accent"] if escolhido else (t["border"] if ligado else t["muted"]),
                          width=2 if escolhido else 1, dash=() if ligado else (4, 3), tags=tag)
        cv.create_rectangle(x + 1, y + 12, x + 5, y + h - 12, fill=cor, outline="", tags=tag)
        ic, titulo, sub = self.titulo_e_sub(p)
        cv.create_oval(x + 14, y + h / 2 - 17, x + 48, y + h / 2 + 17, fill=misturar(cor, t["surface"], 0.8),
                       outline="", tags=tag)
        cv.create_text(x + 31, y + h / 2, text=ic, font=self.fonte(1), fill=cor, tags=tag)
        f_tit, f_sub = self.fonte(-1, "bold"), self.fonte(-4)
        cv.create_text(x + 58, y + 24, text=self.cortar(titulo, f_tit, w - 92), font=f_tit, anchor="w",
                       fill=t["text"] if ligado else t["muted"], tags=tag)
        cv.create_text(x + 58, y + 46, text=self.cortar(sub, f_sub, w - 70), font=f_sub, anchor="w",
                       fill=t["erro"] if sub.startswith("⚠") else t["muted"], tags=tag)
        cv.create_text(x + w - 12, y + 14, text=str(self.numeros[i]) if ligado else "solto",
                       font=self.fonte(-5, "bold"), anchor="e", fill=cor if ligado else t["muted"], tags=tag)
        self.desenhar_porta(i, False)
        self.desenhar_porta(i, True)
        cv.tag_bind(f"n{i}", "<Enter>", lambda e: cv.configure(cursor="fleur"))
        cv.tag_bind(f"n{i}", "<Leave>", lambda e: cv.configure(cursor=""))

    def desenhar_porta(self, i, saida):
        cv, t = self.cv, self.t
        px, py = self.porta(i, saida)
        tem = (i in self.prox) if saida else (self.anterior(i) is not None)
        cor = COR["inicio"] if i == "inicio" else COR[categoria(self.nos[i]["passo"])]
        tag = ("no", f"n{i}", "porta_saida" if saida else "porta_entrada")
        r = 7 if saida else 5
        cv.create_oval(px - r, py - r, px + r, py + r, fill=cor if tem or saida else t["surface"],
                       outline=t["surface"] if saida else cor, width=2, tags=tag)
        if saida:
            cv.tag_bind("porta_saida", "<Enter>", lambda e: cv.configure(cursor="crosshair"))

    def curva(self, x1, y1, x2, y2):
        dx = max(50, abs(x2 - x1) / 2)
        if x2 < x1 + 20:  # volta para trás (próxima fileira): faz uma volta por fora
            meio = (y1 + y2) / 2
            return [x1, y1, x1 + 40, y1, x1 + 40, meio, x2 - 40, meio, x2 - 40, y2, x2, y2]
        return [x1, y1, x1 + dx, y1, x2 - dx, y2, x2, y2]

    def desenhar_setas(self):
        cv, t = self.cv, self.t
        cv.delete("seta")
        ligados = set(self.ordem())
        for a, b in self.prox.items():
            if a not in self.nos or b not in self.nos:
                continue
            x1, y1 = self.porta(a, True)
            x2, y2 = self.porta(b, False)
            escolhida = self.sel_seta == a
            cor = t["accent"] if escolhida else (misturar(t["muted"], t["bg"], 0.2) if a in ligados
                                                 else misturar(t["muted"], t["bg"], 0.55))
            cv.create_line(*self.curva(x1, y1, x2, y2), smooth=True, splinesteps=24, fill=cor,
                           width=3 if escolhida else 2, arrow="last", arrowshape=(10, 11, 4),
                           dash=() if a in ligados else (5, 4), tags=("seta", f"s{a}"))
            # faixa larga e invisível por baixo: fica fácil clicar na seta
            cv.create_line(*self.curva(x1, y1, x2, y2), smooth=True, splinesteps=24, fill="", width=12,
                           tags=("seta", f"s{a}"))
        cv.tag_raise("no")

    # ------------------------------------------------------------------ mouse

    def ponto(self, e):
        return self.cv.canvasx(e.x), self.cv.canvasy(e.y)

    def no_em(self, x, y, so_porta_saida=False):
        for item in reversed(self.cv.find_overlapping(x - 3, y - 3, x + 3, y + 3)):
            tags = self.cv.gettags(item)
            if so_porta_saida and "porta_saida" not in tags:
                continue
            for tg in tags:
                if tg.startswith("n") and tg[1:] in self.nos and tg != "no":
                    return tg[1:]
        return None

    def seta_em(self, x, y):
        for item in reversed(self.cv.find_overlapping(x - 4, y - 4, x + 4, y + 4)):
            for tg in self.cv.gettags(item):
                if tg.startswith("s") and tg[1:] in self.nos:
                    return tg[1:]
        return None

    def apertou(self, e):
        self.cv.focus_set()
        x, y = self.ponto(e)
        origem = self.no_em(x, y, so_porta_saida=True)
        if origem:
            self.arrasto = {"modo": "ligar", "de": origem}
            return
        i = self.no_em(x, y)
        if i:
            self.escolher(i)
            self.arrasto = {"modo": "mover", "id": i, "x": x, "y": y, "x0": self.nos[i]["x"],
                            "y0": self.nos[i]["y"], "antes": self.estado()}
            self.cv.tag_raise(f"n{i}")
            return
        s = self.seta_em(x, y)
        if s:
            self.sel, self.sel_seta = None, s
            self.redesenhar()
            self.mostrar_inspetor()
            return
        self.escolher(None)
        self.cv.scan_mark(e.x, e.y)
        self.arrasto = {"modo": "rolar"}

    def arrastou(self, e):
        a = self.arrasto
        if not a:
            return
        x, y = self.ponto(e)
        if a["modo"] == "rolar":
            self.cv.scan_dragto(e.x, e.y, gain=1)
            self.desenhar_grade()
        elif a["modo"] == "mover":
            no = self.nos[a["id"]]
            nx, ny = a["x0"] + x - a["x"], a["y0"] + y - a["y"]
            self.cv.move(f"n{a['id']}", nx - no["x"], ny - no["y"])
            no["x"], no["y"] = nx, ny
            self.desenhar_setas()
        elif a["modo"] == "ligar":
            self.cv.delete("ligando")
            x1, y1 = self.porta(a["de"], True)
            self.cv.create_line(*self.curva(x1, y1, x, y), smooth=True, splinesteps=24, fill=self.t["accent"],
                                width=2, dash=(6, 4), arrow="last", tags="ligando")
            alvo = self.no_em(x, y)
            self.cv.delete("alvo")
            if alvo and alvo not in (a["de"], "inicio"):
                n = self.nos[alvo]
                w, h = self.tamanho(alvo)
                retangulo_redondo(self.cv, n["x"] - 4, n["y"] - 4, n["x"] + w + 4, n["y"] + h + 4, 16, fill="",
                                  outline=self.t["accent"], width=2, tags="alvo")

    def soltou(self, e):
        a, self.arrasto = self.arrasto, None
        self.cv.delete("ligando", "alvo")
        if not a:
            return
        if a["modo"] == "mover":
            no = self.nos[a["id"]]
            no["x"], no["y"] = round(no["x"] / GRADE) * GRADE, round(no["y"] / GRADE) * GRADE
            if (no["x"], no["y"]) != (a["x0"], a["y0"]):
                self.hist.append(a["antes"])
                self.futuro.clear()
                self.sujo = True
                self.atualizar_titulo()
            self.redesenhar()
        elif a["modo"] == "ligar":
            x, y = self.ponto(e)
            alvo = self.no_em(x, y)
            if alvo:
                self.ligar(a["de"], alvo)
            elif a["de"] in self.prox and abs(x - self.porta(a["de"], True)[0]) > 30:
                self.status("Solte a seta em cima de um bloco para ligar.")

    def duplo(self, e):
        i = self.no_em(*self.ponto(e))
        if i and i != "inicio" and self.nos[i]["passo"].get("acao") == "gravacao":
            self.abrir_sub(self.nos[i]["passo"])

    def roda(self, e):
        w = self.win.winfo_containing(e.x_root, e.y_root)
        passo = -1 if (getattr(e, "num", 0) == 4 or getattr(e, "delta", 0) > 0) else 1
        alvo = w
        while alvo is not None and alvo not in (self.cv, self.cv_paleta, self.win):
            alvo = alvo.master
        if alvo is self.cv_paleta:
            self.cv_paleta.yview_scroll(passo, "units")
        elif alvo is self.cv:
            if e.state & 0x1:  # Shift: para os lados
                self.cv.xview_scroll(passo * 3, "units")
            else:
                self.cv.yview_scroll(passo * 3, "units")
            self.desenhar_grade()

    def tecla_apagar(self, e):
        if isinstance(self.win.focus_get(), (tk.Entry, tk.Text)):
            return
        if self.sel_seta:
            self.desligar(self.sel_seta)
        elif self.sel and self.sel != "inicio":
            self.remover(self.sel)

    def menu_contexto(self, e):
        x, y = self.ponto(e)
        m = self.p.novo_menu()
        i = self.no_em(x, y)
        s = None if i else self.seta_em(x, y)
        if i and i != "inicio":
            self.escolher(i)
            p = self.nos[i]["passo"]
            if p.get("acao") == "gravacao":
                m.add_command(label="↪ Abrir esta gravação no editor", command=lambda: self.abrir_sub(p))
                m.add_separator()
            m.add_command(label="Duplicar  (Ctrl+D)", command=lambda: self.duplicar(i))
            if i in self.prox:
                m.add_command(label="Tirar a seta que sai", command=lambda: self.desligar(i))
            if self.anterior(i):
                m.add_command(label="Soltar do caminho", command=lambda: self.soltar(i))
            m.add_separator()
            m.add_command(label="Apagar bloco  (Del)", command=lambda: self.remover(i))
        elif s:
            m.add_command(label="Tirar esta seta", command=lambda: self.desligar(s))
        else:
            m.add_command(label="⟲ Organizar os blocos", command=self.organizar)
            m.add_command(label="Ir para o Início", command=self.centralizar)
        m.tk_popup(e.x_root, e.y_root)

    # ------------------------------------------------------------------ mudanças

    def escolher(self, i):
        if i == self.sel and not self.sel_seta:
            return
        self.sel, self.sel_seta = i, None
        self.editando = None
        self.redesenhar()
        self.mostrar_inspetor()

    def lugar_livre(self, x, y):
        """Desce até achar espaço sem bloco por cima."""
        while any(abs(n["x"] - x) < LARG and abs(n["y"] - y) < ALT + 10 for n in self.nos.values()):
            y += ALT + ESPACO_Y
        return x, y

    def adicionar(self, modelo):
        passo = copy.deepcopy(modelo)
        if passo.get("texto") is True and any(n["passo"] and n["passo"].get("texto") is True
                                               for n in self.nos.values()):
            return self.status("Já tem um ✎ Ponto do texto. Só pode um por gravação.", "erro")
        if passo.get("acao") == "gravacao":
            erro = self.erro_de_laco(passo)
            if erro:
                return self.status(erro, "erro")
        depois = self.sel if self.sel in self.nos else self.ordem()[-1]
        self.guardar()
        i = self.novo_id()
        base = self.nos[depois]
        w, h = self.tamanho(depois)
        x, y = base["x"] + w + ESPACO_X, base["y"] + (h - ALT) / 2
        if x + LARG > self.cv.canvasx(0) + max(self.cv.winfo_width(), 600) - 20:  # não cabe: próxima fileira
            x = min(n["x"] for k, n in self.nos.items() if k != "inicio" or len(self.nos) == 1)
            y = base["y"] + ALT + ESPACO_Y
        x, y = self.lugar_livre(x, y)
        self.nos[i] = {"passo": passo, "x": round(x / GRADE) * GRADE, "y": round(y / GRADE) * GRADE}
        seguinte = self.prox.get(depois)
        self.prox[depois] = i
        if seguinte:
            self.prox[i] = seguinte
            self.organizar(guardar=False)  # entrou no meio: arruma as fileiras de novo
        self.sel, self.sel_seta, self.editando = i, None, None
        self.redesenhar()
        self.mostrar_inspetor()
        self.ver(i)

    def erro_de_laco(self, passo):
        """Pôr esta gravação aqui faria ela rodar ela mesma? Devolve o aviso ou None."""
        ref = (self.pasta, self.nome) if self.nome else None
        try:
            self.pt.expandir_passos([passo], (ref,) if ref else ())
        except ValueError as e:
            return f"Não dá: {e}."
        return None

    def ligar(self, de, para):
        if para == "inicio" or para == de:
            return
        i = para
        while i:  # seguir de "para" chega em "de"? então faria uma volta sem fim
            if i == de:
                return self.status("Essa seta faria o caminho voltar para trás e rodar sem fim.", "erro")
            i = self.prox.get(i)
        self.guardar()
        for k in [k for k, v in self.prox.items() if v == para]:
            del self.prox[k]  # cada bloco tem uma seta chegando só
        self.prox[de] = para
        self.redesenhar()

    def desligar(self, de):
        if de in self.prox:
            self.guardar()
            del self.prox[de]
            self.sel_seta = None
            self.redesenhar()
            self.mostrar_inspetor()

    def soltar(self, i):
        """Tira o bloco do caminho sem apagar: quem vinha antes liga direto no de depois."""
        a = self.anterior(i)
        if not a:
            return
        self.guardar()
        b = self.prox.pop(i, None)
        if b:
            self.prox[a] = b
        else:
            del self.prox[a]
        self.nos[i]["y"] += ALT + ESPACO_Y
        self.redesenhar()

    def remover(self, i):
        self.guardar()
        a, b = self.anterior(i), self.prox.pop(i, None)
        if a:
            if b:
                self.prox[a] = b
            else:
                del self.prox[a]
        del self.nos[i]
        self.sel, self.sel_seta, self.editando = None, None, None
        self.redesenhar()
        self.mostrar_inspetor()

    def duplicar(self, i):
        if i in (None, "inicio"):
            return
        if self.nos[i]["passo"].get("texto") is True:
            return self.status("Só pode um ✎ Ponto do texto.", "erro")
        self.guardar()
        novo = self.novo_id()
        x, y = self.lugar_livre(self.nos[i]["x"] + 30, self.nos[i]["y"] + ALT + ESPACO_Y)
        self.nos[novo] = {"passo": copy.deepcopy(self.nos[i]["passo"]), "x": x, "y": y}
        seguinte = self.prox.get(i)
        self.prox[i] = novo
        if seguinte:
            self.prox[novo] = seguinte
        self.sel, self.editando = novo, None
        self.redesenhar()
        self.mostrar_inspetor()

    def organizar(self, guardar=True):
        if guardar:
            self.guardar()
        largura = max(self.cv.winfo_width(), 900)
        colunas = max(2, int((largura - 80) // (LARG + ESPACO_X)))
        ordem = self.ordem()  # o Início ocupa a primeira casa, encostado à direita dela
        lin = 0
        for n, i in enumerate(ordem):
            lin, col = divmod(n, colunas)
            w, h = self.tamanho(i)
            self.nos[i].update(x=40 + col * (LARG + ESPACO_X) + (LARG - w), y=40 + lin * (ALT + ESPACO_Y) + (ALT - h) / 2)
        soltos = [i for i in self.nos if i not in set(ordem)]
        y = 40 + (lin + 1) * (ALT + ESPACO_Y) + 30
        for n, i in enumerate(soltos):
            l, c = divmod(n, colunas)
            self.nos[i].update(x=40 + c * (LARG + ESPACO_X), y=y + l * (ALT + ESPACO_Y))
        if guardar:
            self.redesenhar()
            self.centralizar()

    def centralizar(self):
        ini = self.nos["inicio"]  # a área de desenho vai de -3000 a 8000 (11000) nos dois sentidos
        self.cv.xview_moveto((ini["x"] - 40 + 3000) / 11000)
        self.cv.yview_moveto((ini["y"] - 40 + 3000) / 11000)
        self.desenhar_grade()

    def ver(self, i):
        """Rola a tela até o bloco aparecer."""
        n, cv = self.nos[i], self.cv
        vx0, vy0 = cv.canvasx(0), cv.canvasy(0)
        vw, vh = cv.winfo_width(), cv.winfo_height()

        def andar(ini, tam_vista, pos, tam):  # o mínimo para o bloco caber, com 40 de folga
            if pos - 40 < ini:
                return pos - 40
            if pos + tam + 40 > ini + tam_vista:
                return min(pos - 40, pos + tam + 40 - tam_vista)
            return ini
        nx, ny = andar(vx0, vw, n["x"], LARG), andar(vy0, vh, n["y"], ALT)
        if (nx, ny) != (vx0, vy0):
            cv.xview_moveto((nx + 3000) / 11000)
            cv.yview_moveto((ny + 3000) / 11000)
            self.desenhar_grade()

    # ------------------------------------------------------------------ inspetor (lado direito)

    def mudar(self, i, chave, valor):
        """Campo do inspetor mudou: guarda o desfazer uma vez por edição e redesenha o bloco."""
        if i not in self.nos:
            return
        p = self.nos[i]["passo"]
        if p.get(chave) == valor:
            return
        if self.editando != i:
            self.guardar()
            self.editando = i
        if valor in (None, "", []) and chave not in ("x", "y"):
            p.pop(chave, None)
        else:
            p[chave] = valor
        self.cv.delete(f"n{i}")
        self.desenhar_no(i)
        self.desenhar_setas()
        self.resumo_status()

    def mostrar_inspetor(self):
        t = self.t
        for w in self.inspetor.winfo_children():
            w.destroy()
        caixa = tk.Frame(self.inspetor, bg=t["surface"], padx=16, pady=14)
        caixa.pack(fill="both", expand=True)
        i = self.sel
        if self.sel_seta:
            self.cabecalho(caixa, "→", "Seta", COR["espera"])
            self.texto_dica(caixa, "Liga um bloco ao próximo. Del (ou o botão abaixo) tira a seta: o que vinha "
                                   "depois fica solto.")
            self.p.botao(caixa, "Tirar esta seta", lambda: self.desligar(self.sel_seta), pady=7).pack(
                fill="x", pady=(14, 0))
            return
        if i is None or i not in self.nos:
            self.cabecalho(caixa, "🧩", "Montar a gravação", COR["gravacao"])
            self.texto_dica(caixa,
                            "1. Clique num bloco da esquerda: ele entra depois do bloco escolhido (ou no fim).\n\n"
                            "2. Arraste o ● da direita de um bloco até outro para mudar a ordem.\n\n"
                            "3. Gravações prontas também são blocos: monte uma maior juntando as menores.\n\n"
                            "4. Clique num bloco para mudar os detalhes dele aqui.\n\n"
                            "Blocos com borda tracejada estão soltos: não rodam até ligar uma seta neles.")
            return
        if i == "inicio":
            self.cabecalho(caixa, "▶", "Início", COR["inicio"])
            self.texto_dica(caixa, "A gravação começa aqui e segue as setas. Arraste o ● dele até o primeiro bloco.")
            return
        p = self.nos[i]["passo"]
        tp = tipo(p)
        ic, titulo, _ = self.titulo_e_sub(p)
        self.cabecalho(caixa, ic, titulo, COR[categoria(p)], numero=self.numeros.get(i))
        self.texto_dica(caixa, DICAS.get(tp, "Faz o mesmo que este botão do painel."))
        if tp == "toque":
            self.campos_toque(caixa, i, p)
        elif tp == "tecla":
            self.campos_tecla(caixa, i, p)
        elif tp == "esperar":
            self.campo_segundos(caixa, i, p)
        elif tp == "gravacao":
            self.campos_gravacao(caixa, i, p)
        for chave, rotulo, tipo_campo in CAMPOS.get(tp, []):
            self.campo(caixa, i, p, chave, rotulo, tipo_campo)
        rodape = tk.Frame(caixa, bg=t["surface"])
        rodape.pack(side="bottom", fill="x")
        self.p.botao(rodape, "Duplicar", lambda: self.duplicar(i), pady=6).pack(side="left", fill="x", expand=True,
                                                                               padx=(0, 6))
        self.p.botao(rodape, "Apagar", lambda: self.remover(i), pady=6).pack(side="left", fill="x", expand=True)

    def cabecalho(self, pai, ic, titulo, cor, numero=None):
        t = self.t
        linha = tk.Frame(pai, bg=t["surface"])
        linha.pack(fill="x")
        tk.Label(linha, text=ic, font=self.fonte(3), width=2, bg=misturar(cor, t["surface"], 0.8), fg=cor).pack(
            side="left", ipady=4)
        tk.Label(linha, text=titulo, font=self.fonte(1, "bold"), bg=t["surface"], fg=t["text"], anchor="w",
                 wraplength=190, justify="left").pack(side="left", fill="x", expand=True, padx=(10, 0))
        if numero:
            tk.Label(linha, text=f"passo {numero}", font=self.fonte(-5, "bold"), bg=t["surface"], fg=cor).pack(
                side="right")

    def texto_dica(self, pai, texto):
        t = self.t
        tk.Label(pai, text=texto, font=self.fonte(-4), bg=t["surface"], fg=t["muted"], anchor="w", justify="left",
                 wraplength=262).pack(fill="x", pady=(10, 4))

    def rotulo(self, pai, texto):
        tk.Label(pai, text=texto, font=self.fonte(-4, "bold"), bg=self.t["surface"], fg=self.t["text"],
                 anchor="w").pack(fill="x", pady=(12, 3))

    def entrada(self, pai, valor, ao_mudar, largura=None):
        t = self.t
        moldura = tk.Frame(pai, bg=t["border"])
        var = tk.StringVar(value=valor)
        ent = tk.Entry(moldura, textvariable=var, font=self.fonte(-2), bg=t["input"], fg=t["text"],
                       insertbackground=t["text"], relief="flat", bd=0, highlightthickness=0,
                       **({"width": largura} if largura else {}))
        ent.pack(fill="x", padx=1, pady=1, ipady=5, ipadx=6)
        ent.bind("<FocusIn>", lambda e: moldura.configure(bg=t["accent"]))
        ent.bind("<FocusOut>", lambda e: moldura.configure(bg=t["border"]))
        var.trace_add("write", lambda *a: ao_mudar(var.get()))
        return moldura, var

    def numero(self, txt, minimo, maximo, decimal=False):
        try:
            v = float(str(txt).replace(",", ".")) if decimal else int(float(str(txt).replace(",", ".")))
        except ValueError:
            return None
        return min(max(v, minimo), maximo)

    def campo_espera_ms(self, pai, i, p):
        self.rotulo(pai, "Esperar antes (segundos)")

        def mudou(txt):
            v = self.numero(txt, 0, 600, decimal=True)
            if v is not None:
                self.mudar(i, "espera_ms", int(v * 1000))
        m, _ = self.entrada(pai, f"{p.get('espera_ms', 0) / 1000:g}".replace(".", ","), mudou)
        m.pack(fill="x")

    def campos_toque(self, pai, i, p):
        t = self.t
        self.rotulo(pai, "Onde tocar")
        larg_tela, alt_tela = self.tela
        esc = 230 / alt_tela
        w, h = larg_tela * esc, alt_tela * esc
        linha = tk.Frame(pai, bg=t["surface"])
        linha.pack(fill="x")
        cel = tk.Canvas(linha, width=w + 12, height=h + 12, bg=t["surface"], highlightthickness=0, cursor="crosshair")
        cel.pack(side="left")
        retangulo_redondo(cel, 2, 2, w + 10, h + 10, 12, fill=t["text"], outline="")
        cel.create_rectangle(6, 6, w + 6, h + 6, fill=misturar(t["bg"], t["surface"], 0.3), outline="")
        lados = tk.Frame(linha, bg=t["surface"])
        lados.pack(side="left", fill="both", expand=True, padx=(12, 0))
        vars_ = {}

        def ponto():
            cel.delete("dedo")
            px, py = 6 + p["x"] * esc, 6 + p["y"] * esc
            cel.create_oval(px - 9, py - 9, px + 9, py + 9, outline=COR["tela"], width=2, tags="dedo")
            cel.create_oval(px - 4, py - 4, px + 4, py + 4, fill=COR["tela"], outline="", tags="dedo")

        def clicou(e):
            x = int(min(max((e.x - 6) / esc, 0), larg_tela - 1))
            y = int(min(max((e.y - 6) / esc, 0), alt_tela - 1))
            vars_["x"].set(str(x))
            vars_["y"].set(str(y))
        cel.bind("<Button-1>", clicou)
        cel.bind("<B1-Motion>", clicou)
        for chave, maximo in (("x", larg_tela), ("y", alt_tela)):
            tk.Label(lados, text=chave.upper(), font=self.fonte(-5, "bold"), bg=t["surface"], fg=t["muted"],
                     anchor="w").pack(fill="x", pady=(0, 2))

            def mudou(txt, chave=chave, maximo=maximo):
                v = self.numero(txt, 0, maximo - 1)
                if v is not None:
                    self.mudar(i, chave, v)
                    ponto()
            m, vars_[chave] = self.entrada(lados, str(p[chave]), mudou, largura=7)
            m.pack(fill="x", pady=(0, 8))
        if p.get("app"):
            tk.Label(lados, text=f"Gravado no app:\n{p['app']}", font=self.fonte(-6), bg=t["surface"],
                     fg=t["muted"], anchor="w", justify="left", wraplength=110).pack(fill="x")
        ponto()
        self.campo_espera_ms(pai, i, p)

    def campos_tecla(self, pai, i, p):
        t = self.t
        self.rotulo(pai, "Botão do celular")
        var = tk.IntVar(value=p["tecla"])
        for codigo, (ic, nome) in TECLAS.items():
            tk.Radiobutton(pai, text=f"{ic}  {nome}", variable=var, value=codigo, font=self.fonte(-2),
                           bg=t["surface"], fg=t["text"], selectcolor=t["input"], activebackground=t["surface"],
                           activeforeground=t["text"], anchor="w", highlightthickness=0,
                           command=lambda: self.mudar(i, "tecla", var.get())).pack(fill="x")
        self.campo_espera_ms(pai, i, p)

    def campo_segundos(self, pai, i, p):
        t = self.t
        self.rotulo(pai, "Quanto tempo (segundos)")

        def mudou(txt):
            v = self.numero(txt, 0, 600, decimal=True)
            if v is not None:
                self.mudar(i, "segundos", v)
        m, var = self.entrada(pai, f"{self.pt.segundos_espera(p):g}".replace(".", ","), mudou)
        m.pack(fill="x")
        rapidos = tk.Frame(pai, bg=t["surface"])
        rapidos.pack(fill="x", pady=(8, 0))
        for s in (0.5, 1, 2, 5, 10, 30):
            self.p.botao(rapidos, f"{s:g}".replace(".", ","), lambda s=s: var.set(f"{s:g}".replace(".", ",")),
                         fonte=self.fonte(-4), padx=6, pady=2).pack(side="left", padx=(0, 4))

    def campos_gravacao(self, pai, i, p):
        t = self.t
        self.rotulo(pai, "Qual gravação")
        caixa = tk.Frame(pai, bg=t["border"])
        caixa.pack(fill="x")
        lb = tk.Listbox(caixa, height=5, font=self.fonte(-3), bg=t["input"], fg=t["text"], relief="flat", bd=0,
                        highlightthickness=0, selectbackground=COR["gravacao"], selectforeground="#ffffff",
                        activestyle="none", exportselection=False)
        lb.pack(fill="x", padx=1, pady=1)
        refs = [(pa, no) for pa, nomes in self.pt.listar_gravacoes() for no in nomes
                if (pa, no) != (self.pasta, self.nome)]
        for k, (pa, no) in enumerate(refs):
            lb.insert("end", f"{no}   · {pa}")
            if (pa, no) == (p.get("pasta"), p.get("nome")):
                lb.selection_set(k)
                lb.see(k)
        info = tk.Label(pai, text="", font=self.fonte(-4), bg=t["surface"], fg=t["muted"], anchor="w",
                        justify="left", wraplength=262)
        info.pack(fill="x", pady=(8, 0))

        def descrever():
            try:
                g = self.pt.ler_gravacao(self.pt.arquivo_gravacao(p.get("pasta", ""), p.get("nome", "")))
                passos = [x for x in g["passos"] if x.get("texto") is not True]
                info.configure(text=f"{len(passos)} passo{'s' if len(passos) != 1 else ''}: "
                                    + self.pt.descrever_passos(passos)[:220], fg=t["muted"])
            except (OSError, ValueError):
                info.configure(text="Essa gravação não existe mais. Escolha outra na lista.", fg=t["erro"])
        descrever()

        def escolheu(e=None):
            sel = lb.curselection()
            if not sel:
                return
            pa, no = refs[sel[0]]
            erro = self.erro_de_laco({"acao": "gravacao", "pasta": pa, "nome": no})
            if erro:
                info.configure(text=erro, fg=t["erro"])
                return
            if self.editando != i:
                self.guardar()
                self.editando = i
            p["pasta"], p["nome"] = pa, no
            self.redesenhar()
            descrever()
        lb.bind("<<ListboxSelect>>", escolheu)
        self.campos_repetir(pai, i, p)
        self.p.botao(pai, "↪ Abrir esta no editor", lambda: self.abrir_sub(p), pady=6).pack(fill="x", pady=(10, 0))

    def campos_repetir(self, pai, i, p):
        """🔁 Quantas vezes rodar a gravação de dentro, e a pausa entre uma vez e outra."""
        t = self.t
        self.rotulo(pai, "🔁 Quantas vezes rodar")

        def mudou_vezes(txt):
            v = self.numero(txt, 1, self.pt.MAX_REPETIR)
            if v is not None:
                self.mudar(i, "vezes", v if v > 1 else None)  # 1 vez = o normal: não guarda
        m, var = self.entrada(pai, str(self.pt.vezes_gravacao(p)), mudou_vezes)
        m.pack(fill="x")
        rapidos = tk.Frame(pai, bg=t["surface"])
        rapidos.pack(fill="x", pady=(8, 0))
        for n in (1, 2, 3, 5, 10, 20):
            self.p.botao(rapidos, str(n), lambda n=n: var.set(str(n)), fonte=self.fonte(-4), padx=6, pady=2).pack(
                side="left", padx=(0, 4))
        self.rotulo(pai, "Pausa entre as vezes (segundos)")

        def mudou_pausa(txt):
            v = self.numero(txt, 0, 600, decimal=True)
            if v is not None:
                self.mudar(i, "pausa_s", v or None)
        pausa_m, _ = self.entrada(pai, f"{self.pt.pausa_gravacao(p):g}".replace(".", ","), mudou_pausa)
        pausa_m.pack(fill="x")

    def campo(self, pai, i, p, chave, rotulo, tipo_campo):
        t = self.t
        if tipo_campo == "bool":
            var = tk.BooleanVar(value=bool(p.get(chave, chave == "ligar")))
            tk.Checkbutton(pai, text=rotulo, variable=var, font=self.fonte(-3), bg=t["surface"], fg=t["text"],
                           selectcolor=t["input"], activebackground=t["surface"], activeforeground=t["text"],
                           anchor="w", highlightthickness=0,
                           command=lambda: self.mudar(i, chave, var.get())).pack(fill="x", pady=(8, 0))
            return
        self.rotulo(pai, rotulo)
        if tipo_campo == "multi":
            moldura = tk.Frame(pai, bg=t["border"])
            moldura.pack(fill="x")
            txt = tk.Text(moldura, height=5, font=self.fonte(-2), bg=t["input"], fg=t["text"], wrap="word",
                          insertbackground=t["text"], relief="flat", bd=0, highlightthickness=0, padx=6, pady=5)
            txt.pack(fill="x", padx=1, pady=1)
            txt.insert("1.0", p.get(chave, ""))
            txt.bind("<KeyRelease>", lambda e: self.mudar(i, chave, txt.get("1.0", "end-1c")))
            txt.bind("<FocusIn>", lambda e: moldura.configure(bg=t["accent"]))
            txt.bind("<FocusOut>", lambda e: moldura.configure(bg=t["border"]))
            return
        valor = p.get(chave, "")
        if tipo_campo == "lista":
            valor = ", ".join(valor) if isinstance(valor, list) else str(valor)
            ao_mudar = lambda s: self.mudar(i, chave, [x.strip() for x in s.split(",") if x.strip()])
        else:
            ao_mudar = lambda s: self.mudar(i, chave, s.strip())
        m, _ = self.entrada(pai, valor, ao_mudar)
        m.pack(fill="x")

    # ------------------------------------------------------------------ salvar, testar, fechar

    def montar_arquivo(self):
        ordem = self.ordem()[1:]
        ligados = set(ordem)
        limpar = lambda p: copy.deepcopy(p)
        passos = [limpar(self.nos[i]["passo"]) for i in ordem]
        editor = {"versao": 1, "inicio": [self.nos["inicio"]["x"], self.nos["inicio"]["y"]],
                  "pos": [[self.nos[i]["x"], self.nos[i]["y"]] for i in ordem],
                  "soltos": [{"passo": limpar(n["passo"]), "pos": [n["x"], n["y"]]}
                             for i, n in self.nos.items() if i != "inicio" and i not in ligados]}
        return passos, editor

    def salvar(self, depois=None):
        passos, editor = self.montar_arquivo()
        if not any("x" in p or "tecla" in p or "acao" in p for p in passos):
            return self.status("Ligue pelo menos um bloco ao ▶ Início antes de salvar.", "erro")

        def gravar(pasta, nome):
            try:
                self.pt.expandir_passos(passos, ((pasta, nome),))
            except ValueError as e:
                return f"Não dá para salvar: {e}."
            self.pt.escrever_passos(self.pt.arquivo_gravacao(pasta, nome), passos, self.atalho, self.acao_tecla,
                                    editor)
            self.pasta, self.nome, self.sujo = pasta, nome, False
            self.atualizar_titulo()
            self.encher_paleta()
            self.status(f"Salva em {pasta}: {len(passos)} blocos.", "ok")
            try:
                self.pg.construir()
                self.pg.mudou()
            except Exception:  # painel de gravações fechado: aparece da próxima vez
                pass
            if depois:
                self.win.after(50, depois)
            return None

        if self.nome:
            erro = gravar(self.pasta, self.nome)
            if erro:
                self.status(erro, "erro")
            return

        def aceitar(nome, pasta):
            nome = self.pt.nome_seguro(nome)
            if not nome:
                return "Escreva um nome."
            if os.path.exists(self.pt.arquivo_gravacao(pasta, nome)):
                return f"Já existe \"{nome}\" na pasta {pasta}. Escolha outro nome."
            return gravar(pasta, nome)
        pastas = [pa for pa, _ in self.pt.listar_gravacoes()]
        pasta = self.pg.pasta_sel if self.pg.pasta_sel in pastas else self.pt.PASTA_PADRAO
        d = self.pg.pedir_nome("Salvar gravação", "Nome da gravação", self.pt.nome_livre(pasta, "Gravação"),
                               aceitar, pastas=pastas, pasta_inicial=pasta)
        try:
            d.transient(self.win)
            d.geometry(f"+{self.win.winfo_rootx() + self.win.winfo_width() // 2 - 160}"
                       f"+{self.win.winfo_rooty() + 120}")
        except tk.TclError:
            pass

    def testar(self):
        if self.sujo or not self.nome:
            return self.salvar(depois=self.testar)
        self.status("Rodando no emulador… (■ Parar no painel de gravações)")
        self.pg.repetir(self.pasta, self.nome)

    def abrir_sub(self, p):
        if not os.path.exists(self.pt.arquivo_gravacao(p.get("pasta", ""), p.get("nome", ""))):
            return self.status("Essa gravação não existe mais.", "erro")
        EditorBlocos(self.pg, self.pt, p.get("pasta"), p.get("nome"))

    def fechar(self):
        if self.sujo:
            r = messagebox.askyesnocancel("Editor de blocos", "Salvar as mudanças antes de fechar?", parent=self.win)
            if r is None:
                return
            if r:
                return self.salvar(depois=self.fechar)
        try:
            self.p.cfg["geometria_editor"] = self.win.geometry()
            self.p.salvar()
        except Exception:
            pass
        self.win.destroy()


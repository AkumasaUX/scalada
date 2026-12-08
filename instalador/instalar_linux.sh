#!/usr/bin/env bash
# Instala o Painel Acessível no Linux, com o Waydroid como celular virtual.
#
# Rodar uma vez, sem ser root:   bash instalar_linux.sh
# Pode rodar de novo sem medo: o que já está instalado é pulado, e as mensagens, gravações,
# contas e fotos do cliente não são apagadas.
#
# O que faz:
#  1. Instala Python + Tkinter, adb, wl-clipboard, Pillow e o Waydroid (apt, dnf ou pacman).
#  2. Baixa o Android do Waydroid (com Google Play) e liga o serviço dele no boot.
#  3. Instala a tradução ARM (libndk/libhoudini) para o TikTok abrir.
#  4. Sessão X11 (Linux Mint Cinnamon): instala o Weston, onde o painel abre o Waydroid numa janela em pé.
#  5. Põe o usuário no grupo "input" (teclas F com o Waydroid em foco).
#  6. Copia o painel para ~/PainelAcessivel e cria o ícone no menu e na área de trabalho.

set -u

AQUI="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESTINO="$HOME/PainelAcessivel"
passo() { printf '\n\033[1;34m==> %s\033[0m\n' "$*"; }
aviso() { printf '\033[1;33m[!] %s\033[0m\n' "$*"; }
erro()  { printf '\033[1;31m[x] %s\033[0m\n' "$*"; exit 1; }

[ "$(uname -s)" = "Linux" ] || erro "Este instalador é só para Linux."
[ "$(id -u)" -ne 0 ] || erro "Rode sem sudo (como o seu usuário). Ele pede a senha quando precisar."
[ -f "$AQUI/painel_textos.py" ] || erro "Não achei o painel_textos.py ao lado do instalador."

if [ "${XDG_SESSION_TYPE:-}" = "wayland" ]; then
    echo "Sessão Wayland: o Waydroid abre direto."
else
    echo "Sessão X11 (ex.: Linux Mint Cinnamon): o painel abre o Waydroid dentro do Weston, numa janela em pé."
fi

sudo -v || erro "Precisa da senha de administrador."

# ------------------------------------------------------------------ 1. pacotes
passo "Instalando os programas necessários"
if command -v apt-get >/dev/null; then
    sudo apt-get update
    sudo apt-get install -y python3 python3-tk python3-pil python3-venv python3-pip wl-clipboard xclip \
        weston curl ca-certificates git lzip || erro "Falhou a instalação dos pacotes (apt)."
    sudo apt-get install -y adb || sudo apt-get install -y android-tools-adb || erro "Não consegui instalar o adb."
    sudo apt-get install -y python3-pyclip 2>/dev/null || true
    if ! command -v waydroid >/dev/null; then
        # Linux Mint: o repositório usa o Ubuntu de base (UBUNTU_CODENAME, ex.: noble no Mint 22)
        BASE="$(. /etc/os-release; echo "${UBUNTU_CODENAME:-}")"
        curl -fsSL https://repo.waydro.id | sudo bash -s $BASE \
            || erro "Não consegui adicionar o repositório do Waydroid."
        sudo apt-get install -y waydroid || erro "Não consegui instalar o Waydroid."
    fi
elif command -v dnf >/dev/null; then
    sudo dnf install -y python3 python3-tkinter python3-pillow python3-pip android-tools wl-clipboard \
        xclip weston git lzip waydroid || erro "Falhou a instalação dos pacotes (dnf)."
elif command -v pacman >/dev/null; then
    sudo pacman -Sy --needed --noconfirm python tk python-pillow python-pip android-tools wl-clipboard \
        xclip weston git lzip || erro "Falhou a instalação dos pacotes (pacman)."
    if ! command -v waydroid >/dev/null; then
        sudo pacman -S --needed --noconfirm waydroid \
            || erro "Instale o Waydroid pelo AUR (ex.: yay -S waydroid) e rode este instalador de novo."
    fi
else
    erro "Distribuição não reconhecida (sem apt, dnf ou pacman). Instale Python3+Tk, adb, wl-clipboard e Waydroid à mão."
fi
# Área de transferência compartilhada do Waydroid (o "colar" do painel depende dela)
python3 -c "import pyclip" 2>/dev/null \
    || python3 -m pip install --user --break-system-packages pyclip 2>/dev/null \
    || python3 -m pip install --user pyclip 2>/dev/null \
    || aviso "Não consegui instalar o pyclip: o modo COLAR pode não funcionar (use o modo DIGITAR)."

# ------------------------------------------------------------------ 2. Android do Waydroid
passo "Preparando o Waydroid"
if [ ! -f /var/lib/waydroid/images/system.img ]; then
    echo "Baixando o Android (cerca de 1 GB). Pode demorar."
    sudo waydroid init -s GAPPS || erro "O 'waydroid init' falhou. Veja se o kernel tem o módulo binder."
fi
sudo systemctl enable --now waydroid-container.service || aviso "Não consegui ligar o serviço waydroid-container."

# ------------------------------------------------------------------ 3. tradução ARM (TikTok)
passo "Instalando a tradução ARM (para o TikTok abrir)"
if grep -q GenuineIntel /proc/cpuinfo; then ARM=libhoudini; else ARM=libndk; fi
MARCA="$DESTINO/.arm_$ARM"
if [ -f "$MARCA" ]; then
    echo "Já instalada ($ARM)."
else
    SCRIPT_DIR="$DESTINO/.waydroid_script"
    mkdir -p "$DESTINO"
    if [ ! -d "$SCRIPT_DIR/.git" ]; then
        git clone --depth 1 https://github.com/casualsnek/waydroid_script "$SCRIPT_DIR" \
            || erro "Não consegui baixar o waydroid_script."
    fi
    python3 -m venv "$SCRIPT_DIR/venv" && "$SCRIPT_DIR/venv/bin/pip" install -q -r "$SCRIPT_DIR/requirements.txt" \
        || erro "Não consegui preparar o waydroid_script."
    waydroid session stop >/dev/null 2>&1 || true
    if sudo "$SCRIPT_DIR/venv/bin/python3" "$SCRIPT_DIR/main.py" install "$ARM"; then
        touch "$MARCA"
    else
        aviso "A tradução ARM falhou. O TikTok pode fechar sozinho. Rode este instalador de novo depois."
    fi
fi

# ------------------------------------------------------------------ 4. janela em pé + mouse vira toque
# Fica com o painel: na primeira vez que ele liga o Waydroid, faz o "waydroid prop set" (clique do mouse
# vira toque e, no Wayland, janela em pé). No X11 a janela é a do Weston, que o painel já abre em pé.

# ------------------------------------------------------------------ 5. teclas F globais
passo "Liberando as teclas de atalho com o Waydroid em foco"
PRECISA_RELOGAR=0
if ! id -nG "$USER" | tr ' ' '\n' | grep -qx input; then
    sudo usermod -aG input "$USER" && PRECISA_RELOGAR=1
fi

# ------------------------------------------------------------------ 6. painel + ícone
passo "Copiando o painel para $DESTINO"
mkdir -p "$DESTINO"
# Programa: sempre a versão nova
for f in painel_textos.py editor_blocos.py waydroid_linux.py iniciar_tudo.py; do
    [ -f "$AQUI/$f" ] && cp -f "$AQUI/$f" "$DESTINO/"
done
# Dados: só o que ainda não existe (não apaga mensagens, gravações, contas e fotos do cliente)
for item in textos.json proxies_lista.txt gravacoes fotos apps; do
    [ -e "$AQUI/$item" ] && cp -rn "$AQUI/$item" "$DESTINO/" 2>/dev/null
done

ICONE="input-keyboard"
APLICATIVOS="$HOME/.local/share/applications"
mkdir -p "$APLICATIVOS"
cat > "$APLICATIVOS/painel-acessivel.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Painel Acessível
Comment=Mensagens prontas e celular virtual (Waydroid)
Exec=python3 "$DESTINO/painel_textos.py" --tudo
Path=$DESTINO
Icon=$ICONE
Terminal=false
Categories=Utility;Accessibility;
EOF
chmod +x "$APLICATIVOS/painel-acessivel.desktop"

AREA="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
if [ -d "$AREA" ]; then
    cp -f "$APLICATIVOS/painel-acessivel.desktop" "$AREA/"
    chmod +x "$AREA/painel-acessivel.desktop"
    gio set "$AREA/painel-acessivel.desktop" metadata::trusted true 2>/dev/null || true  # GNOME: abre com 2 cliques
fi
command -v update-desktop-database >/dev/null && update-desktop-database "$APLICATIVOS" 2>/dev/null

passo "Pronto!"
echo "Abra o 'Painel Acessível' pelo menu de aplicativos ou pela área de trabalho."
echo "Ele liga o Waydroid sozinho. Na primeira vez o Android demora uns minutos."
if [ "$PRECISA_RELOGAR" = 1 ]; then
    aviso "Saia da sua conta e entre de novo (ou reinicie) para as teclas F funcionarem com o Waydroid em foco."
fi

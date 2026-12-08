# Contexto do cliente e do projeto

Leia isto antes de mudar qualquer coisa no painel. Atualizado em 02/12/2026.

## Quem é o cliente

- Tem deficiência em uma das mãos e usa o computador **com uma mão só**.
- Usa o emulador de Android no PC para jogar um MMORPG e para o TikTok / TikTok Studio (criar contas,
  curtir vídeos, pôr bio e foto no perfil).
- Antes do painel, copiava e colava tudo à mão, o que é cansativo e lento para ele.
- Não é técnico: não deve precisar mexer em configuração, linha de comando ou arquivos.

## Regras de design (valem para toda mudança)

1. **Um clique ou uma tecla por ação.** Nada de combinações difíceis (Ctrl+Shift+algo) como padrão.
   As ações usam F1–F11 sozinhas, que dá para apertar com um dedo. F12 é reservada pelo Windows.
2. **Botões grandes e fáceis de acertar.** Fonte configurável e tema de alto contraste.
3. **O painel trabalha, não o cliente.** Se dá para automatizar (achar o campo, tocar em Continuar,
   girar a roleta da data), o painel faz. Quando a automação falha, ele diz o que fazer em uma frase.
4. **Nada de digitar.** Senhas, bios, datas e e-mails são gerados ou escolhidos com um clique.
5. **Sempre visível.** O painel fica por cima e grudado ao lado do emulador (Windows).
6. **Mensagens em português simples**, curtas, sem termos técnicos.
7. **Não quebrar o que ele já usa.** As teclas, os textos e as gravações dele valem mais que qualquer
   refatoração.

## O que existe hoje

| Parte | O que faz |
|---|---|
| Painel de mensagens (esquerda) | Textos prontos com um clique ou tecla; Colar, Enter; botão 🌐 Trocar proxy; ♻ limpar/reinstalar TikTok |
| Aba Gravações (janela única com abas, desde 07/12/2026) | Grava toques no emulador e repete (replay) antes de cada mensagem |
| Aba E-mails | Caixa de Recebimento (API própria); botão ⟳ mostra só e-mails que ainda não viraram conta |
| Aba Contas | Contas guardadas; assistente "Criar conta" passo a passo; 🗑 Excluir contas (escolhe várias) |
| Assistente de conta | Data de nascimento → E-mail → Código → Senha → Bio → Foto, uma tecla (F11) por passo |
| Abas Senhas, Bio, Fotos | Geradores e bancos para o cadastro |
| Curtir automático (F7) | Toque duplo no vídeo do TikTok a cada N segundos |
| Akmgen no emulador (pasta `akmgen/`, desde 07/12/2026) | 📱 aparelho novo (modelo, série, Android ID), 🔋 bateria simulada, 🧦 proxy SOCKS5 e 📲 criar o celular virtual; tudo em ⚙ → Ao ligar o emulador |

Arquivos: `painel_textos.py` (tudo), `iniciar_tudo.py` (abre tudo e liga o emulador → `IniciarTudo.exe`),
`akmgen/` (aparelho novo, bateria, SOCKS5 — era o Akmgen-Win solto, agora vai dentro do `.exe`),
`textos.json` (configuração e dados, ao lado do `.exe`), `gravacoes/`, `fotos/`, `proxies_lista.txt`.

## Decisões técnicas que não podem ser desfeitas sem cuidado

- **Resolução do emulador fica em 1080×2400 (420 dpi).** As gravações guardam toques em pixels da
  tela. Baixar a resolução deixaria o emulador mais leve, mas estragaria todas as gravações.
- **Emulador: 4 GB de RAM, 4 núcleos, GPU SwiftShader.** Com 6 GB ele travava ao abrir; com a GPU
  automática também. Com 2 núcleos ficava lento com o PC quase parado (04/12/2026: passou para 4 se o PC
  tiver 8 threads ou mais; o painel troca 2 → 4 uma vez, marcando `nucleos_4`). A RAM continua em 4 GB. O painel força isso ao ligar (`ram_emulador_mb`, `nucleos_emulador`,
  `gpu_emulador` no `textos.json`) e ajusta o `config.ini` do aparelho (`CONFIG_LEVE`).
- **Emulador leve:** câmeras, microfone, GPS e sensores desligados, Quick Boot, sem animação de boot.
  Na primeira vez que cada aparelho liga, o painel desliga as animações, o Bluetooth e as buscas de rede
  em segundo plano (`AJUSTES_LEVES`) e desativa os apps da lista `APPS_PESADOS`, inclusive a **Play Store**
  (sincronizava o tempo todo e atualizaria o TikTok sozinha, estragando as gravações). Ao mudar essas listas,
  suba `VERSAO_LEVE` para os aparelhos já leves receberem a lista nova. Desligar com `"emulador_leve": false`;
  reativar um app com `adb shell pm enable <pacote>`.
- **📱 Aparelho novo vem desligado.** Trocar a identidade no meio do uso pode derrubar a conta logada do cliente,
  então `emu_aparelho_novo` começa em `false` e ele liga quando quiser (⚙). A 🔋 bateria simulada vem ligada: não
  mexe em conta nenhuma. E o aparelho novo **não** apaga os dados do TikTok — isso é só o botão ♻.
- **Modelo de Samsung/Pixel pelo ramdisk (07/12/2026).** Na imagem com Play Store o modelo entra antes de o Android
  subir (`akmgen/ramdisk.py`, ligado com `emu_modelo_fixo`), sem root. O aparelho fica fixo: trocar = boot a frio
  (uns 2-3 min). **Nunca** pôr o patch de segurança, o release ou o SDK no ramdisk: patch mais velho trava o boot
  (KeyMint). O item abaixo continua valendo para o Android ID, que só muda zerando.
- **Imagem com Play Store não deixa trocar o modelo (pelo adb).** O `Celular_Painel` usa `google_apis_playstore` (a Play Store
  fornece serviços que a verificação do TikTok usa), e nela o adb não vira root: do 📱 aparelho novo só o número
  de telefone pega. O Android ID que os apps veem (por app, desde o Android 8) só muda zerando o emulador: é o
  botão ♻ → 📱 Aparelho novo de verdade (zera e reinstala o TikTok e o Studio da pasta `apps` sozinho).
  Trocar a imagem por `google_apis` ganharia modelo e Android ID sem reinstalar, mas perderia a Play Store.
- **Proxy só HTTP (o SOCKS5 vai pela ponte).** O proxy do Android (`settings global http_proxy`) não aceita SOCKS:
  os `socks5://` da lista funcionam porque a ponte do painel converte (pasta `akmgen/`). Proxies grátis
  caem rápido: o botão testa antes de aplicar e baixa listas novas quando nenhum funciona.
- **Ler a tela leva ~3 s** (é o `uiautomator` do Android). Já está numa chamada só; não dá para baixar
  mais sem um app de acessibilidade instalado no emulador.
- **Colar em vez de `adb input text`** para mensagens (acentos e emojis). E-mail, senha e código são
  digitados direto (só letras e números).

## Entrega para o cliente

- Gerar com `python gerar_entrega.py`: cria `entrega\PainelAcessivel.zip`.
- O zip **não leva o emulador**: a licença do Android SDK não permite redistribuir. Leva o instalador
  (`instalador\Instalar_Emulador.ps1`), que baixa o oficial do Google e cria o aparelho `Celular_Painel`
  já leve.
- O zip **não leva dados pessoais**: sem contas, senhas, token de e-mail, proxies salvos ou caminhos deste
  PC. O `gerar_entrega.py` limpa isso; confira se mudar a lista de chaves do `textos.json`.

## Como gerar os executáveis

```powershell
.venv-build\Scripts\python -m PyInstaller --noconfirm IniciarTudo.spec
.venv-build\Scripts\python -m PyInstaller --noconfirm PainelTextos.spec
```

Feche o painel antes: com ele aberto o Windows não deixa trocar o `.exe`.

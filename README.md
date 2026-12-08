# Painel de textos para emulador Android (acessibilidade)

> **Antes de mexer:** leia o [CONTEXTO_CLIENTE.md](CONTEXTO_CLIENTE.md) (quem é o cliente, regras de design e
> decisões que não podem ser desfeitas). Para mandar ao cliente: `python gerar_entrega.py` →
> `entrega\PainelAcessivel.zip` (sem emulador e sem dados pessoais; o instalador baixa o emulador oficial).
> O antigo `painel_emulador.py` (troca de Android ID) está em `_antigo\`.

## Contexto

Um cliente com deficiência em uma das mãos quer usar emuladores de celular para jogar um MMORPG.
Ele deixa mensagens prontas (ex.: "Bom dia família e amigos do nosso MMORPG favorito!") e hoje precisa
copiar e colar manualmente. O objetivo é **um clique = preencher a caixa de texto do emulador**, com o
mínimo de movimento possível.

## Solução atual

Um painel desktop (Python + Tkinter), sempre por cima do emulador, que:

1. Mostra cada texto salvo como um botão grande.
2. Ao clicar, copia o texto para a área de transferência do PC.
3. Após ~400 ms, manda `KEYCODE_PASTE` ao emulador via `adb`.

O emulador do Android Studio sincroniza a área de transferência com o PC, então o texto
(com acentos, emojis e quebras de linha) chega na caixa de texto que estiver em foco.

## Arquivos

| Arquivo | Descrição |
|---|---|
| `painel_textos.py` | Painel principal: textos prontos com um clique, mais COLAR / ENTER. |
| `iniciar_tudo.py` | Abre o painel completo e liga o emulador (vira o `IniciarTudo.exe`). |
| `editor_blocos.py` | O editor de blocos das gravações (aberto pelo painel de gravações). |
| `waydroid_linux.py` | Só no Linux: Waydroid (ligar, conectar o adb) e teclas globais por `/dev/input`. |
| `akmgen/` | O Akmgen dentro do painel: 📱 aparelho novo, 🔋 bateria simulada, 🧦 proxy SOCKS5 e 📲 criar o celular virtual. Vai dentro do `.exe`. |
| `instalador/instalar_linux.sh` | Instalador do Linux (Waydroid, adb, tradução ARM, ícone do painel). |
| `textos.json` | Criado automaticamente. Guarda os textos e as configurações. |

## Requisitos

- Python 3 com Tkinter (no Linux: `sudo apt install python3-tk`).
- `adb` (Android platform-tools) no PATH, ou ajustar a variável `ADB` no topo do script.
- Emulador ligado. Se houver mais de um dispositivo, preencher `SERIAL` (ex.: `emulator-5554`).

## Como rodar

```bash
python painel_textos.py
```

Uso: tocar na caixa de texto no emulador, depois clicar na mensagem **ou apertar a tecla dela**.

- **Teclas de atalho:** cada mensagem tem a sua tecla, mostrada no cartão. Mensagens novas ganham a próxima
  livre entre F1–F11. Para trocar: botão direito → **Mudar tecla de atalho** e apertar a tecla desejada.
  Vale F1–F11, teclado numérico, Insert/Home/End/PgUp/PgDn ou qualquer tecla com Ctrl/Alt (ex.: Ctrl+1).
  Letras, números e espaço sozinhos são recusados para não atrapalhar a digitação no jogo. Se a tecla já
  for de outra mensagem, ela passa para a nova. "Nenhuma" deixa a mensagem só no clique.
  No Windows as teclas funcionam mesmo com o emulador em foco (desligue com `"atalhos_globais": false`).
- **Botão direito em uma mensagem:** editar, mudar a tecla, ligar/desligar "Apertar Enter depois", mover
  para cima/baixo (a tecla vai junto) e apagar (pede confirmação). Mensagens com ⏎ apertam Enter depois.
- **`{saudacao}`** dentro de um texto vira "Bom dia" (5h–11h59), "Boa tarde" (12h–17h59) ou "Boa noite"
  pelo relógio do PC. Ex.: `{saudacao} família!`. O botão já mostra o texto trocado.
- **Aba Gravações:** guarda vários caminhos de toques, organizados em
  pastas (ex.: uma pasta por jogo, uma gravação por canal de chat). A gravação **em uso** (●) roda antes de
  cada mensagem: o painel toca nos lugares gravados, espera a caixa abrir, envia o texto (e o Enter, se a
  mensagem tiver ⏎) e faz os passos de depois. Clicar numa gravação liga ou desliga o uso; **▶** faz o
  replay sem enviar texto (vira **■** para parar).
  - **Gravar:** clique em **● Gravar nova** e espere aparecer **● Gravando**. Faça no emulador o caminho
    normal (toques e o botão Voltar da barra do emulador). Na caixa de texto, clique em **Texto aqui**. Se
    quiser, continue gravando o que vem depois do texto (ex.: tocar em Enviar) e clique em **Concluir**.
    Dê um nome e escolha a pasta. **Desfazer** apaga o último passo; "● Gravando · cancelar" desiste.
    Sem "Texto aqui", o texto entra depois do último toque (um toque só = marcar a caixa).
  - **Botões do painel na mesma gravação (todas as abas):** durante o **● Gravar nova** dá para usar
    qualquer aba (faixa vermelha "● Gravando" com Concluir/Cancelar em todas). Os botões que fazem algo no
    emulador entram na gravação junto com os toques, e no replay fazem assim:
    E-mails: Colar e-mail (o da conta do ⚡, ou o mesmo), Colar código (**espera o código novo** chegar,
    até 3 min), Colar assunto. Senhas: Gerar nova (gera outra) e Colar (a mais nova). Bio: Sortear (sorteia
    de novo) ou a frase clicada. Fotos: a mesma foto. Empresa: Preencher sozinho, imagem do CNPJ,
    ⇄ Gerenciador, Colar de cada dado. Contas: Colar e-mail/senha, ▶ Pelo app, Pelo Chrome (com a conta do ⚡).
    Uma gravação com login vira um botão **⚡ nome** em cada conta (até 3), que espera cada passo terminar
    e para com aviso se um falhar. O ▶ dela pergunta a conta. Ela não fica "em uso" antes das mensagens.
  - **Pastas:** **+ Pasta** cria uma; clicar no nome abre ou fecha. Botão direito numa pasta: gravar nova
    nela, renomear, apagar. Botão direito numa gravação: usar, replay, testar até a caixa, renomear, mover
    para outra pasta, duplicar, exportar cópia, apagar. Em **⋯**: importar gravações (`.json`), abrir a
    pasta no Windows e esconder o painel (para mostrar de novo: ⚙ → Painel de gravações).
  - **Tecla de atalho da gravação:** botão direito na gravação → **Tecla de atalho…**, aperte a tecla e
    escolha o que ela faz: **replay** da gravação (apertar de novo durante o replay para) ou **usar esta
    gravação antes das mensagens** (ex.: uma tecla por canal de chat). Valem as mesmas teclas das mensagens,
    e funcionam com o emulador em foco e até com o painel de gravações escondido. Uma tecla serve para uma
    coisa só: se já for de uma mensagem ou de outra gravação, passa para a nova (com aviso). A tecla aparece
    no cartão da gravação e fica guardada no arquivo dela (vai junto ao renomear ou mover; **Duplicar** e
    **Importar** criam a cópia sem tecla).
  - **Velocidade do replay** (embaixo do painel de gravações, ou em ⚙): **Igual à gravação** (gravou em 10 min,
    repete em 10: dá para ver cada passo), **2× mais rápido** (padrão: gravou em 10 min, faz em uns 5) ou
    **Rápido** (o jeito antigo: só a espera mínima entre passos, no máximo 6 s, bom para jogo e chat). Pausa
    muito longa na gravação fica limitada a 2 min (1 min no 2×). Os botões do painel na gravação (login,
    Gerenciador…) sempre esperam terminar antes do próximo passo.
  - As gravações ficam em `gravacoes/<pasta>/<nome>.json`, ao lado do painel: dá para copiar a pasta para
    outro PC. A gravação única da versão anterior vira `gravacoes/Geral/Gravação 1`.
  - **▶▶ Fazer a gravação em todas as contas** (aba Contas, ou no ▶ de uma gravação com botões → "Fazer em
    todas as contas, uma por vez"): grave uma vez com uma conta (▶ Pelo app → … → ⇄ Gerenciador → toques
    até o pixel) e o painel repete com cada conta guardada, uma depois da outra. Já vêm marcadas as que ainda
    não fizeram; cada conta que termina ganha **✓ feita** (no botão ⚡ e na lista). Se uma der problema
    (verificação em branco, código que não veio, passo que demora demais), pula para a próxima e no fim diz
    quais deram problema. **■ Parar** para tudo. Contas sem senha guardada ficam de fora.
  - Cada toque gravado guarda em que app foi feito. No replay, antes de cada toque, se aparecer uma janela por
    cima que não estava na gravação (escolher conta do Google, pedido de permissão), o painel toca no X/Close dela
    (nunca aperta Voltar às cegas: se a janela já sumiu, Voltar faria o app voltar uma tela a mais);
    se o app certo ainda estiver abrindo, espera até 10 s antes de tocar.
  - **Código do e-mail (login, criar conta, Gerenciador)**: conta com e-mail da Caixa de Recebimento
    (@scalefleet.com.br) → o painel pega o código sozinho e a gravação segue. Qualquer outro e-mail (Gmail,
    Outlook, temporário) → abre a caixinha **Código do TikTok** com o e-mail da conta (com um bip); copie o
    código do e-mail, clique em **Colar** e **Enviar**, e a gravação continua sozinha até o fim. A caixinha
    espera até 15 min. Se o e-mail scalefleet demorar mais de 3 min, dá para colar à mão na mesma caixinha.
  - **🔑 Colar código do e-mail** (aparece enquanto grava, embaixo e na faixa vermelha): use na tela do código
    em vez de digitar. Ele cola o código e anota "Colar código" na gravação; no replay cada conta recebe o
    código dela (sozinho na scalefleet, pela caixinha nas outras). Com ▶ Pelo app o código já é tratado
    dentro do login, não precisa do 🔑.
  - **Botões do painel principal também entram na gravação**: Trocar proxy (próximo ou aleatório, da lista
    da aba Proxies), Remover proxy, ♻ Limpar dados e cache / Desinstalar e reinstalar (TikTok, Studio ou os dois), as
    mensagens, Colar, Enter e Curtir automático. No replay o painel faz igual e espera terminar (o proxy
    trocar, o app reinstalar) antes do próximo passo; não pergunta de novo o que já foi confirmado ao gravar.
    Ficam de fora só o que não mexe no emulador (⚙, + Nova, Acoplado) e "Reinstalar o emulador" (desliga o
    emulador e cortaria a gravação).
  - **Clicar numa gravação = rodar agora, ao vivo** (igual ao ▶), na velocidade escolhida. "Usar antes das
    mensagens" (rodar antes de cada mensagem) ficou só no botão direito; ao atualizar, a gravação que estava em
    uso foi tirada uma vez, e gravação nova não fica mais em uso sozinha.
  - **Tela branca depois do código (verificação de segurança do TikTok)**: a Play Store voltou a ficar ligada
    (a VERSAO_LEVE 3 religa onde a 2 tinha desligado; a verificação pode depender dos serviços dela). Se a tela
    do TikTok ficar em branco por mais de 1 minuto, o painel avisa: Voltar e entrar pelo botão Pelo Chrome. Numa
    gravação/fila, se o ▶ Pelo app cair na verificação em branco, o painel tenta sozinho uma vez pelo Chrome.
  - **Login confere o e-mail**: com o emulador lento o Android perdia letras ("@gmail.c"); o painel lê o campo e
    digita de novo se faltar algo. "No internet connection" no login: espera e tenta de novo (até 3 vezes).
  - **🧩 Editor de blocos** (botão **🧩 Montar em blocos**, ou botão direito numa gravação → **Editar em
    blocos…**): monta e muda gravações ligando blocos com setas, sem precisar gravar de novo. A paleta da
    esquerda tem os toques e teclas do celular, **⏱ Esperar**, **✎ Ponto do texto** e todos os botões do painel
    (login, colar, proxy, Gerenciador…). Clicar num bloco põe ele depois do bloco escolhido; arrastar o ● da
    direita de um bloco até outro muda a ordem. O lado direito mostra os detalhes do bloco escolhido (no toque,
    clique no celularzinho para escolher o ponto). **Del** apaga, **Ctrl+D** duplica, **Ctrl+Z** desfaz,
    **⟲ Organizar** põe tudo em fileiras, **▶ Testar** salva e roda. Blocos de borda tracejada estão soltos:
    ficam guardados mas não rodam. Gravações feitas no ● Gravar nova abrem aqui também.
  - **Gravação dentro de gravação:** na paleta, em **Gravações**, cada gravação pronta vira um bloco **↪**:
    roda ela inteira como um passo só (ex.: "Login" + "Trocar foto" + "Postar" numa "Rotina completa"). Vale
    em todo lugar (clique, ▶, ⚡ das contas, fila de contas, usar antes das mensagens) e sempre usa a versão
    atual da de dentro. Até 8 níveis; uma gravação que usaria ela mesma (direto ou por outra) não é aceita.
    Renomear ou mover a de dentro atualiza quem usa; apagar avisa antes. No arquivo: `{"acao": "gravacao",
    "pasta", "nome"}`; a pausa é `{"acao": "esperar", "segundos"}`; a posição dos blocos fica em `"editor"`.
  - **🔁 Repetir (automação da automação):** clique num bloco ↪ e escolha **Quantas vezes rodar** (1 a 999; atalhos
    1, 2, 3, 5, 10, 20) e a **Pausa entre as vezes** (segundos; não pausa depois da última). O bloco mostra
    "🔁 5×, pausa 3 s". No arquivo: `"vezes"` e `"pausa_s"` no passo `gravacao` (1 vez = sem a chave). Uma gravação
    que, aberta com as repetições, passaria de 50 000 passos não roda (avisa para diminuir).
  - **🗑 Apagar gravações…** (embaixo do painel de gravações, ou no ⋯): escolhe várias (ou **Todas**) e
    apaga de uma vez; a pasta que fica vazia some (menos a Geral). A confirmação é no próprio botão (ele vira
    **Sim, apagar N**: clique de novo), sem janelinha do Windows que pode ficar escondida atrás do painel. O
    **Apagar…** do botão direito numa gravação abre a mesma janela já com ela marcada. Fica anotado no erros.log. A caixinha **Limpar também as fotos que o
    painel mandou para o celular** apaga a pasta `Pictures/Perfil` do emulador (as fotos de perfil e do CNPJ
    que foram se acumulando na galeria); as fotos da aba Fotos no PC continuam.
  - Se o adb der erro no meio de uma gravação com botões (login, Gerenciador…), ela para e diz em que passo
    parou, em vez de ficar esperando para sempre.
  - Funciona com o jogo em pé ou deitado. Se o jogo mudar de layout, grave de novo. Se a caixa demorar
    para abrir e o texto se perder, aumente `atraso_toque_ms` (padrão 500). Com a tela do emulador apagada
    os toques se perdem.
- **Uma janela só, com abas:** Mensagens, Gravações, E-mails, Contas, **Cadastro** e Empresa, em duas linhas de
  três. Em cima ficam o selo do emulador, o Curtir auto, o **⋯** (menu da aba aberta) e o **⚙**; embaixo, um rodapé
  de recados para todas as abas. As teclas (F1–F11 e as das gravações) valem com qualquer aba aberta, e a faixa
  vermelha "● Gravando" com Concluir/Cancelar aparece em todas, inclusive em Mensagens. (Antes eram duas
  janelas, uma de cada lado do emulador; na primeira vez a janela abre em Mensagens, com pelo menos 380 de
  largura.) **Cadastro** junta Senhas, Bio e Fotos, com três botões de troca logo abaixo das abas, e volta para a
  última das três que estava aberta (`aba_cadastro`; `aba_direita` continua guardando `senhas`, `bio` ou
  `fotos`). As explicações longas de cada aba ficam em **ⓘ Dicas desta aba**, que abre e fecha.
- **Aba 🌐 Proxies:** em cima, o proxy **em uso no emulador** (com ✕ tirar) e o último teste dele (tempo de resposta,
  IP de saída e cidade/país). Embaixo, **Meus proxies** (`proxies` no textos.json): clicar num põe ele no emulador
  (testa antes; se não responder, avisa e não troca); bolinha verde = funcionou no último teste, vermelha = caiu.
  **⟳ Testar todos** testa a lista de uma vez pelo PC (HTTPS, como os apps) e mostra o país dos que funcionam.
  Botões: **⇆ Próximo**, **🎲 Aleatório**, **+ Adicionar meus** (cola vários de uma vez, `ip:porta` ou
  `ip:porta:usuário:senha`, também `usuário:senha@ip:porta`; já vem preenchido se houver proxies copiados, e testa
  os novos) e **⟳ Testar todos**. **📌 Fixos:** os proxies do `proxies_fixos.txt` (ao lado do painel, um por
  linha, fora do git porque tem senha) entram sozinhos no começo da lista toda vez que o painel abre e não saem
  dela (nem pelo "tirar os que caíram"). Botão direito num proxy: usar, testar, copiar, tirar da lista; no ⋯: tirar os
  que caíram. O proxy fica só nesta aba (saiu da aba Mensagens) e não há mais download de proxies grátis: o
  Próximo/Aleatório só usa a lista, e os que não respondem continuam nela.
  - **Proxy SOCKS5 (🧦):** a lista aceita `socks5://ip:porta` e `socks5://ip:porta:usuário:senha` (também
    `socks5h://`). O Android não fala SOCKS de jeito nenhum, então todo SOCKS5 passa pela **ponte** do painel
    (abaixo), que fala HTTP com o celular e SOCKS5 com o proxy — quem faz o SOCKS5 é a pasta `akmgen/`. O teste do
    proxy (⟳, Próximo, Aleatório e a conferida de cada minuto) também passa por lá, porque o urllib não fala SOCKS.
    Sem a pasta `akmgen/` as linhas `socks5://` são ignoradas, como antes. SOCKS4 não serve.
  - **Proxy com senha (🔒):** o Android só aceita `ip:porta`, então o painel abre uma **ponte** no PC (porta 8899,
    no IP do PC visto pelo emulador: o gateway do Waydroid, ou 127.0.0.1 → 10.0.2.2 no emulador do Android
    Studio). No Windows (emulador do Android Studio) funciona igual: a ponte escuta só no 127.0.0.1, então o
    firewall não pergunta nada. O celular usa a ponte e a ponte põe o usuário e a senha em cada pedido ao proxy (HTTPS passa em
    túnel). Só aceita conexões do próprio PC e de redes internas. **Com o painel fechado o emulador fica sem
    internet** até o painel abrir de novo (a ponte volta sozinha) ou tirar o proxy. A senha só fica no
    textos.json: na tela, no Status e no erros.log aparece `ip:porta 🔒`.
- **Emulador do Android Studio (Windows): ⚙ → Ao ligar o emulador (Android Studio)** junta tudo num lugar, cada
  coisa ligando/desligando sozinha: ⚡ modo leve (`emulador_leve`), memória (`ram_emulador_mb`), núcleos
  (`nucleos_emulador`), vídeo (`gpu_emulador`), DNS (`dns_emulador`), 📱 aparelho novo e 🔋 bateria simulada (Akmgen,
  abaixo), atalho para a aba Proxies (proxy com senha ou SOCKS5, vale na hora) e ♻ reinstalar do zero. Tudo vale na
  próxima vez que ligar, menos a bateria e o 📱 Trocar agora, que valem na hora. No Waydroid esse item não aparece
  (lá fica o menu do Akmgen).
- **Akmgen no emulador do Android Studio (pasta `akmgen/`):** o que no Linux são os scripts `.sh` do Akmgen, no
  Windows são módulos Python dentro do painel (vão no `.exe`; não precisa de Python nem de senha no PC do cliente).
  Em ⚙ → **Ao ligar o emulador (Android Studio)**:
  - **📱 Celular com modelo de Samsung/Pixel** (`emu_modelo_fixo`, ligado por padrão, desde 07/12/2026): vale
    também na imagem com Play Store, sem root (`akmgen/ramdisk.py`). O painel monta uma cópia do `ramdisk.img`
    na pasta do aparelho (`ramdisk-aparelho.img`) com `/force_debuggable` e `/adb_debug.prop` — o mecanismo de
    "ramdisk de debug" do próprio Android, que o init lê **depois** do `build.prop` — e liga o emulador com
    `-ramdisk <cópia> -append-userspace-opt androidboot.verifiedbootstate=orange` (o init só lê o arquivo com o
    bootloader "destravado"; `vbmeta.device_state=unlocked` não basta no Android 16). Modelo, marca, fingerprint
    e série mudam para todos os apps desde o boot; o adb continua sem root.
    - O aparelho é sorteado uma vez (Samsung ou Pixel, ou a marca do ⚙) e fica fixo (`emu_perfil`,
      `emu_serial_aparelho`): ligar de novo é Quick Boot (~15 s). Quando o aparelho muda (`emu_perfil_boot`
      diferente), o painel liga a frio sozinho (`-no-snapshot-load`): o primeiro boot com um fingerprint novo leva
      uns 1,5-3 min, porque o Android acha que foi atualizado e reprocessa os apps.
    - **Nunca** vão no ramdisk o patch de segurança, o release e o SDK (`ramdisk.PROIBIDAS`): o SM-A605FN diz
      patch 2019-03-01, e no Android 16 isso é "downgrade" para o KeyMint, que não libera a criptografia dos
      dados — o Android não termina de ligar (testado).
    - Fica visível para os apps que o bootloader está destravado (`ro.boot.verifiedbootstate=orange`), como num
      celular de verdade destravado.
    - **📱 Trocar o aparelho agora** sorteia outro, religa o emulador e troca o número de telefone.
  - **📱 Aparelho novo a cada vez que liga** (`emu_aparelho_novo`, desligado por padrão): sorteia um dos 29
    aparelhos de verdade da lista (`akmgen/perfis.py`, a mesma do `waydroid-perfis.json`) e troca modelo, marca,
    fingerprint, número de série, o Android ID de cada app e o número de telefone. **Marca do aparelho sorteado** (`emu_marca`) limita a samsung,
    google, xiaomi ou motorola; o aparelho não repete duas vezes seguidas (`emu_aparelho_ultimo`).
    **📱 Trocar o aparelho agora** faz isso no celular já ligado, sem religar. Não apaga os dados do TikTok — isso
    continua sendo o botão ♻, de propósito: trocar de aparelho não deve derrubar a conta em uso.
  - O release e o SDK do Android **não** são trocados: têm de combinar com o sistema que está rodando.
  - **Android ID:** desde o Android 8 cada app vê o seu próprio, guardado no `settings_ssaid.xml`; o
    `settings put secure android_id` não muda o que o TikTok vê. O painel apaga esse arquivo e reinicia só o
    Android (stop/start, uns 30-60 s, o emulador fica ligado): todo app ganha um ID novo. O reinício também faz
    os apps verem o modelo novo (o `Build.MODEL` fica guardado desde que o Android subiu).
  - **Número de telefone:** sorteia um celular brasileiro (+55, DDD, 9…) pelo console do emulador
    (`adb emu phonenumber`), sem root. **IMEI e MAC não são trocados**: desde o Android 10 os apps não
    conseguem ler o IMEI, e o MAC que vai para a rede já é sorteado por rede Wi-Fi.
  - **Imagem com Play Store** (a que o instalador cria) não deixa o adb ser root: o modelo entra pelo ramdisk
    (acima), mas o Android ID que cada app vê não muda. Android ID novo de verdade nela: **📱 Aparelho novo de
    verdade** (abaixo), que já liga com outro Samsung/Pixel no mesmo boot.
  - **📱 Aparelho novo de verdade** (menu ♻ e ⚙ → Ao ligar o emulador): zera o emulador (wipe data, o mesmo do
    ♻ Reinstalar do zero), sorteia número e modelo pelo Akmgen e reinstala o TikTok e o TikTok Studio sozinho.
    É o jeito de o TikTok ver outro Android ID na imagem com Play Store. Como depois de zerar a Play Store fica
    sem conta, os apps voltam pelos instaladores da pasta `apps`: o painel confere se eles estão lá **antes** de
    apagar qualquer coisa (se faltar, avisa e não faz nada). Pergunta uma vez; leva uns 5-10 min. As contas
    guardadas no painel continuam. Não entra em gravações (desliga o emulador, como o Reinstalar do zero).
  - **🔋 Bateria simulada** (`emu_bateria`, ligada por padrão): começa entre 40% e 95%, perde 1% a cada 2-5 min e
    "põe na tomada" perto dos 20% até uns 80-95%, com a temperatura variando — em vez dos eternos 100% na tomada,
    que denunciam emulador. Roda numa thread do painel; desligar a opção devolve a bateria real na hora, e fechar o
    painel só para a simulação.
  - **🎢 Acelerômetro com tremida de mão** (`emu_acelerometro`, ligado por padrão; tamanho em `emu_acel_ruido_g`,
    0.5 = ±0,5 g por eixo): a mesma conta do `waydroid-sensord` (celular inclinado 15°, "respiração" da mão,
    ruído fino e ±0,5 g uniforme), mandada ~10 vezes por segundo pelo console do emulador (uma conexão TCP só,
    com o token de `%USERPROFILE%\.emulator_console_auth_token`; sem console, usa `adb emu`, 2 por segundo).
    Liga ao ligar o emulador e na hora pelo ⚙; desligado ou com o painel fechado, fica só a gravidade. Com ele
    ligado o painel trava a rotação automática da tela (`tela_fixa`): a tremida poderia girar a tela sozinha e
    estragar as gravações. Os apps e jogos continuam escolhendo a própria orientação.
  - **📲 Criar o celular do painel** aparece quando não há nenhum aparelho virtual: cria o `Celular_Painel`
    (1080×2400, 420 dpi) com o SDK que já estiver no PC. A primeira instalação continua sendo o
    `1 - Instalar o emulador.bat`, que baixa o SDK do zero e liga a aceleração do processador.
  - No terminal, para testar sem abrir o painel: `python -m akmgen.fingerprint --listar`, `python -m akmgen.bateria`,
    `python -m akmgen.proxy socks5://ip:porta`, `python -m akmgen.setup_emulador`, `python -m akmgen.cli`.
- **Emulador do Android Studio (Windows):** ⋯ da aba Proxies → **DNS do emulador (ao ligar)**: o do PC, Cloudflare,
  Google ou Quad9 (`dns_emulador` no textos.json; vira `-dns-server` ao ligar). O "deixar leve" agora também zera
  o `animator_duration_scale` e limita os apps em segundo plano (`max_cached_processes=8`); os aparelhos já
  ajustados recebem isso na próxima ligada (VERSAO_LEVE 4).
- **Scripts do Akmgen ao ligar o Waydroid** (pasta `~/Documentos/Akmgen`, ou `pasta_akmgen` no textos.json;
  `akmgen_ao_ligar: false` desliga): toda vez que o painel liga o Waydroid, antes de abrir roda o
  `aplicar-agora.sh` pelo pkexec (pede a senha): fingerprint, serial, Android ID e DNS novos, **dados do TikTok
  apagados**, e o container reinicia (o `waydroid-net.sh` sorteia o MAC e pega o próximo proxy rotativo). Depois
  que o Android liga: animações desligadas, `max_cached_processes=8` e o simulador de bateria
  (`waydroid-bateria.sh`). A resolução do `waydroid-rapido.sh` (720×1600) **não** é aplicada: o painel usa a
  1080×2400 das gravações. Senha cancelada: liga com o mesmo aparelho.
  Cada parte liga/desliga sozinha em ⚙ → **Ao ligar o Waydroid (Akmgen)**: 📱 aparelho novo (`akmgen_aparelho`),
  🌐 proxy rotativo do Akmgen (`akmgen_proxy`; desligado, para o redsocks: internet direta ou o proxy do painel),
  🔋 bateria simulada (`akmgen_bateria`; desligada, volta a bateria real) e ⚡ sem animações (`akmgen_leve`). A senha
  é pedida uma vez só, e só quando precisa (aparelho novo, ou ligar/desligar o proxy rotativo). O MAC novo vem do
  sistema, a cada vez que o container reinicia, e não tem opção.
- **Aba 📱 Status do emulador:** mostra, em cartões, o **IMEI**, o **Android ID**, o **IP** (na internet e na rede do
  PC), o **DNS**, a **geolocalização** (pelo IP de saída, aproximada; ip-api.com) e o GPS do celular, o **fingerprint**
  (com modelo e versão do Android), o **proxy** do celular, o fuso e o idioma, e o **tempo de sessão** (celular ligado
  há…, painel aberto há…, contando sozinho). Lê sozinha ao abrir a aba; **⟳ Atualizar** lê de novo. Clicar num valor
  copia; **Copiar tudo** copia a lista. Avisa quando o fuso do celular não bate com o país do IP, quando o proxy não
  responde e quando o painel tinha proxy mas o celular está sem. Emulador sem chip (Waydroid, AVD sem rádio) não tem
  IMEI: o cartão diz isso. O IP de saída é testado pelo PC, passando pelo proxy do celular (ou o do painel).
- **Aba E-mails:** conecta ao painel **Caixa de Recebimento**
  (https://esacaladaemail.netlify.app/) usando a mesma API e o mesmo token do site. Na primeira vez, informe
  o endereço da API (já vem `https://mail.scalefleet.com.br/painel-api`) e o token. A aba atualiza a cada
  10 s e mostra as contas online, as não lidas e as **chegadas recentes**, e avisa quando chega e-mail novo.
  - **Colar e-mail** cola o endereço da conta no emulador (ex.: para cadastro no jogo).
  - **Colar código 777000** aparece quando o assunto do último e-mail tem um código de verificação
    (4 a 8 dígitos, também "123 456" ou "123-456"): cola só os números. **Colar assunto** cola o assunto
    inteiro. Clicar em qualquer e-mail da lista cola o código dele, ou o assunto se não houver código.
  - O texto vai do mesmo jeito que as mensagens: faz antes a gravação em uso, depois cola (ou digita).
  - Em **⋯**: atualizar agora, trocar servidor ou token, desconectar (apaga o token deste PC).
  - O token fica salvo em `textos.json`, ao lado do painel. Não compartilhe esse arquivo.
- **adb certo e gravação que não cai:** o painel usa o adb do Android SDK (o mesmo do emulador) antes do
  que estiver no PATH: dois adb de versões diferentes (ex.: o do scrcpy) derrubam o servidor um do outro e
  cortavam a gravação. Se a ligação com o emulador cair durante a gravação, ela reconecta sozinha e
  continua; se não voltar em ~1 minuto, pede o nome para salvar o que já foi gravado.
- **Emulador travado:** a cada minuto o painel confere se o Android do emulador responde. Se não responder
  2 vezes seguidas, reinicia o adb; na 3ª, fecha o emulador e liga de novo sozinho (cold boot) e avisa. Não
  mexe enquanto o emulador está ligando ou reiniciando de propósito. Antes de ligar, apaga as travas
  (`*.lock`) que um fechamento à força deixa na pasta do aparelho e que impediriam o emulador de abrir.
- **Ligar emulador:** quando não há janela de emulador aberta, aparece no topo do painel um botão grande
  **▶ Ligar emulador** (também em ⚙ → Ligar emulador). Ele abre o aparelho virtual do Android Studio e avisa
  quando o Android terminou de ligar. Se houver mais de um aparelho, escolha em ⚙ → Ligar emulador. O painel
  lembra a escolha. O emulador continua aberto mesmo se o painel fechar.
  Em ⚙ → **Abrir ao ligar o emulador** dá para escolher um app (ex.: TikTok) que o painel abre sozinho assim
  que o emulador termina de ligar. "Nenhum" desliga. Vale quando o emulador é ligado pelo painel (botão ou
  `IniciarTudo.exe`), não quando é aberto pelo Android Studio. Só funciona com o emulador do
  Android Studio. BlueStacks, LDPlayer e os outros continuam sendo abertos por eles mesmos.
- **Cadastro → Senhas:** **Gerar nova** junta um nome, uma data e um
  bicho, cada um com a inicial maiúscula (ex.: `Julia2003Gato`), sem repetir as já geradas. **Colar** manda a
  senha para o emulador (fazendo antes a gravação em uso), **Copiar** só copia no PC. As senhas geradas ficam
  guardadas em `textos.json` (até 30), para saber qual foi usada; clicar numa delas cola de novo, botão direito
  copia. Em **⋯**: editar as listas de nomes, datas e bichos (separados por vírgula) e apagar as guardadas.
  Com as listas padrão são 360 combinações: servem para contas de jogo, não para contas importantes.
  **Guardar com o e-mail…** abre a ficha de conta já com essa senha.
- **Assistente de criar conta** (aba Contas → **Criar conta nova**, ou a tecla **F11**). Mostra 5 passos:
  E-mail, Senha, Código do e-mail, Bio e Foto de perfil. A tecla (ou o botão azul) faz o passo destacado e
  passa para o próximo.
  **Achar o campo sozinho:** o painel lê a tela do emulador (`uiautomator dump`) e acha o campo pela dica
  ("Email address", campo de senha, "code"...). Ele toca no campo, apaga o que já tiver escrito e preenche.
  E-mail, senha e código são digitados (`input text`), porque a área de transferência do PC às vezes não
  chega ao emulador. A bio é colada e conferida: se não entrou, cola de novo. Se a tela não tiver o campo
  certo (ex.: a senha na tela de e-mail), ele **não cola nada**, avisa e volta para o passo. Depois de colar,
  toca em Continue/Next/Avançar/Salvar. As duas coisas ligam e desligam em ⋯ da aba Contas. As teclas
  F9/F10/F8 também acham o campo, mas não avançam. O e-mail sugerido é o primeiro da
  aba E-mails que ainda não tem conta. A senha é gerada sozinha. O código só vale se chegar depois de abrir
  o assistente: quando ele chega, o passo mostra o número. A bio é sorteada, e a foto é a primeira do banco
  ainda não usada. Se todas já foram usadas, o painel desenha uma nova.
  **Bio e foto direto no perfil** (TikTok, ligado por padrão; ⋯ da aba Contas desliga). Depois que a conta
  está criada, o passo Bio faz sozinho Perfil → Editar perfil → Bio, escreve e toca em Salvar. O passo Foto
  manda a foto para a galeria e faz Trocar foto → Escolher da galeria → primeira foto → Salvar/Confirmar.
  No caminho, aceita pedidos de permissão e fecha avisos como "Agora não". Ele procura os botões pelo nome,
  em inglês e em português. Se não achar algum botão, para, avisa qual faltou e volta para o passo. Também
  salva a tela em `tela_travou.xml` e anota no `erros.log` os textos que estavam na tela, para ajustar os
  nomes. **Ainda não foi testado com uma conta logada**: as telas de editar perfil não puderam ser vistas. Cada passo tem **Pular** e uma opção "outra". Clicar no nome de um passo volta nele. A
  conta é guardada sozinha assim que tem e-mail e senha. O assistente cola direto no campo em foco, sem rodar
  a gravação em uso.
- **Teclas das ações:** na primeira vez, o painel usa **F11** para o próximo passo do assistente, **F10**
  para colar o último código de e-mail, **F9** para a senha da última conta e **F8** para sortear e colar
  uma bio, e **F7** para ligar/desligar o curtir automático no TikTok Studio (ou no TikTok). Só pega as teclas que as mensagens e
  gravações não usam. Cada tecla sugerida é dada uma vez só: se você tirar, ela não volta.
  **Curtir (F7)** faz um toque duplo no meio do vídeo (`cmd input tap` duas vezes, cerca de 75 ms de
  intervalo). No TikTok, o toque duplo só curte e nunca descurte. Só funciona com o TikTok aberto e uma conta
  logada. Na tela de cadastro, ele avisa e não toca em nada. **Curtir automático (F7):** apertar F7 curte na hora e liga um
  cronômetro que curte de novo a cada X segundos (padrão 30 s); apertar F7 de novo desliga. O botão **♥ Curtir auto** no topo do
  painel faz o mesmo (botão direito nele muda o tempo) e, ligado, mostra a contagem. Com ele ligado,
  aparece uma barra acima dos botões com a contagem regressiva, **Tempo** e **Parar**. Para mudar o tempo:
  clique na barra, em **Tempo**, ou ⚙ → **Curtir automático: a cada…** (aceita 30, 1:30 ou 2m; de 3 s a
  60 min). Durante uma gravação ele não toca na tela. Depois de 3 falhas seguidas (ex.: TikTok fechado),
  desliga sozinho. Também há "colar o e-mail da última
  conta", que começa sem tecla. Para trocar: ⋯ → **Teclas de atalho** (nas abas E-mails, Senhas, Contas
  e Bio). Essas teclas também colam direto, sem a gravação em uso.
- **♻ Limpar / reinstalar TikTok** (botão acima de Colar/Enter): menu com *Limpar dados e cache* (`pm clear`: a conta sai) e *Desinstalar e reinstalar*, para o TikTok Studio, o TikTok ou os dois. Sempre pergunta antes. A reinstalação é toda automática: desinstala, confere o espaço (com menos de 1,5 GB livre reinicia o Android do emulador, o que apaga os restos de instalações que falharam), instala a versão mais nova **pela Play Store** (se ela pedir espaço, reinicia e tenta de novo) e no fim abre o TikTok na tela de login. Sem conta na Play Store, usa o instalador. O instalador é procurado na pasta `apps` ao lado do painel e depois em Downloads: o `.apk`/`.xapk` mais novo com "studio" ou "creator" no nome é o Studio; com "tiktok" é o TikTok. De um `.xapk`, instala só as partes do processador, da tela e dos idiomas (português, inglês e o do emulador). Se faltar o instalador, não desinstala nada. Desliga o curtir automático antes de começar.
- **Registro de erros:** o painel escreve em `erros.log`, ao lado dele:
  - quando abre e quando fecha normalmente;
  - quando a janela do emulador some ou aparece;
  - todo erro inesperado, com os detalhes.

  Se o painel sumir sem a linha "painel fechado normalmente", ele caiu. Mande esse arquivo para análise: ele
  não tem senhas. Passando de 1 MB, o arquivo vira `erros.log.antigo` e começa um novo.
- **Aba Contas:** guarda o e-mail e a senha de cada conta criada, e onde é usada (ex.: TikTok). **+ Guardar
  conta** abre a ficha: o ▾ do e-mail lista as contas da aba E-mails, e **Gerar** cria uma senha nova. Cada
  conta tem **Colar e-mail** e **Colar senha**. A senha aparece como •••• até clicar em "ver / esconder".
  Botão direito: copiar, editar ou apagar. Fica no `textos.json` sem proteção.
  - **▶ Entrar no TikTok** (em cada conta): abre o TikTok e faz o login sozinho (Add another account → Use
    phone / email / username → Email / Username → e-mail → Continue → senha → Log in). Senhas com símbolos
    funcionam. Se o TikTok já estiver com uma conta entrada, avisa para sair dela antes.
    Conta que já existe cai na verificação de "login suspeito", e no emulador essa página do app fica
    branca. Cada conta tem dois botões, que não se misturam: **▶ Pelo app** (só o app; se cair na verificação
    branca, para e avisa) e **Pelo Chrome**, que entra **primeiro pelo site** (tiktok.com no Chrome do emulador, onde a
    verificação abre): sai da conta que estiver no site, põe e-mail e senha e, quando pedir o código do
    e-mail, abre uma **caixinha no painel** (já vem com o que estiver copiado; Enter envia). Depois abre o
    app e entra sozinho (se o app pedir código, a caixinha aparece de novo). Quebra-cabeça, se houver, é
    feito no Chrome. Um login por vez (o painel recusa outro enquanto um está rodando).
    **Código automático:** se o e-mail da conta estiver na Caixa de Recebimento (aba E-mails, ex.:
    @scalefleet.com.br), o painel procura o código sozinho a cada 5 s, digita e fecha a caixinha. Só conta
    e-mail que chegou depois de começar o login. Outros e-mails (Hotmail, Gmail) usam a caixinha. O mesmo
    vale se o Gerenciador pedir código.
    Conta com **e-mail descartável** (maildrop, temp-mail, yopmail, mailinator…) mostra um aviso vermelho
    no cartão: o TikTok sempre pede essa verificação para elas. Crie as contas com Gmail ou Hotmail.
  - **📋 Guardar várias de uma vez:** cola uma lista (ou abre um bloco de notas .txt) com uma conta por
    linha: `email senha`, `email|senha`, `email:senha`, ou "E-mail: …" com "Senha: …" na linha de baixo.
    Links são ignorados. Mostra quantas achou antes de guardar; e-mail que já existe só tem a senha
    atualizada. Cada conta vira um cartão com ▶ Pelo app e Pelo Chrome.
  - **Grupos por e-mail:** com contas de finais diferentes, aparecem botões **Todas**, **gmail.com**,
    **outlook.com**… que mostram só as contas daquele final (`contas_dominio` no `textos.json`).
- **Aba Empresa:** **+ Imagem do CNPJ** recebe o comprovante (PNG ou JPG, salvo em PNG na pasta `empresa`).
  O leitor de texto do Windows (Windows.Media.Ocr, sem internet) acha o número do CNPJ e confere os dígitos;
  os dados públicos (razão social, endereço, CEP…) vêm da BrasilAPI. Cada dado tem **Colar**.
  **✎ Preencher sozinho** lê a tela do formulário do TikTok, reconhece os campos pelo nome (inglês e
  português), preenche só os vazios e rola a tela; não toca em Enviar. **Mandar a imagem para a galeria**
  põe o PNG no emulador para anexar. Fica em `empresas` no `textos.json` (não vai na entrega).
- **⇄ Conectar ao Gerenciador (aba Empresa):** liga o Promover ao Gerenciador de Anúncios, só para conta
  em real (BRL); conta em euro fica de lado. Começa no Promover (ou no TikTok Studio) e segue as telas
  sozinho: aba **Meu** → *Tenha mais vantagens com o Ads Manager* → marca os termos → **Vamos começar** →
  *TikTok For Business deseja acessar sua conta* → **Continuar**. No site `ads.tiktok.com` preenche o
  formulário da empresa (Business Name = razão social, telefone com BR +55, termos comerciais) e o do
  imposto (CNPJ, estado, endereço, CEP). Nos dois ele **para**: quem confere escolhe o Industry e toca em
  Continue / Confirm (o CNPJ não muda depois de enviado). Clicar de novo continua de onde parou. O
  `input text` não digita acento: com o modo Digitar (ADBKeyBoard) ligado, o nome vai com acento.
  Pode começar de qualquer aba do TikTok: vai sozinho em Perfil → ☰ → TikTok Studio → Promover, em
  português ou inglês. Botões que o app desenha sem nome (o Promover do Studio, as páginas do Promover) são
  achados pelo leitor de texto do Windows na imagem da tela. Fecha a janelinha "Welcome to Promote", toca
  em Retry se a página der erro, e avisa quando o TikTok diz que o Promover está indisponível ou quando a
  conta não mostra o aviso do Ads Manager (costuma aparecer só em conta profissional).
  A imagem do CNPJ guardada na aba Empresa vai sozinha para a galeria do emulador (como `cnpj_...`, a mais
  nova). Se um dos formulários tiver botão de enviar documento (Upload / Carregar), o painel toca nele e
  escolhe essa imagem, pelo seletor de fotos ou pela lista de arquivos.
- **Data de nascimento (TikTok):** a roleta do TikTok não tem texto na tela ("Month/Day/Year picker"). O
  painel mexe o ano uma linha (o campo de cima passa a mostrar a data das roletas), calcula as linhas de
  mês, dia e ano, gira tudo seguido e confere no fim; se errar, volta ao jeito lento que confere cada arrasto.
  Nunca digita a data num campo de telefone/e-mail. A data aparece como "June 14, 1997".
- **Cadastro pelo e-mail:** no passo E-mail, se o TikTok estiver na tela de telefone, o painel toca em
  "Use phone or email" e na aba **Email** (só dentro do TikTok).
- **Proxy:** testado com HTTPS antes de usar (proxy que só passa HTTP deixa o TikTok sem internet). A cada minuto o painel confere o proxy do emulador; se morreu, tira e volta à internet do PC.
- **Aba E-mails, esconder:** cada conta de e-mail tem "esconder". As escondidas saem da lista e da ficha de
  conta; "N contas escondidas · ver" no fim da lista mostra de novo, e ⋯ → Mostrar contas escondidas traz
  todas de volta.
- **Cadastro → Bio:** 80 frases curtas para a bio (gerais, jogos, bichos, humor, motivação, música e comida) (o TikTok aceita até 80 letras). Clicar numa frase cola no
  emulador; **Sortear e colar** escolhe uma diferente da última. **+ Nova** e botão direito (editar, apagar).
  ⋯ → Voltar às frases padrão.
- **Cadastro → Fotos:** banco de fotos de perfil na pasta `fotos`, ao lado do painel. **Gerar 10 fotos novas** desenha
  fotos originais: pôr do sol, noite estrelada, mar, montanhas, abstrato, gatinho, patinha, flor, geométrico e
  luzes. Cada uma sai diferente, e nenhuma é foto de pessoa nem foi baixada da internet. **+ Do PC** copia
  imagens do computador. Clicar numa foto manda ela para a galeria do emulador (`Pictures/Perfil`) como a
  mais nova; no app, é só trocar a foto e escolher a primeira da galeria. A foto ganha a marca "usada" com a
  data. Miniaturas de JPG e WEBP precisam do Pillow (já vem nos `.exe`); sem ele só PNG e GIF aparecem.
- **Colar** (rodapé) cola o que estiver copiado no PC. No modo DIGITAR, digita esse texto pelo ADBKeyBoard.
- **+ Nova:** cria uma mensagem. `Ctrl+Enter` salva, `Esc` cancela.
- **Acoplado / Solto** (Windows): acoplado, a janela do painel gruda na lateral do emulador (do lado escolhido
  em ⚙; se não couber, do outro) com a mesma altura e acompanha quando a janela se move. Reconhece o emulador
  do Android Studio, BlueStacks, LDPlayer, MuMu, NoxPlayer e MEmu pelo título da janela.
- **⚙ Opções:** tamanho da letra, tema (claro, escuro, alto contraste), envio colando ou digitando
  (ADBKeyBoard, abaixo), acoplar e de que lado.
- Tudo isso fica salvo.

### Modo DIGITAR (ADBKeyBoard)

Para jogos que bloqueiam colar. Instale o APK uma vez no emulador
(https://github.com/senzhk/ADBKeyBoard/releases): `adb install ADBKeyboard.apk`.
Ao ligar o modo, o painel troca o teclado do emulador para o ADBKeyBoard. Ao voltar para COLAR ou
fechar o painel, devolve o teclado anterior.

### Configurações no `textos.json`

`serial` (vazio = escolhe o emulador sozinho), `acoplar` / `lado` (`direita` ou `esquerda`), `adb` (caminho, vazio = procura no PATH e no Android SDK), `emulador` (caminho do `emulator.exe`, vazio = procura no Android SDK), `avd` (aparelho que o botão Ligar emulador abre), `app_ao_ligar` (pacote do app aberto ao ligar; padrão `com.ss.android.tt.creator`, o TikTok Studio, e se ele não estiver instalado abre o TikTok), `senhas_listas` (`{"nomes": [...], "datas": [...], "animais": [...]}`), `senhas` (senhas já geradas), `contas` (`[{"email", "senha", "onde", "quando"}]`), `emails_ocultos` (e-mails escondidos), `bios` (frases da bio; `null` = padrão), `fotos_usadas` (foto → quando foi mandada), `atalhos_acoes` (tecla de cada ação: `assistente`, `codigo`, `senha`, `email`, `bio`), `achar_campos` / `avancar_sozinho` (assistente acha o campo / toca em Continue),
`atraso_colar_ms` (padrão 400; aumente se colar o texto antigo), `gravacao_ativa` (`["pasta", "nome"]` ou `null`), `espera_passos_ms` (espera mínima entre
passos, padrão 1000), `painel_gravacoes` (`true`/`false`), `aba_direita` (`gravacoes`, `emails`, `senhas`, `contas`, `bio` ou `fotos`), `email_api` / `email_token` (conexão da aba E-mails), `atraso_toque_ms` (espera depois do último passo
antes do texto, padrão 500). Cada gravação: toques `{"x", "y", "espera_ms"}`, teclas `{"tecla": 4}` e o
ponto do texto `{"texto": true}`.

## Executável para o cliente

São dois executáveis. Os dois rodam sem Python instalado (só precisam do `adb`):

| Executável | O que abre |
|---|---|
| `dist/IniciarTudo.exe` | Tudo de uma vez: o painel de mensagens, o painel de gravações e e-mails, e liga o emulador do Android Studio (se ainda não estiver ligado). É o que o cliente usa no dia a dia. |
| `dist/PainelTextos.exe` | Só o painel, como da última vez. Não liga o emulador sozinho. |

Os dois usam o mesmo `textos.json` e a mesma pasta `gravacoes`, que ficam ao lado deles. Copie os dois `.exe`
para a mesma pasta. O `textos.json` é criado na primeira vez que o painel fechar. (`PainelTextos.exe --tudo`
faz o mesmo que o `IniciarTudo.exe`.)
O Windows SmartScreen pode avisar na primeira execução (executável sem assinatura): "Mais informações" →
"Executar assim mesmo".

Para gerar de novo, use o Python oficial (o do MSYS2 não serve para o PyInstaller):

```powershell
py -3.14 -m venv .venv-build
.venv-build\Scripts\python -m pip install pyinstaller pillow
.venv-build\Scripts\python -m PyInstaller --onefile --windowed --name PainelTextos painel_textos.py
.venv-build\Scripts\python -m PyInstaller --onefile --windowed --name IniciarTudo iniciar_tudo.py
```

## Linux com Waydroid (desde 06/12/2026)

O mesmo `painel_textos.py` roda no Linux. Quando o comando `waydroid` existe, o Waydroid faz o papel do emulador.
Pacote: `python gerar_entrega.py --linux` → `entrega\PainelAcessivel-Linux.zip`. Leva o `.py`, não um executável.
No Linux, quem instala roda `bash "1 - Instalar.sh"` uma vez. O instalador (`instalador/instalar_linux.sh`) faz:
pacotes (apt, dnf ou pacman), `waydroid init -s GAPPS`, tradução ARM pelo
[waydroid_script](https://github.com/casualsnek/waydroid_script) (libhoudini em Intel, libndk em AMD), janela em pé
(432×960), `persist.waydroid.fake_touch=*` (o clique vira toque), grupo `input`, cópia para `~/PainelAcessivel` e
ícone no menu e na área de trabalho. Pode rodar de novo, porque não apaga os dados do cliente.

O que muda no painel:

- **Sessão X11 (Linux Mint Cinnamon):** o Waydroid só desenha em Wayland. Por isso o painel abre um Weston
  numa janela do X11, de 432×960 (em pé) e com o socket `wayland-painel`, e roda o Waydroid dentro dele. Se o
  Weston for fechado, o botão Ligar emulador volta: o painel desliga a sessão que ficou presa e abre tudo de
  novo. Numa sessão Wayland, o Waydroid abre direto.
- **Ligar emulador** abre o Waydroid (`waydroid show-full-ui`). Quando o Android liga, a tela fica em 1080×2400 e
  420 dpi, travada em pé (`wm size`, para as gravações do Windows servirem; `"tela_fixa": false` desliga). Depois o
  painel faz o mesmo de sempre: deixa o Android leve e abre o app escolhido.
- **adb automático:** a cada 3 s o painel lê o `waydroid status` e faz `adb connect <IP>:5555` quando precisa.
  Isso inclui quando o adb reinicia.
- **Teclas globais:** lidas direto do teclado em `/dev/input`, então funcionam no Wayland com o Waydroid em foco.
  Precisa do grupo `input`: depois de instalar, é preciso sair da conta e entrar de novo. A tecla não é "tirada" do
  jogo (o Android ignora F1–F12). Sem permissão, as teclas só funcionam com o painel em foco, e o painel avisa.
  Atalhos criados no Windows (`vk`) são convertidos.
- **Gravar:** o `getevent` não vê o mouse do Waydroid. Então, quando não há tela de toque, o painel lê os toques
  que o Android recebeu (`dumpsys input`, RecentQueue) 3 vezes por segundo.
- **Colar:** além do Tk, o texto vai para o `wl-copy`. O Waydroid sincroniza a área de transferência pelo `pyclip`,
  que o instalador instala.
- **Acoplar no X11 (Linux Mint):** o painel gruda na lateral da janela do Waydroid (o Weston) do mesmo jeito que
  no Windows. Usa `AcopladorX11` (`waydroid_linux.py`), que lê `libX11` por `ctypes`: `_NET_CLIENT_LIST`,
  `_NET_FRAME_EXTENTS` e `_NET_WORKAREA`. Ele também reconhece o emulador do Android Studio no Linux. A pílula
  Acoplado/Solto e o ⚙ → Acoplar funcionam igual. Numa sessão Wayland não há acoplar (o Wayland não deixa uma
  janela saber onde está a outra).
- **Não tem no Linux:** "Desinstalar e reinstalar o emulador" (no Waydroid: `sudo waydroid init -f`).

**Ainda não testado num Linux de verdade** (o desenvolvimento foi no Windows). Os pontos a conferir primeiro são a
gravação pelo `dumpsys input`, o tamanho da janela e a área de transferência.

## Emulador mais leve (automático desde 02/12/2026)

Agora o próprio painel faz isso: antes de ligar, ajusta o `config.ini` do aparelho (`CONFIG_LEVE` no
`painel_textos.py`: câmeras, microfone, GPS e sensores desligados, Quick Boot, 4 GB, 4 núcleos, SwiftShader) e,
na primeira vez que cada aparelho liga, desliga animações e Bluetooth e desativa os apps da lista `APPS_PESADOS`
(inclusive a Play Store, desde 04/12/2026). A
resolução não muda (as gravações dependem dela). Para desligar: `"emulador_leve": false` no `textos.json`.

Desde 07/12/2026 (`VERSAO_LEVE` 5): Fotos, Telefone, Contatos, Health Connect, sugestões das Configurações,
Switch Access, papel de parede e Markup também saem (abriam sozinhos e deixavam a memória do Android quase cheia:
143 MB livres de 4 GB; depois, uns 900 MB); dados móveis junto com o Wi-Fi e sugestões de redes desligados. O
emulador liga com `-no-metrics` e `-vsync-rate 30` (`vsync_emulador`; 0 = os 60 padrão): a tela é desenhada pela
CPU (SwiftShader), então 30 quadros pesam bem menos. O Chrome fica (plano B da verificação do TikTok).

### Histórico (01/12/2026)

Aparelho `Medium_Phone_API_36.1`, arquivo `%USERPROFILE%\.android\avd\Medium_Phone.avd\config.ini`. O
original está ao lado, em `config.ini.antes-leve`.

| Antes | Agora | Por quê |
|---|---|---|
| `hw.gpu.mode=software` | `host` | a Radeon RX 580 desenha a tela, não o processador |
| 1080×2400, 420 dpi | 720×1600, 320 dpi | menos pixels para desenhar |
| `hw.cpu.ncore=10` | `4` | o emulador só usava 6; 4 basta e sobra processador para o PC |
| câmera traseira `virtualscene`, frontal `emulated` | `none` | a cena 3D da câmera pesa |
| microfone, GPS, giroscópio e sensores de luz, magnético, pressão e proximidade | desligados | ninguém usa |
| moldura do aparelho | sem moldura | — |

A memória do Android continua em 2 GB. Dentro do Android, as animações estão desligadas, e 12 apps do Google
foram **desativados** (não apagados). A lista está em `dist\apps_desativados.txt`. Para reativar um:
`adb shell pm enable com.google.android.youtube`.

Medido depois: o emulador usa 2,7 GB de memória (antes eram 4,1 GB). Usa 6% do processador sem o TikTok e
cerca de 21% com o TikTok tocando vídeos. O vídeo é decodificado pelo processador do emulador, e esse é o
custo do próprio TikTok.

Para desfazer tudo: desligue o emulador e copie `config.ini.antes-leve` por cima de `config.ini`. Depois ligue
uma vez com `emulator -avd Medium_Phone_API_36.1 -no-snapshot-load`.

## Limitações conhecidas

- Depende da área de transferência compartilhada entre PC e emulador. É o padrão no emulador do Android
  Studio, mas em BlueStacks, LDPlayer e Genymotion pode variar.
- Se o jogo bloquear a colagem em alguma caixa, usar digitação direta via ADBKeyBoard (ver abaixo).
- Testado no emulador do Android Studio (Android 16) em 24/11/2026: modo COLAR com acentos e emoji, ENTER, `{saudacao}` e
  atalho F1 global com o emulador em foco. O modo DIGITAR ainda não foi testado com o ADBKeyBoard instalado.
- F12 não é usado: o Windows reserva essa tecla.
- As teclas de atalho globais ficam presas ao painel em todos os programas enquanto ele está aberto.

## Próximos passos sugeridos

1. **Testar** com o emulador que o cliente usa e confirmar que a colagem funciona.
2. **Alternativas de acionamento:** pedal USB, controle de voz ou botão físico programável.

## Decisões de design

- **Tkinter:** zero dependências além do Python, funciona em Windows, Linux e macOS.
- **Clipboard + PASTE em vez de `adb input text`:** o `input text` não lida bem com espaços, acentos e emojis.
- **Janela `-topmost`:** fica sempre visível por cima do emulador, sem precisar alternar janelas.
- **Textos em JSON:** simples de editar à mão, e o cliente não precisa mexer no código.

## Prompt sugerido para continuar no VS Code (Claude Code)

> Leia o README.md e o painel_textos.py. Quero evoluir o painel de textos para um cliente com uma mão só.
> Implemente: (1) opção por texto para enviar ENTER após colar, (2) atalhos de uma tecla por texto,
> (3) tamanho de fonte configurável e tema de alto contraste, (4) fallback de digitação via ADBKeyBoard.
> Mantenha sem dependências externas além do Python e do adb.

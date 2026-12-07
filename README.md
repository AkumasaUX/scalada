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
| `waydroid_linux.py` | Só no Linux: Waydroid (ligar, conectar o adb) e teclas globais por `/dev/input`. |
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
- **Painel de gravações** (do outro lado do emulador): guarda vários caminhos de toques, organizados em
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
  - **Botões do painel principal também entram na gravação**: Trocar proxy (próximo, aleatório, baixar, buscar
    novos), Remover proxy, ♻ Limpar dados e cache / Desinstalar e reinstalar (TikTok, Studio ou os dois), as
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
- **Aba E-mails** (no painel da direita, ao lado de Gravações): conecta ao painel **Caixa de Recebimento**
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
- **Aba Senhas** (no painel da direita, ao lado de E-mails): **Gerar nova** junta um nome, uma data e um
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
- **Proxy:** testado com HTTPS antes de usar (muitos proxies grátis só passam HTTP e deixam o TikTok sem
  internet). A cada minuto o painel confere o proxy do emulador; se morreu, tira e volta à internet do PC.
- **Aba E-mails, esconder:** cada conta de e-mail tem "esconder". As escondidas saem da lista e da ficha de
  conta; "N contas escondidas · ver" no fim da lista mostra de novo, e ⋯ → Mostrar contas escondidas traz
  todas de volta.
- **Aba Bio:** 80 frases curtas para a bio (gerais, jogos, bichos, humor, motivação, música e comida) (o TikTok aceita até 80 letras). Clicar numa frase cola no
  emulador; **Sortear e colar** escolhe uma diferente da última. **+ Nova** e botão direito (editar, apagar).
  ⋯ → Voltar às frases padrão.
- **Aba Fotos:** banco de fotos de perfil na pasta `fotos`, ao lado do painel. **Gerar 10 fotos novas** desenha
  fotos originais: pôr do sol, noite estrelada, mar, montanhas, abstrato, gatinho, patinha, flor, geométrico e
  luzes. Cada uma sai diferente, e nenhuma é foto de pessoa nem foi baixada da internet. **+ Do PC** copia
  imagens do computador. Clicar numa foto manda ela para a galeria do emulador (`Pictures/Perfil`) como a
  mais nova; no app, é só trocar a foto e escolher a primeira da galeria. A foto ganha a marca "usada" com a
  data. Miniaturas de JPG e WEBP precisam do Pillow (já vem nos `.exe`); sem ele só PNG e GIF aparecem.
- **Colar** (rodapé) cola o que estiver copiado no PC. No modo DIGITAR, digita esse texto pelo ADBKeyBoard.
- **+ Nova:** cria uma mensagem. `Ctrl+Enter` salva, `Esc` cancela.
- **Acoplado / Solto** (Windows): acoplado, o painel de mensagens gruda na lateral do emulador com a mesma
  altura e acompanha quando a janela se move; o de gravações fica do outro lado. Se um lado não tiver
  espaço, o de gravações fica colado do lado de fora do de mensagens. Reconhece o emulador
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

# Aba E-mails do Painel de textos

A aba **E-mails** fica no painel da direita, ao lado de **Gravações**. Ela se conecta à mesma API e usa o
mesmo token do painel **Caixa de Recebimento** (https://esacaladaemail.netlify.app/).

## Conectar (só na primeira vez)

1. No painel da direita, clique em **E-mails**.
2. O endereço da API já vem preenchido: `https://mail.scalefleet.com.br/painel-api`.
3. Cole o seu **token** (o mesmo do site) e clique em **Conectar**.

## O que a aba mostra

- Atualiza a cada 10 segundos, como o site.
- Mostra quantas contas estão online, o total de mensagens, as não lidas e as **chegadas recentes**.
- Cada conta tem um cartão que diz se ela está recebendo, aguardando ou offline. Quando há um erro, ele
  aparece no cartão.
- Quando chega um e-mail novo, aparece um aviso nos dois painéis, por exemplo
  "Novo e-mail para Bruno: Código 777000".

## Colar no jogo

- **Colar e-mail** cola o endereço da conta na caixa de texto do emulador, por exemplo para um cadastro no
  jogo.
- **Colar 777000** (o botão mostra o código) aparece quando o assunto do último e-mail tem um código de
  verificação, por exemplo "Código 777000". Ele cola só os números, que é o que o jogo pede.
- **Colar assunto** cola o assunto inteiro do último e-mail da conta.
- Clicar em qualquer e-mail da lista cola o código dele. Se o assunto não tiver código, cola o assunto.
- O painel só recebe o assunto, não o corpo do e-mail.
- O texto é enviado do mesmo jeito que as mensagens: primeiro roda a gravação em uso (●), depois cola.
  Para colar sem rodar a gravação, clique na gravação ativa para desligá-la.

## Esconder contas

- Cada conta tem **esconder** no canto. Ela sai da lista e do ▾ da aba Contas.
- No fim da lista, "N contas escondidas · ver" mostra as escondidas. Nelas, **mostrar** traz a conta de volta.

## Menu ⋯

- **Atualizar agora**
- **Trocar servidor ou token**
- **Desconectar**: apaga o token deste PC.
- **Mostrar contas escondidas**: traz todas de volta.

## Cuidado

O token fica salvo em `textos.json`, ao lado do painel. **Não mande esse arquivo para ninguém.**

## O que foi testado

- **Servidor falso:** o teste usou um servidor falso que imita a API, com os mesmos endereços, o mesmo
  formato de resposta e a exigência de token. Não foi testado com o servidor real.
- **Token:** o token errado foi recusado e o certo conectou.
- **Lista e avisos:** a lista de contas apareceu e o aviso de e-mail novo funcionou.
- **Servidor fora do ar:** com o servidor desligado, a aba mostra "servidor fora do ar".
- **Colar:** os botões colam o texto certo e rodam a gravação antes.

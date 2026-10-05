# anotações do projeto

O README é pra explicar como usa. Aqui é mais pro meu uso mesmo, tem coisa que
só faz sentido pra mim.

As datas são quando eu mexi no arquivo, não confia muito não.

---

## começo, 5 de setembro mais ou menos

Comecei pelo protocolo. O GT7 manda telemetria por UDP na 33740 mas só se você
mandar um "heartbeat" na 33739 antes. E o pacote vem cifrado com Salsa20.

Coisas que eu levei um tempo pra entender:

- o caractere que você manda no heartbeat é o que define o formato que volta.
  manda "A" vem pacote A, manda "C" vem pacote C. não é negociação, é pedido.
- tem que remandar o heartbeat antes de 1000 pacotes senão o console para de
  mandar. eu mando a cada 100 ou a cada 2s, o que vier primeiro.
- **pacote ~ e C não existem em replay.** só A e B. perdi um tempão achando
  que era bug meu, era só que eu tava testando em replay.

Escrevi o Salsa20 em Python puro pra não depender de lib. É lento mas dá conta
tranquilo de 60Hz.

Na hora de rodar no Windows o socket UDP começou a cair sozinho com
WinError 10054. Pesquisei e é uma coisa do Windows: quando o outro lado
responde ICMP "porta inalcançável" ele mata o socket UDP inteiro, o que não faz
muito sentido mas é assim. Resolve com `SIO_UDP_CONNRESET` desligado. Deixei
comentado no código pra não esquecer.

Sessão é 1 arquivo SQLite. Fiz migração com ALTER TABLE pra não quebrar os
arquivos antigos quando eu adiciono coluna (já quebrei uma vez, aí aprendi).

Gráficos no Canvas do tkinter na mão mesmo, sem matplotlib. Dá mais trabalho
mas fica tudo dentro do programa e abre rápido.

## 7-8/09

tracks.py, reconhecimento de pista. Comparação por comprimento, número de
curvas, reta maior e desnível.

Fiz tkcharts.py. Relatório HTML com SVG inline (report.py) — assim o html é um
arquivo só, dá pra mandar pra alguém sem anexar nada junto.

## 9/09 — a parte da IA, que foi a mais chata

A ideia era o programa comentar a comparação de duas voltas. Dois caminhos:

1. `claude -p` no modo headless, que usa o login que eu já tenho. Não cobra
   avulso, consome a cota da assinatura.
2. SDK `anthropic` com API key, que cobra por token.

Antes de chegar nisso eu queria automatizar o app desktop mesmo, abrir uma
conversa e colar o prompt. Não dá: os termos de uso proíbem acesso automatizado
ao app. O headless do CLI faz a mesma coisa e é o caminho suportado, então
fechei por aí.

Aí começou a sequência de problemas. Três, um atrás do outro:

*Primeiro: cada chamada gastava uns 35 MIL tokens só de overhead. O CLI tava
carregando ferramentas, MCP, o CLAUDE.md, skills, hooks, tudo. Passei
`--tools "" --strict-mcp-config --setting-sources ""` e caiu pra 218 tokens.
Diferença absurda.

*Segundo:** tava demorando 197 segundos. Fui ver e o modelo gastava 10 mil
tokens "pensando" antes de responder, pra um comentário de telemetria que não
precisa disso. `MAX_THINKING_TOKENS=0` e foi pra 23s. No modo profundo eu deixo
31999, aí sim faz sentido pensar.

*Terceiro e o pior:* o processo travava e nunca voltava. Testei com prompt
pequeno (4KB) e funcionou em 4s. Testei com o prompt real (10.6KB) e ficou
pendurado pra sempre. é deadlock de pipe. O wrapper
.CMD do Windows tem um buffer de uns 4KB e depois disso trava esperando alguém
ler enquanto eu espero ele terminar.

Tentei passar o prompt como argumento em vez de stdin. Aí deu
"Linha de comando muito longa" — o cmd.exe tem teto de 8191 caracteres.

No fim resolvi com **arquivo** pros três: stdin, stdout e stderr. Popen, wait
com timeout, kill se estourar. Feio mas é robusto.

Timeout: 420s no rápido, 900s no profundo. Detalhe importante que eu descobri
testando: **quando a cota da assinatura acaba o CLI não dá erro**, ele
simplesmente fica esperando a janela renovar. Daqui de fora isso é idêntico a
"tá lento". Por isso a mensagem de timeout fala das duas possibilidades.

e `CREATE_NO_WINDOW` no Windows senão pisca um console preto por cima da
janela toda vez.

## ainda 9/09 — simulador com pista de verdade

Ligar o PS5 toda vez pra testar uma mudança é inviável. Então fiz o simulador
virar um substituto sério: 16 parâmetros de linha de comando e traçado real.

Três jeitos de pegar o traçado: de uma sessão que eu gravei, do catálogo de 122
circuitos, ou sintético.

O do catálogo deu trabalho. Primeira versão gerava Suzuka com **41 curvas** e
reta máxima de **85 metros**. Óbvio olhando depois: eu tava fazendo o raio
ondular ao longo da volta, e raio que ondula nunca vira reta, só vira curva
suave. Refiz gerando por perfil de curvatura (trechos retos com curvatura zero
mesmo) e corrigindo o fechamento no final pra volta fechar.

Outra que me custou: o campo `sway` do simulador tava com sinal trocado. No
jogo real dava -0.94 e no meu +0.93. Neguei e ficou certo. **Só que aí eu
apliquei a mesma correção de novo no `angular_velocity_y`** sem pensar, e o
valor foi pra +31 °/s, completamente errado. Voltei atrás. Lição: conferir
contra o valor real ANTES de "corrigir" o segundo campo.

Coloquei variabilidade sorteada (consistência, erro do piloto, degradação,
saída de pista, tempo de box) pra duas rodadas nunca saírem iguais.

## 10/09 — análises novas

Quatro coisas que os softwares sérios de telemetria têm e eu não tinha:

**Diagrama G-G** (círculo de atrito). Eixos iguais obrigatoriamente, senão a
forma mente. Anéis de 0.5G e os pontos coloridos por velocidade.

**Balanço direcional** (sub/sobre-esterço), usando `a_lat = V * ψ̇`. Primeira
versão o gráfico ficou ilegível, tudo afogado em picos de ±28 °/s. Botei média
móvel de 15 amostras (0.25s). Não é "suavizar pra ficar bonito" não: essa
relação é de regime permanente, transiente ali não significa nada mesmo.

**Histograma de RPM.** 6 das 12 faixas saíam vazias porque eu começava o eixo
no zero e o motor nunca chega perto disso. Agora começa no mínimo observado.

**Micro-setores.** o peor. A soma dos micro-setores dava **-5.783s** e
a diferença real entre as voltas era **-0.272s**. Ou seja, completamente
errado. O problema era que cada volta calculava as próprias fronteiras, então
eu tava comparando pedaços diferentes. Fronteira fracionária compartilhada
entre as duas voltas e o erro caiu pra **0.005s**.

Também achei uma volta com `tempo_ms = -1` aparecendo no relatório, e outra em
que faltavam 6.1 segundos e 238 metros de dados. Fiz detecção de volta
incompleta por cobertura (`cobertura_ms`, `buraco_ms`) e marco com flag.

**Performance:** o `reamostrar` tava chamando `len()` 1,87 MILHÃO de vezes.
Dentro de loop aninhado. Içei os comprimentos pra fora e fiz um plano de
interpolação compartilhado em vez de refazer pra cada canal.

## 12/09 — stints e pneu

Tinha um campo de "pneu" único na aba Sessão. Isso tá errado conceitualmente:
uma sessão tem vários stints com pneus diferentes. Tirei e agora o rótulo é por
stint.

`segmentar_stints` acha as fronteiras por 3 sinais: temperatura caindo 12°C ou
mais, número da volta diminuindo, e box detectado.

Dois detalhes que me pegaram:

- tem que usar **todas** as voltas pra achar a fronteira, mas só as completas
  pra medir. se eu filtrar antes, uma volta parcial no meio desloca tudo.
- os rótulos têm que ser aplicados **por posição**, não por número da volta,
  porque o número reinicia. errei isso primeiro e o rótulo ia pro stint errado.

Fiz também a identificação automática de composto. O programa aprende a
referência de força G de cada pneu a partir da primeira vez que eu confirmo
carro+pista.

**Bug que eu mesmo relatei testando:** depois que o monitor travava no pacote B,
mudar o seletor não fazia nada. Fui ver e o `detected_type` sobrescrevia a
escolha manual toda vez. Agora forçar um tipo desliga o rodízio automático
inteiro, inclusive o detected_type.

## 12/09 — estratégia de corrida

Esse é o módulo maior. Pegar os tempos de treino e dizer qual a melhor
estratégia de prova. Tráfego e ultrapassagem eu deixei de fora de propósito,
não dá pra modelar e não é do carro.

O problema difícil aqui não é matemática, é de coleta. Dentro de um stint, a
idade do pneu e o combustível no tanque andam juntos: o pneu envelhece e o
tanque esvazia na mesma proporção. Medi a correlação e deu **-0,99999**. Isso
quer dizer que é literalmente a mesma variável e qualquer regressão que tente
separar as duas tá dividindo ruído.

Não tem jeito esperto de resolver isso no código. A solução é de protocolo: o
mesmo composto tem que rodar em **dois stints com cargas de combustível bem
diferentes**. Aí sim dá pra separar.

Então botei o ajuste pra **recusar** separar quando |r| >= 0.97 ou n < 5, e
dizer isso, em vez de devolver um número inventado. E fiz o `diagnostico_treino`
que confere a cobertura antes de eu sair da pista, junto com o `plano_de_treino`
que diz o que rodar.

Escolha da curva (constante / linear / quadrática / joelho) por **AICc**. Não
por R², que sempre premia o modelo mais complexo e eu ia acabar escolhendo
parábola pra tudo.

### os bugs daqui, que foram muitos

- **enumeração truncada.** eu tinha um teto global de 4000 combinações. só que
  a ordem da enumeração fazia as 4000 primeiras serem todas Soft, então a
  resposta era sempre "tudo Soft". mudei pra teto **por combinação**.
- **prob_melhor dava 0% ou 100%** em vez de ~49%. eu tava comparando os dois
  arrays já ordenados, o que compara o melhor caso de um com o melhor caso do
  outro. tem que comparar pareado, na ordem que saiu do sorteio.
- **o Monte Carlo tratava a curva ajustada como se fosse exata.** aí a
  incerteza total saía pequena demais e duas estratégias que na prática são
  indistinguíveis apareciam separadas. agora sorteio os coeficientes junto
  (Cholesky), e **uma vez por corrida**, não por volta. se fosse por volta o
  erro se cancelaria na soma, que é justamente o contrário do que eu quero.
- **sigma com n-1.** resíduo de regressão é n-2, esqueci que perdi 2 graus de
  liberdade.
- **combustível lendo 0.** `len(f) > 2` num teste com 2 amostras. tinha que ser
  `>= 2`. bobagem mas levei um tempo achando.
- **extrapolação da parábola.** previa volta de **18 segundos** na volta 25,
  porque parábola pra baixo despenca. agora `_termos_extrapolados` estende
  linear depois do que foi treinado.
- **tangente descendente** dando 102.8s previsto contra 115.4s real. botei piso
  no valor de borda, pneu não melhora com idade.
- **parábola ganhando o AICc com 10 pontos ruidosos.** botei guarda de 3 pontos
  por parâmetro.

### os números que eu medi e não quero medir de novo

incerteza da degradação por quantas voltas de treino:

```
3 voltas  -> +-0.44 s/volta
5 voltas  -> +-0.19
8 voltas  -> +-0.09
12 voltas -> +-0.06
20 voltas -> +-0.02
```

Traduzindo: **com 5 voltas de treino o programa me dá a estratégia errada. com
15 ele acerta.** isso é o mais útil que saiu do módulo todo, mais até que o
código.

consumo medido: 3.717 L/volta, sigma 0.076.

## 13/09 — logs (finalmente)

Percebi algo: o programa não tem NENHUM log. `import logging`
zero vezes. A interface gráfica não tem um único print. E de 68 blocos
`except`, 16 terminavam em `pass`.

O pior de todos era o `_tick` do monitor: ele pega qualquer erro do `_update()`
e escreve numa label. Só que a label é reescrita 20 vezes por segundo, então o
erro pisca e some. Se der bug numa sessão real eu não fico sabendo de nada.

Fiz o `gt7/log.py`. Preocupações:

**não pode pesar no loop de 60Hz.** nada é chamado por pacote. o que vem do
caminho quente passa por uma função `limitar()`. medi: 0.5 microsegundo por
chamada, e o orçamento por volta do loop é 16667 microsegundos. tranquilo.

**não pode encher o disco.** um pacote que não decodifica não decodifica 60x por
segundo. o `limitar()` grava 1x a cada 30s e conta o resto na mensagem. rotação
em 1MB x 6 arquivos, teto de uns 6MB e não passa disso (testei com o tamanho
reduzido pra não escrever 5MB à toa).

**exceção não capturada tem que sobrar em algum lugar.** isso são TRÊS coisas
diferentes que eu achava que fossem uma:
- `sys.excepthook` pega a thread principal
- `threading.excepthook` pega as outras threads (o excepthook normal NÃO vê o
  que estoura dentro de thread, e as minhas partes mais difíceis de reproduzir
  são justamente na thread de rede)
- `report_callback_exception` pega os callbacks do Tk, que por padrão só
  imprime no stderr — e num programa aberto pelo Explorer não tem stderr pra
  ninguém ver

Testei os três separado.

### o que eu achei enquanto testava o log

Os testes do próprio log acharam bug, o que é meio irônico mas ok:

O `definir_tipo()` zerava `packets_decoded` e `decode_errors` mas esquecia
`packets_received` e `packets_lost`. Aí o resumo saía "480 recebidos, 180
decodificados, 0 erros" e a taxa de perda comparava janelas diferentes. Só
apareceu porque eu botei o resumo no log.

E o contador de repetição só saía junto da PRÓXIMA gravação. Se não vier
próxima, nunca sai. Então 3 erros e 3000 ficavam idênticos no arquivo. Agora
descarrego o pendente antes de esquecer.

Achei também 4 lugares onde **dado meu sumia em silêncio** — sempre igual: a
tela confirma, o disco não recebe, ninguém fica sabendo:

- rótulo de pneu e inclusão de volta (`atualizar_voltas`)
- metadados da sessão (pista, notas)
- a referência de G aprendida por carro-pista. essa é a pior, porque sem ela a
  identificação automática de composto nunca aprendia nada e eu não ia
  desconfiar nunca
- a assinatura de pista que eu confirmo

Os `except: pass` que sobraram eu deixei de propósito (fechar socket no fim,
tema do tkinter que não existe, guarda de import).

Detalhe bobo: `%(levelname)-5.5s` cortava WARNING em "WARNI", que ficou
horrível. Renomeei os níveis pra INFO / AVISO / ERRO / GRAVE, que cabem em 5 e
ainda combinam com o resto do projeto que tá em português.

Pra investigar: `set GT7_LOG=DEBUG` antes de rodar. E botei um botão "Log" na
barra de baixo, porque log que só existe no disco não serve pra nada se a
pessoa não sabe que ele existe.

---

## coisas do ambiente que já me ferraram

- **`pkill` não existe no Git Bash do Windows.** sai com código 127 e segue a
  vida como se tivesse funcionado. deixei simulador velho rodando sem saber e
  poluiu uma medição inteira. o certo é `taskkill //F //IM python.exe`.
- **PowerShell grava em ANSI por padrão** no Set-Content/Add-Content. tem que
  passar `-Encoding utf8` senão acento vira lixo.
- `\n` dentro de heredoc passando por bash -> python -> arquivo pode virar
  quebra de linha de verdade e quebrar a string no destino. já aconteceu.

## paleta

`#3987e5` `#d95926` `#199e70` `#c98500` — testada pra daltonismo, não mexer sem
testar de novo.

## pra fazer ainda

- [ ] rodar o treino de verdade com vários stints e cargas diferentes pra
      validar a estratégia com dado real (até agora só testei com sintético)
- [ ] volta fantasma sobreposta ao vivo
- [ ] exportar pro MoTeC i2
- [ ] acumular várias sessões da mesma pista pra melhorar os limites do asfalto


## Programação auxiliada por IA 
com os modelos GLM 5.3 utilizado com o OpenCode, 
Hermes Agent para configurar skills e pipelines e Claude Code para debugar e performar 
testes e sugerir ajustes. 
**Claude Code atuou bastante encontrando bugs e foi muito assertivo nas sugestões** 
**Hermes Agent com OpenCode e GLM 5.3, fizeram o código em si, porém vou usar rotas 
alternativas para próximo ciclo de desenvolvimento, além de ser lento e imprevisível na estruturação do código, 
possui limites de RPM (requisições por minuto) e TPM (Tokens por Minuto) que tornaram massante
o o aprimoramento do software. 
**O Claude code apesar de ser bem assertivo, é caro, extremamente limitado em relação a tokens e consumo,
e por redundância e estruturação prefiro usar modelos e agentes separados e diferentes para 
programação, debug e testes automatizados, além de compartimentalizar o projeto**

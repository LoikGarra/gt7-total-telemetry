# anotações do projeto

Começou como caderno meu, pra lembrar do que me custou caro. Agora serve
também pra quem pegar o projeto do zero (gente ou IA): a primeira parte
explica o básico, e o resto conta a história em ordem, com o porquê de cada
coisa que parece estranha no código.

As datas são quando eu mexi no arquivo, não confia muito não. A partir de
outubro elas batem com o git.

Este arquivo é o meu diário: **só edita quando eu pedir.**

---

## pra quem chegou agora

### o que é isso

O Gran Turismo 7 no PS5 transmite a telemetria do carro por UDP, 60 vezes por
segundo: velocidade, pedais, rotação, temperatura e piso de cada pneu,
posição na pista, combustível, uns 100 campos. Este programa recebe isso no
PC e:

- mostra tudo **ao vivo** numa janela (tkinter);
- grava cada bloco de pilotagem como uma **sessão**, um arquivo SQLite em
  `sessoes/`;
- depois analisa as sessões: relatório volta a volta, comparação de duas
  voltas, **mapa da pista** montado com todas as sessões dela, pneus por
  stint;
- e calcula a **estratégia de corrida**: quantas paradas, com quais pneus,
  quantas voltas em cada stint, e quanto a prova vai levar, com a faixa de
  incerteza. Prova por voltas ou por tempo.

Python puro + tkinter, no Windows. A única dependência real é o
`pycryptodome`, e ela é opcional: só acelera a decifragem.

### o que ler, e pra quê

| arquivo | pra quê |
|---|---|
| `ESTADO_DO_PROJETO.md` | **o retrato completo do programa hoje**: o que faz, como faz, cada módulo, cada aba, os testes, os defeitos conhecidos, as pendências. Se este devlog e ele discordarem, valem ele e o código |
| `CLAUDE.md` | as regras curtas que valem sempre (lido sozinho pelo Claude Code em toda sessão) |
| `README.md` | o manual de uso: como ligar, o protocolo, o que cada botão faz |
| `CHANGELOG.md` | por que cada decisão, versão por versão, com os números medidos. **Ler a parte do módulo antes de mexer nele** |
| `devlog.md` | este: a história contada em ordem, em linguagem de gente |

### onde fica cada coisa no código

- `gt7_monitor.py`: a janela, com 8 abas (Painel, Sessão, Relatório, Voltas,
  Comparar, Estratégia, Todos os campos, Bruto). `gt7_monitor.pyw` abre a
  mesma janela sem o console preto.
- `gt7/protocol.py`, `gt7/client.py`, `gt7/salsa20.py`: receber e decifrar os
  pacotes.
- `gt7/session.py`: gravar, abrir e exportar sessões; marcações das voltas.
- `gt7/analysis.py`: as contas da telemetria (setores, curvas, pneus, stints,
  box, G-G...).
- `gt7/tracks.py`, `gt7/limites.py`, `gt7/mapa.py`: que pista é, onde ficam
  as bordas, o mapa acumulado. As pistas que eu adicionei (fora da lista)
  ficam em `dados/pistas_usuario.json`.
- `gt7/estrategia.py`: a estratégia de corrida.
- `gt7/ui_report.py`, `gt7/tkcharts.py`, `gt7/tema.py`: as telas de análise,
  os gráficos desenhados à mão e o visual.
- `gt7/report.py`: o relatório em HTML (um arquivo só).
- `gt7/ai.py`: comentário da IA na aba Comparar. **Parado.**
- `gt7_simulator.py` + `gt7/trackgen.py`: o simulador que faz o papel do PS5.
- `tests/`: os testes automáticos (272).

### como rodar

No dia a dia eu abro pelo atalho "Telemetria GT7" da Área de Trabalho,
digito o IP do PS5 e clico em Conectar.

Testes (rodar também com `py -3.13`, que tem o Tk 8.6):

```
python -m unittest discover -s tests -v
```

Sem ligar o PS5, o simulador faz o papel dele (dois terminais):

```
python gt7_simulator.py --pista "Suzuka"
python gt7_monitor.py --ip 127.0.0.1 --connect
```

### palavras que aparecem o tempo todo

- **sessão**: um bloco de pilotagem, de quando abre até quando encerra. Vira
  um arquivo `.db` em `sessoes/`.
- **volta parcial**: pedaço que não é volta inteira (menos de 97% da
  distância típica), tipo a saída do box. Fica fora das contas.
- **volta incompleta**: faltam amostras, ou o jogo deu tempo -1.
- **largada**: a volta 1 de corrida. O tempo oficial dela conta desde a
  largada, então fica fora das médias.
- **box / entrada**: a volta da parada e a volta que entra no box.
- **marcação**: etiqueta numa volta (box, batida, saída, erro de freio,
  tráfego, referência, outro). Umas tiram a volta do relatório
  (`FLAGS_TIRAM`); essas mais tráfego e "outro" tiram também do modelo do
  pneu (`FLAGS_FORA_DO_MODELO`).
- **stint**: o trecho entre duas paradas, com o mesmo jogo de pneus. **O
  composto não vem na telemetria**: eu rotulo cada stint em "Pneus /
  stints...". Sem rótulo, a estratégia não tem modelo.
- **piso por pneu**: 4 letras, na ordem FL FR RL RR: T asfalto, C zebra, G
  grama. Duas rodas ou mais fora = "pneus fora" (as bolinhas vermelhas do
  mapa).
- **mapa acumulado**: o desenho da pista (linha, asfalto, bordas) montado com
  todas as sessões daquela pista, em `dados/mapas/`.
- **Mapear limites**: modo de captura (Sessão → Capturar) pra andar devagar
  com as rodas na borda e medir onde a pista acaba. As voltas ganham a
  marcação "mapeamento": ficam fora do relatório e da estratégia e servem só
  pro mapa.
- **pista nova**: pista que não está na lista (o jogo ganhou depois da base
  do programa). Eu dou o nome em "Nova pista...", uma volta minha vira o
  traçado, e daí em diante ela é reconhecida pela posição (ver 09/11).
- **modelo do pneu**: a curva "tempo de volta × idade do pneu (e
  combustível)" ajustada nas voltas de treino.
- **AICc**: o critério que escolhe a forma da curva (constante, linear,
  quadrática, joelho) sem premiar a mais complicada.
- **Monte Carlo**: rodar a prova milhares de vezes sorteando a oscilação das
  voltas, a curva do pneu, as paradas e os extras, pra ver a faixa de tempos
  e quantas vezes cada estratégia vence.
- **prova por tempo**: acaba na primeira passagem pela linha depois que o
  relógio zera.
- **tempo equivalente**: como se comparam estratégias na prova por tempo
  (ver 06/11).
- **dentro da amostra**: conferir o modelo com os mesmos dados de onde ele
  saiu. Confere a conta, não prova que ela prevê.
- **inventário da interface**: o teste que monta a janela de verdade e
  confere que nenhum botão, campo ou aba sumiu (ver 28/10).

### regras da casa

- **commit e push só quando eu pedir.** "Commit local" é só local; pro GitHub
  só quando eu disser. O repositório no GitHub é **privado**.
- tudo em português: nomes, comentários, mensagens, log, commits.
- cada entrega sobe a versão (`gt7/__init__.py`): correção 0.7.1 → 0.7.2;
  recurso novo 0.7.x → 0.8.0. Com entrada no `CHANGELOG.md` e etiqueta
  `vX.Y.Z` no git. Commit só de dados aprendidos não sobe versão.
- **`sessoes/` são dados reais.** Testar sempre sobre cópia em pasta
  temporária (abrir uma sessão pode migrar o banco).
- nunca quebrar `.db` antigo: coluna nova entra por `ALTER TABLE`.
- falha ao gravar dado meu vai pro log, nunca pra `except: pass`.
- sem dependência nova sem perguntar. Gráficos à mão, nada de matplotlib.
- a IA (`gt7/ai.py`) tá parada: não mexer nem trocar os modelos sem pedido.
- estratégia: **não voltar a pedir máximo de paradas.** Eu dou o mínimo
  obrigatório e os pneus obrigatórios; quantas paradas, quem decide é a
  conta.

### a linha do tempo numa tela só

| quando | versão | o que aconteceu |
|---|---|---|
| 05–08/09 | — | protocolo, Salsa20, gravação em SQLite, gráficos, relatório HTML |
| 09/09 | — | IA da aba Comparar (hoje parada) e simulador com pista de verdade |
| 10/09 | — | G-G, balanço, motor, micro-setores |
| 12/09 | — | stints, composto aprendido, estratégia de corrida |
| 13–21/09 | — | logs |
| 05/10 | 0.1.0–0.1.1 | computador novo, projeto restaurado do backup, começo do git |
| 25/10 | 0.1.2–0.5.0 | primeiro treino real em Road Atlanta; estratégia completa e testes automáticos; limites pelos pneus (o bug da letra G); pista pela posição |
| 26–27/10 | 0.5.1–0.6.0 | corrida real de 27 voltas (a estratégia bateu em 0,16%); mapa acumulado |
| 28/10 | 0.6.1–0.8.1 | replay gravando, CSV, abrir sem console, visual novo, troca de aba rápida |
| 03–04/11 | — | sessões em Suzuka, Yas Marina e Spa 24h |
| 05/11 | 0.9.0–0.10.0 | mapa que segue o cursor, zoom nos gráficos, arrastar o mapa |
| 06/11 | 0.11.0–0.12.1 | prova por tempo; a conta decide as paradas; documento do estado; o "Mapear limites" deixa de perder a sessão |
| 09/11 | 0.13.0 | pista nova com o nome que eu dou; a Sugo na lista; o campo Pista conferido ao encerrar |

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

> **correção (28/10):** isso tava errado, pelo menos na versão atual do jogo.
> Gravei um replay com o "Gravar CSV" ligado e vem o pacote **C** completo o
> tempo todo, só que com o bit 0 das flags ("carro na pista") desligado. O
> gravador recusava por causa desse bit; desde a 0.6.1 aceita. Ver 28/10.

Escrevi o Salsa20 em Python puro pra não depender de lib. É lento mas dá conta
tranquilo de 60Hz. (Hoje usa o `pycryptodome` se estiver instalado e cai no
Python puro se não estiver.)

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

> **depois:** isso errou feio no primeiro treino real (achou Willow Springs em
> vez de Road Atlanta, ver 25/10). Hoje o reconhecimento é primeiro pela
> **posição** do carro, contra 85 traçados prontos (0.5.0); a comparação por
> medidas virou reserva.

Fiz tkcharts.py. Relatório HTML com SVG inline (report.py) — assim o html é um
arquivo só, dá pra mandar pra alguém sem anexar nada junto.

## 9/09 — a parte da IA, que foi a mais chata

> **hoje:** a IA tá **parada**. O código fica como está; não mexer nem trocar
> os modelos sem eu pedir. O que tá abaixo continua valendo pra quando voltar.

A ideia era o programa comentar a comparação de duas voltas. Dois caminhos:

1. `claude -p` no modo headless, que usa o login que eu já tenho. Não cobra
   avulso, consome a cota da assinatura.
2. SDK `anthropic` com API key, que cobra por token.

Antes de chegar nisso eu queria automatizar o app desktop mesmo, abrir uma
conversa e colar o prompt. Não dá: os termos de uso proíbem acesso automatizado
ao app. O headless do CLI faz a mesma coisa e é o caminho suportado, então
fechei por aí.

Aí começou a sequência de problemas. Três, um atrás do outro:

**Primeiro:** cada chamada gastava uns 35 MIL tokens só de overhead. O CLI tava
carregando ferramentas, MCP, o CLAUDE.md, skills, hooks, tudo. Passei
`--tools "" --strict-mcp-config --setting-sources ""` e caiu pra 218 tokens.
Diferença absurda.

**Segundo:** tava demorando 197 segundos. Fui ver e o modelo gastava 10 mil
tokens "pensando" antes de responder, pra um comentário de telemetria que não
precisa disso. `MAX_THINKING_TOKENS=0` e foi pra 23s. No modo profundo eu deixo
31999, aí sim faz sentido pensar.

**Terceiro e o pior:** o processo travava e nunca voltava. Testei com prompt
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

> **pra quem usa o simulador:** os dados dele são inventados, servem pra
> exercitar a interface, não pra tirar conclusão de pilotagem. E ele imita o
> que eu acho que o jogo faz, não o jogo — isso escondeu um bug grave por um
> mês (ver 25/10, a letra da grama).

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

**Micro-setores.** o pior. A soma dos micro-setores dava **-5.783s** e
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

> **revisto em 25/10:** continua sem modelar tráfego, mas agora eu posso
> informar **tempos extras** (uma vez na prova, por volta ou por parada, com
> ±). É estimativa minha, declarada; o treino continua medindo só o carro.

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

> **na prática:** com um stint por pneu (o normal), os tempos valem como
> medidos, pneu e combustível juntos. Separar os dois é sugestão, não
> requisito.

Escolha da curva (constante / linear / quadrática / joelho) por **AICc**. Não
por R², que sempre premia o modelo mais complexo e eu ia acabar escolhendo
parábola pra tudo.

### os bugs daqui, que foram muitos

- **enumeração truncada.** eu tinha um teto global de 4000 combinações. só que
  a ordem da enumeração fazia as 4000 primeiras serem todas Soft, então a
  resposta era sempre "tudo Soft". mudei pra teto **por combinação**.
  (em 06/11 a busca foi refeita do zero e esse teto não existe mais, ver
  0.12.0.)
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

(no CHANGELOG essa entrada tá com 21/09.)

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
pessoa não sabe que ele existe. O arquivo fica em `logs/monitor.log`.

## 05/10 — computador novo, backup e o começo do git (0.1.0, 0.1.1)

Troquei de computador. O projeto veio do backup e foi aí que o git começou
(etiqueta `v0.1.0`): tudo que tá acima disso neste diário é dessa versão.

O computador novo tem Python 3.14 com Tk 9. O 3.13 com Tk 8.6 também ficou
instalado, e desde então os testes rodam nos dois.

O que quebrou na mudança: a **rolagem com touchpad**. O código dividia o
`delta` da roda por 120 e truncava; touchpad e roda de alta resolução mandam
deltas tipo 30, que davam zero passos e a tela não rolava. Agora o resto
acumula entre os eventos até fechar um passo. E o `anthropic` 1.x (só pra IA)
pede Python 3.10 no mínimo.

## 25/10 — o dia grande: primeiro treino de verdade em Road Atlanta (0.1.2 a 0.5.0)

Primeira sessão real no computador novo: Nissan GT-R Gr.4, Road Atlanta,
macio, 15 voltas. A conexão foi perfeita: **210.071 pacotes, nenhum perdido,
nenhum erro de decodificação** em uns 58 minutos. O resto do dia foi
corrigindo o que o dado real mostrou. Saíram seis versões nesse dia.

### a configuração perdia o IP (0.1.2)

`save_config` gravava o que recebia por cima do arquivo inteiro. Conectar
apagava a pista salva; trocar o tipo de pacote apagava o **IP do PS5**.
Apareceu porque um teste com o simulador (IP 127.0.0.1) levou o IP de verdade
junto. Agora mescla com o que já tá no arquivo.

### a estratégia virou ferramenta de verdade (0.2.0)

O que eu queria: gravar voltas com cada pneu, dizer como é a prova e receber
o tempo total de cada estratégia, com a faixa de incerteza. O motor de 12/09
fazia o miolo; faltava quase toda a entrada de dados:

- **tempo de cada parada** informado direto (tudo que a parada custa), com ±
  pra cima e pra baixo. Antes era perda 22 s + troca 8 s + litros ÷ 2,5, e o
  sorteio somava `abs(gauss)` — a parada só podia piorar, nunca melhorar;
- **tempos extras** que o treino não mede (largada, tráfego...), ver a nota em
  12/09;
- treino de **várias sessões** (macio num dia, médio noutro), vários pneus
  obrigatórios, vida máxima de cada pneu, "a partir da volta 10 cai 0,3 s por
  volta", curva forçada (ex.: médio constante porque o tanque esvaziando
  compensa o desgaste);
- a oscilação volta a volta ligada no Monte Carlo: a pergunta é quanto a prova
  leva, e ela oscila;
- vírgula decimal nos campos ("33,4"), e o erro diz qual campo tá errado.

Três bugs dessa parte:

1. **volta que eu tinha excluído do relatório entrava no ajuste do pneu.**
   Agora fica fora, mas a idade do pneu continua contando ela (o pneu gastou
   na volta descartada).
2. **uma volta lenta isolada contaminava tudo.** A volta 7 em 1:35 no meio de
   voltas de 1:26 fazia o desvio sair 2,68 s e escondia a queda real do pneu.
   `_voltas_atipicas` tira a volta mais de 2% acima das **duas** vizinhas.
   Desgaste não cai nessa regra (volta lenta de desgaste tem vizinha lenta), e
   a última volta do stint nunca sai, porque é onde o pneu despenca.
3. **`GREEN` não existia** no `ui_report.py`. Só seria avaliado no dia em que
   o treino ficasse completo, e aí estouraria na minha cara. Bug esperando a
   hora dele.

E nasceram os **testes automatizados** (`tests/`, `unittest`, 53 no começo).
O principal é o cenário das fotos desse dia, calculado à mão antes de o
programa saber fazer:

```
27 voltas
macio 13 + parada de 33,4 s + macio 14  = 39:39.9
médio sem parar                          = 39:50.3
```

Se alguém mexer no motor da estratégia, **esse teste tem que continuar
passando.**

### a pista foi reconhecida errado: Willow Springs em vez de Road Atlanta (0.2.1)

Três causas somadas:

- **curvas contadas por ápice**: curva de ápice duplo contava 2 ou 3 vezes,
  deu 18 a 26 curvas por volta contra 12 do catálogo. Agora ápices a menos de
  60 m são uma curva só;
- **as medidas vinham da volta errada**: curvas da volta mais longa (justo a
  do incidente) e comprimento pela média (puxada pra baixo pela volta de
  saída). Agora é a mediana das voltas inteiras;
- **a reta**: a telemetria parte a reta em cada dobra feita de pé embaixo,
  então a reta medida sai menor que a do catálogo. Agora ela vale como piso.

Depois disso: Road Atlanta 88%, a segunda colocada 70%.

**A volta de saída do box contava como volta completa.** Ela começa no fim do
pit lane, cobre 3525 de 4040 m e o jogo dá 1:19 — mais rápida que qualquer
volta de verdade (1:26). O corte de volta parcial tava em 72% da distância.
Medi em todas as sessões gravadas: toda volta entre 72% e 98,5% era saída de
box (cinco em Autopolis entravam nas médias desde setembro), e nenhuma volta
completa ficou abaixo de 98,5%. Corte agora em **97%**.

E os valores digitados na aba Estratégia passaram a ficar guardados **por
pista** no `gt7_config.json`.

### o bug grave: nenhuma saída de pista era detectada, nunca (0.3.0)

O código contava como fora o pneu com letra **D**, que é o que a documentação
da comunidade dizia. **O GT7 manda G pra grama.** Na sessão de Road Atlanta
tinha 4733 amostras com G e zero saídas detectadas.

Por que nenhum teste pegou isso em um mês? Porque **o simulador mandava D**:
ele imitava o que eu achava, não o jogo. Agora qualquer letra que não seja T
nem C conta como fora (`session.rodas_fora`), e `carregar` recalcula as
saídas a partir do piso gravado — as sessões antigas passaram a mostrar as
saídas sem mexer nos arquivos. O simulador agora manda G.

No mesmo pacote entrou o **`limites.py`**: onde um pneu troca de piso, a
posição daquele pneu é um ponto medido da borda da pista.

- asfalto ↔ zebra = linha da zebra;
- zebra ↔ grama = borda de fora da zebra;
- asfalto ↔ grama = borda sem zebra.

Qual pneu fica de que lado foi **conferido nos dados, não suposto**: a ordem é
FL FR RL RR, e nas curvas pra um lado eram os pneus 1 e 3 que pisavam na
zebra do ápice. Duas sessões de Autopolis, mesmo ponto da pista: diferença
mediana de 0,32 m.

E o modo de captura **"Mapear limites"**: voltas devagar rente às bordas, pra
medir a volta inteira. Essas voltas ficam fora das contas.

> **depois (06/11):** até a 0.12.1 isso não funcionava direito: as voltas
> devagar eram tomadas por box e a sessão inteira ficava fora do mapa. Ninguém
> viu porque o modo nunca tinha sido usado de verdade. Ver "ainda 06/11".

### limites da comunidade (0.4.0)

O projeto gt7-datalogger-track-data publica em domínio público (CC0) as
bordas de 27 traçados, levantadas do mesmo jeito. Antes de usar, comparei com
as minhas: mesmo sistema de coordenadas, 0,46 m de diferença mediana nas
linhas de zebra, lados esquerdo/direito concordando em 98%. Botão "Limites da
comunidade" na aba Sessão. Autopolis foi de 18-27% da volta com borda medida
pra 100%.

No mesmo dia, a volta de saída ainda passava numa sessão com muita ida ao box:
os pedaços curtos eram maioria e puxavam a mediana das distâncias pra baixo.
Agora a mediana sai só das voltas com pelo menos 72% da maior.

### pista reconhecida pela posição (0.5.0)

Aprendi com dois projetos abertos de telemetria de GT7 (zetetos/gt-telemetry
e gt7-datalogger, os dois MIT) e conferi nos meus dados antes de adotar.

O gt-telemetry publica **85 traçados** nas mesmas coordenadas do jogo, numa
grade de 16 m (ficaram em `dados/tracados_gt_telemetry.json`; regerar só com
`helper/atualizar_tracados.py`). O programa compara por onde o carro passou
com cada um:

- nota = média harmônica de **precisão** (amostras em cima do traçado) e
  **cobertura** (quanto do traçado foi percorrido). Só precisão não serve: um
  traçado curto que cabe dentro de um longo dá 100% de precisão;
- sentido pelo avanço líquido (o vaivém entre células se cancela);
- resultado: **85 de 85 certos**, 71 aceitos sozinhos e 14 pedem confirmação
  (variantes quase iguais, tipo Spa e Spa 24h, que diferem menos que a
  grade).

Achados no caminho:

- **11 das 122 pistas do catálogo nunca eram lidas.** O arquivo trazia
  "2977.0" no comprimento e `int("2977.0")` falhava em silêncio: Watkins Glen,
  as seis de Lake Louise, três de Catalunya.
- **a volta 1 de corrida** (largada) entrava na melhor volta e na média.
  Agora ganha a marcação "largada" e fica fora.
- **o tamanho do tanque vem no pacote.** A sessão guarda e a aba Estratégia
  preenche sozinha.
- **o campo 0x154**: um projeto diz que é torque, o outro carga do motor. Com
  o carro parado e o motor a 12964 rpm ele fica em zero. Os dois tão errados;
  continua sem nome.

> **depois (09/11):** pista que não está nesses 85 nem no catálogo agora
> pode ser adicionada por mim, e entra no mesmo reconhecimento pela posição.
> Ver 09/11.

## 26–27/10 — a corrida de verdade (0.5.1)

Corri em Road Atlanta: GT-R Gr.4, 27 voltas, uma parada. 30 voltas gravadas
(47,6 MB), 500.961 pacotes sem nenhum perdido, pista reconhecida pela posição
com 100%.

**A estratégia reproduziu a corrida.** Com o modelo ajustado nos dois stints,
a estratégia que eu corri (13 + 14 voltas), a largada e a parada medidas, deu
**39:52.7 contra 39:56.5 reais** (0,16% de diferença), e o tempo real caiu
dentro da faixa de 90% do Monte Carlo.

Mas atenção: o modelo saiu **dessa mesma corrida**. Isso confere a conta, não
prova que ela prevê. Validar de verdade é treino num dia e corrida noutro —
ainda pendente.

**A parada medida pela telemetria deu 33,4 s** (volta de entrada + volta da
parada − 2 × a volta mediana) — exatamente o número que eu já usava de
cabeça.

Bugs que a corrida mostrou:

- **"Incluir todas" desfazia as marcações**: a largada, a volta de entrada e a
  da parada voltavam pra média. Agora volta ao padrão: limpas dentro,
  marcadas com problema fora.
- **"Marcar: box" numa volta que já era box desmarcava.** Agora o menu diz
  "Desmarcar".
- **a volta que entra no box não era detectada** (termina a 83 km/h, as
  outras a ~196). Agora é, com o tipo "entrada", que não corta o stint.
- **a volta da parada virava "largada"**: o box de Road Atlanta fica logo
  depois da linha, então essa volta começa a 50 km/h. A regra da largada
  agora só olha a volta 1.
- **volta de box que eu reincluía à mão entrava no modelo do pneu.** Agora o
  modelo ignora volta com marcação de problema, e também tráfego e "outro",
  mesmo incluídas.
- **a aba Relatório levava 3,2–3,7 s** com 30 voltas: a detecção de box
  refazia tudo duas vezes por tela. Com cache: 1,8 s.

Correção do que eu achava: na corrida o contador de voltas fica em 0 no grid
e vira 1 **na linha** — a volta 1 não começa parada. Ela fica fora das contas
porque o tempo oficial dela conta desde a largada.

## 27/10 — mapa acumulado da pista (0.6.0)

A ideia: juntar as coordenadas de todas as sessões de uma pista, jogar fora o
que diverge, completar uma com o que as outras têm, pra o mapa ficar mais
preciso a cada sessão. Saiu o `gt7/mapa.py`, um arquivo por pista em
`dados/mapas/` (fora do git, porque sai das sessões).

Como funciona, simplificando:

- cada sessão vira um **resumo independente das outras**: a linha dela (a
  volta livre mais típica, um ponto a cada 2 m), a faixa onde os pneus
  confirmaram asfalto ou zebra, onde algum pneu saiu, e as bordas cruzadas.
  Como não depende de referência nenhuma, a referência pode mudar quando
  chega sessão melhor sem perder nada, e sessão apagada da pasta continua
  valendo;
- **voltas livres** (inteiras, sem box) entram inteiras. **Restritas** (com
  box, por exemplo) só entram onde o carro tava dentro da faixa das livres. Na
  corrida, a volta da parada passa 21 m ao lado da pista (o pit lane): esse
  pedaço fica de fora;
- a **referência** é a linha que mais concorda com as outras (medoide). Sessão
  de outra pista, de outra variante ou no sentido contrário é recusada, e a
  janela "Mapa da pista..." diz por quê;
- bordas filtradas por mediana e MAD em trechos de 10 m;
- a borda final, ponto a ponto, na ordem: medida; senão linha da zebra +
  largura da zebra; senão interpolada; senão a da comunidade; senão estimada
  logo além do pneu mais de fora.

Decisões que os dados forçaram (eu achava uma coisa, os dados mostraram
outra):

- ponto de borda do lado "errado" da referência parecia lixo. Mas 10% das
  bordas de Road Atlanta caíam ali, porque no ápice a volta de referência
  passa com as rodas na zebra. Aceito até 3 m;
- interpolar a borda até 60 m entre duas medidas cortava o asfalto num S (a
  linha de corrida atravessa a pista entre os ápices). Agora só interpola
  longe onde os pneus seguiram perto da borda;
- o levantamento da comunidade marca o **fim do asfalto**, 1,13 m antes da
  borda de fora da zebra, e brigava com as minhas medidas. Virou tipo
  `asfalto` e só entra onde eu não tenho medida própria.

**Regra pra quem mexer:** se mudar o que entra no resumo de uma sessão, sobe
`mapa.VERSAO`. O resumo é refeito ao abrir a sessão, e "Recalcular" na janela
"Mapa da pista..." refaz todas.

## 28/10 — replay, CSV, abrir sem console e o visual novo (0.6.1 a 0.8.1)

### replay passa a gravar (0.6.1)

Gravei um contra o relógio em Road Atlanta ao vivo e depois o replay dele
duas vezes, com o "Gravar CSV" ligado (66.692 pacotes). As sessões do replay
ficaram com 166 e 0 amostras.

O CSV mostrou por quê: no replay vem o pacote **C** completo, mas o bit 0
das flags ("carro na pista") fica **desligado** o tempo todo — e o gravador
exigia esse bit. O que mais apareceu:

- menu ou tela parada: volta -1 e todos os valores congelados;
- replay recomeçando: a volta 5 vira 0 com o carro 656 m adiante, de um
  pacote pro outro;
- o primeiro pacote de cada volta ainda traz o tempo da volta anterior.

Agora o gravador aceita pacote sem o bit 0 quando tem carro andando. Uma
sessão é **toda ao vivo ou toda replay** (o mesmo trecho nas duas viraria
voltas repetidas e fora de ordem). Replay rebobinado encerra e salva;
teletransporte de mais de 30 m corta a volta. As voltas saem marcadas
"replay". Conferido contra a sessão ao vivo das mesmas voltas: os mesmos
tempos, e a posição no mesmo instante com diferença mediana de 0,00 m.

O LED "Na pista (ao vivo)" fica apagado no replay. Não é defeito, é o jogo.

E o bug do **"Uma volta só"**: ao fechar sozinho depois da primeira volta, o
monitor chamava o "abrir/fechar sessão", que não via o gravador já fechado e
**abria uma sessão nova, vazia, por cima da volta gravada**. A volta nunca era
salva.

### CSV de uma sessão ou de uma volta (0.7.0)

O "Gravar CSV" da barra de cima continua igual: grava **todo pacote** que
chega, pra investigar o protocolo (foi ele que mostrou o bit 0 do replay).
Novo: "Salvar CSV..." na aba Sessão e "Salvar CSV desta volta..." no botão
direito. Roda em segundo plano: a corrida inteira (160.911 amostras, 92 MB)
travava a janela por 6 s, agora não trava. Grava num `.tmp` e troca no fim,
pra não sobrar CSV pela metade com o nome certo.

### barras, abrir sem console, versões (0.7.1)

- as barras de acelerador, freio e embreagem enchiam só **67%** em 100%:
  desenhavam com a largura da criação (380 px) numa barra esticada pra 571.
  Agora usam a largura real;
- `gt7_monitor.pyw`: abre sem a janela preta do console. O Windows abre `.py`
  pelo `py.exe`, que cria console; o `.pyw` vai pelo `pythonw`. Erro antes da
  janela abrir vai pra uma caixa de mensagem e pra `logs/abertura.log`. E o
  atalho "Telemetria GT7" na Área de Trabalho;
- **versão numerada**: o programa dizia 0.1.0 desde o backup. Criei as
  etiquetas v0.1.0 a v0.7.0 no git e a versão aparece no título da janela.

### visual novo (0.8.0)

Pedi interface mais atual, minimalista e leve, **sem perder nenhuma função e
sem bug novo**. Pra garantir isso, antes de mexer foi gravado o
**inventário da interface** (`tests/ui_inventario.py`): monta a janela de
verdade, abre as 8 abas e os 8 diálogos e anota cada botão, campo, aba,
coluna, item de menu e texto. O teste `test_ui_inventario.py` exige que tudo
isso continue lá. Se um recurso sair **de propósito**, confere o que mudou e
regrava a referência:

```
python tests/ui_inventario.py --gravar
```

Saiu o `gt7/tema.py`: paleta, fontes e todos os controles num lugar só, com
cantos redondos feitos de imagens PNG geradas no próprio código (sem
dependência nova). E **só a aba visível se atualiza**: o Painel custava 24 ms
por atualização, 20 vezes por segundo, mesmo escondido atrás de outra aba.
Agora 2,5 ms.

Bug do caminho: a janela passou a levar **9,5 s** pra abrir. O ttk preenche o
miolo do controle repetindo o centro da imagem como azulejo, e com imagem
pequena eram milhares de colagens por desenho. Imagens grandes: 0,45 s.

### troca de aba rápida de novo (0.8.1)

Reclamei que, depois do visual novo, trocar de aba ficou mais lento que antes.
Medido: Painel 197 ms contra 139 da 0.7.1. Onde ia o tempo:

- **no Windows cada widget é uma janela** e custa perto de 1 ms pra se
  redesenhar quando a aba aparece. O Painel tinha 121 widgets. Virou canvas:
  cada cartão é um canvas só, com os textos desenhados nele. **121 → 13
  widgets**;
- **imagem com pixel semitransparente** (canto suavizado) faz o Tk misturar
  em software a cada desenho. Todas as imagens viraram opacas, já compostas
  sobre o fundo da janela;
- **imagem pequena** = muitas colagens por controle. Ficaram grandes;
- "Todos os campos" ao vivo foi de 20 pra 5 atualizações por segundo: a
  tabela inteira se redesenhava e ocupava 64% do tempo da interface.

Painel: 197 → **34 ms**. O ciclo do Painel ao vivo: 24 → 5 ms. O visual ficou
o mesmo, conferido em captura de tela.

Essas regras (imagem grande e opaca, poucos widgets, canvas pra muitos
textos) tão no `CLAUDE.md`, porque são fáceis de quebrar sem perceber.

## 03–04/11 — Suzuka, Yas Marina e Spa

Rodei bastante: 7 sessões em Suzuka e 4 em Yas Marina em 03/11, 5 em Spa 24h
em 04/11, mais uns CSVs de teste com BMW, F-Type, BRZ e Supra. O que o
programa aprendeu (assinaturas das pistas e aderência dos pneus) foi pro git
num commit só de dados (`e9a1828`), que não sobe versão.

Duas coisas que ficaram dessas sessões:

- as de **Yas Marina não têm pneu rotulado**, então a estratégia não tem
  modelo pra lá;
- o corredor de Yas sai **estreito** no mapa (3,4 a 3,8 m em trechos), porque
  só 8% das bordas são medidas e a comunidade não tem levantamento dessa
  pista. Melhora com mais sessões ou com o "Mapear limites".

## 05/11 — mapa que segue o cursor e zoom nos gráficos (0.9.0, 0.10.0)

Mostrei um vídeo do app Traces: passar o mouse nos gráficos e o mapa ir
acompanhando o carro, com os limites da pista bem desenhados; e esticar os
gráficos na horizontal pra ver a curva do acelerador e do freio.

### 0.9.0, na aba Voltas

- o mapa saiu do meio da página e ficou fixo à esquerda, ao lado dos gráficos
  (com divisória arrastável);
- os gráficos da volta ficam ligados por uma **`Sincronia`**: mesmo trecho
  visível e mesmo cursor em todos. O mapa entra nela e põe uma **seta** onde o
  carro tava, apontando pra onde ia;
- dois modos do mapa: **Pista inteira** e **Seguir o carro** (escala em px
  por metro, carro no centro, asfalto e bordas do mapa acumulado);
- linha colorida pelos pedais (verde acelerador, vermelho freio) ou pela
  velocidade;
- **zoom horizontal** em todo gráfico de linhas: Ctrl + roda amplia no mouse,
  arrastar escolhe um trecho, Shift + roda anda pros lados, duplo clique volta
  à volta inteira. A roda sozinha continua rolando a página;
- **resolução**: os gráficos usam as amostras como vieram (60 por segundo, ~1
  por metro) em vez de 320 pontos por volta. Pra tela, `decimar` guarda o
  menor e o maior de cada coluna de pixel, assim os picos de freio não somem
  (uma média apagaria).

O truque de desempenho: mover o cursor custava 53 ms. O Tk redesenha
**inteiro** cada item que cruza a área que mudou, e a linha da volta era um
item só com milhares de pontos. Partindo a linha em itens de 64 pontos
(`linha_em_pedacos`): **14 ms**.

### 0.10.0

Perguntei o que eram as **bolinhas vermelhas** no mapa: são os pontos onde
**2 ou mais pneus tavam fora do asfalto e da zebra** (uma a cada 5 m). Não
tavam explicadas em lugar nenhum; agora a legenda mostra "pneus fora".

E pedi pra mover o mapa à vontade e dar zoom onde o mouse aponta:

- terceiro modo, **livre**: a vista fica onde eu deixei, e a seta continua
  andando com o cursor dos gráficos;
- **botão do meio** (roda apertada) arrasta a pista;
- **roda no mapa** amplia no ponto da pista que tá debaixo do mouse;
- "Seguir o carro" volta a centrar.

Sobra uns 2 px de arredondamento depois de uns 9 cliques de zoom. Conhecido,
inofensivo.

## 06/11 — prova por tempo e a conta decide as paradas (0.11.0, 0.12.0)

### prova por tempo (0.11.0)

Tem corrida que não é por número de voltas, é por duração. No GT7 ela acaba
na **primeira passagem pela linha depois que o relógio zera**, então o número
de voltas depende da estratégia (uma parada a mais pode custar uma volta). O
motor da prova por voltas reparte N voltas fixas e não serve; ganhou um
caminho próprio, sem mexer numa linha da conta por voltas.

- a estratégia é: stints com voltas definidas, e **o último vai até o fim**;
- plano em que o relógio zera antes de uma parada planejada fica de fora (é
  o mesmo que um com menos paradas, que já tá na lista);
- no Monte Carlo cada sorteio tem as voltas que tiver.

O primeiro critério de comparação tava **errado**. Eu ordenava pela distância
percorrida no instante do zero. Com as fotos de 25/10, uma estratégia com a
segunda parada na última volta aparecia só 2 s atrás da melhor — terminando
26 s depois, com as mesmas voltas — porque a parada acontecia
quase toda depois do zero e quase não contava. Só que a classificação do GT7
é por voltas e, com as mesmas voltas, por quem termina primeiro.

Agora cada sorteio vira um **tempo equivalente**: o término menos uma volta de
referência por volta feita. Com as mesmas voltas, ganha quem termina antes;
com uma volta a mais, ganha uma volta inteira. Menor é melhor, igual ao tempo
total da prova por voltas.

E o término mostrado é o das provas com o número de voltas **mais provável**:
a média de provas de 27 e de 28 voltas dava uma hora em que nenhuma terminou.

Limitação conhecida: a conta supõe que eu tô **liderando** (a prova acaba na
minha passagem). Atrás do líder, cruzar a linha logo depois do zero ainda dá
mais uma volta. A tela avisa.

### a conta decide quantas paradas (0.12.0)

A aba pedia "Paradas no máximo", o que não faz sentido: eu só sei o que o
regulamento obriga — um mínimo de paradas e/ou quais pneus usar. Quantas
paradas fazer depende do ritmo de cada pneu, do consumo e do tempo de parada,
e isso é o programa que tem que calcular. **Não voltar a pedir máximo de
paradas.**

Só que a busca antiga não aguentava: testava todas as divisões de voltas de
todas as sequências de pneus. Com 2 paradas, barato; com 5 paradas e 3 pneus
numa prova de 40 voltas, mais de 400 milhões de divisões — e prova de GT7 com
consumo e desgaste multiplicados pede 4 a 6 paradas. A busca nova:

- **a ordem dos stints não muda o tempo** (cada um sai com o combustível dele,
  e a parada custa o mesmo antes de qualquer um). Então busca por **conjunto**
  de pneus (macio, macio, médio), não por sequência;
- as voltas de cada stint saem por **programação dinâmica** (as 3 melhores
  divisões de cada conjunto);
- **quantas paradas**: começa no mínimo e vai subindo; para depois de **duas
  contagens seguidas piores** que a melhor (o tempo contra o número de
  paradas desce até o ponto certo e depois sobe, porque cada parada custa o
  mesmo e rende cada vez menos). Teto de segurança de 30;
- as finalistas são variadas (no máximo 2 por conjunto de pneus e número de
  paradas). Sem isso as 8 finalistas eram a mesma estratégia embaralhada.

Conferido: em 25 casos sorteados a busca nova acha **exatamente** o mesmo
ótimo que testar tudo na força bruta. 60 voltas com 3 pneus: 0,18 s a busca,
4,3 s com o Monte Carlo. O cenário das fotos continua 39:39.9 contra 39:50.3.

A regra de "duas piores seguidas" é heurística: bateu nos 25 casos, mas uma
curva esquisita de tempo × paradas poderia, em tese, esconder um ótimo mais
adiante.

### retrato do projeto

Pra poder abrir uma sessão nova sem reexplicar tudo, foi escrito o
`ESTADO_DO_PROJETO.md`: tudo que o programa faz e como, o histórico, os 238
testes, 25 defeitos conhecidos e as pendências. O `CLAUDE.md` manda ler ele
primeiro. E este devlog ganhou a parte "pra quem chegou agora" e as entradas
de outubro e novembro.

## ainda 06/11 — o "Mapear limites" nunca tinha rodado (0.12.1)

Perguntei se o mapeamento da pista tava funcionando de verdade. A primeira
descoberta: **nenhuma das minhas 35 sessões tem volta de mapeamento.** O modo
existe desde a 0.3.0 e nunca tinha rodado com dado real.

Então foi testado de ponta a ponta numa pasta temporária: sessões inventadas
de "Mapear limites" numa pista redonda de ~4 km com 12 m de largura, passando
pelo mesmo caminho do botão "Encerrar sessão", com o gravador de verdade.

E apareceu um defeito que jogava fora **a sessão inteira**. Ao encerrar, o
programa procura box **antes** de marcar as voltas como mapeamento. Um dos
sinais de box é ficar **mais de 10 s abaixo de 60 km/h**, que é exatamente o
que uma volta de mapeamento faz, ainda mais numa curva lenta rente à borda. As
voltas viravam "box", o mapa tira volta de box, e não sobrava nada: "A sessão
não teve volta inteira para entrar no mapa".

| sessão de mapeamento | 0.12.0 | 0.12.1 |
|---|---|---|
| 70 km/h o tempo todo | entrava | igual |
| 70 km/h, com 16 s a 50 km/h numa curva | **nada no mapa** | entra, borda medida em 81% e 49% da volta |
| 58 km/h o tempo todo | **nada no mapa** | entra, 81% e 48% |

A largura medida saiu 11,8 m, pra 12 m de verdade.

A correção: o detector de box agora diz quando o box foi **só o trecho
lento** (`so_lento`), e numa volta de mapeamento isso não conta. **Reabastecer
ou trocar pneu continua contando**: aí a volta passou pelo pit lane, e o pit
lane não pode entrar no mapa. Fora do mapeamento nada mudou, volta lenta
continua sendo box. Os mapas que eu já tinha ficaram iguais, por isso o
`mapa.VERSAO` não subiu.

Dois limites que ficaram medidos:

- **abaixo de uns 20 km/h** os pneus param de marcar borda (o programa precisa
  de 0,5 m andados em 0,1 s pra saber pra onde o carro aponta). Devagar pode,
  parado não;
- numa pista de ~2 km, a volta rente à borda de dentro e a rente à de fora
  diferem 2,5% no comprimento. Continuam voltas inteiras (o corte é 3%), mas
  numa pista bem menor uma delas poderia deixar de contar como inteira.

6 testes novos; os 4 que tocam no defeito falham no código da 0.12.0. São 244
no total, no 3.14 e no 3.13.

O que falta: **fazer uma sessão de "Mapear limites" de verdade** no jogo e
ver o que a janela "Mapa da pista..." diz. A correção foi conferida com
sessões inventadas, e o jogo pode ter mais alguma surpresa (lição 2).

Num commit só de dados (`e51d65c`, sem versão) foram os limites da
comunidade de Suzuka, que importei em 06/11, e a assinatura de Suzuka da
sessão de 08/11.

## 09/11 — pista nova, com o nome que eu dou (0.13.0)

Perguntei: e as pistas que não estão na lista, tipo a SUGO, ou uma que o
jogo ganhar depois? O programa reconhece sozinho? Se não, que dê pra
adicionar na mão.

Primeira descoberta: **a Sugo já era reconhecida.** Ela tá nos 85 traçados
do gt-telemetry, com o nome "Sugo International Racing Course", e pela
posição dá nota 1,00 (a segunda colocada, 0,29). Só não aparecia no campo
Pista, porque a lista vinha só do catálogo (`course.csv`), e a Sugo é o
único traçado da base que o catálogo não tem. Agora a lista junta catálogo,
traçados da base e as pistas que eu adicionei: 123 nomes.

Pista **de fato nova** é outra história: sem traçado e sem linha no
catálogo, saía no máximo um palpite errado pelo comprimento, e o programa
perguntava toda vez.

### o botão "Nova pista..."

Fica do lado do campo Pista. Eu dou o nome e clico em Adicionar:

- **com uma sessão dela aberta**, o traçado sai de uma volta inteira dessa
  sessão na hora. A sessão ganha o nome (no arquivo também) e entra no mapa;
- **sem sessão aberta**, a pista entra na lista e já fica escolhida no
  campo. O traçado é guardado quando eu encerrar a primeira sessão nela,
  sem perguntar nada.

Daí em diante ela é **reconhecida pela posição**, igual às da base, com o
nome que eu dei, e o mapa, os limites e a estratégia funcionam por esse
nome. Também dá pra só digitar um nome novo no campo: ao encerrar, o
programa pergunta se é pista nova.

Como funciona por dentro: uma volta minha vira uma sequência de células de
16 m, no mesmo formato e na mesma grade dos traçados da base, em
`dados/pistas_usuario.json`. Aí o reconhecimento compara com a base e com as
minhas, sem diferença. Numa pista inventada de ~2,6 km, voltas a 5 e a 10 m
do traçado guardado ainda dão nota 1,00; ao contrário, não aceita. E com a
pista nova na lista, os 85 da base continuam se reconhecendo.

Cuidados que entraram:

- nome que já tá na lista não vira pista nova, e nome parecido avisa
  (digitar "SUGO" acha a Sugo). Se mesmo assim eu criar "SUGO" e correr
  lá, ao encerrar ele propõe o nome da base e tira o "SUGO" da lista;
- "Remover da lista" não apaga: o traçado vai pra `removidas`, no mesmo
  arquivo;
- se o arquivo estiver estragado, ele não grava por cima (apagaria as
  pistas que estão lá) e avisa.

### o campo Pista agora é conferido

Achado no caminho, e é um bug antigo: **o campo Pista guarda a pista da
sessão anterior.** Se eu fosse pra outra pista sem trocar, a sessão nova
ficava com o nome errado e, pior, a assinatura da pista certa era
sobrescrita com a da outra. Agora, ao encerrar:

- a posição reconhece outra pista → pergunta se uso a reconhecida;
- menos da metade das voltas passa pelo traçado da pista do campo →
  pergunta se tiro o nome (e aí ele tenta reconhecer como se o campo
  estivesse vazio);
- nome fora da lista → pergunta se é pista nova;
- a posição confirma → não pergunta nada.

### nome de arquivo com ":"

O nome da pista vira o nome do arquivo da sessão. Com "/" o banco nem
abria. Com ":" (as duas "Willow Springs International Raceway: ..." do
catálogo têm) é pior: **não dá erro**. O Windows grava a sessão num "fluxo
alternativo" escondido dentro de um arquivo sem extensão, e a sessão some
da lista de sessões salvas e do mapa. Conferi numa pasta temporária, e
nenhuma sessão minha foi atingida. Agora `<>:"/\|?*` no nome viram "_".

28 testes novos (272 no total, no 3.14 e no 3.13), todos em pasta
temporária. O inventário da interface foi regravado: a lista ganhou a Sugo,
mais o botão e a janela novos. Nada sumiu.

O que falta: **a primeira pista fora da lista de verdade.** Foi tudo
conferido com pista inventada e com o traçado da Sugo da base. Na primeira
de verdade, ver se a segunda sessão nela é reconhecida sozinha.

---

## lições que valem pra qualquer mudança

1. **conferir contra o dado real antes de "corrigir".** O sinal do
   `angular_velocity_y` (09/09), a letra da grama (25/10), o replay (28/10):
   toda vez que eu supus, errei.
2. **o simulador imita o que eu acho, não o jogo.** Ele mandava D pra grama e
   escondeu o bug por um mês. Teste com o simulador prova que o programa faz o
   que eu acho; só dado real prova que o que eu acho tá certo.
3. **sessões reais são sagradas.** Testar sempre sobre cópia em pasta
   temporária: abrir uma sessão pode migrar o banco (`ALTER TABLE`), somar ela
   no mapa acumulado e gravar aderência de pneu.
4. **teste com resposta conhecida.** O cenário das fotos (39:39.9 × 39:50.3)
   foi calculado à mão antes do programa saber fazer. Mudança no motor que
   quebra ele tá errada até prova em contrário.
5. **medir antes de otimizar.** A troca de aba lenta não era "o Python", era
   121 janelas do Windows e pixel semitransparente. Só deu pra ver medindo.
6. **dado que some em silêncio é o pior bug.** A tela confirma, o disco não
   recebe, ninguém sabe. Falha ao gravar dado meu vai pro log.
7. **conta que não sabe tem que dizer que não sabe.** A estratégia recusa
   separar pneu de combustível quando os dados não deixam (|r| >= 0,97), em
   vez de inventar número, e avisa quando o treino é curto.
8. **conferir dentro da amostra não é prever.** A corrida de 26/10 bateu em
   0,16%, mas com o modelo dela mesma.
9. **cada peça certa não quer dizer o recurso certo.** O "Mapear limites"
   tinha teste das bordas, do box e do mapa, e cada um passava. Juntos, na
   ordem em que o botão chama, jogavam a sessão fora (06/11). Recurso novo
   pede um teste que faça o caminho inteiro, do botão até o arquivo.
10. **valor lembrado não é valor conferido.** O campo Pista guardava a pista
    da última sessão, e o programa acreditava nele sem olhar onde o carro
    andou (09/11). O que vem de antes tem que ser conferido com o que
    acabou de ser medido.

## o que ainda tá errado ou aproximado

A lista completa tá na seção 16 do `ESTADO_DO_PROJETO.md` (25 itens). Os que
importam na pista:

- prova por tempo supõe que eu tô liderando;
- a estratégia só foi conferida dentro da amostra;
- Yas Marina: sem pneu rotulado (sem modelo) e corredor estreito no mapa;
- o "Mapear limites" só foi conferido com sessões inventadas; abaixo de ~20
  km/h ele não marca borda;
- pista nova só foi conferida com pista inventada e com o traçado da Sugo;
  o traçado dela é uma volta só minha, e uma variante nova quase igual a
  uma da base pode pedir confirmação, como as 14 abaixo;
- 14 dos 85 traçados (variantes quase iguais) pedem confirmação da pista;
- o campo 0x154 do pacote continua sem nome;
- o IP do console é digitado, o programa não acha o PS5 sozinho.

Textos desatualizados que eu já sei (inofensivos): o comentário do canal
`surface` em `session.py` diz T/C/D (é T/C/G); o CHANGELOG da 0.12.0 diz 237
testes (são 238); a entrada "05–08/09" do CHANGELOG diz que replay não manda
o pacote C (manda).

## coisas do ambiente que já me ferraram

- **`pkill` não existe no Git Bash do Windows.** sai com código 127 e segue a
  vida como se tivesse funcionado. deixei simulador velho rodando sem saber e
  poluiu uma medição inteira. o certo é encerrar pelo PID (`Start-Process
  -PassThru` no PowerShell, `$!` no Bash) e conferir que morreu.
  **cuidado:** `taskkill //IM python.exe` mata todos os Pythons, inclusive o
  monitor se ele estiver aberto.
- **PowerShell grava em ANSI por padrão** no Set-Content/Add-Content. tem que
  passar `-Encoding utf8` senão acento vira lixo. e `Out-File -Encoding utf8`
  põe BOM no começo do arquivo (até em mensagem de commit). melhor escrever
  arquivo pelo Python ou pelo Bash.
- `\n` dentro de heredoc passando por bash -> python -> arquivo pode virar
  quebra de linha de verdade e quebrar a string no destino. já aconteceu.
- terminal aberto antes de instalar alguma coisa não vê o PATH novo. fecha e
  abre de novo.
- o Windows abre `.py` pelo `py.exe`, que cria a janela preta do console. pra
  abrir sem ela é `.pyw` (vai pelo `pythonw`).
- **":" em nome de arquivo no Windows não dá erro.** vira um "fluxo
  alternativo" do NTFS, escondido dentro de outro arquivo, e o que foi
  gravado some da pasta. nome que vem de fora (pista, carro) tem que passar
  por um filtro antes de virar nome de arquivo.

## paleta

`#3987e5` `#d95926` `#199e70` `#c98500` — testada pra daltonismo, não mexer sem
testar de novo. O azul de destaque da interface é o mesmo `#3987e5`.

## pra fazer ainda

- [x] acumular várias sessões da mesma pista pra melhorar os limites do
      asfalto — feito na 0.6.0 (mapa acumulado)
- [ ] validar a estratégia com dado real **fora da amostra**: treino num dia,
      corrida noutro. (metade feita: a corrida de 26/10 bateu em 0,16%, mas
      com o modelo dela mesma)
- [ ] medir o tempo de parada pela telemetria e sugerir na aba Estratégia (à
      mão já deu 33,4 s em Road Atlanta)
- [ ] volta fantasma sobreposta ao vivo
- [ ] exportar pro MoTeC i2
- [ ] faixa de dispersão de todas as voltas sobreposta à melhor
- [ ] biblioteca de voltas de referência por carro e pista (já dá pra capturar
      com "Uma volta só" + marcação "referência")
- [ ] rotular os pneus das sessões de Yas Marina
- [ ] a primeira sessão de verdade de "Mapear limites", conferindo na janela
      "Mapa da pista..." quanto de cada lado ficou medido
- [ ] mais bordas medidas em Yas Marina, Suzuka e Spa ("Mapear limites")
- [ ] a primeira pista fora da lista de verdade ("Nova pista..."):
      conferir que a segunda sessão nela é reconhecida sozinha
- [x] adicionar pista que não tá na lista — feito na 0.13.0
- [ ] achar o console sozinho na rede em vez de digitar o IP

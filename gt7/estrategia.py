"""Estratégia de corrida: o que os treinos dizem sobre como fazer a prova.

A ideia é simples de enunciar e cheia de detalhe na prática: você roda alguns
stints de treino com cada composto, o programa mede **quanto cada pneu anda**
e **quanto ele piora por volta**, e daí projeta o tempo total de cada
estratégia possível.

Três etapas:

1. `ajustar_composto` — dos tempos de volta de um composto sai uma reta
   `t(n) = t0 + deg·n`, o desvio que sobra (a variabilidade da sua pilotagem)
   e o consumo de combustível por volta.
2. `enumerar` — quantas paradas, em que pneus e com quantas voltas cada
   stint, respeitando o regulamento e o que o pneu e o tanque aguentam. O
   número de paradas sai da conta (o piloto só dá o mínimo): a busca sobe
   enquanto o tempo ainda pode melhorar.
3. `avaliar` — Monte Carlo sobre as finalistas: cada volta é sorteada da
   distribuição medida, e o que sai é a faixa de tempo total, não um número
   único fingindo certeza.

O treino só mede o carro sozinho na pista. Trânsito, perda no pelotão,
largada — o que depende dos outros carros — entra como **tempo extra**
(`tempo_extra`) que o piloto estima: uma vez na prova, por volta ou por
parada, com o desvio que ele acha que o número tem. Do mesmo jeito, o que o
piloto sabe e o treino não mostrou entra pela `Corrida`: o tempo de cada
parada, a vida máxima de cada pneu, e a queda a partir de certa volta.
"""

from __future__ import annotations

import copy
import itertools
import math
import random
from operator import mul as _mul
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import log
from .session import FLAGS_FORA_DO_MODELO, Lap, Session

_reg = log.obter("estrategia")


"""Núcleo novo do ajuste: mínimos quadrados, escolha de curva e extrapolação."""

# ---------------------------------------------------------------------------
# Álgebra mínima: resolver mínimos quadrados e guardar a covariância
# ---------------------------------------------------------------------------
def _inverter(m: List[List[float]]) -> Optional[List[List[float]]]:
    """Gauss-Jordan. As matrizes aqui têm 2 a 4 linhas."""
    n = len(m)
    a = [linha[:] + [1.0 if i == j else 0.0 for j in range(n)]
         for i, linha in enumerate(m)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-12:
            return None
        a[col], a[piv] = a[piv], a[col]
        d = a[col][col]
        a[col] = [x / d for x in a[col]]
        for r in range(n):
            if r == col:
                continue
            f = a[r][col]
            if f:
                a[r] = [x - f * y for x, y in zip(a[r], a[col])]
    return [linha[n:] for linha in a]


def _minimos_quadrados(X: List[List[float]], y: List[float]):
    """Devolve (coeficientes, matriz (X'X)^-1). None se o sistema for singular."""
    n, p = len(X), len(X[0])
    if n <= p:
        return None, None
    xtx = [[sum(X[i][a] * X[i][b] for i in range(n)) for b in range(p)]
           for a in range(p)]
    xty = [sum(X[i][a] * y[i] for i in range(n)) for a in range(p)]
    inv = _inverter(xtx)
    if inv is None:
        return None, None
    beta = [sum(inv[a][b] * xty[b] for b in range(p)) for a in range(p)]
    return beta, inv


def _aicc(rss: float, n: int, p: int) -> float:
    """Critério de Akaike corrigido para amostra pequena.

    Por que não R²: acrescentar parâmetro NUNCA piora o R², então escolher por
    ele sempre elege a curva mais complexa — com cinco voltas, uma parábola
    passa quase exatamente pelos pontos e não significa nada. O AICc mede o
    ajuste descontando o preço de cada parâmetro, e a correção `2p(p+1)/(n-p-1)`
    é justamente para amostras curtas como estas.
    """
    if n <= p + 1 or rss <= 0:
        return float("inf")
    return n * math.log(rss / n) + 2 * p + (2 * p * (p + 1)) / (n - p - 1)


# ---------------------------------------------------------------------------
# As formas de curva que o programa experimenta
# ---------------------------------------------------------------------------
def _termos_idade(forma: str, k: float, joelho: float = 0.0) -> List[float]:
    """Colunas da matriz de projeto que descrevem o desgaste do pneu."""
    if forma == "constante":
        return []
    if forma == "linear":
        return [k]
    if forma == "quadratica":
        return [k, k * k]
    if forma == "joelho":
        return [k, max(0.0, k - joelho)]
    raise ValueError(forma)


FORMAS = ("constante", "linear", "quadratica", "joelho")


def ajustar(idades: Sequence[float], combustiveis: Sequence[float],
            tempos: Sequence[float], usar_combustivel: bool = True,
            forma: str = "auto") -> Dict[str, Any]:
    """Ajusta `tempo = b0 + g(idade) + bf·combustível` e escolhe g pelos dados.

    `idade` é quantas voltas aquele jogo de pneus já rodou; `combustível` é
    quantos litros havia a bordo no começo da volta. Separar os dois é o
    ponto: o pneu empurra o tempo para cima e o tanque esvaziando empurra para
    baixo, e dentro de UM stint os dois andam juntos (correlação −0,99999 nos
    dados reais daqui). Só com stints de cargas diferentes o ajuste consegue
    dizer quanto é de cada um.

    Quando os dados não sustentam a separação, o termo de combustível é
    recusado e `combustivel_separavel` volta False — é melhor dizer que não dá
    do que devolver dois números que o dado não determina.
    """
    n = len(tempos)
    if n < 3:
        return {}

    # Dá para separar? Se idade e combustível forem colineares, não.
    r_col = _correlacao(idades, combustiveis) if usar_combustivel else 0.0
    separavel = usar_combustivel and abs(r_col) < 0.97 and n >= 5

    formas = FORMAS if forma == "auto" else (forma,)
    candidatos = []
    for f in formas:
        # Uma forma só entra se houver dados para sustentá-la: pelo menos três
        # pontos por parâmetro. Sem isso uma parábola ajustada em dez pontos
        # ruidosos ganha no AICc e, ao ser estendida, aponta para qualquer
        # lado — num teste ela previu 18 s de tempo de volta.
        p_prov = 2 + (1 if f in ("linear",) else 2 if f in ("quadratica", "joelho") else 0)
        p_prov += 1 if f == "joelho" else 0
        if forma == "auto" and n < 3 * p_prov:
            continue
        joelhos = (0.0,)
        if f == "joelho":
            lo, hi = min(idades), max(idades)
            if hi - lo < 3:
                continue
            joelhos = tuple(float(j) for j in range(int(lo) + 1, int(hi)))
            if not joelhos:
                continue
        for j in joelhos:
            X, extras = [], 0
            for i in range(n):
                linha = [1.0] + _termos_idade(f, idades[i], j)
                if separavel:
                    linha.append(combustiveis[i])
                X.append(linha)
            beta, inv = _minimos_quadrados(X, list(tempos))
            if beta is None:
                continue
            prev = [sum(b * x for b, x in zip(beta, X[i])) for i in range(n)]
            resid = [tempos[i] - prev[i] for i in range(n)]
            rss = sum(r * r for r in resid)
            # o joelho é um parâmetro a mais, ainda que escolhido por varredura
            p = len(beta) + (1 if f == "joelho" else 0)
            candidatos.append({
                "forma": f, "joelho": j, "beta": beta, "inv": inv,
                "rss": rss, "p": p, "X": X,
                "aicc": _aicc(rss, n, p),
                "sigma": math.sqrt(rss / (n - len(beta))) if n > len(beta) else 0.0,
            })

    if not candidatos:
        # Nenhuma forma passou no teste de dados suficientes (ou a forma
        # forçada não cabe nos dados: joelho com 3 voltas, por exemplo). Em
        # vez de devolver nada — que fazia o composto sumir da tela sem
        # explicação — ajusta a mais simples possível e deixa o aviso dizer
        # que o treino é curto demais.
        X = [[1.0] for _ in range(n)]
        beta, inv = _minimos_quadrados(X, list(tempos))
        if beta is not None:
            resid = [tempos[i] - beta[0] for i in range(n)]
            rss = sum(r * r for r in resid)
            candidatos.append({
                "forma": "constante", "joelho": 0.0, "beta": beta,
                "inv": inv, "rss": rss, "p": 1, "X": X,
                "aicc": _aicc(rss, n, 1),
                "sigma": math.sqrt(rss / (n - 1)) if n > 1 else 0.0,
            })
            separavel = False
    if not candidatos:
        return {}
    candidatos.sort(key=lambda c: c["aicc"])
    melhor = candidatos[0]

    media_t = sum(tempos) / n
    sst = sum((t - media_t) ** 2 for t in tempos)
    r2 = 1.0 - melhor["rss"] / sst if sst > 0 else 0.0

    beta = melhor["beta"]
    nomes = ["base"] + {
        "constante": [], "linear": ["idade"],
        "quadratica": ["idade", "idade2"], "joelho": ["idade", "idade_apos"],
    }[melhor["forma"]] + (["combustivel"] if separavel else [])

    saida = {
        "forma": melhor["forma"],
        "joelho": melhor["joelho"] if melhor["forma"] == "joelho" else None,
        "coef": dict(zip(nomes, beta)),
        "beta": beta,
        "inv": melhor["inv"],
        "sigma": melhor["sigma"],          # variabilidade da pilotagem
        "r2": r2,
        "aicc": melhor["aicc"],
        "n": n,
        "p": len(beta),
        "combustivel_separavel": separavel,
        "correlacao_idade_combustivel": r_col,
        "ranking": [{"forma": c["forma"], "aicc": c["aicc"],
                     "r2": 1.0 - c["rss"] / sst if sst > 0 else 0.0}
                    for c in candidatos[:6]],
        "idade_max_treinada": max(idades) if idades else 0.0,
    }
    _reg.info("ajuste: %d pontos, curva %s (R2 %.3f, sigma %.3f s), "
              "combustivel %s (correlacao idade-tanque %.5f)",
              n, melhor["forma"], r2, melhor["sigma"],
              "separado" if separavel else "NAO separavel", r_col)
    return saida


def _correlacao(a: Sequence[float], b: Sequence[float]) -> float:
    n = len(a)
    if n < 2:
        return 0.0
    ma, mb = sum(a) / n, sum(b) / n
    num = sum((x - ma) * (y - mb) for x, y in zip(a, b))
    den = math.sqrt(sum((x - ma) ** 2 for x in a) * sum((y - mb) ** 2 for y in b))
    return num / den if den > 0 else 0.0


def _termos_extrapolados(forma: str, k: float, joelho: float,
                         k_max: float) -> List[float]:
    """Termos de idade, mas seguindo RETO além do que foi treinado.

    Extrapolar a curva ajustada é o que quebra: uma parábola ajustada nas
    voltas 0 a 4 e avaliada na volta 25 devolveu 18 s de tempo de volta num
    caso real de teste — matematicamente correta, fisicamente absurda. Fora do
    intervalo treinado o programa continua com a INCLINAÇÃO da borda, que é a
    hipótese conservadora: o pneu segue piorando ao ritmo que se mediu, sem
    inventar aceleração nem alívio que ninguém observou.

    A extensão continua linear NOS COEFICIENTES, então a conta de incerteza
    (`x'(X'X)⁻¹x`) continua valendo.
    """
    if k <= k_max or forma == "constante":
        return _termos_idade(forma, k, joelho)
    d = k - k_max
    if forma == "linear":
        return [k]
    if forma == "quadratica":
        # valor em k_max mais a tangente: a·k_max + c·k_max² + (a+2c·k_max)·d
        return [k_max + d, k_max * k_max + 2.0 * k_max * d]
    if forma == "joelho":
        base = _termos_idade("joelho", k_max, joelho)
        # além do joelho a inclinação é (a + c); antes dele é só a
        inc_c = 1.0 if k_max > joelho else 0.0
        return [base[0] + d, base[1] + inc_c * d]
    return _termos_idade(forma, k, joelho)


def _linha_projeto(modelo: Dict[str, Any], idade: float,
                   combustivel: float) -> List[float]:
    linha = [1.0] + _termos_extrapolados(
        modelo["forma"], idade, modelo.get("joelho") or 0.0,
        modelo.get("idade_max_treinada", idade))
    if modelo.get("combustivel_separavel"):
        linha.append(combustivel)
    return linha


def prever(modelo: Dict[str, Any], idade: float,
           combustivel: float = 0.0) -> float:
    """Tempo de volta previsto para um pneu com `idade` voltas.

    Nunca abaixo da melhor volta já cravada com aquele pneu: o carro não fica
    mais rápido que o melhor que ele já foi.
    """
    t = _prever_com(modelo, modelo["beta"], idade, combustivel)
    piso = modelo.get("melhor_s", 0.0) * 0.99
    return max(t, piso) if piso > 0 else t


def erro_previsao(modelo: Dict[str, Any], idade: float,
                  combustivel: float = 0.0) -> float:
    """Incerteza da MÉDIA prevista naquele ponto (não inclui o ruído da volta).

    Cresce conforme se afasta dos dados: é isso que torna honesta a
    extrapolação para além das voltas treinadas. Prever a volta 20 a partir de
    um treino de 5 voltas tem erro muito maior que prever a volta 3, e a conta
    `x'(X'X)⁻¹x` diz exatamente quanto.
    """
    inv = modelo.get("inv")
    if not inv:
        return 0.0
    x = _linha_projeto(modelo, idade, combustivel)
    p = len(inv)
    if len(x) != p:
        return 0.0
    v = sum(x[a] * sum(inv[a][b] * x[b] for b in range(p)) for a in range(p))
    return modelo["sigma"] * math.sqrt(max(0.0, v))

# ---------------------------------------------------------------------------
# Do treino para o modelo de cada composto
# ---------------------------------------------------------------------------
def _cholesky(m: List[List[float]]) -> Optional[List[List[float]]]:
    """Decomposição de Cholesky, para sortear os coeficientes em conjunto."""
    n = len(m)
    L = [[0.0] * n for _ in range(n)]
    for i in range(n):
        for j in range(i + 1):
            soma = sum(L[i][k] * L[j][k] for k in range(j))
            if i == j:
                d = m[i][i] - soma
                if d <= 1e-15:
                    return None
                L[i][j] = math.sqrt(d)
            else:
                if L[j][j] == 0:
                    return None
                L[i][j] = (m[i][j] - soma) / L[j][j]
    return L


def sortear_coeficientes(modelo: Dict[str, Any],
                         r: random.Random) -> List[float]:
    """Um vetor de coeficientes tirado da incerteza do ajuste.

    Sorteado de uma vez, não coeficiente a coeficiente e muito menos volta a
    volta: o erro do ajuste é o MESMO para todas as voltas da corrida. Sorteando
    por volta ele se cancelaria na soma e a incerteza total sairia pequena
    demais — exatamente o erro que faz duas estratégias indistinguíveis
    parecerem separadas.
    """
    return _sortear_com(modelo.get("beta") or [], _fator_sorteio(modelo), r)


def _fator_sorteio(modelo: Dict[str, Any]) -> Optional[List[List[float]]]:
    """O fator de Cholesky da covariância dos coeficientes; None = o modelo
    não tem incerteza de ajuste (digitado, ou ajuste degenerado). Calculado
    uma vez por Monte Carlo, não a cada sorteio (0.16.0)."""
    beta = modelo.get("beta") or []
    inv = modelo.get("inv")
    sigma = modelo.get("sigma", 0.0)
    if not beta or not inv or sigma <= 0:
        return None
    cov = [[inv[a][b] * sigma * sigma for b in range(len(inv))]
           for a in range(len(inv))]
    return _cholesky(cov)


def _sortear_com(beta: Sequence[float], L: Optional[List[List[float]]],
                 r: random.Random) -> List[float]:
    if L is None:
        return list(beta)
    z = [r.gauss(0.0, 1.0) for _ in beta]
    return [beta[i] + sum(L[i][k] * z[k] for k in range(i + 1))
            for i in range(len(beta))]


def _prever_com(modelo: Dict[str, Any], beta: Sequence[float],
                idade: float, combustivel: float) -> float:
    """Tempo previsto, com o pneu proibido de melhorar fora do treino.

    Dentro do intervalo medido o ajuste manda, inclusive se os tempos caírem
    (pneu entrando em temperatura nas primeiras voltas é real). Fora dele o
    tempo nunca fica abaixo do previsto na última volta treinada: borracha não
    rejuvenesce, e uma tangente apontando para baixo — que acontece quando o
    treino é curto e ruidoso — projetaria a corrida inteira rápida demais.
    """
    x = _linha_projeto(modelo, idade, combustivel)
    t = sum(b * v for b, v in zip(beta, x))
    k_max = modelo.get("idade_max_treinada", idade)
    if idade > k_max:
        borda = _linha_projeto(modelo, k_max, combustivel)
        t = max(t, sum(b * v for b, v in zip(beta, borda)))
    return t


# ---------------------------------------------------------------------------
# Pneu e mapa de combustível: as opções de cada stint (0.16.0)
# ---------------------------------------------------------------------------
# O regulamento fala em duro, médio e macio; o jogo, em "Racing Hard"...
DUREZAS = (("Heavy Wet", "Chuva"), ("Intermediate", "Intermediário"),
           ("Dirt", "Terra"), ("Hard", "Duro"), ("Medium", "Médio"),
           ("Soft", "Macio"))


def dureza(composto: str) -> str:
    """'Racing Medium' -> 'Médio'. Composto desconhecido volta como veio."""
    for fim, nome in DUREZAS:
        if composto.endswith(fim):
            return nome
    return composto


def chave_opcao(composto: str, mapa: Optional[int] = None) -> str:
    """O nome de uma opção de stint: o pneu e o mapa de combustível.

    Cada stint da prova é um pneu NUM mapa: o mapa muda o ritmo e o consumo,
    e quem decide qual usar é a conta. O mapa 1 (o padrão do jogo, e o de
    toda sessão sem mapa marcado) fica só com o nome do pneu — as sessões de
    antes da 0.16.0 continuam com os mesmos nomes."""
    if not mapa or int(mapa) == 1:
        return composto
    return "%s · mapa %d" % (composto, int(mapa))


def composto_de(modelos: Dict[str, Dict[str, Any]], chave: str) -> str:
    """O pneu de uma opção (sem o mapa)."""
    return (modelos.get(chave) or {}).get("composto") or chave


def mapa_de(modelos: Dict[str, Dict[str, Any]], chave: str) -> int:
    """O mapa de combustível de uma opção (1 se não marcado)."""
    return int((modelos.get(chave) or {}).get("mapa") or 1)


def cumpre(modelos: Dict[str, Dict[str, Any]], chave: str, item: str) -> bool:
    """A opção atende à regra "usar `item`"? `item` pode ser a opção, o pneu
    ('Racing Medium') ou a dureza ('Médio') — o regulamento fala em dureza."""
    comp = composto_de(modelos, chave)
    return item in (chave, comp) or item == dureza(comp)


def _voltas_atipicas(tempos: Sequence[float],
                     fracao: float = 0.02) -> Dict[int, float]:
    """Voltas fora do ritmo — pico isolado ou incidente de algumas voltas:
    {índice: segundos acima do ritmo à volta delas}.

    Uma volta com erro, batida ou tráfego fica muito acima das DUAS vizinhas
    (1:35 entre 1:26 e 1:26, na sessão real de 25/10/2026). Desgaste não: o
    pneu cai progressivamente e a volta lenta do fim do stint tem vizinha
    lenta também. O limite é uma fração do tempo de volta (2% ≈ 1,7 s numa
    volta de 1:27) — numa volta normal o desvio da pilotagem é de décimos.

    Sem a volta, o desvio padrão daquele stint saía 2,7 s em vez de 0,2 s, e
    a queda real do pneu sumia no ruído.
    """
    n = len(tempos)
    if n < 3:
        return {}
    ordenados = sorted(tempos)
    mediana = ordenados[n // 2]
    limite = fracao * mediana
    saida = {}
    # Só as voltas do meio: a última do stint, quando o pneu despenca, fica
    # muito acima da única vizinha que tem — e é justamente a que importa.
    for i in range(1, n - 1):
        excesso = tempos[i] - max(tempos[i - 1], tempos[i + 1])
        if excesso > limite:
            saida[i] = excesso
    # Voltas ruins EM SEQUÊNCIA (0.15.0): uma não está acima das duas
    # vizinhas, porque a vizinha também é ruim, e escapavam do teste acima.
    # No treino de Road Atlanta de 25/10/2026, 88,2 e 89,5 s seguidas (o
    # ritmo era 86,6 e voltou a 87,3 depois) viraram "desgaste" de +0,18
    # s/volta. O que separa incidente de desgaste: depois do incidente o
    # ritmo volta; depois de desgaste, não. A volta que fica acima do melhor
    # ritmo ANTES dela e também do melhor DEPOIS dela (por 1% da volta) é
    # incidente. Pneu caindo, pneu esquentando e tanque esvaziando nunca
    # ficam acima dos dois lados ao mesmo tempo.
    for i in range(1, n - 1):
        if i in saida:
            continue
        excesso = tempos[i] - max(min(tempos[:i]), min(tempos[i + 1:]))
        if excesso > limite / 2.0:
            saida[i] = excesso
    return saida


def modelos_das_sessoes(sessoes: Sequence[Session], forma: str = "auto",
                        formas: Optional[Dict[str, str]] = None,
                        digitadas: Optional[Sequence[Dict[str, Any]]] = None
                        ) -> Dict[str, Dict[str, Any]]:
    """Um modelo por composto rotulado, juntando os stints de várias sessões.

    De cada volta saem três números: quantas voltas o jogo de pneus já tinha
    (idade), quantos litros havia a bordo no começo da volta, e o tempo. Com
    stints de cargas de combustível diferentes o ajuste separa o desgaste do
    pneu do alívio do tanque; com um stint só ele recusa separar e diz isso.

    Várias sessões porque é assim que se treina: um treino livre com o macio,
    outro com o médio. Cada stint começa com idade zero, venha de que sessão
    vier. `formas` força a curva de um composto ("constante" para o piloto que
    sabe que o tanque esvaziando compensa o desgaste); o resto fica em `forma`.

    `digitadas` (0.17.0): stints que o piloto não gravou e digita volta a
    volta — {"pneu", "mapa", "tempos": [s, s, ...]}. Entram como um stint a
    mais daquele pneu e mapa, com idade 0, 1, 2...; não trazem combustível,
    então o pneu daquela opção fica junto com o tanque (como num stint só) e
    o consumo é o das voltas gravadas, se houver.
    """
    from . import analysis as an
    por_composto: Dict[str, List[Tuple[float, float, float]]] = {}
    extras: Dict[str, Dict[str, Any]] = {}
    # opção -> (pneu, mapa de combustível)
    partes: Dict[str, Tuple[str, int]] = {}

    for indice, sessao in enumerate(sessoes):
        for st in an.segmentar_stints(sessao):
            pneu = st["pneu"] or next((v.pneu for v in st["voltas"] if v.pneu),
                                      "")
            if not pneu:
                continue
            # Um modelo por pneu E mapa de combustível (0.16.0): o mapa muda
            # o ritmo e o consumo. Daqui em diante `pneu` é a opção ("Racing
            # Soft" no mapa 1, "Racing Soft · mapa 3"...).
            mapa = int(st.get("mapa") or 1)
            sem_mapa = not st.get("mapa")
            partes[chave_opcao(pneu, mapa)] = (pneu, mapa)
            pneu = chave_opcao(pneu, mapa)
            usadas = 0
            # Volta que o piloto tirou do relatório (batida, box, erro)
            # também não entra no ajuste: antes entrava, e uma volta de 1:35
            # no meio de 1:26 puxava a curva inteira.
            # Fora também a volta com marcação de problema, mesmo que o
            # piloto a tenha reincluído no relatório: uma volta de box de
            # 1:58 como 1ª do stint passa pela regra do pico (que só olha
            # as voltas do meio) e entorta a curva do pneu inteira.
            validas = [(k, v) for k, v in enumerate(st["voltas"])
                       if v.tempo_ms > 0 and not v.parcial and v.incluida
                       and not any(f in FLAGS_FORA_DO_MODELO for f in v.flags)]
            picos = _voltas_atipicas([v.tempo_ms / 1000.0 for _k, v in validas])
            # A idade conta TODA volta do stint: uma volta tirada do cálculo
            # (erro, tráfego) gastou o pneu do mesmo jeito.
            for j, (k, v) in enumerate(validas):
                if j in picos:
                    extras.setdefault(pneu, {"consumos": [], "stints": 0,
                                             "sessoes": set()}
                                      ).setdefault("atipicas", []).append(
                        (v.numero, v.tempo_ms / 1000.0, picos[j]))
                    continue
                f = v.canal("fuel")
                combustivel = f[0] if f else 0.0
                por_composto.setdefault(pneu, []).append(
                    (float(k), float(combustivel), v.tempo_ms / 1000.0, 1))
                gasto = (f[0] - f[-1]) if len(f) >= 2 and f[0] > f[-1] else 0.0
                d = extras.setdefault(pneu, {"consumos": [], "stints": 0,
                                             "sessoes": set()})
                if gasto > 0:
                    d["consumos"].append(gasto)
                d["sessoes"].add(indice)
                usadas += 1
            if usadas:
                extras[pneu]["stints"] += 1
                if sem_mapa:
                    extras[pneu]["sem_mapa"] = extras[pneu].get("sem_mapa", 0) + 1

    # Stints digitados pelo piloto (0.17.0), volta a volta.
    for dig in digitadas or ():
        pneu = " ".join(str(dig.get("pneu") or "").split())
        tempos_d = [float(t) for t in (dig.get("tempos") or []) if float(t) > 0]
        if not pneu or not tempos_d:
            continue
        mapa = int(dig.get("mapa") or 1)
        chave = chave_opcao(pneu, mapa)
        partes[chave] = (pneu, mapa)
        d = extras.setdefault(chave, {"consumos": [], "stints": 0,
                                      "sessoes": set()})
        picos = _voltas_atipicas(tempos_d)
        usadas = 0
        for k, t in enumerate(tempos_d):
            if k in picos:
                d.setdefault("atipicas", []).append((k + 1, t, picos[k]))
                continue
            por_composto.setdefault(chave, []).append((float(k), 0.0, t, 0))
            usadas += 1
        if usadas:
            d["stints"] += 1

    saida: Dict[str, Dict[str, Any]] = {}
    for nome, pontos in por_composto.items():
        if len(pontos) < 3:
            continue
        idades = [p[0] for p in pontos]
        combs = [p[1] for p in pontos]
        tempos = [p[2] for p in pontos]
        gravados = [p for p in pontos if p[3]]
        combs_g = [p[1] for p in gravados]
        n_digitadas = len(pontos) - len(gravados)
        composto, mapa = partes[nome]
        # a curva escolhida na tabela vale para o pneu em qualquer mapa
        pedida = (formas or {}).get(nome) or (formas or {}).get(composto) or forma
        # voltas digitadas não têm tanque: com elas, pneu e combustível
        # ficam juntos (o tanque delas seria inventado)
        m = ajustar(idades, combs, tempos, usar_combustivel=not n_digitadas,
                    forma=pedida)
        if not m:
            continue
        d = extras.get(nome, {})
        consumos = d.get("consumos") or []
        m.update({
            "composto": composto,
            "mapa": mapa,
            "forma_pedida": pedida,
            "consumo_l_volta": sum(consumos) / len(consumos) if consumos else 0.0,
            "n_voltas": len(pontos),
            "n_stints": d.get("stints", 1),
            "n_sessoes": len(d.get("sessoes") or ()),
            # (número da volta, tempo, quanto acima do ritmo à volta dela)
            "atipicas": d.get("atipicas", []),
            "voltas_s": tempos,
            "idades": idades,
            "melhor_s": min(tempos),
            # o tanque não mudou no treino (modo sem consumo de combustível)
            "combustivel_constante": ((max(combs_g) - min(combs_g)) < 0.5
                                      if combs_g else True),
            "combustivel_medio_l": sum(combs_g) / len(combs_g) if combs_g else 0.0,
            "media_s": sum(tempos) / len(tempos),
            # de onde vieram as voltas e o consumo (0.17.0): consumo medido
            # pela telemetria, desligado no treino (voltas gravadas sem o
            # tanque baixar) ou sem dado (só voltas digitadas)
            "voltas_gravadas": len(gravados),
            # stints sem o mapa marcado (considerados no mapa 1)
            "stints_sem_mapa": d.get("sem_mapa", 0),
            "voltas_digitadas": n_digitadas,
            "consumo": ("medido" if consumos else
                        "desligado" if gravados else "sem dado"),
        })
        saida[nome] = m
    return saida


def descrever_atipicas(modelos: Dict[str, Dict[str, Any]]) -> List[str]:
    """Uma frase por volta que ficou fora do ajuste por ser um pico."""
    frases = []
    for nome, m in sorted(modelos.items()):
        for numero, t, excesso in m.get("atipicas", []):
            mnt, seg = divmod(t, 60)
            frases.append(
                "%s: a volta %d (%d:%06.3f) ficou fora do cálculo — %.1f s "
                "acima do ritmo antes e depois dela, cara de erro ou "
                "incidente. Se não foi, "
                "ela é real e o seu treino tem mais oscilação do que parece; "
                "se foi, marque-a na aba Sessão." % (nome, numero, mnt, seg,
                                                      excesso))
    return frases


def modelo_manual(composto: str, tempo_s: float, consumo_l_volta: float = 0.0,
                  sigma: float = 0.0) -> Dict[str, Any]:
    """Um pneu sem treino: o tempo de volta que o piloto digitou.

    Constante — não há curva medida. A piora entra pela queda e pela vida
    informadas na `Corrida`, como num pneu treinado, e os multiplicadores do
    evento valem do mesmo jeito: o digitado conta como se fosse medido no
    treino. Sem ajuste não há incerteza de coeficiente (`inv` vazio); `sigma`
    é a oscilação volta a volta que o Monte Carlo sorteia — quem chama passa
    a do treino dos outros pneus, se houver. Sem piso de melhor volta. Conta
    como o mapa 1. (A aba não usa mais isto desde a 0.17.0: o piloto digita
    os tempos de cada volta, que entram em `modelos_das_sessoes`.)
    """
    t = float(tempo_s)
    return {
        "composto": composto, "mapa": 1, "manual": True,
        "forma": "constante", "forma_pedida": "constante", "joelho": None,
        "coef": {"base": t}, "beta": [t], "inv": None,
        "sigma": max(0.0, float(sigma)), "r2": 0.0, "aicc": float("inf"),
        "n": 0, "p": 1, "combustivel_separavel": False,
        "correlacao_idade_combustivel": 0.0, "ranking": [],
        "idade_max_treinada": 0.0,
        "consumo_l_volta": max(0.0, float(consumo_l_volta)),
        "n_voltas": 0, "n_stints": 0, "n_sessoes": 0, "atipicas": [],
        "voltas_s": [], "idades": [], "melhor_s": 0.0, "media_s": t,
    }


def modelos_da_sessao(sessao: Session,
                      forma: str = "auto") -> Dict[str, Dict[str, Any]]:
    """Os modelos de uma sessão só. Ver `modelos_das_sessoes`."""
    return modelos_das_sessoes([sessao], forma=forma)


def degradacao_por_volta(modelo: Dict[str, Any], idade: float = 0.0) -> float:
    """Quanto o pneu custa a mais entre a volta `idade` e a seguinte.

    Já limpo do efeito do combustível quando o ajuste conseguiu separar os
    dois — é a degradação do PNEU, não a curva líquida.
    """
    return (_prever_com(modelo, modelo["beta"], idade + 1.0, 0.0)
            - _prever_com(modelo, modelo["beta"], idade, 0.0))


def ganho_por_litro(modelo: Dict[str, Any]) -> float:
    """Segundos por litro a bordo. Zero quando o ajuste não pôde separar."""
    return modelo.get("coef", {}).get("combustivel", 0.0)


# ---------------------------------------------------------------------------
# 2. O regulamento da prova
# ---------------------------------------------------------------------------
MODOS_EXTRA = {
    "prova": "uma vez na prova",
    "volta": "por volta",
    "parada": "por parada",
}


def tempo_extra(nome: str, valor_s: float, modo: str = "prova",
                desvio_s: float = 0.0) -> Dict[str, Any]:
    """Um tempo que o piloto quer ponderar e que o treino não mede.

    Perda no meio do pelotão, largada ruim, safety car provável, a volta de
    saída do box no meio do tráfego: nada disso sai da telemetria de um treino
    sozinho na pista, mas quem vai correr tem uma estimativa. O `modo` diz
    quantas vezes ele conta — uma vez, em toda volta ou em cada parada — e o
    `desvio_s` é o quanto o piloto confia no próprio número: no Monte Carlo o
    valor é sorteado uma vez por corrida com esse desvio.
    """
    if modo not in MODOS_EXTRA:
        raise ValueError("modo de tempo extra desconhecido: %r" % modo)
    return {"nome": nome.strip() or "extra", "valor_s": float(valor_s),
            "modo": modo, "desvio_s": max(0.0, float(desvio_s))}


class Corrida:
    """Parâmetros da prova. Tudo que muda de corrida para corrida.

    Prova por voltas (`voltas`) ou por tempo (`duracao_s` > 0): na por tempo,
    como no GT7, a corrida acaba na primeira passagem pela linha depois que o
    relógio zera, e `voltas` não vale — quantas voltas cabem depende da
    estratégia (ver `_avaliar_por_tempo`).
    """

    def __init__(self, voltas: int = 20, **kw):
        self.voltas = voltas
        self.duracao_s = max(0.0, float(kw.get("duracao_s", 0.0) or 0.0))
        self.paradas_min = max(0, kw.get("paradas_min", 0))
        # Quantas paradas fazer é a CONTA que decide (ver `enumerar`): o
        # regulamento só dá o mínimo. `paradas_max` fica como teto opcional
        # para quem chama o motor direto; None = sem teto. Máximo abaixo do
        # mínimo é erro de digitação, não regulamento impossível: vale o mínimo.
        teto = kw.get("paradas_max")
        self.paradas_max: Optional[int] = (None if teto is None
                                           else max(self.paradas_min, int(teto)))
        # regulamento: pneus que TÊM de ser usados ao menos uma vez — o pneu
        # ("Racing Medium") ou a dureza ("Médio"), em qualquer mapa (ver
        # `cumpre`). `compostos_disponiveis`: as opções (pneu e mapa) que a
        # conta pode usar; vazio = todas.
        self.compostos_obrigatorios: List[str] = list(
            kw.get("compostos_obrigatorios", []))
        self.compostos_disponiveis: List[str] = list(
            kw.get("compostos_disponiveis", []))
        # Tempo TOTAL que cada parada custa contra uma volta sem parar:
        # entrar no pit lane, parar, trocar, abastecer, sair. É o número que
        # o piloto cronometra, e é ele que entra na conta.
        self.perda_pit_s = kw.get("perda_pit_s", 30.0)
        # o quanto uma parada varia da outra (sorteado em cada parada)
        self.variacao_pit_s = max(0.0, kw.get("variacao_pit_s", 0.5))
        # Detalhamento opcional, para quem prefere decompor a parada. Zero
        # quer dizer "já incluso na perda_pit_s".
        self.troca_pneu_s = kw.get("troca_pneu_s", 0.0)
        self.reabastece_l_por_s = kw.get("reabastece_l_por_s", 0.0)
        # carro
        self.tanque_l = kw.get("tanque_l", 100.0)
        # Com quantos litros o carro larga, quando o evento fixa (no GT7, a
        # regra "combustível inicial"). None = larga com o que o 1º stint
        # precisa, como os outros stints. Fixado, limita o 1º stint e o que
        # sobrar no tanque fica para a 1ª parada (abastece menos; se sobrar
        # mais do que o 2º stint precisa, ele larga mais pesado).
        inicial = kw.get("combustivel_inicial_l")
        self.combustivel_inicial_l: Optional[float] = (
            min(float(inicial), float(self.tanque_l)) if inicial else None)
        # Multiplicadores do evento sobre o que foi medido no TREINO (e o que
        # foi digitado, que conta como medido): consumo × multiplica os litros
        # por volta; desgaste × envelhece o pneu mais depressa — a volta k da
        # prova vale a volta k×mult do treino na curva do pneu, e a vida e a
        # queda informadas encolhem na mesma proporção. Treinou com os mesmos
        # multiplicadores da prova: 1.
        # (O "consumo na prova" digitado, da 0.15.0, saiu na 0.16.0: o
        # consumo depende da tocada e do mapa de combustível, então vem do
        # treino de cada pneu em cada mapa; a 0.17.0 tirou também a
        # propagação do efeito de um mapa de um pneu para os outros.)
        self.mult_consumo = kw.get("mult_consumo", 1.0)
        self.mult_desgaste = kw.get("mult_desgaste", 1.0)
        # Quantas voltas o tanque cheio dura, por opção (pneu · mapa), quando
        # o consumo não foi medido: treino com o consumo desligado ou só
        # voltas digitadas (0.17.0). Ausente = o tanque dura a prova toda. O
        # consumo medido sempre vale mais que isto.
        self.autonomia_voltas: Dict[str, int] = {
            c: int(n) for c, n in dict(kw.get("autonomia_voltas", {})).items()
            if n and int(n) > 0}
        # limite de vida por composto, em voltas (0 = só o combustível limita)
        self.vida_pneu: Dict[str, int] = dict(kw.get("vida_pneu", {}))
        # queda informada pelo piloto: composto -> (a partir da volta N do
        # jogo de pneus, segundos a mais por volta, acumulando)
        self.queda_pneu: Dict[str, Tuple[int, float]] = {
            c: (int(v[0]), float(v[1]))
            for c, v in dict(kw.get("queda_pneu", {})).items()}
        self.extras: List[Dict[str, Any]] = [
            e if "modo" in e and "desvio_s" in e
            else tempo_extra(e.get("nome", ""), e.get("valor_s", 0.0),
                             e.get("modo", "prova"), e.get("desvio_s", 0.0))
            for e in kw.get("extras", [])]

    @property
    def por_tempo(self) -> bool:
        return self.duracao_s > 0

    def voltas_por_tanque(self, consumo_l_volta: float) -> int:
        c = consumo_l_volta * self.mult_consumo
        if c <= 0:
            return self.voltas
        return max(1, int(self.tanque_l / c))

    def queda(self, composto: str, idade: float) -> float:
        """Segundos que a queda informada soma na volta de pneu `idade` (0 = 1ª).

        "A partir da volta 10, três décimos por volta" vira +0,3 s na volta 10,
        +0,6 s na 11 e assim por diante — perda acumulada, que é como o pneu
        cai de fato.
        """
        regra = self.queda_pneu.get(composto)
        if not regra or regra[1] == 0:
            return 0.0
        a_partir, por_volta = regra
        voltas_caindo = (idade + 1.0) - a_partir + 1.0
        return por_volta * voltas_caindo if voltas_caindo > 0 else 0.0

    def extras_total(self, n_paradas: int,
                     valores: Optional[Sequence[float]] = None) -> float:
        """Soma dos tempos extras para uma estratégia com `n_paradas`."""
        total = 0.0
        for i, e in enumerate(self.extras):
            v = valores[i] if valores is not None else e["valor_s"]
            vezes = {"prova": 1, "volta": self.voltas,
                     "parada": n_paradas}[e["modo"]]
            total += v * vezes
        return total

    def resumo(self) -> str:
        partes = ["%s de prova" % duracao_str(self.duracao_s) if self.por_tempo
                  else "%d voltas" % self.voltas]
        if self.paradas_min:
            partes.append("mínimo de %d parada(s)" % self.paradas_min)
        if self.compostos_obrigatorios:
            partes.append("obrigatório usar " +
                          " e ".join(self.compostos_obrigatorios))
        pit = "parada custa %.1f s" % self.perda_pit_s
        if self.variacao_pit_s:
            pit += " ± %.1f" % self.variacao_pit_s
        partes.append(pit)
        if self.combustivel_inicial_l is not None:
            partes.append("larga com %s L" % ("%g" % round(self.combustivel_inicial_l, 1)))
        for c, n in sorted(self.vida_pneu.items()):
            if n:
                partes.append("%s até %d voltas" % (c, n))
        for e in self.extras:
            partes.append("%s %+.1f s %s" % (e["nome"], e["valor_s"],
                                             MODOS_EXTRA[e["modo"]]))
        if self.mult_consumo != 1.0:
            partes.append("consumo ×%.1f" % self.mult_consumo)
        if self.mult_desgaste != 1.0:
            partes.append("desgaste ×%.1f" % self.mult_desgaste)
        return " · ".join(partes)


# ---------------------------------------------------------------------------
# 3. Quais estratégias existem
# ---------------------------------------------------------------------------
def _divisoes(total: int, partes: int, minimo: int = 1,
              maximos: Optional[List[int]] = None) -> List[List[int]]:
    """Todas as formas de repartir `total` voltas em `partes` stints."""
    saida: List[List[int]] = []

    def recursivo(restante: int, faltam: int, atual: List[int]):
        if faltam == 1:
            if restante >= minimo and (maximos is None
                                       or restante <= maximos[len(atual)]):
                saida.append(atual + [restante])
            return
        teto = restante - minimo * (faltam - 1)
        if maximos is not None:
            teto = min(teto, maximos[len(atual)])
        for k in range(minimo, teto + 1):
            recursivo(restante - k, faltam - 1, atual + [k])

    recursivo(total, partes, [])
    return saida


def _melhores_divisoes(ordem: Sequence[str], total: int, tetos: Sequence[int],
                       custo: Callable[[int, str, int, int], float], k: int
                       ) -> List[Tuple[float, Tuple[int, ...]]]:
    """As `k` divisões de `total` voltas entre os stints de `ordem` (um pneu
    por stint) de menor custo somado, por programação dinâmica: `custo(i,
    pneu, n, usado)` é o do stint i com n voltas, depois de `usado` voltas
    nos stints anteriores; `tetos[i]` é o máximo do stint i. Guarda as k
    melhores de cada estado, então as divisões de mesmo custo em ordem
    trocada (13+14 e 14+13) saem as duas.

    `usado` deixa o 2º stint depender do 1º (com o combustível inicial
    fixado, o que sobra dele vai para a 1ª parada) sem perder a exatidão: no
    2º stint, `usado` é exatamente as voltas do 1º."""
    s = len(ordem)
    # o que os stints de i em diante ainda aguentam, para cortar cedo
    resto = [0] * (s + 1)
    for i in range(s - 1, -1, -1):
        resto[i] = resto[i + 1] + tetos[i]
    camada: Dict[int, List[Tuple[float, Tuple[int, ...]]]] = {0: [(0.0, ())]}
    for i, c in enumerate(ordem):
        faltam = s - i - 1
        nova: Dict[int, List[Tuple[float, Tuple[int, ...]]]] = {}
        for usado, lista in camada.items():
            n_min = max(1, total - usado - resto[i + 1])
            n_max = min(tetos[i], total - usado - faltam)
            for n in range(n_min, n_max + 1):
                v_n = custo(i, c, n, usado)
                destino = nova.setdefault(usado + n, [])
                for v, div in lista:
                    destino.append((v + v_n, div + (n,)))
        for lista in nova.values():
            lista.sort(key=lambda x: x[0])
            del lista[k:]
        camada = nova
    return camada.get(total, [])


def _divisoes_com_prefixos(ordem: Sequence[str], total: int,
                           tetos: Sequence[int],
                           custo: Callable[[int, str, int, int], float], k: int,
                           memo: Dict[Tuple[str, ...], Any], total_max: int
                           ) -> List[Tuple[float, Tuple[int, ...]]]:
    """O mesmo que `_melhores_divisoes` (exatamente: mesmas divisões, mesma
    ordem), guardando em `memo` as camadas de cada PREFIXO de stints
    (0.16.0).

    A busca testa conjuntos em ordem alfabética — (macio, macio, médio),
    (macio, macio, duro)... —, e conjuntos vizinhos começam pelos mesmos
    pneus: as camadas desses stints em comum eram refeitas a cada conjunto.
    Agora são feitas uma vez. Para valer para qualquer conjunto que continue
    o prefixo, a camada guarda todo estado alcançável (até `total_max` voltas
    menos uma para o stint seguinte), não só os que este conjunto completa;
    um estado que não completa não alcança um que completa, então as listas
    dos que completam saem iguais às de antes. O último stint só fecha a
    conta: tem exatamente as voltas que faltam.

    Com mapas de combustível as opções por stint se multiplicam (pneu ×
    mapa), e a busca por conjuntos cresce junto; é o que a mantém rápida."""
    s = len(ordem)
    camada: Dict[int, List[Tuple[float, Tuple[int, ...]]]] = {0: [(0.0, ())]}
    for i in range(s - 1):
        chave = tuple(ordem[:i + 1])
        nova = memo.get(chave)
        if nova is None:
            c = ordem[i]
            nova = {}
            for usado, lista in camada.items():
                n_max = min(tetos[i], total_max - usado - 1)
                for n in range(1, n_max + 1):
                    v_n = custo(i, c, n, usado)
                    destino = nova.setdefault(usado + n, [])
                    for v, div in lista:
                        destino.append((v + v_n, div + (n,)))
            for lista in nova.values():
                lista.sort(key=lambda x: x[0])
                del lista[k:]
            memo[chave] = nova
        camada = nova
    i, c = s - 1, ordem[s - 1]
    final: List[Tuple[float, Tuple[int, ...]]] = []
    for usado, lista in camada.items():
        n = total - usado
        if 1 <= n <= tetos[i]:
            v_n = custo(i, c, n, usado)
            for v, div in lista:
                final.append((v + v_n, div + (n,)))
    final.sort(key=lambda x: x[0])
    return final[:k]


def _tetos_por_composto(corrida: Corrida, modelos: Dict[str, Dict[str, Any]],
                        compostos: Sequence[str], voltas: int) -> Dict[str, int]:
    """Quantas voltas cada composto aguenta: a vida dele (ajustada pelo
    desgaste do evento) e o tanque, nunca mais que a prova."""
    tetos: Dict[str, int] = {}
    for c in compostos:
        # vida e queda são do pneu, em qualquer mapa
        por_pneu = corrida.vida_pneu.get(composto_de(modelos, c),
                                         corrida.vida_pneu.get(c, 0))
        por_pneu = int(por_pneu / corrida.mult_desgaste) if por_pneu else 0
        consumo = _consumo(modelos[c], corrida)
        if consumo > 0:
            por_tanque = max(1, int(corrida.tanque_l / consumo))
        else:
            # consumo não medido: a autonomia que o piloto informou, ou a
            # prova toda
            por_tanque = corrida.autonomia_voltas.get(c) or voltas
        tetos[c] = max(1, min(por_pneu or voltas, por_tanque, voltas))
    return tetos


def _consumo(modelo: Dict[str, Any], corrida: Corrida) -> float:
    """Litros por volta na prova: o medido no treino daquele pneu naquele
    mapa de combustível (ou estimado pelo efeito do mapa) vezes o
    multiplicador. Toda conta de combustível passa por aqui."""
    return modelo.get("consumo_l_volta", 0.0) * corrida.mult_consumo


def _tetos_primeiro(corrida: Corrida, modelos: Dict[str, Dict[str, Any]],
                    tetos: Dict[str, int]) -> Dict[str, int]:
    """O teto do 1º stint de cada pneu: com o combustível inicial fixado, ele
    não vai além do que esses litros dão (0 = nem uma volta). Pneu sem
    consumo conhecido não tem como ser limitado pelo combustível."""
    inicial = corrida.combustivel_inicial_l
    if inicial is None:
        return dict(tetos)
    saida = {}
    for c, teto in tetos.items():
        consumo = _consumo(modelos[c], corrida)
        saida[c] = (min(teto, int(inicial / consumo + 1e-9)) if consumo > 0
                    else teto)
    return saida


PARADAS_TETO = 30          # nenhuma prova precisa de mais que isso

# ---------------------------------------------------------------------------
# Confiança no treino de cada opção (0.17.0)
# ---------------------------------------------------------------------------
# Mínimo para uma opção (pneu · mapa) entrar na conta, e o que dá confiança
# alta. Dois números, e os dois importam:
#  - voltas limpas: abaixo de 5 a curva do pneu não aparece acima do ruído
#    da pilotagem. Medido em 12/09/2026: com 5 voltas a degradação sai com
#    ±0,19 s/volta e a estratégia escolhida pode ser a errada; com 12, ±0,06.
#  - alcance: até que volta do jogo de pneus o treino foi (o stint mais
#    longo), contra o stint mais longo que a prova pode pedir daquela opção
#    (`stint_maximo`: a prova, a vida informada, o tanque). A conta não
#    extrapola mais que 3× o que viu; com 2/3 visto, a extrapolação é curta.
VOLTAS_MINIMAS = 5
VOLTAS_BOAS = 12
NIVEIS_CONFIANCA = ("insuficiente", "média", "alta")


def stint_maximo(corrida: Corrida, modelos: Dict[str, Dict[str, Any]],
                 chave: str) -> int:
    """O stint mais longo que a prova pode pedir da opção: a prova inteira,
    limitada pela vida que o piloto informou e pelo tanque (consumo medido,
    ou a autonomia informada)."""
    if corrida.por_tempo:
        disp = [c for c in (corrida.compostos_disponiveis or modelos)
                if c in modelos and modelos[c].get("media_s", 0.0) > 0]
        ref = min((modelos[c]["media_s"] for c in disp), default=90.0)
        voltas = int(math.ceil(corrida.duracao_s / max(1.0, ref))) + 1
    else:
        voltas = max(1, int(corrida.voltas))
    return _tetos_por_composto(corrida, modelos, [chave], voltas)[chave]


def confianca(modelo: Dict[str, Any], stint_max: int) -> Dict[str, Any]:
    """Quanto o treino de uma opção sustenta a conta: "insuficiente" (fica
    fora da conta), "média" ou "alta", e o que falta treinar."""
    n = int(modelo.get("n_voltas", 0) or 0)
    alcance = int(round(modelo.get("idade_max_treinada", 0.0))) + 1 if n else 0
    stint_max = max(1, int(stint_max))
    minimo = max(VOLTAS_MINIMAS, int(math.ceil(stint_max / 3.0)))
    bom = max(VOLTAS_BOAS, int(math.ceil(2.0 * stint_max / 3.0)))
    if n < VOLTAS_MINIMAS or alcance * 3 < stint_max:
        nivel = "insuficiente"
        if n < VOLTAS_MINIMAS and alcance >= minimo:
            falta = "mais %d volta(s) limpa(s)" % (VOLTAS_MINIMAS - n)
        else:
            falta = "um stint de pelo menos %d voltas (o maior tem %d)" % (
                minimo, alcance)
    elif n >= VOLTAS_BOAS and alcance * 3 >= 2 * stint_max:
        nivel, falta = "alta", ""
    else:
        nivel = "média"
        falta = ("para confiança alta, um stint de %d voltas (o maior tem %d)"
                 % (bom, alcance) if alcance < bom else
                 "para confiança alta, %d voltas limpas (tem %d)" % (bom, n))
    return {"nivel": nivel, "voltas": n, "alcance": alcance,
            "stint_max": stint_max, "minimo": minimo, "bom": bom, "falta": falta}


def confianca_das_opcoes(corrida: Corrida, modelos: Dict[str, Dict[str, Any]]
                         ) -> Dict[str, Dict[str, Any]]:
    """`confianca` de cada opção que a conta pode usar."""
    disp = [c for c in (corrida.compostos_disponiveis or modelos) if c in modelos]
    return {c: confianca(modelos[c], stint_maximo(corrida, modelos, c))
            for c in disp}


def _so_com_confianca(corrida: Corrida, modelos: Dict[str, Dict[str, Any]]
                      ) -> Tuple[Corrida, Dict[str, Dict[str, Any]], List[str]]:
    """A prova só com as opções que têm o treino mínimo, a confiança de cada
    uma e uma frase por opção que ficou de fora."""
    confi = confianca_das_opcoes(corrida, modelos)
    fora = ["%s fica fora da conta: o treino não tem o mínimo para um stint "
            "de até %d voltas — falta %s" % (c, i["stint_max"], i["falta"])
            for c, i in sorted(confi.items()) if i["nivel"] == "insuficiente"]
    filtrada = copy.copy(corrida)
    filtrada.compostos_disponiveis = sorted(
        c for c, i in confi.items() if i["nivel"] != "insuficiente")
    return filtrada, confi, fora


class Cancelado(Exception):
    """O piloto cancelou o cálculo (0.15.0)."""


def _avisar(aviso: Optional[Callable[[str], bool]], texto: str) -> None:
    """Diz em que pé está a conta; `aviso` devolvendo False cancela."""
    if aviso is not None and aviso(texto) is False:
        raise Cancelado(texto)


def enumerar(corrida: Corrida, modelos: Dict[str, Dict[str, Any]],
             por_combinacao: int = 0,
             avaliador=None,
             aviso: Optional[Callable[[str], bool]] = None,
             _cache: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    """Estratégias viáveis: quantas paradas, os pneus e as voltas de cada
    stint.

    Viável quer dizer que cada stint cabe no que o pneu aguenta e no que o
    tanque leva, e que o regulamento foi respeitado (paradas e pneus
    obrigatórios). **Quantas paradas fazer é a conta que decide**: começa no
    mínimo do regulamento e sobe enquanto o melhor tempo com uma parada a
    mais ainda pode melhorar — para quando duas contagens seguidas ficam
    piores que a melhor já vista (o tempo contra o número de paradas desce
    até o ponto certo e depois sobe: cada parada custa o mesmo e rende cada
    vez menos). `corrida.paradas_max`, se vier, é um teto.

    A ordem dos stints não muda o tempo: cada um sai com o combustível dele e
    a parada custa o mesmo antes de qualquer um. Então a busca é por CONJUNTO
    de pneus (macio, macio, médio — não as 3 ordens), e as voltas de cada
    stint saem de `_melhores_divisoes`, por programação dinâmica. Testar todas
    as divisões de todas as sequências — o que se fazia até a 0.11.0, com o
    piloto dando o máximo de paradas — passa de 400 milhões de casos com 5
    paradas e 3 pneus numa prova de 40 voltas. A exceção é o combustível
    inicial fixado (0.14.0): aí o 1º stint larga com aqueles litros e não com
    o que precisa, então cada pneu do conjunto é testado abrindo a prova, e o
    que o 1º stint deixa no tanque entra no custo do 2º (exato: no 2º stint
    a programação dinâmica sabe quantas voltas o 1º fez).

    Guarda as `por_combinacao` melhores divisões de cada conjunto (3 se vier
    0), pelo tempo sem sorteio. O corte é por combinação e não global de
    propósito: um teto global cortava a lista no meio da enumeração e o que
    sobrava eram só as primeiras combinações — todas do mesmo composto. A
    "melhor estratégia" passava a ser um artefato da ordem do laço.
    (`avaliador` não é mais usado: a própria busca ordena pelo tempo.)

    `_cache` (uso interno): tabelas e camadas que valem entre chamadas com
    a mesma prova e só outro número de voltas — a prova por tempo chama
    esta função uma vez para cada número de voltas plausível (0.16.0).
    """
    compostos = [c for c in (corrida.compostos_disponiveis or modelos.keys())
                 if c in modelos]
    N = corrida.voltas
    if not compostos or N < 1:
        return []
    k = por_combinacao or 3
    # o que cada opção atende do regulamento ("Médio" vale em qualquer mapa)
    obrig = corrida.compostos_obrigatorios
    atende = {c: {item for item in obrig if cumpre(modelos, c, item)}
              for c in compostos}
    tetos = _tetos_por_composto(corrida, modelos, compostos, N)
    inicial = corrida.combustivel_inicial_l
    tetos0 = _tetos_primeiro(corrida, modelos, tetos)
    cache = _cache if _cache is not None else {}
    if not cache or cache.get("k") != k or N > cache["total_max"]:
        cache.clear()
        tetos_m = _tetos_por_composto(corrida, modelos, compostos, N)
        cache.update({"tabelas": _Tabelas(corrida, modelos, N), "pits": {},
                      "memo": {}, "total_max": N, "k": k, "tetos": tetos_m,
                      "tetos0": _tetos_primeiro(corrida, modelos, tetos_m)})
    tabelas, pits, memo = cache["tabelas"], cache["pits"], cache["memo"]

    def custo_de(primeiro: str) -> Callable[[int, str, int, int], float]:
        """O custo de cada stint quando `primeiro` abre a prova. Sem
        combustível inicial fixado, quem abre não importa (ver acima)."""
        consumo0 = _consumo(modelos[primeiro], corrida)

        def custo(i: int, c: str, n: int, usado: int) -> float:
            if i == 0:
                return (tabelas.soma(c, n) if inicial is None
                        else tabelas.soma(c, n, bordo=inicial))
            if i == 1 and inicial is not None:
                # o que o 1º stint deixou no tanque: abastece menos e, se
                # passar do que este stint precisa, ele sai mais pesado
                sobra = max(0.0, inicial - consumo0 * usado)
                precisa = _combustivel_do_stint(modelos[c], corrida, n)
                t = (tabelas.soma(c, n, bordo=min(corrida.tanque_l, sobra))
                     if sobra > precisa else tabelas.soma(c, n))
                return t + _tempo_pit(corrida, max(0.0, precisa - sobra))
            chave = (c, n)
            if chave not in pits:
                pits[chave] = _tempo_pit(corrida, _combustivel_do_stint(
                    modelos[c], corrida, n))
            return tabelas.soma(c, n) + pits[chave]
        return custo

    teto_paradas = min(N - 1, PARADAS_TETO if corrida.paradas_max is None
                       else corrida.paradas_max)
    candidatas: List[Dict[str, Any]] = []
    melhor = float("inf")
    piores_seguidos = 0
    for paradas in range(corrida.paradas_min, teto_paradas + 1):
        _avisar(aviso, "testando %d parada(s)" % paradas)
        n_stints = paradas + 1
        extras = corrida.extras_total(paradas)
        melhor_aqui = float("inf")
        for conjunto in itertools.combinations_with_replacement(compostos, n_stints):
            if obrig and not all(any(item in atende[c] for c in conjunto)
                                 for item in obrig):
                continue
            # Com o combustível inicial fixado, o 1º stint é diferente dos
            # outros (larga com aqueles litros, não com o que precisa), então
            # importa qual pneu abre a prova: cada pneu do conjunto tem a vez.
            # Os stints seguintes continuam sem ordem.
            primeiros = (sorted(set(conjunto)) if inicial is not None
                         else [conjunto[0]])
            for primeiro in primeiros:
                resto = list(conjunto)
                resto.remove(primeiro)
                ordem = [primeiro] + resto
                tetos_pos = [tetos0[primeiro]] + [tetos[c] for c in resto]
                if tetos_pos[0] < 1 or sum(tetos_pos) < N:
                    continue
                # as camadas guardadas valem para qualquer número de voltas
                # até `total_max`: os tetos delas não são cortados em N (ver
                # `_divisoes_com_prefixos`)
                tetos_memo = ([cache["tetos0"][primeiro]]
                              + [cache["tetos"][c] for c in resto])
                for valor, divisao in _divisoes_com_prefixos(
                        ordem, N, tetos_memo, custo_de(primeiro), k, memo,
                        cache["total_max"]):
                    candidatas.append({"stints": list(zip(ordem, divisao)),
                                       "paradas": paradas})
                    melhor_aqui = min(melhor_aqui, valor + extras)
        if corrida.paradas_max is not None:
            continue
        if melhor_aqui < melhor - 1e-9:
            melhor, piores_seguidos = melhor_aqui, 0
        elif melhor < float("inf"):
            piores_seguidos += 1
            if piores_seguidos >= 2:
                break
    return candidatas


# ---------------------------------------------------------------------------
# 4. Quanto tempo cada uma leva
# ---------------------------------------------------------------------------
def _tempo_pit(corrida: Corrida, litros: float) -> float:
    """Perda de uma parada. Abastecer e trocar pneu correm em paralelo."""
    reabastecer = (litros / corrida.reabastece_l_por_s
                   if corrida.reabastece_l_por_s > 0 else 0.0)
    return corrida.perda_pit_s + max(corrida.troca_pneu_s, reabastecer)


def _combustivel_do_stint(modelo: Dict[str, Any], corrida: Corrida,
                          voltas: int) -> float:
    """Litros embarcados para o stint, com uma volta de sobra."""
    consumo = _consumo(modelo, corrida)
    return min(corrida.tanque_l, consumo * (voltas + 1))


def _bordo_na_largada(modelo: Dict[str, Any], corrida: Corrida, voltas: int,
                      i: int, sobra: Optional[float]) -> float:
    """Litros a bordo quando o stint `i` começa. O 1º, com o combustível
    inicial fixado, larga com ele; o 2º larga com o que precisa ou com o que
    o 1º deixou, o que for maior (não se tira combustível na parada)."""
    if i == 0 and corrida.combustivel_inicial_l is not None:
        return corrida.combustivel_inicial_l
    precisa = _combustivel_do_stint(modelo, corrida, voltas)
    if sobra is not None and sobra > precisa:
        return min(corrida.tanque_l, sobra)
    return precisa


def _litros_da_parada(modelo: Dict[str, Any], corrida: Corrida, voltas: int,
                      sobra: Optional[float]) -> float:
    """Quanto se abastece na parada antes do stint: o que ele precisa, menos
    o que sobrou no tanque do 1º stint quando o combustível inicial é fixo."""
    precisa = _combustivel_do_stint(modelo, corrida, voltas)
    return max(0.0, precisa - sobra) if sobra is not None else precisa


class _Tabelas:
    """Tempos médios de volta de cada stint possível, calculados uma vez:
    (pneu, voltas para as quais leva combustível) → soma acumulada das
    voltas. A busca de `enumerar` pede o tempo de cada (pneu, voltas)
    milhares de vezes; volta a volta, levaria segundos."""

    def __init__(self, corrida: Corrida, modelos: Dict[str, Dict[str, Any]],
                 voltas_max: int):
        self.corrida, self.modelos, self.voltas_max = corrida, modelos, voltas_max
        # chave -> [soma acumulada, combustível a bordo na volta seguinte];
        # estendida só até onde a busca pede (0.16.0: antes ia sempre até a
        # última volta da prova, para cada stint possível)
        self._acum: Dict[Any, List[Any]] = {}

    def _estender(self, chave: Any, composto: str, bordo: float, n: int
                  ) -> List[float]:
        item = self._acum.get(chave)
        if item is None:
            item = self._acum[chave] = [[0.0], bordo]
        acum = item[0]
        if len(acum) <= n:
            m, c = self.modelos[composto], self.corrida
            consumo = _consumo(m, c)
            piso = m.get("melhor_s", 0.0) * 0.99
            bordo = item[1]
            soma = acum[-1]
            for k in range(len(acum) - 1, n):
                idade = k * c.mult_desgaste
                t = (_prever_com(m, m["beta"], idade, bordo)
                     + c.queda(m.get("composto") or composto, idade))
                soma += max(t, piso) if piso > 0 else t
                acum.append(soma)
                bordo = max(0.0, bordo - consumo)
            item[1] = bordo
        return acum

    def acumulado(self, composto: str, n_combustivel: int,
                  bordo: Optional[float] = None) -> List[float]:
        """Soma acumulada das voltas do stint, até a última volta da prova.
        `bordo`: os litros na largada do stint, quando não são os que ele
        precisa (o combustível inicial fixado, ou o que sobrou dele)."""
        return self._lista(composto, n_combustivel, bordo, self.voltas_max)

    def soma(self, composto: str, n: int, bordo: Optional[float] = None) -> float:
        """Tempo das `n` voltas de um stint que leva combustível para elas
        (ou larga com `bordo`) — o que a busca pede de cada stint."""
        return self._lista(composto, n, bordo, n)[n]

    def _lista(self, composto: str, n_combustivel: int,
               bordo: Optional[float], ate: int) -> List[float]:
        if bordo is None:
            chave: Any = (composto, n_combustivel)
            inicio = _combustivel_do_stint(self.modelos[composto], self.corrida,
                                           n_combustivel)
        else:
            chave = (composto, "bordo", round(bordo, 6))
            inicio = bordo
        return self._estender(chave, composto, inicio, ate)


class _Plano:
    """O que não muda entre os sorteios de uma estratégia: o combustível a
    bordo em cada volta de cada stint e, dele, a linha de projeto, a borda
    da extrapolação e a queda informada de cada volta; e o custo de cada
    parada antes da variação sorteada (0.16.0).

    O Monte Carlo corre a mesma estratégia milhares de vezes, e montar isso
    volta a volta em cada sorteio era a maior parte do tempo do cálculo
    (7,2 de 12 s numa prova de 90 min). As contas são as de `_prever_com`,
    na mesma ordem: o resultado sai idêntico. `tempo`: prova por tempo — o
    último stint leva combustível para `combustivel_ultimo` voltas e vai
    até o fim, então as linhas dele são montadas conforme a prova anda."""

    def __init__(self, estrategia: Dict[str, Any], corrida: Corrida,
                 modelos: Dict[str, Dict[str, Any]], tempo: bool = False):
        self.corrida, self.modelos = corrida, modelos
        self.stints = estrategia["stints"]
        n_st = len(self.stints)
        self._linhas: List[List[Tuple[List[float], Optional[List[float]], float]]] = [
            [] for _ in range(n_st)]
        self._bordo: List[float] = []     # a bordo na próxima linha a montar
        self.pits: List[float] = []       # cada parada, antes do sorteio
        sobra: Optional[float] = None
        for i, (composto, planejadas) in enumerate(self.stints):
            ultimo = i == n_st - 1
            m = modelos[composto]
            litros_para = (estrategia.get("combustivel_ultimo", planejadas)
                           if tempo and ultimo else planejadas)
            bordo = _bordo_na_largada(m, corrida, litros_para, i, sobra)
            self._bordo.append(bordo)
            sobra = None
            if i == 0 and corrida.combustivel_inicial_l is not None:
                consumo = _consumo(m, corrida)
                for _k in range(planejadas):
                    bordo = max(0.0, bordo - consumo)
                sobra = bordo
            if not ultimo:
                prox, prox_n = self.stints[i + 1]
                prox_litros = (estrategia.get("combustivel_ultimo", prox_n)
                               if tempo and i + 1 == n_st - 1 else prox_n)
                self.pits.append(_tempo_pit(corrida, _litros_da_parada(
                    modelos[prox], corrida, prox_litros, sobra)))

    def linhas(self, i: int, n: int
               ) -> List[Tuple[List[float], Optional[List[float]], float]]:
        """As linhas das `n` primeiras voltas do stint `i` (ou mais)."""
        lst = self._linhas[i]
        if len(lst) < n:
            composto = self.stints[i][0]
            m, c = self.modelos[composto], self.corrida
            consumo = _consumo(m, c)
            bordo = self._bordo[i]
            for k in range(len(lst), n):
                idade = k * c.mult_desgaste
                k_max = m.get("idade_max_treinada", idade)
                lst.append((_linha_projeto(m, idade, bordo),
                            _linha_projeto(m, k_max, bordo) if idade > k_max else None,
                            c.queda(m.get("composto") or composto, idade)))
                bordo = max(0.0, bordo - consumo)
            self._bordo[i] = bordo
        return lst


def _simular(estrategia: Dict[str, Any], corrida: Corrida,
             modelos: Dict[str, Dict[str, Any]],
             betas: Optional[Dict[str, List[float]]] = None,
             r: Optional[random.Random] = None,
             extras: Optional[Sequence[float]] = None,
             detalhe: Optional[Dict[str, Any]] = None,
             plano: Optional[_Plano] = None) -> float:
    """Uma corrida do começo ao fim.

    O combustível a bordo entra volta a volta, não como média: é o que faz um
    stint curto ser genuinamente mais rápido que um longo, e é por isso que a
    conta de estratégia não se resolve só com a degradação do pneu.

    `r` liga a oscilação de execução: o desvio volta a volta da pilotagem e a
    variação de cada parada. `extras` são os valores sorteados dos tempos
    extras nesta corrida (None = os valores informados). `detalhe`, se vier,
    recebe a decomposição do tempo. `plano` (ver `_Plano`): o que não muda
    entre sorteios, montado uma vez pelo Monte Carlo.
    """
    if plano is None:
        plano = _Plano(estrategia, corrida, modelos)
    voltas_s, pits = 0.0, []
    stints = estrategia["stints"]
    for i, (composto, voltas) in enumerate(stints):
        m = modelos[composto]
        beta = (betas or {}).get(composto) or m["beta"]
        piso = m.get("melhor_s", 0.0) * 0.99
        sigma = m.get("sigma", 0.0)
        ruido = r is not None and sigma > 0
        linhas = plano.linhas(i, voltas)
        for j in range(voltas):
            x, borda, queda = linhas[j]
            # = _prever_com(...) + queda, com as mesmas contas na mesma ordem
            t = sum(map(_mul, beta, x))
            if borda is not None:
                t = max(t, sum(map(_mul, beta, borda)))
            t = t + queda
            if ruido:
                t += r.gauss(0.0, sigma)
            voltas_s += max(t, piso) if piso > 0 else t
        if i < len(stints) - 1:
            p = plano.pits[i]
            if r is not None and corrida.variacao_pit_s > 0:
                p = max(0.0, p + r.gauss(0.0, corrida.variacao_pit_s))
            pits.append(p)
    extras_s = corrida.extras_total(len(stints) - 1, extras)
    if detalhe is not None:
        detalhe.update({"voltas_s": voltas_s, "paradas_s": pits,
                        "tempo_pit_total_s": sum(pits), "extras_s": extras_s})
    return voltas_s + sum(pits) + extras_s


def tempo_determinista(estrategia: Dict[str, Any], corrida: Corrida,
                       modelos: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Tempo total usando só as médias. Peneira antes do sorteio."""
    detalhe: Dict[str, Any] = {}
    detalhe["tempo_s"] = _simular(estrategia, corrida, modelos, detalhe=detalhe)
    return detalhe


def _na_ordem(estrategia: Dict[str, Any]) -> List[str]:
    """Os pneus da estratégia, sem repetir, na ordem dos stints.

    É a ordem em que os coeficientes são sorteados. Era um `set`, cuja
    ordem muda a cada vez que o programa abre (o Python embaralha o hash de
    texto por processo): a mesma conta, com a mesma semente, dava 3994,121 s
    numa abertura e 3994,136 noutra (achado em 16/11/2026)."""
    return list(dict.fromkeys(c for c, _n in estrategia["stints"]))


def _sortear_extras(corrida: Corrida, r: random.Random) -> List[float]:
    """Um valor para cada tempo extra, tirado da confiança do piloto nele."""
    return [r.gauss(e["valor_s"], e["desvio_s"]) if e["desvio_s"] > 0
            else e["valor_s"] for e in corrida.extras]


def monte_carlo(estrategia: Dict[str, Any], corrida: Corrida,
                modelos: Dict[str, Dict[str, Any]], n: int = 2000,
                rnd: Optional[random.Random] = None,
                incluir_pilotagem: bool = True) -> Dict[str, Any]:
    """Sorteia `n` corridas e devolve a distribuição do tempo total.

    Três fontes de incerteza, e elas não são a mesma coisa:

    - **o ajuste**: a curva foi estimada de poucas voltas, e esse erro vale
      para a corrida inteira. Sorteado uma vez por corrida, em bloco.
    - **os tempos extras**: a estimativa do piloto, com o desvio que ele deu.
      Também uma vez por corrida — é um número só, certo ou errado na prova
      toda.
    - **a execução**: o desvio volta a volta da pilotagem e a variação de cada
      parada. Some ao longo da prova mas em boa parte se cancela, porque uma
      volta ruim é compensada por uma boa.

    A execução entra por padrão: a pergunta é quanto a prova vai levar, e ela
    vai oscilar. `incluir_pilotagem=False` tira essa parte e responde outra
    pergunta — se o treino, sozinho, sustenta a escolha.
    """
    r = rnd or random.Random(20260912)
    compostos = _na_ordem(estrategia)
    plano = _Plano(estrategia, corrida, modelos)
    fatores = {c: _fator_sorteio(modelos[c]) for c in compostos}
    tempos = []
    for _ in range(n):
        betas = {c: _sortear_com(modelos[c].get("beta") or [], fatores[c], r)
                 for c in compostos}
        tempos.append(_simular(estrategia, corrida, modelos, betas,
                               r if incluir_pilotagem else None,
                               _sortear_extras(corrida, r), plano=plano))

    brutas = list(tempos)
    tempos = sorted(tempos)

    def pct(q):
        return tempos[max(0, min(len(tempos) - 1, int(q * (len(tempos) - 1))))]

    media = sum(tempos) / len(tempos)
    desvio = _desvio(tempos)
    return {
        "brutas": brutas,
        "media_s": media,
        "mediana_s": pct(0.50),
        "p05_s": pct(0.05),
        "p10_s": pct(0.10),
        "p90_s": pct(0.90),
        "p95_s": pct(0.95),
        "desvio_s": desvio,
        "erro_pct": 100.0 * desvio / media if media else 0.0,
        "faixa_pct": 100.0 * (pct(0.90) - pct(0.10)) / media if media else 0.0,
        "amostras": tempos,
    }


def _desvio(v: Sequence[float]) -> float:
    n = len(v)
    if n < 2:
        return 0.0
    m = sum(v) / n
    return math.sqrt(sum((x - m) ** 2 for x in v) / (n - 1))


def avaliar(corrida: Corrida, modelos: Dict[str, Dict[str, Any]],
            finalistas: int = 8, n_mc: int = 2000,
            semente: int = 20260912,
            incluir_pilotagem: bool = True,
            aviso: Optional[Callable[[str], bool]] = None,
            exigir_confianca: bool = False) -> Dict[str, Any]:
    """Enumera, peneira pela média e sorteia as finalistas.

    `aviso(texto)` (opcional) é chamado a cada etapa — quantas paradas está
    testando, que finalista está sorteando —; devolvendo False, o cálculo
    para com `Cancelado` (0.15.0).

    `exigir_confianca` (0.17.0; a aba sempre pede): opção sem o treino mínimo
    (`confianca`) fica fora da conta, e o resultado diz o que falta treinar.
    """
    if not modelos:
        return {"erro": "nenhum pneu: rotule os stints do treino ou digite "
                        "as voltas de um pneu"}
    confi: Dict[str, Dict[str, Any]] = {}
    fora: List[str] = []
    if exigir_confianca:
        corrida, confi, fora = _so_com_confianca(corrida, modelos)
        if not corrida.compostos_disponiveis:
            obrig = list(corrida.compostos_obrigatorios)
            return {"erro": "nenhum pneu com o treino mínimo para esta prova%s. "
                            % (" (e o regulamento obriga a usar %s)"
                               % " e ".join(obrig) if obrig else "")
                            + " ".join(f + "." for f in fora),
                    "confianca": confi}
    if corrida.por_tempo:
        res = _avaliar_por_tempo(corrida, modelos, finalistas, n_mc, semente,
                                 incluir_pilotagem, aviso)
        return _com_confianca(res, confi, fora)
    return _com_confianca(_avaliar_por_voltas(corrida, modelos, finalistas, n_mc,
                                              semente, incluir_pilotagem, aviso),
                          confi, fora)


def _com_confianca(res: Dict[str, Any], confi: Dict[str, Dict[str, Any]],
                   fora: List[str]) -> Dict[str, Any]:
    """Põe no resultado a confiança de cada opção e o que ficou de fora."""
    if not confi:
        return res
    res["confianca"] = confi
    if "erro" in res:
        if fora:
            res["erro"] += " " + " ".join(f + "." for f in fora)
        return res
    res["avisos"] = list(fora) + list(res.get("avisos", []))
    usados = {c for c, _n in res["melhor"]["stints"]}
    for c in sorted(usados):
        i = confi.get(c)
        if i and i["nivel"] == "média":
            res["notas"].append("%s: confiança média no treino — %s."
                                % (c, i["falta"]))
    return res


def _avaliar_por_voltas(corrida: Corrida, modelos: Dict[str, Dict[str, Any]],
                        finalistas: int, n_mc: int, semente: int,
                        incluir_pilotagem: bool,
                        aviso: Optional[Callable[[str], bool]] = None
                        ) -> Dict[str, Any]:
    """`avaliar` para a prova por voltas."""
    sem_treino = _obrigatorios_sem_treino(corrida, modelos)
    if sem_treino:
        return {"erro": "o regulamento obriga a usar %s, mas não há treino "
                        "dele que a conta possa usar: sem voltas rotuladas nas "
                        "sessões escolhidas nem digitadas, fora dos pneus e "
                        "mapas considerados, ou sem o treino mínimo"
                        % " e ".join(sem_treino)}
    if corrida.paradas_min + 1 > corrida.voltas:
        return {"erro": "%d parada(s) obrigatória(s) não cabem em %d volta(s)"
                        % (corrida.paradas_min, corrida.voltas)}

    candidatas = enumerar(corrida, modelos, por_combinacao=3, aviso=aviso)
    if not candidatas:
        return {"erro": "nenhuma estratégia atende ao regulamento e ao que "
                        "pneu e tanque aguentam — confira a vida máxima dos "
                        "pneus, o tanque, o combustível inicial e as paradas "
                        "obrigatórias"}

    for c in candidatas:
        c["determinista"] = tempo_determinista(c, corrida, modelos)
    candidatas.sort(key=lambda c: c["determinista"]["tempo_s"])

    escolhidas = _escolher_finalistas(candidatas, finalistas)
    r = random.Random(semente)
    for i, c in enumerate(escolhidas, start=1):
        _avisar(aviso, "Monte Carlo: finalista %d de %d" % (i, len(escolhidas)))
        c["mc"] = monte_carlo(c, corrida, modelos, n_mc, r, incluir_pilotagem)

    escolhidas.sort(key=lambda c: c["mc"]["media_s"])
    melhor = escolhidas[0]
    base = melhor["mc"]["brutas"]
    for c in escolhidas:
        outras = c["mc"]["brutas"]
        pares = min(len(base), len(outras))
        vitorias = sum(1 for i in range(pares) if outras[i] < base[i])
        c["prob_melhor"] = 100.0 * vitorias / pares if pares else 0.0
        c["delta_s"] = c["mc"]["media_s"] - melhor["mc"]["media_s"]

    avisos, notas = _avisos_do_treino(melhor, modelos, corrida)
    if len(escolhidas) > 1 and escolhidas[1]["prob_melhor"] > 35.0:
        avisos.append("as duas primeiras são estatisticamente empatadas (a "
                      "segunda vence em %.0f%% dos sorteios): escolha pela "
                      "que for mais fácil de executar"
                      % escolhidas[1]["prob_melhor"])

    _reg.info("estrategia: %s | %d candidatas | melhor %s em %s (p5-p95 "
              "%.1f-%.1f s)", corrida.resumo(), len(candidatas),
              descrever(melhor), tempo_str(melhor["mc"]["media_s"]),
              melhor["mc"]["p05_s"], melhor["mc"]["p95_s"])
    return {
        "corrida": corrida,
        "modelos": modelos,
        "n_candidatas": len(candidatas),
        "paradas_testadas": _paradas_testadas(candidatas),
        "finalistas": escolhidas,
        "melhor": melhor,
        "avisos": avisos,
        "notas": notas,
    }


def _obrigatorios_sem_treino(corrida: Corrida, modelos: Dict[str, Dict[str, Any]]
                             ) -> List[str]:
    """Os pneus obrigatórios que nenhuma opção permitida atende."""
    disp = [c for c in (corrida.compostos_disponiveis or modelos) if c in modelos]
    return [item for item in corrida.compostos_obrigatorios
            if not any(cumpre(modelos, c, item) for c in disp)]


def _escolher_finalistas(candidatas: Sequence[Dict[str, Any]], n: int,
                         por_conjunto: int = 2) -> List[Dict[str, Any]]:
    """As `n` melhores, já ordenadas, com no máximo `por_conjunto` de cada
    conjunto de pneus e número de paradas. Sem esse limite, as finalistas
    viravam permutações da mesma estratégia (12+12+13 e 12+13+12...) e a
    comparação não mostrava a alternativa com uma parada a mais ou com outro
    pneu. Duas por conjunto mantêm o espelho (13+14 e 14+13), que diz o
    quanto a ordem de uma mesma estratégia pesa: nada."""
    escolhidas: List[Dict[str, Any]] = []
    contagem: Dict[Any, int] = {}
    for c in candidatas:
        chave = (tuple(sorted(p for p, _n in c["stints"])), c["paradas"])
        if contagem.get(chave, 0) >= por_conjunto:
            continue
        contagem[chave] = contagem.get(chave, 0) + 1
        escolhidas.append(c)
        if len(escolhidas) >= max(1, n):
            break
    return escolhidas


def _paradas_testadas(candidatas: Sequence[Dict[str, Any]]) -> Tuple[int, int]:
    """De quantas a quantas paradas a busca olhou (ela decide onde parar)."""
    ps = [c["paradas"] for c in candidatas]
    return (min(ps), max(ps)) if ps else (0, 0)


def _avisos_do_treino(melhor: Dict[str, Any], modelos: Dict[str, Dict[str, Any]],
                      corrida: Optional[Corrida] = None
                      ) -> Tuple[List[str], List[str]]:
    """O que o treino não sustenta na estratégia vencedora (avisos) e o que
    a conta supõe (notas). Vale para prova por voltas e por tempo."""
    # até onde cada composto foi realmente treinado, contra o que a
    # estratégia vencedora pede dele
    avisos = []
    maior_stint: Dict[str, int] = {}
    for comp, n_v in melhor["stints"]:
        maior_stint[comp] = max(maior_stint.get(comp, 0), n_v)
    for nome, n_v in sorted(maior_stint.items()):
        m = modelos[nome]
        if m.get("manual"):
            continue                  # digitado: não há treino para extrapolar
        treinado = m.get("idade_max_treinada", 0) + 1
        if n_v > treinado * 1.5:
            e_fim = erro_previsao(m, n_v - 1, 0.0)
            avisos.append(
                "%s: o treino foi até a volta %d do jogo de pneus e a "
                "estratégia pede %d — a previsão da última volta já tem "
                "±%.2f s só de extrapolação"
                % (nome, treinado, n_v, e_fim))
    notas = descrever_atipicas(modelos)
    autonomia = corrida.autonomia_voltas if corrida is not None else {}
    for nome, m in sorted(modelos.items()):
        if m.get("voltas_digitadas"):
            notas.append(
                "%s: %d volta(s) digitada(s)%s — sem tanque nelas, a curva traz "
                "pneu e combustível juntos."
                % (nome, m["voltas_digitadas"],
                   " somadas a %d gravada(s)" % m["voltas_gravadas"]
                   if m.get("voltas_gravadas") else ""))
        if m.get("manual"):
            notas.append(
                "%s: tempo digitado (%s), sem treino — constante na prova; a "
                "piora vem só da queda e da vida que você informou, e o "
                "consumo é %s. %s"
                % (nome, tempo_str(m["media_s"]),
                   ("%.2f L/volta, o do treino dos outros pneus"
                    % m["consumo_l_volta"])
                   if m.get("consumo_l_volta", 0.0) > 0 else "desconhecido "
                   "(o tanque não limita este pneu)",
                   ("Oscilação volta a volta de ±%.2f s, a do treino dos "
                    "outros pneus." % m["sigma"]) if m.get("sigma", 0.0) > 0
                   else "Sem oscilação medida: a faixa do Monte Carlo sai "
                        "estreita demais para este pneu."))
            continue
        sem_consumo = m.get("consumo_l_volta", 0.0) <= 0
        if sem_consumo:
            # Treino num modo sem consumo (o tanque fica em 100 L), ou só
            # voltas digitadas: a conta não sabe quanto o tanque dura. Vale a
            # autonomia que o piloto informar; sem ela, a prova toda (0.17.0).
            if autonomia.get(nome):
                notas.append(
                    "%s: consumo não medido (%s); vale a autonomia informada, "
                    "%d volta(s) por tanque."
                    % (nome, "desligado no treino"
                       if m.get("consumo") == "desligado" else "voltas digitadas",
                       autonomia[nome]))
            else:
                avisos.append(
                    "%s: o combustível não baixou no treino (%s) — a conta "
                    "supõe que o tanque dura a prova toda. Se não durar, "
                    "informe quantas voltas ele dura, ou treine com o "
                    "consumo ligado no mapa que pretende usar."
                    % (nome, "consumo desligado" if m.get("consumo") == "desligado"
                       else "só voltas digitadas"))
        if not m.get("combustivel_separavel"):
            if m.get("n_stints", 1) >= 2 and m.get("combustivel_constante"):
                if not sem_consumo:
                    avisos.append(
                        "%s: o tanque não variou entre os stints de treino, "
                        "então o efeito do pneu e o do combustível continuam "
                        "juntos." % nome)
            elif m.get("n_stints", 1) >= 2:
                avisos.append(
                    "%s: os stints têm cargas de combustível parecidas "
                    "(correlação %.3f entre idade do pneu e tanque), então o "
                    "efeito do pneu e o do combustível continuam juntos."
                    % (nome, m.get("correlacao_idade_combustivel", 0.0)))
            else:
                # Um stint só não é erro: o tempo medido já traz pneu e
                # tanque juntos, que é o que o piloto vê na pista. Só vale
                # lembrar o que isso supõe.
                notas.append(
                    "%s: um stint de treino — os tempos trazem pneu e "
                    "combustível juntos, como foram medidos. A conta supõe "
                    "que o tanque na prova se comporta como no treino."
                    % nome)
        if m.get("n_voltas", 0) < 4:
            avisos.append("%s: só %d volta(s) de treino"
                          % (nome, m.get("n_voltas", 0)))
    # Treino num mapa só: a conta não tem como pesar economizar combustível
    # com outro mapa. Só vale dizer quando há parada (é ela que se economiza).
    mapas = {int(m.get("mapa") or 1) for m in modelos.values()
             if not m.get("manual")}
    if (len(mapas) == 1 and melhor.get("paradas", 0) > 0
            and any(m.get("consumo_l_volta", 0.0) > 0 for m in modelos.values())):
        notas.append(
            "Todo o treino foi no mapa de combustível %d. Para a conta pesar "
            "economizar combustível com outro mapa (às vezes poupa uma "
            "parada), treine o pneu nesse mapa — o efeito do mapa é de cada "
            "pneu, a conta não o leva de um pneu para outro — e marque o mapa "
            "em Sessão → \"Pneus / stints...\" (ou digite as voltas)."
            % mapas.pop())
    inicial = corrida.combustivel_inicial_l if corrida is not None else None
    if inicial is not None:
        primeiro, n1 = melhor["stints"][0]
        consumo = _consumo(modelos[primeiro], corrida)
        if consumo > 0:
            notas.append(
                "Larga com %s L: dá %d volta(s) de %s (%.2f L/volta na prova) "
                "antes da 1ª parada; a melhor estratégia faz %d, e o que "
                "sobra no tanque desconta do abastecimento da 1ª parada."
                % ("%g" % round(inicial, 1), int(inicial / consumo + 1e-9),
                   primeiro, consumo, n1))
        sem = sorted(n for n, m in modelos.items()
                     if m.get("consumo_l_volta", 0.0) <= 0
                     and not autonomia.get(n))
        if sem:
            avisos.append(
                "sem consumo conhecido para %s: o combustível inicial e o "
                "tanque não limitam esse pneu" % ", ".join(sem))
    return avisos, notas


def descrever(estrategia: Dict[str, Any]) -> str:
    """'12 Racing Medium → 8 Racing Soft' e por aí."""
    com_mapa = usa_mapas(estrategia)
    return " → ".join("%d %s" % (n, rotulo_opcao(c, com_mapa))
                      for c, n in estrategia["stints"])


def usa_mapas(estrategia: Dict[str, Any]) -> bool:
    """A estratégia tem stint em mapa de combustível que não é o 1."""
    return any(" · mapa " in c for c, _n in estrategia["stints"])


def rotulo_opcao(chave: str, com_mapa: bool) -> str:
    """O nome da opção para mostrar: numa estratégia que usa outros mapas,
    o stint do mapa 1 também diz o mapa ("Racing Soft · mapa 1")."""
    return chave + " · mapa 1" if com_mapa and " · mapa " not in chave else chave


def tempo_str(s: float) -> str:
    h, resto = divmod(int(s), 3600)
    m, seg = divmod(resto, 60)
    mil = int((s - int(s)) * 1000)
    if h:
        return "%d:%02d:%02d.%03d" % (h, m, seg, mil)
    return "%d:%02d.%03d" % (m, seg, mil)


def duracao_str(s: float) -> str:
    """'60 min', '1 h 30 min', '45,5 min' — a duração de uma prova por tempo."""
    minutos = s / 60.0
    inteiro = abs(minutos - round(minutos)) < 1e-6
    if inteiro and minutos >= 60:
        h, m = divmod(int(round(minutos)), 60)
        return "%d h" % h if not m else "%d h %02d min" % (h, m)
    if inteiro:
        return "%d min" % round(minutos)
    return ("%.1f min" % minutos).replace(".", ",")


# ---------------------------------------------------------------------------
# 5. Prova por tempo
# ---------------------------------------------------------------------------
# Numa prova por tempo do GT7 a corrida acaba na primeira passagem pela linha
# depois que o relógio zera: quem chega ao fim do tempo no meio de uma volta
# completa essa volta. Então o número de voltas depende da estratégia — uma
# parada a menos pode valer uma volta a mais — e a classificação é por voltas
# e, com as mesmas voltas, por quem termina primeiro.
#
# Para comparar estratégias num número só, como na prova por voltas, cada uma
# vira um TEMPO EQUIVALENTE: a hora em que terminou, menos uma volta de
# referência por volta feita (`_pontos`). Com as mesmas voltas, a diferença é
# quanto uma termina depois da outra; com uma volta a mais, a que deu a volta
# a mais ganha uma volta de vantagem — é a distância entre as duas na linha.
# Menor é melhor, como o tempo total na prova por voltas.
#
# (A distância percorrida no instante em que o tempo zera parecia o critério
# natural e foi o primeiro: errava com uma parada logo antes do fim — ela
# acontece quase toda depois do zero e quase não contava, e "13 → 14 → 1"
# aparecia 2 s atrás de "14 → 14", terminando 26 s depois com as mesmas 28
# voltas. Ela continua no detalhe, como informação.)
#
# Uma estratégia aqui é a lista de stints em que o ÚLTIMO vai até o fim: as
# voltas dele saem da conta, e as anotadas no plano só dizem quanto
# combustível ele leva (com uma volta de sobra, como os outros stints).
#
# Supõe que a prova acaba na SUA primeira passagem pela linha depois do fim
# do tempo — exato se você é o líder. Atrás dele, se você cruzar a linha logo
# depois do zero e antes de ele terminar, ainda roda mais uma volta.


def _volta_referencia(corrida: Corrida, modelos: Dict[str, Dict[str, Any]]) -> float:
    """O quanto vale uma volta na comparação: a média de treino do pneu mais
    rápido dos que a prova pode usar."""
    medias = [modelos[c].get("media_s", 0.0)
              for c in (corrida.compostos_disponiveis or modelos.keys())
              if c in modelos and modelos[c].get("media_s", 0.0) > 0]
    return min(medias) if medias else 90.0


def _pontos(termino_s: float, voltas: int, volta_ref: float) -> float:
    """Tempo equivalente de uma prova por tempo (menor é melhor): a hora em
    que terminou menos uma volta de referência por volta feita."""
    return termino_s - voltas * volta_ref


def _extras_por_tipo(corrida: Corrida, valores: Optional[Sequence[float]] = None
                     ) -> Tuple[float, float, float]:
    """(uma vez na prova, por volta, por parada): numa prova por tempo o
    número de voltas não é fixo, então cada tempo extra entra onde acontece —
    o de uma vez na primeira volta, o por parada junto com a parada."""
    vals = valores if valores is not None else [e["valor_s"] for e in corrida.extras]
    soma = {"prova": 0.0, "volta": 0.0, "parada": 0.0}
    for v, e in zip(vals, corrida.extras):
        soma[e["modo"]] += v
    return soma["prova"], soma["volta"], soma["parada"]


def _simular_tempo(estrategia: Dict[str, Any], corrida: Corrida,
                   modelos: Dict[str, Dict[str, Any]],
                   betas: Optional[Dict[str, List[float]]] = None,
                   r: Optional[random.Random] = None,
                   extras: Optional[Sequence[float]] = None,
                   detalhe: Optional[Dict[str, Any]] = None,
                   plano: Optional[_Plano] = None) -> float:
    """Uma prova por tempo, volta a volta, até a primeira passagem pela linha
    depois que o relógio zera. Devolve a distância percorrida quando o tempo
    acabou, em voltas. Mesma conta de volta que `_simular` (combustível a
    bordo volta a volta, queda informada, piso); a parada entra na volta de
    saída do box. Se o tempo acabar antes de uma parada planejada (num
    sorteio mais rápido que a média), ela não acontece. `plano`: ver
    `_Plano` (com `tempo=True`)."""
    if plano is None:
        plano = _Plano(estrategia, corrida, modelos, tempo=True)
    T = corrida.duracao_s
    por_prova, por_volta, por_parada = _extras_por_tipo(corrida, extras)
    stints = estrategia["stints"]
    relogio = anterior = 0.0
    voltas = 0
    voltas_s, pits, extras_s = 0.0, [], 0.0
    feitos: List[Tuple[str, int]] = []
    pendente = 0.0             # a parada, somada na volta de saída do box
    acabou = False
    for i, (composto, planejadas) in enumerate(stints):
        ultimo = i == len(stints) - 1
        m = modelos[composto]
        beta = (betas or {}).get(composto) or m["beta"]
        piso = m.get("melhor_s", 0.0) * 0.99
        sigma = m.get("sigma", 0.0)
        ruido = r is not None and sigma > 0
        limite = planejadas if not ultimo else planejadas + 1000
        linhas = plano.linhas(i, min(limite, planejadas + 2))
        k = 0
        while k < limite:
            if k >= len(linhas):
                linhas = plano.linhas(i, min(limite, k + 16))
            x, borda, queda = linhas[k]
            # = _prever_com(...) + queda, com as mesmas contas na mesma ordem
            t = sum(map(_mul, beta, x))
            if borda is not None:
                t = max(t, sum(map(_mul, beta, borda)))
            t = t + queda
            if ruido:
                t += r.gauss(0.0, sigma)
            t = max(t, piso) if piso > 0 else t
            extra = por_volta + (por_prova if voltas == 0 else 0.0)
            voltas_s += t
            extras_s += extra
            anterior = relogio
            relogio += t + extra + pendente
            pendente = 0.0
            voltas += 1
            k += 1
            if relogio >= T:
                acabou = True
                break
        feitos.append((composto, k))
        if acabou or ultimo:
            break
        p = plano.pits[i]
        if r is not None and corrida.variacao_pit_s > 0:
            p = max(0.0, p + r.gauss(0.0, corrida.variacao_pit_s))
        pits.append(p)
        extras_s += por_parada
        pendente = p + por_parada
    if acabou and relogio > anterior:
        distancia = voltas - 1 + (T - anterior) / (relogio - anterior)
    else:
        distancia = float(voltas)
    if detalhe is not None:
        detalhe.update({"distancia": distancia, "voltas": voltas,
                        "termino_s": relogio, "tempo_s": relogio,
                        "voltas_s": voltas_s, "paradas_s": pits,
                        "tempo_pit_total_s": sum(pits), "extras_s": extras_s,
                        "stints_feitos": feitos, "acabou": acabou})
    return distancia


def enumerar_por_tempo(corrida: Corrida, modelos: Dict[str, Dict[str, Any]],
                       por_combinacao: int = 3,
                       volta_ref: Optional[float] = None,
                       aviso: Optional[Callable[[str], bool]] = None
                       ) -> List[Dict[str, Any]]:
    """Estratégias de uma prova por tempo.

    Uma prova por tempo é uma prova por voltas cujo número de voltas sai da
    conta. Para cada número de voltas plausível, as melhores estratégias
    daquela prova por voltas (`enumerar`, que decide também quantas
    paradas); fica a que, corrida até o fim do tempo, dá exatamente aquelas
    voltas — sem parada que o tempo não deixe acontecer (se o relógio zera
    antes dela, aquele plano é o mesmo que um com menos paradas). O último
    stint vai até o fim e leva combustível para as voltas que faz. Começa no
    máximo de voltas que a volta mais rápida permite e desce até duas abaixo
    do primeiro número de voltas que alguma estratégia alcança."""
    if volta_ref is None:
        volta_ref = _volta_referencia(corrida, modelos)
    compostos = [c for c in (corrida.compostos_disponiveis or modelos.keys())
                 if c in modelos]
    T = corrida.duracao_s
    if not compostos or T <= 0:
        return []
    # a volta mais rápida possível limita quantas voltas cabem no tempo
    pisos = []
    for c in compostos:
        m = modelos[c]
        piso = m.get("melhor_s", 0.0) * 0.99
        pisos.append(piso if piso > 0 else 0.9 * prever(m, 0.0, 0.0))
    n_max = int(math.ceil(T / max(1.0, min(pisos)))) + 1

    candidatas: List[Dict[str, Any]] = []
    vistas = set()
    achou: Optional[int] = None
    # tabelas e camadas da busca valem para todos os números de voltas: a
    # prova é a mesma (0.16.0; antes eram refeitas a cada número)
    cache: Dict[str, Any] = {}
    for voltas in range(n_max, 0, -1):
        _avisar(aviso, "testando provas de %d voltas" % voltas)
        if achou is not None and voltas < achou - 2:
            break
        por_voltas = copy.copy(corrida)
        por_voltas.voltas, por_voltas.duracao_s = voltas, 0.0
        for e in enumerar(por_voltas, modelos, por_combinacao, _cache=cache):
            chave = tuple(e["stints"])
            if chave in vistas:
                continue
            plano = {"stints": e["stints"], "paradas": e["paradas"],
                     "combustivel_ultimo": e["stints"][-1][1]}
            det: Dict[str, Any] = {}
            _simular_tempo(plano, corrida, modelos, detalhe=det)
            if det["voltas"] != voltas or det["stints_feitos"] != plano["stints"]:
                continue
            vistas.add(chave)
            plano["distancia_tabela"] = det["distancia"]
            plano["pontos_tabela"] = _pontos(det["termino_s"], voltas, volta_ref)
            candidatas.append(plano)
            if achou is None:
                achou = voltas
    return candidatas


def monte_carlo_tempo(estrategia: Dict[str, Any], corrida: Corrida,
                      modelos: Dict[str, Dict[str, Any]], n: int = 2000,
                      rnd: Optional[random.Random] = None,
                      incluir_pilotagem: bool = True,
                      volta_ref: Optional[float] = None) -> Dict[str, Any]:
    """Sorteia `n` provas por tempo: as mesmas três fontes de incerteza de
    `monte_carlo`. Sai o tempo equivalente de cada sorteio (`_pontos`, menor
    é melhor), quantas voltas a prova teve e quando ela terminou."""
    r = rnd or random.Random(20260912)
    if volta_ref is None:
        volta_ref = _volta_referencia(corrida, modelos)
    compostos = _na_ordem(estrategia)
    plano = _Plano(estrategia, corrida, modelos, tempo=True)
    fatores = {c: _fator_sorteio(modelos[c]) for c in compostos}
    pontos, dists, voltas, terminos = [], [], [], []
    for _ in range(n):
        betas = {c: _sortear_com(modelos[c].get("beta") or [], fatores[c], r)
                 for c in compostos}
        det: Dict[str, Any] = {}
        dists.append(_simular_tempo(estrategia, corrida, modelos, betas,
                                    r if incluir_pilotagem else None,
                                    _sortear_extras(corrida, r), det,
                                    plano=plano))
        voltas.append(det["voltas"])
        terminos.append(det["termino_s"])
        pontos.append(_pontos(det["termino_s"], det["voltas"], volta_ref))

    def pct(v, q):
        return v[max(0, min(len(v) - 1, int(q * (len(v) - 1))))]

    t_ord = sorted(terminos)
    contagem: Dict[int, int] = {}
    for v in voltas:
        contagem[v] = contagem.get(v, 0) + 1
    moda = max(contagem, key=lambda k: (contagem[k], k))
    # A hora de término só faz sentido com o número de voltas junto: a média
    # de provas de 27 e de 28 voltas é uma hora em que nenhuma terminou.
    na_moda = sorted(t for t, v in zip(terminos, voltas) if v == moda)
    return {
        "brutas": pontos,
        "media_pontos": sum(pontos) / len(pontos),
        "desvio_s": _desvio(pontos),
        "media_d": sum(dists) / len(dists),
        "voltas_freq": {k: 100.0 * c / len(voltas)
                        for k, c in sorted(contagem.items())},
        "voltas_moda": moda,
        "voltas_media": sum(voltas) / len(voltas),
        "termino_media_s": sum(terminos) / len(terminos),
        "termino_p05_s": pct(t_ord, 0.05),
        "termino_p95_s": pct(t_ord, 0.95),
        "termino_moda_s": sum(na_moda) / len(na_moda),
        "termino_moda_p05_s": pct(na_moda, 0.05),
        "termino_moda_p95_s": pct(na_moda, 0.95),
    }


def _avaliar_por_tempo(corrida: Corrida, modelos: Dict[str, Dict[str, Any]],
                       finalistas: int, n_mc: int, semente: int,
                       incluir_pilotagem: bool,
                       aviso: Optional[Callable[[str], bool]] = None) -> Dict[str, Any]:
    """`avaliar` para a prova por tempo: enumera, ordena pelo tempo
    equivalente e sorteia as finalistas."""
    sem_treino = _obrigatorios_sem_treino(corrida, modelos)
    if sem_treino:
        return {"erro": "o regulamento obriga a usar %s, mas não há treino "
                        "dele que a conta possa usar: sem voltas rotuladas nas "
                        "sessões escolhidas nem digitadas, fora dos pneus e "
                        "mapas considerados, ou sem o treino mínimo"
                        % " e ".join(sem_treino)}
    volta_ref = _volta_referencia(corrida, modelos)
    candidatas = enumerar_por_tempo(corrida, modelos, por_combinacao=3,
                                    volta_ref=volta_ref, aviso=aviso)
    if not candidatas:
        return {"erro": "nenhuma estratégia atende ao regulamento e ao que "
                        "pneu e tanque aguentam em %s de prova — confira a "
                        "vida máxima dos pneus, o tanque, o combustível "
                        "inicial, o número de paradas e a duração"
                        % duracao_str(corrida.duracao_s)}
    for c in candidatas:
        det: Dict[str, Any] = {}
        _simular_tempo(c, corrida, modelos, detalhe=det)
        det["pontos"] = _pontos(det["termino_s"], det["voltas"], volta_ref)
        c["determinista"] = det
    candidatas.sort(key=lambda c: c["determinista"]["pontos"])

    escolhidas = _escolher_finalistas(candidatas, finalistas)
    r = random.Random(semente)
    for i, c in enumerate(escolhidas, start=1):
        _avisar(aviso, "Monte Carlo: finalista %d de %d" % (i, len(escolhidas)))
        c["mc"] = monte_carlo_tempo(c, corrida, modelos, n_mc, r,
                                    incluir_pilotagem, volta_ref)
    escolhidas.sort(key=lambda c: c["mc"]["media_pontos"])
    melhor = escolhidas[0]
    base = melhor["mc"]["brutas"]
    for c in escolhidas:
        outras = c["mc"]["brutas"]
        pares = min(len(base), len(outras))
        vitorias = sum(1 for i in range(pares) if outras[i] < base[i])
        c["prob_melhor"] = 100.0 * vitorias / pares if pares else 0.0
        # a distância entre as duas na linha de chegada
        c["delta_s"] = c["mc"]["media_pontos"] - melhor["mc"]["media_pontos"]

    avisos, notas = _avisos_do_treino(melhor, modelos, corrida)
    freq = melhor["mc"]["voltas_freq"]
    moda = melhor["mc"]["voltas_moda"]
    if freq.get(moda, 100.0) < 80.0:
        outras = ", ".join("%d em %.0f%%" % (k, p) for k, p in freq.items()
                           if k != moda)
        avisos.append(
            "a última volta está no fio: a melhor estratégia faz %d voltas em "
            "%.0f%% das provas sorteadas (%s). O último stint leva combustível "
            "para uma volta a mais que o previsto."
            % (moda, freq[moda], outras))
    if len(escolhidas) > 1 and escolhidas[1]["prob_melhor"] > 35.0:
        avisos.append("as duas primeiras são estatisticamente empatadas (a "
                      "segunda termina à frente em %.0f%% dos sorteios): "
                      "escolha pela que for mais fácil de executar"
                      % escolhidas[1]["prob_melhor"])
    notas.append(
        "Prova por tempo: ela acaba na sua primeira passagem pela linha "
        "depois que o tempo zera, e a classificação é por voltas e, com as "
        "mesmas voltas, por quem termina primeiro. Exato se você estiver na "
        "liderança; atrás do líder, cruzar a linha logo depois do zero (antes "
        "de ele terminar) ainda dá mais uma volta.")

    _reg.info("estrategia por tempo: %s | %d candidatas | melhor %s, %d voltas, "
              "termina em %s", corrida.resumo(), len(candidatas),
              descrever(melhor), moda, tempo_str(melhor["mc"]["termino_moda_s"]))
    return {
        "corrida": corrida,
        "modelos": modelos,
        "por_tempo": True,
        "volta_ref_s": volta_ref,
        "n_candidatas": len(candidatas),
        "paradas_testadas": _paradas_testadas(candidatas),
        "finalistas": escolhidas,
        "melhor": melhor,
        "avisos": avisos,
        "notas": notas,
    }


# ---------------------------------------------------------------------------
# O treino cobre o que o ajuste precisa?
# ---------------------------------------------------------------------------
def diagnostico_treino(sessoes) -> Dict[str, Any]:
    """Por composto: o que as sessões já têm e o que falta rodar.

    Serve para conferir o treino **antes de sair da pista**. Aceita uma
    sessão ou uma lista. Duas categorias, e elas pesam diferente:

    - `pendencias`: sem isto a conta não se sustenta (voltas de menos);
    - `sugestoes`: melhora a conta, mas dá para calcular sem. Um segundo
      stint com tanque bem diferente separa o desgaste do pneu do alívio do
      tanque; sem ele os tempos valem como foram medidos, os dois juntos.
    """
    from . import analysis as an
    if isinstance(sessoes, Session):
        sessoes = [sessoes]
    stints = [st for s in sessoes for st in an.segmentar_stints(s)]
    por_composto: Dict[str, List[Dict[str, Any]]] = {}
    sem_rotulo = 0

    for st in stints:
        pneu = st["pneu"] or next((v.pneu for v in st["voltas"] if v.pneu), "")
        boas = [v for v in st["voltas"]
                if v.tempo_ms > 0 and not v.parcial and v.incluida
                and not any(f in FLAGS_FORA_DO_MODELO for f in v.flags)]
        if not boas:
            continue
        if not pneu:
            sem_rotulo += 1
            continue
        # o mesmo pneu em mapas diferentes são opções diferentes (0.16.0)
        pneu = chave_opcao(pneu, int(st.get("mapa") or 1))
        f = boas[0].canal("fuel")
        por_composto.setdefault(pneu, []).append({
            "voltas": len(boas),
            "combustivel_inicial": f[0] if f else 0.0,
            "rotulo": an.rotulo_stint(st),
        })

    saida = []
    for nome, lista in sorted(por_composto.items()):
        cargas = [s_["combustivel_inicial"] for s_ in lista]
        n_voltas = sum(s_["voltas"] for s_ in lista)
        amplitude = (max(cargas) - min(cargas)) if cargas else 0.0
        maior_stint = max((s_["voltas"] for s_ in lista), default=0)

        pendencias, sugestoes = [], []
        # 1) voltas: a curva só aparece acima do ruído com algumas voltas
        if n_voltas < 5:
            pendencias.append("rode ao menos 5 voltas (tem %d)" % n_voltas)
        elif maior_stint < 12:
            # medido aqui: com 5 voltas a degradação sai com ±0,19 s/volta e
            # a estratégia escolhida pode ser a errada; com 12, ±0,06
            sugestoes.append("um stint mais longo (12+ voltas) mostra onde "
                             "o pneu começa a cair")
        # 2) cargas diferentes: é o que separa pneu de combustível
        if len(lista) < 2:
            sugestoes.append("um segundo stint com o tanque bem diferente "
                             "(~%.0f L) separa o pneu do combustível"
                             % max(10.0, cargas[0] * 0.45 if cargas else 40.0))
        elif amplitude < 20.0:
            sugestoes.append("as cargas dos stints estão parecidas "
                             "(%.0f a %.0f L); separe-as em pelo menos 30 L"
                             % (min(cargas), max(cargas)))

        saida.append({
            "composto": nome,
            "stints": lista,
            "n_stints": len(lista),
            "n_voltas": n_voltas,
            "maior_stint": maior_stint,
            "carga_min": min(cargas) if cargas else 0.0,
            "carga_max": max(cargas) if cargas else 0.0,
            "amplitude_carga": amplitude,
            "pendencias": pendencias,
            "sugestoes": sugestoes,
            "pronto": not pendencias,
        })

    return {"compostos": saida, "stints_sem_rotulo": sem_rotulo,
            "prontos": sum(1 for c in saida if c["pronto"]),
            "total": len(saida)}

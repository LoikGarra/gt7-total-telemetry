"""Estratégia de corrida: o que os treinos dizem sobre como fazer a prova.

A ideia é simples de enunciar e cheia de detalhe na prática: você roda alguns
stints de treino com cada composto, o programa mede **quanto cada pneu anda**
e **quanto ele piora por volta**, e daí projeta o tempo total de cada
estratégia possível.

Três etapas:

1. `ajustar_composto` — dos tempos de volta de um composto sai uma reta
   `t(n) = t0 + deg·n`, o desvio que sobra (a variabilidade da sua pilotagem)
   e o consumo de combustível por volta.
2. `enumerar` — todas as divisões de voltas em stints que respeitam o
   regulamento e o que o pneu e o tanque aguentam.
3. `avaliar` — Monte Carlo sobre as finalistas: cada volta é sorteada da
   distribuição medida, e o que sai é a faixa de tempo total, não um número
   único fingindo certeza.

**Trânsito e ultrapassagem ficam de fora** por escolha: dependem dos outros
carros, não do seu treino. O que sai daqui é o tempo de uma corrida sozinho na
pista — serve para ordenar estratégias, não para prever a posição final.
"""

from __future__ import annotations

import itertools
import math
import random
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import log
from .session import Lap, Session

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

    if not candidatos and forma == "auto":
        # Nenhuma forma passou no teste de dados suficientes. Em vez de
        # devolver nada — que fazia o composto sumir da tela sem explicação —
        # ajusta a mais simples possível e deixa o aviso dizer que o treino é
        # curto demais.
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
    beta = modelo.get("beta") or []
    inv = modelo.get("inv")
    sigma = modelo.get("sigma", 0.0)
    if not beta or not inv or sigma <= 0:
        return list(beta)
    cov = [[inv[a][b] * sigma * sigma for b in range(len(inv))]
           for a in range(len(inv))]
    L = _cholesky(cov)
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


def modelos_da_sessao(sessao: Session,
                      forma: str = "auto") -> Dict[str, Dict[str, Any]]:
    """Um modelo por composto rotulado, a partir dos stints daquele pneu.

    De cada volta saem três números: quantas voltas o jogo de pneus já tinha
    (idade), quantos litros havia a bordo no começo da volta, e o tempo. Com
    stints de cargas de combustível diferentes o ajuste separa o desgaste do
    pneu do alívio do tanque; com um stint só ele recusa separar e diz isso.
    """
    from . import analysis as an
    stints = an.segmentar_stints(sessao)
    por_composto: Dict[str, List[Tuple[float, float, float]]] = {}
    extras: Dict[str, Dict[str, Any]] = {}

    for st in stints:
        pneu = st["pneu"] or next((v.pneu for v in st["voltas"] if v.pneu), "")
        if not pneu:
            continue
        k = 0
        for v in st["voltas"]:
            if v.tempo_ms <= 0 or v.parcial or "incompleta" in v.flags:
                continue
            f = v.canal("fuel")
            combustivel = f[0] if f else 0.0
            por_composto.setdefault(pneu, []).append(
                (float(k), float(combustivel), v.tempo_ms / 1000.0))
            gasto = (f[0] - f[-1]) if len(f) >= 2 and f[0] > f[-1] else 0.0
            d = extras.setdefault(pneu, {"consumos": [], "tempos": [],
                                         "stints": 0})
            if gasto > 0:
                d["consumos"].append(gasto)
            d["tempos"].append(v.tempo_ms / 1000.0)
            k += 1
        if pneu in extras:
            extras[pneu]["stints"] += 1

    saida: Dict[str, Dict[str, Any]] = {}
    for nome, pontos in por_composto.items():
        if len(pontos) < 3:
            continue
        idades = [p[0] for p in pontos]
        combs = [p[1] for p in pontos]
        tempos = [p[2] for p in pontos]
        m = ajustar(idades, combs, tempos, usar_combustivel=True, forma=forma)
        if not m:
            continue
        d = extras.get(nome, {})
        consumos = d.get("consumos") or []
        m.update({
            "composto": nome,
            "consumo_l_volta": sum(consumos) / len(consumos) if consumos else 0.0,
            "n_voltas": len(pontos),
            "n_stints": d.get("stints", 1),
            "voltas_s": tempos,
            "idades": idades,
            "melhor_s": min(tempos),
            "media_s": sum(tempos) / len(tempos),
        })
        saida[nome] = m
    return saida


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
class Corrida:
    """Parâmetros da prova. Tudo que muda de corrida para corrida."""

    def __init__(self, voltas: int = 20, **kw):
        self.voltas = voltas
        self.paradas_min = kw.get("paradas_min", 0)
        self.paradas_max = kw.get("paradas_max", 3)
        # regulamento: compostos que TÊM de ser usados ao menos uma vez
        self.compostos_obrigatorios: List[str] = list(
            kw.get("compostos_obrigatorios", []))
        self.compostos_disponiveis: List[str] = list(
            kw.get("compostos_disponiveis", []))
        # tempo perdido
        self.perda_pit_s = kw.get("perda_pit_s", 22.0)       # entrar e sair
        self.troca_pneu_s = kw.get("troca_pneu_s", 8.0)
        self.reabastece_l_por_s = kw.get("reabastece_l_por_s", 2.5)
        # carro
        self.tanque_l = kw.get("tanque_l", 100.0)
        self.combustivel_inicial_l = kw.get("combustivel_inicial_l", 0.0) \
            or kw.get("tanque_l", 100.0)
        # multiplicadores do evento
        self.mult_consumo = kw.get("mult_consumo", 1.0)
        self.mult_desgaste = kw.get("mult_desgaste", 1.0)
        # limite de vida por composto, em voltas (0 = só o combustível limita)
        self.vida_pneu: Dict[str, int] = dict(kw.get("vida_pneu", {}))

    def voltas_por_tanque(self, consumo_l_volta: float) -> int:
        c = consumo_l_volta * self.mult_consumo
        if c <= 0:
            return self.voltas
        return max(1, int(self.tanque_l / c))

    def resumo(self) -> str:
        partes = ["%d voltas" % self.voltas]
        if self.paradas_min:
            partes.append("mínimo de %d parada(s)" % self.paradas_min)
        if self.compostos_obrigatorios:
            partes.append("obrigatório usar " +
                          " e ".join(self.compostos_obrigatorios))
        partes.append("pit custa %.0f s + %.0f s de troca" %
                      (self.perda_pit_s, self.troca_pneu_s))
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


def enumerar(corrida: Corrida, modelos: Dict[str, Dict[str, Any]],
             por_combinacao: int = 0,
             avaliador=None) -> List[Dict[str, Any]]:
    """Estratégias viáveis: divisão de voltas + composto de cada stint.

    Viável quer dizer que cada stint cabe no que o pneu aguenta e no que o
    tanque leva, e que o regulamento foi respeitado.

    `por_combinacao` limita quantas divisões sobrevivem de CADA combinação de
    compostos, guardando as melhores pelo `avaliador`. O limite é por
    combinação e não global de propósito: um teto global cortava a lista no
    meio da enumeração e o que sobrava eram só as primeiras combinações que o
    `itertools.product` produz — todas do mesmo composto. A "melhor
    estratégia" passava a ser um artefato da ordem do laço.
    """
    compostos = [c for c in (corrida.compostos_disponiveis or modelos.keys())
                 if c in modelos]
    if not compostos or corrida.voltas < 1:
        return []

    # quantas voltas cada composto aguenta
    teto_por_composto: Dict[str, int] = {}
    for c in compostos:
        por_pneu = corrida.vida_pneu.get(c, 0)
        por_pneu = int(por_pneu / corrida.mult_desgaste) if por_pneu else 0
        por_tanque = corrida.voltas_por_tanque(modelos[c]["consumo_l_volta"])
        teto = min(x for x in (por_pneu or 10 ** 6, por_tanque) if x > 0)
        teto_por_composto[c] = max(1, min(teto, corrida.voltas))

    candidatas: List[Dict[str, Any]] = []
    for paradas in range(corrida.paradas_min, corrida.paradas_max + 1):
        n_stints = paradas + 1
        if n_stints > corrida.voltas:
            break
        for combo in itertools.product(compostos, repeat=n_stints):
            if corrida.compostos_obrigatorios and not all(
                    c in combo for c in corrida.compostos_obrigatorios):
                continue
            maximos = [teto_por_composto[c] for c in combo]
            if sum(maximos) < corrida.voltas:
                continue
            deste_combo = [{"stints": list(zip(combo, divisao)),
                            "paradas": paradas}
                           for divisao in _divisoes(corrida.voltas, n_stints,
                                                    1, maximos)]
            if por_combinacao and avaliador and len(deste_combo) > por_combinacao:
                deste_combo.sort(key=avaliador)
                deste_combo = deste_combo[:por_combinacao]
            candidatas.extend(deste_combo)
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
    consumo = modelo.get("consumo_l_volta", 0.0) * corrida.mult_consumo
    return min(corrida.tanque_l, consumo * (voltas + 1))


def _simular(estrategia: Dict[str, Any], corrida: Corrida,
             modelos: Dict[str, Dict[str, Any]],
             betas: Optional[Dict[str, List[float]]] = None,
             r: Optional[random.Random] = None) -> float:
    """Uma corrida do começo ao fim.

    O combustível a bordo entra volta a volta, não como média: é o que faz um
    stint curto ser genuinamente mais rápido que um longo, e é por isso que a
    conta de estratégia não se resolve só com a degradação do pneu.
    """
    total = 0.0
    stints = estrategia["stints"]
    for i, (composto, voltas) in enumerate(stints):
        m = modelos[composto]
        beta = (betas or {}).get(composto) or m["beta"]
        consumo = m.get("consumo_l_volta", 0.0) * corrida.mult_consumo
        bordo = _combustivel_do_stint(m, corrida, voltas)
        piso = m.get("melhor_s", 0.0) * 0.99
        sigma = m.get("sigma", 0.0)
        for k in range(voltas):
            idade = k * corrida.mult_desgaste
            t = _prever_com(m, beta, idade, bordo)
            if r is not None and sigma > 0:
                t += r.gauss(0.0, sigma)
            total += max(t, piso) if piso > 0 else t
            bordo = max(0.0, bordo - consumo)
        if i < len(stints) - 1:
            prox, prox_n = stints[i + 1]
            litros = _combustivel_do_stint(modelos[prox], corrida, prox_n)
            total += _tempo_pit(corrida, litros)
            if r is not None:
                total += abs(r.gauss(0.0, 0.6))
    return total


def tempo_determinista(estrategia: Dict[str, Any], corrida: Corrida,
                       modelos: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Tempo total usando só as médias. Peneira antes do sorteio."""
    paradas = []
    stints = estrategia["stints"]
    for i in range(len(stints) - 1):
        prox, prox_n = stints[i + 1]
        paradas.append(_tempo_pit(
            corrida, _combustivel_do_stint(modelos[prox], corrida, prox_n)))
    return {"tempo_s": _simular(estrategia, corrida, modelos),
            "paradas_s": paradas, "tempo_pit_total_s": sum(paradas)}


def monte_carlo(estrategia: Dict[str, Any], corrida: Corrida,
                modelos: Dict[str, Dict[str, Any]], n: int = 2000,
                rnd: Optional[random.Random] = None,
                incluir_pilotagem: bool = False) -> Dict[str, Any]:
    """Sorteia `n` corridas e devolve a distribuição do tempo total.

    Duas fontes de incerteza, e elas não são a mesma coisa:

    - **o ajuste**: a curva foi estimada de poucas voltas, e esse erro vale
      para a corrida inteira. Sorteado uma vez por corrida, em bloco.
    - **a pilotagem**: seu desvio volta a volta. Some ao longo da prova mas em
      boa parte se cancela, porque uma volta ruim é compensada por uma boa.

    Por padrão só a primeira entra, porque é ela que diz se o TREINO sustenta
    a escolha da estratégia — que é a pergunta. A segunda entra com
    `incluir_pilotagem=True` para responder outra pergunta: quanto a corrida
    real vai variar.
    """
    r = rnd or random.Random(20260912)
    compostos = {c for c, _n in estrategia["stints"]}
    tempos = []
    for _ in range(n):
        betas = {c: sortear_coeficientes(modelos[c], r) for c in compostos}
        tempos.append(_simular(estrategia, corrida, modelos, betas,
                               r if incluir_pilotagem else None))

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
        "p10_s": pct(0.10),
        "p90_s": pct(0.90),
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
            incluir_pilotagem: bool = False) -> Dict[str, Any]:
    """Enumera, peneira pela média e sorteia as finalistas."""
    if not modelos:
        return {"erro": "nenhum composto com voltas de treino rotuladas"}

    def _rapido(c):
        return tempo_determinista(c, corrida, modelos)["tempo_s"]

    candidatas = enumerar(corrida, modelos, por_combinacao=3, avaliador=_rapido)
    if not candidatas:
        return {"erro": "nenhuma estratégia atende ao regulamento e ao que "
                        "pneu e tanque aguentam"}

    for c in candidatas:
        c["determinista"] = tempo_determinista(c, corrida, modelos)
    candidatas.sort(key=lambda c: c["determinista"]["tempo_s"])

    escolhidas = candidatas[:max(1, finalistas)]
    r = random.Random(semente)
    for c in escolhidas:
        c["mc"] = monte_carlo(c, corrida, modelos, n_mc, r, incluir_pilotagem)

    escolhidas.sort(key=lambda c: c["mc"]["mediana_s"])
    melhor = escolhidas[0]
    base = melhor["mc"]["brutas"]
    for c in escolhidas:
        outras = c["mc"]["brutas"]
        pares = min(len(base), len(outras))
        vitorias = sum(1 for i in range(pares) if outras[i] < base[i])
        c["prob_melhor"] = 100.0 * vitorias / pares if pares else 0.0
        c["delta_s"] = c["mc"]["mediana_s"] - melhor["mc"]["mediana_s"]

    # até onde cada composto foi realmente treinado, contra o que a
    # estratégia vencedora pede dele
    avisos = []
    maior_stint: Dict[str, int] = {}
    for comp, n_v in melhor["stints"]:
        maior_stint[comp] = max(maior_stint.get(comp, 0), n_v)
    for nome, n_v in sorted(maior_stint.items()):
        m = modelos[nome]
        treinado = m.get("idade_max_treinada", 0) + 1
        if n_v > treinado * 1.5:
            e_fim = erro_previsao(m, n_v - 1, 0.0)
            avisos.append(
                "%s: o treino foi até a volta %d do jogo de pneus e a "
                "estratégia pede %d — a previsão da última volta já tem "
                "±%.2f s só de extrapolação"
                % (nome, treinado, n_v, e_fim))
    for nome, m in sorted(modelos.items()):
        if not m.get("combustivel_separavel"):
            avisos.append(
                "%s: não deu para separar o efeito do pneu do efeito do "
                "combustível (correlação %.3f entre idade e tanque). Rode um "
                "stint deste composto com carga de combustível bem diferente."
                % (nome, m.get("correlacao_idade_combustivel", 0.0)))
        if m.get("n_voltas", 0) < 4:
            avisos.append("%s: só %d volta(s) de treino"
                          % (nome, m.get("n_voltas", 0)))
    if len(escolhidas) > 1 and escolhidas[1]["prob_melhor"] > 35.0:
        avisos.append("as duas primeiras são estatisticamente empatadas (a "
                      "segunda vence em %.0f%% dos sorteios): escolha pela "
                      "que for mais fácil de executar"
                      % escolhidas[1]["prob_melhor"])

    return {
        "corrida": corrida,
        "modelos": modelos,
        "n_candidatas": len(candidatas),
        "finalistas": escolhidas,
        "melhor": melhor,
        "avisos": avisos,
    }


def descrever(estrategia: Dict[str, Any]) -> str:
    """'12 Racing Medium → 8 Racing Soft' e por aí."""
    return " → ".join("%d %s" % (n, c) for c, n in estrategia["stints"])


def tempo_str(s: float) -> str:
    h, resto = divmod(int(s), 3600)
    m, seg = divmod(resto, 60)
    mil = int((s - int(s)) * 1000)
    if h:
        return "%d:%02d:%02d.%03d" % (h, m, seg, mil)
    return "%d:%02d.%03d" % (m, seg, mil)


# ---------------------------------------------------------------------------
# O treino cobre o que o ajuste precisa?
# ---------------------------------------------------------------------------
def diagnostico_treino(sessao: Session) -> Dict[str, Any]:
    """Por composto: o que a sessão já tem e o que falta rodar.

    Serve para conferir a sessão **antes de sair da pista**. O ajuste precisa
    de duas coisas que dependem de como você roda, não de como o programa
    calcula: voltas suficientes para a curva aparecer no meio do ruído, e
    stints do mesmo composto com cargas de combustível diferentes — sem isso
    o desgaste do pneu e o alívio do tanque ficam indistinguíveis.
    """
    from . import analysis as an
    stints = an.segmentar_stints(sessao)
    por_composto: Dict[str, List[Dict[str, Any]]] = {}
    sem_rotulo = 0

    for st in stints:
        pneu = st["pneu"] or next((v.pneu for v in st["voltas"] if v.pneu), "")
        boas = [v for v in st["voltas"]
                if v.tempo_ms > 0 and not v.parcial
                and "incompleta" not in v.flags]
        if not boas:
            continue
        if not pneu:
            sem_rotulo += 1
            continue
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

        pendencias = []
        # 1) voltas: a curva só aparece acima do ruído com algumas voltas
        if n_voltas < 5:
            pendencias.append("rode ao menos 5 voltas (tem %d)" % n_voltas)
        # 2) cargas diferentes: é o que separa pneu de combustível
        if len(lista) < 2:
            pendencias.append("rode um segundo stint deste composto com o "
                              "tanque bem diferente do primeiro (~%.0f L)"
                              % max(10.0, cargas[0] * 0.45 if cargas else 40.0))
        elif amplitude < 20.0:
            pendencias.append("as cargas dos stints estão parecidas "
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
            "pronto": not pendencias,
        })

    return {"compostos": saida, "stints_sem_rotulo": sem_rotulo,
            "prontos": sum(1 for c in saida if c["pronto"]),
            "total": len(saida)}


def plano_de_treino(compostos: Sequence[str], tanque_l: float = 100.0,
                    voltas_por_stint: int = 6) -> List[Dict[str, Any]]:
    """O roteiro mínimo para o ajuste conseguir separar os fatores.

    Dois stints por composto com cargas bem afastadas. A carga cheia e a
    carga baixa não são capricho: quanto maior a distância entre elas, melhor
    o ajuste separa o efeito do tanque do efeito do pneu — com cargas
    parecidas a conta volta a ser a mesma de um stint só.
    """
    plano = []
    for c in compostos:
        plano.append({"composto": c, "combustivel_l": tanque_l,
                      "voltas": voltas_por_stint,
                      "nota": "tanque cheio"})
        plano.append({"composto": c, "combustivel_l": round(tanque_l * 0.35),
                      "voltas": voltas_por_stint,
                      "nota": "tanque baixo — é este que permite separar "
                              "pneu de combustível"})
    return plano

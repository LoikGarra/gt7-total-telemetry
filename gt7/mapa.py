"""Mapa acumulado da pista: todas as sessões de uma pista num mapa só.

Cada sessão vê um pedaço da pista: a faixa de asfalto que as suas voltas
usaram e as bordas onde os pneus passaram. Somadas, as sessões vão
completando o mapa — e cada uma é conferida contra as outras antes de entrar.

1. **Contribuição de uma sessão** (`resumir_sessao`). As voltas inteiras e
   sem box ("livres") dão a linha da sessão e a faixa que os pneus
   confirmaram: pneu com letra T ou C está na pista, pneu com outra letra
   está fora. Volta de box, de saída, parcial ou de comprimento estranho
   ("restrita") só entra onde o carro está dentro da faixa das livres — o
   pit lane fica de fora, o resto da volta entra. Volta livre com mais de 10%
   dos pontos longe da linha sai inteira. As bordas que os pneus cruzaram
   saem só das amostras aceitas.
2. **Montagem** (`montar`). A referência é a linha da sessão que mais
   concorda com as outras (medoide). Sessão que não concorda — outra pista,
   outra variante, sentido contrário — fica de fora. As faixas de todas se
   somam na referência; as bordas (das sessões, de "Mapear limites" e dos
   levantamentos importados) passam por filtro de mediana e MAD em trechos
   de 10 m.
3. **Borda final, ponto a ponto**: medida → linha da zebra + largura da
   zebra → interpolada em buracos de até 10 m → levantamento importado
   (fim do asfalto) → interpolada até 60 m onde os pneus seguiram perto da
   borda → estimada: logo além do pneu mais de fora de todas as voltas, sem
   passar de onde um pneu já esteve fora.

O resumo de cada sessão não depende de nenhuma outra (linha própria +
afastamentos), então a referência pode mudar quando chega sessão melhor sem
perder nada. As coordenadas do jogo são fixas por traçado: pontos de sessões
diferentes caem no mesmo lugar (Autopolis: 0,32 m de diferença mediana entre
duas sessões). Um arquivo por pista em `dados/mapas/`.
"""

from __future__ import annotations

import json
import math
import os
import sqlite3
import threading
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import analysis as an
from . import limites
from . import log
from . import session as ses
from . import tracks
from .session import CHANNEL_IDX, Lap, Session

_reg = log.obter("mapa")

PASTA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "dados", "mapas")
VERSAO = 1               # muda quando muda o resumo de uma sessão
# Muda quando muda a MONTAGEM (o que se faz com os resumos guardados): o mapa
# montado por uma versão anterior é remontado na próxima vez que uma sessão
# da pista é aberta ou encerrada, sem refazer os resumos. 2 = borda cercada
# pelos pneus (0.15.0); sem isso, o mapa de Suzuka já gravado só a ganharia
# com "Recalcular" ou com uma sessão nova.
MONTAGEM = 2

PASSO_M = 2.0            # espaçamento dos pontos da referência
CELULA_M = 25.0          # grade de busca: acha qualquer ponto a até 25 m
PERDIDO_M = 25.0         # amostra mais longe que isto da linha não é desta pista
SALTO_M = 30.0           # entre amostras seguidas (1/60 s): teletransporte
DESCARTE_VOLTA = 0.10    # volta livre com mais que isto perdido sai inteira
TOL_RESTRITA_M = 1.0     # volta restrita: o centro tem de estar na faixa ± isto
TOL_BORDA_M = 0.75       # pneu na pista além da borda medida: até isto
LADO_ERRADO_M = 3.0      # borda do lado oposto da referência: até isto
MARGEM_ESTIMADA_M = 0.5  # borda estimada: além do pneu mais de fora
LACUNA_CURTA = 5         # pontos (10 m): interpolada sempre
LACUNA_MAX = 30          # pontos (60 m): lacuna maior não é interpolada
PERTO_DA_BORDA_M = 1.5   # interpolação: pneus a até zebra + isto da borda
JANELA = 2               # filtro das bordas: ±2 pontos (10 m)
MAD_K = 3.0
MAD_MIN_M = 0.6
LARGURA_PADRAO_M = 5.0   # meia largura quando não há nada medido nem usado
MONTADA_MAX_M = 2.5      # borda cercada: pneu dentro e pneu fora a até isto
FORA_DA_LINHA_M = 15.0   # linha de sessão a mais que isto da referência: outro traçado
DIVERGENCIA_MAX = 0.05   # fração da linha que pode estar fora antes de recusar

_I = CHANNEL_IDX
_trava = threading.RLock()
_cache: Dict[str, Tuple[float, Any]] = {}


def _mediana(v: Sequence[float]) -> float:
    v = sorted(v)
    m = len(v)
    return v[m // 2] if m % 2 else (v[m // 2 - 1] + v[m // 2]) / 2.0


# ---------------------------------------------------------------------------
# a linha de referência
# ---------------------------------------------------------------------------
def reamostrar_fechada(pontos: Sequence[Tuple[float, float]],
                       passo: float = PASSO_M) -> List[Tuple[float, float]]:
    """Pontos a cada `passo` metros ao longo de uma volta fechada.

    Pelo comprimento do próprio traçado (x, z), não pelo `dist_m` do jogo: o
    espaçamento tem de ser o mesmo para qualquer volta e qualquer sessão.
    """
    if not pontos:
        return []
    pts = [pontos[0]]
    for p in pontos[1:]:
        if math.hypot(p[0] - pts[-1][0], p[1] - pts[-1][1]) > 1e-6:
            pts.append(p)
    if len(pts) < 3:
        return []
    pts.append(pts[0])                       # fecha a volta
    acum = [0.0]
    for a, b in zip(pts, pts[1:]):
        acum.append(acum[-1] + math.hypot(b[0] - a[0], b[1] - a[1]))
    total = acum[-1]
    n = max(3, int(round(total / passo)))
    passo_real = total / n
    saida, j = [], 0
    for k in range(n):
        s = k * passo_real
        while acum[j + 1] < s:
            j += 1
        seg = acum[j + 1] - acum[j]
        f = (s - acum[j]) / seg if seg > 0 else 0.0
        a, b = pts[j], pts[j + 1]
        saida.append((a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f))
    return saida


class Linha:
    """Volta fechada com um ponto a cada ~2 m: o eixo do mapa.

    Cada posição da pista vira (ponto k, afastamento lateral): positivo do
    lado `(-dz, dx)`, que é o lado dos pneus DIREITOS (ver `limites`).
    """

    def __init__(self, pontos: Sequence[Sequence[float]]):
        self.p = [(float(q[0]), float(q[1])) for q in pontos]
        self.n = n = len(self.p)
        self.normais = []
        for k in range(n):
            a, b = self.p[(k - 2) % n], self.p[(k + 2) % n]
            tx, tz = b[0] - a[0], b[1] - a[1]
            norma = math.hypot(tx, tz) or 1.0
            self.normais.append((-tz / norma, tx / norma))
        self._grade: Dict[Tuple[int, int], List[int]] = {}
        for k, (x, z) in enumerate(self.p):
            self._grade.setdefault((int(x // CELULA_M), int(z // CELULA_M)),
                                   []).append(k)

    def proximo(self, x: float, z: float) -> Tuple[int, float]:
        """O ponto mais perto, procurando na grade: (k, distância²); k = -1
        se não há nenhum nas células vizinhas."""
        gx, gz = int(x // CELULA_M), int(z // CELULA_M)
        melhor, dmin = -1, float("inf")
        p = self.p
        for ix in (gx - 1, gx, gx + 1):
            for iz in (gz - 1, gz, gz + 1):
                for k in self._grade.get((ix, iz), ()):
                    d = (p[k][0] - x) ** 2 + (p[k][1] - z) ** 2
                    if d < dmin:
                        melhor, dmin = k, d
        return melhor, dmin

    def seguir(self, k: int, x: float, z: float) -> Tuple[int, float]:
        """A partir de `k`, anda para frente ou para trás enquanto chega mais
        perto. Acompanha o avanço da volta: com dois trechos lado a lado (ou
        no cruzamento de Suzuka) a busca global poderia pular de trecho."""
        n, p = self.n, self.p
        d = (p[k][0] - x) ** 2 + (p[k][1] - z) ** 2
        for passo in (1, -1):
            while True:
                k2 = (k + passo) % n
                d2 = (p[k2][0] - x) ** 2 + (p[k2][1] - z) ** 2
                if d2 >= d:
                    break
                k, d = k2, d2
        return k, d

    def lateral(self, k: int, x: float, z: float) -> float:
        nx, nz = self.normais[k]
        return (x - self.p[k][0]) * nx + (z - self.p[k][1]) * nz

    def ponto(self, k: int, off: float) -> Tuple[float, float]:
        nx, nz = self.normais[k]
        return (self.p[k][0] + nx * off, self.p[k][1] + nz * off)


def projetar(linha: Linha, xs: Sequence[float], zs: Sequence[float]) -> List[int]:
    """O ponto da linha de cada amostra de um trajeto, em ordem; -1 onde a
    amostra está a mais de `PERDIDO_M` da linha (outro trecho, pit lane
    afastado, posição corrompida)."""
    lim2 = PERDIDO_M ** 2
    salto2 = SALTO_M ** 2
    saida = []
    k = -1
    for i in range(len(xs)):
        x, z = xs[i], zs[i]
        if k >= 0 and i and (x - xs[i - 1]) ** 2 + (z - zs[i - 1]) ** 2 > salto2:
            k = -1                            # teletransporte: procura de novo
        d2 = float("inf")
        if k >= 0:
            k, d2 = linha.seguir(k, x, z)
        if d2 > lim2:
            k2, d22 = linha.proximo(x, z)
            if k2 >= 0 and d22 <= lim2:
                k, d2 = k2, d22
        saida.append(k if d2 <= lim2 else -1)
    return saida


# ---------------------------------------------------------------------------
# contribuição de uma sessão
# ---------------------------------------------------------------------------
def chave_sessao(sessao: Session) -> str:
    """A mesma sessão em dois arquivos (cópia, importação) é uma só."""
    return sessao.criada_em.isoformat()


def assinatura(sessao: Session) -> str:
    """Muda quando muda o que o mapa usa da sessão (voltas, marcações)."""
    partes = ["v%d" % VERSAO]
    for v in sessao.voltas:
        partes.append("%d:%d:%d:%s" % (v.numero, len(v.amostras), int(v.parcial),
                                       ",".join(sorted(v.flags))))
    return "|".join(partes)


def classificar(sessao: Session) -> List[Tuple[Lap, str, str]]:
    """(volta, "livre" | "restrita", motivo) para cada volta com amostras.

    Livre: começou e terminou na linha, sem box, comprimento a até 3% do
    típico. Volta de "Mapear limites" é livre mesmo devagar: a detecção de
    box veria o trecho lento e a tiraria — e é ela que vai rente às bordas.
    Se ela reabasteceu ou trocou pneu, passou pelo box de verdade: restrita,
    para o pit lane não entrar na faixa.
    """
    boxes: Dict[int, Dict[str, Any]] = {}
    try:
        boxes = {id(b["lap"]): b for b in an.detectar_boxes(sessao)}
    except Exception:
        _reg.exception("falha ao detectar boxes para o mapa")

    def box_detectado(v: Lap) -> bool:
        b = boxes.get(id(v))
        if b is None:
            return False
        return not ("mapeamento" in v.flags and b.get("so_lento"))

    inteiras = sorted(v.distancia_m for v in sessao.voltas
                      if not v.parcial and len(v.amostras) >= 60)
    tipica = inteiras[len(inteiras) // 2] if inteiras else 0.0
    saida = []
    for v in sessao.voltas:
        if len(v.amostras) < 60:
            continue
        if v.parcial:
            motivo = "parcial"
        elif "box" in v.flags:
            motivo = "box"
        elif box_detectado(v):
            motivo = "box (%s)" % boxes[id(v)]["tipo"]
        elif tipica and abs(v.distancia_m - tipica) > 0.03 * tipica:
            motivo = "%.0f m, típico %.0f m" % (v.distancia_m, tipica)
        else:
            motivo = ""
        saida.append((v, "restrita" if motivo else "livre", motivo))
    return saida


def _rodas(a: Sequence[tuple], i: int, passo: int = 3):
    """Posição de cada pneu na amostra i (como em `limites.eventos`), ou None
    com o carro parado (sem rumo)."""
    n = len(a)
    j0, j1 = max(0, i - passo), min(n - 1, i + passo)
    ix, iz = _I["pos_x"], _I["pos_z"]
    dx = a[j1][ix] - a[j0][ix]
    dz = a[j1][iz] - a[j0][iz]
    norma = math.hypot(dx, dz)
    if norma < 0.5:
        return None
    hx, hz = dx / norma, dz / norma
    nx, nz = -hz, hx
    cx, cz = a[i][ix], a[i][iz]
    saida = []
    for w in range(4):
        lat = limites.SINAL_LADO[limites.LADO_PNEU[w]] * limites.MEIA_BITOLA
        lon = limites.FRENTE_PNEU[w] * limites.MEIO_ENTREEIXOS
        saida.append((cx + nx * lat + hx * lon, cz + nz * lat + hz * lon))
    return saida


def resumir_sessao(sessao: Session) -> Dict[str, Any]:
    """O que a sessão sabe da pista, num formato que não depende de nenhuma
    outra sessão: a linha dela (a volta livre mais típica), e em cada ponto
    da linha a faixa confirmada pelos pneus (`lo`/`hi`), onde um pneu esteve
    fora (`fe`/`fd`), quantas voltas passaram (`n`) e as bordas cruzadas."""
    voltas = classificar(sessao)
    livres = [v for v, cat, _ in voltas if cat == "livre"]
    res: Dict[str, Any] = {
        "versao": VERSAO, "chave": chave_sessao(sessao),
        "arquivo": os.path.basename(sessao.caminho or ""),
        "carro": sessao.car_name, "assinatura": assinatura(sessao),
        "linha": None, "lo": [], "hi": [], "fe": [], "fd": [], "n": [],
        "bordas": [],
        "voltas": {"livres": 0, "restritas": 0, "mapeamento": 0,
                   "descartadas": []},
    }
    if not livres:
        res["voltas"]["descartadas"] = [[v.numero, "sem volta inteira livre"]
                                        for v, _, _ in voltas]
        return res
    dists = sorted(v.distancia_m for v in livres)
    med = dists[len(dists) // 2]
    perto = [v for v in livres if abs(v.distancia_m - med) <= 0.01 * med] or livres
    base = min(perto, key=lambda v: (v.saiu_da_pista, abs(v.distancia_m - med)))
    pontos = reamostrar_fechada(an.tracado(base))
    if len(pontos) < 3:                     # carro parado a volta inteira
        res["voltas"]["descartadas"] = [[base.numero, "volta sem deslocamento"]]
        return res
    linha = Linha(pontos)
    n = linha.n
    lo: List[Optional[float]] = [None] * n
    hi: List[Optional[float]] = [None] * n
    fora: List[List[float]] = [[] for _ in range(n)]
    cont = [0] * n
    i_x, i_z, i_s = _I["pos_x"], _I["pos_z"], _I["surface"]
    bordas: List[Dict[str, Any]] = []

    def somar_rodas(a, i, k):
        s = a[i][i_s] or ""
        if len(s) != 4:
            return
        rodas = _rodas(a, i)
        if rodas is None:
            return
        for w in range(4):
            off = linha.lateral(k, rodas[w][0], rodas[w][1])
            if s[w] in "TC":
                lo[k] = off if lo[k] is None else min(lo[k], off)
                hi[k] = off if hi[k] is None else max(hi[k], off)
            else:
                fora[k].append(off)

    projecoes = {id(v): projetar(linha, [a[i_x] for a in v.amostras],
                                 [a[i_z] for a in v.amostras])
                 for v, _, _ in voltas}

    # 1) voltas livres: definem a faixa
    for v, cat, motivo in voltas:
        if cat != "livre":
            continue
        ks = projecoes[id(v)]
        perdidos = sum(1 for k in ks if k < 0)
        if perdidos > DESCARTE_VOLTA * len(ks):
            res["voltas"]["descartadas"].append(
                [v.numero, "%.0f%% dos pontos a mais de %.0f m da linha"
                 % (100.0 * perdidos / len(ks), PERDIDO_M)])
            continue
        res["voltas"]["livres"] += 1
        if "mapeamento" in v.flags:
            res["voltas"]["mapeamento"] += 1
        vistos = set()
        for i, k in enumerate(ks):
            if k >= 0:
                somar_rodas(v.amostras, i, k)
                vistos.add(k)
        for k in vistos:
            cont[k] += 1
        bordas.extend(limites.eventos(v, validas=[k >= 0 for k in ks]))

    # 2) voltas restritas: só onde o carro está dentro da faixa das livres
    lo_livre, hi_livre = list(lo), list(hi)
    for v, cat, motivo in voltas:
        if cat != "restrita":
            continue
        ks = projecoes[id(v)]
        validas = []
        for i, k in enumerate(ks):
            ok = False
            if k >= 0 and lo_livre[k] is not None:
                c = linha.lateral(k, v.amostras[i][i_x], v.amostras[i][i_z])
                ok = (lo_livre[k] - TOL_RESTRITA_M <= c
                      <= hi_livre[k] + TOL_RESTRITA_M)
            validas.append(ok)
        aceitas = sum(validas)
        if aceitas < 0.2 * len(ks):
            res["voltas"]["descartadas"].append(
                [v.numero, "%s; só %.0f%% dentro da faixa das voltas livres"
                 % (motivo, 100.0 * aceitas / max(1, len(ks)))])
            continue
        res["voltas"]["restritas"] += 1
        for i, k in enumerate(ks):
            if validas[i]:
                somar_rodas(v.amostras, i, k)
        bordas.extend(limites.eventos(v, validas=validas))

    # Onde um pneu esteve fora, a borda está antes dele. Só conta o que fica
    # além da faixa confirmada: um G "por dentro" de onde outra roda passou
    # no asfalto é contradição (amostra no meio da troca), não informação.
    fe: List[Optional[float]] = [None] * n
    fd: List[Optional[float]] = [None] * n
    for k in range(n):
        if not fora[k]:
            continue
        de_fora_dir = [o for o in fora[k] if o > max(0.0, hi[k] or 0.0)]
        de_fora_esq = [o for o in fora[k] if o < min(0.0, lo[k] or 0.0)]
        if de_fora_dir:
            fd[k] = min(de_fora_dir)
        if de_fora_esq:
            fe[k] = max(de_fora_esq)

    def r2(lista):
        return [None if x is None else round(x, 2) for x in lista]

    res["linha"] = [[round(x, 2), round(z, 2)] for x, z in linha.p]
    res["lo"], res["hi"], res["fe"], res["fd"] = r2(lo), r2(hi), r2(fe), r2(fd)
    res["n"] = cont
    res["bordas"] = [[round(e["x"], 2), round(e["z"], 2), e["lado"], e["tipo"]]
                     for e in bordas]
    return res


# ---------------------------------------------------------------------------
# montagem: todas as sessões numa referência só
# ---------------------------------------------------------------------------
def _comparar(linha: Sequence[Sequence[float]], ref: Linha) -> Dict[str, float]:
    """Quanto a linha de uma sessão concorda com a referência.

    `fora`: fração dos pontos perdidos (a mais de 25 m) ou a mais de 15 m de
    lado — outra pista, ou outra variante (com ou sem chicane). Volta de
    mapeamento rente à borda de fora fica a até ~12 m da linha de corrida.
    `sentido`: ~1 no mesmo sentido, ~-1 ao contrário.
    """
    ks = projetar(ref, [p[0] for p in linha], [p[1] for p in linha])
    fora, dists, avanco, ant = 0, [], 0, None
    for j, k in enumerate(ks):
        if k < 0:
            fora += 1
            continue
        d = abs(ref.lateral(k, linha[j][0], linha[j][1]))
        dists.append(d)
        if d > FORA_DA_LINHA_M:
            fora += 1
        if ant is not None:
            passo = (k - ant) % ref.n
            if passo > ref.n // 2:
                passo -= ref.n
            if abs(passo) <= ref.n // 4:
                avanco += passo
        ant = k
    return {"fora": fora / float(max(1, len(ks))),
            "dist": _mediana(dists) if dists else float("inf"),
            "sentido": max(-1.0, min(1.0, avanco / float(ref.n)))}


def _no_tracado_conhecido(pista: str, linha: Sequence[Sequence[float]]
                          ) -> Optional[float]:
    """Fração da linha que cai no traçado de referência da pista (a até uma
    célula de 16 m), ou None se a pista não tem traçado — nem na base, nem
    entre as que você adicionou."""
    return tracks.no_tracado(pista, [linha])


def _filtrar_bordas(por_k: List[List[float]]
                    ) -> Tuple[List[Optional[float]], List[int], int, int]:
    """Mediana por ponto, depois de tirar o que destoa dos vizinhos.

    Junta os valores de ±`JANELA` pontos (10 m), acha mediana e MAD, e
    descarta o que está a mais de max(3 × MAD, 0,6 m) dela — um pneu que
    cruzou a pintura do pit lane, um ponto projetado no trecho errado.
    Devolve também quantos pontos sustentam cada mediana (o grupo de 10 m).
    """
    n = len(por_k)
    saida: List[Optional[float]] = [None] * n
    apoio = [0] * n
    usados = descartados = 0
    for k in range(n):
        if not por_k[k]:
            continue
        pool = []
        for j in range(k - JANELA, k + JANELA + 1):
            pool.extend(por_k[j % n])
        m = _mediana(pool)
        mad = _mediana([abs(v - m) for v in pool])
        lim = max(MAD_K * 1.4826 * mad, MAD_MIN_M)
        aceitos = [v for v in por_k[k] if abs(v - m) <= lim]
        usados += len(aceitos)
        descartados += len(por_k[k]) - len(aceitos)
        if aceitos:
            saida[k] = _mediana(aceitos)
            apoio[k] = sum(1 for v in pool if abs(v - m) <= lim)
    return saida, apoio, usados, descartados


def _lacunas(off: Sequence[Optional[float]], max_lacuna: int
             ) -> List[Optional[float]]:
    """Interpola lacunas de até `max_lacuna` pontos (volta fechada)."""
    off = list(off)
    limites._preencher(off, max_lacuna)
    return off


def _suavizar(v: List[float], janela: int = 2) -> List[float]:
    n = len(v)
    med = [_mediana([v[(k + j) % n] for j in range(-janela, janela + 1)])
           for k in range(n)]
    return [(med[(k - 1) % n] + med[k] + med[(k + 1) % n]) / 3.0 for k in range(n)]


def _media_movel(v: Sequence[float], janela: int) -> List[float]:
    n = len(v)
    soma = sum(v[j % n] for j in range(-janela, janela + 1))
    saida = []
    for k in range(n):
        saida.append(soma / (2 * janela + 1))
        soma += v[(k + janela + 1) % n] - v[(k - janela) % n]
    return saida


def _escolher_referencia(candidatas: Dict[str, Dict[str, Any]],
                         linhas: Dict[str, Linha], chaves: List[str]) -> str:
    """A linha que mais concorda com as outras. Sessão de mapeamento só se
    não houver outra: a linha dela vai rente a uma borda. Com duas sessões
    que discordam, não há maioria: fica a de mais voltas livres."""
    def custo(c):
        total = 0.0
        for o in [o for o in chaves if o != c][:8]:
            cmp = _comparar(candidatas[o]["linha"], linhas[c])
            total += 100.0 * cmp["fora"] + min(cmp["dist"], 25.0)
            if cmp["sentido"] < 0.5:          # mesmo lugar, sentido contrário
                total += 100.0
        return total

    def mapeamento(c):
        v = candidatas[c]["voltas"]
        return v.get("mapeamento", 0) * 2 > v["livres"]

    return min(chaves, key=lambda c: (mapeamento(c), custo(c),
                                      -candidatas[c]["voltas"]["livres"], c))


def montar(resumos: Dict[str, Dict[str, Any]], pista: str = "",
           pontos_extra: Sequence[Sequence[Any]] = ()) -> Dict[str, Any]:
    """Junta as sessões num mapa: referência, bordas e de onde veio cada uma.

    `pontos_extra`: bordas que não vêm do resumo de uma sessão (levantamento
    importado, pontos aprendidos antes do mapa), no formato de `limites`:
    [x, z, lado, tipo].
    """
    candidatas = {c: r for c, r in resumos.items() if r.get("linha")}
    if not candidatas:
        return {}
    linhas = {c: Linha(r["linha"]) for c, r in candidatas.items()}

    # --- sessões que não são desta pista ---
    divergentes: Dict[str, str] = {}
    if pista:
        for c, r in candidatas.items():
            frac = _no_tracado_conhecido(pista, r["linha"])
            if frac is not None and frac < 0.8:
                divergentes[c] = ("só %.0f%% da linha no traçado conhecido da "
                                  "pista" % (100 * frac))
    restantes = sorted(c for c in candidatas if c not in divergentes)
    if not restantes:
        return {"divergentes": divergentes}
    chave_ref = _escolher_referencia(candidatas, linhas, restantes)
    ref = linhas[chave_ref]
    n = ref.n

    aceitas = []
    for c in restantes:
        if c == chave_ref:
            aceitas.append(c)
            continue
        cmp = _comparar(candidatas[c]["linha"], ref)
        if cmp["fora"] > DIVERGENCIA_MAX:
            divergentes[c] = ("%.0f%% da linha fora do traçado das outras sessões"
                              % (100 * cmp["fora"]))
        elif cmp["sentido"] < 0.5:
            divergentes[c] = "no sentido contrário das outras sessões"
        else:
            aceitas.append(c)

    # --- o que cada sessão viu, levado para a referência ---
    vals = {chave: [[] for _ in range(n)] for chave in ("lo", "hi", "fe", "fd")}
    cont = [0] * n
    bordas_sessoes: List[Sequence[Sequence[Any]]] = []
    voltas = {"livres": 0, "restritas": 0, "mapeamento": 0, "descartadas": 0}
    for c in aceitas:
        r = candidatas[c]
        linha = linhas[c]
        ks = projetar(ref, [p[0] for p in linha.p], [p[1] for p in linha.p])
        extremos: Dict[str, Dict[int, float]] = {ch: {} for ch in vals}
        n_k: Dict[int, int] = {}
        for j, k in enumerate(ks):
            if k < 0:
                continue
            for ch, pior in (("lo", min), ("hi", max), ("fe", max), ("fd", min)):
                valor = r[ch][j] if j < len(r.get(ch) or ()) else None
                if valor is None:
                    continue
                x, z = linha.ponto(j, valor)
                off = ref.lateral(k, x, z)
                g = extremos[ch]
                g[k] = off if k not in g else pior(g[k], off)
            n_k[k] = max(n_k.get(k, 0), r["n"][j])
        for ch, g in extremos.items():
            for k, v in g.items():
                vals[ch][k].append(v)
        for k, v in n_k.items():
            cont[k] += v
        bordas_sessoes.append(r.get("bordas") or [])
        for ch in voltas:
            v = r["voltas"].get(ch, 0)
            voltas[ch] += len(v) if isinstance(v, list) else v

    # --- bordas medidas ---
    # Três classes: "ext" (fim do que se pode usar: zebra | fora, asfalto |
    # fora), "lin" (asfalto | zebra) e "imp" (fim do asfalto, de levantamento
    # importado — cai na linha da zebra onde há zebra, ~1 m antes da nossa
    # borda de fora; só entra onde não há medida própria).
    bordas_pts = limites.juntar(*bordas_sessoes, pontos_extra)
    coletas = {(lado, classe): [[] for _ in range(n)]
               for lado in ("dir", "esq") for classe in ("ext", "lin", "imp")}
    fora_ref = 0
    for p in bordas_pts:
        x, z, lado, tipo = p[0], p[1], p[2], p[3]
        k, d2 = ref.proximo(x, z)
        if k < 0 or d2 > PERDIDO_M ** 2:
            fora_ref += 1
            continue
        off = ref.lateral(k, x, z)
        # A borda é do lado do pneu que a marcou. Pode cair um pouco do outro
        # lado da referência — no ápice, a volta de referência passou com as
        # rodas na zebra —, mas não muito.
        if (off if lado == "dir" else -off) < -LADO_ERRADO_M:
            fora_ref += 1
            continue
        classe = ("imp" if tipo == "asfalto"
                  else "ext" if tipo in limites.EXTERNOS else "lin")
        coletas[(lado, classe)][k].append(off)
    medidas, apoios = {}, {}
    usados = descartados = 0
    for chave, por_k in coletas.items():
        medidas[chave], apoios[chave], u, d = _filtrar_bordas(por_k)
        usados += u
        descartados += d

    larguras = []
    for lado, sinal in (("dir", 1.0), ("esq", -1.0)):
        for ext, lin in zip(medidas[(lado, "ext")], medidas[(lado, "lin")]):
            if ext is not None and lin is not None and 0.2 < sinal * (ext - lin) < 2.0:
                larguras.append(sinal * (ext - lin))
    zebra = _mediana(larguras) if larguras else 0.8

    # --- faixa usada × borda medida: quem está certo onde discordam ---
    # Pneu na pista bem além da borda medida: se a borda tem apoio (3+ pontos
    # no trecho), o pneu estava em outro asfalto (pit lane, área de escape);
    # se é um ponto solto, o ponto é que está errado.
    faixa_descartada = 0
    faixa, limite_fora = {}, {}
    for lado, sinal, ch_on, ch_off in (("dir", 1.0, "hi", "fd"),
                                       ("esq", -1.0, "lo", "fe")):
        ext = medidas[(lado, "ext")]
        saida: List[Optional[float]] = [None] * n
        for k in range(n):
            ok = vals[ch_on][k]
            if ext[k] is not None:
                alem = [v for v in ok if sinal * (v - ext[k]) > TOL_BORDA_M]
                if alem and apoios[(lado, "ext")][k] < 3:
                    ext[k] = None
                    descartados += 1
                elif alem:
                    ok = [v for v in ok if v not in alem]
                    faixa_descartada += len(alem)
            if ok:
                saida[k] = max(ok) if sinal > 0 else min(ok)
        faixa[lado] = _lacunas(saida, LACUNA_MAX)
        limite_fora[lado] = [
            (min(v) if sinal > 0 else max(v)) if v else None
            for v in ([o for o in vals[ch_off][k]
                       if faixa[lado][k] is None or sinal * (o - faixa[lado][k]) > 0]
                      for k in range(n))]

    # --- borda cercada pelos pneus (carro montado na borda) ---
    # Um pneu no asfalto ou na zebra (a faixa) e outro fora dele, logo além
    # (o limite de fora), a menos de MONTADA_MAX_M um do outro: a borda está
    # entre os dois. Fica no meio, com erro de no máximo metade do cerco.
    # É o que o "Mapear limites" mais produz — na sessão real de Suzuka
    # (08/11/2026) o carro ficou montado na borda em 70-74% das voltas, e
    # só a troca de piso de cada pneu virava medida: 23% e 11% (0.15.0).
    montada: Dict[str, List[Optional[float]]] = {}
    for lado, sinal in (("dir", 1.0), ("esq", -1.0)):
        m_l: List[Optional[float]] = [None] * n
        for k in range(n):
            fx, lf = faixa[lado][k], limite_fora[lado][k]
            if (fx is not None and lf is not None
                    and 0.0 < sinal * (lf - fx) <= MONTADA_MAX_M):
                m_l[k] = (fx + lf) / 2.0
        montada[lado] = m_l

    # --- borda final ---
    # Interpolar entre duas medidas só vale onde os pneus continuaram perto
    # daquela borda: rodando numa zebra comprida, sim; entre os ápices de
    # um S, não — a referência é uma linha de corrida, que atravessa a pista
    # entre um ápice e outro, e a borda interpolada passava no meio do
    # asfalto (Road Atlanta, curvas 3-5: 4 m de pista onde há 12).
    off: Dict[str, List[Optional[float]]] = {}
    fontes: Dict[str, List[str]] = {}
    for lado, sinal in (("dir", 1.0), ("esq", -1.0)):
        ext, lin = medidas[(lado, "ext")], medidas[(lado, "lin")]
        imp = medidas[(lado, "imp")]
        o: List[Optional[float]] = [None] * n
        f = ["E"] * n
        mais_fora = max if sinal > 0 else min
        for k in range(n):
            fx = faixa[lado][k]
            # Linha de zebra por dentro de onde outros pneus andaram na
            # pista não é a borda: é pintura ou zebra no meio do asfalto
            # (Autopolis: pneu direito cruzando T|C a -0,5 m, com outras
            # voltas no asfalto a +2,8 m — e o levantamento com a borda a
            # 11 m).
            lin_k = lin[k]
            if (lin_k is not None and fx is not None
                    and sinal * (fx - lin_k) > zebra + TOL_BORDA_M):
                lin_k = None
            if ext[k] is not None:
                o[k], f[k] = ext[k], "M"
            elif lin_k is not None:
                o[k], f[k] = lin_k + sinal * zebra, "L"
                if fx is not None:                  # zebra mais larga aqui
                    o[k] = mais_fora(o[k], fx)
        # Buraco de até 10 m entre duas medidas próprias: a borda não muda
        # de lugar nesse espaço, interpola sempre — e isso vale mais que o
        # levantamento importado, que mede outra coisa (o fim do asfalto).
        pequenas = _lacunas(o, LACUNA_CURTA)
        for k in range(n):
            if o[k] is None and pequenas[k] is not None:
                o[k], f[k] = pequenas[k], "I"
        # cercada pelos pneus: vale mais que o levantamento importado (que
        # mede o fim do asfalto, não a borda) e que a interpolação longa
        for k in range(n):
            if o[k] is None and montada[lado][k] is not None:
                o[k], f[k] = montada[lado][k], "B"
        for k in range(n):
            if o[k] is not None or imp[k] is None:
                continue
            # fim do asfalto importado; se os nossos pneus passaram além
            # dele na pista, ali há zebra
            fx = faixa[lado][k]
            o[k], f[k] = imp[k], "C"
            if fx is not None and sinal * (fx - imp[k]) > 0.2:
                o[k] = mais_fora(imp[k] + sinal * zebra, fx)
        # Mais longo, até 60 m: só onde os pneus seguiram perto da borda.
        curtas = _lacunas(o, LACUNA_MAX)
        for k in range(n):
            if o[k] is not None or curtas[k] is None or faixa[lado][k] is None:
                continue
            alem = sinal * (curtas[k] - faixa[lado][k])
            if -TOL_BORDA_M <= alem <= zebra + PERTO_DA_BORDA_M:
                o[k], f[k] = curtas[k], "I"
        for k in range(n):                          # nunca por dentro da faixa
            if f[k] == "I" and faixa[lado][k] is not None:
                o[k] = mais_fora(o[k], faixa[lado][k])
        off[lado], fontes[lado] = o, f

    # Onde não há medida, a borda fica logo além do pneu mais de fora de
    # todas as voltas, sem passar de onde um pneu já esteve fora. Não se
    # inventa asfalto: a largura medida nos dois lados não serve para
    # alargar o resto — onde os dois lados são medidos é justamente nos
    # ápices e nas chicanes, que a seção perpendicular corta estreita
    # (Road Atlanta: 5,9 m de mediana ali, contra ~12 m de pista).
    # Cada sessão nova alarga a faixa; "Mapear limites" mede a borda.
    estimada = {}
    for lado, sinal in (("dir", 1.0), ("esq", -1.0)):
        fx = _lacunas(faixa[lado], n)
        est: List[float] = []
        for k in range(n):
            if fx[k] is None:
                est.append(sinal * LARGURA_PADRAO_M)
                continue
            v = fx[k] + sinal * MARGEM_ESTIMADA_M
            if limite_fora[lado][k] is not None:
                v = ((max(fx[k], min(v, limite_fora[lado][k]))) if sinal > 0
                     else min(fx[k], max(v, limite_fora[lado][k])))
            est.append(v)
        estimada[lado] = est
        off[lado] = [est[k] if o is None else o for k, o in enumerate(off[lado])]

    # A estimativa ponto a ponto pula com a faixa (o pneu mais de fora muda
    # de volta para volta); no trecho estimado, média de 30 m, sem entrar
    # na faixa usada.
    final = {}
    for lado, sinal in (("dir", 1.0), ("esq", -1.0)):
        v = _suavizar(off[lado])
        longo = _media_movel(v, 7)
        for k in range(n):
            if fontes[lado][k] == "E":
                v[k] = (max if sinal > 0 else min)(longo[k], estimada[lado][k])
        final[lado] = v

    def cobertura(f, letras):
        return sum(1 for x in f if x in letras) / float(n)

    larg = [final["dir"][k] - final["esq"][k] for k in range(n)]
    return {
        "versao": VERSAO, "montagem": MONTAGEM, "pista": pista,
        "atualizado": datetime.now().isoformat(timespec="seconds"),
        "passo_m": PASSO_M, "referencia_de": chave_ref,
        "referencia": [[round(x, 2), round(z, 2)] for x, z in ref.p],
        "dir": [round(v, 2) for v in final["dir"]],
        "esq": [round(v, 2) for v in final["esq"]],
        "fonte_dir": "".join(fontes["dir"]), "fonte_esq": "".join(fontes["esq"]),
        "faixa_dir": [None if v is None else round(v, 2) for v in faixa["dir"]],
        "faixa_esq": [None if v is None else round(v, 2) for v in faixa["esq"]],
        "voltas_por_ponto": cont,
        "largura_zebra": round(zebra, 2),
        "largura_mediana": round(_mediana(larg), 2),
        "sessoes": aceitas, "divergentes": divergentes,
        "estat": {
            "voltas": voltas,
            "bordas_usadas": usados, "bordas_descartadas": descartados,
            "bordas_fora_da_referencia": fora_ref,
            "faixa_descartada": faixa_descartada,
            "medida_dir": cobertura(fontes["dir"], "ML"),
            "medida_esq": cobertura(fontes["esq"], "ML"),
            "importada_dir": cobertura(fontes["dir"], "C"),
            "importada_esq": cobertura(fontes["esq"], "C"),
            "interpolada_dir": cobertura(fontes["dir"], "I"),
            "interpolada_esq": cobertura(fontes["esq"], "I"),
            "montada_dir": cobertura(fontes["dir"], "B"),
            "montada_esq": cobertura(fontes["esq"], "B"),
        },
    }


# ---------------------------------------------------------------------------
# um arquivo por pista
# ---------------------------------------------------------------------------
def arquivo(pista: str) -> str:
    return os.path.join(PASTA, (tracks.normalizar_nome(pista) or "pista") + ".json")


def ler(pista: str) -> Dict[str, Any]:
    """{"pista", "sessoes": {chave: resumo}, "mapa": {...}} — vazio se não há."""
    try:
        with open(arquivo(pista), "r", encoding="utf-8") as fh:
            d = json.load(fh)
    except FileNotFoundError:
        return {"pista": pista, "sessoes": {}, "mapa": {}}
    except (OSError, ValueError) as exc:
        _reg.error("não li o mapa de %s (%s): %s", pista, arquivo(pista), exc)
        return {"pista": pista, "sessoes": {}, "mapa": {}}
    d.setdefault("sessoes", {})
    d.setdefault("mapa", {})
    return d


def _gravar(pista: str, d: Dict[str, Any]) -> bool:
    """Grava por arquivo temporário + troca: um mapa pela metade nunca fica
    no lugar do inteiro, e quem lê ao mesmo tempo vê um ou outro."""
    caminho = arquivo(pista)
    tmp = caminho + ".tmp"
    try:
        os.makedirs(PASTA, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, separators=(",", ":"))
        os.replace(tmp, caminho)
        _cache.pop(caminho, None)
        return True
    except OSError as exc:
        # sem isto o que a sessão ensinou do mapa some sem aviso
        _reg.error("não gravei o mapa de %s em %s: %s", pista, caminho, exc)
        return False


def _remontar(pista: str, d: Dict[str, Any]) -> Dict[str, Any]:
    d["pista"] = pista
    d["mapa"] = montar(d["sessoes"], pista, limites.pontos_da_pista(pista))
    _gravar(pista, d)
    m = d["mapa"]
    if m.get("referencia"):
        e = m["estat"]
        _reg.info("mapa de %s: %d sessão(ões), %d divergente(s); borda medida "
                  "%.0f%%/%.0f%% (esq/dir); %d ponto(s) de borda descartados",
                  pista, len(m["sessoes"]), len(m["divergentes"]),
                  100 * e["medida_esq"], 100 * e["medida_dir"],
                  e["bordas_descartadas"])
    return m


def contribuir(pista: str, sessao: Session, forcar: bool = False
               ) -> Dict[str, Any]:
    """Soma a sessão ao mapa da pista e remonta. Devolve o mapa.

    Abrir de novo a mesma sessão, sem mudar nada, não refaz nada; mudar uma
    marcação (um box marcado à mão) refaz o resumo dela.
    """
    pista = (pista or "").strip()
    if not pista:
        return {}
    with _trava:
        d = ler(pista)
        chave = chave_sessao(sessao)
        antigo = d["sessoes"].get(chave)
        if (not forcar and antigo and d["mapa"]
                and antigo.get("assinatura") == assinatura(sessao)):
            if d["mapa"].get("montagem", 1) == MONTAGEM:
                return d["mapa"]
            # resumo igual, montagem antiga: só remonta
            _reg.info("mapa de %s montado pela versão %s da montagem: remontando",
                      pista, d["mapa"].get("montagem", 1))
            return _remontar(pista, d)
        d["sessoes"][chave] = resumir_sessao(sessao)
        return _remontar(pista, d)


def remontar(pista: str) -> Dict[str, Any]:
    """Remonta com o que já está guardado (depois de importar bordas)."""
    with _trava:
        d = ler(pista)
        if not d["sessoes"]:
            return {}
        return _remontar(pista, d)


def remover_sessao(pista: str, chave: str) -> Dict[str, Any]:
    with _trava:
        d = ler(pista)
        if d["sessoes"].pop(chave, None) is None:
            return d["mapa"]
        return _remontar(pista, d)


def existe(pista: str) -> bool:
    return bool(pista) and os.path.exists(arquivo(pista))


def sessoes_da_pista(pista: str, pasta: Optional[str] = None
                     ) -> List[Dict[str, Any]]:
    """Os arquivos de sessão desta pista: pela pista informada, ou pelo
    reconhecimento automático confiante quando não foi informada."""
    pasta = pasta or ses.SESSION_DIR
    alvo = tracks.normalizar_nome(pista)
    saida = []
    if not alvo or not os.path.isdir(pasta):
        return saida
    for nome in sorted(os.listdir(pasta)):
        if not nome.endswith(".db"):
            continue
        caminho = os.path.join(pasta, nome)
        try:
            con = sqlite3.connect(caminho)
            try:
                cur = con.execute("SELECT * FROM sessao")
                linha = dict(zip([c[0] for c in cur.description], cur.fetchone()))
            finally:
                con.close()
        except (sqlite3.Error, TypeError) as exc:
            _reg.warning("ignorando %s ao varrer a pista: %s", nome, exc)
            continue
        rotulo = linha.get("pista") or ""
        if not rotulo and (linha.get("pista_confianca") or 0) >= 0.8:
            rotulo = linha.get("pista_auto") or ""
        if tracks.normalizar_nome(rotulo) == alvo:
            saida.append({"caminho": caminho, "arquivo": nome,
                          "chave": linha.get("criada_em") or nome})
    return saida


def varrer(pista: str, pasta: Optional[str] = None,
           progresso: Optional[Callable[[int, int, str], None]] = None
           ) -> Dict[str, Any]:
    """Refaz o resumo de todas as sessões gravadas desta pista e remonta.

    Sessões que já saíram da pasta continuam no mapa: o que elas ensinaram
    não depende do arquivo. (Para tirar uma, `remover_sessao`.)
    """
    pista = (pista or "").strip()
    arquivos = sessoes_da_pista(pista, pasta)
    with _trava:
        d = ler(pista)
        feitas = set()
        for i, item in enumerate(arquivos):
            if progresso:
                progresso(i, len(arquivos), item["arquivo"])
            if item["chave"] in feitas:          # cópia da mesma sessão
                continue
            try:
                sessao = ses.carregar(item["caminho"])
                d["sessoes"][chave_sessao(sessao)] = resumir_sessao(sessao)
                feitas.add(chave_sessao(sessao))
            except Exception:
                _reg.exception("falha ao somar %s ao mapa de %s",
                               item["arquivo"], pista)
        if not d["sessoes"]:
            return {}
        return _remontar(pista, d)


# ---------------------------------------------------------------------------
# para o desenho
# ---------------------------------------------------------------------------
def _em_cache(pista: str) -> Optional[Tuple[Dict[str, Any], Linha, Dict[str, Any]]]:
    """(mapa, referência, corredor) da pista, relidos só quando o arquivo
    muda: a aba Voltas pede o corredor a cada volta clicada."""
    caminho = arquivo(pista)
    try:
        mtime = os.path.getmtime(caminho)
    except OSError:
        return None
    guardado = _cache.get(caminho)
    if guardado and guardado[0] == mtime:
        return guardado[1]
    m = ler(pista).get("mapa") or {}
    feito = None
    if m.get("referencia"):
        ref = Linha(m["referencia"])
        mais = [ref.ponto(k, o) for k, o in enumerate(m["dir"])]
        menos = [ref.ponto(k, o) for k, o in enumerate(m["esq"])]
        larg = [d - e for d, e in zip(m["dir"], m["esq"])]
        e = m["estat"]
        # Os nomes de `tracks.corredor`: lá "borda_esq" é o lado + da
        # normal, que é o dos pneus DIREITOS. O lado certo está em "fontes".
        corr = {"referencia": ref.p, "borda_esq": mais, "borda_dir": menos,
                "fontes": {"borda_esq": m["fonte_dir"],
                           "borda_dir": m["fonte_esq"]},
                "largura": larg, "largura_media": sum(larg) / len(larg),
                "voltas_usadas": (e["voltas"]["livres"]
                                  + e["voltas"]["restritas"]),
                "medido": {"cobertura_dir": (e["medida_dir"]
                                             + e.get("importada_dir", 0)),
                           "cobertura_esq": (e["medida_esq"]
                                             + e.get("importada_esq", 0)),
                           "pontos": e["bordas_usadas"],
                           "largura_zebra": m.get("largura_zebra", 0.8)},
                "mapa": m}
        feito = (m, ref, corr)
    _cache[caminho] = (mtime, feito)
    return feito


def corredor(pista: str, conferir: Optional[Session] = None
             ) -> Optional[Dict[str, Any]]:
    """O mapa no formato de `tracks.corredor`, para o `MapaPista`.

    Com `conferir`, só devolve se as voltas da sessão passam pelo mapa — uma
    sessão com a pista errada não pode ser desenhada sobre o mapa de outra.
    """
    feito = _em_cache(pista) if pista else None
    if feito is None:
        return None
    m, ref, corr = feito
    if conferir is not None and not _passa_pelo_mapa(conferir, ref):
        return None
    return corr


def _passa_pelo_mapa(sessao: Session, ref: Linha, minimo: float = 0.8) -> bool:
    """A volta mais típica da sessão (umas 500 amostras dela) cai no mapa?"""
    voltas = [v for v in (sessao.voltas_incluidas or sessao.voltas)
              if len(v.amostras) >= 60]
    if not voltas:
        return False
    v = max(voltas, key=lambda x: x.distancia_m)
    ix, iz = _I["pos_x"], _I["pos_z"]
    passo = max(1, len(v.amostras) // 500)
    total = perto = 0
    for a in v.amostras[::passo]:
        k, d2 = ref.proximo(a[ix], a[iz])
        total += 1
        perto += k >= 0 and d2 <= PERDIDO_M ** 2
    return perto >= minimo * total


def resumo_texto(corr: Dict[str, Any]) -> str:
    """Frase para o relatório: de onde vem o mapa e quanto é medido."""
    m = corr.get("mapa") or {}
    if not m:
        return limites.resumo(corr)
    e = m["estat"]
    v = e["voltas"]
    texto = ("Mapa da pista com %d sessão(ões) e %d volta(s). Borda medida "
             "pelos seus pneus em %.0f%% da volta do lado esquerdo e %.0f%% do "
             "direito" % (len(m["sessoes"]), v["livres"] + v["restritas"],
                          100 * e["medida_esq"], 100 * e["medida_dir"]))
    if e.get("montada_esq", 0) + e.get("montada_dir", 0) > 0:
        texto += (", cercada pelos pneus (carro montado na borda) em mais "
                  "%.0f%% e %.0f%%" % (100 * e["montada_esq"], 100 * e["montada_dir"]))
    if e.get("importada_esq", 0) + e.get("importada_dir", 0) > 0:
        texto += (", por levantamento importado em mais %.0f%% e %.0f%%"
                  % (100 * e["importada_esq"], 100 * e["importada_dir"]))
    if e["interpolada_esq"] + e["interpolada_dir"] > 0:
        texto += (", interpolada em mais %.0f%% e %.0f%%"
                  % (100 * e["interpolada_esq"], 100 * e["interpolada_dir"]))
    texto += "; no resto, logo além de onde as voltas passaram."
    descartes = []
    if m["divergentes"]:
        descartes.append("%d sessão(ões) que não batem com as outras"
                         % len(m["divergentes"]))
    if v["descartadas"]:
        descartes.append("%d volta(s) de box ou fora do traçado"
                         % v["descartadas"])
    if e["bordas_descartadas"]:
        descartes.append("%d ponto(s) de borda que destoavam"
                         % e["bordas_descartadas"])
    if descartes:
        texto += " Ficaram de fora: " + ", ".join(descartes) + "."
    return texto

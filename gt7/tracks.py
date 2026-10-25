"""Identificação da pista e estimativa dos limites do asfalto.

O pacote do GT7 **não** traz identificação de circuito nem a geometria da pista.
O que dá para fazer, e é o que este módulo faz:

1. **Reconhecer a pista** cruzando o que a telemetria mede (comprimento da volta,
   número de curvas, se é oval, formato do traçado) com a base oficial de 122
   circuitos do jogo (`dados/course.csv`, extraída por ddm999/gt7info).
2. **Aprender** — quando você confirma a pista, a assinatura de forma fica salva
   em `dados/pistas_conhecidas.json` e nas próximas vezes o reconhecimento é
   imediato e exato.
3. **Estimar os limites do asfalto** a partir do envelope das suas voltas,
   ancorado nos pontos em que a telemetria reporta zebra ou grama sob os pneus
   (campo `surfaceType` do pacote C). Quanto mais voltas e mais variação de
   traçado, mais perto do limite real.

Os limites são uma **estimativa** honesta: não existe base pública com o
polígono real das pistas do GT7.
"""

from __future__ import annotations

import csv
import json
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import log

_reg = log.obter("pistas")

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "dados")
COURSE_CSV = os.path.join(DATA_DIR, "course.csv")
CONHECIDAS = os.path.join(DATA_DIR, "pistas_conhecidas.json")
COURSE_URL = "https://ddm999.github.io/gt7info/data/db/course.csv"

# largura típica de um carro de corrida; usada para converter a linha percorrida
# na faixa que o carro realmente ocupa
LARGURA_CARRO = 1.95
N_ASSINATURA = 64


# ---------------------------------------------------------------------------
# base oficial de circuitos
# ---------------------------------------------------------------------------
_pistas: Optional[List[Dict[str, Any]]] = None


def catalogo() -> List[Dict[str, Any]]:
    global _pistas
    if _pistas is not None:
        return _pistas
    out: List[Dict[str, Any]] = []
    try:
        with open(COURSE_CSV, newline="", encoding="utf-8") as fh:
            for linha in csv.DictReader(fh):
                try:
                    out.append({
                        "id": int(linha["ID"]),
                        "nome": linha["Name"].strip(),
                        "categoria": linha.get("Category", ""),
                        "comprimento": int(linha["Length"] or 0),
                        "reta_maior": int(linha.get("LongestStraight") or 0),
                        "desnivel": float(linha.get("ElevationDiff") or 0),
                        "curvas": int(linha.get("NumCorners") or 0),
                        "oval": (linha.get("IsOval") or "0") == "1",
                        "invertida": (linha.get("IsReverse") or "0") == "1",
                    })
                except (ValueError, KeyError):
                    continue
    except OSError as exc:
        # Sem a base o reconhecimento de pista simplesmente nunca acerta.
        _reg.error("nao foi possivel ler a base de circuitos: %s", exc)
    _pistas = out
    return out


def nomes() -> List[str]:
    return sorted({p["nome"] for p in catalogo()})


# ---------------------------------------------------------------------------
# assinatura de forma (invariante a rotação e escala)
# ---------------------------------------------------------------------------
def assinatura_forma(pontos: Sequence[Tuple[float, float]],
                     n: int = N_ASSINATURA) -> List[float]:
    """Sequência de mudanças de direção ao longo da volta, normalizada.

    Não depende de onde fica a largada nem da orientação do mapa: o que a
    identifica é a sequência de curvas.
    """
    if len(pontos) < n + 2:
        return []
    # reamostra por comprimento de arco
    acum = [0.0]
    for i in range(1, len(pontos)):
        acum.append(acum[-1] + math.dist(pontos[i - 1], pontos[i]))
    total = acum[-1]
    if total <= 0:
        return []
    amostra, j = [], 0
    for k in range(n):
        alvo = total * k / n
        while j < len(acum) - 2 and acum[j + 1] < alvo:
            j += 1
        amostra.append(pontos[j])

    sig = []
    for k in range(n):
        a = amostra[(k - 1) % n]
        b = amostra[k]
        c = amostra[(k + 1) % n]
        ang1 = math.atan2(b[1] - a[1], b[0] - a[0])
        ang2 = math.atan2(c[1] - b[1], c[0] - b[0])
        d = (ang2 - ang1 + math.pi) % (2 * math.pi) - math.pi
        sig.append(d)
    return sig


def distancia_forma(a: Sequence[float], b: Sequence[float]) -> float:
    """Diferença entre duas assinaturas, testando todos os pontos de largada."""
    if not a or not b or len(a) != len(b):
        return 9e9
    n = len(a)
    melhor = 9e9
    for desloc in range(n):
        s = sum(abs(a[i] - b[(i + desloc) % n]) for i in range(n)) / n
        melhor = min(melhor, s)
        # o mesmo traçado percorrido ao contrário
        s2 = sum(abs(a[i] + b[(desloc - i) % n]) for i in range(n)) / n
        melhor = min(melhor, s2)
    return melhor


# ---------------------------------------------------------------------------
# pistas já confirmadas por você
# ---------------------------------------------------------------------------
def _ler_conhecidas() -> Dict[str, Any]:
    try:
        with open(CONHECIDAS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _gravar_conhecidas(d: Dict[str, Any]) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    try:
        with open(CONHECIDAS, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2, ensure_ascii=False)
    except OSError as exc:
        # O usuario confirma a pista, a tela diz que gravou, e nada foi gravado.
        _reg.error("nao foi possivel gravar %s: a pista confirmada "
                   "sera esquecida (%s)", CONHECIDAS, exc)


def registrar(nome: str, comprimento_m: float, curvas: int,
              pontos: Sequence[Tuple[float, float]]) -> None:
    """Guarda a assinatura desta pista para reconhecê-la sozinho depois."""
    if not nome:
        return
    d = _ler_conhecidas()
    d[nome] = {
        "comprimento": round(comprimento_m, 1),
        "curvas": curvas,
        "assinatura": [round(x, 4) for x in assinatura_forma(pontos)],
        "vezes": d.get(nome, {}).get("vezes", 0) + 1,
    }
    _gravar_conhecidas(d)


# ---------------------------------------------------------------------------
# identificação
# ---------------------------------------------------------------------------
def medir(lap) -> Dict[str, Any]:
    """Extrai da volta as grandezas que o catálogo também traz.

    Comprimento e número de curvas sozinhos não separam circuitos parecidos
    (Fuji e Autopolis têm quase o mesmo comprimento). A reta mais longa e o
    desnível resolvem quase sempre — e os dois são medidos direto da
    telemetria.
    """
    from . import analysis as an
    alturas = lap.canal("pos_y")
    sway = lap.canal("sway")
    dist = lap.canal("dist_m")

    # Reta mais longa: maior trecho contínuo com pouca aceleração lateral.
    # O limiar é generoso de propósito — em reta real o piloto corrige a
    # direção o tempo todo, e um limiar apertado parte a reta em pedaços.
    maior, ini = 0.0, None
    for i, x in enumerate(sway):
        if abs(x) < 4.0:
            if ini is None:
                ini = i
        else:
            if ini is not None:
                maior = max(maior, dist[i - 1] - dist[ini])
            ini = None
    if ini is not None:
        maior = max(maior, dist[-1] - dist[ini])

    return {
        "comprimento_m": lap.distancia_m,
        "curvas": contar_curvas([c["dist_apex"] for c in an.detectar_curvas(lap)],
                                lap.distancia_m),
        "reta_maior": maior,
        "desnivel": (max(alturas) - min(alturas)) if alturas else 0.0,
    }


def contar_curvas(apices: Sequence[float], volta_m: float,
                  junta_m: float = 60.0) -> int:
    """Curvas como o catálogo conta: ápices a menos de `junta_m` são uma só.

    O detector de curvas acha ÁPICES, e uma curva de raio variável ou de
    ápice duplo tem dois ou três. Em Road Atlanta (12 curvas no catálogo) ele
    achava de 18 a 26 por volta; juntando os próximos, 13 a 15. Também junta
    a curva que atravessa a linha de chegada e aparece nas duas pontas da
    volta (ápice no metro 3 e no 4035 de uma volta de 4040 m).
    """
    grupos: List[List[float]] = []
    for x in sorted(apices):
        if grupos and x - grupos[-1][-1] < junta_m:
            grupos[-1].append(x)
        else:
            grupos.append([x])
    if (len(grupos) > 1 and volta_m > 0
            and grupos[0][0] + volta_m - grupos[-1][-1] < junta_m):
        grupos.pop(0)
    return len(grupos)


def medir_voltas(voltas: Sequence[Any]) -> Dict[str, Any]:
    """`medir` em várias voltas, com a MEDIANA de cada grandeza.

    Uma volta só engana: a contagem de curvas variou de 18 a 26 entre voltas
    da mesma sessão, e a volta mais longa — que era a escolhida — costuma ser
    justamente a do incidente. A média também engana: uma volta de saída que
    não ficou marcada como parcial (3525 m entre voltas de 4040 m) derrubou o
    comprimento em 1%. A mediana ignora as duas.
    """
    medidas = [medir(v) for v in voltas]
    if not medidas:
        return {}

    def mediana(chave):
        vals = sorted(m[chave] for m in medidas)
        n = len(vals)
        return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2.0

    return {"comprimento_m": mediana("comprimento_m"),
            "curvas": int(round(mediana("curvas"))),
            "reta_maior": mediana("reta_maior"),
            "desnivel": mediana("desnivel"),
            "n_voltas": len(medidas)}


def identificar(comprimento_m: float, curvas: int,
                pontos: Sequence[Tuple[float, float]],
                oval: Optional[bool] = None,
                limite: int = 5,
                reta_maior: float = 0.0,
                desnivel: float = 0.0) -> List[Dict[str, Any]]:
    """Ranqueia candidatos para a pista medida. O primeiro é o mais provável.

    Cada candidato traz `confianca` (0 a 1) e `motivo` explicando o palpite.
    """
    sig = assinatura_forma(pontos)
    candidatos: List[Dict[str, Any]] = []

    # 1) pistas que você já confirmou antes — batem por forma, não por tabela
    for nome, info in _ler_conhecidas().items():
        dif_comp = abs(info["comprimento"] - comprimento_m) / max(1.0, comprimento_m)
        dforma = distancia_forma(sig, info.get("assinatura", []))
        if dif_comp < 0.05 and dforma < 0.25:
            conf = max(0.0, 1.0 - dforma * 2.0 - dif_comp * 4.0)
            candidatos.append({
                "nome": nome, "id": None, "comprimento": info["comprimento"],
                "curvas": info["curvas"], "confianca": min(0.99, 0.6 + conf * 0.4),
                "motivo": "já gravada por você (forma %.3f, %+.1f%% no comprimento)"
                          % (dforma, 100 * (comprimento_m - info["comprimento"])
                             / max(1.0, info["comprimento"])),
                "conhecida": True,
            })

    # 2) base oficial: comprimento + número de curvas + oval
    for p in catalogo():
        if not p["comprimento"]:
            continue
        dif = abs(p["comprimento"] - comprimento_m) / p["comprimento"]
        if dif > 0.06:
            continue
        pontos_conf = max(0.0, 1.0 - dif / 0.06) * 0.34
        partes = ["%d m (%+.1f%%)" % (p["comprimento"],
                  100 * (comprimento_m - p["comprimento"]) / p["comprimento"])]

        if p["curvas"] and curvas:
            erro = abs(p["curvas"] - curvas) / max(p["curvas"], curvas)
            pontos_conf += max(0.0, 1.0 - erro * 2.0) * 0.18
            partes.append("%d curvas x %d" % (p["curvas"], curvas))

        # A reta mais longa separa circuitos de comprimento parecido — mas a
        # medida é um PISO: o catálogo conta as dobras feitas de pé embaixo,
        # e a telemetria parte a reta em cada uma delas. Medido: 69% do
        # catálogo em Autopolis, 52% em Road Atlanta. Só erra quem passa do
        # catálogo ou fica abaixo da metade dele; comparar o valor cru dava
        # nota zero à pista certa e Road Atlanta perdia para Willow Springs.
        if p["reta_maior"] and reta_maior > 50:
            lo, hi = 0.5 * p["reta_maior"], 1.1 * p["reta_maior"]
            fora = max(0.0, lo - reta_maior, reta_maior - hi)
            erro = fora / p["reta_maior"]
            pontos_conf += max(0.0, 1.0 - erro * 2.5) * 0.26
            partes.append("reta %d m x %d m" % (p["reta_maior"], round(reta_maior)))

        # desnível é medido direto da altura no pacote
        if p["desnivel"] and desnivel > 3:
            erro = abs(p["desnivel"] - desnivel) / p["desnivel"]
            pontos_conf += max(0.0, 1.0 - erro * 2.0) * 0.22
            partes.append("desnível %d m x %d m" % (p["desnivel"], round(desnivel)))

        if oval is not None and p["oval"] == oval:
            pontos_conf += 0.05
        candidatos.append({
            "nome": p["nome"], "id": p["id"], "comprimento": p["comprimento"],
            "curvas": p["curvas"], "confianca": round(min(1.0, pontos_conf), 3),
            "motivo": "catálogo: " + ", ".join(partes),
            "conhecida": False,
        })

    candidatos.sort(key=lambda c: -c["confianca"])
    # tira duplicados por nome, mantendo o de maior confiança
    vistos, saida = set(), []
    for c in candidatos:
        if c["nome"] in vistos:
            continue
        vistos.add(c["nome"])
        saida.append(c)
    return saida[:limite]


# ---------------------------------------------------------------------------
# limites estimados do asfalto
# ---------------------------------------------------------------------------
def corredor(tracados: List[Sequence[Tuple[float, float]]],
             marcas_borda: Optional[List[Sequence[int]]] = None,
             n: int = 260,
             folga: float = 1.2) -> Dict[str, Any]:
    """Estima a faixa de asfalto a partir de várias voltas.

    `tracados` são as voltas já reamostradas para o MESMO número de pontos.
    `marcas_borda[i][k]` != 0 indica que naquele ponto da volta i o carro
    pisou em zebra ou saiu — esses pontos empurram a borda daquele lado.

    Devolve a linha de referência, as bordas esquerda/direita e a largura
    estimada em cada ponto.
    """
    tracados = [t for t in tracados if len(t) >= n]
    if not tracados:
        return {}
    m = min(len(t) for t in tracados)
    n = min(n, m)
    tracados = [list(t[:n]) for t in tracados]

    # linha de referência = média das voltas ponto a ponto
    ref = []
    for k in range(n):
        ref.append((sum(t[k][0] for t in tracados) / len(tracados),
                    sum(t[k][1] for t in tracados) / len(tracados)))

    # normal em cada ponto
    normais = []
    for k in range(n):
        a, b = ref[(k - 1) % n], ref[(k + 1) % n]
        tx, tz = b[0] - a[0], b[1] - a[1]
        norma = math.hypot(tx, tz) or 1.0
        normais.append((-tz / norma, tx / norma))

    esq, dir_, larg = [], [], []
    for k in range(n):
        nx, nz = normais[k]
        desvios = []
        for i, t in enumerate(tracados):
            dx, dz = t[k][0] - ref[k][0], t[k][1] - ref[k][1]
            off = dx * nx + dz * nz
            extra = 0.0
            if marcas_borda and i < len(marcas_borda) and k < len(marcas_borda[i]):
                if marcas_borda[i][k]:
                    extra = 1.6      # pisou na zebra: a borda está aqui
            desvios.append(off + math.copysign(extra, off if off else 1.0))
        lo, hi = min(desvios), max(desvios)
        meia = LARGURA_CARRO / 2 + folga
        esq.append((ref[k][0] + nx * (hi + meia), ref[k][1] + nz * (hi + meia)))
        dir_.append((ref[k][0] + nx * (lo - meia), ref[k][1] + nz * (lo - meia)))
        larg.append((hi - lo) + LARGURA_CARRO + 2 * folga)

    return {"referencia": ref, "borda_esq": esq, "borda_dir": dir_,
            "largura": larg, "largura_media": sum(larg) / len(larg),
            "voltas_usadas": len(tracados)}

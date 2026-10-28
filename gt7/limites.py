"""Limites da pista medidos pelos próprios pneus.

O pacote C diz, 60 vezes por segundo e para cada pneu, em que piso ele está:
T asfalto, C zebra, G grama (qualquer outra letra também é fora). Onde um
pneu troca de piso, ali passa uma borda — a linha entre asfalto e zebra, a
borda externa da zebra ou a borda do asfalto. Com a posição do carro e o
rumo, dá para saber onde estava aquele pneu: é um ponto da borda, medido, não
estimado.

Isso vale em qualquer volta, mas mapeia de verdade só onde os pneus passaram
pela borda. Por isso existe o modo **Mapear limites** na captura: voltas
devagar com as rodas de um lado rente à borda, depois do outro. Os pontos se
acumulam por pista em `dados/limites_pistas.json`, sessão após sessão — as
coordenadas do jogo são fixas para cada traçado, então pontos de sessões
diferentes se somam.

O resultado é o limite **do jogo**, que é o que importa para a sua volta; não
o da pista real.

Geometria, conferida nos dados de 25/10/2026 (Road Atlanta, 14745 amostras
de zebra): a ordem das letras é FL FR RL RR, e os pneus 1 e 3 (direitos)
ficam do lado de `(-dz, dx)` em relação ao rumo `(dx, dz)` no plano x-z — nas
curvas que giram para esse lado, eram eles que pisavam na zebra do ápice
(35% e 31% contra 18% e 16%).
"""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import log
from . import tracks
from .session import CHANNEL_IDX, Lap, Session

_reg = log.obter("limites")

ARQUIVO = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                       "dados", "limites_pistas.json")

# Do centro do carro ao centro de cada pneu. Valores de um carro de corrida
# típico (bitola ~1,6 m, entre-eixos ~2,6 m); o erro de ±0,1 m que sobra é
# menor que o espaçamento entre amostras a 60 Hz em velocidade de curva.
MEIA_BITOLA = 0.80
MEIO_ENTREEIXOS = 1.30
LADO_PNEU = ("esq", "dir", "esq", "dir")        # FL FR RL RR
FRENTE_PNEU = (1.0, 1.0, -1.0, -1.0)
# lado do pneu -> sinal sobre a normal (-dz, dx); ver o cabeçalho
SINAL_LADO = {"dir": 1.0, "esq": -1.0}

TIPOS = {
    "linha": "asfalto | zebra",
    "zebra": "zebra | fora (borda externa da zebra)",
    "borda": "asfalto | fora (sem zebra)",
    "asfalto": "fim do asfalto (levantamento importado)",
}
# o que conta como limite externo da faixa utilizável (no mapa de uma sessão
# só; o mapa acumulado trata "asfalto" à parte — ver `mapa.montar`)
EXTERNOS = ("zebra", "borda", "asfalto")

GRADE_M = 0.25          # dois pontos na mesma célula são o mesmo ponto

_I = CHANNEL_IDX


def _piso(letra: str) -> str:
    if letra == "T":
        return "asfalto"
    if letra == "C":
        return "zebra"
    return "fora"


def tipo_da_troca(antes: str, depois: str) -> Optional[str]:
    """Que borda o pneu cruzou ao ir de uma letra de piso para a outra."""
    a, b = _piso(antes), _piso(depois)
    if a == b:
        return None
    par = {a, b}
    if par == {"asfalto", "zebra"}:
        return "linha"
    if par == {"zebra", "fora"}:
        return "zebra"
    return "borda"


def eventos(volta: Lap, passo_rumo: int = 3,
            vel_min_kmh: float = 8.0,
            validas: Optional[Sequence[bool]] = None) -> List[Dict[str, Any]]:
    """Pontos de borda de uma volta: onde cada pneu trocou de piso.

    O ponto fica no meio entre a amostra de antes e a de depois da troca, na
    posição daquele pneu (centro do carro + bitola para o lado + entre-eixos
    para frente ou para trás, no rumo do carro). Com `validas` (uma por
    amostra), só conta a troca entre duas amostras válidas — o mapa
    acumulado deixa de fora o trecho do pit lane.
    """
    a = volta.amostras
    n = len(a)
    if n < 2 * passo_rumo + 2:
        return []
    i_s, i_x, i_z, i_v, i_d = (_I["surface"], _I["pos_x"], _I["pos_z"],
                               _I["speed_kmh"], _I["dist_m"])
    saida = []
    for i in range(1, n):
        s0, s1 = a[i - 1][i_s] or "", a[i][i_s] or ""
        if s0 == s1 or len(s0) != 4 or len(s1) != 4:
            continue
        if a[i][i_v] < vel_min_kmh:
            continue
        if validas is not None and not (validas[i - 1] and validas[i]):
            continue
        j0, j1 = max(0, i - passo_rumo), min(n - 1, i + passo_rumo)
        dx = a[j1][i_x] - a[j0][i_x]
        dz = a[j1][i_z] - a[j0][i_z]
        norma = math.hypot(dx, dz)
        if norma < 0.5:
            continue
        hx, hz = dx / norma, dz / norma
        nx, nz = -hz, hx                       # lado dos pneus direitos
        cx = (a[i - 1][i_x] + a[i][i_x]) / 2.0
        cz = (a[i - 1][i_z] + a[i][i_z]) / 2.0
        for w in range(4):
            tipo = tipo_da_troca(s0[w], s1[w])
            if tipo is None:
                continue
            lado = LADO_PNEU[w]
            lat = SINAL_LADO[lado] * MEIA_BITOLA
            lon = FRENTE_PNEU[w] * MEIO_ENTREEIXOS
            saida.append({"x": cx + nx * lat + hx * lon,
                          "z": cz + nz * lat + hz * lon,
                          "lado": lado, "tipo": tipo,
                          "dist_m": a[i][i_d], "volta": volta.numero})
    return saida


def eventos_da_sessao(sessao: Session) -> List[Dict[str, Any]]:
    """Pontos de borda de todas as voltas com amostras, parciais inclusive:
    a volta de saída do box também passou por bordas de verdade."""
    pts = []
    for v in sessao.voltas:
        pts.extend(eventos(v))
    return pts


# ---------------------------------------------------------------------------
# acúmulo por pista
# ---------------------------------------------------------------------------
def _ler() -> Dict[str, Any]:
    try:
        with open(ARQUIVO, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as exc:
        _reg.error("não li %s: %s — começando vazio", ARQUIVO, exc)
        return {}


def _gravar(d: Dict[str, Any]) -> None:
    try:
        with open(ARQUIVO, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, separators=(",", ":"))
    except OSError as exc:
        # sem isto o mapeamento de uma sessão inteira some sem aviso
        _reg.error("não gravei os limites em %s: %s", ARQUIVO, exc)


def _chave(p) -> Tuple[int, int, str, str]:
    return (int(round(p[0] / GRADE_M)), int(round(p[1] / GRADE_M)), p[2], p[3])


def pontos_da_pista(pista: str) -> List[List[Any]]:
    """[[x, z, lado, tipo], ...] já aprendidos para a pista."""
    return list((_ler().get(pista) or {}).get("pontos", []))


def juntar(*listas: Sequence[Sequence[Any]]) -> List[List[Any]]:
    """Várias listas de pontos numa só, sem repetir o mesmo ponto.

    O mapa junta os pontos guardados da pista com os da sessão aberta — e a
    sessão aberta, se já foi aprendida, está nos dois: sem isto cada ponto
    contava duas vezes no resumo ("1830 pontos" eram 1008).
    """
    vistos, saida = set(), []
    for lista in listas:
        for p in lista:
            k = _chave(p)
            if k not in vistos:
                vistos.add(k)
                saida.append(list(p))
    return saida


def _somar(pista: str, pontos: Sequence[Sequence[Any]], chave: str,
           fonte: Optional[Dict[str, Any]] = None) -> int:
    """Soma pontos aos da pista, uma vez por `chave`. Devolve quantos novos."""
    d = _ler()
    reg = d.setdefault(pista, {"pontos": [], "sessoes": []})
    if chave and chave in reg["sessoes"]:
        return 0
    vistos = {_chave(p) for p in reg["pontos"]}
    novos = 0
    for p in pontos:
        p = [round(p[0], 2), round(p[1], 2), p[2], p[3]]
        k = _chave(p)
        if k in vistos:
            continue
        vistos.add(k)
        reg["pontos"].append(p)
        novos += 1
    if chave:
        reg["sessoes"].append(chave)
    if fonte:
        reg.setdefault("fontes", []).append(fonte)
    _gravar(d)
    _reg.info("limites de %s: +%d ponto(s) de %s (total %d)",
              pista, novos, chave or "?", len(reg["pontos"]))
    return novos


def aprender(pista: str, sessao: Session, chave_sessao: str = "") -> int:
    """Soma os pontos de borda da sessão aos da pista. Devolve quantos novos.

    `chave_sessao` evita somar a mesma sessão duas vezes (abrir a mesma
    sessão de novo não pode duplicar nada — e a grade de 25 cm deduplica o
    que sobrar).
    """
    if not pista:
        return 0
    chave_sessao = chave_sessao or os.path.basename(sessao.caminho or "")
    return _somar(pista, [[e["x"], e["z"], e["lado"], e["tipo"]]
                          for e in eventos_da_sessao(sessao)], chave_sessao)


# ---------------------------------------------------------------------------
# levantamento da comunidade (gt7-datalogger-track-data, CC0)
# ---------------------------------------------------------------------------
# Bordas de 27 traçados levantadas por pilotos com outro registrador de
# telemetria, em domínio público (CC0). Conferido em 25/10/2026 contra as
# duas sessões de Autopolis gravadas aqui: mesmas coordenadas do jogo, as
# nossas linhas de zebra a 0,46 m das bordas deles (mediana), lado esquerdo
# e direito concordando em 98% dos pontos.
COMUNIDADE_URL = ("https://raw.githubusercontent.com/jbhoorasingh/"
                  "gt7-datalogger-track-data/main/")
COMUNIDADE_PAGINA = "https://github.com/jbhoorasingh/gt7-datalogger-track-data"
# No formato deles: edge = borda marcada pelo piloto; auto = troca de piso
# sob o pneu (o mesmo princípio daqui). wall e runoff ficam ALÉM da borda
# (muro, área de escape asfaltada) e straddle é amostra com as rodas fora —
# nenhum dos três é o limite.
_MANUAIS = ("wall", "runoff", "edge")
_INFERIDOS = ("auto", "straddle")
_IMPORTADOS = ("edge", "auto")


def _baixar_json(url: str, timeout: float = 30.0) -> Any:
    import urllib.request
    req = urllib.request.Request(url, headers={"User-Agent": "gt7-telemetria"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


normalizar_nome = tracks.normalizar_nome   # mora em tracks; mantido aqui por compatibilidade


def indice_comunidade(baixar=_baixar_json) -> List[Dict[str, Any]]:
    """Os traçados que têm levantamento: nome, arquivo, pontos, atualização."""
    d = baixar(COMUNIDADE_URL + "index.json")
    saida = []
    for c in d.get("configurations", []):
        b = c.get("bundle")
        if not b or not b.get("file"):
            continue
        saida.append({"nome": c.get("official_name") or b.get("track", ""),
                      "arquivo": b["file"], "pontos": b.get("points", 0),
                      "voltas": b.get("runs", 0),
                      "atualizado": b.get("updated_at", "")})
    return saida


def achar_na_comunidade(pista: str, indice: Sequence[Dict[str, Any]]
                        ) -> Optional[Dict[str, Any]]:
    alvo = normalizar_nome(pista)
    return next((i for i in indice if normalizar_nome(i["nome"]) == alvo), None)


def _tipo_pelos_votos(votos: Dict[str, Any], kind: str = "") -> str:
    """Recalcula o tipo do registro, como o formato manda ("recompute rather
    than trust it"): marcação manual vence a inferida; dentro de cada grupo,
    vence o tipo com mais votos."""
    totais = {k: sum(int(v[0]) for v in fontes.values())
              for k, fontes in (votos or {}).items() if isinstance(fontes, dict)}
    for grupo in (_MANUAIS, _INFERIDOS):
        no_grupo = {k: t for k, t in totais.items() if k in grupo and t > 0}
        if no_grupo:
            return max(no_grupo, key=no_grupo.get)
    return kind


def pontos_do_levantamento(bundle: Dict[str, Any]) -> List[List[Any]]:
    """Bordas do arquivo deles no formato daqui: [x, z, lado, "asfalto"].

    Marcam onde o asfalto acaba: bateram com as nossas linhas de zebra e
    bordas de asfalto (0,46 e 0,43 m), não com a borda de fora da zebra
    (1,00 m). Até 27/10/2026 entravam como "borda" — o mesmo nome da troca
    asfalto | grama medida aqui — e não havia como separar as duas no mapa
    acumulado, que usa o importado só onde não há medida própria.
    """
    saida = []
    for e in bundle.get("edges", []):
        tipo = _tipo_pelos_votos(e.get("votes"), e.get("kind", ""))
        lado = {"L": "esq", "R": "dir"}.get(e.get("side"))
        if tipo not in _IMPORTADOS or lado is None:
            continue
        try:
            saida.append([float(e["x"]), float(e["z"]), lado, "asfalto"])
        except (KeyError, TypeError, ValueError):
            continue
    return saida


def importar_comunidade(pista: str, baixar=_baixar_json) -> Dict[str, Any]:
    """Baixa o levantamento da pista, se houver, e soma aos pontos dela.

    Devolve {"achou", "novos", "importados", "nome", "atualizado"}. Importar
    de novo a mesma versão não soma nada; uma versão atualizada soma o que
    ela tiver de novo.
    """
    indice = indice_comunidade(baixar)
    item = achar_na_comunidade(pista, indice)
    if item is None:
        return {"achou": False, "disponiveis": sorted(i["nome"] for i in indice)}
    bundle = baixar(COMUNIDADE_URL + item["arquivo"])
    pontos = pontos_do_levantamento(bundle)
    chave = "comunidade:%s@%s" % (item["arquivo"], item["atualizado"])
    novos = _somar(pista, pontos, chave, fonte={
        "origem": COMUNIDADE_PAGINA, "arquivo": item["arquivo"],
        "licenca": "CC0 1.0", "atualizado": item["atualizado"],
        "voltas": item["voltas"]})
    return {"achou": True, "novos": novos, "importados": len(pontos),
            "nome": item["nome"], "atualizado": item["atualizado"],
            "voltas": item["voltas"]}


# ---------------------------------------------------------------------------
# das nuvens de pontos para as bordas do mapa
# ---------------------------------------------------------------------------
def _normais(ref: Sequence[Tuple[float, float]]) -> List[Tuple[float, float]]:
    n = len(ref)
    saida = []
    for k in range(n):
        a, b = ref[(k - 1) % n], ref[(k + 1) % n]
        tx, tz = b[0] - a[0], b[1] - a[1]
        norma = math.hypot(tx, tz) or 1.0
        saida.append((-tz / norma, tx / norma))
    return saida


def bordas_medidas(ref: Sequence[Tuple[float, float]],
                   pontos: Sequence[Sequence[Any]],
                   max_lateral_m: float = 25.0,
                   max_lacuna: int = 4) -> Dict[str, Any]:
    """Distância medida da linha de referência até a borda, ponto a ponto.

    Cada ponto de borda é projetado no ponto mais próximo da referência
    (volta média) e vira um afastamento lateral com sinal — positivo do lado
    dos pneus direitos. Por ponto da referência fica a MEDIANA dos
    afastamentos daquele lado (resiste a um ponto ruim), e lacunas curtas
    (`max_lacuna` pontos) são preenchidas entre vizinhos medidos; lacunas
    longas ficam sem medida e o mapa usa a estimativa ali.
    """
    n = len(ref)
    if n < 3 or not pontos:
        return {}
    normais = _normais(ref)
    # grade grossa para não comparar cada ponto com a referência inteira
    celula = 30.0
    grade: Dict[Tuple[int, int], List[int]] = {}
    for k, (x, z) in enumerate(ref):
        grade.setdefault((int(x // celula), int(z // celula)), []).append(k)

    coletas = {"dir": [[] for _ in range(n)], "esq": [[] for _ in range(n)],
               "linha_dir": [[] for _ in range(n)],
               "linha_esq": [[] for _ in range(n)]}
    for p in pontos:
        x, z, lado, tipo = p[0], p[1], p[2], p[3]
        gx, gz = int(x // celula), int(z // celula)
        melhor, dmin = -1, float("inf")
        for ix in (gx - 1, gx, gx + 1):
            for iz in (gz - 1, gz, gz + 1):
                for k in grade.get((ix, iz), ()):
                    d = (ref[k][0] - x) ** 2 + (ref[k][1] - z) ** 2
                    if d < dmin:
                        melhor, dmin = k, d
        if melhor < 0:
            continue
        nx, nz = normais[melhor]
        off = (x - ref[melhor][0]) * nx + (z - ref[melhor][1]) * nz
        if abs(off) > max_lateral_m:
            continue
        # o ponto tem de estar do lado do pneu que o marcou; se não está, a
        # referência ali passa por fora da faixa (volta muito aberta) e o
        # ponto não diz nada sobre aquele lado
        if (off > 0) != (lado == "dir"):
            continue
        destino = lado if tipo in EXTERNOS else "linha_" + lado
        coletas[destino][melhor].append(off)

    def mediana(v):
        v = sorted(v)
        m = len(v)
        return v[m // 2] if m % 2 else (v[m // 2 - 1] + v[m // 2]) / 2.0

    saida: Dict[str, Any] = {"n": n, "pontos": len(pontos)}
    for chave, por_k in coletas.items():
        off = [mediana(v) if v else None for v in por_k]
        _preencher(off, max_lacuna)
        saida[chave] = off
        saida["cobertura_" + chave] = (sum(1 for o in off if o is not None)
                                        / float(n))
    # Largura da zebra nesta pista: onde os dois foram medidos, quanto a
    # borda externa fica além da linha do asfalto. Medido: 0,7 m em Road
    # Atlanta, 0,8 m em Autopolis.
    larguras = []
    for lado, sinal in (("dir", 1.0), ("esq", -1.0)):
        for ext, lin in zip(saida[lado], saida["linha_" + lado]):
            if ext is not None and lin is not None and sinal * (ext - lin) > 0:
                larguras.append(sinal * (ext - lin))
    saida["largura_zebra"] = mediana(larguras) if larguras else 0.8
    return saida


def _preencher(off: List[Optional[float]], max_lacuna: int) -> None:
    """Interpola lacunas curtas entre dois pontos medidos (volta fechada)."""
    n = len(off)
    medidos = [k for k in range(n) if off[k] is not None]
    if len(medidos) < 2:
        return
    for a, b in zip(medidos, medidos[1:] + [medidos[0] + n]):
        lacuna = b - a - 1
        if lacuna <= 0 or lacuna > max_lacuna:
            continue
        va, vb = off[a % n], off[b % n]
        for j in range(1, lacuna + 1):
            off[(a + j) % n] = va + (vb - va) * j / (lacuna + 1)


def aplicar(corredor: Dict[str, Any], pontos: Sequence[Sequence[Any]]
            ) -> Dict[str, Any]:
    """Troca a borda estimada do corredor pela medida onde houver medida.

    No `tracks.corredor`, `borda_esq` é o lado da normal (-dz, dx) — que é o
    lado dos pneus DIREITOS (o nome lá era só "um lado" e "o outro"). Aqui o
    lado volta a ter nome certo: `cobertura_dir`/`cobertura_esq` dizem quanto
    da volta tem borda medida de cada lado do carro.
    """
    ref = corredor.get("referencia") or []
    if not ref or not pontos:
        return corredor
    med = bordas_medidas(ref, pontos)
    if not med:
        return corredor
    normais = _normais(ref)
    novo = dict(corredor)
    pos = list(corredor["borda_esq"])      # lado + da normal = pneus direitos
    neg = list(corredor["borda_dir"])
    zebra = med["largura_zebra"]
    cobertos = {"dir": 0, "esq": 0}
    for k in range(len(ref)):
        nx, nz = normais[k]
        for lado, sinal, bordas in (("dir", 1.0, pos), ("esq", -1.0, neg)):
            off = med[lado][k]
            if off is None and med["linha_" + lado][k] is not None:
                # só a linha do asfalto foi medida: a borda fica uma zebra além
                off = med["linha_" + lado][k] + sinal * zebra
            if off is not None:
                bordas[k] = (ref[k][0] + nx * off, ref[k][1] + nz * off)
                cobertos[lado] += 1
    novo["borda_esq"], novo["borda_dir"] = pos, neg
    novo["largura"] = [math.hypot(p[0] - q[0], p[1] - q[1])
                       for p, q in zip(pos, neg)]
    novo["largura_media"] = sum(novo["largura"]) / len(novo["largura"])
    n = float(len(ref))
    novo["medido"] = {"cobertura_dir": cobertos["dir"] / n,
                      "cobertura_esq": cobertos["esq"] / n,
                      "pontos": med["pontos"], "largura_zebra": zebra}
    return novo


def resumo(corredor: Dict[str, Any]) -> str:
    """Frase para o relatório: quanto da borda é medida e quanto é estimada."""
    m = corredor.get("medido")
    if not m:
        return ("Limites estimados pelo envelope das voltas. Para medir os "
                "limites de verdade, grave uma sessão em Capturar → \"Mapear "
                "limites\".")
    return ("Limites medidos em %.0f%% da volta do lado esquerdo e %.0f%% do "
            "direito (%d pontos de borda, dos seus pneus e de levantamentos "
            "importados); no resto, estimativa."
            % (100 * m["cobertura_esq"], 100 * m["cobertura_dir"], m["pontos"]))

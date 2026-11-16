"""Análise de voltas e sessões: estatísticas, setores, curvas e térmica de pneus."""

from __future__ import annotations

import json
import math
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import log
from .session import CHANNEL_IDX, CHANNEL_NAMES, Lap, Session

_reg = log.obter("analise")

RODAS = ("fl", "fr", "rl", "rr")
RODA_LABEL = {"fl": "Diant. esq.", "fr": "Diant. dir.",
              "rl": "Tras. esq.", "rr": "Tras. dir."}


def _idx(nome: str) -> int:
    return CHANNEL_IDX[nome]


def media(v: Sequence[float]) -> float:
    return sum(v) / len(v) if v else 0.0


def percentil(v: Sequence[float], p: float) -> float:
    if not v:
        return 0.0
    s = sorted(v)
    k = max(0, min(len(s) - 1, int(round(p * (len(s) - 1)))))
    return s[k]


# ---------------------------------------------------------------------------
# Estatísticas de volta
# ---------------------------------------------------------------------------
def _cache(v: Lap) -> Dict[str, Any]:
    """Cache por volta. A chave inclui o tamanho: se a volta mudar, invalida."""
    marca = len(v.amostras)
    c = getattr(v, "_cache_analise", None)
    if c is None or c.get("_n") != marca:
        c = {"_n": marca}
        try:
            v._cache_analise = c
        except AttributeError:
            return {}
    return c


def estatisticas_volta(v: Lap) -> Dict[str, Any]:
    if not v.amostras:
        return {}
    c = _cache(v)
    if "stats" in c:
        # a inclusão pode mudar sem que a volta mude: atualiza só isso
        c["stats"]["incluida"] = v.incluida
        c["stats"]["parcial"] = v.parcial
        return c["stats"]
    vel = v.canal("speed_kmh")
    thr = v.canal("throttle")
    brk = v.canal("brake")
    marchas = v.canal("gear")
    st: Dict[str, Any] = {
        "numero": v.numero,
        "tempo_ms": v.duracao_ms,
        "tempo_str": v.tempo_str(),
        "distancia_m": v.distancia_m,
        "vel_max": max(vel),
        "vel_min": min(vel),
        "vel_media": media(vel),
        "rpm_max": max(v.canal("rpm")),
        "acel_cheio_pct": 100.0 * sum(1 for x in thr if x > 98) / len(thr),
        "freio_pct": 100.0 * sum(1 for x in brk if x > 2) / len(brk),
        "coasting_pct": 100.0 * sum(1 for i in range(len(thr))
                                    if thr[i] <= 2 and brk[i] <= 2) / len(thr),
        "marcha_max": max(marchas) if marchas else 0,
        "amostras_fora": v.saiu_da_pista,
        "combustivel_gasto": (v.canal("fuel")[0] - v.canal("fuel")[-1]),
        "incluida": v.incluida,
        "parcial": v.parcial,
    }
    lat = [abs(x) for x in v.canal("sway")]
    st["acel_lat_max"] = max(lat) if lat else 0.0
    lon = [abs(x) for x in v.canal("surge")]
    st["acel_lon_max"] = max(lon) if lon else 0.0

    for r in RODAS:
        t = v.canal("tyre_temp_" + r)
        st["temp_%s_min" % r] = min(t)
        st["temp_%s_med" % r] = media(t)
        st["temp_%s_max" % r] = max(t)
        s = [abs(x - 1.0) for x in v.canal("slip_" + r)]
        st["slip_%s_max" % r] = max(s) if s else 0.0
    st["temp_media_geral"] = media([st["temp_%s_med" % r] for r in RODAS])
    st["temp_delta_lat"] = (st["temp_fl_med"] + st["temp_rl_med"]) / 2 - \
                           (st["temp_fr_med"] + st["temp_rr_med"]) / 2
    st["temp_delta_long"] = (st["temp_fl_med"] + st["temp_fr_med"]) / 2 - \
                            (st["temp_rl_med"] + st["temp_rr_med"]) / 2
    c["stats"] = st
    return st


# ---------------------------------------------------------------------------
# Reamostragem por distância (para comparar voltas)
# ---------------------------------------------------------------------------
def reamostrar(v: Lap, canais: Sequence[str], n: int = 400,
               dist_total: Optional[float] = None) -> Dict[str, List[float]]:
    """Interpola os canais numa grade uniforme de distância (com cache)."""
    if not v.amostras:
        return {c: [] for c in canais}
    cache = _cache(v)
    chave = ("re", n, round(dist_total or 0, 1))
    guardado = cache.get(chave)
    if guardado is not None and all(c in guardado for c in canais):
        return guardado
    di = _idx("dist_m")
    dist = [a[di] for a in v.amostras]
    total = dist_total or dist[-1]
    if total <= 0:
        return {c: [] for c in canais}
    grade = [total * i / (n - 1) for i in range(n)]

    # Onde cada ponto da grade cai nas amostras depende só da distância, não
    # do canal. Calcular esse plano uma vez e reusar em todos os canais evita
    # repetir a varredura: numa chamada de 7 canais era 7x o trabalho.
    nd = len(dist)
    plano: List[Tuple[int, int, float]] = []
    j = 0
    for g in grade:
        while j < nd - 2 and dist[j + 1] < g:
            j += 1
        k = j + 1 if j + 1 < nd else j
        d0, d1 = dist[j], dist[k]
        if d1 <= d0:
            f = 0.0
        else:
            f = (g - d0) / (d1 - d0)
            if f < 0.0:
                f = 0.0
            elif f > 1.0:
                f = 1.0
        plano.append((j, k, f))

    saida: Dict[str, List[float]] = {"dist_m": grade}
    for c in canais:
        origem = [a[_idx(c)] for a in v.amostras]
        saida[c] = [origem[j] + (origem[k] - origem[j]) * f
                    for j, k, f in plano]
    if guardado is not None:
        guardado.update(saida)          # completa canais que faltavam
        return guardado
    cache[chave] = saida
    return saida


# ---------------------------------------------------------------------------
# Setores e curvas
# ---------------------------------------------------------------------------
def setores(v: Lap, n: int = 3) -> List[Dict[str, Any]]:
    """Divide a volta em n setores de distância igual."""
    if not v.amostras:
        return []
    di, ti, vi = _idx("dist_m"), _idx("t_ms"), _idx("speed_kmh")
    total = v.distancia_m
    out = []
    for k in range(n):
        d0, d1 = total * k / n, total * (k + 1) / n
        trecho = [a for a in v.amostras if d0 <= a[di] <= d1]
        if not trecho:
            continue
        out.append({
            "setor": k + 1,
            "tempo_ms": trecho[-1][ti] - trecho[0][ti],
            "vel_media": media([a[vi] for a in trecho]),
            "vel_max": max(a[vi] for a in trecho),
        })
    return out


def detectar_curvas(v: Lap, limiar: float = 3.0,
                    min_amostras: int = 12) -> List[Dict[str, Any]]:
    """Acha curvas por aceleração lateral sustentada (sway em m/s²)."""
    if not v.amostras:
        return []
    si, di, vi = _idx("sway"), _idx("dist_m"), _idx("speed_kmh")
    curvas: List[Dict[str, Any]] = []
    inicio = None
    sinal = 0
    for i, a in enumerate(v.amostras):
        s = a[si]
        forte = abs(s) > limiar
        atual = 1 if s > 0 else -1
        if forte and inicio is None:
            inicio, sinal = i, atual
        elif inicio is not None and (not forte or atual != sinal):
            if i - inicio >= min_amostras:
                trecho = v.amostras[inicio:i]
                vels = [a[vi] for a in trecho]
                apex = trecho[vels.index(min(vels))]
                curvas.append({
                    "n": len(curvas) + 1,
                    "lado": "esquerda" if sinal > 0 else "direita",
                    "dist_inicio": trecho[0][di],
                    "dist_fim": trecho[-1][di],
                    "dist_apex": apex[di],
                    "vel_apex": min(vels),
                    "vel_entrada": vels[0],
                    "vel_saida": vels[-1],
                    "lat_max": max(abs(a[si]) for a in trecho),
                })
            inicio = None
    return curvas


# ---------------------------------------------------------------------------
# Geometria da pista
# ---------------------------------------------------------------------------
def limites_pista(sessao: Session) -> Optional[Tuple[float, float, float, float]]:
    """Caixa (xmin, zmin, xmax, zmax) que contém todas as voltas incluídas."""
    xs, zs = [], []
    xi, zi = _idx("pos_x"), _idx("pos_z")
    for v in sessao.voltas_incluidas or sessao.voltas:
        for a in v.amostras:
            xs.append(a[xi])
            zs.append(a[zi])
    if not xs:
        return None
    return (min(xs), min(zs), max(xs), max(zs))


def tracado(v: Lap, passo: int = 1) -> List[Tuple[float, float]]:
    xi, zi = _idx("pos_x"), _idx("pos_z")
    return [(a[xi], a[zi]) for a in v.amostras[::passo]]


def assinatura_pista(sessao: Session) -> Dict[str, float]:
    """Impressão digital geométrica, para reconhecer a pista depois.

    O pacote do GT7 não traz identificação de circuito, então guardamos
    comprimento e proporções da caixa envolvente. É grosseiro, mas separa bem
    circuitos diferentes.
    """
    cx = limites_pista(sessao)
    voltas = sessao.voltas_incluidas or sessao.voltas
    comp = media([v.distancia_m for v in voltas if v.distancia_m > 100]) if voltas else 0.0
    if not cx:
        return {"comprimento_m": comp, "largura": 0.0, "altura": 0.0}
    return {"comprimento_m": comp,
            "largura": cx[2] - cx[0],
            "altura": cx[3] - cx[1]}


# ---------------------------------------------------------------------------
# Térmica de pneus — o recurso principal
# ---------------------------------------------------------------------------
def termica_por_ponto(sessao: Session, n: int = 300) -> Dict[str, Any]:
    """Temperatura de cada pneu ponto a ponto da volta, e ao longo da sessão.

    Devolve:
      - `grade`: distâncias da grade comum
      - `por_roda`: média entre as voltas incluídas, por roda, na grade
      - `por_volta`: série de cada volta, por roda (para ver evolução)
      - `delta_lateral` / `delta_longitudinal`: assimetria ponto a ponto
      - `evolucao`: média e pico por volta, por roda
      - `picos`: onde cada roda atinge o máximo
    """
    voltas = sessao.voltas_incluidas
    if not voltas:
        return {}
    canais = ["tyre_temp_" + r for r in RODAS] + ["speed_kmh", "pos_x", "pos_z"]
    ref = max(voltas, key=lambda v: v.distancia_m)
    total = ref.distancia_m

    # Chave pela posição, não pelo número: com o `lap_count` reiniciado o
    # número se repete, e uma volta tomava o lugar da outra na média (0.15.0).
    por_volta: Dict[int, Dict[str, List[float]]] = {}
    for k, v in enumerate(voltas):
        por_volta[k] = reamostrar(v, canais, n=n, dist_total=total)
    k_ref = next(k for k, v in enumerate(voltas) if v is ref)

    grade = [total * i / (n - 1) for i in range(n)]
    por_roda: Dict[str, List[float]] = {}
    for r in RODAS:
        c = "tyre_temp_" + r
        por_roda[r] = [media([por_volta[k][c][i] for k in range(len(voltas))
                              if por_volta[k][c]]) for i in range(n)]

    delta_lat = [((por_roda["fl"][i] + por_roda["rl"][i]) -
                  (por_roda["fr"][i] + por_roda["rr"][i])) / 2 for i in range(n)]
    delta_lon = [((por_roda["fl"][i] + por_roda["fr"][i]) -
                  (por_roda["rl"][i] + por_roda["rr"][i])) / 2 for i in range(n)]

    evolucao = []
    ordens = ordens_se_repetem(sessao.voltas)
    xs, pela_posicao = eixo_das_voltas(sessao, voltas)
    for v, x in zip(voltas, xs):
        linha = {"volta": v.numero, "x": x,
                 "rotulo": nome_volta(v, ordens, curto=True),
                 "tempo_str": v.tempo_str()}
        for r in RODAS:
            t = v.canal("tyre_temp_" + r)
            linha["med_" + r] = media(t)
            linha["max_" + r] = max(t)
        evolucao.append(linha)

    picos = {}
    for r in RODAS:
        serie = por_roda[r]
        i = serie.index(max(serie))
        picos[r] = {"temp": serie[i], "dist_m": grade[i],
                    "pct_volta": 100.0 * i / (n - 1)}

    todas = [t for r in RODAS for t in por_roda[r]]
    return {
        "grade": grade,
        "distancia_total": total,
        "por_roda": por_roda,
        "por_volta": por_volta,
        "delta_lateral": delta_lat,
        "delta_longitudinal": delta_lon,
        "evolucao": evolucao,
        "picos": picos,
        "temp_min": min(todas),
        "temp_max": max(todas),
        "temp_med": media(todas),
        "tracado": list(zip(por_volta[k_ref]["pos_x"],
                            por_volta[k_ref]["pos_z"])),
        "eixo_ordem": pela_posicao,
    }


def resumo_sessao(sessao: Session) -> Dict[str, Any]:
    voltas = sessao.voltas_incluidas
    stats = [estatisticas_volta(v) for v in voltas]
    stats = [s for s in stats if s]
    if not stats:
        return {"voltas": 0}
    tempos = [s["tempo_ms"] for s in stats if s["tempo_ms"] > 0]
    melhor = sessao.melhor_volta

    # volta teórica: melhor setor a setor entre as voltas incluídas
    n_set = 3
    melhores_setores: List[Optional[int]] = [None] * n_set
    for v in voltas:
        for s in setores(v, n_set):
            k = s["setor"] - 1
            if melhores_setores[k] is None or s["tempo_ms"] < melhores_setores[k]:
                melhores_setores[k] = s["tempo_ms"]
    teorica = sum(x for x in melhores_setores if x) if all(melhores_setores) else 0

    return {
        "voltas": len(voltas),
        "voltas_totais": len(sessao.voltas),
        "melhor_ms": min(tempos) if tempos else 0,
        "melhor_numero": melhor.numero if melhor else None,
        "media_ms": int(media(tempos)) if tempos else 0,
        "pior_ms": max(tempos) if tempos else 0,
        "consistencia_ms": (max(tempos) - min(tempos)) if len(tempos) > 1 else 0,
        "teorica_ms": teorica,
        "melhores_setores": melhores_setores,
        "distancia_total_m": sum(s["distancia_m"] for s in stats),
        "vel_max": max(s["vel_max"] for s in stats),
        "combustivel_total": sum(s["combustivel_gasto"] for s in stats),
        "amostras_fora": sum(s["amostras_fora"] for s in stats),
        "acel_lat_max": max(s["acel_lat_max"] for s in stats),
        "stats": stats,
    }


def ms_para_str(ms: float) -> str:
    if not ms or ms <= 0:
        return "--:--.---"
    m, resto = divmod(int(ms), 60000)
    s, mil = divmod(resto, 1000)
    return "%d:%02d.%03d" % (m, s, mil)


# ---------------------------------------------------------------------------
# Evolução térmica ao longo da sessão (mínima, média e máxima por volta)
# ---------------------------------------------------------------------------
def evolucao_temperatura(sessao: Session) -> Dict[str, Any]:
    """Mínima, média e máxima de cada pneu, volta a volta.

    É a leitura que mostra se o pneu está entrando na janela de temperatura,
    estabilizando ou superaquecendo ao longo do stint.
    """
    voltas = sessao.voltas_incluidas
    if not voltas:
        return {}
    xs, pela_posicao = eixo_das_voltas(sessao, voltas)
    saida: Dict[str, Any] = {"voltas": xs, "ordem": pela_posicao,
                             "tempos": [v.tempo_str() for v in voltas]}
    for r in RODAS:
        mins, meds, maxs = [], [], []
        for v in voltas:
            t = v.canal("tyre_temp_" + r)
            mins.append(min(t))
            meds.append(media(t))
            maxs.append(max(t))
        saida["min_" + r] = mins
        saida["med_" + r] = meds
        saida["max_" + r] = maxs
    todos = [x for r in RODAS for x in saida["min_" + r] + saida["max_" + r]]
    saida["faixa"] = (min(todos), max(todos))

    # amplitude: quanto o pneu varia dentro de uma volta
    for r in RODAS:
        saida["amplitude_" + r] = [saida["max_" + r][i] - saida["min_" + r][i]
                                   for i in range(len(voltas))]
    # tendência: diferença entre a última e a primeira volta
    saida["tendencia"] = {r: (saida["med_" + r][-1] - saida["med_" + r][0])
                          for r in RODAS}
    return saida


# ---------------------------------------------------------------------------
# Métricas essenciais de análise de corrida
# ---------------------------------------------------------------------------
def metricas_volta(v: Lap) -> Dict[str, Any]:
    """Indicadores que uma análise de telemetria de corrida costuma trazer."""
    if not v.amostras:
        return {}
    vel = v.canal("speed_kmh")
    thr = v.canal("throttle")
    brk = v.canal("brake")
    lat = v.canal("sway")
    lon = v.canal("surge")
    marchas = v.canal("gear")
    dist = v.canal("dist_m")
    t = v.canal("t_ms")

    # zonas de frenagem: trechos contínuos com freio acima de 15%
    zonas, ini = [], None
    for i, b in enumerate(brk):
        if b > 15 and ini is None:
            ini = i
        elif b <= 15 and ini is not None:
            if i - ini > 6:
                zonas.append({
                    "dist_inicio": dist[ini],
                    "dist_fim": dist[i - 1],
                    "vel_entrada": vel[ini],
                    "vel_saida": vel[i - 1],
                    "duracao_s": (t[i - 1] - t[ini]) / 1000.0,
                    "freio_max": max(brk[ini:i]),
                    "desaceleracao_max": min(lon[ini:i]) if lon else 0.0,
                })
            ini = None

    trocas = sum(1 for i in range(1, len(marchas)) if marchas[i] != marchas[i - 1])
    uso_marcha: Dict[int, float] = {}
    for g in marchas:
        uso_marcha[int(g)] = uso_marcha.get(int(g), 0) + 1
    total = len(marchas)
    uso_marcha = {g: 100.0 * c / total for g, c in sorted(uso_marcha.items())}

    combinada = [math.hypot(lat[i], lon[i]) for i in range(len(lat))] if lat else [0]
    return {
        "zonas_freio": zonas,
        "n_frenagens": len(zonas),
        "trocas_marcha": trocas,
        "uso_marcha_pct": uso_marcha,
        "g_lat_max": max(abs(x) for x in lat) / 9.81 if lat else 0.0,
        "g_lon_aceleracao": max(lon) / 9.81 if lon else 0.0,
        "g_lon_frenagem": abs(min(lon)) / 9.81 if lon else 0.0,
        "g_combinado_max": max(combinada) / 9.81,
        "tempo_acelerador_s": sum(1 for x in thr if x > 98) / 60.0,
        "tempo_freio_s": sum(1 for x in brk if x > 2) / 60.0,
        "tempo_coasting_s": sum(1 for i in range(len(thr))
                                if thr[i] <= 2 and brk[i] <= 2) / 60.0,
        "vel_media_curvas": media([vel[i] for i in range(len(lat))
                                   if abs(lat[i]) > 4.0]) if lat else 0.0,
        "escorregamento_max": max(
            max(abs(x - 1.0) for x in v.canal("slip_" + r)) for r in RODAS),
    }


# ---------------------------------------------------------------------------
# Paradas nos boxes
# ---------------------------------------------------------------------------
def _box_da_volta(v: Lap) -> Optional[Dict[str, Any]]:
    """Os sinais de box de uma volta só. Guardado no cache da volta: depende
    só das amostras, e a detecção roda várias vezes por tela (stints,
    composto, notas do relatório) — eram 0,6 s a cada vez numa sessão de 30
    voltas."""
    c = _cache(v)
    if "box" in c:
        return c["box"]
    achado = None
    comb = v.canal("fuel")
    vel = v.canal("speed_kmh")
    t = v.canal("t_ms")
    dist = v.canal("dist_m")
    temps = {r: v.canal("tyre_temp_" + r) for r in RODAS}
    n = len(vel)

    sinais = []
    forte = False

    # 1) reabastecimento: maior subida sobre o mínimo visto até ali (O(n))
    ganho, minimo = 0.0, comb[0]
    for x in comb:
        minimo = min(minimo, x)
        ganho = max(ganho, x - minimo)
    if ganho > 1.0:
        sinais.append("reabastecimento (+%.1f L)" % ganho)
        forte = True

    # 2) trecho longo em baixa velocidade
    lento_ini, maior, trecho = None, 0.0, None
    for i, x in enumerate(vel):
        if x < 60 and lento_ini is None:
            lento_ini = i
        elif x >= 60 and lento_ini is not None:
            dur = (t[i - 1] - t[lento_ini]) / 1000.0
            if dur > maior:
                maior, trecho = dur, (lento_ini, i - 1)
            lento_ini = None
    if lento_ini is not None:
        dur = (t[-1] - t[lento_ini]) / 1000.0
        if dur > maior:
            maior, trecho = dur, (lento_ini, n - 1)
    if maior > 10.0:
        sinais.append("%.0f s abaixo de 60 km/h" % maior)
        forte = True

    # 3) troca de pneus: queda grande em ~4 s, nas quatro, e devagar
    jan = 240                      # 4 s a 60 Hz
    melhor_queda, onde = 0.0, None
    for i in range(jan, n):
        if vel[i] > 80:
            continue               # em velocidade alta é só resfriamento
        queda = min(temps[r][i - jan] - temps[r][i] for r in RODAS)
        if queda > melhor_queda:
            melhor_queda, onde = queda, i
    troca = melhor_queda > 20 and maior > 4.0
    if troca:
        sinais.append("troca de pneus (−%.0f °C nos quatro em 4 s)"
                      % melhor_queda)
        forte = True

    if sinais and forte:
        achado = {
            "volta": v.numero,
            "lap": v,
            "sinais": sinais,
            "tipo": "parada",
            "confianca": min(1.0, 0.3 * len(sinais) +
                             (0.5 if ganho > 1.0 else 0.0)),
            "dist_m": dist[trecho[0]] if trecho else 0.0,
            "duracao_lenta_s": maior,
            # Só o trecho devagar, sem reabastecer nem trocar pneu. Numa
            # volta de "Mapear limites", que é devagar de propósito, isso não
            # é box: marcada como box, a volta saía do mapa e a sessão de
            # mapeamento inteira se perdia (ver CHANGELOG 0.12.1).
            "so_lento": ganho <= 1.0 and not troca,
        }
    c["box"] = achado
    return achado


def detectar_boxes(sessao: Session) -> List[Dict[str, Any]]:
    """Acha paradas nos boxes por sinais que não ocorrem em volta normal.

    1. Combustível SUBINDO — reabastecimento. É o sinal mais confiável: em
       pilotagem normal o tanque só desce.
    2. Trecho longo bem devagar — a passagem pelo pit lane.
    3. Queda BRUSCA e simultânea nas quatro temperaturas (troca de pneus).
       Exige que a queda aconteça em poucos segundos E com o carro devagar:
       pneu esfriando em reta também cai, mas devagar e em velocidade alta.

    A parada só é reportada se pelo menos um sinal forte aparecer.
    """
    achados = []
    voltas = sessao.voltas
    for v in voltas:
        if len(v.amostras) < 60:
            continue
        a = _box_da_volta(v)
        if a is not None:
            achados.append(a)

    # Volta de ENTRADA no box: quando a entrada do pit lane fica antes da
    # linha, a volta termina no pit lane — devagar — e a parada cai na volta
    # seguinte. Road Atlanta, 26/10: a volta 13 terminou a 83 km/h (as outras
    # a ~196) e custou 2 s; só tinha sido marcada à mão. Ela é "entrada", não
    # "parada": a separação de stints corta só nas paradas.
    i_v = CHANNEL_IDX["speed_kmh"]
    finais = sorted(v.amostras[-1][i_v] for v in voltas
                    if v.amostras and not v.parcial)
    if finais:
        tipica = finais[len(finais) // 2]
        paradas = {id(a["lap"]): a for a in achados}
        for k in range(1, len(voltas)):
            ant, v = voltas[k - 1], voltas[k]
            if (id(v) in paradas and id(ant) not in paradas and ant.amostras
                    and ant.amostras[-1][i_v] < 0.6 * tipica):
                achados.append({
                    "volta": ant.numero, "lap": ant, "tipo": "entrada",
                    "sinais": ["entrada no box (termina a %.0f km/h)"
                               % ant.amostras[-1][i_v]],
                    "confianca": 0.6, "dist_m": ant.distancia_m,
                    "duracao_lenta_s": 0.0,
                    # entrada de uma "parada" que é só trecho lento também é
                    "so_lento": paradas[id(v)].get("so_lento", False)})
    return achados


def medir_paradas(sessao: Session) -> List[Dict[str, Any]]:
    """Quanto cada parada custou de verdade, pela telemetria (0.15.0).

    Custo = a volta da parada (e a de entrada, se o pit lane começa antes da
    linha) menos o mesmo número de voltas típicas — a mediana das voltas
    limpas da sessão. É o número que vai em "Tempo de cada parada": tudo que
    a parada custa contra uma volta sem parar. Na corrida de 26/10/2026 em
    Road Atlanta: 1:29.096 + 1:58.370 − 2 × 1:27.0 ≈ 33,4 s, o que o piloto
    usava de cabeça. Voltas de "Mapear limites" não contam (o trecho lento
    delas não é box); custo fora de 5 a 180 s é dado estranho e fica fora.
    """
    from .session import FLAGS_TIRAM
    voltas = sessao.voltas
    achados = detectar_boxes(sessao)
    no_box = {id(b["lap"]) for b in achados}
    entradas = {id(b["lap"]) for b in achados if b["tipo"] == "entrada"}
    limpas = sorted(v.tempo_ms / 1000.0 for v in voltas
                    if not v.parcial and v.tempo_ms > 0 and id(v) not in no_box
                    and not any(f in FLAGS_TIRAM for f in v.flags))
    if len(limpas) < 3:
        return []
    tipica = limpas[len(limpas) // 2] if len(limpas) % 2 else \
        (limpas[len(limpas) // 2 - 1] + limpas[len(limpas) // 2]) / 2.0
    indice = {id(v): k for k, v in enumerate(voltas)}
    saida = []
    for b in achados:
        p = b["lap"]
        if (b["tipo"] != "parada" or p.parcial or p.tempo_ms <= 0
                or "mapeamento" in p.flags):
            continue
        usadas = [p]
        k = indice[id(p)]
        if k > 0 and id(voltas[k - 1]) in entradas:
            e = voltas[k - 1]
            if not e.parcial and e.tempo_ms > 0:
                usadas.insert(0, e)
        perda = sum(v.tempo_ms for v in usadas) / 1000.0 - len(usadas) * tipica
        if not 5.0 <= perda <= 180.0:
            continue
        saida.append({"volta": p.numero,
                      "entrada": usadas[0].numero if len(usadas) == 2 else None,
                      "lap": p, "lap_entrada": usadas[0] if len(usadas) == 2 else None,
                      "perda_s": perda, "tipica_s": tipica,
                      "tempos_s": [v.tempo_ms / 1000.0 for v in usadas],
                      "sinais": b.get("sinais", [])})
    return saida


# ---------------------------------------------------------------------------
# Estimativa do composto de pneu (o protocolo NÃO informa)
# ---------------------------------------------------------------------------
# Composto do pneu: referência aprendida, com tabela genérica como último caso
# ---------------------------------------------------------------------------
# Faixas absolutas, válidas só para carro de rua. Um GT3 com asa sustenta mais
# de 2 G com qualquer composto de corrida, então para ele esta tabela sempre
# responde "Racing Soft" e não serve para nada. É o motivo de existir a
# calibração por carro+pista abaixo.
FAIXAS_COMPOSTO = [
    (0.00, 0.95, "Comfort", "aderência baixa"),
    (0.95, 1.15, "Sports", "aderência média"),
    (1.15, 1.40, "Racing Hard/Medium", "aderência alta"),
    (1.40, 9.99, "Racing Soft ou melhor", "aderência muito alta"),
]

ARQ_ADERENCIA = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "dados", "aderencia_pneus.json")


def _chave_ref(carro: str, pista: str) -> str:
    return "%s|%s" % ((carro or "?").strip(), (pista or "?").strip())


def ler_referencias() -> Dict[str, Any]:
    try:
        with open(ARQ_ADERENCIA, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _gravar_referencias(d: Dict[str, Any]) -> None:
    try:
        os.makedirs(os.path.dirname(ARQ_ADERENCIA), exist_ok=True)
        with open(ARQ_ADERENCIA, "w", encoding="utf-8") as fh:
            json.dump(d, fh, ensure_ascii=False, indent=1, sort_keys=True)
    except OSError as exc:
        # Silencioso, isto fazia a identificacao automatica de composto nunca
        # aprender nada — sem nenhum sinal de que havia um problema.
        _reg.error("nao foi possivel gravar a referencia de aderencia "
                   "em %s: %s", ARQ_ADERENCIA, exc)


def g_lateral_de(voltas: Sequence[Lap]) -> float:
    """G lateral sustentado (p98) de um conjunto de voltas."""
    lat = []
    for v in voltas:
        lat += [abs(x) / 9.81 for x in v.canal("sway")]
    return percentil(lat, 0.98) if lat else 0.0


def aprender_aderencia(sessao: Session) -> int:
    """Guarda o G lateral de cada composto que você rotulou nesta sessão.

    A tabela genérica não distingue composto nenhum num carro de corrida. O
    que distingue é comparar o carro com ELE MESMO na MESMA pista: se o Audi
    fez 2,24 G no Racing Soft e 2,05 G no Racing Medium em Autopolis, essa
    diferença identifica o composto nas próximas sessões. Por isso o pneu é
    rotulado por volta (um stint por composto) e não por sessão.
    """
    carro = sessao.car_name or str(sessao.car_code or "")
    pista = sessao.pista or sessao.pista_auto
    if not carro or not pista:
        return 0
    por_composto: Dict[str, List[Lap]] = {}
    for v in sessao.voltas:
        if v.pneu and v.incluida and not v.parcial:
            por_composto.setdefault(v.pneu, []).append(v)
    if not por_composto:
        return 0

    refs = ler_referencias()
    chave = _chave_ref(carro, pista)
    entrada = refs.setdefault(chave, {})
    n = 0
    for composto, voltas in por_composto.items():
        g = g_lateral_de(voltas)
        if g <= 0:
            continue
        antigo = entrada.get(composto)
        if antigo:
            # média ponderada pelo número de voltas já vistas
            peso = antigo.get("voltas", 1)
            novo = (antigo["g"] * peso + g * len(voltas)) / (peso + len(voltas))
            entrada[composto] = {"g": round(novo, 4),
                                 "voltas": peso + len(voltas)}
        else:
            entrada[composto] = {"g": round(g, 4), "voltas": len(voltas)}
        n += 1
    _gravar_referencias(refs)
    return n


def estimar_composto(sessao: Session) -> Dict[str, Any]:
    """Palpite do composto a partir do G lateral sustentado.

    O pacote do GT7 não traz o composto em campo nenhum. O que dá para fazer é
    inferir pela aderência. Com referências já aprendidas para este carro
    nesta pista, o palpite é por proximidade a elas — que é o único jeito de
    separar Racing Hard de Racing Soft num carro de corrida. Sem referência,
    cai na tabela genérica, que só vale para carro de rua.
    """
    voltas = sessao.voltas_incluidas
    if not voltas:
        return {}
    sustentado = g_lateral_de(voltas)
    if sustentado <= 0:
        return {}

    carro = sessao.car_name or str(sessao.car_code or "")
    pista = sessao.pista or sessao.pista_auto
    conhecidas = ler_referencias().get(_chave_ref(carro, pista), {})
    rotulados = sorted({v.pneu for v in voltas if v.pneu})

    if conhecidas:
        composto, dado = min(conhecidas.items(),
                             key=lambda kv: abs(kv[1]["g"] - sustentado))
        dif = abs(dado["g"] - sustentado)
        return {
            "g_lateral_p98": sustentado,
            "faixa": composto,
            "detalhe": "referência sua: %.2f G em %d volta(s)"
                       % (dado["g"], dado["voltas"]),
            "base": "aprendida",
            "informado": ", ".join(rotulados),
            "coerente": (not rotulados) or composto in rotulados,
            "confianca": max(0.0, 1.0 - dif / 0.25),
        }

    faixa = next((nome for lo, hi, nome, _ in FAIXAS_COMPOSTO
                  if lo <= sustentado < hi), "?")
    detalhe = next((d for lo, hi, _, d in FAIXAS_COMPOSTO
                    if lo <= sustentado < hi), "")
    if sustentado > 1.40:
        detalhe += " — acima de 1,40 G a tabela genérica não separa compostos;"\
                   " rotule o pneu em algumas voltas para o programa aprender"\
                   " a referência deste carro nesta pista"
    return {"g_lateral_p98": sustentado, "faixa": faixa, "detalhe": detalhe,
            "base": "tabela genérica",
            "informado": ", ".join(rotulados),
            "coerente": (not rotulados) or
                        any(faixa.split()[0].lower() in r.lower()
                            for r in rotulados)}


# ---------------------------------------------------------------------------
# Diagrama G-G (círculo de aderência)
# ---------------------------------------------------------------------------
def diagrama_gg(v: Lap, n: int = 1200) -> Dict[str, Any]:
    """Pontos (G lateral, G longitudinal) e quanto do círculo foi usado.

    É o gráfico padrão de qualquer telemetria de corrida séria: cada ponto é
    um instante da volta, e a nuvem desenha o envelope de aderência do
    conjunto carro/pneu. Buraco no meio da borda = aderência sobrando ali.
    """
    if not v.amostras:
        return {"pontos": [], "n_amostras": 0}
    lat = v.canal("sway")
    lon = v.canal("surge")
    vel = v.canal("speed_kmh")
    G = 9.80665

    # Parado não diz nada sobre aderência e só suja a nuvem.
    idx = [i for i in range(len(lat)) if vel[i] > 15.0]
    if not idx:
        return {"pontos": [], "n_amostras": 0}
    passo = max(1, len(idx) // n)
    pontos = [(lat[i] / G, lon[i] / G, vel[i]) for i in idx[::passo]]

    raios = [math.hypot(lat[i], lon[i]) / G for i in idx]
    envelope = percentil(raios, 0.99)
    # "uso do círculo": fatia o envelope em 16 setores angulares e vê em
    # quantos o piloto chegou perto da borda. Setor vazio = grip não usado.
    setores_ang = [0.0] * 16
    for i in idx:
        r = math.hypot(lat[i], lon[i]) / G
        if r < 0.15:
            continue
        k = int((math.atan2(lon[i], lat[i]) + math.pi) / (2 * math.pi) * 16) % 16
        if r > setores_ang[k]:
            setores_ang[k] = r
    usados = sum(1 for r in setores_ang if r >= envelope * 0.80)
    return {
        "pontos": pontos,
        "n_amostras": len(idx),
        "envelope_g": envelope,
        "g_lat_esq": max((lat[i] / G for i in idx), default=0.0),
        "g_lat_dir": abs(min((lat[i] / G for i in idx), default=0.0)),
        "g_aceleracao": max((lon[i] / G for i in idx), default=0.0),
        "g_frenagem": abs(min((lon[i] / G for i in idx), default=0.0)),
        "setores_ang": setores_ang,
        "uso_circulo_pct": 100.0 * usados / 16,
    }


# ---------------------------------------------------------------------------
# Balanço: sub ou sobre-esterço
# ---------------------------------------------------------------------------
def balanco_direcao(v: Lap) -> Dict[str, Any]:
    """Compara a guinada real com a que a trajetória exigiria.

    Em regime permanente a_lat = V · ψ̇, então a guinada "de trajetória" é
    a_lat/V. Sobrando guinada, o carro gira mais que a curva que descreve —
    sobre-esterço; faltando, sub-esterço. Não precisa saber entre-eixos nem
    massa, só dos canais que o jogo manda.

    (O `sway` do GT7 tem sinal oposto ao `ang_vel_y`: medido nesta telemetria,
    a correlação entre a guinada real e −a_lat/V é −0,98 com amplitudes quase
    idênticas. Por isso o sinal negativo abaixo.)
    """
    if not v.amostras:
        return {}
    lat = v.canal("sway")
    yaw = v.canal("ang_vel_y")
    vel = v.canal("speed_kmh")
    dist = v.canal("dist_m")

    bruto: List[Tuple[float, float]] = []   # (dist, balanço em °/s)
    for i in range(len(lat)):
        ms = vel[i] / 3.6
        if ms < 12.0 or abs(lat[i]) < 3.0:   # reta ou muito devagar: não vale
            continue
        esperado = -lat[i] / ms
        desvio = yaw[i] - esperado
        # positivo = girando mais que a trajetória, seja curva pra que lado for
        assinado = desvio * (1 if yaw[i] >= 0 else -1)
        bruto.append((dist[i], math.degrees(assinado)))
    if not bruto:
        return {}

    # Média móvel de ~0,25 s antes de classificar. Não é enfeite: a relação
    # a_lat = V·ψ̇ vale em REGIME PERMANENTE, e os picos que ela produz na
    # entrada de curva e na zebra são exatamente onde o modelo não se aplica.
    # No dado real o p99 chega a 19 °/s contra p50 de 2 °/s — sem alisar, o
    # 1% de transitório define a escala do gráfico e achata o que interessa.
    jan = 15
    vals = [g for _d, g in bruto]
    soma = 0.0
    acum = [0.0]
    for g in vals:
        soma += g
        acum.append(soma)
    n = len(vals)
    pontos = []
    for i in range(n):
        a = max(0, i - jan // 2)
        b = min(n, i + jan // 2 + 1)
        pontos.append((bruto[i][0], (acum[b] - acum[a]) / (b - a)))

    sub = sobre = neutro = 0
    for _d, g in pontos:
        if g > 1.5:
            sobre += 1
        elif g < -1.5:
            sub += 1
        else:
            neutro += 1

    total = len(pontos) or 1
    medias = [g for _d, g in pontos]
    return {
        "pontos": pontos,
        "sub_pct": 100.0 * sub / total,
        "sobre_pct": 100.0 * sobre / total,
        "neutro_pct": 100.0 * neutro / total,
        "balanco_medio": media(medias),
        "balanco_p95": percentil([abs(g) for g in medias], 0.95),
        "tendencia": ("sobre-esterço" if media(medias) > 0.8 else
                      "sub-esterço" if media(medias) < -0.8 else "neutro"),
    }


# ---------------------------------------------------------------------------
# Uso do motor: rotação e marchas
# ---------------------------------------------------------------------------
def uso_motor(v: Lap) -> Dict[str, Any]:
    """Histograma de rotação e o que cada marcha entregou.

    Serve para conferir escalonamento: marcha que nunca chega perto do corte
    está longa demais, marcha que bate no corte e fica lá está curta.
    """
    if not v.amostras:
        return {}
    rpm = v.canal("rpm")
    marchas = v.canal("gear")
    vel = v.canal("speed_kmh")
    andando = [i for i in range(len(rpm)) if vel[i] > 5.0]
    if not andando:
        return {}
    rpm_max = max(rpm[i] for i in andando)
    if rpm_max <= 0:
        return {}

    # O eixo começa na MENOR rotação vista com o carro andando, não em zero:
    # um GT3 nunca desce de ~54% do corte, então metade das faixas saía vazia
    # e o gráfico gastava 54% da largura sem informação nenhuma.
    rpm_min = min(rpm[i] for i in andando)
    faixa_ini = math.floor(rpm_min / 500.0) * 500.0
    n_faixas = 12
    largura = max(1.0, (rpm_max - faixa_ini) / n_faixas)
    faixas = [0] * n_faixas
    for i in andando:
        k = int((rpm[i] - faixa_ini) / largura)
        faixas[min(n_faixas - 1, max(0, k))] += 1
    tot = len(andando)

    por_marcha: Dict[int, Dict[str, float]] = {}
    for i in andando:
        g = int(marchas[i])
        if g <= 0:
            continue
        d = por_marcha.setdefault(g, {"amostras": 0, "rpm_max": 0.0,
                                      "rpm_min": 1e9, "vel_max": 0.0})
        d["amostras"] += 1
        d["rpm_max"] = max(d["rpm_max"], rpm[i])
        d["rpm_min"] = min(d["rpm_min"], rpm[i])
        d["vel_max"] = max(d["vel_max"], vel[i])
    for g, d in por_marcha.items():
        d["tempo_s"] = d["amostras"] / 60.0
        d["pct"] = 100.0 * d["amostras"] / tot
        if d["rpm_min"] > 1e8:
            d["rpm_min"] = 0.0

    return {
        "rpm_max": rpm_max,
        "rpm_min": rpm_min,
        "faixas_pct": [100.0 * c / tot for c in faixas],
        "faixa_inicio": faixa_ini,
        "faixa_largura": largura,
        "por_marcha": dict(sorted(por_marcha.items())),
        "pct_acima_90": 100.0 * sum(1 for i in andando
                                    if rpm[i] > rpm_max * 0.90) / tot,
    }


# ---------------------------------------------------------------------------
# Micro-setores: um trecho por curva, em vez de três fatias iguais
# ---------------------------------------------------------------------------
def fronteiras_microsetores(v: Lap, min_m: float = 220.0) -> List[float]:
    """Fronteiras dos micro-setores, como FRAÇÃO da distância da volta.

    Fração e não metro absoluto porque a mesma volta medida em duas passadas
    difere alguns metros; comparar em fração faz os trechos casarem.
    """
    if not v.amostras:
        return []
    curvas = detectar_curvas(v)
    if not curvas:
        return []
    total = v.canal("dist_m")[-1]
    if total <= 0:
        return []
    cortes = [0.0]
    for a, b in zip(curvas, curvas[1:]):
        cortes.append((a["dist_fim"] + b["dist_inicio"]) / 2.0)
    cortes.append(total)
    # Curvas coladas geram trechos de meio segundo que não dizem nada.
    # Absorve o curto no anterior até todo trecho ter tamanho útil.
    limpo = [cortes[0]]
    for c in cortes[1:-1]:
        if c - limpo[-1] >= min_m:
            limpo.append(c)
    limpo.append(cortes[-1])
    if len(limpo) > 2 and limpo[-1] - limpo[-2] < min_m:
        limpo.pop(-2)
    return [c / total for c in limpo]


def microsetores(v: Lap, fracoes: Optional[List[float]] = None
                 ) -> List[Dict[str, Any]]:
    """Divide a volta em trechos ancorados nas curvas.

    Três setores de distância igual escondem onde o tempo foi embora: um
    setor de 1,5 km com seis curvas vira um número só. Aqui cada trecho vai
    do meio de uma reta ao meio da seguinte, com a curva no meio — que é
    como as equipes olham segmento a segmento.

    Passando `fracoes`, usa fronteiras de outra volta: é isso que permite
    comparar dois trechos que representam o mesmo pedaço de pista.
    """
    if not v.amostras:
        return []
    if fracoes is None:
        fracoes = fronteiras_microsetores(v)
    if len(fracoes) < 2:
        return []
    dist = v.canal("dist_m")
    t = v.canal("t_ms")
    vel = v.canal("speed_kmh")
    lat = v.canal("sway")
    total = dist[-1]
    cortes = [f * total for f in fracoes]

    saida = []
    for k in range(len(cortes) - 1):
        d0, d1 = cortes[k], cortes[k + 1]
        i0 = _busca_dist(dist, d0)
        i1 = _busca_dist(dist, d1)
        if i1 <= i0:
            continue
        vs = vel[i0:i1 + 1]
        ls = lat[i0:i1 + 1]
        if not vs:
            continue
        pico = max(ls, key=abs) if ls else 0.0
        saida.append({
            "n": k + 1,
            "lado": "esquerda" if pico > 3.0 else
                    "direita" if pico < -3.0 else "reta",
            "dist_inicio": d0,
            "dist_fim": d1,
            "tempo_ms": t[i1] - t[i0],
            "vel_entrada": vs[0],
            "vel_min": min(vs),
            "vel_max": max(vs),
            "vel_saida": vs[-1],
            "lat_max": abs(pico),
        })
    return saida


def _busca_dist(dist: List[float], alvo: float) -> int:
    """Índice da primeira amostra com distância >= alvo (busca binária)."""
    lo, hi = 0, len(dist) - 1
    while lo < hi:
        meio = (lo + hi) // 2
        if dist[meio] < alvo:
            lo = meio + 1
        else:
            hi = meio
    return lo


def comparar_microsetores(vA: Lap, vB: Lap) -> List[Dict[str, Any]]:
    """Compara duas voltas trecho a trecho, com as MESMAS fronteiras.

    Deixar cada volta achar as próprias curvas não funciona: uma detecta 16
    e a outra 15, os trechos deixam de representar o mesmo pedaço de pista e
    os deltas viram ficção (aqui somavam −5,8 s numa diferença real de
    −0,27 s). As fronteiras saem da volta A e valem para as duas.
    """
    fr = fronteiras_microsetores(vA)
    if len(fr) < 2:
        return []
    a = microsetores(vA, fr)
    b = microsetores(vB, fr)
    saida = []
    for sa, sb in zip(a, b):
        saida.append({
            "n": sa["n"],
            "lado": sa["lado"],
            "dist_inicio": sa["dist_inicio"],
            "dist_fim": sa["dist_fim"],
            "tempo_a_ms": sa["tempo_ms"],
            "tempo_b_ms": sb["tempo_ms"],
            "delta_ms": sa["tempo_ms"] - sb["tempo_ms"],
            "vmin_a": sa["vel_min"],
            "vmin_b": sb["vel_min"],
            "vsaida_a": sa["vel_saida"],
            "vsaida_b": sb["vel_saida"],
        })
    return saida


# ---------------------------------------------------------------------------
# Stints: onde um jogo de pneus começa e termina
# ---------------------------------------------------------------------------
def _temp_inicial(v: Lap, n: int = 60) -> float:
    """Temperatura média das quatro rodas no começo da volta."""
    vals = []
    for r in RODAS:
        c = v.canal("tyre_temp_" + r)[:n]
        if c:
            vals.append(media(c))
    return media(vals) if vals else 0.0


def _temp_tipica(v: Lap) -> float:
    return media([media(v.canal("tyre_temp_" + r)) for r in RODAS])


def segmentar_stints(sessao: Session, queda_c: float = 12.0
                     ) -> List[Dict[str, Any]]:
    """Divide a sessão em jogos de pneus.

    As fronteiras saem de TODAS as voltas, inclusive as parciais. Isso importa:
    numa sessão real daqui o piloto voltou ao menu cinco vezes, e cada volta a
    pista aparece como uma volta de número 0, parcial, com o pneu a 70 °C.
    Filtrar as parciais antes de procurar fronteira apagava exatamente os
    marcos — as voltas completas que sobravam pareciam um stint só.

    Três sinais abrem stint:

    - queda de temperatura de uma volta para a seguinte (pneu novo entra frio);
    - número de volta que anda para trás — o `lap_count` do GT7 reinicia ao
      voltar do menu;
    - parada de box confirmada.
    """
    todas = [v for v in sessao.voltas if v.amostras]
    if not todas:
        return []

    # só as paradas: a volta de entrada no box ainda é do stint anterior
    # pela volta em si: pelo número, uma parada na volta 3 cortava também
    # a volta 3 depois do contador reiniciar (0.15.0)
    voltas_box = {id(b["lap"]) for b in detectar_boxes(sessao)
                  if b.get("tipo", "parada") == "parada"}
    repetidas = ordens_se_repetem(sessao.voltas)
    cortes = [0]
    for i in range(1, len(todas)):
        anterior = _temp_tipica(todas[i - 1])
        agora = _temp_inicial(todas[i])
        reiniciou = todas[i].numero < todas[i - 1].numero
        if (anterior - agora >= queda_c or reiniciou
                or id(todas[i]) in voltas_box):
            cortes.append(i)
    cortes.append(len(todas))

    stints = []
    for k in range(len(cortes) - 1):
        bloco = todas[cortes[k]:cortes[k + 1]]
        # só as voltas inteiras entram na medição; as parciais serviram para
        # achar a fronteira e param por aí
        boas = [v for v in bloco
                if not v.parcial and "incompleta" not in v.flags]
        if not boas:
            continue
        posicoes = [sessao.voltas.index(v) for v in boas]
        stints.append({
            "n": len(stints) + 1,
            "voltas": boas,
            # Identidade, não intervalo de números: o `lap_count` reinicia e o
            # número 1 aparece quatro vezes na mesma sessão. Rotular por
            # "número entre X e Y" marcaria voltas de outro stint.
            "posicoes": posicoes,
            "ids": [v.id for v in boas],
            "numeros": [v.numero for v in boas],
            "primeira": boas[0].numero,
            "ultima": boas[-1].numero,
            "n_voltas": len(boas),
            # algum número deste stint aparece de novo na sessão
            "repete": any(id(v) in repetidas for v in boas),
            "pneu": next((v.pneu for v in boas if v.pneu), ""),
            # mapa de combustível marcado pelo piloto (None = não marcado)
            "mapa": next((v.mapa for v in boas if getattr(v, "mapa", None)), None),
        })
    return stints


def ordens_se_repetem(voltas: Sequence[Lap]) -> Dict[int, int]:
    """id(volta) -> posição dela na sessão (1, 2, ...), só das voltas cujo
    número aparece mais de uma vez; as outras ficam com o nome de sempre.

    O `lap_count` do GT7 reinicia ao voltar do menu: a mesma sessão pode ter
    quatro "volta 1". Sem a posição, a lista mostrava voltas iguais e o
    relatório marcava duas como a melhor (0.15.0). Quase toda sessão real
    tem duas "volta 0" parciais (a de saída e a que sobra no fim): só elas
    ganham a posição, e não a sessão inteira.
    """
    vezes: Dict[int, int] = {}
    for v in voltas:
        vezes[v.numero] = vezes.get(v.numero, 0) + 1
    return {id(v): k + 1 for k, v in enumerate(voltas) if vezes[v.numero] > 1}


def eixo_das_voltas(sessao: Session, voltas: Sequence[Lap]) -> Tuple[List[int], bool]:
    """Onde cada volta fica no eixo X de um gráfico volta a volta: o número,
    ou — se os números se repetem entre as voltas do gráfico — a posição na
    sessão (senão a linha anda para trás). Devolve (valores, pela_posicao)."""
    nums = [v.numero for v in voltas]
    if len(set(nums)) == len(nums):
        return nums, False
    pos = {id(v): k + 1 for k, v in enumerate(sessao.voltas)}
    return [pos[id(v)] for v in voltas], True


def nome_volta(v: Lap, ordens: Optional[Dict[int, int]] = None,
               curto: bool = False, maiuscula: bool = False) -> str:
    """'volta 3' ou, com números repetidos, 'volta 3 (7ª da sessão)';
    curto: 'V3' ou 'V3 (7ª)'. `ordens` vem de `ordens_se_repetem`."""
    k = (ordens or {}).get(id(v))
    if curto:
        return "V%d" % v.numero + (" (%dª)" % k if k else "")
    nome = "volta %d" % v.numero + (" (%dª da sessão)" % k if k else "")
    return "V" + nome[1:] if maiuscula else nome


def rotulo_stint(st: Dict[str, Any]) -> str:
    """Como nomear o stint na tela, tolerando `lap_count` reiniciado."""
    nums = st.get("numeros") or []
    if not nums:
        return "sem voltas"
    # com números repetidos na sessão, dois stints saíam "voltas 1 a 3"
    pos = st.get("posicoes") or []
    faixa = ""
    if st.get("repete") and pos:
        faixa = ("%dª da sessão" % (pos[0] + 1) if len(pos) == 1
                 else "%dª a %dª da sessão" % (pos[0] + 1, pos[-1] + 1))
    crescente = all(b > a for a, b in zip(nums, nums[1:]))
    if crescente and len(nums) > 1:
        return "voltas %d a %d" % (nums[0], nums[-1]) + (" (%s)" % faixa if faixa else "")
    if len(nums) == 1:
        return "volta %d" % nums[0] + (" (%s)" % faixa if faixa else "")
    return "%d voltas%s (contador reiniciou)" % (len(nums),
                                                 ", " + faixa if faixa else "")


# ---------------------------------------------------------------------------
# Impressão digital de um jogo de pneus
# ---------------------------------------------------------------------------
def impressao_stint(voltas: Sequence[Lap]) -> Dict[str, Any]:
    """Grandezas do stint que dependem mais do pneu que da pilotagem.

    Nenhuma delas identifica composto sozinha — o que identifica é o conjunto,
    comparado ao mesmo carro na mesma pista. Ver `identificar_composto`.
    """
    uteis = [v for v in voltas if v.amostras and v.distancia_m > 300]
    if not uteis:
        return {}

    por_volta = []
    for v in uteis:
        lat = [abs(x) / 9.81 for x in v.canal("sway")]
        por_volta.append(percentil(lat, 0.98) if lat else 0.0)

    lat_todos, slip_todos, temps = [], [], []
    for v in uteis:
        lat_todos += [abs(x) / 9.81 for x in v.canal("sway")]
        for r in RODAS:
            slip_todos += [abs(x - 1.0) for x in v.canal("slip_" + r)]
            temps += v.canal("tyre_temp_" + r)

    # queda de aderência ao longo do stint: ajuste de reta em G por volta
    degrad = 0.0
    n = len(por_volta)
    if n >= 4:
        mx = (n - 1) / 2.0
        my = media(por_volta)
        num = sum((i - mx) * (g - my) for i, g in enumerate(por_volta))
        den = sum((i - mx) ** 2 for i in range(n))
        degrad = (num / den) if den else 0.0

    # temperatura de trabalho: mediana da parte estável (ignora o aquecimento)
    estaveis = uteis[1:] if len(uteis) > 2 else uteis
    t_trab = media([_temp_tipica(v) for v in estaveis])

    # O teto sai das MELHORES voltas do stint, não de todas. Medindo tudo, as
    # voltas de aquecimento afundam o número: nesta sessão o stint 1 dava
    # 1,47 G contra 1,93 G do stint 3 — e a diferença era o piloto pegando
    # ritmo, não o pneu. As três melhores voltas medem o que o pneu dá.
    melhores = sorted(por_volta, reverse=True)[:3]
    g_teto = media(melhores) if melhores else 0.0

    # Stint ainda em aquecimento não serve de referência: se a aderência sobe
    # firme volta a volta, o que está mudando é o piloto (ou o pneu entrando
    # em temperatura), não o composto.
    aquecendo = degrad > 0.010 and n >= 3

    return {
        "g_teto": g_teto,
        "g_medio": percentil(lat_todos, 0.98) if lat_todos else 0.0,
        "aquecendo": aquecendo,
        "g_por_volta": por_volta,
        "degradacao_g_por_volta": degrad,
        "temp_trabalho": t_trab,
        "temp_pico": percentil(temps, 0.98) if temps else 0.0,
        "slip_limite": percentil(slip_todos, 0.98) if slip_todos else 0.0,
        "n_voltas": len(uteis),
    }


def _referencias_do_carro(sessao: Session) -> Dict[str, Dict[str, Any]]:
    """Referências aprendidas para este carro, priorizando a mesma pista."""
    carro = sessao.car_name or str(sessao.car_code or "")
    pista = sessao.pista or sessao.pista_auto
    refs = ler_referencias()
    mesma = refs.get(_chave_ref(carro, pista), {})
    if mesma:
        return {k: dict(v, _mesma_pista=True) for k, v in mesma.items()}
    # sem a mesma pista: aproveita outras pistas só para ordenar por dureza
    saida: Dict[str, Dict[str, Any]] = {}
    for chave, comp in refs.items():
        if not chave.startswith((carro or "?") + "|"):
            continue
        for nome, d in comp.items():
            if nome not in saida or d.get("voltas", 0) > saida[nome].get("voltas", 0):
                saida[nome] = dict(d, _mesma_pista=False)
    return saida


def consumo_do_stint(voltas: Sequence[Lap]) -> Optional[float]:
    """Litros por volta de um stint pelo tanque: o do começo da 1ª volta
    menos o do fim da última, dividido pelas voltas (0.17.0). 0 = o tanque
    não baixou (consumo desligado na sala); None = sem dado de combustível."""
    com = [v for v in voltas if v.amostras]
    if not com:
        return None
    f0, f1 = com[0].canal("fuel"), com[-1].canal("fuel")
    if not f0 or not f1:
        return None
    gasto = f0[0] - f1[-1]
    return gasto / len(com) if gasto > 0.5 else 0.0


def identificar_composto(sessao: Session) -> List[Dict[str, Any]]:
    """Palpite de composto para cada stint da sessão.

    Três níveis, do mais forte ao mais fraco:

    1. **Referência sua, mesma pista e mesmo carro.** Compara o teto de
       aderência com o que você já rotulou. É o único nível que separa Racing
       Hard de Racing Soft com alguma segurança.
    2. **Comparação entre os stints da própria sessão.** Sem referência
       absoluta ainda dá para dizer qual jogo tinha mais aderência que o
       outro — e quanto.
    3. **Tabela genérica.** Só distingue Comfort / Sports / Racing, e só em
       carro de rua.

    O que impede de fazer melhor: a aderência medida varia com pilotagem,
    carga de combustível e temperatura de pista. Nesta sessão a variação
    dentro de um mesmo jogo de pneus foi de 0,23 G — mais que a diferença
    esperada entre compostos vizinhos. Por isso a comparação é feita por
    stint (a média de dez voltas corta o ruído umas três vezes) e não volta
    a volta.
    """
    stints = segmentar_stints(sessao)
    if not stints:
        return []
    refs = _referencias_do_carro(sessao)
    tetos = []
    saida = []

    for st in stints:
        imp = impressao_stint(st["voltas"])
        if not imp:
            continue
        tetos.append(imp["g_teto"])
        item = {
            "n": st["n"], "primeira": st["primeira"], "ultima": st["ultima"],
            "n_voltas": st["n_voltas"], "rotulado": st["pneu"],
            "mapa": st.get("mapa"),
            "posicoes": st["posicoes"], "numeros": st["numeros"],
            "rotulo": rotulo_stint(st),
            "impressao": imp,
        }

        if refs:
            nome, dado = min(refs.items(),
                             key=lambda kv: abs(kv[1]["g"] - imp["g_teto"]))
            dif = abs(dado["g"] - imp["g_teto"])
            mesma = dado.get("_mesma_pista", False)
            item.update({
                "palpite": nome,
                "base": "referência sua" + ("" if mesma else " (outra pista)"),
                "confianca": max(0.05, min(0.95, 1.0 - dif / 0.25)) * (1.0 if mesma else 0.5),
                "detalhe": "%.2f G medido contra %.2f G da referência (%d voltas)"
                           % (imp["g_teto"], dado["g"], dado.get("voltas", 0)),
            })
        else:
            faixa = next((nm for lo, hi, nm, _ in FAIXAS_COMPOSTO
                          if lo <= imp["g_teto"] < hi), "?")
            item.update({
                "palpite": faixa,
                "base": "tabela genérica",
                "confianca": 0.5 if imp["g_teto"] < 1.40 else 0.15,
                "detalhe": "%.2f G de teto" % imp["g_teto"]
                           + ("" if imp["g_teto"] < 1.40 else
                              " — acima de 1,40 G a tabela não separa compostos"),
            })
        # Stint curto não mede pneu: o ruído volta a volta (0,06 a 0,19 G
        # medido aqui) é maior que a diferença entre compostos vizinhos, e só
        # a média de várias voltas corta isso. Abaixo de três voltas o palpite
        # continua aparecendo, mas com a confiança que ele merece.
        if imp["n_voltas"] < 3:
            item["confianca"] *= imp["n_voltas"] / 3.0
            item["detalhe"] += " — só %d volta(s); pouco para afirmar" % imp["n_voltas"]
        if imp.get("aquecendo"):
            item["confianca"] *= 0.5

        saida.append(item)

    # nível 2: comparação relativa entre os stints desta sessão.
    # Stint em aquecimento fica de fora da base de comparação: ele mede o
    # piloto, não o pneu.
    estaveis = [t for it, t in zip(saida, tetos)
                if not it["impressao"].get("aquecendo")]
    if len(saida) > 1 and (estaveis or tetos):
        base = max(estaveis or tetos)
        for item, teto in zip(saida, tetos):
            if item["impressao"].get("aquecendo"):
                item["relativo"] = ("stint ainda ganhando ritmo — não serve "
                                    "para comparar pneu")
                item["relativo_pct"] = 0.0
                continue
            dif = 100.0 * (teto - base) / base if base else 0.0
            item["relativo_pct"] = dif
            if abs(dif) < 2.0:
                item["relativo"] = "aderência equivalente à do melhor stint"
            else:
                item["relativo"] = ("%.0f%% menos aderência que o melhor stint"
                                    % abs(dif))
    return saida

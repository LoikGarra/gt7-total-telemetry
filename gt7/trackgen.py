"""Traçados para o simulador: reais, do catálogo ou sintéticos.

Três origens, em ordem de fidelidade:

1. **Sessão gravada** (`de_sessao`). A telemetria do GT7 traz a posição do
   carro, então uma volta gravada *é* o desenho da pista. Sai tudo certo:
   forma, comprimento, curvas e elevação. Só existe para pista que você já
   dirigiu.
2. **Catálogo** (`do_catalogo`). Os 122 circuitos do jogo com comprimento,
   número de curvas, reta mais longa e desnível — mas **sem geometria**. Aqui
   a forma é inventada para bater com esses quatro números. Serve para testar
   a identificação automática de pista; o mapa não vai parecer o circuito.
3. **Sintético** (`sintetico`). A curva paramétrica de sempre, quando só se
   quer um circuito qualquer.

O objeto `Tracado` entrega ponto, altura e curvatura já suavizados. A
curvatura vem pré-calculada da polilinha e não por diferenças finitas: a 60 Hz
o traçado tem tremida suficiente para a derivada segunda explodir, e o carro
do simulador é limitado por aderência — curvatura ruidosa faz ele frear a cada
metro.
"""

from __future__ import annotations

import csv
import glob
import math
import os
import random
import sqlite3
from typing import List, Optional, Sequence, Tuple

DIR_DADOS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                         "dados")
DIR_SESSOES = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "sessoes")

TAU = 2 * math.pi


# ---------------------------------------------------------------------------
def _suavizar(v: Sequence[float], janela: int) -> List[float]:
    """Média móvel circular. O traçado é fechado, então as pontas se encontram."""
    n = len(v)
    if janela < 2 or n < janela:
        return list(v)
    meia = janela // 2
    out = []
    for i in range(n):
        s = 0.0
        for k in range(-meia, meia + 1):
            s += v[(i + k) % n]
        out.append(s / (2 * meia + 1))
    return out


def _reamostrar_fechado(xs, zs, ys, n: int):
    """Redistribui os pontos igualmente ao longo do perímetro."""
    m = len(xs)
    acum = [0.0]
    for i in range(1, m):
        acum.append(acum[-1] + math.hypot(xs[i] - xs[i - 1], zs[i] - zs[i - 1]))
    # fecha o laço de volta ao primeiro ponto
    total = acum[-1] + math.hypot(xs[0] - xs[-1], zs[0] - zs[-1])
    if total <= 0:
        raise ValueError("traçado sem extensão")

    nx, nz, ny = [], [], []
    j = 0
    for i in range(n):
        alvo = total * i / n
        while j < m - 1 and acum[j + 1] < alvo:
            j += 1
        d0 = acum[j]
        d1 = acum[j + 1] if j + 1 < m else total
        f = 0.0 if d1 <= d0 else (alvo - d0) / (d1 - d0)
        k = (j + 1) % m
        nx.append(xs[j] + (xs[k] - xs[j]) * f)
        nz.append(zs[j] + (zs[k] - zs[j]) * f)
        ny.append(ys[j] + (ys[k] - ys[j]) * f)
    return nx, nz, ny, total


class Tracado:
    """Circuito fechado, parametrizado por theta em [0, 2π)."""

    def __init__(self, xs, zs, ys, nome: str = "", origem: str = "",
                 n: int = 900, suavizacao: int = 9):
        xs, zs, ys, _bruto = _reamostrar_fechado(list(xs), list(zs), list(ys), n)
        self.x = _suavizar(xs, suavizacao)
        self.z = _suavizar(zs, suavizacao)
        self.y = _suavizar(ys, max(3, suavizacao * 2))
        self.n = n
        self.nome = nome
        self.origem = origem
        self._medir()

    # ---- métricas ----------------------------------------------------
    def _medir(self):
        n = self.n
        self.comprimento = sum(
            math.hypot(self.x[(i + 1) % n] - self.x[i],
                       self.z[(i + 1) % n] - self.z[i]) for i in range(n))
        self.desnivel = max(self.y) - min(self.y)

        # curvatura por diferenças centradas na polilinha reamostrada
        h = self.comprimento / n
        k = []
        for i in range(n):
            xa, za = self.x[i - 1], self.z[i - 1]
            xb, zb = self.x[i], self.z[i]
            xc, zc = self.x[(i + 1) % n], self.z[(i + 1) % n]
            dx, dz = (xc - xa) / (2 * h), (zc - za) / (2 * h)
            ddx = (xc - 2 * xb + xa) / (h * h)
            ddz = (zc - 2 * zb + za) / (h * h)
            v = math.hypot(dx, dz)
            k.append(0.0 if v < 1e-9 else (dx * ddz - dz * ddx) / (v ** 3))
        self.k = _suavizar(k, 15)
        self.curvas = self._contar_curvas()
        self.reta_mais_longa = self._maior_reta()

    def _contar_curvas(self, limiar: float = 0.0035) -> int:
        """Trechos contínuos de curvatura acima do limiar, com o mesmo sinal."""
        n = self.n
        conta, dentro, sinal = 0, False, 0
        for i in range(n):
            forte = abs(self.k[i]) > limiar
            s = 1 if self.k[i] > 0 else -1
            if forte and (not dentro or s != sinal):
                if not dentro or s != sinal:
                    conta += 1
                dentro, sinal = True, s
            elif not forte:
                dentro = False
        return conta

    def _maior_reta(self, limiar: float = 0.0018) -> float:
        n = self.n
        passo = self.comprimento / n
        melhor = atual = 0.0
        for i in list(range(n)) + list(range(n)):   # duas voltas: pega a emenda
            if abs(self.k[i % n]) < limiar:
                atual += passo
                melhor = max(melhor, atual)
            else:
                atual = 0.0
        return min(melhor, self.comprimento)

    # ---- consulta ----------------------------------------------------
    def _indice(self, th: float) -> Tuple[int, int, float]:
        p = (th % TAU) / TAU * self.n
        i = int(p) % self.n
        return i, (i + 1) % self.n, p - int(p)

    def ponto(self, th: float) -> Tuple[float, float]:
        i, j, f = self._indice(th)
        return (self.x[i] + (self.x[j] - self.x[i]) * f,
                self.z[i] + (self.z[j] - self.z[i]) * f)

    def altura(self, th: float) -> float:
        i, j, f = self._indice(th)
        return self.y[i] + (self.y[j] - self.y[i]) * f

    def curvatura(self, th: float) -> float:
        i, j, f = self._indice(th)
        return self.k[i] + (self.k[j] - self.k[i]) * f

    def tangente(self, th: float) -> Tuple[float, float]:
        i, j, _f = self._indice(th)
        dx, dz = self.x[j] - self.x[i], self.z[j] - self.z[i]
        d = math.hypot(dx, dz) or 1.0
        return dx / d, dz / d

    def resumo(self) -> str:
        return ("%s — %.0f m, %d curvas, reta de %.0f m, desnível %.0f m (%s)"
                % (self.nome or "sem nome", self.comprimento, self.curvas,
                   self.reta_mais_longa, self.desnivel, self.origem))


# ---------------------------------------------------------------------------
# 1. traçado real, de uma sessão gravada
# ---------------------------------------------------------------------------
def de_sessao(caminho: str, n: int = 900) -> Tracado:
    """Extrai o desenho da pista da volta mais completa de uma sessão."""
    con = sqlite3.connect(caminho)
    try:
        nome = ""
        try:
            linha = con.execute(
                "select coalesce(nullif(pista,''), pista_auto) from sessao"
            ).fetchone()
            nome = (linha[0] or "") if linha else ""
        except sqlite3.Error:
            pass
        voltas = con.execute(
            "select id, tempo_ms from volta where parcial = 0 "
            "order by case when tempo_ms > 0 then tempo_ms else 999999999 end"
        ).fetchall()
        if not voltas:
            voltas = con.execute("select id, tempo_ms from volta").fetchall()
        if not voltas:
            raise ValueError("a sessão não tem voltas")
        melhor, pontos = None, []
        for vid, _t in voltas[:4]:
            p = con.execute(
                "select pos_x, pos_y, pos_z from amostra where volta_id = ? "
                "order by rowid", (vid,)).fetchall()
            if len(p) > len(pontos):
                pontos, melhor = p, vid
        if len(pontos) < 200:
            raise ValueError("volta curta demais para virar traçado")
    finally:
        con.close()
    xs = [p[0] for p in pontos]
    ys = [p[1] for p in pontos]
    zs = [p[2] for p in pontos]
    return Tracado(xs, zs, ys, nome=nome or os.path.basename(caminho),
                   origem="traçado real gravado", n=n)


def sessoes_com_pista() -> List[Tuple[str, str]]:
    """[(nome da pista, caminho)] das sessões que servem de traçado."""
    out = []
    for cam in sorted(glob.glob(os.path.join(DIR_SESSOES, "*.db"))):
        try:
            con = sqlite3.connect(cam)
            linha = con.execute(
                "select coalesce(nullif(pista,''), pista_auto) from sessao"
            ).fetchone()
            n = con.execute(
                "select count(*) from volta where parcial = 0").fetchone()[0]
            con.close()
            if n:
                out.append(((linha[0] if linha else "") or
                            os.path.basename(cam), cam))
        except sqlite3.Error:
            continue
    return out


# ---------------------------------------------------------------------------
# 2. traçado do catálogo (forma inventada, assinatura verdadeira)
# ---------------------------------------------------------------------------
def catalogo() -> List[dict]:
    cam = os.path.join(DIR_DADOS, "course.csv")
    if not os.path.exists(cam):
        return []
    with open(cam, encoding="utf-8-sig", newline="") as fh:
        return list(csv.DictReader(fh))


def _achar_no_catalogo(nome: str) -> Optional[dict]:
    alvo = nome.strip().lower()
    linhas = catalogo()
    for l in linhas:
        if l.get("Name", "").lower() == alvo:
            return l
    parciais = [l for l in linhas if alvo in l.get("Name", "").lower()]
    if parciais:
        parciais.sort(key=lambda l: len(l.get("Name", "")))
        return parciais[0]
    return None


def do_catalogo(nome: str, n: int = 900, semente: int = 7) -> Tracado:
    """Circuito com a assinatura do catálogo, mas forma inventada.

    Comprimento, número de curvas, reta mais longa e desnível saem certos — é
    exatamente o que a identificação automática mede. O desenho não
    corresponde ao circuito real: o catálogo não traz geometria.

    O traçado nasce do **perfil de curvatura**: zero nas retas, constante nos
    arcos. Ondular o raio de um círculo (o caminho óbvio) nunca produz reta
    nenhuma — dava 41 curvas e reta de 85 m onde Suzuka tem 20 e 1200 m.
    """
    l = _achar_no_catalogo(nome)
    if l is None:
        raise ValueError("pista '%s' não está no catálogo" % nome)
    comprimento = float(l.get("Length") or 4000)
    curvas = max(2, int(float(l.get("NumCorners") or 12)))
    desnivel = float(l.get("ElevationDiff") or 10)
    reta_alvo = float(l.get("LongestStraight") or 0) or comprimento * 0.15
    oval = str(l.get("IsOval") or "0").strip() == "1"

    rnd = random.Random(semente + int(float(l.get("ID") or 0)))

    # Reparte o perímetro: a reta principal, depois arcos e retas menores.
    reta_alvo = min(reta_alvo, comprimento * 0.42)
    resto = comprimento - reta_alvo
    # cada curva leva um arco e a reta que vem depois dela
    fatias = []
    for i in range(curvas):
        peso = rnd.uniform(0.6, 1.5)
        fatias.append(peso)
    soma = sum(fatias)
    arcos, retas = [], []
    for peso in fatias:
        quota = resto * peso / soma
        # numa pista de rua a curva ocupa mais; num oval, quase tudo é curva
        frac_arco = rnd.uniform(0.55, 0.85) if oval else rnd.uniform(0.30, 0.62)
        arcos.append(quota * frac_arco)
        retas.append(quota * (1.0 - frac_arco))

    # Sentido de cada curva. Um oval vira sempre para o mesmo lado; um
    # circuito alterna, mas não perfeitamente.
    sentidos = []
    for i in range(curvas):
        if oval:
            sentidos.append(1)
        else:
            sentidos.append(1 if rnd.random() < 0.58 else -1)
    if not oval and abs(sum(sentidos)) == curvas:
        sentidos[curvas // 2] *= -1     # evita virar sempre para o mesmo lado

    # A soma dos ângulos tem de dar uma volta inteira para o traçado fechar.
    bruto = [s_ * a for s_, a in zip(sentidos, arcos)]
    total = sum(bruto)
    if abs(total) < 1e-6:
        bruto[0] += comprimento * 0.01
        total = sum(bruto)
    escala = TAU / total
    angulos = [b * escala for b in bruto]      # radianos por curva

    # Percorre o traçado somando as peças
    passos = n * 4
    ds = comprimento / passos
    perfil = []            # curvatura por passo
    seq = [("reta", reta_alvo)]
    for i in range(curvas):
        seq.append(("arco", arcos[i], angulos[i]))
        seq.append(("reta", retas[i]))
    for peca in seq:
        m = max(1, int(round(peca[1] / ds)))
        if peca[0] == "reta":
            perfil.extend([0.0] * m)
        else:
            k = peca[2] / max(1e-6, peca[1])
            perfil.extend([k] * m)
    # ajusta o comprimento total do perfil
    while len(perfil) < passos:
        perfil.append(0.0)
    perfil = perfil[:passos]

    # integra: curvatura -> direção -> posição
    xs, zs = [0.0], [0.0]
    ang = 0.0
    for i in range(passos - 1):
        ang += perfil[i] * ds
        xs.append(xs[-1] + math.cos(ang) * ds)
        zs.append(zs[-1] + math.sin(ang) * ds)

    # Fecha o laço: sobra sempre um resto pequeno, distribuído linearmente ao
    # longo do traçado para não deformar nenhum trecho em especial.
    ex = xs[0] - xs[-1]
    ez = zs[0] - zs[-1]
    xs = [x + ex * i / (passos - 1) for i, x in enumerate(xs)]
    zs = [z + ez * i / (passos - 1) for i, z in enumerate(zs)]

    ys = [0.5 * math.sin(TAU * i / passos)
          + 0.5 * math.sin(3 * TAU * i / passos + 1.1) for i in range(passos)]

    t = Tracado(xs, zs, ys, nome=l.get("Name", nome),
                origem="forma sintética com a assinatura do catálogo", n=n)
    fator = comprimento / t.comprimento
    amp = (desnivel / t.desnivel) if t.desnivel else 0.0
    return Tracado([x * fator for x in t.x], [z * fator for z in t.z],
                   [y * amp for y in t.y], nome=t.nome, origem=t.origem, n=n)


# ---------------------------------------------------------------------------
# 3. traçado sintético de sempre
# ---------------------------------------------------------------------------
def sintetico(comprimento: float = 3430.0, elevacao: float = 12.0,
              n: int = 900) -> Tracado:
    xs, zs, ys = [], [], []
    for i in range(n * 4):
        th = TAU * i / (n * 4)
        xs.append(math.cos(th) + 0.34 * math.cos(3 * th))
        zs.append(math.sin(th) + 0.22 * math.sin(2 * th) - 0.18 * math.sin(4 * th))
        ys.append(0.6 * math.sin(th) + 0.4 * math.sin(3 * th + 1.1))
    t = Tracado(xs, zs, ys, nome="Circuito de Teste", origem="sintético", n=n)
    fator = comprimento / t.comprimento
    amp = (elevacao / t.desnivel) if t.desnivel else 0.0
    return Tracado([x * fator for x in t.x], [z * fator for z in t.z],
                   [y * amp for y in t.y], nome=t.nome, origem=t.origem, n=n)


# ---------------------------------------------------------------------------
def resolver(spec: str, comprimento: float = 3430.0,
             elevacao: float = 12.0) -> Tracado:
    """Interpreta o que veio no --pista.

    Ordem: arquivo -> sessão gravada com esse nome -> catálogo -> sintético.
    """
    if not spec or spec.lower() in ("sintetica", "sintética", "teste"):
        return sintetico(comprimento, elevacao)
    if os.path.exists(spec):
        return de_sessao(spec)
    alvo = spec.strip().lower()
    for nome, cam in sessoes_com_pista():
        if alvo in nome.lower() or alvo in os.path.basename(cam).lower():
            return de_sessao(cam)
    return do_catalogo(spec)

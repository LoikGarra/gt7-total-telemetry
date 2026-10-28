"""Gráficos desenhados em Canvas do tkinter, para o relatório dentro do programa.

Sem dependência externa: tudo é desenhado à mão no Canvas, com eixos, grade,
legenda e leitura no hover.
"""

from __future__ import annotations

import math
import tkinter as tk
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

from . import tema

# Fundo, grade e textos vêm do tema da interface (gt7/tema.py); as cores
# das séries e das rampas continuam as testadas para daltonismo.
SUP = tema.SUPERFICIE
GRADE = "#1f242d"
EIXO = tema.LINHA_FORTE
TINTA = tema.TEXTO
TINTA2 = tema.TEXTO2
MUDO = tema.MUDO
SERIE = ["#3987e5", "#d95926", "#199e70", "#c98500"]
CORES_RODA = {"fl": SERIE[0], "fr": SERIE[1], "rl": SERIE[2], "rr": SERIE[3]}
BOM, ATENCAO, CRITICO = "#0ca30c", "#fab219", "#d03b3b"

RAMPA_SEQ = ["#184f95", "#1c5cab", "#256abf", "#2a78d6", "#3987e5",
             "#5598e7", "#6da7ec", "#86b6ef", "#9ec5f4", "#b7d3f6", "#cde2fb"]
RAMPA_DIV = ["#2a78d6", "#5598e7", "#86b6ef", "#b7d3f6", "#4a4a46",
             "#f0b9a0", "#ec835a", "#e34948", "#d03b3b"]


def interp_cor(rampa: Sequence[str], t: float) -> str:
    t = max(0.0, min(1.0, t if t == t else 0.0))
    pos = t * (len(rampa) - 1)
    i = int(pos)
    if i >= len(rampa) - 1:
        return rampa[-1]
    f = pos - i
    a, b = rampa[i].lstrip("#"), rampa[i + 1].lstrip("#")
    val = lambda k: int(int(a[k:k + 2], 16) +
                        (int(b[k:k + 2], 16) - int(a[k:k + 2], 16)) * f)
    return "#%02x%02x%02x" % (val(0), val(2), val(4))


def num(v: Any, casas: int = 1) -> str:
    if v is None:
        return "—"
    try:
        return (("%%.%df" % casas) % float(v)).replace(".", ",")
    except (TypeError, ValueError):
        return str(v)


def _ticks(v0: float, v1: float, alvo: int = 5) -> List[float]:
    if v1 <= v0:
        return [v0]
    bruto = (v1 - v0) / alvo
    if bruto <= 0:
        return [v0]
    mag = 10 ** math.floor(math.log10(bruto))
    passo = mag
    for m in (1, 2, 2.5, 5, 10):
        passo = m * mag
        if (v1 - v0) / passo <= alvo * 1.5:
            break
    ini = passo * math.floor(v0 / passo)
    out, x = [], ini
    while x <= v1 + passo * 0.01:
        if x >= v0 - passo * 0.01:
            out.append(round(x, 6))
        x += passo
    return out or [v0, v1]


class Base(tk.Canvas):
    """Canvas que se redesenha ao mudar de tamanho."""

    def __init__(self, master, altura=240, **kw):
        super().__init__(master, bg=SUP, highlightthickness=0, bd=0,
                         height=altura, **kw)
        self._alt = altura
        self.bind("<Configure>", lambda _e: self._redesenhar())

    def _redesenhar(self):
        pass


class GraficoLinhas(Base):
    """Linhas multi-série com grade, legenda e leitura no hover."""

    def __init__(self, master, titulo="", rot_x="", rot_y="", casas=1,
                 altura=240, faixa_y=None, linha_zero=False, fmt_x=None):
        super().__init__(master, altura=altura)
        self.titulo = titulo
        self.rot_x, self.rot_y, self.casas = rot_x, rot_y, casas
        self.faixa_y = faixa_y
        self.linha_zero = linha_zero
        self.fmt_x = fmt_x or (lambda v: num(v, 0))
        self.x: List[float] = []
        self.series: List[Tuple[str, str, List[float]]] = []
        self._px = (0, 0)
        self.bind("<Motion>", self._hover)
        self.bind("<Leave>", lambda _e: self._limpar_hover())

    def plotar(self, x, series, titulo=None):
        if titulo is not None:
            self.titulo = titulo
        self.x = list(x)
        self.series = [(n_, c, list(v)) for n_, c, v in series]
        self._redesenhar()

    def _redesenhar(self):
        self.delete("all")
        W = self.winfo_width() or 600
        H = self.winfo_height() or self._alt
        if W < 60 or H < 60 or not self.x or not self.series:
            return
        L, R, T, B = 58, 16, 28 if self.titulo else 12, 30
        if len(self.series) > 1:
            T += 22
        px0, px1, py0, py1 = L, W - R, T, H - B
        self._px = (px0, px1)

        todos = [v for _, _, vals in self.series for v in vals]
        if not todos:
            return
        y0, y1 = self.faixa_y or (min(todos), max(todos))
        if y1 == y0:
            y1 = y0 + 1
        folga = (y1 - y0) * 0.08
        y0, y1 = y0 - folga, y1 + folga
        x0, x1 = min(self.x), max(self.x)
        if x1 == x0:
            x1 = x0 + 1

        ex = lambda v: px0 + (v - x0) * (px1 - px0) / (x1 - x0)
        ey = lambda v: py1 - (v - y0) * (py1 - py0) / (y1 - y0)
        self._ex, self._ey = ex, ey

        if self.titulo:
            self.create_text(L - 46, 14, anchor="w", text=self.titulo,
                             fill=TINTA, font=tema.ft(10))
        for t in _ticks(y0, y1):
            yy = ey(t)
            self.create_line(px0, yy, px1, yy, fill=GRADE)
            self.create_text(px0 - 6, yy, anchor="e", text=num(t, self.casas),
                             fill=MUDO, font=tema.fn(8))
        if self.linha_zero and y0 < 0 < y1:
            self.create_line(px0, ey(0), px1, ey(0), fill=EIXO, width=2)
        for t in _ticks(x0, x1):
            self.create_text(ex(t), H - 16, anchor="n", text=self.fmt_x(t),
                             fill=MUDO, font=tema.fn(8))
        self.create_line(px0, py1, px1, py1, fill=EIXO)

        for i, (nome, cor, vals) in enumerate(self.series):
            pts = []
            for k in range(min(len(self.x), len(vals))):
                pts += [ex(self.x[k]), ey(vals[k])]
            if len(pts) >= 4:
                self.create_line(*pts, fill=cor, width=2, smooth=False,
                                 capstyle="round", joinstyle="round")
            if len(self.series) > 1:
                lx = px0 + i * 150
                self.create_rectangle(lx, T - 16, lx + 9, T - 7, fill=cor,
                                      outline="")
                self.create_text(lx + 14, T - 11, anchor="w", text=nome,
                                 fill=TINTA2, font=tema.f(8))

        self._cross = self.create_line(px0, py0, px0, py1, fill=MUDO,
                                       dash=(3, 3), state="hidden")
        self._tip_bg = self.create_rectangle(0, 0, 0, 0, fill=tema.SUPERFICIE2,
                                             outline=EIXO, state="hidden")
        self._tip = self.create_text(0, 0, anchor="nw", text="", fill=TINTA,
                                     font=tema.fn(8), state="hidden")

    def _limpar_hover(self):
        for item in ("_cross", "_tip_bg", "_tip"):
            if hasattr(self, item):
                self.itemconfigure(getattr(self, item), state="hidden")

    def _hover(self, ev):
        if not self.x or not hasattr(self, "_ex"):
            return
        px0, px1 = self._px
        if not (px0 <= ev.x <= px1):
            self._limpar_hover()
            return
        frac = (ev.x - px0) / max(1, px1 - px0)
        i = max(0, min(len(self.x) - 1, int(round(frac * (len(self.x) - 1)))))
        self.coords(self._cross, ev.x, 0, ev.x, self.winfo_height() - 30)
        self.itemconfigure(self._cross, state="normal")
        linhas = ["%s %s" % (self.fmt_x(self.x[i]), self.rot_x)]
        for nome, _cor, vals in self.series:
            if i < len(vals):
                linhas.append("%s  %s %s" % (nome, num(vals[i], self.casas),
                                             self.rot_y))
        txt = "\n".join(linhas)
        lx = ev.x + 12
        larg = 9 * max(len(l) for l in linhas)
        if lx + larg > self.winfo_width():
            lx = ev.x - larg - 12
        ly = max(6, ev.y - 12)
        self.coords(self._tip, lx + 6, ly + 4)
        self.itemconfigure(self._tip, text=txt, state="normal")
        b = self.bbox(self._tip)
        if b:
            self.coords(self._tip_bg, b[0] - 5, b[1] - 3, b[2] + 5, b[3] + 3)
            self.itemconfigure(self._tip_bg, state="normal")
            self.tag_raise(self._tip_bg)
            self.tag_raise(self._tip)


class MapaPista(Base):
    """Traçado colorido por um canal, dentro dos limites estimados do asfalto."""

    def __init__(self, master, titulo="", altura=320, unidade="", casas=0):
        super().__init__(master, altura=altura)
        self.titulo = titulo
        self.unidade, self.casas = unidade, casas
        self.pontos: List[Tuple[float, float]] = []
        self.valores: List[float] = []
        self.rampa = RAMPA_SEQ
        self.corredor: Optional[Dict[str, Any]] = None
        self.faixa: Optional[Tuple[float, float]] = None
        self.marcas: List[Tuple[float, float]] = []

    def plotar(self, pontos, valores, rampa=None, corredor=None, faixa=None,
               marcas=None, titulo=None):
        if titulo is not None:
            self.titulo = titulo
        self.pontos = list(pontos)
        self.valores = list(valores)
        self.rampa = rampa or RAMPA_SEQ
        self.corredor = corredor
        self.faixa = faixa
        self.marcas = list(marcas or [])
        self._redesenhar()

    def _redesenhar(self):
        self.delete("all")
        W = self.winfo_width() or 400
        H = self.winfo_height() or self._alt
        if W < 60 or H < 60 or len(self.pontos) < 3:
            return
        topo = 26 if self.titulo else 6
        base = 26
        xs = [p[0] for p in self.pontos]
        zs = [p[1] for p in self.pontos]
        if self.corredor:
            for chave in ("borda_esq", "borda_dir"):
                for p in self.corredor.get(chave, []):
                    xs.append(p[0])
                    zs.append(p[1])
        x0, x1, z0, z1 = min(xs), max(xs), min(zs), max(zs)
        m = 14
        k = min((W - 2 * m) / max(1e-6, x1 - x0),
                (H - topo - base - 2 * m) / max(1e-6, z1 - z0))
        dx = (W - (x1 - x0) * k) / 2
        dz = topo + (H - topo - base - (z1 - z0) * k) / 2
        T = lambda p: ((p[0] - x0) * k + dx, (p[1] - z0) * k + dz)

        if self.titulo:
            self.create_text(10, 13, anchor="w", text=self.titulo, fill=TINTA,
                             font=tema.ft(10))

        # asfalto estimado
        if self.corredor and self.corredor.get("borda_esq"):
            esq = [T(p) for p in self.corredor["borda_esq"]]
            dire = [T(p) for p in self.corredor["borda_dir"]]
            poly = []
            for p in esq:
                poly += [p[0], p[1]]
            for p in reversed(dire):
                poly += [p[0], p[1]]
            if len(poly) >= 6:
                self.create_polygon(*poly, fill="#2a3240", outline=tema.LINHA_FORTE)
            # Borda medida (pelos pneus ou por levantamento importado) num
            # traço claro; a estimada fica só como contorno do asfalto.
            fontes = self.corredor.get("fontes") or {}
            for chave, pts in (("borda_esq", esq), ("borda_dir", dire)):
                f = fontes.get(chave) or ""
                trecho: List[float] = []
                for i, p in enumerate(pts):
                    if i < len(f) and f[i] in "MLCI":
                        trecho += [p[0], p[1]]
                        continue
                    if len(trecho) >= 4:
                        self.create_line(*trecho, fill=TINTA2, width=1.5)
                    trecho = []
                if len(trecho) >= 4:
                    self.create_line(*trecho, fill=TINTA2, width=1.5)

        v0, v1 = self.faixa or (min(self.valores), max(self.valores))
        if v1 <= v0:
            v1 = v0 + 1
        for i in range(len(self.pontos) - 1):
            a, b = T(self.pontos[i]), T(self.pontos[i + 1])
            cor = interp_cor(self.rampa, (self.valores[i] - v0) / (v1 - v0))
            self.create_line(a[0], a[1], b[0], b[1], fill=cor, width=3,
                             capstyle="round")
        for q in self.marcas:
            a = T(q)
            self.create_oval(a[0] - 4, a[1] - 4, a[0] + 4, a[1] + 4,
                             outline=CRITICO, width=2)
        ini = T(self.pontos[0])
        self.create_oval(ini[0] - 4, ini[1] - 4, ini[0] + 4, ini[1] + 4,
                         fill=SUP, outline=TINTA, width=2)

        # escala de cor
        lx, ly, lw = 10, H - 16, W - 20
        passos = 30
        self.create_text(lx, ly - 12, anchor="w",
                         text="%s%s" % (num(v0, self.casas), self.unidade),
                         fill=MUDO, font=tema.fn(8))
        self.create_text(lx + lw, ly - 12, anchor="e",
                         text="%s%s" % (num(v1, self.casas), self.unidade),
                         fill=MUDO, font=tema.fn(8))
        for i in range(passos):
            cx = lx + lw * i / passos
            self.create_rectangle(cx, ly - 5, cx + lw / passos + 1, ly + 1,
                                  fill=interp_cor(self.rampa, i / (passos - 1.0)),
                                  outline="")


class GraficoBarras(Base):
    """Barras verticais com linha de base em zero."""

    def __init__(self, master, titulo="", rot_y="", casas=3, altura=200):
        super().__init__(master, altura=altura)
        self.titulo, self.rot_y, self.casas = titulo, rot_y, casas
        self.rotulos: List[str] = []
        self.valores: List[float] = []
        self.cores: List[str] = []

    def plotar(self, rotulos, valores, cores=None, titulo=None):
        if titulo is not None:
            self.titulo = titulo
        self.rotulos = list(rotulos)
        self.valores = list(valores)
        self.cores = list(cores or [SERIE[0]] * len(valores))
        self._redesenhar()

    def _redesenhar(self):
        self.delete("all")
        W = self.winfo_width() or 600
        H = self.winfo_height() or self._alt
        if W < 60 or H < 60 or not self.valores:
            return
        L, R, T, B = 58, 16, 28 if self.titulo else 10, 30
        px0, px1, py0, py1 = L, W - R, T, H - B
        v1 = max(self.valores)
        v0 = min(min(self.valores), 0.0)
        if v1 == v0:
            v1 = v0 + 1
        folga = (v1 - v0) * 0.15
        v1 += folga
        ey = lambda v: py1 - (v - v0) * (py1 - py0) / (v1 - v0)

        if self.titulo:
            self.create_text(10, 14, anchor="w", text=self.titulo, fill=TINTA,
                             font=tema.ft(10))
        for t in _ticks(v0, v1):
            yy = ey(t)
            self.create_line(px0, yy, px1, yy, fill=GRADE)
            self.create_text(px0 - 6, yy, anchor="e", text=num(t, self.casas),
                             fill=MUDO, font=tema.fn(8))
        larg = (px1 - px0) / max(1, len(self.valores))
        bw = max(5, larg - 6)
        base = ey(0)
        for i, v in enumerate(self.valores):
            x = px0 + i * larg + (larg - bw) / 2
            y = ey(v)
            self.create_rectangle(x, min(y, base), x + bw, max(y, base),
                                  fill=self.cores[i % len(self.cores)],
                                  outline="")
            self.create_text(x + bw / 2, H - 16, anchor="n",
                             text=self.rotulos[i], fill=MUDO,
                             font=tema.fn(8))


class Tiles(tk.Canvas):
    """Faixa de números principais, desenhada num canvas só.

    Era um quadro com dois rótulos por número: 36 janelas do Windows para 12
    números, e cada uma se redesenha ao trocar de aba (perto de 1 ms cada).
    Agora são uma caixa e dois textos do canvas por número; as caixas dividem
    a largura por igual, até 6 por linha.
    """

    POR_LINHA = 6
    ESPACO = 3                  # em volta de cada caixa
    PAD_X, PAD_Y = 14, 10       # dentro da caixa
    FOLGA = 3                   # em volta de cada texto (a do rótulo de antes)

    def __init__(self, master, bg=SUP, **kw):
        super().__init__(master, bg=bg, highlightthickness=0, bd=0, height=1, **kw)
        self._bg = bg
        self._itens: List[Tuple[str, str, str]] = []
        self._valores: Dict[str, int] = {}
        self.bind("<Configure>", lambda _e: self._desenhar())

    def _fontes(self):
        return tema.f(8, "bold"), tema.fd(19)

    def definir(self, itens: List[Tuple[str, str, str]]):
        self._itens = list(itens)
        f_rot, f_val = (tema.fonte(self, f) for f in self._fontes())
        n = len(self._itens)
        colunas = min(n, self.POR_LINHA) or 1
        linhas = (n + self.POR_LINHA - 1) // self.POR_LINHA
        larg = max([f_rot.measure(r.upper()) for _c, r, _v in self._itens]
                   + [f_val.measure(v) for _c, _r, v in self._itens] + [40])
        self._alt_caixa = (2 + 2 * self.PAD_Y + 4 * self.FOLGA
                           + f_rot.metrics("linespace") + f_val.metrics("linespace"))
        self.configure(width=colunas * (larg + 2 * (self.PAD_X + self.FOLGA)
                                        + 2 + 2 * self.ESPACO),
                       height=linhas * (self._alt_caixa + 2 * self.ESPACO))
        self._desenhar()

    def _desenhar(self):
        self.delete("all")
        self._valores.clear()
        n = len(self._itens)
        if not n:
            return
        f_rot, f_val = self._fontes()
        ls_rot = tema.fonte(self, f_rot).metrics("linespace")
        colunas = min(n, self.POR_LINHA)
        W = self.winfo_width()
        if W <= 1:
            W = int(self.cget("width"))
        e = self.ESPACO
        larg = (W - colunas * 2 * e) / float(colunas)
        for i, (chave, rotulo, valor) in enumerate(self._itens):
            x = e + (i % self.POR_LINHA) * (larg + 2 * e)
            y = e + (i // self.POR_LINHA) * (self._alt_caixa + 2 * e)
            self.create_rectangle(x, y, x + larg - 1, y + self._alt_caixa - 1,
                                  outline=tema.LINHA, width=1, fill=self._bg)
            xt, yt = x + 1 + self.PAD_X + self.FOLGA, y + 1 + self.PAD_Y + self.FOLGA
            self.create_text(xt, yt, anchor="nw", text=rotulo.upper(), fill=MUDO,
                             font=f_rot, tags=("rotulo",))
            self._valores[chave] = self.create_text(
                xt, yt + ls_rot + 2 * self.FOLGA, anchor="nw", text=valor,
                fill=TINTA, font=f_val)

    def atualizar(self, chave: str, valor: str):
        for i, (c, r, _v) in enumerate(self._itens):
            if c == chave:
                self._itens[i] = (c, r, valor)
                self.itemconfigure(self._valores[c], text=valor)


class DiagramaGG(Base):
    """Círculo de aderência: cada ponto é um instante da volta.

    Eixos em escala IGUAL de propósito — num diagrama G-G a forma da nuvem é
    a informação, e esticar um eixo mente sobre o envelope. Os anéis de 1 G
    dão a referência de leitura.
    """

    def __init__(self, master, titulo="Diagrama G-G", altura=320):
        super().__init__(master, altura=altura)
        self.titulo = titulo
        self.pontos: List[Tuple[float, float, float]] = []
        self.envelope = 0.0
        self.legenda = ""

    def plotar(self, pontos, envelope=0.0, legenda=""):
        self.pontos = list(pontos)
        self.envelope = envelope
        self.legenda = legenda
        self._redesenhar()

    def _redesenhar(self):
        self.delete("all")
        W = self.winfo_width() or 600
        H = self.winfo_height() or self._alt
        if W < 80 or H < 80 or not self.pontos:
            return
        T = 28 if self.titulo else 8
        L, R, B = 44, 14, 30
        cw, ch = W - L - R, H - T - B
        if cw < 40 or ch < 40:
            return

        lim = max(1.0, math.ceil(max(max(abs(x), abs(y))
                                     for x, y, _v in self.pontos) * 2) / 2)
        # escala única para os dois eixos: o menor lado manda
        esc = min(cw, ch) / (2 * lim)
        cx = L + cw / 2
        cy = T + ch / 2
        ex = lambda g: cx + g * esc
        ey = lambda g: cy - g * esc

        if self.titulo:
            self.create_text(8, 14, anchor="w", text=self.titulo, fill=TINTA,
                             font=tema.ft(10))

        # anéis de 1 G
        anel = 0.5
        while anel <= lim + 1e-9:
            r = anel * esc
            self.create_oval(cx - r, cy - r, cx + r, cy + r, outline=GRADE)
            self.create_text(cx + r - 2, cy - 7, anchor="e",
                             text="%.1fG" % anel, fill=MUDO,
                             font=tema.fn(7))
            anel += 0.5
        self.create_line(cx - cw / 2, cy, cx + cw / 2, cy, fill=EIXO)
        self.create_line(cx, T, cx, T + ch, fill=EIXO)

        # rótulos dos quadrantes: o que cada direção significa
        self.create_text(cx, T + 4, anchor="n", text="acelerando",
                         fill=MUDO, font=tema.f(7))
        self.create_text(cx, T + ch - 4, anchor="s", text="freando",
                         fill=MUDO, font=tema.f(7))
        self.create_text(L + 2, cy - 6, anchor="w", text="curva dir.",
                         fill=MUDO, font=tema.f(7))
        self.create_text(W - R - 2, cy - 6, anchor="e", text="curva esq.",
                         fill=MUDO, font=tema.f(7))

        # nuvem colorida pela velocidade
        vs = [v for _x, _y, v in self.pontos]
        v0, v1 = min(vs), max(vs)
        span = (v1 - v0) or 1.0
        for gx, gy, vel in self.pontos:
            px, py = ex(gx), ey(gy)
            cor = interp_cor(RAMPA_SEQ, (vel - v0) / span)
            self.create_oval(px - 1.6, py - 1.6, px + 1.6, py + 1.6,
                             fill=cor, outline="")

        if self.envelope > 0:
            r = self.envelope * esc
            self.create_oval(cx - r, cy - r, cx + r, cy + r,
                             outline=SERIE[1], dash=(4, 3))
        if self.legenda:
            self.create_text(W - R, H - 10, anchor="e", text=self.legenda,
                             fill=MUDO, font=tema.fn(8))


class Histograma(Base):
    """Barras verticais para distribuição (rotação, uso de marcha)."""

    def __init__(self, master, titulo="", rot_x="", altura=200, cor=None):
        super().__init__(master, altura=altura)
        self.titulo, self.rot_x = titulo, rot_x
        self.cor = cor or SERIE[0]
        self.rotulos: List[str] = []
        self.valores: List[float] = []

    def plotar(self, rotulos, valores, titulo=None):
        if titulo is not None:
            self.titulo = titulo
        self.rotulos = list(rotulos)
        self.valores = list(valores)
        self._redesenhar()

    def _redesenhar(self):
        self.delete("all")
        W = self.winfo_width() or 600
        H = self.winfo_height() or self._alt
        if W < 60 or H < 60 or not self.valores:
            return
        L, R, T, B = 42, 12, 26 if self.titulo else 8, 30
        pw, ph = W - L - R, H - T - B
        if pw < 20 or ph < 20:
            return
        vmax = max(self.valores) or 1.0
        n = len(self.valores)
        larg = pw / n

        if self.titulo:
            self.create_text(8, 13, anchor="w", text=self.titulo, fill=TINTA,
                             font=tema.ft(10))
        for t in _ticks(0, vmax, 4):
            yy = T + ph - (t / vmax) * ph
            self.create_line(L, yy, L + pw, yy, fill=GRADE)
            self.create_text(L - 6, yy, anchor="e", text=num(t, 0),
                             fill=MUDO, font=tema.fn(8))
        for i, v in enumerate(self.valores):
            x0 = L + i * larg + larg * 0.15
            x1 = L + (i + 1) * larg - larg * 0.15
            alt = (v / vmax) * ph
            if alt < 1:
                continue
            y0 = T + ph - alt
            # canto arredondado no topo, base ancorada no eixo
            r = min(4, (x1 - x0) / 2, alt)
            self.create_polygon(
                x0, T + ph, x0, y0 + r, x0 + r, y0, x1 - r, y0,
                x1, y0 + r, x1, T + ph,
                fill=self.cor, outline="", smooth=False)
        self.create_line(L, T + ph, L + pw, T + ph, fill=EIXO)
        for i, rot in enumerate(self.rotulos):
            if n > 14 and i % 2:
                continue
            self.create_text(L + (i + 0.5) * larg, T + ph + 6, anchor="n",
                             text=rot, fill=MUDO, font=tema.fn(8))
        if self.rot_x:
            self.create_text(L + pw, H - 6, anchor="se", text=self.rot_x,
                             fill=MUDO, font=tema.f(8))

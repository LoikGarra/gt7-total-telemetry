"""Gráficos desenhados em Canvas do tkinter, para o relatório dentro do programa.

Sem dependência externa: tudo é desenhado à mão no Canvas, com eixos, grade,
legenda e leitura no hover.

Zoom horizontal em todo `GraficoLinhas`: Ctrl + roda amplia no ponto do mouse,
arrastar escolhe um trecho, Shift + roda anda, duplo clique volta a tudo.
Gráficos com a mesma `Sincronia` andam juntos (mesmo trecho, mesmo cursor), e
o `MapaPista` ligado a ela mostra o carro no ponto do cursor.
"""

from __future__ import annotations

import bisect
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
        s = ("%%.%df" % casas) % float(v)
    except (TypeError, ValueError):
        return str(v)
    if s.startswith("-") and not s.strip("-0."):
        s = s[1:]                 # o zero do eixo saía "-0,000"
    return s.replace(".", ",")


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


def interpolar(x: Sequence[float], y: Sequence[float], alvo: float) -> Optional[float]:
    """y em `alvo`, linear entre as amostras vizinhas (`x` em ordem)."""
    n = min(len(x), len(y))
    if not n:
        return None
    i = bisect.bisect_left(x, alvo, 0, n)
    if i <= 0:
        return y[0]
    if i >= n:
        return y[n - 1]
    x0, x1 = x[i - 1], x[i]
    if x1 <= x0:
        return y[i]
    return y[i - 1] + (y[i] - y[i - 1]) * (alvo - x0) / (x1 - x0)


def decimar(x: Sequence[float], y: Sequence[float], x0: float, x1: float,
            colunas: int) -> Tuple[List[float], List[float]]:
    """Os pontos de (x, y) entre x0 e x1, prontos para desenhar.

    As pontas são interpoladas exatamente em x0 e x1 (a linha encosta na
    borda do gráfico, sem vazar). Com mais de 2 pontos por coluna de pixel,
    cada coluna fica só com o menor e o maior, na ordem em que aparecem: os
    picos de freio continuam lá, que é o que uma média ou uma amostra a cada
    tantos pontos apagaria. Uma volta tem ~5000 amostras e o gráfico ~800 px.
    """
    n = min(len(x), len(y))
    if n == 0 or x1 <= x0:
        return [], []
    i0 = bisect.bisect_right(x, x0, 0, n)      # o primeiro depois de x0
    i1 = bisect.bisect_left(x, x1, 0, n)       # o primeiro em x1 ou depois
    xs: List[float] = []
    ys: List[float] = []
    if x[0] <= x0 <= x[n - 1]:
        xs.append(x0)
        ys.append(interpolar(x, y, x0))
    if i1 - i0 <= 2 * max(1, colunas):
        xs.extend(x[i0:i1])
        ys.extend(y[i0:i1])
    else:
        larg = (x1 - x0) / float(colunas)
        atual = None
        lo = hi = -1
        for i in range(i0, i1):
            c = int((x[i] - x0) / larg)
            if c != atual:
                if atual is not None:
                    for k in sorted({lo, hi}):
                        xs.append(x[k])
                        ys.append(y[k])
                atual, lo, hi = c, i, i
            else:
                if y[i] < y[lo]:
                    lo = i
                if y[i] > y[hi]:
                    hi = i
        if atual is not None:
            for k in sorted({lo, hi}):
                xs.append(x[k])
                ys.append(y[k])
    if x[0] <= x1 <= x[n - 1]:
        xs.append(x1)
        ys.append(interpolar(x, y, x1))
    return xs, ys


PEDACO = 64         # pontos por item de linha


def linha_em_pedacos(cv: tk.Canvas, pts: Sequence[float], **opcoes) -> None:
    """Uma linha longa em itens de até `PEDACO` pontos, emendados.

    O Tk redesenha os itens que cruzam a área que mudou, e um item de linha
    grossa é redesenhado INTEIRO: mover o cursor sobre uma linha de 1600
    pontos num item só custava 23 ms; em pedaços, 1,2 ms (6 gráficos por
    movimento do mouse: 51 ms → poucos ms).
    """
    n = len(pts) // 2
    for a in range(0, n - 1, PEDACO):
        b = min(n, a + PEDACO + 1)
        cv.create_line(*pts[2 * a:2 * b], **opcoes)


class Sincronia:
    """Liga gráficos que dividem o mesmo eixo X — a distância na volta.

    O trecho visível (zoom) e o cursor de um valem para todos, e o mapa da
    pista se inscreve para seguir o cursor. Membros respondem a
    `faixa_dados()` ((min, max) do X, ou None), `_ao_zoom()` e
    `_ao_cursor(x)`. O redesenho do zoom sai uma vez por ciclo ocioso do Tk:
    a roda manda vários eventos seguidos.
    """

    MINIMO = 20.0       # o trecho mais curto que dá para ampliar (m)

    def __init__(self):
        self._membros: List[Any] = []
        self._ouvintes: List[Callable[[int], None]] = []
        self.faixa: Optional[Tuple[float, float]] = None   # None = tudo
        self.cursor: Optional[float] = None
        self._pendente = None

    def inscrever(self, membro) -> None:
        if membro not in self._membros:
            self._membros.append(membro)

    def sair(self, membro) -> None:
        if membro in self._membros:
            self._membros.remove(membro)

    def ao_mudar(self, funcao: Callable[[int], None]) -> None:
        """`funcao(percentual)` a cada zoom (a etiqueta "100%" da barra)."""
        self._ouvintes.append(funcao)

    def _vivos(self) -> List[Any]:
        vivos = []
        for m in self._membros:
            try:
                if m.winfo_exists():
                    vivos.append(m)
            except tk.TclError:
                pass
        self._membros = vivos
        return vivos

    def limites(self) -> Optional[Tuple[float, float]]:
        faixas = [f for f in (m.faixa_dados() for m in self._vivos()) if f]
        if not faixas:
            return None
        return min(f[0] for f in faixas), max(f[1] for f in faixas)

    def visivel(self) -> Optional[Tuple[float, float]]:
        return self.faixa or self.limites()

    def percentual(self) -> int:
        lim = self.limites()
        if not lim or not self.faixa:
            return 100
        return int(round(100.0 * (lim[1] - lim[0])
                         / max(1e-9, self.faixa[1] - self.faixa[0])))

    # ---- zoom -------------------------------------------------------------
    def ampliar(self, a: float, b: float) -> None:
        """Mostra o trecho de a até b (preso dentro dos dados)."""
        lim = self.limites()
        if not lim:
            return
        a, b = min(a, b), max(a, b)
        total = lim[1] - lim[0]
        minimo = min(self.MINIMO, total)
        if b - a < minimo:
            meio = (a + b) / 2.0
            a, b = meio - minimo / 2.0, meio + minimo / 2.0
        if a < lim[0]:
            a, b = lim[0], b + (lim[0] - a)
        if b > lim[1]:
            a, b = a - (b - lim[1]), lim[1]
        a = max(a, lim[0])
        self.faixa = None if (b - a) >= total - 1e-9 else (a, b)
        self._agendar()

    def zoom(self, fator: float, ancora: Optional[float] = None) -> None:
        """Amplia (fator > 1) ou afasta, mantendo `ancora` no mesmo lugar."""
        vis = self.visivel()
        if not vis or fator <= 0:
            return
        x0, x1 = vis
        if ancora is None:
            ancora = (x0 + x1) / 2.0
        self.ampliar(ancora - (ancora - x0) / fator, ancora + (x1 - ancora) / fator)

    def deslocar(self, fracao: float) -> None:
        """Anda o trecho visível `fracao` da largura dele (− para trás)."""
        if not self.faixa:
            return
        x0, x1 = self.faixa
        d = (x1 - x0) * fracao
        self.ampliar(x0 + d, x1 + d)

    def tudo(self) -> None:
        self.faixa = None
        self._agendar()

    def _agendar(self) -> None:
        if self._pendente is not None:
            return
        vivos = self._vivos()
        if not vivos:
            return
        self._pendente = vivos[0].after_idle(self._aplicar)

    def _aplicar(self) -> None:
        self._pendente = None
        for m in self._vivos():
            m._ao_zoom()
        pct = self.percentual()
        for f in self._ouvintes:
            try:
                f(pct)
            except tk.TclError:
                pass                     # a barra já foi destruída

    # ---- cursor -----------------------------------------------------------
    def mover_cursor(self, x: Optional[float]) -> None:
        self.cursor = x
        for m in self._vivos():
            m._ao_cursor(x)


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
    """Linhas multi-série com grade, legenda e leitura no hover.

    Zoom só no eixo X (o Y fica o da volta inteira, para comparar trechos):
    Ctrl + roda amplia no ponto do mouse, arrastar escolhe um trecho, Shift +
    roda anda, duplo clique volta a tudo. Com uma `sincronia` em comum, os
    gráficos mostram o mesmo trecho e o mesmo cursor; sem ela, cada um tem a
    sua. Os dados entram inteiros (sem reamostrar): `decimar` reduz o que vai
    para a tela, preservando os picos.
    """

    L, R, B = 58, 16, 30            # margens do gráfico

    def __init__(self, master, titulo="", rot_x="", rot_y="", casas=1,
                 altura=240, faixa_y=None, linha_zero=False, fmt_x=None,
                 sincronia: Optional[Sincronia] = None):
        super().__init__(master, altura=altura)
        self.titulo = titulo
        self.rot_x, self.rot_y, self.casas = rot_x, rot_y, casas
        self.faixa_y = faixa_y
        self.linha_zero = linha_zero
        self.fmt_x = fmt_x or (lambda v: num(v, 0))
        self.x: List[float] = []
        self.series: List[Tuple[str, str, List[float]]] = []
        self._px = (0, 0)
        self._py = (0, 0)
        self._y_mouse: Optional[int] = None
        self._sel: Optional[float] = None       # onde o arrasto começou (px)
        self.sinc = sincronia or Sincronia()
        self.sinc.inscrever(self)
        self.bind("<Motion>", self._hover)
        self.bind("<Leave>", self._saiu)
        self.bind("<ButtonPress-1>", self._apertou)
        self.bind("<B1-Motion>", self._arrastou)
        self.bind("<ButtonRelease-1>", self._soltou)
        self.bind("<Double-Button-1>", lambda _e: self.sinc.tudo())
        self.bind("<Control-MouseWheel>", self._roda_zoom)
        self.bind("<Shift-MouseWheel>", self._roda_anda)

    def plotar(self, x, series, titulo=None):
        if titulo is not None:
            self.titulo = titulo
        x = list(x)
        series = [(n_, c, list(v)) for n_, c, v in series]
        if any(x[i + 1] < x[i] for i in range(len(x) - 1)):
            # a busca do cursor e o recorte do zoom pedem X em ordem
            ordem = sorted(range(len(x)), key=x.__getitem__)
            x = [x[i] for i in ordem]
            series = [(n_, c, [v[i] for i in ordem if i < len(v)])
                      for n_, c, v in series]
        self.x = x
        self.series = series
        self._redesenhar()

    # ---- membro da sincronia ---------------------------------------------
    def faixa_dados(self) -> Optional[Tuple[float, float]]:
        return (self.x[0], self.x[-1]) if self.x else None

    def _ao_zoom(self) -> None:
        self._redesenhar()

    def _ao_cursor(self, x: Optional[float]) -> None:
        self._mostrar_cursor(x)

    # ---- desenho ------------------------------------------------------------
    def _redesenhar(self):
        self.delete("all")
        W = self.winfo_width() or 600
        H = self.winfo_height() or self._alt
        if W < 60 or H < 60 or not self.x or not self.series:
            return
        L, R, T, B = self.L, self.R, 28 if self.titulo else 12, self.B
        if len(self.series) > 1:
            T += 22
        px0, px1, py0, py1 = L, W - R, T, H - B
        self._px = (px0, px1)
        self._py = (py0, py1)

        todos = [v for _, _, vals in self.series for v in vals]
        if not todos:
            return
        y0, y1 = self.faixa_y or (min(todos), max(todos))
        if y1 == y0:
            y1 = y0 + 1
        folga = (y1 - y0) * 0.08
        y0, y1 = y0 - folga, y1 + folga
        x0, x1 = self.sinc.visivel() or (self.x[0], self.x[-1])
        if x1 == x0:
            x1 = x0 + 1
        self._vx = (x0, x1)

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

        colunas = max(1, int(px1 - px0))
        for i, (nome, cor, vals) in enumerate(self.series):
            xs, ys = decimar(self.x, vals, x0, x1, colunas)
            pts = []
            for k in range(len(xs)):
                pts += [ex(xs[k]), ey(ys[k])]
            if len(pts) >= 4:
                linha_em_pedacos(self, pts, fill=cor, width=2, smooth=False,
                                 capstyle="round", joinstyle="round")
            if len(self.series) > 1:
                lx = px0 + i * 150
                self.create_rectangle(lx, T - 16, lx + 9, T - 7, fill=cor,
                                      outline="")
                self.create_text(lx + 14, T - 11, anchor="w", text=nome,
                                 fill=TINTA2, font=tema.f(8))

        self._cross = self.create_line(px0, py0, px0, py1, fill=TINTA2,
                                       state="hidden")
        self._pontos_cursor = [self.create_oval(0, 0, 0, 0, fill=cor, outline=SUP,
                                                state="hidden")
                               for _n, cor, _v in self.series]
        self._tip_bg = self.create_rectangle(0, 0, 0, 0, fill=tema.SUPERFICIE2,
                                             outline=EIXO, state="hidden")
        self._tip = self.create_text(0, 0, anchor="nw", text="", fill=TINTA,
                                     font=tema.fn(8), state="hidden")
        self._selecao = self.create_rectangle(0, py0, 0, py1, fill=tema.ACENTO,
                                              outline=tema.ACENTO, stipple="gray25",
                                              state="hidden")
        if self.sinc.cursor is not None:
            self._mostrar_cursor(self.sinc.cursor)

    # ---- cursor ------------------------------------------------------------
    def _x_de(self, px: float) -> float:
        x0, x1 = self._vx
        p0, p1 = self._px
        return x0 + (px - p0) * (x1 - x0) / max(1, p1 - p0)

    def _limpar_hover(self):
        for item in ("_cross", "_tip_bg", "_tip"):
            if hasattr(self, item):
                self.itemconfigure(getattr(self, item), state="hidden")
        for item in getattr(self, "_pontos_cursor", []):
            self.itemconfigure(item, state="hidden")

    def _mostrar_cursor(self, x: Optional[float]) -> None:
        """Linha, bolinhas nas séries e os valores em `x` — neste gráfico,
        venha o cursor dele ou de outro da mesma sincronia."""
        if x is None or not self.x or not hasattr(self, "_vx"):
            self._limpar_hover()
            return
        x0, x1 = self._vx
        if not (x0 <= x <= x1):
            self._limpar_hover()
            return
        px = self._ex(x)
        py0, py1 = self._py
        self.coords(self._cross, px, py0, px, py1)
        self.itemconfigure(self._cross, state="normal")
        linhas = ["%s %s" % (self.fmt_x(x), self.rot_x)]
        for k, (nome, _cor, vals) in enumerate(self.series):
            v = interpolar(self.x, vals, x)
            if v is None:
                continue
            linhas.append("%s  %s %s" % (nome, num(v, self.casas), self.rot_y))
            py = self._ey(v)
            self.coords(self._pontos_cursor[k], px - 3.5, py - 3.5, px + 3.5, py + 3.5)
            self.itemconfigure(self._pontos_cursor[k], state="normal")
        txt = "\n".join(linhas)
        larg = 9 * max(len(l) for l in linhas)
        lx = px + 12
        if lx + larg > self.winfo_width():
            lx = px - larg - 12
        # no gráfico em que está o mouse, a caixa acompanha o mouse; nos
        # outros, fica no alto
        ly = max(6, self._y_mouse - 12) if self._y_mouse is not None else py0 + 2
        self.coords(self._tip, lx + 6, ly + 4)
        self.itemconfigure(self._tip, text=txt, state="normal")
        b = self.bbox(self._tip)
        if b:
            self.coords(self._tip_bg, b[0] - 5, b[1] - 3, b[2] + 5, b[3] + 3)
            self.itemconfigure(self._tip_bg, state="normal")
            self.tag_raise(self._tip_bg)
            self.tag_raise(self._tip)

    def _hover(self, ev):
        if not self.x or not hasattr(self, "_vx"):
            return
        px0, px1 = self._px
        if not (px0 <= ev.x <= px1):
            self._y_mouse = None
            self.sinc.mover_cursor(None)
            return
        self._y_mouse = ev.y
        self.sinc.mover_cursor(self._x_de(ev.x))

    def _saiu(self, _ev=None):
        self._y_mouse = None
        if self._sel is None:
            self.sinc.mover_cursor(None)

    # ---- zoom ----------------------------------------------------------------
    def _apertou(self, ev):
        px0, px1 = self._px
        self._sel = ev.x if self.x and px0 <= ev.x <= px1 else None

    def _arrastou(self, ev):
        if self._sel is None or not hasattr(self, "_selecao"):
            return
        px0, px1 = self._px
        x = max(px0, min(px1, ev.x))
        py0, py1 = self._py
        self.coords(self._selecao, min(self._sel, x), py0, max(self._sel, x), py1)
        self.itemconfigure(self._selecao, state="normal")
        self._hover(ev)

    def _soltou(self, ev):
        if self._sel is None:
            return
        px0, px1 = self._px
        a, b = self._sel, max(px0, min(px1, ev.x))
        self._sel = None
        if hasattr(self, "_selecao"):
            self.itemconfigure(self._selecao, state="hidden")
        if abs(b - a) >= 6:                  # um clique não é um trecho
            self.sinc.ampliar(self._x_de(a), self._x_de(b))

    def _roda_zoom(self, ev):
        if self.x and hasattr(self, "_vx"):
            px0, px1 = self._px
            ancora = self._x_de(max(px0, min(px1, ev.x)))
            self.sinc.zoom(1.25 ** (ev.delta / 120.0), ancora)
        return "break"                       # não rola a página junto

    def _roda_anda(self, ev):
        self.sinc.deslocar(-0.15 * ev.delta / 120.0)
        return "break"


class MapaPista(Base):
    """Traçado colorido por um canal, dentro dos limites estimados do asfalto.

    Três modos. "inteira": a pista cabe no quadro (o desenho de sempre).
    "seguir": a escala vira pixels por metro e a vista anda com o cursor da
    `Sincronia` ligada (`ligar`), com o carro no centro — a seta mostra para
    onde ele aponta. "livre": a mesma escala, mas a vista fica onde a pessoa
    a deixou (arrastando com o botão do meio, ou ampliando no ponto do
    mouse a partir da pista inteira); a seta continua andando com o cursor.

    Roda do mouse: zoom no ponto da pista sob o mouse. Botão do meio: arrasta
    a pista (e solta o mapa do carro). Na pista inteira e na vista livre,
    passar o mouse sobre o traçado move o cursor dos gráficos ligados.

    Fora da pista inteira tudo é desenhado UMA vez na escala e o cursor só
    move a vista (xview/yview): redesenhar a pista inteira a cada movimento
    do mouse custaria dezenas de ms.

    Cores: `valores` numa rampa (velocidade, temperatura) ou `cores` prontas
    por ponto (pedais), com a `legenda` [(cor, texto)]. `marcas`: círculos
    vermelhos onde o carro estava fora da pista.
    """

    ESCALA_MIN, ESCALA_MAX = 0.1, 12.0     # px por metro (seguir e livre)
    VISTA_M = 120.0                        # o que o modo seguir mostra ao abrir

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
        self.dist: List[float] = []
        self.cores: Optional[List[str]] = None
        self.legenda: Optional[List[Tuple[str, str]]] = None
        self.modo = "inteira"
        self.escala: Optional[float] = None
        self.sinc: Optional[Sincronia] = None
        # avisado quando o mouse muda o modo (os botões da aba acompanham)
        self.ao_mudar_modo: Optional[Callable[[str], None]] = None
        self._centro: Optional[Tuple[float, float]] = None   # o carro (m)
        self._vista: Optional[Tuple[float, float]] = None    # meio da tela (m)
        self._T: Callable[[Tuple[float, float]], Tuple[float, float]] = lambda p: p
        self._transf = (1.0, 0.0, 0.0, 0.0, 0.0)   # k, x0, z0, dx, dz de _T
        self._tela: List[Tuple[float, float]] = []  # pontos já no canvas
        self._origem = (0.0, 0.0)          # canto da vista, para os fixos
        self._do_mapa = False              # o cursor veio do mouse no mapa
        self.bind("<Motion>", self._hover)
        self.bind("<Leave>", self._saiu)
        self.bind("<MouseWheel>", self._roda)
        self.bind("<ButtonPress-2>", self._agarrou)
        self.bind("<B2-Motion>", self._arrastou)
        self.bind("<ButtonRelease-2>", self._soltou)

    def plotar(self, pontos, valores, rampa=None, corredor=None, faixa=None,
               marcas=None, titulo=None, dist=None, cores=None, legenda=None):
        if titulo is not None:
            self.titulo = titulo
        self.pontos = list(pontos)
        self.valores = list(valores)
        self.rampa = rampa or RAMPA_SEQ
        self.corredor = corredor
        self.faixa = faixa
        self.marcas = list(marcas or [])
        self.dist = list(dist or [])
        self.cores = list(cores) if cores else None
        self.legenda = list(legenda) if legenda else None
        self._redesenhar()

    # ---- controles ----------------------------------------------------------
    def ligar(self, sinc: Optional[Sincronia]) -> None:
        """Segue o cursor dos gráficos desta sincronia."""
        if self.sinc is not None:
            self.sinc.sair(self)
        self.sinc = sinc
        if sinc is not None:
            sinc.inscrever(self)

    def seguir(self, sim: bool = True) -> None:
        """Seguir o carro (True) ou a pista inteira (False)."""
        self.modo = "seguir" if sim else "inteira"
        self._redesenhar()

    def escala_atual(self) -> float:
        if self.escala:
            return self.escala
        W = self.winfo_width() or 400
        H = self.winfo_height() or self._alt
        return self._limitar(min(W, H) / self.VISTA_M)

    def _limitar(self, k: float) -> float:
        return max(self.ESCALA_MIN, min(self.ESCALA_MAX, k))

    def _mudar_modo(self, modo: str) -> None:
        if modo != self.modo:
            self.modo = modo
            if self.ao_mudar_modo:
                self.ao_mudar_modo(modo)

    def ampliar_mapa(self, fator: float) -> None:
        """Mais perto (fator > 1) ou mais longe, em torno do meio da tela;
        da pista inteira, passa a seguir o carro."""
        W = self.winfo_width() or 400
        H = self.winfo_height() or self._alt
        meio = self._mundo(self.canvasx(W / 2.0), self.canvasy(H / 2.0))
        self.escala = self._limitar(self.escala_atual() * fator)
        if self.modo == "inteira":
            self._mudar_modo("seguir")
        elif self.modo == "livre":
            self._vista = meio
        self._redesenhar()

    # ---- membro da sincronia ------------------------------------------------
    def faixa_dados(self):
        return None                        # o mapa não manda no eixo X

    def _ao_zoom(self) -> None:
        pass

    def _ao_cursor(self, x: Optional[float]) -> None:
        if x is None or len(self.dist) < 2 or len(self.pontos) < 2:
            self.itemconfigure("carro", state="hidden")
            return
        pos, ang = self._no_ponto(x)
        self._centro = pos
        if self.modo == "seguir":
            self._centrar(pos)
        self._por_carro(pos, ang)

    # ---- desenho --------------------------------------------------------------
    def _redesenhar(self):
        self.delete("all")
        W = self.winfo_width() or 400
        H = self.winfo_height() or self._alt
        self.configure(scrollregion=(0, 0, W, H))
        self.xview_moveto(0)
        self.yview_moveto(0)
        self._origem = (0.0, 0.0)
        self._tela = []
        if W < 60 or H < 60 or len(self.pontos) < 3:
            return
        if self.modo == "inteira":
            self._desenhar_inteira(W, H)
        else:
            self._desenhar_na_escala(W, H)
        self.create_polygon(0, 0, 0, 0, 0, 0, fill=tema.ACENTO, outline="#ffffff",
                            width=1.5, tags=("carro",), state="hidden")
        cursor = self.sinc.cursor if self.sinc else None
        if cursor is not None:
            self._ao_cursor(cursor)

    def _desenhar_inteira(self, W: int, H: int) -> None:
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
        self._T = T
        self._transf = (k, x0, z0, dx, dz)

        if self.titulo:
            self.create_text(10, 13, anchor="w", text=self.titulo, fill=TINTA,
                             font=tema.ft(10))
        self._cena(T, 3)
        self._tela = [T(p) for p in self.pontos]
        self._legenda(10, H - 16, W - 20, ())

    def _desenhar_na_escala(self, W: int, H: int) -> None:
        """Modos seguir e livre: o mundo em px por metro, a vista rolando."""
        k = self.escala_atual()
        T = lambda p: (p[0] * k, p[1] * k)
        self._T = T
        self._transf = (k, 0.0, 0.0, 0.0, 0.0)
        self._cena(T, 3)
        self._tela = [T(p) for p in self.pontos]
        b = self.bbox("all")
        if b:
            # folga de uma tela em volta: o carro na borda da pista ainda
            # fica no centro
            self.configure(scrollregion=(b[0] - W, b[1] - H, b[2] + W, b[3] + H))
        fixo = ("fixo",)
        if self.titulo:
            self.create_text(10, 13, anchor="w", text=self.titulo, fill=TINTA,
                             font=tema.ft(10), tags=fixo)
        # barra de escala: a distância redonda que dá 60 a 130 px
        metros = next((m_ for m_ in (5, 10, 20, 50, 100, 200, 500) if m_ * k >= 60), 500)
        bx, by = W - 14, H - 34
        self.create_line(bx - metros * k, by, bx, by, fill=TINTA2, width=2, tags=fixo)
        for xx in (bx - metros * k, bx):
            self.create_line(xx, by - 4, xx, by + 4, fill=TINTA2, width=2, tags=fixo)
        self.create_text(bx, by - 7, anchor="se", text="%d m" % metros, fill=TINTA2,
                         font=tema.fn(8), tags=fixo)
        self._legenda(10, H - 16, W - 20, fixo)
        # os fixos foram desenhados em coordenadas de tela; trocar a região
        # de rolagem pode ter mexido na origem da vista
        ox, oy = self.canvasx(0), self.canvasy(0)
        self.move("fixo", ox, oy)
        self._origem = (ox, oy)
        if self.modo == "livre" and self._vista:
            self._centrar(self._vista)
        else:
            self._centrar(self._centro or self.pontos[0])

    def _cores_segmentos(self) -> List[str]:
        n = len(self.pontos) - 1
        if self.cores:
            return [self.cores[min(i, len(self.cores) - 1)] for i in range(n)]
        v0, v1 = self.faixa or (min(self.valores), max(self.valores))
        if v1 <= v0:
            v1 = v0 + 1
        # 64 tons bastam ao olho e juntam trechos vizinhos numa linha só
        return [interp_cor(self.rampa,
                           round(63 * (self.valores[i] - v0) / (v1 - v0)) / 63.0)
                for i in range(min(n, len(self.valores)))]

    def _cena(self, T, largura: float) -> None:
        """Asfalto, bordas, a linha do carro, marcas e a largada."""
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
            # traço claro; a estimada fica só como contorno do asfalto. Com a
            # linha nas cores dos pedais, o claro é o "sem pedal": a borda
            # vai num cinza mais escuro para não se confundir com o carro.
            cor_borda = MUDO if self.cores else TINTA2
            fontes = self.corredor.get("fontes") or {}
            for chave, pts in (("borda_esq", esq), ("borda_dir", dire)):
                f = fontes.get(chave) or ""
                trecho: List[float] = []
                for i, p in enumerate(pts):
                    if i < len(f) and f[i] in "MLCIB":
                        trecho += [p[0], p[1]]
                        continue
                    if len(trecho) >= 4:
                        linha_em_pedacos(self, trecho, fill=cor_borda, width=1.5)
                    trecho = []
                if len(trecho) >= 4:
                    linha_em_pedacos(self, trecho, fill=cor_borda, width=1.5)

        # a linha do carro em trechos da mesma cor (uma volta tem ~5000
        # pontos; um item por segmento seriam 5000 itens), cada trecho em
        # pedaços (ver `linha_em_pedacos`)
        cores = self._cores_segmentos()
        trecho = []
        atual = None
        for i in range(len(cores)):
            if cores[i] != atual:
                if len(trecho) >= 4:
                    linha_em_pedacos(self, trecho, fill=atual, width=largura,
                                     capstyle="round", joinstyle="round")
                a = T(self.pontos[i])
                trecho = [a[0], a[1]]
                atual = cores[i]
            b = T(self.pontos[i + 1])
            trecho += [b[0], b[1]]
        if len(trecho) >= 4:
            linha_em_pedacos(self, trecho, fill=atual, width=largura,
                             capstyle="round", joinstyle="round")
        for q in self.marcas:
            a = T(q)
            self.create_oval(a[0] - 4, a[1] - 4, a[0] + 4, a[1] + 4,
                             outline=CRITICO, width=2)
        ini = T(self.pontos[0])
        self.create_oval(ini[0] - 4, ini[1] - 4, ini[0] + 4, ini[1] + 4,
                         fill=SUP, outline=TINTA, width=2)

    TEXTO_MARCAS = "pneus fora"     # 2+ pneus fora do asfalto e da zebra

    def _marca_na_legenda(self, x: float, y: float, tags) -> float:
        """O círculo vermelho e o que ele quer dizer; devolve onde terminou."""
        self.create_oval(x, y - 4, x + 8, y + 4, outline=CRITICO, width=2, tags=tags)
        item = self.create_text(x + 12, y, anchor="w", text=self.TEXTO_MARCAS,
                                fill=MUDO, font=tema.f(8), tags=tags)
        b = self.bbox(item)
        return b[2] if b else x + 70

    def _legenda(self, lx: float, ly: float, lw: float, tags) -> None:
        if self.cores and self.legenda:
            x = lx
            for cor, texto in self.legenda:
                self.create_rectangle(x, ly - 5, x + 10, ly + 1, fill=cor,
                                      outline="", tags=tags)
                item = self.create_text(x + 14, ly - 2, anchor="w", text=texto,
                                        fill=MUDO, font=tema.f(8), tags=tags)
                b = self.bbox(item)
                x = (b[2] if b else x + 60) + 14
            if self.marcas:
                self._marca_na_legenda(x, ly - 2, tags)
            return
        if self.cores:
            return
        v0, v1 = self.faixa or (min(self.valores), max(self.valores))
        if v1 <= v0:
            v1 = v0 + 1
        passos = 30
        self.create_text(lx, ly - 12, anchor="w",
                         text="%s%s" % (num(v0, self.casas), self.unidade),
                         fill=MUDO, font=tema.fn(8), tags=tags)
        self.create_text(lx + lw, ly - 12, anchor="e",
                         text="%s%s" % (num(v1, self.casas), self.unidade),
                         fill=MUDO, font=tema.fn(8), tags=tags)
        if self.marcas:
            self._marca_na_legenda(lx + lw / 2.0 - 40, ly - 12, tags)
        for i in range(passos):
            cx = lx + lw * i / passos
            self.create_rectangle(cx, ly - 5, cx + lw / passos + 1, ly + 1,
                                  fill=interp_cor(self.rampa, i / (passos - 1.0)),
                                  outline="", tags=tags)

    # ---- carro e vista ------------------------------------------------------------
    def _no_ponto(self, x: float) -> Tuple[Tuple[float, float], float]:
        """Posição (m) e rumo (rad) do carro na distância `x` da volta."""
        n = min(len(self.dist), len(self.pontos))
        i = bisect.bisect_left(self.dist, x, 0, n)
        i = max(1, min(n - 1, i))
        d0, d1 = self.dist[i - 1], self.dist[i]
        f = 0.0 if d1 <= d0 else max(0.0, min(1.0, (x - d0) / (d1 - d0)))
        a, b = self.pontos[i - 1], self.pontos[i]
        pos = (a[0] + (b[0] - a[0]) * f, a[1] + (b[1] - a[1]) * f)
        # rumo de alguns pontos antes a alguns depois: amostra a amostra o
        # carro anda menos de 1 m e o ângulo tremeria
        p0 = self.pontos[max(0, i - 4)]
        p1 = self.pontos[min(n - 1, i + 3)]
        ang = math.atan2(p1[1] - p0[1], p1[0] - p0[0])
        return pos, ang

    def _por_carro(self, pos: Tuple[float, float], ang: float) -> None:
        cx, cy = self._T(pos)
        c, s = math.cos(ang), math.sin(ang)
        r = 10.0
        pts = [cx + r * c, cy + r * s,
               cx - 0.7 * r * c - 0.6 * r * s, cy - 0.7 * r * s + 0.6 * r * c,
               cx - 0.35 * r * c, cy - 0.35 * r * s,
               cx - 0.7 * r * c + 0.6 * r * s, cy - 0.7 * r * s - 0.6 * r * c]
        self.coords("carro", *pts)
        self.itemconfigure("carro", state="normal")
        self.tag_raise("carro")

    def _centrar(self, pos: Tuple[float, float],
                 tela: Optional[Tuple[float, float]] = None) -> None:
        """Leva a vista para `pos` (m) ficar no ponto `tela` da janela (o
        meio, se não for dito), e os itens fixos junto."""
        W = self.winfo_width() or 400
        H = self.winfo_height() or self._alt
        tx, ty = tela if tela else (W / 2.0, H / 2.0)
        cx, cy = self._T(pos)
        sr = [float(v) for v in str(self.cget("scrollregion")).split()]
        if len(sr) != 4 or sr[2] <= sr[0] or sr[3] <= sr[1]:
            return
        self.xview_moveto((cx - tx - sr[0]) / (sr[2] - sr[0]))
        self.yview_moveto((cy - ty - sr[1]) / (sr[3] - sr[1]))
        self._mover_fixos()
        self._vista = self._mundo(self.canvasx(W / 2.0), self.canvasy(H / 2.0))

    def _mover_fixos(self) -> None:
        """Escala, legenda e título ficam parados na tela quando a vista anda."""
        ox, oy = self.canvasx(0), self.canvasy(0)
        self.move("fixo", ox - self._origem[0], oy - self._origem[1])
        self._origem = (ox, oy)
        self.tag_raise("fixo")

    def _mundo(self, cx: float, cy: float) -> Tuple[float, float]:
        """O ponto da pista (m) num ponto do canvas — o inverso de `_T`."""
        k, x0, z0, dx, dz = self._transf
        return (cx - dx) / k + x0, (cy - dz) / k + z0

    # ---- mouse --------------------------------------------------------------
    def _hover(self, ev):
        """Na pista inteira e na vista livre, o ponto do traçado mais perto
        do mouse vira o cursor dos gráficos ligados. Seguindo o carro, não:
        o mapa andaria junto com o mouse."""
        if (self.modo == "seguir" or self.sinc is None or not self._tela
                or len(self.dist) < 2):
            return
        mx, my = self.canvasx(ev.x), self.canvasy(ev.y)
        n = min(len(self._tela), len(self.dist))
        # de 4 em 4 e depois os vizinhos: uma volta tem ~5000 pontos
        melhor, d2 = -1, 30.0 ** 2
        for i in range(0, n, 4):
            px, py = self._tela[i]
            d = (px - mx) ** 2 + (py - my) ** 2
            if d < d2:
                melhor, d2 = i, d
        if melhor < 0:
            return
        for i in range(max(0, melhor - 4), min(n, melhor + 5)):
            px, py = self._tela[i]
            d = (px - mx) ** 2 + (py - my) ** 2
            if d <= d2:
                melhor, d2 = i, d
        self._do_mapa = True
        self.sinc.mover_cursor(self.dist[melhor])

    def _saiu(self, _ev=None):
        if self._do_mapa and self.sinc is not None:
            self._do_mapa = False
            self.sinc.mover_cursor(None)

    def _roda(self, ev):
        """Zoom no ponto da pista sob o mouse (ele fica parado na tela). Da
        pista inteira, a vista fica solta ali; seguindo o carro, continua
        seguindo — o próximo movimento do cursor volta a centrar no carro."""
        if len(self.pontos) < 3:
            return "break"
        alvo = self._mundo(self.canvasx(ev.x), self.canvasy(ev.y))
        base = self._transf[0] if self.modo == "inteira" else self.escala_atual()
        self.escala = self._limitar(base * 1.25 ** (ev.delta / 120.0))
        if self.modo == "inteira":
            self._mudar_modo("livre")
        self._redesenhar()
        self._centrar(alvo, (ev.x, ev.y))
        return "break"

    def _agarrou(self, ev):
        """Botão do meio: começa a arrastar a pista. Solta o mapa do carro."""
        if len(self.pontos) < 3:
            return
        if self.modo == "inteira":
            # a mesma escala e o mesmo lugar, agora numa vista que rola
            W = self.winfo_width() or 400
            H = self.winfo_height() or self._alt
            self._vista = self._mundo(W / 2.0, H / 2.0)
            self.escala = self._limitar(self._transf[0])
            self._mudar_modo("livre")
            self._redesenhar()
        else:
            self._mudar_modo("livre")
        self.configure(cursor="fleur")
        self.scan_mark(ev.x, ev.y)

    def _arrastou(self, ev):
        if self.modo != "livre":
            return
        self.scan_dragto(ev.x, ev.y, gain=1)
        self._mover_fixos()

    def _soltou(self, _ev=None):
        self.configure(cursor="")
        if self.modo == "livre":
            W = self.winfo_width() or 400
            H = self.winfo_height() or self._alt
            self._vista = self._mundo(self.canvasx(W / 2.0), self.canvasy(H / 2.0))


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
        self._larg_min = 1
        self._alt_caixa = 0
        self.bind("<Configure>", lambda _e: self._desenhar())

    def _fontes(self):
        return tema.f(8, "bold"), tema.fd(19)

    def definir(self, itens: List[Tuple[str, str, str]]):
        self._itens = list(itens)
        f_rot, f_val = (tema.fonte(self, f) for f in self._fontes())
        larg = max([f_rot.measure(r.upper()) for _c, r, _v in self._itens]
                   + [f_val.measure(v) for _c, _r, v in self._itens] + [40])
        # a caixa mais estreita em que o maior texto ainda cabe
        self._larg_min = larg + 2 * (self.PAD_X + self.FOLGA) + 2 + 2 * self.ESPACO
        self._alt_caixa = (2 + 2 * self.PAD_Y + 4 * self.FOLGA
                           + f_rot.metrics("linespace") + f_val.metrics("linespace"))
        colunas = min(len(self._itens), self.POR_LINHA) or 1
        self.configure(width=colunas * self._larg_min, height=self._altura(colunas))
        self._desenhar()

    def _colunas(self, W: int) -> int:
        """Até 6 por linha — menos quando não cabem (a aba Voltas, com o
        mapa ao lado, tem ~820 px: 6 caixas de 135 px encavalavam)."""
        return max(1, min(self.POR_LINHA, len(self._itens), int(W // self._larg_min)))

    def _altura(self, colunas: int) -> int:
        linhas = (len(self._itens) + colunas - 1) // colunas
        return linhas * (self._alt_caixa + 2 * self.ESPACO)

    def _desenhar(self):
        self.delete("all")
        self._valores.clear()
        n = len(self._itens)
        if not n:
            return
        f_rot, f_val = self._fontes()
        ls_rot = tema.fonte(self, f_rot).metrics("linespace")
        W = self.winfo_width()
        if W <= 1:
            W = int(self.cget("width"))
        colunas = self._colunas(W)
        alt = self._altura(colunas)
        if int(self.cget("height")) != alt:
            self.configure(height=alt)       # mais linhas quando estreita
        e = self.ESPACO
        larg = (W - colunas * 2 * e) / float(colunas)
        for i, (chave, rotulo, valor) in enumerate(self._itens):
            x = e + (i % colunas) * (larg + 2 * e)
            y = e + (i // colunas) * (self._alt_caixa + 2 * e)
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
        # Ponto que cai em cima de outro já desenhado (a 2 px) não aparece
        # e custa um item do canvas: eram 1200 círculos por volta, ~0,1 s a
        # cada volta escolhida na aba Voltas (0.15.0).
        ocupados = set()
        for gx, gy, vel in self.pontos:
            px, py = ex(gx), ey(gy)
            chave = (int(px // 2), int(py // 2))
            if chave in ocupados:
                continue
            ocupados.add(chave)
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

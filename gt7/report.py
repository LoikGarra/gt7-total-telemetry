"""Gera o relatório HTML da sessão (arquivo único, abre em qualquer navegador)."""

from __future__ import annotations

import html
import json
import os
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import analysis as an
from . import log
from . import mapa
from .session import Session

_reg = log.obter("relatorio")

# --- paleta (dark, validada contra a superfície #1b2029) -------------------
SUP = "#1b2029"          # superfície dos cartões/gráficos
PLANO = "#12151a"        # fundo da página
TINTA = "#f2f4f8"
TINTA2 = "#aeb4c0"
MUDO = "#7d8593"
GRADE = "#262d38"
EIXO = "#39424f"

# categórica (slots 1-4 do tema escuro)
SERIE = ["#3987e5", "#d95926", "#199e70", "#c98500"]
CORES_RODA = {"fl": SERIE[0], "fr": SERIE[1], "rl": SERIE[2], "rr": SERIE[3]}

# sequencial (uma matiz, escuro -> claro no fundo escuro)
RAMPA_SEQ = ["#184f95", "#1c5cab", "#256abf", "#2a78d6", "#3987e5",
             "#5598e7", "#6da7ec", "#86b6ef", "#9ec5f4", "#b7d3f6", "#cde2fb"]
# divergente frio <-> quente com cinza neutro no meio
RAMPA_DIV = ["#2a78d6", "#5598e7", "#86b6ef", "#b7d3f6",
             "#383835",
             "#f0b9a0", "#ec835a", "#e34948", "#d03b3b"]

BOM, ATENCAO, CRITICO = "#0ca30c", "#fab219", "#d03b3b"


# ---------------------------------------------------------------------------
# formatação
# ---------------------------------------------------------------------------
def n(v: Any, casas: int = 1) -> str:
    """Número no formato brasileiro."""
    if v is None:
        return "—"
    try:
        s = ("%%.%df" % casas) % float(v)
    except (TypeError, ValueError):
        return html.escape(str(v))
    return s.replace(".", ",")


def esc(s: Any) -> str:
    return html.escape(str(s if s is not None else ""))


def _interp(rampa: Sequence[str], t: float) -> str:
    """Cor da rampa em t (0..1), interpolando em RGB."""
    t = max(0.0, min(1.0, t))
    pos = t * (len(rampa) - 1)
    i = int(pos)
    if i >= len(rampa) - 1:
        return rampa[-1]
    f = pos - i
    a, b = rampa[i].lstrip("#"), rampa[i + 1].lstrip("#")
    canal = lambda k: int(int(a[k:k + 2], 16) + (int(b[k:k + 2], 16) - int(a[k:k + 2], 16)) * f)
    return "#%02x%02x%02x" % (canal(0), canal(2), canal(4))


# ---------------------------------------------------------------------------
# gráficos SVG
# ---------------------------------------------------------------------------
def _escala(v0: float, v1: float, p0: float, p1: float):
    if v1 == v0:
        v1 = v0 + 1
    return lambda v: p0 + (v - v0) * (p1 - p0) / (v1 - v0)


def _ticks(v0: float, v1: float, alvo: int = 5) -> List[float]:
    if v1 <= v0:
        return [v0]
    bruto = (v1 - v0) / alvo
    mag = 10 ** int(round(__import__("math").log10(bruto))) if bruto > 0 else 1
    for m in (1, 2, 2.5, 5, 10):
        passo = m * mag
        if (v1 - v0) / passo <= alvo * 1.6:
            break
    ini = passo * int(v0 / passo)
    out, x = [], ini
    while x <= v1 + passo * 0.01:
        if x >= v0 - passo * 0.01:
            out.append(round(x, 6))
        x += passo
    return out or [v0, v1]


def grafico_linhas(titulo: str, subtitulo: str, x: Sequence[float],
                   series: List[Tuple[str, str, Sequence[float]]],
                   rot_x: str, rot_y: str, casas: int = 1,
                   altura: int = 300, faixa_y: Optional[Tuple[float, float]] = None,
                   linha_zero: bool = False) -> str:
    """Linhas multi-série com grade, legenda e crosshair no hover."""
    if not x or not series:
        return ""
    L, R, T, B = 62, 18, 16, 40
    W, H = 940, altura
    px0, px1 = L, W - R
    py0, py1 = T, H - B

    todos = [v for _, _, vals in series for v in vals if v is not None]
    if not todos:
        return ""
    y0, y1 = (faixa_y if faixa_y else (min(todos), max(todos)))
    if y1 == y0:
        y1 = y0 + 1
    folga = (y1 - y0) * 0.08
    y0, y1 = y0 - folga, y1 + folga

    ex = _escala(min(x), max(x), px0, px1)
    ey = _escala(y0, y1, py1, py0)

    p = ['<svg viewBox="0 0 %d %d" class="chart-svg" role="img" '
         'aria-label="%s">' % (W, H, esc(titulo))]

    for t in _ticks(y0, y1):
        yy = ey(t)
        p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" '
                 'stroke-width="1"/>' % (px0, yy, px1, yy, GRADE))
        p.append('<text x="%d" y="%.1f" text-anchor="end" class="tick">%s</text>'
                 % (px0 - 8, yy + 4, n(t, casas)))
    if linha_zero and y0 < 0 < y1:
        p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" '
                 'stroke-width="1.5"/>' % (px0, ey(0), px1, ey(0), EIXO))
    for t in _ticks(min(x), max(x)):
        xx = ex(t)
        p.append('<text x="%.1f" y="%d" text-anchor="middle" class="tick">%s</text>'
                 % (xx, H - 14, n(t, 0)))
    p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" '
             'stroke-width="1"/>' % (px0, py1, px1, py1, EIXO))

    for nome, cor, vals in series:
        pts = " ".join("%.1f,%.1f" % (ex(x[i]), ey(vals[i]))
                       for i in range(min(len(x), len(vals))))
        p.append('<polyline points="%s" fill="none" stroke="%s" stroke-width="2" '
                 'stroke-linejoin="round" stroke-linecap="round"/>' % (pts, cor))
        # rótulo direto no fim da linha
        if vals:
            p.append('<text x="%.1f" y="%.1f" class="serie-lab" fill="%s">%s</text>'
                     % (px1 + 4, ey(vals[-1]) + 4, cor, esc(nome[:2].upper())))

    p.append('<g class="cross" hidden><line y1="%d" y2="%d" stroke="%s" '
             'stroke-width="1" stroke-dasharray="3 3"/></g>' % (py0, py1, MUDO))
    p.append('<rect class="hit" x="%d" y="%d" width="%d" height="%d" '
             'fill="transparent"/>' % (px0, py0, px1 - px0, py1 - py0))
    p.append("</svg>")

    dados = {"x": list(x), "px0": px0, "px1": px1,
             "rotX": rot_x, "rotY": rot_y, "casas": casas,
             "series": [{"nome": s[0], "cor": s[1], "v": list(s[2])} for s in series]}
    legenda = "" if len(series) < 2 else "".join(
        '<span class="leg"><i style="background:%s"></i>%s</span>' % (c, esc(nm))
        for nm, c, _ in series)
    return ('<figure class="chart">'
            '<figcaption><h3>%s</h3><p>%s</p></figcaption>'
            '<div class="legenda">%s</div>%s'
            '<div class="tip" hidden></div>'
            '<script type="application/json">%s</script></figure>'
            % (esc(titulo), esc(subtitulo), legenda, "".join(p),
               json.dumps(dados, ensure_ascii=False)))


def grafico_mapa(titulo: str, subtitulo: str,
                 pontos: Sequence[Tuple[float, float]],
                 valores: Sequence[float], rampa: Sequence[str],
                 unidade: str, casas: int = 1,
                 fundo: Optional[List[Sequence[Tuple[float, float]]]] = None,
                 marcas_fora: Optional[Sequence[Tuple[float, float]]] = None,
                 largura: int = 460, altura: int = 380,
                 faixa: Optional[Tuple[float, float]] = None,
                 corredor: Optional[Dict[str, Any]] = None) -> str:
    """Mapa do circuito com a linha colorida por um canal.

    `corredor`: o mapa acumulado da pista (`mapa.corredor`), desenhado por
    baixo — asfalto, e a borda medida num traço claro.
    """
    if len(pontos) < 3:
        return ""
    xs = [p[0] for p in pontos]
    zs = [p[1] for p in pontos]
    if fundo:
        for tr in fundo:
            xs += [p[0] for p in tr]
            zs += [p[1] for p in tr]
    if corredor:
        for chave in ("borda_esq", "borda_dir"):
            xs += [p[0] for p in corredor[chave]]
            zs += [p[1] for p in corredor[chave]]
    x0, x1, z0, z1 = min(xs), max(xs), min(zs), max(zs)
    m = 26
    esc_x = (largura - 2 * m) / max(1e-6, x1 - x0)
    esc_z = (altura - 2 * m) / max(1e-6, z1 - z0)
    k = min(esc_x, esc_z)
    dx = (largura - (x1 - x0) * k) / 2
    dz = (altura - (z1 - z0) * k) / 2
    T = lambda p: ((p[0] - x0) * k + dx, (p[1] - z0) * k + dz)

    v0, v1 = (faixa if faixa else (min(valores), max(valores)))
    if v1 <= v0:
        v1 = v0 + 1

    p = ['<svg viewBox="0 0 %d %d" class="mapa-svg" role="img" aria-label="%s">'
         % (largura, altura, esc(titulo))]
    if corredor:
        contorno = ([T(q) for q in corredor["borda_esq"]]
                    + [T(q) for q in reversed(corredor["borda_dir"])])
        p.append('<polygon points="%s" fill="#222934" stroke="%s" '
                 'stroke-width="0.6"/>'
                 % (" ".join("%.1f,%.1f" % q for q in contorno), EIXO))
        fontes = corredor.get("fontes") or {}
        for chave in ("borda_esq", "borda_dir"):
            f = fontes.get(chave) or ""
            trecho: List[Tuple[float, float]] = []
            for i, q in enumerate(corredor[chave]):
                if i < len(f) and f[i] in "MLCIB":
                    trecho.append(T(q))
                    continue
                if len(trecho) >= 2:
                    p.append('<polyline points="%s" fill="none" stroke="%s" '
                             'stroke-width="1"/>'
                             % (" ".join("%.1f,%.1f" % t for t in trecho), TINTA2))
                trecho = []
            if len(trecho) >= 2:
                p.append('<polyline points="%s" fill="none" stroke="%s" '
                         'stroke-width="1"/>'
                         % (" ".join("%.1f,%.1f" % t for t in trecho), TINTA2))
    if fundo:
        for tr in fundo:
            d = " ".join("%.1f,%.1f" % T(q) for q in tr)
            p.append('<polyline points="%s" fill="none" stroke="#2a3240" '
                     'stroke-width="13" stroke-linejoin="round" '
                     'stroke-linecap="round"/>' % d)
    for i in range(len(pontos) - 1):
        a, b = T(pontos[i]), T(pontos[i + 1])
        cor = _interp(rampa, (valores[i] - v0) / (v1 - v0))
        p.append('<line x1="%.1f" y1="%.1f" x2="%.1f" y2="%.1f" stroke="%s" '
                 'stroke-width="4.5" stroke-linecap="round"/>'
                 % (a[0], a[1], b[0], b[1], cor))
    if marcas_fora:
        for q in marcas_fora:
            a = T(q)
            p.append('<circle cx="%.1f" cy="%.1f" r="4" fill="none" stroke="%s" '
                     'stroke-width="2"/>' % (a[0], a[1], CRITICO))
    ini = T(pontos[0])
    p.append('<circle cx="%.1f" cy="%.1f" r="5" fill="%s" stroke="%s" '
             'stroke-width="2"/>' % (ini[0], ini[1], SUP, TINTA))
    p.append('<text x="%.1f" y="%.1f" class="tick">largada</text>'
             % (ini[0] + 9, ini[1] + 4))
    p.append("</svg>")

    passos = 24
    barra = "".join(
        '<i style="background:%s"></i>' % _interp(rampa, i / (passos - 1.0))
        for i in range(passos))
    return ('<figure class="chart mapa">'
            '<figcaption><h3>%s</h3><p>%s</p></figcaption>%s'
            '<div class="rampa"><span>%s%s</span><div class="barra">%s</div>'
            '<span>%s%s</span></div></figure>'
            % (esc(titulo), esc(subtitulo), "".join(p),
               n(v0, casas), esc(unidade), barra, n(v1, casas), esc(unidade)))


def grafico_barras(titulo: str, subtitulo: str, rotulos: Sequence[str],
                   valores: Sequence[float], cores: Sequence[str],
                   unidade: str, casas: int = 3, altura: int = 240) -> str:
    if not valores:
        return ""
    L, R, T, B = 62, 18, 16, 44
    W, H = 940, altura
    px0, px1, py0, py1 = L, W - R, T, H - B
    v1 = max(valores)
    v0 = min(min(valores), 0) if min(valores) < 0 else 0
    folga = (v1 - v0) * 0.12 or 1
    ey = _escala(v0, v1 + folga, py1, py0)
    larg = (px1 - px0) / max(1, len(valores))
    bw = max(6, larg - 6)                     # 2px+ de respiro entre barras

    p = ['<svg viewBox="0 0 %d %d" class="chart-svg" role="img" aria-label="%s">'
         % (W, H, esc(titulo))]
    for t in _ticks(v0, v1 + folga):
        yy = ey(t)
        p.append('<line x1="%d" y1="%.1f" x2="%d" y2="%.1f" stroke="%s" '
                 'stroke-width="1"/>' % (px0, yy, px1, yy, GRADE))
        p.append('<text x="%d" y="%.1f" text-anchor="end" class="tick">%s</text>'
                 % (px0 - 8, yy + 4, n(t, casas)))
    for i, v in enumerate(valores):
        x = px0 + i * larg + (larg - bw) / 2
        y = ey(v)
        h = max(2, ey(v0) - y)
        p.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="4" '
                 'fill="%s"><title>%s: %s%s</title></rect>'
                 % (x, y, bw, h, cores[i % len(cores)], esc(rotulos[i]),
                    n(v, casas), esc(unidade)))
        p.append('<text x="%.1f" y="%d" text-anchor="middle" class="tick">%s</text>'
                 % (x + bw / 2, H - 16, esc(rotulos[i])))
    p.append("</svg>")
    return ('<figure class="chart"><figcaption><h3>%s</h3><p>%s</p></figcaption>'
            '%s</figure>' % (esc(titulo), esc(subtitulo), "".join(p)))


# ---------------------------------------------------------------------------
# CSS + JS
# ---------------------------------------------------------------------------
CSS = """
*{box-sizing:border-box}
body{margin:0;background:%(plano)s;color:%(tinta)s;
 font:14px/1.55 "Segoe UI",system-ui,-apple-system,sans-serif}
.wrap{max-width:1040px;margin:0 auto;padding:28px 20px 80px}
h1{font-size:26px;margin:0 0 4px;letter-spacing:-.01em}
h2{font-size:17px;margin:38px 0 12px;padding-bottom:8px;
 border-bottom:1px solid %(grade)s;letter-spacing:-.01em}
h3{font-size:14px;margin:0;font-weight:600}
p.sub{color:%(mudo)s;margin:0 0 18px}
figcaption p{color:%(mudo)s;margin:2px 0 10px;font-size:12px}
.meta{display:flex;flex-wrap:wrap;gap:8px;margin:14px 0 6px}
.meta span{background:%(sup)s;border:1px solid %(grade)s;border-radius:999px;
 padding:4px 12px;font-size:12px;color:%(tinta2)s}
.meta b{color:%(tinta)s;font-weight:600}
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:10px}
.tile{background:%(sup)s;border:1px solid %(grade)s;border-radius:10px;padding:14px 16px}
.tile .k{color:%(mudo)s;font-size:11px;text-transform:uppercase;letter-spacing:.06em}
.tile .v{font:600 24px/1.2 ui-monospace,Consolas,monospace;margin-top:6px}
.tile .u{font-size:12px;color:%(mudo)s;font-weight:400}
.chart{background:%(sup)s;border:1px solid %(grade)s;border-radius:10px;
 padding:16px;margin:0 0 14px;position:relative}
.chart-svg,.mapa-svg{width:100%%;height:auto;display:block;overflow:visible}
.tick{fill:%(mudo)s;font:11px ui-monospace,Consolas,monospace}
.serie-lab{font:600 10px ui-monospace,Consolas,monospace}
.legenda{display:flex;flex-wrap:wrap;gap:14px;margin:0 0 8px}
.leg{display:inline-flex;align-items:center;gap:6px;font-size:12px;color:%(tinta2)s}
.leg i{width:10px;height:10px;border-radius:3px;display:inline-block}
.grid2{display:grid;grid-template-columns:repeat(auto-fit,minmax(300px,1fr));gap:14px}
.mapa .rampa{display:flex;align-items:center;gap:8px;margin-top:10px;
 font:11px ui-monospace,Consolas,monospace;color:%(mudo)s}
.barra{flex:1;display:flex;height:8px;border-radius:4px;overflow:hidden}
.barra i{flex:1}
.tip{position:absolute;pointer-events:none;background:#0d1117;color:%(tinta)s;
 border:1px solid %(eixo)s;border-radius:8px;padding:8px 10px;font:12px/1.5
 ui-monospace,Consolas,monospace;z-index:9;box-shadow:0 6px 20px #0008}
.tip b{color:%(tinta)s}.tip .l{color:%(mudo)s}
.tabela-wrap{overflow-x:auto;background:%(sup)s;border:1px solid %(grade)s;
 border-radius:10px}
table{border-collapse:collapse;width:100%%;font-size:13px}
th,td{padding:9px 12px;text-align:right;white-space:nowrap;
 border-bottom:1px solid %(grade)s}
th{color:%(mudo)s;font-weight:600;font-size:11px;text-transform:uppercase;
 letter-spacing:.05em;text-align:right;position:sticky;top:0;background:%(sup)s}
th:first-child,td:first-child{text-align:left}
td{font-family:ui-monospace,Consolas,monospace}
tr:last-child td{border-bottom:none}
tr.fora td{color:%(mudo)s}
tr.melhor td{background:#16324a}
.tag{display:inline-block;border-radius:5px;padding:1px 7px;font-size:11px;
 font-family:"Segoe UI",sans-serif}
.tag.on{background:#12331f;color:%(bom)s}
.tag.off{background:#332222;color:%(critico)s}
.nota{color:%(mudo)s;font-size:12px;margin:10px 0 0}
""" % {"plano": PLANO, "sup": SUP, "tinta": TINTA, "tinta2": TINTA2,
       "mudo": MUDO, "grade": GRADE, "eixo": EIXO, "bom": BOM, "critico": CRITICO}

JS = """
document.querySelectorAll('figure.chart').forEach(function(fig){
  var tag=fig.querySelector('script[type="application/json"]');
  if(!tag) return;
  var d=JSON.parse(tag.textContent);
  var svg=fig.querySelector('svg'), hit=fig.querySelector('.hit');
  var cross=fig.querySelector('.cross'), tip=fig.querySelector('.tip');
  if(!hit||!d.x||!d.x.length) return;
  var line=cross.querySelector('line');
  function fmt(v,c){ return (v==null||isNaN(v))?'—':v.toFixed(c).replace('.',','); }
  hit.addEventListener('mousemove', function(ev){
    var r=svg.getBoundingClientRect();
    var vb=svg.viewBox.baseVal;
    var sx=(ev.clientX-r.left)*vb.width/r.width;
    var f=(sx-d.px0)/(d.px1-d.px0);
    var i=Math.max(0,Math.min(d.x.length-1,Math.round(f*(d.x.length-1))));
    line.setAttribute('x1',sx); line.setAttribute('x2',sx);
    cross.removeAttribute('hidden');
    var h='<b>'+fmt(d.x[i],0)+' '+d.rotX+'</b>';
    d.series.forEach(function(s){
      h+='<br><span style="color:'+s.cor+'">\\u25a0</span> <span class="l">'+
         s.nome+'</span> '+fmt(s.v[i],d.casas)+' '+d.rotY;
    });
    tip.innerHTML=h; tip.removeAttribute('hidden');
    var fr=fig.getBoundingClientRect();
    var tw=tip.offsetWidth;
    var left=ev.clientX-fr.left+14;
    if(left+tw>fr.width-8) left=ev.clientX-fr.left-tw-14;
    tip.style.left=left+'px';
    tip.style.top=Math.max(8,ev.clientY-fr.top-10)+'px';
  });
  hit.addEventListener('mouseleave', function(){
    cross.setAttribute('hidden',''); tip.setAttribute('hidden','');
  });
});
"""


# ---------------------------------------------------------------------------
# montagem do relatório
# ---------------------------------------------------------------------------
def _tile(rotulo: str, valor: str, unidade: str = "") -> str:
    return ('<div class="tile"><div class="k">%s</div>'
            '<div class="v">%s<span class="u"> %s</span></div></div>'
            % (esc(rotulo), esc(valor), esc(unidade)))


def _tabela_voltas(sessao: Session, resumo: Dict[str, Any]) -> str:
    # a volta em si: pelo número, com o contador reiniciado, duas voltas
    # saíam marcadas como a melhor (0.15.0)
    melhor = sessao.melhor_volta
    ordens = an.ordens_se_repetem(sessao.voltas)
    cab = ("Volta", "Tempo", "Delta", "Vel. máx", "Vel. média", "Acel. cheio",
           "Freio", "Fora", "T DE", "T DD", "T TE", "T TD", "No relatório")
    linhas = []
    for v in sessao.voltas:
        st = an.estatisticas_volta(v)
        if not st:
            continue
        cls = []
        if not v.incluida or v.parcial:
            cls.append("fora")
        if v is melhor and v.incluida:
            cls.append("melhor")
        delta = ""
        if v.incluida and not v.parcial and resumo.get("melhor_ms") and st["tempo_ms"] > 0:
            d = st["tempo_ms"] - resumo["melhor_ms"]
            delta = "—" if d == 0 else ("+" + n(d / 1000.0, 3))
        rot = an.nome_volta(v, ordens, maiuscula=True) + (" (parcial)" if v.parcial else "")
        estado = ('<span class="tag on">sim</span>' if v.incluida and not v.parcial
                  else '<span class="tag off">não</span>')
        linhas.append(
            "<tr class='%s'><td>%s</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td>%s%%</td><td>%s%%</td><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
            "<td>%s</td><td>%s</td></tr>"
            % (" ".join(cls), esc(rot), esc(st["tempo_str"]), esc(delta),
               n(st["vel_max"]), n(st["vel_media"]), n(st["acel_cheio_pct"], 0),
               n(st["freio_pct"], 0), st["amostras_fora"] or "—",
               n(st["temp_fl_med"]), n(st["temp_fr_med"]),
               n(st["temp_rl_med"]), n(st["temp_rr_med"]), estado))
    return ('<div class="tabela-wrap"><table><thead><tr>%s</tr></thead>'
            '<tbody>%s</tbody></table></div>'
            % ("".join("<th>%s</th>" % esc(c) for c in cab), "".join(linhas)))


def gerar(sessao: Session, caminho: Optional[str] = None) -> str:
    """Escreve o relatório HTML da sessão e devolve o caminho do arquivo."""
    resumo = an.resumo_sessao(sessao)
    if not resumo.get("voltas"):
        raise ValueError("A sessão não tem nenhuma volta marcada para o relatório.")

    melhor = sessao.melhor_volta or sessao.voltas_incluidas[0]
    termica = an.termica_por_ponto(sessao)
    canais = ["speed_kmh", "throttle", "brake", "pos_x", "pos_z", "rpm",
              "gear", "sway", "off_track"] + ["tyre_temp_" + r for r in an.RODAS]
    ref = an.reamostrar(melhor, canais, n=300)
    dist = ref["dist_m"]

    h: List[str] = []
    a = h.append

    # ---------- cabeçalho ----------
    assin = an.assinatura_pista(sessao)
    a('<div class="wrap"><h1>Relatório de sessão — %s</h1>'
      % esc(sessao.pista or "pista não informada"))
    a('<p class="sub">%s · %s</p>'
      % (esc(sessao.criada_em.strftime("%d/%m/%Y %H:%M")),
         esc(sessao.car_name or "carro não identificado")))
    a('<div class="meta">')
    a('<span>Carro <b>%s</b></span>' % esc(sessao.car_name or "—"))
    _pneus = ", ".join(sorted({v.pneu for v in sessao.voltas if v.pneu}))
    a('<span>Pneu <b>%s</b></span>' % esc(_pneus or "não informado"))
    a('<span>Pista <b>%s</b></span>' % esc(sessao.pista or "não informada"))
    a('<span>Comprimento <b>%s m</b></span>' % n(assin["comprimento_m"], 0))
    a('<span>Pacote <b>%s</b></span>' % esc(sessao.packet_type or "—"))
    a('<span>Voltas no relatório <b>%d de %d</b></span>'
      % (resumo["voltas"], resumo["voltas_totais"]))
    a("</div>")
    if sessao.notas:
        a('<p class="nota">%s</p>' % esc(sessao.notas))

    # ---------- números principais ----------
    a("<h2>Resumo</h2><div class='tiles'>")
    a(_tile("Melhor volta", an.ms_para_str(resumo["melhor_ms"])))
    a(_tile("Volta teórica", an.ms_para_str(resumo["teorica_ms"])))
    a(_tile("Média das voltas", an.ms_para_str(resumo["media_ms"])))
    a(_tile("Consistência", n(resumo["consistencia_ms"] / 1000.0, 3), "s"))
    a(_tile("Velocidade máxima", n(resumo["vel_max"]), "km/h"))
    a(_tile("Distância", n(resumo["distancia_total_m"] / 1000.0, 2), "km"))
    a(_tile("Aceleração lateral", n(resumo["acel_lat_max"] / 9.81, 2), "G"))
    a(_tile("Fora dos limites", str(resumo["amostras_fora"]), "amostras"))
    a("</div>")

    # ---------- voltas ----------
    a("<h2>Volta a volta</h2>")
    a(_tabela_voltas(sessao, resumo))
    tempos = [(v, an.estatisticas_volta(v)) for v in sessao.voltas_incluidas]
    tempos = [(v, s) for v, s in tempos if s and s["tempo_ms"] > 0]
    if len(tempos) > 1:
        ordens = an.ordens_se_repetem(sessao.voltas)
        cores = [BOM if v is sessao.melhor_volta else SERIE[0]
                 for v, _ in tempos]
        a(grafico_barras(
            "Diferença para a melhor volta",
            "Só as voltas marcadas para o relatório. Verde = melhor volta "
            "(referência em zero); barras maiores = voltas mais lentas.",
            [an.nome_volta(v, ordens, curto=True) for v, _ in tempos],
            [(s["tempo_ms"] - resumo["melhor_ms"]) / 1000.0 for _, s in tempos],
            cores, " s", casas=3))

    # ---------- mapa ----------
    a("<h2>Traçado</h2>")
    fundo = [an.tracado(v, passo=3) for v in sessao.voltas_incluidas]
    pontos = list(zip(ref["pos_x"], ref["pos_z"]))
    fora = [(ref["pos_x"][i], ref["pos_z"][i]) for i in range(len(dist))
            if ref["off_track"][i] > 0.5]
    corr = None
    pista = (sessao.pista or sessao.pista_auto or "").strip()
    if pista:
        try:
            corr = mapa.corredor(pista, conferir=sessao)
        except Exception:
            _reg.exception("falha ao ler o mapa acumulado de %s", pista)
    texto_mapa = " Por baixo: " + mapa.resumo_texto(corr) if corr else ""
    a('<div class="grid2">')
    a(grafico_mapa("Velocidade no traçado",
                   "Melhor volta (%s). Em cinza, todas as voltas do relatório — "
                   "a faixa mostra a largura de pista que você usou.%s"
                   % (an.nome_volta(melhor, an.ordens_se_repetem(sessao.voltas),
                                    curto=True), texto_mapa),
                   pontos, ref["speed_kmh"], RAMPA_SEQ, " km/h", 0,
                   fundo=fundo, marcas_fora=fora, corredor=corr))
    a(grafico_mapa("Uso do acelerador",
                   "Escuro = sem acelerador, claro = pé no fundo.",
                   pontos, ref["throttle"], RAMPA_SEQ, "%", 0, fundo=fundo,
                   corredor=corr))
    a("</div>")
    if fora:
        a('<p class="nota">Círculos vermelhos: pontos com 2 ou mais rodas fora do '
          'asfalto, detectados pelo campo <code>surfaceType</code> do pacote C.</p>')

    # ---------- térmica dos pneus ----------
    a("<h2>Térmica dos pneus</h2>")
    if termica:
        t0, t1 = termica["temp_min"], termica["temp_max"]
        a('<p class="sub">Temperatura de cada pneu em cada ponto da volta, '
          'média das %d voltas do relatório. A escala é comum aos quatro mapas '
          '(%s a %s °C), então dá para comparar um pneu com o outro.</p>'
          % (resumo["voltas"], n(t0), n(t1)))
        a('<div class="grid2">')
        for r in an.RODAS:
            serie = termica["por_roda"][r]
            pico = termica["picos"][r]
            a(grafico_mapa(an.RODA_LABEL[r],
                           "pico %s °C a %s m da largada (%s%% da volta)"
                           % (n(pico["temp"]), n(pico["dist_m"], 0),
                              n(pico["pct_volta"], 0)),
                           termica["tracado"], serie, RAMPA_DIV, " °C", 1,
                           faixa=(t0, t1), largura=460, altura=330))
        a("</div>")

        a(grafico_linhas(
            "Temperatura por ponto da volta",
            "Média das voltas incluídas, ao longo da distância.",
            termica["grade"],
            [(an.RODA_LABEL[r], CORES_RODA[r], termica["por_roda"][r])
             for r in an.RODAS],
            "m", "°C", casas=1, altura=300))

        a(grafico_linhas(
            "Assimetria térmica ao longo da volta",
            "Positivo = lado esquerdo (ou eixo dianteiro) mais quente. "
            "Picos apontam as curvas que castigam um lado do carro.",
            termica["grade"],
            [("Esquerda − direita", SERIE[0], termica["delta_lateral"]),
             ("Dianteira − traseira", SERIE[1], termica["delta_longitudinal"])],
            "m", "°C", casas=2, altura=260, linha_zero=True))

        ev = termica["evolucao"]
        if len(ev) > 1:
            a(grafico_linhas(
                "Evolução na sessão",
                "Temperatura média de cada pneu, volta a volta.",
                [e["x"] for e in ev],
                [(an.RODA_LABEL[r], CORES_RODA[r], [e["med_" + r] for e in ev])
                 for r in an.RODAS],
                "volta da sessão" if termica.get("eixo_ordem") else "volta",
                "°C", casas=1, altura=260))

        cab = ("Pneu", "Mín", "Média", "Máx", "Pico em", "% da volta")
        lin = []
        for r in an.RODAS:
            serie = termica["por_roda"][r]
            pico = termica["picos"][r]
            lin.append("<tr><td>%s</td><td>%s</td><td>%s</td><td>%s</td>"
                       "<td>%s m</td><td>%s%%</td></tr>"
                       % (esc(an.RODA_LABEL[r]), n(min(serie)),
                          n(an.media(serie)), n(max(serie)),
                          n(pico["dist_m"], 0), n(pico["pct_volta"], 0)))
        a('<div class="tabela-wrap"><table><thead><tr>%s</tr></thead><tbody>%s'
          '</tbody></table></div>'
          % ("".join("<th>%s</th>" % esc(c) for c in cab), "".join(lin)))

    # ---------- melhor volta em detalhe ----------
    a("<h2>Melhor volta em detalhe (%s — %s)</h2>"
      % (an.nome_volta(melhor, an.ordens_se_repetem(sessao.voltas), curto=True),
         melhor.tempo_str()))
    a(grafico_linhas("Velocidade", "Ao longo da distância da volta.", dist,
                     [("Velocidade", SERIE[0], ref["speed_kmh"])],
                     "m", "km/h", casas=0, altura=260))
    a(grafico_linhas("Pedais", "Acelerador e freio, de 0 a 100%.", dist,
                     [("Acelerador", SERIE[2], ref["throttle"]),
                      ("Freio", SERIE[1], ref["brake"])],
                     "m", "%", casas=0, altura=240, faixa_y=(0, 100)))
    a(grafico_linhas("Aceleração lateral", "Positivo = curva para a esquerda.",
                     dist, [("Lateral", SERIE[0], ref["sway"])],
                     "m", "m/s²", casas=1, altura=220, linha_zero=True))

    # ---------- setores ----------
    setores = an.setores(melhor, 3)
    if setores:
        a("<h2>Setores</h2>")
        cab = ("Setor", "Melhor volta", "Melhor da sessão", "Diferença")
        lin = []
        for i, s in enumerate(setores):
            mb = resumo["melhores_setores"][i] or 0
            dif = s["tempo_ms"] - mb
            lin.append("<tr><td>Setor %d</td><td>%s s</td><td>%s s</td>"
                       "<td>%s</td></tr>"
                       % (s["setor"], n(s["tempo_ms"] / 1000.0, 3),
                          n(mb / 1000.0, 3),
                          "—" if dif == 0 else "+" + n(dif / 1000.0, 3)))
        a('<div class="tabela-wrap"><table><thead><tr>%s</tr></thead><tbody>%s'
          '</tbody></table></div>'
          % ("".join("<th>%s</th>" % esc(c) for c in cab), "".join(lin)))
        a('<p class="nota">A volta teórica soma o melhor tempo de cada setor '
          'entre as voltas do relatório.</p>')

    # ---------- curvas ----------
    curvas = an.detectar_curvas(melhor)
    if curvas:
        a("<h2>Curvas da melhor volta</h2>")
        cab = ("Curva", "Lado", "Entrada", "Ápice", "Saída", "Ganho na saída",
               "Lateral máx", "Ápice em")
        lin = []
        for c in curvas:
            lin.append("<tr><td>C%d</td><td>%s</td><td>%s</td><td>%s</td>"
                       "<td>%s</td><td>%s</td><td>%s G</td><td>%s m</td></tr>"
                       % (c["n"], esc(c["lado"]), n(c["vel_entrada"]),
                          n(c["vel_apex"]), n(c["vel_saida"]),
                          n(c["vel_saida"] - c["vel_apex"]),
                          n(c["lat_max"] / 9.81, 2), n(c["dist_apex"], 0)))
        a('<div class="tabela-wrap"><table><thead><tr>%s</tr></thead><tbody>%s'
          '</tbody></table></div>'
          % ("".join("<th>%s</th>" % esc(c) for c in cab), "".join(lin)))
        a('<p class="nota">Curvas detectadas por aceleração lateral sustentada '
          'acima de 3 m/s².</p>')

    a('<p class="nota">Gerado pela telemetria GT7 · pacote %s · pista e composto '
      'de pneu não vêm no protocolo e foram informados por você na abertura da '
      'sessão.</p>' % esc(sessao.packet_type or "?"))
    a("</div>")

    doc = ("<!doctype html><html lang='pt-BR'><head><meta charset='utf-8'>"
           "<meta name='viewport' content='width=device-width,initial-scale=1'>"
           "<title>Sessão %s — %s</title><style>%s</style></head><body>%s"
           "<script>%s</script></body></html>"
           % (esc(sessao.pista or "GT7"),
              esc(sessao.criada_em.strftime("%d/%m/%Y %H:%M")),
              CSS, "".join(h), JS))

    if caminho is None:
        base = sessao.caminho or os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "sessoes", sessao.nome_padrao())
        caminho = os.path.splitext(base)[0] + "_relatorio.html"
    pasta = os.path.dirname(os.path.abspath(caminho))
    if pasta:
        os.makedirs(pasta, exist_ok=True)
    with open(caminho, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return caminho

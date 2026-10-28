"""Visual da interface: paleta, fontes e os controles desenhados à mão.

Tudo num lugar só — `gt7_monitor`, `ui_report` e `tkcharts` pegam daqui as
cores e as fontes. Sem dependência nova: o tema é um tema ttk ("gt7",
derivado do "clam") cujos controles arredondados (botões, campos, caixas de
marcar, abas, barras de rolagem, cartões) são imagens PNG geradas aqui, com
borda suavizada (anti-aliasing calculado pixel a pixel), e esticadas pelo ttk
em 9 partes.

Paleta: fundo quase preto azulado, superfícies em degraus discretos, texto em
três tons, e o azul `#3987e5` da paleta dos gráficos (a testada para
daltonismo) como a única cor de destaque. Verde, âmbar e vermelho só como
estado (conectado, aviso, erro), nunca enfeite.
"""

from __future__ import annotations

import base64
import math
import struct
import tkinter as tk
import zlib
from tkinter import font as tkfont
from tkinter import ttk
from typing import Dict, List, Optional, Sequence, Tuple

# ---------------------------------------------------------------------------
# paleta
# ---------------------------------------------------------------------------
FUNDO = "#0e1116"        # janela
SUPERFICIE = "#161a21"   # cartões
SUPERFICIE2 = "#1d222b"  # botões, campos, cabeçalhos
SUPERFICIE3 = "#262c37"  # botão com o mouse em cima
LINHA = "#252b36"        # bordas e divisórias
LINHA_FORTE = "#363e4c"
TEXTO = "#e8ebf1"
TEXTO2 = "#b9bfca"
MUDO = "#8f97a6"
APAGADO = "#5d6574"
ACENTO = "#3987e5"       # o azul da paleta dos gráficos
ACENTO_HOVER = "#4c96ec"
ACENTO_PRESS = "#2d72c6"
ACENTO_FUNDO = "#1b3352"  # linha selecionada
OK = "#2fb67c"
AVISO = "#e3a52b"
ERRO = "#e5484d"
ZONA_ALERTA = "#3a2127"   # faixa de alerta do conta-giros

# ---------------------------------------------------------------------------
# fontes (as do Windows 11 quando houver; senão as de sempre)
# ---------------------------------------------------------------------------
FAMILIA = "Segoe UI"
FAMILIA_TITULO = "Segoe UI Semibold"
FAMILIA_NUM = "Consolas"
FAMILIA_DISPLAY = "Segoe UI"
_PREFERIDAS = {
    "FAMILIA": ("Segoe UI Variable Text", "Segoe UI"),
    "FAMILIA_TITULO": ("Segoe UI Variable Display Semib", "Segoe UI Semibold",
                       "Segoe UI"),
    "FAMILIA_NUM": ("Cascadia Mono", "Consolas", "Courier New"),
    "FAMILIA_DISPLAY": ("Bahnschrift SemiBold", "Bahnschrift", "Segoe UI"),
}


def f(tamanho: int = 9, peso: str = "normal") -> tuple:
    """Fonte do texto."""
    return (FAMILIA, tamanho, peso)


def ft(tamanho: int = 11) -> tuple:
    """Fonte de título (já semibold; "bold" engrossaria demais)."""
    if FAMILIA_TITULO.endswith(("Semibold", "Semib")):
        return (FAMILIA_TITULO, tamanho)
    return (FAMILIA_TITULO, tamanho, "bold")


def fn(tamanho: int = 10, peso: str = "normal") -> tuple:
    """Fonte dos números (largura fixa: o valor não "dança")."""
    return (FAMILIA_NUM, tamanho, peso)


def fd(tamanho: int = 40) -> tuple:
    """Fonte dos números grandes do Painel."""
    return (FAMILIA_DISPLAY, tamanho)


def _resolver_fontes(raiz: tk.Misc) -> None:
    global FAMILIA, FAMILIA_TITULO, FAMILIA_NUM, FAMILIA_DISPLAY
    try:
        existentes = set(tkfont.families(raiz))
    except tk.TclError:
        return
    escolhidas = {}
    for nome, opcoes in _PREFERIDAS.items():
        escolhidas[nome] = next((o for o in opcoes if o in existentes),
                                opcoes[-1])
    FAMILIA = escolhidas["FAMILIA"]
    FAMILIA_TITULO = escolhidas["FAMILIA_TITULO"]
    FAMILIA_NUM = escolhidas["FAMILIA_NUM"]
    FAMILIA_DISPLAY = escolhidas["FAMILIA_DISPLAY"]
    for nome, fam, tam in (("TkDefaultFont", FAMILIA, 9),
                           ("TkTextFont", FAMILIA, 9),
                           ("TkMenuFont", FAMILIA, 9),
                           ("TkHeadingFont", FAMILIA, 9),
                           ("TkCaptionFont", FAMILIA, 9),
                           ("TkTooltipFont", FAMILIA, 8),
                           ("TkFixedFont", FAMILIA_NUM, 9)):
        try:
            tkfont.nametofont(nome, root=raiz).configure(family=fam, size=tam)
        except tk.TclError:
            pass


# ---------------------------------------------------------------------------
# imagens: PNG RGBA com borda suavizada, gerado aqui
# ---------------------------------------------------------------------------
def _rgb(cor: str) -> Tuple[int, int, int]:
    cor = cor.lstrip("#")
    return int(cor[0:2], 16), int(cor[2:4], 16), int(cor[4:6], 16)


def _png(largura: int, altura: int, pixels: bytes, canais: int = 4) -> bytes:
    """PNG de 8 bits: RGBA (`canais` 4) ou RGB opaco (3)."""
    linhas = bytearray()
    passo = largura * canais
    for y in range(altura):
        linhas.append(0)
        linhas += pixels[y * passo:(y + 1) * passo]

    def bloco(tipo: bytes, dados: bytes) -> bytes:
        return (struct.pack(">I", len(dados)) + tipo + dados
                + struct.pack(">I", zlib.crc32(tipo + dados) & 0xFFFFFFFF))
    tipo_cor = 6 if canais == 4 else 2
    return (b"\x89PNG\r\n\x1a\n"
            + bloco(b"IHDR", struct.pack(">IIBBBBB", largura, altura, 8, tipo_cor,
                                         0, 0, 0))
            + bloco(b"IDAT", zlib.compress(bytes(linhas), 6))
            + bloco(b"IEND", b""))


def _final(pix: Tuple[float, float, float, float],
           sobre: Optional[Tuple[int, int, int]]) -> bytes:
    """O pixel pronto: RGBA, ou já composto sobre a cor `sobre` (RGB)."""
    if sobre is None:
        return bytes((int(round(pix[0])), int(round(pix[1])), int(round(pix[2])),
                      int(round(pix[3] * 255))))
    a = pix[3]
    return bytes((int(round(pix[0] * a + sobre[0] * (1 - a))),
                  int(round(pix[1] * a + sobre[1] * (1 - a))),
                  int(round(pix[2] * a + sobre[2] * (1 - a)))))


def _sd_retangulo(px: float, pz: float, cx: float, cz: float, meio_l: float,
                  meio_a: float, raio: float) -> float:
    """Distância com sinal até um retângulo de cantos redondos (< 0 dentro)."""
    qx = abs(px - cx) - (meio_l - raio)
    qz = abs(pz - cz) - (meio_a - raio)
    fora = math.hypot(max(qx, 0.0), max(qz, 0.0))
    return fora + min(max(qx, qz), 0.0) - raio


def _mistura(fundo: Tuple[float, float, float, float],
             cor: Tuple[int, int, int], alfa: float):
    """`cor` com opacidade `alfa` por cima de `fundo` (RGBA, 0-1 no alfa)."""
    if alfa <= 0:
        return fundo
    fr, fg, fb, fa = fundo
    a = alfa + fa * (1 - alfa)
    if a <= 0:
        return (0.0, 0.0, 0.0, 0.0)
    r = (cor[0] * alfa + fr * fa * (1 - alfa)) / a
    g = (cor[1] * alfa + fg * fa * (1 - alfa)) / a
    b = (cor[2] * alfa + fb * fa * (1 - alfa)) / a
    return (r, g, b, a)


def retangulo_png(largura: int, altura: int, raio: float, preenchimento: Optional[str],
                  borda: Optional[str] = None, espessura: float = 1.0,
                  barra_inferior: Optional[str] = None, barra_altura: int = 2,
                  sobre: Optional[str] = None) -> bytes:
    """Retângulo de cantos redondos, com borda opcional e uma barra embaixo
    (a da aba selecionada). Transparente fora da forma — ou, com `sobre`,
    já composto sobre essa cor e opaco (RGB)."""
    pixels = _retangulo(largura, altura, raio, preenchimento, borda, espessura,
                        barra_inferior, barra_altura, sobre)
    return _png(largura, altura, pixels, 3 if sobre else 4)


def _retangulo(largura: int, altura: int, raio: float, preenchimento: Optional[str],
               borda: Optional[str] = None, espessura: float = 1.0,
               barra_inferior: Optional[str] = None, barra_altura: int = 2,
               sobre: Optional[str] = None) -> bytes:
    """Os pixels de `retangulo_png`, linha após linha, sem o PNG em volta."""
    cx, cz = largura / 2.0, altura / 2.0
    ml, ma = largura / 2.0, altura / 2.0
    cor_p = _rgb(preenchimento) if preenchimento else None
    cor_b = _rgb(borda) if borda else None
    cor_i = _rgb(barra_inferior) if barra_inferior else None
    cor_s = _rgb(sobre) if sobre else None

    def pixel(x: int, y: int) -> bytes:
        d = _sd_retangulo(x + 0.5, y + 0.5, cx, cz, ml, ma, raio)
        dentro = max(0.0, min(1.0, 0.5 - d))
        pix = (0.0, 0.0, 0.0, 0.0)
        if cor_p:
            pix = _mistura(pix, cor_p, dentro)
        if cor_b:
            miolo = max(0.0, min(1.0, 0.5 - (d + espessura)))
            pix = _mistura(pix, cor_b, max(0.0, dentro - miolo))
        if cor_i and y >= altura - barra_altura:
            pix = _mistura(pix, cor_i, 1.0)
        return _final(pix, cor_s)

    # Longe dos cantos tudo se repete: numa linha, o trecho do meio é um
    # pixel só; e as linhas do meio (fora a barra de baixo) são iguais.
    # Calcula as pontas e repete o resto — é o que deixa barata a imagem
    # grande do cartão (gerar pixel a pixel custava 140 ms na abertura).
    margem = int(math.ceil(raio + espessura)) + 2

    def linha(y: int) -> bytes:
        if largura <= 2 * margem + 1:
            return b"".join(pixel(x, y) for x in range(largura))
        esq = b"".join(pixel(x, y) for x in range(margem))
        dir_ = b"".join(pixel(x, y) for x in range(largura - margem, largura))
        return esq + pixel(margem, y) * (largura - 2 * margem) + dir_

    pixels = bytearray()
    meio = None
    for y in range(altura):
        if margem <= y < altura - max(margem, barra_altura if cor_i else 0):
            if meio is None:
                meio = linha(y)
            pixels += meio
        else:
            pixels += linha(y)
    return bytes(pixels)


def _dist_segmento(px, pz, ax, az, bx, bz) -> float:
    vx, vz = bx - ax, bz - az
    t = max(0.0, min(1.0, ((px - ax) * vx + (pz - az) * vz) / (vx * vx + vz * vz)))
    return math.hypot(px - (ax + t * vx), pz - (az + t * vz))


def tracos_png(largura: int, altura: int, segmentos: Sequence[Tuple[float, float, float, float]],
               cor: str, espessura: float = 1.6) -> bytes:
    """Linhas grossas suavizadas (a seta da lista, o visto da caixa)."""
    c = _rgb(cor)
    rgba = bytearray(largura * altura * 4)
    for y in range(altura):
        for x in range(largura):
            d = min(_dist_segmento(x + 0.5, y + 0.5, *s) for s in segmentos)
            a = max(0.0, min(1.0, espessura / 2.0 + 0.5 - d))
            i = (y * largura + x) * 4
            rgba[i:i + 4] = bytes((c[0], c[1], c[2], int(round(a * 255))))
    return _png(largura, altura, rgba)


def caixa_png(tamanho: int, marcada: bool, contorno: str, fundo: str,
              visto: str = "#ffffff", margem: int = 7,
              sobre: Optional[str] = None) -> bytes:
    """Caixa de marcar: contorno vazio, ou cheia de azul com o visto. A
    `margem` à direita separa a caixa do texto. Transparente fora da caixa,
    ou composta sobre `sobre` (opaca, RGB)."""
    s = tamanho
    largura = s + margem
    seg = [(s * 0.26, s * 0.52, s * 0.43, s * 0.69),
           (s * 0.43, s * 0.69, s * 0.75, s * 0.33)]
    cor_f = _rgb(ACENTO if marcada else fundo)
    cor_c = _rgb(contorno)
    c_v = _rgb(visto)
    cor_s = _rgb(sobre) if sobre else None
    canais = 3 if sobre else 4
    cx = cz = s / 2.0
    pixels = bytearray(_final((0.0, 0.0, 0.0, 0.0), cor_s) * (largura * s))
    for y in range(s):
        for x in range(s):
            d = _sd_retangulo(x + 0.5, y + 0.5, cx, cz, s / 2.0, s / 2.0, 4.0)
            dentro = max(0.0, min(1.0, 0.5 - d))
            pix = _mistura((0.0, 0.0, 0.0, 0.0), cor_f, dentro)
            if marcada:
                dv = min(_dist_segmento(x + 0.5, y + 0.5, *q) for q in seg)
                pix = _mistura(pix, c_v, max(0.0, min(1.0, 1.5 - dv)) * dentro)
            else:
                miolo = max(0.0, min(1.0, 0.5 - (d + 1.2)))
                pix = _mistura(pix, cor_c, max(0.0, dentro - miolo))
            i = (y * largura + x) * canais
            pixels[i:i + canais] = _final(pix, cor_s)
    return _png(largura, s, pixels, canais)


def _imagem(raiz: tk.Misc, png: bytes) -> tk.PhotoImage:
    return tk.PhotoImage(master=raiz, data=base64.b64encode(png).decode("ascii"),
                         format="png")


# ---------------------------------------------------------------------------
# o tema ttk
# ---------------------------------------------------------------------------
NOME_TEMA = "gt7"


def aplicar(raiz: tk.Tk) -> ttk.Style:
    """Liga o tema na janela principal. Chamar uma vez, antes de montar os
    widgets (as fontes escolhidas aqui valem para o que vier depois)."""
    _resolver_fontes(raiz)
    st = ttk.Style(raiz)
    imgs: Dict[str, tk.PhotoImage] = {}
    # o Tk solta a imagem quando a última referência Python some
    raiz._tema_imagens = imgs  # type: ignore[attr-defined]

    com_alfa = []
    # quais imagens ainda têm transparência (o teste confere que é só a seta)
    raiz._tema_com_alfa = com_alfa  # type: ignore[attr-defined]

    def img(nome: str, png: bytes) -> tk.PhotoImage:
        imgs[nome] = _imagem(raiz, png)
        if png[25] == 6:                  # tipo de cor do IHDR: RGBA
            com_alfa.append(nome)
        return imgs[nome]

    # Imagens GRANDES de propósito: o ttk preenche o miolo de cada controle
    # repetindo o centro da imagem como azulejo, e cada colagem custa caro no
    # Windows (~0,2 ms). Com o cartão de 24 px a janela levava 9,5 s para
    # abrir; com botões e abas de 96 px, um botão largo eram 15 colagens.
    # Agora cada pedaço sai numa colagem só. (O tamanho mínimo de cada
    # elemento vai em `width`/`height` no `element_create` — senão o ttk usa
    # o da imagem e todo botão nascia com 48 px de altura.)
    #
    # E OPACAS, já compostas sobre o fundo da janela (todo controle do ttk
    # fica sobre ele): com qualquer pixel semitransparente o Tk mistura a
    # imagem com o que está atrás lendo a tela de volta, a cada desenho —
    # era o que deixava a troca de aba mais lenta que na 0.7.1.
    bl, ba = 320, 48                     # botões e abas
    cl = 640                             # campos (o de Notas estica)
    s = FUNDO
    # botões
    for nome, cores in (
            ("btn", (SUPERFICIE2, SUPERFICIE3, LINHA, LINHA_FORTE, APAGADO)),
            ("acento", (ACENTO, ACENTO_HOVER, ACENTO_PRESS, ACENTO_PRESS, SUPERFICIE2))):
        normal, hover, press, borda, desligado = cores
        com_borda = borda if nome == "btn" else None
        img(nome, retangulo_png(bl, ba, 6, normal, com_borda, sobre=s))
        img(nome + "_h", retangulo_png(bl, ba, 6, hover, com_borda, sobre=s))
        img(nome + "_p", retangulo_png(bl, ba, 6, press if nome == "acento" else LINHA,
                                       com_borda, sobre=s))
        img(nome + "_d", retangulo_png(bl, ba, 6, SUPERFICIE if nome == "btn" else desligado,
                                       LINHA if nome == "btn" else None, sobre=s))
    # campos (entrada e lista)
    img("campo", retangulo_png(cl, ba, 6, FUNDO, LINHA_FORTE, sobre=s))
    img("campo_h", retangulo_png(cl, ba, 6, FUNDO, MUDO, sobre=s))
    img("campo_f", retangulo_png(cl, ba, 6, FUNDO, ACENTO, 1.4, sobre=s))
    img("campo_d", retangulo_png(cl, ba, 6, SUPERFICIE, LINHA, sobre=s))
    img("campo_ro", retangulo_png(cl, ba, 6, SUPERFICIE2, LINHA_FORTE, sobre=s))
    img("campo_ro_h", retangulo_png(cl, ba, 6, SUPERFICIE3, LINHA_FORTE, sobre=s))
    # a seta da lista fica por cima do campo, que muda de cor: transparente
    img("seta", tracos_png(12, 8, [(2, 2, 6, 6), (6, 6, 10, 2)], MUDO, 1.6))
    img("seta_h", tracos_png(12, 8, [(2, 2, 6, 6), (6, 6, 10, 2)], TEXTO, 1.6))
    # cartão
    img("cartao", retangulo_png(256, 256, 8, SUPERFICIE, LINHA, sobre=s))
    # abas: fundo da janela; a selecionada com a barra azul embaixo
    img("aba", retangulo_png(bl, ba, 0, FUNDO, sobre=s))
    img("aba_h", retangulo_png(bl, ba, 0, FUNDO, None, 1, LINHA_FORTE, 2, sobre=s))
    img("aba_s", retangulo_png(bl, ba, 0, FUNDO, None, 1, ACENTO, 2, sobre=s))
    # caixa de marcar
    img("caixa", caixa_png(16, False, MUDO, FUNDO, sobre=s))
    img("caixa_h", caixa_png(16, False, TEXTO2, SUPERFICIE2, sobre=s))
    img("caixa_m", caixa_png(16, True, MUDO, FUNDO, sobre=s))
    img("caixa_d", caixa_png(16, False, APAGADO, FUNDO, sobre=s))
    # barra de rolagem fina, sem setas
    img("trilho_v", retangulo_png(10, 1024, 0, FUNDO, sobre=s))
    img("trilho_h", retangulo_png(1024, 10, 0, FUNDO, sobre=s))
    img("polegar_v", retangulo_png(8, 512, 4, LINHA_FORTE, sobre=s))
    img("polegar_v_h", retangulo_png(8, 512, 4, MUDO, sobre=s))
    img("polegar_h", retangulo_png(512, 8, 4, LINHA_FORTE, sobre=s))
    img("polegar_h_h", retangulo_png(512, 8, 4, MUDO, sobre=s))

    if NOME_TEMA not in st.theme_names():
        st.theme_create(NOME_TEMA, parent="clam")
        st.theme_use(NOME_TEMA)
        _elementos(st, imgs)
    else:
        st.theme_use(NOME_TEMA)
    _estilos(st)
    _opcoes_tk(raiz)
    return st


def _elementos(st: ttk.Style, i: Dict[str, tk.PhotoImage]) -> None:
    ec = st.element_create
    ec("Button.border", "image", i["btn"],
       ("disabled", i["btn_d"]), ("pressed", i["btn_p"]), ("active", i["btn_h"]),
       border=7, padding=(10, 5), sticky="nsew", width=16, height=16)
    ec("Accent.Button.border", "image", i["acento"],
       ("disabled", i["acento_d"]), ("pressed", i["acento_p"]),
       ("active", i["acento_h"]), border=7, padding=(12, 5), sticky="nsew",
       width=16, height=16)
    ec("Entry.field", "image", i["campo"],
       ("disabled", i["campo_d"]), ("focus", i["campo_f"]), ("hover", i["campo_h"]),
       border=7, padding=(8, 4), sticky="nsew", width=16, height=16)
    ec("Combobox.field", "image", i["campo"],
       ("disabled", i["campo_d"]), ("readonly", "hover", i["campo_ro_h"]),
       ("readonly", i["campo_ro"]), ("focus", i["campo_f"]), ("hover", i["campo_h"]),
       border=7, padding=(8, 4), sticky="nsew", width=16, height=16)
    ec("Combobox.downarrow", "image", i["seta"], ("active", i["seta_h"]),
       ("pressed", i["seta_h"]), sticky="", padding=(4, 0, 8, 0))
    ec("Card.border", "image", i["cartao"], border=10, padding=2, sticky="nsew",
       width=24, height=24)
    # só a barra de baixo é borda: duas colagens por aba em vez de nove
    ec("Notebook.tab", "image", i["aba"], ("selected", i["aba_s"]),
       ("active", i["aba_h"]), border=(0, 0, 0, 2), padding=0, sticky="nsew",
       width=8, height=8)
    ec("Checkbutton.indicator", "image", i["caixa"],
       ("disabled", i["caixa_d"]), ("selected", i["caixa_m"]),
       ("active", i["caixa_h"]), sticky="")
    ec("Vertical.Scrollbar.trough", "image", i["trilho_v"], border=0, sticky="ns",
       width=10, height=10)
    ec("Vertical.Scrollbar.thumb", "image", i["polegar_v"],
       ("pressed", i["polegar_v_h"]), ("active", i["polegar_v_h"]),
       border=(0, 4, 0, 4), sticky="ns", width=8, height=16)
    ec("Horizontal.Scrollbar.trough", "image", i["trilho_h"], border=0, sticky="ew",
       width=10, height=10)
    ec("Horizontal.Scrollbar.thumb", "image", i["polegar_h"],
       ("pressed", i["polegar_h_h"]), ("active", i["polegar_h_h"]),
       border=(4, 0, 4, 0), sticky="ew", width=16, height=8)

    st.layout("TButton", [("Button.border", {"sticky": "nsew", "children": [
        ("Button.padding", {"sticky": "nsew", "children": [
            ("Button.label", {"sticky": "nsew"})]})]})])
    st.layout("Accent.TButton", [("Accent.Button.border", {"sticky": "nsew", "children": [
        ("Button.padding", {"sticky": "nsew", "children": [
            ("Button.label", {"sticky": "nsew"})]})]})])
    st.layout("TEntry", [("Entry.field", {"sticky": "nsew", "children": [
        ("Entry.padding", {"sticky": "nsew", "children": [
            ("Entry.textarea", {"sticky": "nsew"})]})]})])
    st.layout("TCombobox", [("Combobox.field", {"sticky": "nsew", "children": [
        ("Combobox.downarrow", {"side": "right", "sticky": "ns"}),
        ("Combobox.padding", {"sticky": "nsew", "children": [
            ("Combobox.textarea", {"sticky": "nsew"})]})]})])
    st.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nsew", "children": [
        ("Checkbutton.indicator", {"side": "left", "sticky": ""}),
        ("Checkbutton.label", {"side": "left", "sticky": "nsew"})]})])
    st.layout("Card.TFrame", [("Card.border", {"sticky": "nsew"})])
    st.layout("TNotebook", [("Notebook.client", {"sticky": "nsew"})])
    st.layout("TNotebook.Tab", [("Notebook.tab", {"sticky": "nsew", "children": [
        ("Notebook.padding", {"side": "top", "sticky": "nsew", "children": [
            ("Notebook.label", {"side": "top", "sticky": ""})]})]})])
    st.layout("Vertical.TScrollbar", [("Vertical.Scrollbar.trough", {
        "sticky": "ns", "children": [
            ("Vertical.Scrollbar.thumb", {"expand": "1", "sticky": "nsew"})]})])
    st.layout("Horizontal.TScrollbar", [("Horizontal.Scrollbar.trough", {
        "sticky": "ew", "children": [
            ("Horizontal.Scrollbar.thumb", {"expand": "1", "sticky": "nsew"})]})])
    st.layout("Treeview", [("Treeview.treearea", {"sticky": "nsew"})])


def _estilos(st: ttk.Style) -> None:
    c = st.configure
    c(".", background=FUNDO, foreground=TEXTO, fieldbackground=FUNDO,
      bordercolor=LINHA, lightcolor=LINHA, darkcolor=LINHA, troughcolor=FUNDO,
      selectbackground=ACENTO_FUNDO, selectforeground=TEXTO,
      insertcolor=TEXTO, font=f(9), focuscolor=FUNDO)
    c("TFrame", background=FUNDO)
    # (os cartões do Painel são desenhados em canvas: ver `Cartao` no monitor)
    c("Card.TFrame", background=SUPERFICIE)
    c("TLabel", background=FUNDO, foreground=TEXTO)
    c("Mudo.TLabel", background=FUNDO, foreground=MUDO)
    c("Marca.TLabel", background=FUNDO, foreground=TEXTO, font=ft(11))
    c("Versao.TLabel", background=FUNDO, foreground=APAGADO, font=f(9))
    c("Status.TLabel", background=FUNDO, foreground=MUDO, font=fn(8))
    c("Estado.TLabel", background=FUNDO, foreground=MUDO, font=f(9, "bold"))

    c("TButton", foreground=TEXTO, font=f(9), anchor="center")
    st.map("TButton", foreground=[("disabled", APAGADO)])
    c("Accent.TButton", foreground="#ffffff", font=f(9, "bold"), anchor="center")
    st.map("Accent.TButton", foreground=[("disabled", APAGADO)])

    c("TEntry", foreground=TEXTO, insertcolor=TEXTO, fieldbackground=FUNDO)
    st.map("TEntry", foreground=[("disabled", APAGADO)])
    c("TCombobox", foreground=TEXTO, arrowsize=12, fieldbackground=FUNDO,
      selectbackground=SUPERFICIE2, selectforeground=TEXTO)
    st.map("TCombobox",
           foreground=[("disabled", APAGADO), ("readonly", TEXTO)],
           fieldbackground=[("readonly", SUPERFICIE2)],
           selectbackground=[("readonly", "focus", SUPERFICIE2),
                             ("readonly", SUPERFICIE2)],
           selectforeground=[("readonly", TEXTO)])

    c("TCheckbutton", background=FUNDO, foreground=TEXTO, padding=(0, 2))
    st.map("TCheckbutton", background=[("active", FUNDO)],
           foreground=[("disabled", APAGADO)])

    c("TNotebook", background=FUNDO, borderwidth=0, tabmargins=(0, 0, 0, 0),
      bordercolor=FUNDO, lightcolor=FUNDO, darkcolor=FUNDO)
    c("TNotebook.Tab", background=FUNDO, foreground=MUDO, padding=(14, 9),
      font=f(9), borderwidth=0)
    st.map("TNotebook.Tab", foreground=[("selected", TEXTO), ("active", TEXTO2)],
           expand=[("selected", (0, 0, 0, 0))])

    c("Treeview", background=SUPERFICIE, fieldbackground=SUPERFICIE,
      foreground=TEXTO, rowheight=24, borderwidth=0, font=fn(9))
    c("Treeview.Heading", background=SUPERFICIE2, foreground=MUDO,
      borderwidth=0, relief="flat", font=f(8, "bold"), padding=(6, 5))
    st.map("Treeview.Heading", background=[("active", SUPERFICIE3)],
           foreground=[("active", TEXTO)])
    st.map("Treeview", background=[("selected", ACENTO_FUNDO)],
           foreground=[("selected", TEXTO)])

    c("TLabelframe", background=FUNDO, bordercolor=LINHA, lightcolor=LINHA,
      darkcolor=LINHA, relief="solid", borderwidth=1, padding=8)
    c("TLabelframe.Label", background=FUNDO, foreground=TEXTO2, font=f(9, "bold"))
    c("Vertical.TScrollbar", width=10, arrowsize=0, background=FUNDO)
    c("Horizontal.TScrollbar", width=10, arrowsize=0, background=FUNDO)
    c("TSeparator", background=LINHA)


def _opcoes_tk(raiz: tk.Misc) -> None:
    """Widgets do tk puro que não seguem o tema ttk: menus, a lista que
    desce da combobox, caixas de texto."""
    o = raiz.option_add
    o("*Menu.background", SUPERFICIE2)
    o("*Menu.foreground", TEXTO)
    o("*Menu.activeBackground", ACENTO)
    o("*Menu.activeForeground", "#ffffff")
    o("*Menu.disabledForeground", APAGADO)
    o("*Menu.relief", "flat")
    o("*Menu.borderWidth", 0)
    o("*Menu.activeBorderWidth", 0)
    o("*TCombobox*Listbox.background", SUPERFICIE2)
    o("*TCombobox*Listbox.foreground", TEXTO)
    o("*TCombobox*Listbox.selectBackground", ACENTO)
    o("*TCombobox*Listbox.selectForeground", "#ffffff")
    o("*TCombobox*Listbox.relief", "flat")
    o("*TCombobox*Listbox.borderWidth", 0)
    o("*TCombobox*Listbox.font", f(9))
    o("*Listbox.background", SUPERFICIE)
    o("*Listbox.foreground", TEXTO)
    o("*Listbox.selectBackground", ACENTO_FUNDO)
    o("*Listbox.selectForeground", TEXTO)
    o("*Toplevel.background", FUNDO)


def ponto(widget: tk.Misc, cor: str, diametro: int = 10,
          sobre: Optional[str] = None) -> tk.PhotoImage:
    """Bolinha suavizada (os indicadores do Painel), guardada por cor.
    Com `sobre`, já composta sobre essa cor (opaca: desenha mais rápido)."""
    raiz = widget._root()
    cache = raiz.__dict__.setdefault("_tema_pontos", {})
    chave = (cor, diametro, sobre)
    if chave not in cache:
        cache[chave] = _imagem(raiz, retangulo_png(diametro, diametro,
                                                   diametro / 2.0, cor, sobre=sobre))
    return cache[chave]


def cantos(widget: tk.Misc, raio: int = 8, preenchimento: str = SUPERFICIE,
           borda: str = LINHA, sobre: str = FUNDO) -> Tuple[tk.PhotoImage, ...]:
    """Os quatro cantos (noroeste, nordeste, sudoeste, sudeste) de um cartão
    de cantos redondos e borda de 1 px, opacos, `raio` x `raio` cada — para
    desenhar o cartão num canvas com retângulos e quatro imagens."""
    raiz = widget._root()
    cache = raiz.__dict__.setdefault("_tema_cantos", {})
    chave = (raio, preenchimento, borda, sobre)
    if chave not in cache:
        lado = 2 * raio
        px = _retangulo(lado, lado, raio, preenchimento, borda, sobre=sobre)
        imagens = []
        for x0, y0 in ((0, 0), (raio, 0), (0, raio), (raio, raio)):
            pedaco = b"".join(px[(y * lado + x0) * 3:(y * lado + x0 + raio) * 3]
                              for y in range(y0, y0 + raio))
            imagens.append(_imagem(raiz, _png(raio, raio, pedaco, 3)))
        cache[chave] = tuple(imagens)
    return cache[chave]


def fonte(widget: tk.Misc, spec: tuple) -> tkfont.Font:
    """A fonte `spec` como objeto, para medir texto (guardada por janela)."""
    raiz = widget._root()
    cache = raiz.__dict__.setdefault("_tema_fontes", {})
    if spec not in cache:
        cache[spec] = tkfont.Font(root=raiz, font=spec)
    return cache[spec]


def menu(master, **kw) -> tk.Menu:
    """Menu já nas cores do tema."""
    return tk.Menu(master, tearoff=0, bg=SUPERFICIE2, fg=TEXTO,
                   activebackground=ACENTO, activeforeground="#ffffff",
                   disabledforeground=APAGADO, relief="flat", bd=0,
                   activeborderwidth=0, font=f(9), **kw)


def janela(master, titulo: str, geometria: Optional[str] = None) -> tk.Toplevel:
    """Diálogo já com o fundo do tema."""
    jan = tk.Toplevel(master)
    jan.title(titulo)
    jan.configure(bg=FUNDO)
    if geometria:
        jan.geometry(geometria)
    return jan


# ---------------------------------------------------------------------------
# contraste (WCAG 2.1), usado nos testes da paleta
# ---------------------------------------------------------------------------
def luminancia(cor: str) -> float:
    def canal(v):
        v /= 255.0
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(cor)
    return 0.2126 * canal(r) + 0.7152 * canal(g) + 0.0722 * canal(b)


def contraste(a: str, b: str) -> float:
    la, lb = sorted((luminancia(a), luminancia(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


PARES_DE_TEXTO: List[Tuple[str, str, str, float]] = [
    # (nome, texto, fundo, mínimo) — 4,5 para texto normal, 3 para grande
    ("texto no fundo", TEXTO, FUNDO, 4.5),
    ("texto no cartão", TEXTO, SUPERFICIE, 4.5),
    ("texto no botão", TEXTO, SUPERFICIE2, 4.5),
    ("texto2 no fundo", TEXTO2, FUNDO, 4.5),
    ("mudo no fundo", MUDO, FUNDO, 4.5),
    ("mudo no cartão", MUDO, SUPERFICIE, 4.5),
    ("mudo no cabeçalho", MUDO, SUPERFICIE2, 4.5),
    ("branco no botão azul", "#ffffff", ACENTO, 3.0),
    ("texto na linha selecionada", TEXTO, ACENTO_FUNDO, 4.5),
    ("verde no fundo", OK, FUNDO, 4.5),
    ("âmbar no cartão", AVISO, SUPERFICIE, 4.5),
    ("vermelho no fundo", ERRO, FUNDO, 4.5),
    ("azul (marcha) no cartão", ACENTO, SUPERFICIE, 3.0),
]

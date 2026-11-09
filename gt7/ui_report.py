"""Painéis do relatório dentro do próprio programa (sem passar por HTML).

Três visões:
  PainelSessao   — relatório da sessão inteira
  PainelVoltas   — relatório de uma volta específica
  PainelComparar — duas sessões lado a lado (mesma pista e mesma categoria)
"""

from __future__ import annotations

import threading
import tkinter as tk
from tkinter import ttk
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import ai
from . import analysis as an
from . import estrategia as est
from . import limites
from . import log
from . import mapa
from . import tema
from . import tkcharts as tc
from . import tracks
from .session import PNEUS, Session

_reg = log.obter("paineis")

# cores do tema (gt7/tema.py)
BG = tema.FUNDO
PANEL = tema.SUPERFICIE
FG = tema.TEXTO
MUTED = tema.MUDO
GRADE = tema.LINHA


def ms(v) -> str:
    return an.ms_para_str(v)


def dur(msv: int) -> str:
    """Duração longa: 1h 04min 12s."""
    if not msv or msv <= 0:
        return "—"
    s = int(msv // 1000)
    h, resto = divmod(s, 3600)
    m, seg = divmod(resto, 60)
    if h:
        return "%dh %02dmin %02ds" % (h, m, seg)
    return "%dmin %02ds" % (m, seg)


class Rolavel(ttk.Frame):
    """Área com rolagem vertical onde os gráficos são empilhados."""

    def __init__(self, master):
        super().__init__(master)
        self.canvas = tk.Canvas(self, bg=BG, highlightthickness=0, bd=0)
        vs = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.corpo = ttk.Frame(self.canvas)
        self._win = self.canvas.create_window((0, 0), window=self.corpo,
                                              anchor="nw")
        self.canvas.configure(yscrollcommand=vs.set)
        self.canvas.pack(side="left", fill="both", expand=True)
        vs.pack(side="right", fill="y")
        self.corpo.bind("<Configure>", lambda _e: self.canvas.configure(
            scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(
            self._win, width=e.width))
        self.canvas.bind("<Enter>", lambda _e: self.canvas.bind_all(
            "<MouseWheel>", self._roda))
        self.canvas.bind("<Leave>", lambda _e: self.canvas.unbind_all("<MouseWheel>"))

    def _roda(self, ev):
        # Touchpad e roda de alta resolução mandam deltas menores que 120
        # (o Tk 9 repassa isso). Dividir direto dava 0 e a tela não rolava;
        # acumula o resto até completar um passo.
        self._resto_roda = getattr(self, "_resto_roda", 0) - ev.delta
        passos = int(self._resto_roda / 120)
        if passos:
            self._resto_roda -= passos * 120
            self.canvas.yview_scroll(passos, "units")

    def limpar(self):
        for w in self.corpo.winfo_children():
            w.destroy()

    # ---- blocos ---------------------------------------------------------
    def titulo(self, texto: str):
        f = ttk.Frame(self.corpo)
        f.pack(fill="x", pady=(20, 8))
        ttk.Label(f, text=texto, font=tema.ft(13)).pack(anchor="w")
        tk.Frame(f, bg=GRADE, height=1).pack(fill="x", pady=(4, 0))

    def nota(self, texto: str):
        ttk.Label(self.corpo, text=texto, foreground=MUTED,
                  wraplength=1000, justify="left").pack(anchor="w", pady=(2, 6))

    def grafico(self, widget, altura=240):
        widget.pack(fill="x", expand=False, pady=4)
        return widget

    def grade_graficos(self, fabricas, colunas=2):
        """Cria os widgets JÁ dentro do frame da grade.

        `fabricas` são funções que recebem o pai e devolvem o widget — os
        widgets precisam nascer com esse pai, senão o Tk recusa misturar
        grid com pack no mesmo container.
        """
        f = ttk.Frame(self.corpo)
        f.pack(fill="x", pady=4)
        widgets = []
        for i, fab in enumerate(fabricas):
            w = fab(f)
            w.grid(row=i // colunas, column=i % colunas, sticky="nsew",
                   padx=3, pady=3)
            widgets.append(w)
        for c in range(colunas):
            f.grid_columnconfigure(c, weight=1)
        return widgets

    def tabela(self, colunas: Sequence[str], linhas: Sequence[Sequence[str]],
               larguras: Optional[Sequence[int]] = None, altura: int = 10):
        tv = ttk.Treeview(self.corpo, columns=list(colunas), show="headings",
                          height=min(altura, max(3, len(linhas))))
        for i, c in enumerate(colunas):
            tv.heading(c, text=c)
            tv.column(c, width=(larguras[i] if larguras else 110), anchor="w")
        for ln in linhas:
            tv.insert("", "end", values=list(ln))
        tv.pack(fill="x", pady=(2, 8))
        return tv


# ---------------------------------------------------------------------------
# relatório da sessão
# ---------------------------------------------------------------------------
class PainelSessao(Rolavel):
    def mostrar(self, sessao: Optional[Session]):
        self.limpar()
        if sessao is None:
            ttk.Label(self.corpo, foreground=MUTED,
                      text="Nenhuma sessão carregada. Grave uma sessão ou abra "
                           "uma salva na aba Sessão.").pack(anchor="w", pady=20)
            return
        resumo = an.resumo_sessao(sessao)
        if not resumo.get("voltas"):
            ttk.Label(self.corpo, foreground=MUTED,
                      text="Nenhuma volta marcada para o relatório. Vá na aba "
                           "Sessão e inclua ao menos uma volta.").pack(
                anchor="w", pady=20)
            return

        # ---- cabeçalho ----
        pista = sessao.pista or sessao.pista_auto or "pista não identificada"
        auto = ""
        if sessao.pista_auto and not sessao.pista:
            auto = "  (detecção automática, %.0f%% de confiança)" % (
                sessao.pista_confianca * 100)
        cab = ttk.Frame(self.corpo)
        cab.pack(fill="x", pady=(4, 2))
        ttk.Label(cab, text="%s%s" % (pista, auto),
                  font=tema.ft(16)).pack(anchor="w")
        ttk.Label(cab, foreground=MUTED,
                  text="%s · %s%s · pneu %s · %s"
                       % (sessao.criada_em.strftime("%d/%m/%Y %H:%M"),
                          sessao.car_name or "carro não identificado",
                          (" (%s)" % sessao.car_category) if sessao.car_category else "",
                          ", ".join(sorted({v.pneu for v in sessao.voltas
                                            if v.pneu})) or "não informado",
                          "pacote %s" % (sessao.packet_type or "?"))).pack(anchor="w")

        # ---- números principais ----
        tiles = tc.Tiles(self.corpo, bg=PANEL)
        tiles.pack(fill="x", pady=(10, 4))
        tiles.definir([
            ("melhor", "Melhor volta", ms(resumo["melhor_ms"])),
            ("teorica", "Volta teórica", ms(resumo["teorica_ms"])),
            ("media", "Média", ms(resumo["media_ms"])),
            ("consist", "Consistência", tc.num(resumo["consistencia_ms"] / 1000, 3) + " s"),
            ("sessao", "Tempo de sessão", dur(sessao.duracao_total_ms)),
            ("provas", "Tempo em pista", dur(sessao.tempo_total_voltas_ms)),
            ("voltas", "Voltas no relatório", "%d de %d"
             % (resumo["voltas"], resumo["voltas_totais"])),
            ("vmax", "Velocidade máx.", tc.num(resumo["vel_max"]) + " km/h"),
            ("glat", "G lateral máx.", tc.num(resumo["acel_lat_max"] / 9.81, 2) + " G"),
            ("dist", "Distância", tc.num(resumo["distancia_total_m"] / 1000, 2) + " km"),
            ("fora", "Fora dos limites", str(resumo["amostras_fora"])),
            ("comb", "Combustível", tc.num(resumo["combustivel_total"], 1) + " L"),
        ])

        # voltas que o programa tirou sozinho: sem isso a volta some do
        # relatório e o piloto fica sem saber por quê
        auto_fora = [v for v in sessao.voltas
                     if ("incompleta" in v.flags or "largada" in v.flags)
                     and not v.incluida]
        if auto_fora:
            ordens = an.ordens_se_repetem(sessao.voltas)
            self.nota("Fora do relatório automaticamente: "
                      + "; ".join("%s (%s)"
                                  % (an.nome_volta(v, ordens),
                                     "largada: começou parada ou no grid"
                                     if "largada" in v.flags else
                                     "sem tempo válido do jogo"
                                     if v.tempo_ms <= 0 else
                                     "faltam %.1f s de telemetria"
                                     % (v.buraco_ms / 1000.0))
                                  for v in auto_fora)
                      + ". Gravação começada com o carro já andando costuma "
                        "produzir isso na primeira volta. Para analisar mesmo "
                        "assim, reinclua na aba Voltas.")

        # stints, composto estimado e paradas nos boxes
        stints = an.identificar_composto(sessao)
        if stints:
            self.titulo("Jogos de pneus")
            self.nota("Stints separados pela queda de temperatura (pneu novo "
                      "entra frio) e pelas paradas de box. O teto de aderência "
                      "vem das três melhores voltas de cada stint — medir "
                      "todas afunda o número com as voltas de aquecimento.")
            ln = []
            for st in stints:
                i = st["impressao"]
                rot = st["rotulado"] or "—"
                deg = ("ganhando ritmo" if i.get("aquecendo")
                       else "%+.3f G/volta" % i["degradacao_g_por_volta"])
                ln.append(["%d" % st["n"],
                           st.get("rotulo", ""),
                           str(st["n_voltas"]),
                           rot,
                           "%s (%.0f%%)" % (st["palpite"], st["confianca"] * 100),
                           tc.num(i["g_teto"], 2) + " G",
                           tc.num(i["temp_trabalho"], 0) + " °C",
                           deg])
            self.tabela(("#", "Voltas", "n", "Pneu informado", "Palpite",
                         "Teto", "Trabalho", "Degradação"), ln,
                        (36, 190, 40, 130, 190, 70, 80, 120), altura=8)
            base = stints[0].get("base", "")
            if base == "tabela genérica":
                self.nota("O palpite está usando a tabela genérica, que só "
                          "separa Comfort/Sports/Racing e não vale para carro "
                          "de corrida. Rotule o pneu de um stint em "
                          "\"Pneus / stints...\" para o programa aprender a "
                          "referência deste carro nesta pista.")

        comp = an.estimar_composto(sessao)
        boxes = an.detectar_boxes(sessao)
        ordens_b = an.ordens_se_repetem(sessao.voltas)
        if comp or boxes:
            linhas = []
            if comp and not stints:
                aviso = "" if comp["coerente"] else "  ← não bate com o informado"
                linhas.append("Aderência medida (G lateral sustentado %.2f G) sugere "
                              "pneu na faixa %s.%s"
                              % (comp["g_lateral_p98"], comp["faixa"], aviso))
            if boxes:
                linhas.append("Possíveis paradas nos boxes: "
                              + "; ".join("%s (%s)"
                                          % (an.nome_volta(b["lap"], ordens_b),
                                             ", ".join(b["sinais"]))
                                          for b in boxes[:4]))
            for t in linhas:
                self.nota(t)

        melhor = sessao.melhor_volta or sessao.voltas_incluidas[0]
        canais = ["speed_kmh", "throttle", "brake", "pos_x", "pos_z",
                  "sway", "off_track"]
        ref = an.reamostrar(melhor, canais, n=300)
        pontos = list(zip(ref["pos_x"], ref["pos_z"]))
        corr = _corredor_da_sessao(sessao)

        # ---- traçado ----
        self.titulo("Traçado")
        largura_txt = ""
        if corr and corr.get("mapa"):
            largura_txt = (" Largura média de %s m. %s"
                           % (tc.num(corr["largura_media"], 1),
                              mapa.resumo_texto(corr)))
        elif corr:
            largura_txt = (" Faixa com %d voltas, largura média de %s m."
                           % (corr["voltas_usadas"],
                              tc.num(corr["largura_media"], 1)))
            if (not corr.get("medido")
                    and max(corr["largura"]) - min(corr["largura"]) < 0.5):
                largura_txt += (" Suas voltas seguiram praticamente a mesma "
                                "linha, então a faixa mostrada é pouco mais que "
                                "a largura do carro.")
            largura_txt += " " + limites.resumo(corr)
        self.nota("Melhor volta (%s) sobre os limites da pista.%s"
                  % (an.nome_volta(melhor, an.ordens_se_repetem(sessao.voltas),
                                   curto=True), largura_txt))
        fora = [(ref["pos_x"][i], ref["pos_z"][i]) for i in range(len(pontos))
                if ref["off_track"][i] > 0.5]
        m1, m2 = self.grade_graficos([
            lambda pai: tc.MapaPista(pai, titulo="Velocidade", altura=380,
                                     unidade=" km/h"),
            lambda pai: tc.MapaPista(pai, titulo="Acelerador", altura=380,
                                     unidade="%"),
        ])
        m1.plotar(pontos, ref["speed_kmh"], tc.RAMPA_SEQ, corr, marcas=fora)
        m2.plotar(pontos, ref["throttle"], tc.RAMPA_SEQ, corr)

        # ---- térmica ----
        term = an.termica_por_ponto(sessao)
        evol = an.evolucao_temperatura(sessao)
        if term:
            self.titulo("Térmica dos pneus")
            t0, t1 = term["temp_min"], term["temp_max"]
            self.nota("Escala comum aos quatro mapas (%s a %s °C): dá para "
                      "comparar um pneu com o outro direto."
                      % (tc.num(t0), tc.num(t1)))
            mapas = self.grade_graficos([
                (lambda pai, rr=r: tc.MapaPista(pai, titulo=an.RODA_LABEL[rr],
                                                altura=300, unidade=" °C",
                                                casas=0))
                for r in an.RODAS])
            for mp, r in zip(mapas, an.RODAS):
                mp.plotar(term["tracado"], term["por_roda"][r], tc.RAMPA_DIV,
                          corr, faixa=(t0, t1))

            g = tc.GraficoLinhas(self.corpo, titulo="Temperatura por ponto da volta",
                                 rot_x="m", rot_y="°C", altura=250)
            self.grafico(g)
            g.plotar(term["grade"],
                     [(an.RODA_LABEL[r], tc.CORES_RODA[r], term["por_roda"][r])
                      for r in an.RODAS])

            g2 = tc.GraficoLinhas(self.corpo,
                                  titulo="Assimetria térmica ao longo da volta",
                                  rot_x="m", rot_y="°C", altura=220,
                                  linha_zero=True, casas=2)
            self.grafico(g2)
            g2.plotar(term["grade"],
                      [("Esquerda − direita", tc.SERIE[0], term["delta_lateral"]),
                       ("Dianteira − traseira", tc.SERIE[1],
                        term["delta_longitudinal"])])

        # ---- evolução mínima/máxima ----
        if evol and len(evol["voltas"]) > 1:
            self.titulo("Evolução da temperatura na sessão")
            tend = " · ".join("%s %+.1f °C" % (an.RODA_LABEL[r], evol["tendencia"][r])
                              for r in an.RODAS)
            self.nota("Da primeira à última volta do relatório: " + tend)
            fx = evol["faixa"]
            # números de volta repetidos: o eixo é a ordem na sessão
            rot_x = "volta da sessão" if evol.get("ordem") else "volta"
            fmt_v = ((lambda v: "%dª" % round(v)) if evol.get("ordem")
                     else (lambda v: "V%d" % round(v)))
            gmax = tc.GraficoLinhas(self.corpo, titulo="Temperatura MÁXIMA por volta",
                                    rot_x=rot_x, rot_y="°C", altura=230,
                                    faixa_y=fx, fmt_x=fmt_v)
            gmin = tc.GraficoLinhas(self.corpo, titulo="Temperatura MÍNIMA por volta",
                                    rot_x=rot_x, rot_y="°C", altura=230,
                                    faixa_y=fx, fmt_x=fmt_v)
            self.grafico(gmax)
            self.grafico(gmin)
            gmax.plotar(evol["voltas"],
                        [(an.RODA_LABEL[r], tc.CORES_RODA[r], evol["max_" + r])
                         for r in an.RODAS])
            gmin.plotar(evol["voltas"],
                        [(an.RODA_LABEL[r], tc.CORES_RODA[r], evol["min_" + r])
                         for r in an.RODAS])
            gamp = tc.GraficoLinhas(
                self.corpo, titulo="Amplitude dentro da volta (máx − mín)",
                rot_x=rot_x, rot_y="°C", altura=200,
                fmt_x=fmt_v)
            self.grafico(gamp)
            gamp.plotar(evol["voltas"],
                        [(an.RODA_LABEL[r], tc.CORES_RODA[r],
                          evol["amplitude_" + r]) for r in an.RODAS])

        # ---- volta a volta ----
        self.titulo("Volta a volta")
        linhas = []
        ordens = an.ordens_se_repetem(sessao.voltas)
        for v in sessao.voltas:
            st = an.estatisticas_volta(v)
            if not st:
                continue
            delta = "—"
            if v.incluida and not v.parcial and st["tempo_ms"] > 0 and resumo["melhor_ms"]:
                d = st["tempo_ms"] - resumo["melhor_ms"]
                delta = "—" if d == 0 else "+" + tc.num(d / 1000, 3)
            linhas.append([
                an.nome_volta(v, ordens, curto=True)
                + (" (parcial)" if v.parcial else ""),
                st["tempo_str"], delta, tc.num(st["vel_max"]),
                tc.num(st["vel_media"]), tc.num(st["acel_cheio_pct"], 0) + "%",
                tc.num(st["freio_pct"], 0) + "%", str(st["amostras_fora"] or "—"),
                " / ".join(tc.num(st["temp_%s_med" % r], 0) for r in an.RODAS),
                v.rotulo_flags() or "—",
                "sim" if v.incluida and not v.parcial else "não"])
        self.tabela(("Volta", "Tempo", "Delta", "Vel. máx", "Vel. média",
                     "Acel. cheio", "Freio", "Fora", "Pneus DE/DD/TE/TD",
                     "Marcações", "No relatório"), linhas,
                    (90, 90, 80, 80, 85, 85, 65, 55, 160, 150, 90), altura=14)

        # ---- setores ----
        setores = an.setores(melhor, 3)
        if setores:
            self.titulo("Setores")
            ln = []
            for i, s in enumerate(setores):
                mb = resumo["melhores_setores"][i] or 0
                dif = s["tempo_ms"] - mb
                ln.append(["Setor %d" % s["setor"],
                           tc.num(s["tempo_ms"] / 1000, 3) + " s",
                           tc.num(mb / 1000, 3) + " s",
                           "—" if dif == 0 else "+" + tc.num(dif / 1000, 3),
                           tc.num(s["vel_media"]) + " km/h"])
            self.tabela(("Setor", "Melhor volta", "Melhor da sessão",
                         "Diferença", "Vel. média"), ln, (90, 110, 130, 90, 100))
            self.nota("A volta teórica soma o melhor tempo de cada setor entre "
                      "as voltas do relatório.")




# ---------------------------------------------------------------------------
# relatório de uma volta
# ---------------------------------------------------------------------------
def barra_zoom(pai, sinc: tc.Sincronia) -> ttk.Frame:
    """Os controles do zoom dos gráficos ligados a `sinc`: −, o zoom atual,
    +, "Volta inteira", e a dica dos atalhos do mouse."""
    f = ttk.Frame(pai)
    f.pack(fill="x", pady=(0, 4))
    ttk.Button(f, text="−", width=3, command=lambda: sinc.zoom(1 / 1.5)).pack(side="left")
    lbl = ttk.Label(f, text="100%", width=6, anchor="center")
    lbl.pack(side="left", padx=4)
    ttk.Button(f, text="+", width=3, command=lambda: sinc.zoom(1.5)).pack(side="left")
    ttk.Button(f, text="Volta inteira", command=sinc.tudo).pack(side="left",
                                                               padx=(8, 0))
    ttk.Label(f, foreground=MUTED,
              text="Ctrl + roda amplia no ponto do mouse · arraste para escolher "
                   "um trecho · Shift + roda anda · duplo clique volta").pack(
        side="left", padx=(12, 0))
    sinc.ao_mudar(lambda pct: lbl.configure(text="%d%%" % pct))
    return f


def cores_pedais(acelerador: Sequence[float], freio: Sequence[float]) -> List[str]:
    """A cor de cada ponto pelo pedal: freio (mesmo com acelerador junto),
    acelerador, ou nenhum — as cores dos pedais nos gráficos."""
    return [tc.SERIE[1] if b > 5 else (tc.SERIE[2] if a > 5 else tc.TINTA)
            for a, b in zip(acelerador, freio)]


LEGENDA_PEDAIS = [(tc.SERIE[2], "acelerador"), (tc.SERIE[1], "freio"),
                  (tc.TINTA, "sem pedal")]


class PainelVoltas(ttk.Frame):
    """Escolhe uma volta e mostra o detalhe só dela.

    À esquerda, fixo, o mapa da volta: segue o cursor dos gráficos de canais,
    todos ligados por uma `Sincronia` (mesmo trecho, mesmo cursor, zoom
    junto). À direita, rolando, os números, os canais e o resto. Os canais
    usam as amostras como vieram (60 por segundo, ~1 por metro), não a volta
    reamostrada em 320 pontos: com zoom, é a resolução que importa.
    """

    LARGURA_MAPA = 360

    def __init__(self, master):
        super().__init__(master)
        topo = ttk.Frame(self)
        topo.pack(fill="x", pady=(0, 6))
        ttk.Label(topo, text="Volta:").pack(side="left")
        self.var_volta = tk.StringVar()
        self.cb = ttk.Combobox(topo, textvariable=self.var_volta, width=34,
                               state="readonly")
        self.cb.pack(side="left", padx=(6, 12))
        self.cb.bind("<<ComboboxSelected>>", lambda _e: self._desenhar())
        self.lbl = ttk.Label(topo, foreground=MUTED, text="")
        self.lbl.pack(side="left")

        corpo = ttk.Panedwindow(self, orient="horizontal")
        corpo.pack(fill="both", expand=True)
        lado = ttk.Frame(corpo, padding=(0, 0, 10, 0))
        ttk.Label(lado, text="Traçado da volta", font=tema.ft(13)).pack(
            anchor="w", pady=(2, 6))
        barra = ttk.Frame(lado)
        barra.pack(fill="x", pady=(0, 6))
        self.btn_inteira = ttk.Button(barra, text="Pista inteira",
                                      command=lambda: self._modo_mapa(False))
        self.btn_inteira.pack(side="left")
        self.btn_seguir = ttk.Button(barra, text="Seguir o carro",
                                     command=lambda: self._modo_mapa(True))
        self.btn_seguir.pack(side="left", padx=(6, 0))
        ttk.Button(barra, text="+", width=3,
                   command=lambda: self._zoom_mapa(1.5)).pack(side="right")
        ttk.Button(barra, text="−", width=3,
                   command=lambda: self._zoom_mapa(1 / 1.5)).pack(side="right",
                                                                   padx=(6, 4))
        cor = ttk.Frame(lado)
        cor.pack(fill="x", pady=(0, 6))
        ttk.Label(cor, text="Cor da linha:").pack(side="left")
        self.var_cor = tk.StringVar(value="Pedais")
        cb_cor = ttk.Combobox(cor, textvariable=self.var_cor, width=12,
                              state="readonly", values=["Pedais", "Velocidade"])
        cb_cor.pack(side="left", padx=(6, 0))
        cb_cor.bind("<<ComboboxSelected>>", lambda _e: self._plotar_mapa())
        self.mapa = tc.MapaPista(lado, altura=420, unidade=" km/h")
        self.mapa.configure(width=self.LARGURA_MAPA)
        self.mapa.pack(fill="both", expand=True)
        ttk.Label(lado, foreground=MUTED, wraplength=self.LARGURA_MAPA,
                  justify="left",
                  text="Passe o mouse nos gráficos: o mapa mostra onde o carro "
                       "estava e para onde apontava. No mapa: roda = zoom no "
                       "ponto do mouse; botão do meio (roda apertada) arrasta a "
                       "pista e solta o mapa do carro (\"Seguir o carro\" volta "
                       "a centrar). Solto ou na pista inteira, o mouse no "
                       "traçado move o cursor dos gráficos. Círculos vermelhos: "
                       "2 ou mais pneus fora do asfalto e da zebra."
                  ).pack(anchor="w", pady=(6, 0))
        self.area = Rolavel(corpo)
        corpo.add(lado, weight=0)
        corpo.add(self.area, weight=1)
        self.sessao: Optional[Session] = None
        self._voltas: List[Any] = []
        self.sinc = tc.Sincronia()
        self.mapa.ligar(self.sinc)
        self._mapa_dados: Optional[Tuple[Dict[str, List[float]], Any]] = None
        self._corr: Optional[Tuple[int, Any]] = None
        self.mapa.ao_mudar_modo = self._botoes_modo
        self._modo_mapa(False)

    # ---- mapa ----------------------------------------------------------------
    def _botoes_modo(self, modo: str) -> None:
        """Destaca o botão do modo do mapa; com a vista solta, nenhum."""
        self.btn_seguir.configure(style="Accent.TButton" if modo == "seguir"
                                  else "TButton")
        self.btn_inteira.configure(style="Accent.TButton" if modo == "inteira"
                                   else "TButton")

    def _modo_mapa(self, seguir: bool) -> None:
        self.mapa.seguir(seguir)
        self._botoes_modo(self.mapa.modo)

    def _zoom_mapa(self, fator: float) -> None:
        self.mapa.ampliar_mapa(fator)          # o mapa avisa se mudou o modo

    def _corredor(self):
        """O corredor da sessão, calculado uma vez por sessão (trocar de
        volta não muda a pista). Na estimativa sem mapa acumulado, um ponto a
        cada ~2 m — com o mapa seguindo o carro de perto, 260 pontos numa
        volta de 4 km davam bordas em retas de 15 m."""
        if self.sessao is None:
            return None
        if self._corr is None or self._corr[0] != id(self.sessao):
            voltas = self.sessao.voltas_incluidas or self.sessao.voltas
            total = max((v.distancia_m for v in voltas), default=0.0)
            n = max(260, min(2500, int(total / 2)))
            self._corr = (id(self.sessao), _corredor_da_sessao(self.sessao, n=n))
        return self._corr[1]

    def _plotar_mapa(self) -> None:
        if not self._mapa_dados:
            self.mapa.plotar([], [])
            return
        b, corr = self._mapa_dados
        pontos = list(zip(b["pos_x"], b["pos_z"]))
        # uma marca a cada 5 m de pneu fora (amostra a amostra, um trecho
        # fora daria dezenas de círculos empilhados)
        fora, ultima = [], -1e9
        for k, d_ in enumerate(b["dist_m"]):
            if b["off_track"][k] > 0.5 and d_ - ultima >= 5.0:
                fora.append(pontos[k])
                ultima = d_
        if self.var_cor.get() == "Velocidade":
            self.mapa.plotar(pontos, b["speed_kmh"], tc.RAMPA_SEQ, corr,
                             marcas=fora, dist=b["dist_m"])
        else:
            self.mapa.plotar(pontos, b["speed_kmh"], corredor=corr, marcas=fora,
                             dist=b["dist_m"],
                             cores=cores_pedais(b["throttle"], b["brake"]),
                             legenda=LEGENDA_PEDAIS)

    def mostrar(self, sessao: Optional[Session]):
        self.sessao = sessao
        self.area.limpar()
        self._corr = None
        self._voltas = [v for v in (sessao.voltas if sessao else []) if v.amostras]
        if not self._voltas:
            self.cb.configure(values=[])
            self.var_volta.set("")
            self._mapa_dados = None
            self._plotar_mapa()
            ttk.Label(self.area.corpo, foreground=MUTED,
                      text="Nenhuma volta carregada.").pack(anchor="w", pady=20)
            return
        ordens = an.ordens_se_repetem(sessao.voltas)
        rotulos = ["%s — %s%s" % (an.nome_volta(v, ordens, curto=True),
                                  v.tempo_str(), "  (parcial)" if v.parcial else "")
                   for v in self._voltas]
        self.cb.configure(values=rotulos)
        melhor = sessao.melhor_volta
        idx = self._voltas.index(melhor) if melhor in self._voltas else 0
        self.cb.current(idx)
        self._desenhar()

    def _desenhar(self):
        if not self._voltas:
            return
        i = self.cb.current()
        if i < 0:
            i = 0
        v = self._voltas[i]
        st = an.estatisticas_volta(v)
        met = an.metricas_volta(v)
        self.area.limpar()
        melhor = self.sessao.melhor_volta if self.sessao else None
        if melhor and melhor is not v and melhor.duracao_ms > 0:
            d = (v.duracao_ms - melhor.duracao_ms) / 1000.0
            self.lbl.configure(text="%+.3f s em relação à melhor volta (%s)"
                                    % (d, an.nome_volta(
                                        melhor, an.ordens_se_repetem(self.sessao.voltas),
                                        curto=True)))
        else:
            self.lbl.configure(text="esta é a melhor volta da sessão"
                                    if melhor is v else "")

        tiles = tc.Tiles(self.area.corpo, bg=PANEL)
        tiles.pack(fill="x", pady=(4, 6))
        tiles.definir([
            ("t", "Tempo", st["tempo_str"]),
            ("d", "Distância", tc.num(st["distancia_m"], 0) + " m"),
            ("vmax", "Vel. máxima", tc.num(st["vel_max"]) + " km/h"),
            ("vmed", "Vel. média", tc.num(st["vel_media"]) + " km/h"),
            ("vcur", "Vel. média em curva",
             tc.num(met["vel_media_curvas"]) + " km/h"),
            ("acel", "Acelerador cheio", tc.num(st["acel_cheio_pct"], 0) + "%"),
            ("freio", "Tempo de freio", tc.num(met["tempo_freio_s"], 1) + " s"),
            ("coast", "Coasting", tc.num(met["tempo_coasting_s"], 1) + " s"),
            ("glat", "G lateral", tc.num(met["g_lat_max"], 2) + " G"),
            ("gfre", "G frenagem", tc.num(met["g_lon_frenagem"], 2) + " G"),
            ("gcomb", "G combinado", tc.num(met["g_combinado_max"], 2) + " G"),
            ("marchas", "Trocas de marcha", str(met["trocas_marcha"])),
        ])

        # As amostras como vieram, não reamostradas: com zoom, ~1 ponto por
        # metro mostra o pedal que 320 pontos por volta alisavam.
        canais = ["dist_m", "speed_kmh", "throttle", "brake", "pos_x", "pos_z",
                  "sway", "rpm", "off_track"] + ["tyre_temp_" + r for r in an.RODAS]
        d = {c: v.canal(c) for c in canais}
        dist = d["dist_m"]
        # gráficos novos, sincronia nova (a de antes ficava com os mortos)
        self.mapa.ligar(None)
        self.sinc = tc.Sincronia()
        self.mapa.ligar(self.sinc)
        self._mapa_dados = (d, self._corredor())
        self._plotar_mapa()

        self.area.titulo("Canais")
        barra_zoom(self.area.corpo, self.sinc)
        s = self.sinc
        g1 = tc.GraficoLinhas(self.area.corpo, titulo="Velocidade", rot_x="m",
                              rot_y="km/h", casas=0, altura=210, sincronia=s)
        self.area.grafico(g1)
        g1.plotar(dist, [("Velocidade", tc.SERIE[0], d["speed_kmh"])])

        g2 = tc.GraficoLinhas(self.area.corpo, titulo="Pedais", rot_x="m",
                              rot_y="%", casas=0, altura=200, faixa_y=(0, 100),
                              sincronia=s)
        self.area.grafico(g2)
        g2.plotar(dist, [("Acelerador", tc.SERIE[2], d["throttle"]),
                         ("Freio", tc.SERIE[1], d["brake"])])

        g3 = tc.GraficoLinhas(self.area.corpo, titulo="Aceleração lateral",
                              rot_x="m", rot_y="m/s²", altura=180,
                              linha_zero=True, sincronia=s)
        self.area.grafico(g3)
        g3.plotar(dist, [("Lateral", tc.SERIE[0], d["sway"])])

        g4 = tc.GraficoLinhas(self.area.corpo, titulo="Rotação e marcha",
                              rot_x="m", rot_y="rpm", casas=0, altura=180,
                              sincronia=s)
        self.area.grafico(g4)
        g4.plotar(dist, [("RPM", tc.SERIE[3], d["rpm"])])

        g5 = tc.GraficoLinhas(self.area.corpo,
                              titulo="Temperatura dos pneus nesta volta",
                              rot_x="m", rot_y="°C", altura=210, sincronia=s)
        self.area.grafico(g5)
        g5.plotar(dist, [(an.RODA_LABEL[r], tc.CORES_RODA[r],
                          d["tyre_temp_" + r]) for r in an.RODAS])

        # ---- diagrama G-G e balanço: o par que diz se o carro está no
        # limite e se está girando de menos ou de mais ----
        gg = an.diagrama_gg(v)
        bal = an.balanco_direcao(v)
        if gg.get("pontos"):
            self.area.titulo("Aderência e balanço")
            self.area.nota(
                "Envelope %.2f G · lateral esq/dir %.2f/%.2f G · frenagem "
                "%.2f G · aceleração %.2f G. Círculo usado em %.0f%% das "
                "direções — buraco na borda é aderência que sobrou."
                % (gg["envelope_g"], gg["g_lat_esq"], gg["g_lat_dir"],
                   gg["g_frenagem"], gg["g_aceleracao"], gg["uso_circulo_pct"]))
            dgg = tc.DiagramaGG(self.area.corpo,
                                titulo="Círculo de aderência (cor = velocidade)",
                                altura=340)
            self.area.grafico(dgg)
            dgg.plotar(gg["pontos"], gg["envelope_g"],
                       "%d pontos" % len(gg["pontos"]))

        if bal.get("pontos"):
            self.area.nota(
                "Balanço: %.0f%% sub-esterço, %.0f%% neutro, %.0f%% "
                "sobre-esterço — tendência %s (%+.2f °/s). Positivo é o carro "
                "girando mais que a curva que descreve."
                % (bal["sub_pct"], bal["neutro_pct"], bal["sobre_pct"],
                   bal["tendencia"], bal["balanco_medio"]))
            gb = tc.GraficoLinhas(self.area.corpo,
                                  titulo="Sub (–) / sobre-esterço (+)",
                                  rot_x="m", rot_y="°/s", altura=200,
                                  linha_zero=True, sincronia=self.sinc)
            self.area.grafico(gb)
            gb.plotar([d_ for d_, _g in bal["pontos"]],
                      [("Balanço", tc.SERIE[1], [g for _d, g in bal["pontos"]])])

        # ---- uso do motor ----
        mot = an.uso_motor(v)
        if mot.get("faixas_pct"):
            self.area.titulo("Motor e transmissão")
            self.area.nota(
                "Rotação máxima %.0f rpm, %.0f%% do tempo acima de 90%% dela. "
                "Marcha que nunca sobe de rotação está longa; marcha presa no "
                "topo está curta."
                % (mot["rpm_max"], mot["pct_acima_90"]))
            larg = mot["faixa_largura"]
            ini = mot["faixa_inicio"]
            rots = ["%.1f" % ((ini + (i + 0.5) * larg) / 1000.0)
                    for i in range(len(mot["faixas_pct"]))]
            hg = tc.Histograma(self.area.corpo,
                               titulo="Tempo por faixa de rotação",
                               rot_x="mil rpm", altura=200, cor=tc.SERIE[3])
            self.area.grafico(hg)
            hg.plotar(rots, mot["faixas_pct"])
            ln = [[("%dª" % g), tc.num(dd["pct"], 1) + "%",
                   tc.num(dd["tempo_s"], 1) + " s",
                   tc.num(dd["rpm_min"], 0), tc.num(dd["rpm_max"], 0),
                   tc.num(dd["vel_max"], 1) + " km/h"]
                  for g, dd in mot["por_marcha"].items()]
            self.area.tabela(("Marcha", "% do tempo", "Tempo", "RPM mín",
                              "RPM máx", "Vel. máxima"), ln,
                             (70, 90, 80, 80, 80, 100), altura=8)

        # ---- micro-setores ----
        micro = an.microsetores(v)
        if micro:
            self.area.titulo("Micro-setores")
            self.area.nota(
                "Um trecho por curva, em vez de três fatias de distância "
                "igual: é assim que dá para ver em qual curva o tempo foi "
                "embora.")
            ln = [[str(m_["n"]), m_["lado"],
                   "%.0f–%.0f m" % (m_["dist_inicio"], m_["dist_fim"]),
                   tc.num(m_["tempo_ms"] / 1000, 3) + " s",
                   tc.num(m_["vel_entrada"], 0),
                   tc.num(m_["vel_min"], 0),
                   tc.num(m_["vel_saida"], 0),
                   tc.num(m_["lat_max"] / 9.81, 2) + " G"] for m_ in micro]
            self.area.tabela(("#", "Tipo", "Trecho", "Tempo", "Entrada",
                              "Mínima", "Saída", "G lat."), ln,
                             (40, 80, 130, 90, 75, 75, 75, 75), altura=14)

        if met["zonas_freio"]:
            self.area.titulo("Zonas de frenagem")
            ln = []
            for k, z in enumerate(met["zonas_freio"], 1):
                ln.append([str(k), tc.num(z["dist_inicio"], 0) + " m",
                           tc.num(z["vel_entrada"]) + " km/h",
                           tc.num(z["vel_saida"]) + " km/h",
                           tc.num(z["vel_entrada"] - z["vel_saida"]) + " km/h",
                           tc.num(z["duracao_s"], 2) + " s",
                           tc.num(abs(z["desaceleracao_max"]) / 9.81, 2) + " G"])
            self.area.tabela(("#", "Começa em", "Entrada", "Saída", "Redução",
                              "Duração", "Desaceleração"), ln,
                             (40, 100, 100, 100, 100, 90, 110))

        curvas = an.detectar_curvas(v)
        if curvas:
            self.area.titulo("Curvas")
            ln = []
            for c in curvas:
                ln.append(["C%d" % c["n"], c["lado"],
                           tc.num(c["vel_entrada"]), tc.num(c["vel_apex"]),
                           tc.num(c["vel_saida"]),
                           tc.num(c["vel_saida"] - c["vel_apex"]),
                           tc.num(c["lat_max"] / 9.81, 2) + " G",
                           tc.num(c["dist_apex"], 0) + " m"])
            self.area.tabela(("Curva", "Lado", "Entrada", "Ápice", "Saída",
                              "Ganho", "Lateral", "Ápice em"), ln,
                             (60, 80, 80, 80, 80, 80, 80, 90))


# ---------------------------------------------------------------------------
# comparação entre duas sessões
# ---------------------------------------------------------------------------
class PainelComparar(ttk.Frame):
    """Compara duas VOLTAS — da mesma sessão ou de sessões diferentes."""

    def __init__(self, master, listar_sessoes, carregar_sessao):
        super().__init__(master)
        self._listar = listar_sessoes
        self._carregar = carregar_sessao
        self._cache: Dict[str, Session] = {}
        self.sA: Optional[Session] = None
        self.sB: Optional[Session] = None
        self.vA = None
        self.vB = None

        topo = ttk.Frame(self)
        topo.pack(fill="x", pady=(0, 4))
        ttk.Label(topo, text="A — sessão:").grid(row=0, column=0, sticky="w")
        self.cb_sa = ttk.Combobox(topo, width=46, state="readonly")
        self.cb_sa.grid(row=0, column=1, padx=(6, 8))
        self.cb_sa.bind("<<ComboboxSelected>>", lambda _e: self._sessao_a())
        ttk.Label(topo, text="volta:").grid(row=0, column=2, sticky="w")
        self.cb_va = ttk.Combobox(topo, width=24, state="readonly")
        self.cb_va.grid(row=0, column=3, padx=(6, 0))
        self.cb_va.bind("<<ComboboxSelected>>", lambda _e: self._desenhar())

        ttk.Label(topo, text="B — sessão:").grid(row=1, column=0, sticky="w", pady=(4, 0))
        self.cb_sb = ttk.Combobox(topo, width=46, state="readonly")
        self.cb_sb.grid(row=1, column=1, padx=(6, 8), pady=(4, 0))
        self.cb_sb.bind("<<ComboboxSelected>>", lambda _e: self._sessao_b())
        ttk.Label(topo, text="volta:").grid(row=1, column=2, sticky="w", pady=(4, 0))
        self.cb_vb = ttk.Combobox(topo, width=24, state="readonly")
        self.cb_vb.grid(row=1, column=3, padx=(6, 0), pady=(4, 0))
        self.cb_vb.bind("<<ComboboxSelected>>", lambda _e: self._desenhar())
        ttk.Button(topo, text="Atualizar lista",
                   command=self.recarregar).grid(row=0, column=4, rowspan=2,
                                                 padx=(10, 0))

        barra = ttk.Frame(self)
        barra.pack(fill="x", pady=(4, 4))
        self.var_ia = tk.BooleanVar(value=False)
        ttk.Checkbutton(barra, text="Comentário e análise da IA",
                        variable=self.var_ia,
                        command=self._alternar_ia).pack(side="left")
        self.cb_ia = ttk.Combobox(barra, width=26, state="readonly")
        self.cb_ia.pack(side="left", padx=(8, 0))
        self.cb_ia.bind("<<ComboboxSelected>>", lambda _e: self._alternar_ia())
        self._backends_ia: List[str] = []
        self.var_prof = tk.BooleanVar(value=False)
        self.chk_prof = ttk.Checkbutton(barra, text="aprofundada",
                                        variable=self.var_prof,
                                        state="disabled")
        self.chk_prof.pack(side="left", padx=(8, 0))
        self.ent_pergunta = ttk.Entry(barra, width=36)
        self.ent_pergunta.pack(side="left", padx=(10, 6))
        self.btn_ia = ttk.Button(barra, text="Analisar", command=self._pedir_ia,
                                 state="disabled")
        self.btn_ia.pack(side="left")
        self.lbl_ia = ttk.Label(barra, foreground=MUTED, text="")
        self.lbl_ia.pack(side="left", padx=(10, 0))

        self.lbl = ttk.Label(self, foreground=MUTED, text="")
        self.lbl.pack(anchor="w")
        self.area = Rolavel(self)
        self.area.pack(fill="both", expand=True)
        self._itens: List[Dict[str, Any]] = []
        self._itens_b: List[Dict[str, Any]] = []
        self._voltas_a: List[Any] = []
        self._voltas_b: List[Any] = []
        self._texto_ia = ""
        self.recarregar()

    # ---- listas ---------------------------------------------------------
    def recarregar(self):
        self._itens = self._listar()
        self.cb_sa.configure(values=[self._rotulo(s) for s in self._itens])
        self.cb_sb.configure(values=[])
        self.lbl.configure(text="%d sessões gravadas. Escolha a sessão e a volta A."
                                % len(self._itens))

    @staticmethod
    def _rotulo(s: Dict[str, Any]) -> str:
        return "%s · %s · %s · %d voltas" % (
            (s.get("criada_em") or "")[:16].replace("T", " "),
            s.get("pista") or "sem pista", s.get("car_name") or "?",
            s.get("voltas", 0))

    def _obter(self, caminho: str) -> Session:
        if caminho not in self._cache:
            self._cache[caminho] = self._carregar(caminho)
        return self._cache[caminho]

    @staticmethod
    def _rot_volta(v, ordens=None) -> str:
        marca = (" [%s]" % v.rotulo_flags()) if v.flags else ""
        return "%s — %s%s%s" % (an.nome_volta(v, ordens, curto=True), v.tempo_str(),
                                "  (parcial)" if v.parcial else "", marca)

    def _sessao_a(self):
        i = self.cb_sa.current()
        if i < 0:
            return
        self.sA = self._obter(self._itens[i]["caminho"])
        self._voltas_a = [v for v in self.sA.voltas if v.amostras]
        ordens = an.ordens_se_repetem(self.sA.voltas)
        self.cb_va.configure(values=[self._rot_volta(v, ordens) for v in self._voltas_a])
        melhor = self.sA.melhor_volta
        self.cb_va.current(self._voltas_a.index(melhor)
                           if melhor in self._voltas_a else 0)

        # a sessão B pode ser a MESMA (comparar voltas da mesma sessão)
        pista = (self.sA.pista or self.sA.pista_auto or "").strip().lower()
        self._itens_b = [s for s in self._itens
                         if not pista or not (s.get("pista") or "").strip()
                         or (s.get("pista") or "").strip().lower() == pista]
        self.cb_sb.configure(values=[self._rotulo(s) for s in self._itens_b])
        if self._itens_b:
            atual = self._itens[i]["caminho"]
            idx = next((k for k, s in enumerate(self._itens_b)
                        if s["caminho"] == atual), 0)
            self.cb_sb.current(idx)
            self._sessao_b()
        self.lbl.configure(
            text="A: %s · %s%s — %d sessões na mesma pista disponíveis para B"
                 % (self.sA.pista or self.sA.pista_auto or "pista ?",
                    self.sA.car_name or "?",
                    (" (%s)" % self.sA.car_category) if self.sA.car_category else "",
                    len(self._itens_b)))

    def _sessao_b(self):
        i = self.cb_sb.current()
        if i < 0 or i >= len(self._itens_b):
            return
        self.sB = self._obter(self._itens_b[i]["caminho"])
        self._voltas_b = [v for v in self.sB.voltas if v.amostras]
        ordens = an.ordens_se_repetem(self.sB.voltas)
        self.cb_vb.configure(values=[self._rot_volta(v, ordens) for v in self._voltas_b])
        # se for a mesma sessão, sugere a segunda melhor volta
        alvo = self.sB.melhor_volta
        if self.sB is self.sA and self.cb_va.current() >= 0:
            va = self._voltas_a[self.cb_va.current()]
            candidatas = [v for v in self.sB.voltas_incluidas if v is not va]
            alvo = min(candidatas, key=lambda v: v.duracao_ms) if candidatas else alvo
        self.cb_vb.current(self._voltas_b.index(alvo)
                           if alvo in self._voltas_b else 0)
        self._desenhar()

    # ---- IA -------------------------------------------------------------
    ROTULO_IA = {ai.ASSINATURA: "assinatura (não cobra)",
                 ai.API: "API (cobra por token)"}

    def _alternar_ia(self):
        if not self.var_ia.get():
            self.btn_ia.configure(state="disabled")
            self.cb_ia.configure(state="disabled")
            self.chk_prof.configure(state="disabled")
            self.lbl_ia.configure(text="")
            return
        # só oferece os caminhos que realmente dão para usar agora
        disp = [(b, m) for b, ok, m in ai.backends() if ok]
        self._backends_ia = [b for b, _ in disp]
        self.cb_ia.configure(values=[self.ROTULO_IA.get(b, b) for b, _ in disp],
                             state="readonly" if len(disp) > 1 else "disabled")
        if disp and self.cb_ia.current() < 0:
            self.cb_ia.current(0)          # assinatura vem primeiro em backends()
        if not disp:
            motivos = "; ".join(m for _b, _ok, m in ai.backends())
            self.btn_ia.configure(state="disabled")
            self.lbl_ia.configure(text=motivos, foreground=tema.ERRO)
            return
        self.btn_ia.configure(state="normal")
        self.chk_prof.configure(state="normal")
        i = max(self.cb_ia.current(), 0)
        self.lbl_ia.configure(text=disp[i][1], foreground=MUTED)

    def _backend_ia(self) -> str:
        i = self.cb_ia.current()
        if 0 <= i < len(self._backends_ia):
            return self._backends_ia[i]
        return ""

    def _pedir_ia(self):
        if not (self.vA and self.vB):
            return
        self.btn_ia.configure(state="disabled")
        profundo = bool(self.var_prof.get())
        self.lbl_ia.configure(
            text=("analisando... (~3 min, mais se a cota estiver apertada)"
                  if profundo else
                  "analisando... (~25 s, mais se a cota estiver apertada)"),
            foreground=MUTED)
        pergunta = self.ent_pergunta.get()
        backend = self._backend_ia()
        vA, sA, vB, sB = self.vA, self.sA, self.vB, self.sB

        def trabalho():
            try:
                texto = ai.analisar(vA, sA, vB, sB, pergunta, backend=backend,
                                    profundo=profundo)
            except ai.IAIndisponivel as exc:
                _reg.warning("IA indisponivel (%s): %s", backend, exc)
                texto = "IA indisponível: %s" % exc
            except Exception as exc:
                _reg.exception("falha na analise por IA (%s)", backend)
                texto = "Falha na análise: %s: %s" % (type(exc).__name__, exc)
            self.after(0, lambda: self._mostrar_ia(texto))

        threading.Thread(target=trabalho, daemon=True).start()

    def _mostrar_ia(self, texto: str):
        self._texto_ia = texto
        self.btn_ia.configure(state="normal")
        self.lbl_ia.configure(text="")
        self._desenhar()

    # ---- desenho --------------------------------------------------------
    def _desenhar(self):
        self.area.limpar()
        ia = self.cb_va.current()
        ib = self.cb_vb.current()
        if not (self.sA and 0 <= ia < len(self._voltas_a)):
            ttk.Label(self.area.corpo, foreground=MUTED,
                      text="Escolha a sessão e a volta A.").pack(anchor="w", pady=20)
            return
        self.vA = self._voltas_a[ia]
        self.vB = (self._voltas_b[ib]
                   if self.sB and 0 <= ib < len(self._voltas_b) else None)
        if self.vB is None:
            ttk.Label(self.area.corpo, foreground=MUTED,
                      text="Escolha a volta B.").pack(anchor="w", pady=20)
            return
        if self.vA is self.vB:
            ttk.Label(self.area.corpo, foreground=MUTED,
                      text="A e B são a mesma volta — escolha outra em B."
                      ).pack(anchor="w", pady=20)
            return

        vA, vB = self.vA, self.vB
        stA, stB = an.estatisticas_volta(vA), an.estatisticas_volta(vB)
        metA, metB = an.metricas_volta(vA), an.metricas_volta(vB)
        dif = (vA.duracao_ms - vB.duracao_ms) / 1000.0

        cab = ttk.Frame(self.area.corpo)
        cab.pack(fill="x", pady=(2, 6))
        ttk.Label(cab, font=tema.ft(14),
                  text="A: %s %s  ×  B: %s %s   (%+.3f s)"
                       % (an.nome_volta(vA, an.ordens_se_repetem(self.sA.voltas), curto=True),
                          vA.tempo_str(),
                          an.nome_volta(vB, an.ordens_se_repetem(self.sB.voltas), curto=True),
                          vB.tempo_str(), dif)).pack(anchor="w")
        origem = "mesma sessão" if self.sA is self.sB else "sessões diferentes"
        marcas = []
        if vA.flags:
            marcas.append("A: " + vA.rotulo_flags())
        if vB.flags:
            marcas.append("B: " + vB.rotulo_flags())
        ttk.Label(cab, foreground=MUTED,
                  text="%s · %s%s" % (origem, self.sA.car_name or "?",
                                      ("  ·  " + " / ".join(marcas)) if marcas else "")
                  ).pack(anchor="w")

        # ---- IA ----
        if self.var_ia.get() and self._texto_ia:
            self.area.titulo("Análise da IA")
            quadro = tk.Frame(self.area.corpo, bg=PANEL, highlightbackground=GRADE,
                              highlightthickness=1)
            quadro.pack(fill="x", pady=(0, 6))
            tk.Label(quadro, text=self._texto_ia, bg=PANEL, fg=FG,
                     justify="left", anchor="w", wraplength=980,
                     font=tema.f(10), padx=12, pady=10).pack(fill="x")

        # ---- números ----
        tiles = tc.Tiles(self.area.corpo, bg=PANEL)
        tiles.pack(fill="x", pady=(4, 6))
        def d(a, b, casas=1, un=""):
            return "%s / %s%s" % (tc.num(a, casas), tc.num(b, casas), un)
        tiles.definir([
            ("t", "Tempo A / B", "%s / %s" % (vA.tempo_str(), vB.tempo_str())),
            ("dif", "Diferença", "%+.3f s" % dif),
            ("vmax", "Vel. máx A / B", d(stA["vel_max"], stB["vel_max"])),
            ("vmed", "Vel. média", d(stA["vel_media"], stB["vel_media"])),
            ("vcur", "Vel. em curva", d(metA["vel_media_curvas"],
                                        metB["vel_media_curvas"])),
            ("acel", "Acel. cheio", d(stA["acel_cheio_pct"],
                                      stB["acel_cheio_pct"], 0, "%")),
            ("freio", "Tempo freando", d(metA["tempo_freio_s"],
                                         metB["tempo_freio_s"], 1, " s")),
            ("coast", "Sem pedal", d(metA["tempo_coasting_s"],
                                     metB["tempo_coasting_s"], 1, " s")),
            ("glat", "G lateral", d(metA["g_lat_max"], metB["g_lat_max"], 2)),
            ("gfre", "G frenagem", d(metA["g_lon_frenagem"],
                                     metB["g_lon_frenagem"], 2)),
            ("marchas", "Trocas marcha", "%d / %d" % (metA["trocas_marcha"],
                                                      metB["trocas_marcha"])),
            ("fora", "Fora dos limites", "%d / %d" % (stA["amostras_fora"],
                                                      stB["amostras_fora"])),
        ])

        # ---- setores ----
        setA, setB = an.setores(vA, 3), an.setores(vB, 3)
        if len(setA) == len(setB) == 3:
            self.area.titulo("Setores")
            ln = []
            for i in range(3):
                da = setA[i]["tempo_ms"] / 1000.0
                db = setB[i]["tempo_ms"] / 1000.0
                ln.append(["Setor %d" % (i + 1), tc.num(da, 3) + " s",
                           tc.num(db, 3) + " s", "%+.3f s" % (da - db),
                           tc.num(setA[i]["vel_media"]) + " / " +
                           tc.num(setB[i]["vel_media"]) + " km/h"])
            self.area.tabela(("Setor", "A", "B", "Diferença", "Vel. média A / B"),
                             ln, (80, 100, 100, 100, 190))

        # ---- micro-setores: onde o tempo foi embora, curva a curva ----
        micro = an.comparar_microsetores(vA, vB)
        if micro:
            soma = sum(m["delta_ms"] for m in micro) / 1000.0
            self.area.titulo("Onde está a diferença, curva a curva")
            self.area.nota(
                "Trechos ancorados nas curvas, com as MESMAS fronteiras nas "
                "duas voltas. Negativo = A mais rápida ali. A soma (%+.3f s) "
                "fecha com a diferença total da volta." % soma)
            ln = []
            for m_ in micro:
                d = m_["delta_ms"] / 1000.0
                ln.append([str(m_["n"]), m_["lado"],
                           "%.0f–%.0f m" % (m_["dist_inicio"], m_["dist_fim"]),
                           tc.num(m_["tempo_a_ms"] / 1000, 3) + " s",
                           tc.num(m_["tempo_b_ms"] / 1000, 3) + " s",
                           "%+.3f s" % d,
                           "%.0f / %.0f" % (m_["vmin_a"], m_["vmin_b"]),
                           "%.0f / %.0f" % (m_["vsaida_a"], m_["vsaida_b"])])
            self.area.tabela(("#", "Tipo", "Trecho", "A", "B", "Delta",
                              "Mínima A/B", "Saída A/B"), ln,
                             (36, 74, 120, 82, 82, 80, 95, 95), altura=14)
            gm = tc.GraficoBarras(self.area.corpo,
                                  titulo="Delta por micro-setor (s)",
                                  rot_y="s", casas=3, altura=210)
            self.area.grafico(gm)
            gm.plotar([str(m_["n"]) for m_ in micro],
                      [m_["delta_ms"] / 1000.0 for m_ in micro],
                      [tc.SERIE[1] if m_["delta_ms"] > 0 else tc.SERIE[2]
                       for m_ in micro])

        # ---- envelope de aderência das duas voltas ----
        ggA, ggB = an.diagrama_gg(vA, 700), an.diagrama_gg(vB, 700)
        if ggA.get("pontos") and ggB.get("pontos"):
            self.area.titulo("Aderência")
            self.area.nota(
                "A: envelope %.2f G, círculo usado em %.0f%% · "
                "B: envelope %.2f G, %.0f%%. Envelope menor com pneu mais "
                "quente costuma ser degradação, não pilotagem."
                % (ggA["envelope_g"], ggA["uso_circulo_pct"],
                   ggB["envelope_g"], ggB["uso_circulo_pct"]))
            fA = ttk.Frame(self.area.corpo)
            fA.pack(fill="x")
            for lado, gg, rot in ((0, ggA, "A"), (1, ggB, "B")):
                col = ttk.Frame(fA)
                col.grid(row=0, column=lado, sticky="nsew", padx=(0, 6))
                dg = tc.DiagramaGG(col, titulo="Volta %s" % rot, altura=300)
                dg.pack(fill="both", expand=True)
                dg.plotar(gg["pontos"], gg["envelope_g"],
                          "%.2f G" % gg["envelope_g"])
            fA.columnconfigure(0, weight=1)
            fA.columnconfigure(1, weight=1)

        # ---- gráficos ----
        total = min(vA.distancia_m, vB.distancia_m)
        canais = ["speed_kmh", "throttle", "brake", "t_ms", "sway"] + \
                 ["tyre_temp_" + r for r in an.RODAS]
        # Um ponto por metro (eram 320 por volta, 12 m entre eles numa volta
        # de 4 km): com zoom, o pedal de A e o de B se separam de verdade.
        n = max(320, min(8000, int(total)))
        dA = an.reamostrar(vA, canais, n=n, dist_total=total)
        dB = an.reamostrar(vB, canais, n=n, dist_total=total)
        dist = dA["dist_m"]

        self.area.titulo("Volta a volta, ponto a ponto")
        sinc = tc.Sincronia()
        barra_zoom(self.area.corpo, sinc)
        delta = [(dA["t_ms"][i] - dB["t_ms"][i]) / 1000.0 for i in range(len(dist))]
        gd = tc.GraficoLinhas(self.area.corpo, titulo="Delta acumulado (A − B)",
                              rot_x="m", rot_y="s", casas=3, altura=230,
                              linha_zero=True, sincronia=sinc)
        self.area.grafico(gd)
        gd.plotar(dist, [("A − B", tc.SERIE[2], delta)])
        self.area.nota("Subindo, A está perdendo para B naquele trecho; "
                       "descendo, ganhando.")

        for titulo, canal, un, casas, faixa in (
                ("Velocidade", "speed_kmh", "km/h", 0, None),
                ("Acelerador", "throttle", "%", 0, (0, 100)),
                ("Freio", "brake", "%", 0, (0, 100)),
                ("Aceleração lateral", "sway", "m/s²", 1, None)):
            g = tc.GraficoLinhas(self.area.corpo, titulo=titulo, rot_x="m",
                                 rot_y=un, casas=casas, altura=210,
                                 faixa_y=faixa,
                                 linha_zero=(canal == "sway"), sincronia=sinc)
            self.area.grafico(g)
            g.plotar(dist, [("A", tc.SERIE[0], dA[canal]),
                            ("B", tc.SERIE[1], dB[canal])])

        self.area.titulo("Térmica dos pneus nas duas voltas")
        for r in an.RODAS:
            g = tc.GraficoLinhas(self.area.corpo, titulo=an.RODA_LABEL[r],
                                 rot_x="m", rot_y="°C", altura=190, sincronia=sinc)
            self.area.grafico(g)
            g.plotar(dist, [("A", tc.SERIE[0], dA["tyre_temp_" + r]),
                            ("B", tc.SERIE[1], dB["tyre_temp_" + r])])

        # ---- curvas ----
        cA, cB = an.detectar_curvas(vA), an.detectar_curvas(vB)
        if cA and cB and abs(len(cA) - len(cB)) <= 2:
            self.area.titulo("Curvas")
            ln = []
            for i in range(min(len(cA), len(cB))):
                a, b = cA[i], cB[i]
                ln.append(["C%d" % (i + 1), a["lado"],
                           tc.num(a["vel_apex"]) + " / " + tc.num(b["vel_apex"]),
                           "%+.1f" % (a["vel_apex"] - b["vel_apex"]),
                           tc.num(a["vel_saida"]) + " / " + tc.num(b["vel_saida"]),
                           "%+.1f" % (a["vel_saida"] - b["vel_saida"])])
            self.area.tabela(("Curva", "Lado", "Ápice A / B", "Δ ápice",
                              "Saída A / B", "Δ saída"), ln,
                             (60, 80, 150, 80, 150, 80))


def _corredor_da_sessao(sessao: Session, n: int = 260) -> Optional[Dict[str, Any]]:
    """Os limites da pista para o desenho.

    O mapa acumulado da pista (todas as sessões dela, ver `mapa`) quando
    existe e as voltas desta sessão passam por ele; senão, a estimativa só
    com esta sessão: o envelope das voltas incluídas e as bordas medidas.
    """
    pista = (sessao.pista or sessao.pista_auto or "").strip()
    if pista:
        try:
            corr = mapa.corredor(pista, conferir=sessao)
        except Exception:
            _reg.exception("falha ao ler o mapa acumulado de %s", pista)
            corr = None
        if corr:
            return corr
    voltas = sessao.voltas_incluidas
    if len(voltas) < 1:
        return None
    # Só as voltas típicas, esticadas até o comprimento TÍPICO. Esticar
    # todas até a mais longa desalinhava a linha média quando havia uma volta
    # de outro comprimento no meio, e os limites medidos caíam do lado
    # errado dela: Autopolis 09/09 cobria 55% da volta; assim, 100%.
    dists = sorted(v.distancia_m for v in voltas)
    total = dists[len(dists) // 2]
    tipicas = [v for v in voltas if abs(v.distancia_m - total) <= 0.02 * total]
    voltas = tipicas or voltas
    tracados, marcas = [], []
    for v in voltas:
        d = an.reamostrar(v, ["pos_x", "pos_z", "off_track"], n=n,
                          dist_total=total)
        tracados.append(list(zip(d["pos_x"], d["pos_z"])))
        marcas.append([1 if x > 0.4 else 0 for x in d["off_track"]])
    try:
        corr = tracks.corredor(tracados, marcas, n=n)
    except Exception:
        # O tracado some do grafico sem explicacao quando isto falha.
        _reg.exception("falha ao montar o corredor da pista (%d voltas)",
                       len(tracados))
        return None
    # Onde os pneus mediram a borda — nesta sessão ou em qualquer outra da
    # mesma pista —, a borda medida substitui a estimada.
    try:
        pista = (sessao.pista or sessao.pista_auto or "").strip()
        pontos = limites.juntar(
            limites.pontos_da_pista(pista) if pista else [],
            [[e["x"], e["z"], e["lado"], e["tipo"]]
             for e in limites.eventos_da_sessao(sessao)])
        return limites.aplicar(corr, pontos) if corr else corr
    except Exception:
        _reg.exception("falha ao aplicar os limites medidos")
        return corr


corredor_da_sessao = _corredor_da_sessao   # nome público, usado pelo monitor


def _numero(texto: Any, nome: str, inteiro: bool = False) -> float:
    """Lê um campo numérico aceitando vírgula decimal ("33,4")."""
    bruto = str(texto).strip().replace(",", ".")
    if not bruto:
        return 0
    try:
        v = float(bruto)
    except ValueError:
        raise ValueError("%s: \"%s\" não é número" % (nome, texto))
    if inteiro:
        if v != int(v):
            raise ValueError("%s: use um número inteiro" % nome)
        return int(v)
    return v


def _tempo_de_volta(texto: Any, nome: str) -> float:
    """Um tempo de volta digitado em segundos: "1:38.500", "1:38,5" ou
    "98,5" (só segundos)."""
    bruto = str(texto).strip().replace(",", ".")
    exemplo = "ex.: 1:38.500"
    if not bruto:
        raise ValueError("%s: digite o tempo (%s)" % (nome, exemplo))
    try:
        partes = [float(p) for p in bruto.split(":")]
        if len(partes) > 3 or any(p < 0 for p in partes) or any(
                p >= 60 for p in partes[1:]):
            raise ValueError
        seg = 0.0
        for p in partes:
            seg = seg * 60.0 + p
    except ValueError:
        raise ValueError("%s: \"%s\" não é um tempo de volta (%s)"
                         % (nome, texto, exemplo))
    if not 10.0 <= seg <= 3600.0:
        raise ValueError("%s: %s fora do razoável para uma volta (10 s a 60 min)"
                         % (nome, texto))
    return seg


def _tempo_prova(s: float) -> str:
    """39:39.9 — décimo basta para tempo de prova."""
    s = round(s, 1)
    h, resto = divmod(s, 3600)
    m, seg = divmod(resto, 60)
    if h:
        return "%d:%02d:%04.1f" % (h, m, seg)
    return "%d:%04.1f" % (m, seg)


_TIPOS_PROVA = ["Voltas", "Tempo"]


def _descrever_curto(estrategia: Dict[str, Any]) -> str:
    """'9 → 10 → 8 Racing Soft → 15 Racing Medium': o pneu escrito uma vez
    por sequência. Com 3 ou 4 paradas, o nome inteiro em cada stint não
    cabia na coluna da tabela."""
    partes: List[str] = []
    atual, voltas = None, []
    for composto, n in estrategia["stints"]:
        if composto != atual and atual is not None:
            partes.append("%s %s" % (" → ".join(voltas), atual))
            voltas = []
        atual = composto
        voltas.append(str(n))
    partes.append("%s %s" % (" → ".join(voltas), atual))
    return " → ".join(partes)


def _texto_finalistas(res: Dict[str, Any], corrida: est.Corrida) -> str:
    """Quantas estratégias, de quantas a quantas paradas, e a prova."""
    p0, p1 = res.get("paradas_testadas", (0, 0))
    paradas = ("%d parada(s)" % p0 if p0 == p1
               else "de %d a %d paradas" % (p0, p1))
    return ("%d estratégias viáveis, %s — a conta sobe o número de paradas "
            "enquanto o tempo ainda pode melhorar; as %d melhores foram para o "
            "Monte Carlo (3000 provas cada). Prova: %s."
            % (res["n_candidatas"], paradas, len(res["finalistas"]),
               corrida.resumo()))
_ROTULO_MODO = dict(est.MODOS_EXTRA)
_MODO_DO_ROTULO = {v: k for k, v in _ROTULO_MODO.items()}
_ROTULO_FORMA = {"auto": "pelos dados", "constante": "constante",
                 "linear": "reta", "quadratica": "parábola",
                 "joelho": "com joelho"}
_FORMA_DO_ROTULO = {v: k for k, v in _ROTULO_FORMA.items()}


class PainelEstrategia(ttk.Frame):
    """Aba de estratégia: dos treinos gravados ao tempo total da prova.

    O piloto grava stints com cada pneu (na mesma sessão ou em sessões
    diferentes da mesma pista), rotula o composto, e informa aqui o que o
    treino não mede: voltas da prova, tempo de cada parada, regulamento
    (pneus e paradas obrigatórios), vida e queda de cada pneu, e tempos
    extras como a perda no pelotão. Sai o tempo total de cada estratégia pelo
    Monte Carlo — com a oscilação volta a volta medida — e a melhor delas.

    A leitura útil não é só o primeiro lugar — é a **faixa**. Duas
    estratégias cujas faixas se sobrepõem quase todas não estão ordenadas por
    nada que o treino consiga medir, e a aba diz isso.
    """

    def __init__(self, master, listar_sessoes=None, carregar_sessao=None,
                 ler_preferencias=None, gravar_preferencias=None):
        super().__init__(master)
        from . import session as ses
        self._listar = listar_sessoes or ses.listar_sessoes
        self._carregar = carregar_sessao or ses.carregar
        # O que o piloto digitou fica guardado POR PISTA: cada pista tem a
        # sua parada, as suas regras e os seus tempos extras. Funções de
        # fora (o monitor grava no gt7_config.json); None = não guarda.
        self._ler_pref = ler_preferencias
        self._gravar_pref = gravar_preferencias
        self._pista_pref: Optional[str] = None
        self._cache: Dict[str, Session] = {}
        self.sessao: Optional[Session] = None
        self._outras: List[str] = []          # caminhos de outras sessões incluídas
        # _modelos = os do treino (_treinados) + os pneus digitados
        self._modelos: Dict[str, Any] = {}
        self._treinados: Dict[str, Any] = {}
        self._pneus: Dict[str, Dict[str, tk.Variable]] = {}
        self._extras: List[Dict[str, Any]] = []
        # pneus sem treino: o piloto digita o pneu, o tempo de volta e, se
        # quiser, o consumo (0.14.0)
        self._manuais: List[Dict[str, tk.StringVar]] = []
        self._avisos_manuais: List[str] = []
        self._ultimo: Optional[Dict[str, Any]] = None
        self._calculando = False

        # ---- a prova -------------------------------------------------
        prova = ttk.LabelFrame(self, text="A prova")
        prova.pack(fill="x", pady=(0, 4))
        # por voltas ou por tempo (no GT7, a por tempo acaba na primeira
        # passagem pela linha depois que o relógio zera)
        self.var_tipo = tk.StringVar(value=_TIPOS_PROVA[0])
        self.var_voltas = tk.StringVar(value="27")
        self.var_duracao = tk.StringVar(value="60")
        self.var_pmin = tk.StringVar(value="0")
        self.var_parada = tk.StringVar(value="30")
        self.var_var_parada = tk.StringVar(value="0,5")
        self.var_tanque = tk.StringVar(value="100")
        # vazio = larga com o que o 1º stint precisa
        self.var_comb_ini = tk.StringVar(value="")
        self.var_mcons = tk.StringVar(value="1")
        self.var_mdesg = tk.StringVar(value="1")
        # vazio = o medido no treino × o multiplicador (0.15.0)
        self.var_cons_prova = tk.StringVar(value="")
        campos = [
            ("Prova por", self.var_tipo, 0),
            ("Voltas", self.var_voltas, 5),
            ("Duração (min)", self.var_duracao, 6),
            ("Paradas obrigatórias", self.var_pmin, 4),
            ("Tempo de cada parada (s)", self.var_parada, 7),
            ("± variação da parada (s)", self.var_var_parada, 5),
            ("Tanque (L)", self.var_tanque, 6),
            ("Combustível inicial (L)", self.var_comb_ini, 5),
            ("Consumo ×", self.var_mcons, 5),
            ("Desgaste ×", self.var_mdesg, 5),
            ("Consumo na prova (L/volta)", self.var_cons_prova, 5),
        ]
        entradas = {}
        for i, (rot, var, larg) in enumerate(campos):
            lin, col = divmod(i, 5)
            ttk.Label(prova, text=rot + ":").grid(row=lin, column=col * 2,
                                                  sticky="e", padx=(8, 2), pady=2)
            if var is self.var_tipo:
                w = ttk.Combobox(prova, textvariable=var, values=_TIPOS_PROVA,
                                 width=8, state="readonly")
                w.bind("<<ComboboxSelected>>", lambda _e: self._tipo_mudou())
            else:
                w = ttk.Entry(prova, textvariable=var, width=larg)
            w.grid(row=lin, column=col * 2 + 1, sticky="w", pady=2)
            entradas[rot] = w
        self.ent_voltas = entradas["Voltas"]
        self.ent_duracao = entradas["Duração (min)"]
        self.lbl_prova = ttk.Label(prova, foreground=MUTED, text="",
                                   wraplength=1150, justify="left")
        self.lbl_prova.grid(row=(len(campos) + 4) // 5, column=0, columnspan=10,
                            sticky="w", padx=8, pady=(0, 2))
        self._tipo_mudou()

        meio = ttk.Frame(self)
        meio.pack(fill="x", pady=(0, 4))
        # ---- pneus ---------------------------------------------------
        self.fr_pneus = ttk.LabelFrame(meio, text="Pneus (do treino e digitados)")
        self.fr_pneus.pack(side="left", fill="both", expand=True, padx=(0, 4))
        # à direita, o que o treino não mede: tempos extras e pneus digitados
        # (a coluna da tabela de pneus é a mais alta; empilhar aqui poupa
        # altura para o resultado)
        direita = ttk.Frame(meio)
        direita.pack(side="left", fill="both", expand=True)
        # ---- tempos extras -------------------------------------------
        fr_ex = ttk.LabelFrame(direita, text="Tempos extras (o que o treino não mede)")
        fr_ex.pack(fill="both", expand=True)
        self.fr_extras = ttk.Frame(fr_ex)
        self.fr_extras.pack(fill="x")
        ttk.Button(fr_ex, text="+ Adicionar tempo extra",
                   command=self._novo_extra).pack(anchor="w", padx=6, pady=4)
        # ---- pneus digitados (sem treino) ----------------------------
        fr_man = ttk.LabelFrame(direita, text="Pneus digitados (sem treino)")
        fr_man.pack(fill="x", pady=(4, 0))
        self.fr_manuais = ttk.Frame(fr_man)
        self.fr_manuais.pack(fill="x")
        ttk.Button(fr_man, text="+ Digitar pneu",
                   command=self._novo_manual).pack(anchor="w", padx=6, pady=4)

        # ---- ações ---------------------------------------------------
        barra = ttk.Frame(self)
        barra.pack(fill="x", pady=(0, 6))
        self.btn_calc = ttk.Button(barra, text="Calcular estratégia",
                                   command=self._calcular)
        self.btn_calc.pack(side="left")
        # para o cálculo no meio (0.15.0): prova longa com muitas paradas
        # pode levar dezenas de segundos
        self.btn_cancelar = ttk.Button(barra, text="Cancelar",
                                       command=self._cancelar_calculo,
                                       state="disabled")
        self.btn_cancelar.pack(side="left", padx=(6, 0))
        ttk.Button(barra, text="Sessões de treino...",
                   command=self._escolher_sessoes).pack(side="left", padx=(8, 0))
        self.lbl_sessoes = ttk.Label(barra, foreground=MUTED, text="")
        self.lbl_sessoes.pack(side="left", padx=(10, 0))
        self.lbl = ttk.Label(barra, foreground=MUTED, text="")
        self.lbl.pack(side="right")

        self.area = Rolavel(self)
        self.area.pack(fill="both", expand=True)
        self._desenhar_pneus()
        self._desenhar_manuais()
        self._desenhar_extras()

    # ------------------------------------------------------------------
    # sessões
    # ------------------------------------------------------------------
    def mostrar(self, sessao: Optional[Session]):
        nova = sessao is not self.sessao
        if nova:
            self._outras = []
        self.sessao = sessao
        self._ultimo = None
        pista = self._pista()
        # Sem sessão, os valores ficam guardados sob a pista "" (para quem só
        # digita pneus): lidos uma vez, ao abrir o programa. Depois, só a
        # troca de sessão troca os valores — começar a gravar (sessão None)
        # não apaga o que está digitado.
        if ((sessao is not None or self._pista_pref is None)
                and pista != self._pista_pref):
            self._pista_pref = pista
            if self._ler_pref:
                try:
                    estado = self._ler_pref(pista)
                    if estado:
                        self._aplicar_estado(estado)
                except Exception:
                    # preferência estragada não pode impedir a aba de abrir
                    _reg.exception("preferências da estratégia ilegíveis "
                                   "para %r", pista)
        # O tanque é do carro, e o pacote diz qual é: vale mais que um valor
        # guardado para outra sessão. Só ao trocar de sessão — a aba é
        # remontada a cada clique numa volta, e o que você digitou fica.
        tanque = getattr(sessao, "tanque_l", 0.0) if sessao is not None else 0.0
        if nova and tanque > 0:
            self.var_tanque.set("%g" % round(tanque, 1))
        self._recalcular_modelos()

    def _por_tempo(self) -> bool:
        return self.var_tipo.get() == _TIPOS_PROVA[1]

    def _tipo_mudou(self) -> None:
        """Só o campo que vale fica editável, e a nota diz como a prova
        termina."""
        tempo = self._por_tempo()
        self.ent_voltas.state(["disabled"] if tempo else ["!disabled"])
        self.ent_duracao.state(["!disabled"] if tempo else ["disabled"])
        nota = ("Quantas paradas fazer, a conta decide; informe só o mínimo que "
                "o regulamento obriga (0 se não há). Tempo de cada parada = tudo "
                "que ela custa contra uma volta sem parar (entrar, trocar, "
                "abastecer, sair). Combustível inicial (1 a 100 L): com quanto "
                "o carro larga, se o evento fixa; vazio = com o que o 1º stint "
                "precisa. Consumo × e Desgaste ×: quanto a prova multiplica o "
                "que você mediu no treino — treinou com os mesmos "
                "multiplicadores da prova, deixe 1. Consumo na prova: o "
                "consumo da prova, já como na prova; preenchido, vale no lugar "
                "do medido no treino (use quando o treino não gastou "
                "combustível).")
        if tempo:
            nota += ("  Por tempo: a prova acaba na primeira passagem pela linha "
                     "depois que o tempo zera; quantas voltas cabem sai da conta.")
        self.lbl_prova.configure(text=nota)

    # ------------------------------------------------------------------
    # o que o piloto digitou, por pista
    # ------------------------------------------------------------------
    def _pista(self) -> str:
        s = self.sessao
        return ((getattr(s, "pista", "") or getattr(s, "pista_auto", "") or "")
                .strip()) if s is not None else ""

    def estado(self) -> Dict[str, Any]:
        """Tudo que está digitado na aba, como dicionário simples (JSON)."""
        return {
            "tipo": "tempo" if self._por_tempo() else "voltas",
            "duracao_min": self.var_duracao.get(),
            "voltas": self.var_voltas.get(), "paradas_min": self.var_pmin.get(),
            "parada": self.var_parada.get(),
            "variacao_parada": self.var_var_parada.get(),
            "tanque": self.var_tanque.get(), "consumo": self.var_mcons.get(),
            "desgaste": self.var_mdesg.get(),
            "combustivel_inicial": self.var_comb_ini.get(),
            "consumo_prova": self.var_cons_prova.get(),
            "manuais": [{"pneu": m["pneu"].get(), "tempo": m["tempo"].get(),
                         "consumo": m["consumo"].get()} for m in self._manuais],
            "pneus": {nome: {"obrigatorio": bool(v["obrig"].get()),
                             "vida": v["vida"].get(), "curva": v["forma"].get(),
                             "queda_volta": v["queda_volta"].get(),
                             "queda_s": v["queda_s"].get()}
                      for nome, v in self._pneus.items()},
            "extras": [{"nome": e["nome"].get(), "valor": e["valor"].get(),
                        "desvio": e["desvio"].get(),
                        "modo": _MODO_DO_ROTULO.get(e["modo"].get(), "prova")}
                       for e in self._extras],
        }

    def _aplicar_estado(self, d: Dict[str, Any]) -> None:
        if "tipo" in d:            # preferência de antes da 0.11.0: por voltas
            self.var_tipo.set(_TIPOS_PROVA[1] if d["tipo"] == "tempo"
                              else _TIPOS_PROVA[0])
            self._tipo_mudou()
        for chave, var in (("voltas", self.var_voltas),
                           ("duracao_min", self.var_duracao),
                           ("paradas_min", self.var_pmin),
                           ("parada", self.var_parada),
                           ("variacao_parada", self.var_var_parada),
                           ("tanque", self.var_tanque),
                           ("consumo", self.var_mcons),
                           ("desgaste", self.var_mdesg),
                           ("combustivel_inicial", self.var_comb_ini),
                           ("consumo_prova", self.var_cons_prova)):
            if chave in d:
                var.set(str(d[chave]))
        # como os tempos extras: os pneus digitados são desta pista
        self._manuais = []
        for m in d.get("manuais") or []:
            if isinstance(m, dict):
                self._novo_manual(str(m.get("pneu", "")),
                                  str(m.get("tempo", "")),
                                  str(m.get("consumo", "")), desenhar=False)
        self._desenhar_manuais()
        self._pneus = {}
        for nome, p in (d.get("pneus") or {}).items():
            curva = p.get("curva", _ROTULO_FORMA["auto"])
            self._pneus[nome] = {
                "obrig": tk.BooleanVar(value=bool(p.get("obrigatorio"))),
                "vida": tk.StringVar(value=str(p.get("vida", ""))),
                "forma": tk.StringVar(value=curva if curva in _FORMA_DO_ROTULO
                                      else _ROTULO_FORMA["auto"]),
                "queda_volta": tk.StringVar(value=str(p.get("queda_volta", ""))),
                "queda_s": tk.StringVar(value=str(p.get("queda_s", "")))}
        self._extras = []
        for e in d.get("extras") or []:
            modo = e.get("modo", "prova")
            self._novo_extra(str(e.get("nome", "")), str(e.get("valor", "")),
                             str(e.get("desvio", "")),
                             modo if modo in _ROTULO_MODO else "prova")
        self._desenhar_extras()

    def _guardar(self) -> None:
        # sem sessão, guarda sob a pista "" (ver `mostrar`)
        if not self._gravar_pref:
            return
        try:
            self._gravar_pref(self._pista(), self.estado())
        except Exception:
            _reg.exception("não gravei as preferências da estratégia")

    def _sessoes(self) -> List[Session]:
        lista = [self.sessao] if self.sessao is not None else []
        for c in self._outras:
            try:
                lista.append(self._obter(c))
            except Exception as exc:
                _reg.error("não abri a sessão %s para a estratégia: %s", c, exc)
        return lista

    def _obter(self, caminho: str) -> Session:
        if caminho not in self._cache:
            self._cache[caminho] = self._carregar(caminho)
        return self._cache[caminho]

    def _candidatas(self) -> List[Dict[str, Any]]:
        """Outras sessões gravadas — as da mesma pista primeiro."""
        atual = getattr(self.sessao, "caminho", None)
        pista = (getattr(self.sessao, "pista", "") or "").strip().lower()
        itens = [s for s in self._listar() if s.get("caminho") != atual]
        itens.sort(key=lambda s: ((s.get("pista") or "").strip().lower() != pista,
                                  -s.get("mtime", 0)))
        return itens

    def _escolher_sessoes(self):
        if self.sessao is None:
            self.lbl.configure(text="abra uma sessão primeiro",
                               foreground=tema.ERRO)
            return
        itens = self._candidatas()
        jan = tk.Toplevel(self)
        jan.title("Sessões de treino para a estratégia")
        jan.configure(bg=BG)
        jan.transient(self.winfo_toplevel())
        ttk.Label(jan, wraplength=560, justify="left",
                  text="A sessão aberta sempre entra. Marque as outras cujas "
                       "voltas também devem contar — por exemplo, o treino com "
                       "o outro pneu. Use sessões da mesma pista e do mesmo "
                       "carro.").pack(anchor="w", padx=10, pady=(10, 6))
        corpo = ttk.Frame(jan)
        corpo.pack(fill="both", expand=True, padx=10)
        marcas = []
        pista = (self.sessao.pista or "").strip().lower()
        for s in itens[:40]:
            mesma = (s.get("pista") or "").strip().lower() == pista
            var = tk.BooleanVar(value=s["caminho"] in self._outras)
            texto = "%s · %s · %s · %d voltas" % (
                (s.get("criada_em") or "")[:16].replace("T", " "),
                s.get("pista") or "sem pista", s.get("car_name") or "?",
                s.get("voltas", 0))
            ttk.Checkbutton(corpo, text=texto + ("" if mesma else "  (outra pista)"),
                            variable=var).pack(anchor="w")
            marcas.append((s["caminho"], var))
        if not itens:
            ttk.Label(corpo, foreground=MUTED,
                      text="Não há outras sessões gravadas.").pack(anchor="w")

        def aplicar():
            self._outras = [c for c, v in marcas if v.get()]
            jan.destroy()
            self.configure(cursor="watch")
            self.update_idletasks()
            try:
                self._ultimo = None
                self._recalcular_modelos()
            finally:
                self.configure(cursor="")

        ttk.Button(jan, text="Usar estas sessões", command=aplicar).pack(pady=10)

    # ------------------------------------------------------------------
    # pneus e tempos extras
    # ------------------------------------------------------------------
    def _formas(self) -> Dict[str, str]:
        return {nome: _FORMA_DO_ROTULO.get(v["forma"].get(), "auto")
                for nome, v in self._pneus.items()}

    def _recalcular_modelos(self, treino: bool = True):
        """Refaz os modelos e o que a área mostra. `treino=False` reaproveita
        os do treino (só os pneus digitados mudaram)."""
        self.area.limpar()
        sessoes = self._sessoes()
        if treino:
            self._treinados = (est.modelos_das_sessoes(sessoes, formas=self._formas())
                               if sessoes else {})
        self._modelos = dict(self._treinados)
        self._modelos.update(self._modelos_manuais())
        n = len(sessoes)
        tanque = getattr(self.sessao, "tanque_l", 0.0) if self.sessao else 0.0
        self.lbl_sessoes.configure(
            text="" if not n else "treino de %d sessão(ões): %s%s"
                 % (n, ", ".join(sorted(self._treinados)) or "nenhum pneu rotulado",
                    "  ·  tanque do carro: %g L" % round(tanque, 1)
                    if tanque > 0 else ""))
        self._desenhar_pneus()
        if self.sessao is not None:
            self._desenhar_diagnostico(sessoes)
            self._desenhar_paradas_medidas(sessoes)
        for a in self._avisos_manuais:
            self.area.nota("⚠ " + a)
        if self.sessao is None and not self._modelos:
            ttk.Label(self.area.corpo, foreground=MUTED,
                      text="Abra uma sessão de treino, ou digite um pneu com o "
                           "tempo de volta, para calcular a estratégia."
                      ).pack(anchor="w", pady=20)
            return
        if not self._modelos:
            self.area.titulo("Falta rotular os pneus")
            self.area.nota(
                "A estratégia sai dos tempos de treino de CADA pneu, e para "
                "isso o programa precisa saber qual pneu estava em cada stint. "
                "Vá na aba Sessão, botão \"Pneus / stints...\", e rotule os "
                "stints. Treinou o outro pneu em outra sessão? Inclua-a em "
                "\"Sessões de treino...\". Pneu sem treino: digite-o com o "
                "tempo de volta em \"Pneus digitados\".")
            return
        self._desenhar_modelos()

    # ------------------------------------------------------------------
    # pneus digitados (sem treino)
    # ------------------------------------------------------------------
    def _modelos_manuais(self, estrito: bool = False) -> Dict[str, Dict[str, Any]]:
        """Os pneus digitados, como modelos da estratégia.

        `estrito` (no cálculo): campo inválido vira ValueError, que diz qual.
        Sem ele (enquanto o piloto digita), a linha fica de fora e o motivo
        vai para `_avisos_manuais`. Consumo vazio = a média do treino dos
        outros pneus (o carro é o mesmo); oscilação volta a volta = a média
        do treino, ou nenhuma sem treino.
        """
        self._avisos_manuais = []
        treinados = self._treinados
        sigmas = [m["sigma"] for m in treinados.values() if m.get("sigma", 0.0) > 0]
        consumos = [m["consumo_l_volta"] for m in treinados.values()
                    if m.get("consumo_l_volta", 0.0) > 0]
        sigma = sum(sigmas) / len(sigmas) if sigmas else 0.0
        consumo_treino = sum(consumos) / len(consumos) if consumos else 0.0
        saida: Dict[str, Dict[str, Any]] = {}
        for linha in self._manuais:
            nome = " ".join(linha["pneu"].get().split())
            texto = linha["tempo"].get().strip()
            if not nome and not texto and not linha["consumo"].get().strip():
                continue                                   # linha em branco
            try:
                if not nome:
                    raise ValueError("Pneu digitado: escolha o pneu do tempo %s"
                                     % texto)
                if nome in treinados:
                    raise ValueError(
                        "%s: já tem voltas de treino nas sessões escolhidas — o "
                        "tempo digitado é para pneu sem treino (para usá-lo, "
                        "tire a sessão em \"Sessões de treino...\")" % nome)
                if nome in saida:
                    raise ValueError("%s: digitado duas vezes" % nome)
                tempo = _tempo_de_volta(texto, "Tempo de volta de " + nome)
                consumo = _numero(linha["consumo"].get(), "Consumo de " + nome)
                if consumo < 0:
                    raise ValueError("Consumo de %s: não pode ser negativo" % nome)
            except ValueError as exc:
                if estrito:
                    raise
                self._avisos_manuais.append(str(exc))
                continue
            saida[nome] = est.modelo_manual(nome, tempo, consumo or consumo_treino,
                                            sigma)
        return saida

    def _assinatura_manuais(self) -> Tuple[Tuple[str, str, str], ...]:
        return tuple((m["pneu"].get().strip(), m["tempo"].get().strip(),
                      m["consumo"].get().strip()) for m in self._manuais)

    def _manuais_editados(self) -> None:
        """Depois de digitar: refaz a conta só se mudou o que entra nela."""
        assinatura = self._assinatura_manuais()
        if assinatura != getattr(self, "_ultima_assinatura", None):
            self._ultima_assinatura = assinatura
            self._ultimo = None
            self._recalcular_modelos(treino=False)

    def _novo_manual(self, pneu: str = "", tempo: str = "", consumo: str = "",
                     desenhar: bool = True) -> None:
        self._manuais.append({"pneu": tk.StringVar(value=pneu),
                              "tempo": tk.StringVar(value=tempo),
                              "consumo": tk.StringVar(value=consumo)})
        if desenhar:
            self._desenhar_manuais()

    def _remover_manual(self, i: int) -> None:
        del self._manuais[i]
        self._desenhar_manuais()
        self._manuais_editados()

    def _desenhar_manuais(self) -> None:
        for w in self.fr_manuais.winfo_children():
            w.destroy()
        if not self._manuais:
            ttk.Label(self.fr_manuais, foreground=MUTED, wraplength=560,
                      justify="left",
                      text="Para pneu sem treino: o pneu e o tempo de volta que "
                           "você espera dele (1:38.500). Consumo vazio = o do "
                           "treino dos outros pneus. Ele entra constante; a "
                           "vida e a queda vão na tabela de pneus ao lado."
                      ).grid(row=0, column=0, padx=8, pady=6)
            return
        for j, c in enumerate(("Pneu", "Tempo de volta", "Consumo (L/volta)")):
            ttk.Label(self.fr_manuais, text=c, foreground=MUTED).grid(
                row=0, column=j, sticky="w", padx=(8, 4))
        editado = lambda _e=None: self.after_idle(self._manuais_editados)  # noqa: E731
        for i, m in enumerate(self._manuais, start=1):
            cb = ttk.Combobox(self.fr_manuais, textvariable=m["pneu"],
                              values=PNEUS, width=16)
            cb.grid(row=i, column=0, sticky="w", padx=(8, 4), pady=1)
            cb.bind("<<ComboboxSelected>>", editado)
            t = ttk.Entry(self.fr_manuais, textvariable=m["tempo"], width=10)
            t.grid(row=i, column=1, sticky="w", padx=4)
            c = ttk.Entry(self.fr_manuais, textvariable=m["consumo"], width=6)
            c.grid(row=i, column=2, sticky="w", padx=4)
            for w in (cb, t, c):
                w.bind("<FocusOut>", editado)
                w.bind("<Return>", editado)
            ttk.Button(self.fr_manuais, text="✕", width=3,
                       command=lambda k=i - 1: self._remover_manual(k)).grid(
                row=i, column=3, padx=(2, 6))

    def _preparar_modelos(self) -> None:
        """Antes de calcular: os pneus digitados como estão agora, com erro
        se um campo não serve (o que se digitou e não saiu do campo também
        entra)."""
        modelos = dict(self._treinados)
        modelos.update(self._modelos_manuais(estrito=True))
        mudou = set(modelos) != set(self._modelos)
        self._modelos = modelos
        self._ultima_assinatura = self._assinatura_manuais()
        if mudou:
            self._desenhar_pneus()

    def _desenhar_pneus(self):
        for w in self.fr_pneus.winfo_children():
            w.destroy()
        nomes = sorted(self._modelos)
        if not nomes:
            ttk.Label(self.fr_pneus, foreground=MUTED,
                      text="Os pneus aparecem aqui quando houver stints "
                           "rotulados no treino ou pneus digitados (ao lado)."
                      ).grid(row=0, column=0, padx=8, pady=6)
            return
        cab = ("Pneu", "Obrigatório", "Vida máx. (voltas)", "Curva",
               "Cai a partir da volta", "+ s por volta")
        for j, c in enumerate(cab):
            ttk.Label(self.fr_pneus, text=c, foreground=MUTED).grid(
                row=0, column=j, sticky="w", padx=(8, 4))
        for i, nome in enumerate(nomes, start=1):
            v = self._pneus.get(nome)
            if v is None:
                v = {"obrig": tk.BooleanVar(value=False),
                     "vida": tk.StringVar(value=""),
                     "forma": tk.StringVar(value=_ROTULO_FORMA["auto"]),
                     "queda_volta": tk.StringVar(value=""),
                     "queda_s": tk.StringVar(value="")}
                self._pneus[nome] = v
            ttk.Label(self.fr_pneus, text=nome).grid(row=i, column=0,
                                                     sticky="w", padx=(8, 4))
            ttk.Checkbutton(self.fr_pneus, variable=v["obrig"]).grid(
                row=i, column=1)
            ttk.Entry(self.fr_pneus, textvariable=v["vida"], width=6).grid(
                row=i, column=2, sticky="w", padx=4)
            if self._modelos[nome].get("manual"):
                # digitado: não há curva medida para escolher
                ttk.Label(self.fr_pneus, text="digitado", foreground=MUTED).grid(
                    row=i, column=3, sticky="w", padx=4)
            else:
                cb = ttk.Combobox(self.fr_pneus, textvariable=v["forma"], width=11,
                                  state="readonly",
                                  values=list(_ROTULO_FORMA.values()))
                cb.grid(row=i, column=3, sticky="w", padx=4)
                cb.bind("<<ComboboxSelected>>",
                        lambda _e: self.after_idle(self._recalcular_modelos))
            ttk.Entry(self.fr_pneus, textvariable=v["queda_volta"], width=6).grid(
                row=i, column=4, sticky="w", padx=4)
            ttk.Entry(self.fr_pneus, textvariable=v["queda_s"], width=6).grid(
                row=i, column=5, sticky="w", padx=4, pady=1)
        ttk.Label(self.fr_pneus, foreground=MUTED, wraplength=560,
                  justify="left",
                  text="Vida vazia = só o tanque limita. Curva \"pelos dados\" "
                       "deixa o programa escolher; \"constante\" é para quando "
                       "você sabe que o ritmo se mantém. A queda soma por cima "
                       "do treino, acumulando (0,3 → +0,3, +0,6, +0,9 s...): "
                       "use quando o treino não chegou até o pneu cair."
                  ).grid(row=len(nomes) + 1, column=0, columnspan=6,
                         sticky="w", padx=8, pady=(2, 4))

    def _novo_extra(self, nome="", valor="", desvio="", modo="prova"):
        self._extras.append({"nome": tk.StringVar(value=nome),
                             "valor": tk.StringVar(value=valor),
                             "desvio": tk.StringVar(value=desvio),
                             "modo": tk.StringVar(value=_ROTULO_MODO[modo])})
        self._desenhar_extras()

    def _remover_extra(self, i):
        del self._extras[i]
        self._desenhar_extras()

    def _desenhar_extras(self):
        for w in self.fr_extras.winfo_children():
            w.destroy()
        if not self._extras:
            ttk.Label(self.fr_extras, foreground=MUTED, wraplength=420,
                      justify="left",
                      text="Ex.: perda no meio do pelotão 0,4 s por volta; "
                           "tráfego na saída do box 3 s por parada; largada "
                           "2 s uma vez. O ± é o quanto você confia no "
                           "número.").grid(row=0, column=0, padx=8, pady=6)
            return
        for j, c in enumerate(("Descrição", "Segundos", "±", "Conta")):
            ttk.Label(self.fr_extras, text=c, foreground=MUTED).grid(
                row=0, column=j, sticky="w", padx=(8, 4))
        for i, e in enumerate(self._extras, start=1):
            ttk.Entry(self.fr_extras, textvariable=e["nome"], width=22).grid(
                row=i, column=0, sticky="w", padx=(8, 4), pady=1)
            ttk.Entry(self.fr_extras, textvariable=e["valor"], width=7).grid(
                row=i, column=1, sticky="w", padx=4)
            ttk.Entry(self.fr_extras, textvariable=e["desvio"], width=5).grid(
                row=i, column=2, sticky="w", padx=4)
            ttk.Combobox(self.fr_extras, textvariable=e["modo"], width=15,
                         state="readonly",
                         values=list(_ROTULO_MODO.values())).grid(
                row=i, column=3, sticky="w", padx=4)
            ttk.Button(self.fr_extras, text="✕", width=3,
                       command=lambda k=i - 1: self._remover_extra(k)).grid(
                row=i, column=4, padx=(2, 6))

    # ------------------------------------------------------------------
    # leitura dos campos
    # ------------------------------------------------------------------
    def montar_corrida(self) -> est.Corrida:
        """Os campos da tela viram a `Corrida`. ValueError diz qual campo."""
        duracao_s = 0.0
        if self._por_tempo():
            minutos = _numero(self.var_duracao.get(), "Duração (min)")
            if minutos <= 0:
                raise ValueError("Duração (min): precisa ser maior que zero")
            duracao_s, voltas = minutos * 60.0, 0
        else:
            voltas = _numero(self.var_voltas.get(), "Voltas", inteiro=True)
            if voltas < 1:
                raise ValueError("Voltas: precisa ser pelo menos 1")
        obrig, vida, queda = [], {}, {}
        for nome, v in self._pneus.items():
            if nome not in self._modelos:
                continue
            if v["obrig"].get():
                obrig.append(nome)
            n = _numero(v["vida"].get(), "Vida de " + nome, inteiro=True)
            if n:
                vida[nome] = n
            a_partir = _numero(v["queda_volta"].get(),
                               "Queda de " + nome, inteiro=True)
            por_volta = _numero(v["queda_s"].get(), "Queda de " + nome)
            if a_partir and por_volta:
                queda[nome] = (a_partir, por_volta)
        extras = []
        for e in self._extras:
            nome = e["nome"].get().strip() or "extra"
            valor = _numero(e["valor"].get(), nome)
            if not valor:
                continue
            extras.append(est.tempo_extra(
                nome, valor, _MODO_DO_ROTULO.get(e["modo"].get(), "prova"),
                abs(_numero(e["desvio"].get(), nome + " (±)"))))
        tanque = _numero(self.var_tanque.get(), "Tanque") or 100.0
        # Parada de graça não existe, e com ela a conta sobe até 30 paradas
        # e leva mais de um minuto (revisão de 09/11/2026).
        perda_pit = _numero(self.var_parada.get(), "Tempo de cada parada")
        if perda_pit <= 0:
            raise ValueError("Tempo de cada parada (s): precisa ser maior que "
                             "zero — é tudo que a parada custa contra uma volta "
                             "sem parar (entrar, trocar, abastecer, sair)")
        consumo_prova = _numero(self.var_cons_prova.get(), "Consumo na prova (L/volta)")
        if consumo_prova < 0:
            raise ValueError("Consumo na prova (L/volta): não pode ser negativo")
        # vazio = larga com o que o 1º stint precisa (como antes da 0.14.0)
        inicial = None
        if self.var_comb_ini.get().strip():
            inicial = _numero(self.var_comb_ini.get(), "Combustível inicial (L)")
            if not 1.0 <= inicial <= 100.0:
                raise ValueError("Combustível inicial (L): de 1 a 100 litros "
                                 "(vazio = o que o 1º stint precisa)")
            if inicial > tanque:
                raise ValueError("Combustível inicial (L): %g L não cabe no "
                                 "tanque de %g L" % (inicial, tanque))
        return est.Corrida(
            voltas, duracao_s=duracao_s,
            # Quantas paradas fazer, a conta decide (pelo ritmo de cada pneu,
            # o consumo e o tempo de parada): o regulamento só dá o mínimo.
            paradas_min=_numero(self.var_pmin.get(), "Paradas obrigatórias",
                                inteiro=True),
            compostos_disponiveis=sorted(self._modelos),
            compostos_obrigatorios=sorted(obrig),
            perda_pit_s=perda_pit,
            variacao_pit_s=abs(_numero(self.var_var_parada.get(),
                                       "Variação da parada")),
            tanque_l=tanque, combustivel_inicial_l=inicial,
            consumo_prova_l=consumo_prova or None,
            mult_consumo=_numero(self.var_mcons.get(), "Consumo ×") or 1.0,
            mult_desgaste=_numero(self.var_mdesg.get(), "Desgaste ×") or 1.0,
            vida_pneu=vida, queda_pneu=queda, extras=extras)

    # ------------------------------------------------------------------
    # desenho
    # ------------------------------------------------------------------
    def _desenhar_paradas_medidas(self, sessoes) -> None:
        """O tempo que as paradas das sessões custaram de verdade, com um
        botão que o põe no campo "Tempo de cada parada" (0.15.0)."""
        medidas = []
        for s in sessoes:
            try:
                medidas += [dict(m, sessao=s) for m in an.medir_paradas(s)]
            except Exception:
                _reg.exception("falha ao medir as paradas de %s",
                               getattr(s, "caminho", "?"))
        if not medidas:
            return
        valores = sorted(m["perda_s"] for m in medidas)
        sugestao = valores[len(valores) // 2]
        self.area.titulo("Tempo de parada medido")
        for m in medidas:
            ordens = an.ordens_se_repetem(m["sessao"].voltas)
            # "voltas 6 e 7": o nome sem a palavra "volta" na frente
            voltas = ("voltas %s e %s" % (an.nome_volta(m["lap_entrada"], ordens)[len("volta "):],
                                          an.nome_volta(m["lap"], ordens)[len("volta "):])
                      if m["lap_entrada"] is not None
                      else an.nome_volta(m["lap"], ordens))
            contas = " + ".join(an.ms_para_str(t * 1000) for t in m["tempos_s"])
            data = getattr(m["sessao"], "criada_em", None)
            self.area.nota("%s s — %s (%s − %d × %s, a volta típica)%s"
                           % (tc.num(m["perda_s"], 1), voltas, contas,
                              len(m["tempos_s"]), an.ms_para_str(m["tipica_s"] * 1000),
                              ", sessão de %s" % data.strftime("%d/%m %H:%M")
                              if data else ""))
        texto = ("%.1f" % sugestao).replace(".", ",")
        ttk.Button(self.area.corpo, text="Usar %s s em \"Tempo de cada parada\"" % texto,
                   command=lambda: self.var_parada.set(texto)).pack(
            anchor="w", pady=(2, 6))

    def _desenhar_diagnostico(self, sessoes):
        """O que o treino já cobre e o que falta rodar.

        Fica no topo de propósito: é a informação útil ENQUANTO você ainda
        está na pista e dá para completar o treino.
        """
        dg = est.diagnostico_treino(sessoes)
        if not dg["compostos"] and not dg["stints_sem_rotulo"]:
            return
        self.area.titulo("Cobertura do treino")
        if dg["total"]:
            cor = tc.SERIE[2] if dg["prontos"] == dg["total"] else tc.SERIE[3]
            tk.Label(self.area.corpo, bg=BG, fg=cor,
                     text="%d de %d pneu(s) com treino suficiente para calcular"
                          % (dg["prontos"], dg["total"]),
                     font=tema.f(10, "bold")).pack(anchor="w", pady=(2, 4))
        if dg["stints_sem_rotulo"]:
            self.area.nota("%d stint(s) sem pneu rotulado — eles ficam de fora "
                           "do cálculo. Rotule em Sessão → \"Pneus / "
                           "stints...\"." % dg["stints_sem_rotulo"])
        ln = []
        for c in dg["compostos"]:
            ln.append([c["composto"],
                       "sim" if c["pronto"] else "não",
                       str(c["n_stints"]),
                       str(c["n_voltas"]),
                       "%.0f – %.0f L" % (c["carga_min"], c["carga_max"]),
                       "; ".join(c["pendencias"]) or "—",
                       "; ".join(c.get("sugestoes", [])) or "—"])
        self.area.tabela(("Pneu", "Dá p/ calcular", "Stints", "Voltas",
                          "Tanque no início", "Falta", "Melhoraria a conta"), ln,
                         (130, 95, 55, 55, 115, 200, 420), altura=6)

    def _desenhar_modelos(self):
        digitados = any(m.get("manual") for m in self._modelos.values())
        self.area.titulo("O que o treino mediu" if not digitados else
                         "O que o treino mediu e os pneus digitados"
                         if self._treinados else "Os pneus digitados")
        ln = []
        for nome, m in sorted(self._modelos.items()):
            if m.get("manual"):
                ln.append([nome, "digitado", "—",
                           an.ms_para_str(m["media_s"] * 1000),
                           (tc.num(m["sigma"], 3) + " s (do treino)")
                           if m.get("sigma", 0.0) > 0 else "—",
                           "constante", "só a queda informada", "—",
                           (tc.num(m["consumo_l_volta"], 2) + " L")
                           if m.get("consumo_l_volta", 0.0) > 0 else "?",
                           "—"])
                continue
            sep = m.get("combustivel_separavel")
            forma = _ROTULO_FORMA.get(m.get("forma", ""), m.get("forma", "?"))
            if m.get("forma_pedida", "auto") not in ("auto", m.get("forma")):
                forma += " (pedida: %s, sem dados)" % _ROTULO_FORMA.get(
                    m["forma_pedida"], m["forma_pedida"])
            ln.append([nome,
                       "%d em %d stint(s)" % (m["n_voltas"], m.get("n_stints", 1)),
                       str(m.get("n_sessoes", 1)),
                       an.ms_para_str(m["media_s"] * 1000),
                       tc.num(m.get("sigma", 0.0), 3) + " s",
                       forma,
                       "%+.3f s" % est.degradacao_por_volta(m),
                       ("%+.4f s/L" % est.ganho_por_litro(m)) if sep
                       else "junto com o pneu",
                       tc.num(m.get("consumo_l_volta", 0.0), 2) + " L",
                       "%.0f" % (m.get("idade_max_treinada", 0) + 1)])
        self.area.tabela(("Pneu", "Voltas", "Sessões", "Média", "Desvio padrão",
                          "Curva", "Pneu (s/volta)", "Combustível", "Consumo",
                          "Treinado até"), ln,
                         (120, 100, 60, 80, 95, 130, 95, 120, 70, 85), altura=6)
        self.area.nota(
            "Desvio padrão = sua oscilação volta a volta, que o Monte Carlo "
            "sorteia em cada volta da prova. Curva \"pelos dados\" é escolhida "
            "pelo critério AICc, que desconta o preço de cada parâmetro — R² "
            "sozinho sempre elegeria a mais complexa.")
        if self._ultimo is None:
            # depois do cálculo essas frases já saem junto do resultado
            for frase in est.descrever_atipicas(self._modelos):
                self.area.nota("⚠ " + frase)

        g = tc.GraficoLinhas(self.area.corpo,
                             titulo="Tempo de volta ao longo do stint (sem a "
                                    "queda informada)",
                             rot_x="volta do stint", rot_y="s", casas=2,
                             altura=240)
        self.area.grafico(g)
        series = []
        maior = int(max((m.get("idade_max_treinada", 0)
                         for m in self._modelos.values()), default=0)) + 1
        # mostra também o trecho extrapolado, que é onde a corrida acontece
        maior = max(maior * 3, maior + 8)
        for i, (nome, m) in enumerate(sorted(self._modelos.items())):
            cor = tc.SERIE[i % len(tc.SERIE)]
            curva = [est.prever(m, k, 0.0) for k in range(maior)]
            series.append((nome, cor, curva))
        if series:
            g.plotar(list(range(1, maior + 1)), series)

    # ------------------------------------------------------------------
    # cálculo
    # ------------------------------------------------------------------
    def _calcular(self):
        if self._calculando:
            return
        try:
            self._preparar_modelos()
        except ValueError as exc:
            self.lbl.configure(text=str(exc), foreground=tema.ERRO)
            return
        if not self._modelos:
            self.lbl.configure(text="rotule os pneus dos stints ou digite um pneu "
                                    "com o tempo de volta", foreground=tema.ERRO)
            return
        try:
            corrida = self.montar_corrida()
        except ValueError as exc:
            self.lbl.configure(text=str(exc), foreground=tema.ERRO)
            return
        self._guardar()
        modelos = dict(self._modelos)
        self._calculando = True
        self._cancelar = False
        self.btn_calc.configure(state="disabled")
        self.btn_cancelar.configure(state="normal")
        self.lbl.configure(text="calculando...", foreground=MUTED)

        def trabalho():
            try:
                res = est.avaliar(corrida, modelos, finalistas=8, n_mc=3000,
                                  aviso=self._aviso_do_calculo)
            except est.Cancelado:
                res = {"cancelado": True}
            except Exception as exc:          # vai para o log pelo hook do Tk
                _reg.exception("falha no cálculo da estratégia")
                res = {"erro": "%s: %s" % (type(exc).__name__, exc)}
            self.after(0, lambda: self._mostrar_resultado(res, corrida))

        threading.Thread(target=trabalho, daemon=True).start()

    def _aviso_do_calculo(self, texto: str) -> bool:
        """Chamado pela conta (na thread dela) a cada etapa: mostra a etapa
        e devolve False se o piloto cancelou."""
        if not getattr(self, "_cancelar", False):
            try:
                self.after(0, lambda: self._calculando and self.lbl.configure(
                    text="calculando — %s..." % texto, foreground=MUTED))
            except RuntimeError:
                pass                          # janela fechando
        return not getattr(self, "_cancelar", False)

    def _cancelar_calculo(self) -> None:
        if self._calculando:
            self._cancelar = True
            self.btn_cancelar.configure(state="disabled")
            self.lbl.configure(text="cancelando...", foreground=MUTED)

    def calcular_agora(self) -> Dict[str, Any]:
        """Mesmo cálculo, sem thread — para teste e uso por script."""
        self._preparar_modelos()
        corrida = self.montar_corrida()
        self._guardar()
        res = est.avaliar(corrida, self._modelos, finalistas=8, n_mc=3000)
        self._mostrar_resultado(res, corrida)
        return res

    def _mostrar_resultado(self, res: Dict[str, Any], corrida: est.Corrida):
        self._calculando = False
        self.btn_calc.configure(state="normal")
        self.btn_cancelar.configure(state="disabled")
        if res.get("cancelado"):
            # o que estava na tela fica: cancelar não apaga o resultado anterior
            self.lbl.configure(text="cálculo cancelado", foreground=MUTED)
            return
        self.lbl.configure(text="", foreground=MUTED)
        self._ultimo = res
        self.area.limpar()
        if "erro" in res:
            self.area.titulo("Não deu para calcular")
            self.area.nota(res["erro"])
            self._desenhar_modelos()
            return
        if res.get("por_tempo"):
            self._mostrar_resultado_tempo(res, corrida)
            return

        melhor = res["melhor"]
        mc = melhor["mc"]
        self.area.titulo("Melhor estratégia")
        quadro = tk.Frame(self.area.corpo, bg=PANEL, highlightbackground=GRADE,
                          highlightthickness=1)
        quadro.pack(fill="x", pady=(2, 6))
        tk.Label(quadro, bg=PANEL, fg=FG, font=tema.ft(14),
                 text="%s  ·  %d parada(s)" % (est.descrever(melhor),
                                              melhor["paradas"])
                 ).pack(anchor="w", padx=10, pady=(8, 0))
        tk.Label(quadro, bg=PANEL, fg=tc.SERIE[2], font=tema.ft(13),
                 text="Tempo total estimado: %s" % _tempo_prova(mc["media_s"])
                 ).pack(anchor="w", padx=10)
        segunda = res["finalistas"][1] if len(res["finalistas"]) > 1 else None
        detalhe = ("90%% das provas simuladas entre %s e %s"
                   % (_tempo_prova(mc["p05_s"]), _tempo_prova(mc["p95_s"])))
        if segunda:
            detalhe += ("  ·  %.1f s à frente da 2ª, que vence em %.0f%% dos "
                        "sorteios" % (segunda["delta_s"], segunda["prob_melhor"]))
        tk.Label(quadro, bg=PANEL, fg=MUTED, text=detalhe
                 ).pack(anchor="w", padx=10, pady=(0, 8))

        self.area.titulo("Todas as finalistas")
        self.area.nota(_texto_finalistas(res, corrida))
        ln, comp = [], []
        for i, e in enumerate(res["finalistas"], start=1):
            m_ = e["mc"]
            ln.append([str(i), _descrever_curto(e), str(e["paradas"]),
                       _tempo_prova(m_["media_s"]),
                       "%s – %s" % (_tempo_prova(m_["p05_s"]),
                                    _tempo_prova(m_["p95_s"])),
                       "%.1f s" % m_["desvio_s"],
                       ("+%.1f s" % e["delta_s"]) if i > 1 else "—",
                       ("%.0f%%" % e["prob_melhor"]) if i > 1 else "—"])
            d = e["determinista"]
            comp.append([str(i), _tempo_prova(d["voltas_s"]),
                         "%.1f s" % d["tempo_pit_total_s"],
                         "%+.1f s" % d["extras_s"],
                         _tempo_prova(d["tempo_s"])])
        self.area.tabela(("#", "Estratégia", "Paradas", "Tempo total",
                          "90% das provas", "Desvio", "Diferença",
                          "Vence a 1ª"), ln,
                         (30, 430, 65, 90, 150, 70, 80, 80), altura=9)
        self.area.nota(
            "\"Vence a 1ª\" é a leitura honesta: em quantas das provas "
            "sorteadas aquela estratégia terminou à frente da melhor. Perto de "
            "50% é empate técnico.")

        self.area.titulo("De onde vem o tempo (valores médios)")
        self.area.tabela(("#", "Voltas", "Paradas", "Tempos extras", "Total"),
                         comp, (30, 110, 90, 110, 110), altura=9)

        for a in res.get("avisos", []):
            self.area.nota("⚠ " + a)
        for n_ in res.get("notas", []):
            self.area.nota(n_)

        g = tc.GraficoBarras(self.area.corpo,
                             titulo="Diferença para a melhor (s)",
                             rot_y="s", casas=1, altura=200)
        self.area.grafico(g)
        g.plotar([str(i + 1) for i in range(len(res["finalistas"]))],
                 [e["delta_s"] for e in res["finalistas"]],
                 [tc.SERIE[2] if e["delta_s"] <= 0 else tc.SERIE[1]
                  for e in res["finalistas"]])
        self._desenhar_modelos()

    @staticmethod
    def _voltas_txt(mc: Dict[str, Any]) -> str:
        """'28' ou '28 (72%) / 29' — as voltas da prova nos sorteios."""
        freq = mc["voltas_freq"]
        moda = mc["voltas_moda"]
        if len(freq) == 1:
            return str(moda)
        outras = " / ".join(str(k) for k in freq if k != moda)
        return "%d (%.0f%%) / %s" % (moda, freq[moda], outras)

    def _mostrar_resultado_tempo(self, res: Dict[str, Any], corrida: est.Corrida):
        """O resultado de uma prova por tempo: quantas voltas, quando termina
        e quão adiante cada estratégia está quando o tempo acaba."""
        melhor = res["melhor"]
        mc = melhor["mc"]
        self.area.titulo("Melhor estratégia")
        quadro = tk.Frame(self.area.corpo, bg=PANEL, highlightbackground=GRADE,
                          highlightthickness=1)
        quadro.pack(fill="x", pady=(2, 6))
        tk.Label(quadro, bg=PANEL, fg=FG, font=tema.ft(14),
                 text="%s (o último até o fim)  ·  %d parada(s)"
                      % (est.descrever(melhor), melhor["paradas"])
                 ).pack(anchor="w", padx=10, pady=(8, 0))
        tk.Label(quadro, bg=PANEL, fg=tc.SERIE[2], font=tema.ft(13),
                 text="Voltas estimadas: %d  ·  termina em %s"
                      % (mc["voltas_moda"], _tempo_prova(mc["termino_moda_s"]))
                 ).pack(anchor="w", padx=10)
        freq = mc["voltas_freq"]
        detalhe = ("%d voltas em %.0f%% das provas simuladas, e 90%% dessas "
                   "terminam entre %s e %s"
                   % (mc["voltas_moda"], freq[mc["voltas_moda"]],
                      _tempo_prova(mc["termino_moda_p05_s"]),
                      _tempo_prova(mc["termino_moda_p95_s"])))
        segunda = res["finalistas"][1] if len(res["finalistas"]) > 1 else None
        if segunda:
            detalhe += ("  ·  %s s à frente da 2ª, que termina à frente em "
                        "%.0f%% dos sorteios"
                        % (tc.num(segunda["delta_s"], 1), segunda["prob_melhor"]))
        tk.Label(quadro, bg=PANEL, fg=MUTED, text=detalhe, justify="left",
                 wraplength=980).pack(anchor="w", padx=10, pady=(0, 8))

        self.area.titulo("Todas as finalistas")
        self.area.nota(_texto_finalistas(res, corrida))
        ln, comp = [], []
        for i, e in enumerate(res["finalistas"], start=1):
            m_ = e["mc"]
            ln.append([str(i), _descrever_curto(e), str(e["paradas"]),
                       self._voltas_txt(m_), _tempo_prova(m_["termino_moda_s"]),
                       ("+%s s" % tc.num(e["delta_s"], 1)) if i > 1 else "—",
                       ("%.0f%%" % e["prob_melhor"]) if i > 1 else "—"])
            d = e["determinista"]
            comp.append([str(i), str(d["voltas"]), _tempo_prova(d["voltas_s"]),
                         "%.1f s" % d["tempo_pit_total_s"],
                         "%+.1f s" % d["extras_s"], _tempo_prova(d["termino_s"])])
        self.area.tabela(("#", "Estratégia", "Paradas", "Voltas", "Termina em",
                          "Atrás da 1ª", "Vence a 1ª"), ln,
                         (30, 450, 65, 120, 100, 90, 80), altura=9)
        self.area.nota(
            "Na prova por tempo vence quem faz mais voltas e, com as mesmas "
            "voltas, quem termina primeiro. \"Atrás da 1ª\" é a distância na "
            "linha de chegada: com as mesmas voltas, quanto depois ela "
            "termina; com uma volta a menos, conta uma volta (%s) a mais. "
            "\"Vence a 1ª\": em quantas provas sorteadas aquela estratégia "
            "terminou à frente da melhor (perto de 50%% é empate). \"Termina "
            "em\" é a média das provas com o número de voltas mais provável. "
            "O último stint vai até o fim: as voltas dele saem da conta."
            % _tempo_prova(res.get("volta_ref_s", 0.0)))

        self.area.titulo("De onde vem o tempo (valores médios)")
        self.area.tabela(("#", "Voltas", "Tempo das voltas", "Paradas",
                          "Tempos extras", "Termina em"),
                         comp, (30, 70, 120, 90, 110, 110), altura=9)

        for a in res.get("avisos", []):
            self.area.nota("⚠ " + a)
        for n_ in res.get("notas", []):
            self.area.nota(n_)

        g = tc.GraficoBarras(self.area.corpo,
                             titulo="Atrás da melhor na linha de chegada (s)",
                             rot_y="s", casas=1, altura=200)
        self.area.grafico(g)
        g.plotar([str(i + 1) for i in range(len(res["finalistas"]))],
                 [e["delta_s"] for e in res["finalistas"]],
                 [tc.SERIE[2] if e["delta_s"] <= 0 else tc.SERIE[1]
                  for e in res["finalistas"]])
        self._desenhar_modelos()

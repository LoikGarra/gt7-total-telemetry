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
from typing import Any, Dict, List, Optional, Sequence

from . import ai
from . import analysis as an
from . import estrategia as est
from . import log
from . import tkcharts as tc
from . import tracks
from .session import Session

_reg = log.obter("paineis")

BG = "#15181d"
PANEL = "#1b2029"
FG = "#e6e9ef"
MUTED = "#7d8593"
GRADE = "#262d38"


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
        f.pack(fill="x", pady=(16, 6))
        ttk.Label(f, text=texto, font=("Segoe UI", 12, "bold")).pack(anchor="w")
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
                  font=("Segoe UI", 14, "bold")).pack(anchor="w")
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
        auto_fora = [v for v in sessao.voltas if "incompleta" in v.flags]
        if auto_fora:
            self.nota("Fora do relatório automaticamente: "
                      + "; ".join("volta %d (%s)"
                                  % (v.numero,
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
        if comp or boxes:
            linhas = []
            if comp and not stints:
                aviso = "" if comp["coerente"] else "  ← não bate com o informado"
                linhas.append("Aderência medida (G lateral sustentado %.2f G) sugere "
                              "pneu na faixa %s.%s"
                              % (comp["g_lateral_p98"], comp["faixa"], aviso))
            if boxes:
                linhas.append("Possíveis paradas nos boxes: "
                              + "; ".join("volta %d (%s)"
                                          % (b["volta"], ", ".join(b["sinais"]))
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
        if corr:
            largura_txt = (" Faixa de asfalto estimada com %d voltas, largura "
                           "média de %s m." % (corr["voltas_usadas"],
                                               tc.num(corr["largura_media"], 1)))
            if max(corr["largura"]) - min(corr["largura"]) < 0.5:
                largura_txt += (" Suas voltas seguiram praticamente a mesma "
                                "linha, então a faixa mostrada é pouco mais que "
                                "a largura do carro — varie o traçado em mais "
                                "voltas para a estimativa abrir.")
        self.nota("Melhor volta (V%d) sobre os limites estimados da pista.%s"
                  % (melhor.numero, largura_txt))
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
            gmax = tc.GraficoLinhas(self.corpo, titulo="Temperatura MÁXIMA por volta",
                                    rot_x="volta", rot_y="°C", altura=230,
                                    faixa_y=fx, fmt_x=lambda v: "V%d" % round(v))
            gmin = tc.GraficoLinhas(self.corpo, titulo="Temperatura MÍNIMA por volta",
                                    rot_x="volta", rot_y="°C", altura=230,
                                    faixa_y=fx, fmt_x=lambda v: "V%d" % round(v))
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
                rot_x="volta", rot_y="°C", altura=200,
                fmt_x=lambda v: "V%d" % round(v))
            self.grafico(gamp)
            gamp.plotar(evol["voltas"],
                        [(an.RODA_LABEL[r], tc.CORES_RODA[r],
                          evol["amplitude_" + r]) for r in an.RODAS])

        # ---- volta a volta ----
        self.titulo("Volta a volta")
        linhas = []
        for v in sessao.voltas:
            st = an.estatisticas_volta(v)
            if not st:
                continue
            delta = "—"
            if v.incluida and not v.parcial and st["tempo_ms"] > 0 and resumo["melhor_ms"]:
                d = st["tempo_ms"] - resumo["melhor_ms"]
                delta = "—" if d == 0 else "+" + tc.num(d / 1000, 3)
            linhas.append([
                "V%d%s" % (v.numero, " (parcial)" if v.parcial else ""),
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
class PainelVoltas(ttk.Frame):
    """Escolhe uma volta e mostra o detalhe só dela."""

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
        self.area = Rolavel(self)
        self.area.pack(fill="both", expand=True)
        self.sessao: Optional[Session] = None
        self._voltas: List[Any] = []

    def mostrar(self, sessao: Optional[Session]):
        self.sessao = sessao
        self.area.limpar()
        self._voltas = [v for v in (sessao.voltas if sessao else []) if v.amostras]
        if not self._voltas:
            self.cb.configure(values=[])
            self.var_volta.set("")
            ttk.Label(self.area.corpo, foreground=MUTED,
                      text="Nenhuma volta carregada.").pack(anchor="w", pady=20)
            return
        rotulos = ["V%d — %s%s" % (v.numero, v.tempo_str(),
                                   "  (parcial)" if v.parcial else "")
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
            self.lbl.configure(text="%+.3f s em relação à melhor volta (V%d)"
                                    % (d, melhor.numero))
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

        canais = ["speed_kmh", "throttle", "brake", "pos_x", "pos_z", "sway",
                  "rpm", "gear", "off_track"] + ["tyre_temp_" + r for r in an.RODAS]
        d = an.reamostrar(v, canais, n=320)
        dist = d["dist_m"]
        pontos = list(zip(d["pos_x"], d["pos_z"]))
        corr = _corredor_da_sessao(self.sessao) if self.sessao else None
        fora = [(d["pos_x"][k], d["pos_z"][k]) for k in range(len(dist))
                if d["off_track"][k] > 0.5]

        self.area.titulo("Traçado da volta")
        m = tc.MapaPista(self.area.corpo, titulo="Velocidade", altura=360,
                         unidade=" km/h")
        self.area.grafico(m)
        m.plotar(pontos, d["speed_kmh"], tc.RAMPA_SEQ, corr, marcas=fora)

        self.area.titulo("Canais")
        g1 = tc.GraficoLinhas(self.area.corpo, titulo="Velocidade", rot_x="m",
                              rot_y="km/h", casas=0, altura=230)
        self.area.grafico(g1)
        g1.plotar(dist, [("Velocidade", tc.SERIE[0], d["speed_kmh"])])

        g2 = tc.GraficoLinhas(self.area.corpo, titulo="Pedais", rot_x="m",
                              rot_y="%", casas=0, altura=210, faixa_y=(0, 100))
        self.area.grafico(g2)
        g2.plotar(dist, [("Acelerador", tc.SERIE[2], d["throttle"]),
                         ("Freio", tc.SERIE[1], d["brake"])])

        g3 = tc.GraficoLinhas(self.area.corpo, titulo="Aceleração lateral",
                              rot_x="m", rot_y="m/s²", altura=200,
                              linha_zero=True)
        self.area.grafico(g3)
        g3.plotar(dist, [("Lateral", tc.SERIE[0], d["sway"])])

        g4 = tc.GraficoLinhas(self.area.corpo, titulo="Rotação e marcha",
                              rot_x="m", rot_y="rpm", casas=0, altura=200)
        self.area.grafico(g4)
        g4.plotar(dist, [("RPM", tc.SERIE[3], d["rpm"])])

        g5 = tc.GraficoLinhas(self.area.corpo,
                              titulo="Temperatura dos pneus nesta volta",
                              rot_x="m", rot_y="°C", altura=230)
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
                                  linha_zero=True)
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
    def _rot_volta(v) -> str:
        marca = (" [%s]" % v.rotulo_flags()) if v.flags else ""
        return "V%d — %s%s%s" % (v.numero, v.tempo_str(),
                                 "  (parcial)" if v.parcial else "", marca)

    def _sessao_a(self):
        i = self.cb_sa.current()
        if i < 0:
            return
        self.sA = self._obter(self._itens[i]["caminho"])
        self._voltas_a = [v for v in self.sA.voltas if v.amostras]
        self.cb_va.configure(values=[self._rot_volta(v) for v in self._voltas_a])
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
        self.cb_vb.configure(values=[self._rot_volta(v) for v in self._voltas_b])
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
            self.lbl_ia.configure(text=motivos, foreground="#e8474b")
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
        ttk.Label(cab, font=("Segoe UI", 13, "bold"),
                  text="A: V%d %s  ×  B: V%d %s   (%+.3f s)"
                       % (vA.numero, vA.tempo_str(), vB.numero, vB.tempo_str(),
                          dif)).pack(anchor="w")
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
            tk.Label(quadro, text=self._texto_ia, bg=PANEL, fg="#e6e9ef",
                     justify="left", anchor="w", wraplength=980,
                     font=("Segoe UI", 10), padx=12, pady=10).pack(fill="x")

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
        dA = an.reamostrar(vA, canais, n=320, dist_total=total)
        dB = an.reamostrar(vB, canais, n=320, dist_total=total)
        dist = dA["dist_m"]

        self.area.titulo("Volta a volta, ponto a ponto")
        delta = [(dA["t_ms"][i] - dB["t_ms"][i]) / 1000.0 for i in range(len(dist))]
        gd = tc.GraficoLinhas(self.area.corpo, titulo="Delta acumulado (A − B)",
                              rot_x="m", rot_y="s", casas=3, altura=230,
                              linha_zero=True)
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
                                 linha_zero=(canal == "sway"))
            self.area.grafico(g)
            g.plotar(dist, [("A", tc.SERIE[0], dA[canal]),
                            ("B", tc.SERIE[1], dB[canal])])

        self.area.titulo("Térmica dos pneus nas duas voltas")
        for r in an.RODAS:
            g = tc.GraficoLinhas(self.area.corpo, titulo=an.RODA_LABEL[r],
                                 rot_x="m", rot_y="°C", altura=190)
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
    """Estima os limites do asfalto a partir de todas as voltas incluídas."""
    voltas = sessao.voltas_incluidas
    if len(voltas) < 1:
        return None
    ref = max(voltas, key=lambda v: v.distancia_m)
    total = ref.distancia_m
    tracados, marcas = [], []
    for v in voltas:
        d = an.reamostrar(v, ["pos_x", "pos_z", "off_track"], n=n,
                          dist_total=total)
        tracados.append(list(zip(d["pos_x"], d["pos_z"])))
        marcas.append([1 if x > 0.4 else 0 for x in d["off_track"]])
    try:
        return tracks.corredor(tracados, marcas, n=n)
    except Exception:
        # O tracado some do grafico sem explicacao quando isto falha.
        _reg.exception("falha ao montar o corredor da pista (%d voltas)",
                       len(tracados))
        return None


class PainelEstrategia(ttk.Frame):
    """Aba de estratégia: o que os treinos dizem sobre como fazer a corrida.

    A leitura útil não é o primeiro lugar da lista — é a **faixa**. Duas
    estratégias cujas faixas p10–p90 se sobrepõem quase todas não estão
    ordenadas por nada que o treino consiga medir, e a aba diz isso em vez de
    fingir que a diferença de 0,2 s significa alguma coisa.
    """

    def __init__(self, master):
        super().__init__(master)
        self.sessao: Optional[Session] = None
        self._modelos: Dict[str, Any] = {}

        topo = ttk.LabelFrame(self, text="A prova")
        topo.pack(fill="x", pady=(0, 6))

        self.var_voltas = tk.IntVar(value=30)
        self.var_pmin = tk.IntVar(value=1)
        self.var_pmax = tk.IntVar(value=2)
        self.var_perda = tk.DoubleVar(value=22.0)
        self.var_troca = tk.DoubleVar(value=8.0)
        self.var_reab = tk.DoubleVar(value=2.5)
        self.var_tanque = tk.DoubleVar(value=100.0)
        self.var_mcons = tk.DoubleVar(value=1.0)
        self.var_mdesg = tk.DoubleVar(value=1.0)
        self.var_obrig = tk.StringVar(value="")

        campos = [
            ("Voltas", self.var_voltas, 6),
            ("Paradas mín.", self.var_pmin, 5),
            ("Paradas máx.", self.var_pmax, 5),
            ("Perda no pit (s)", self.var_perda, 7),
            ("Troca de pneu (s)", self.var_troca, 7),
            ("Reabastece (L/s)", self.var_reab, 7),
            ("Tanque (L)", self.var_tanque, 7),
            ("Consumo ×", self.var_mcons, 6),
            ("Desgaste ×", self.var_mdesg, 6),
        ]
        for i, (rot, var, larg) in enumerate(campos):
            lin, col = divmod(i, 5)
            ttk.Label(topo, text=rot + ":").grid(row=lin, column=col * 2,
                                                 sticky="e", padx=(8, 2), pady=2)
            ttk.Entry(topo, textvariable=var, width=larg).grid(
                row=lin, column=col * 2 + 1, sticky="w", pady=2)

        ttk.Label(topo, text="Compostos obrigatórios:").grid(
            row=2, column=0, columnspan=2, sticky="e", padx=(8, 2), pady=2)
        self.cb_obrig = ttk.Combobox(topo, textvariable=self.var_obrig,
                                     width=26, state="readonly", values=[""])
        self.cb_obrig.grid(row=2, column=2, columnspan=2, sticky="w", pady=2)

        barra = ttk.Frame(self)
        barra.pack(fill="x", pady=(0, 6))
        ttk.Button(barra, text="Calcular estratégias",
                   command=self._calcular).pack(side="left")
        self.lbl = ttk.Label(barra, foreground=MUTED, text="")
        self.lbl.pack(side="left", padx=(10, 0))

        self.area = Rolavel(self)
        self.area.pack(fill="both", expand=True)

    # ------------------------------------------------------------------
    def mostrar(self, sessao: Optional[Session]):
        self.sessao = sessao
        self.area.limpar()
        if sessao is None:
            ttk.Label(self.area.corpo, foreground=MUTED,
                      text="Abra uma sessão de treino para calcular "
                           "estratégias.").pack(anchor="w", pady=20)
            return
        self._modelos = est.modelos_da_sessao(sessao)
        nomes = sorted(self._modelos)
        self.cb_obrig.configure(values=[""] + nomes)
        self._desenhar_diagnostico(sessao)
        if not self._modelos:
            self.area.titulo("Falta rotular os pneus")
            self.area.nota(
                "A estratégia sai dos tempos de treino de CADA composto, e "
                "para isso o programa precisa saber qual pneu estava em cada "
                "stint. Vá na aba Sessão, botão \"Pneus / stints...\", e "
                "rotule os stints desta sessão.")
            return
        self._desenhar_modelos()

    def _desenhar_diagnostico(self, sessao):
        """O que o treino já cobre e o que falta rodar.

        Fica no topo de propósito: é a informação útil ENQUANTO você ainda
        está na pista e dá para completar a sessão.
        """
        dg = est.diagnostico_treino(sessao)
        if not dg["compostos"] and not dg["stints_sem_rotulo"]:
            return
        self.area.titulo("Cobertura do treino")
        if dg["total"]:
            cor = GREEN if dg["prontos"] == dg["total"] else "#c98500"
            tk.Label(self.area.corpo, bg=PANEL, fg=cor,
                     text="%d de %d composto(s) com treino suficiente"
                          % (dg["prontos"], dg["total"]),
                     font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(2, 4))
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
                       "%.0f L" % c["amplitude_carga"],
                       "; ".join(c["pendencias"]) or "—"])
        self.area.tabela(("Composto", "Pronto", "Stints", "Voltas",
                          "Cargas usadas", "Amplitude", "O que falta"), ln,
                         (130, 60, 55, 55, 110, 80, 420), altura=7)
        if dg["prontos"] < dg["total"]:
            self.area.nota(
                "A amplitude de carga é o que permite separar o desgaste do "
                "pneu do alívio do tanque. Dentro de um stint os dois andam "
                "juntos (correlação −0,99999 medida nos dados reais daqui), "
                "então só dois stints do mesmo composto com tanques bem "
                "diferentes resolvem — 30 L de diferença já bastam.")

    # ------------------------------------------------------------------
    def _desenhar_modelos(self):
        self.area.titulo("O que o treino mediu")
        ln = []
        for nome, m in sorted(self._modelos.items()):
            sep = m.get("combustivel_separavel")
            ln.append([nome,
                       "%d em %d stint(s)" % (m["n_voltas"], m.get("n_stints", 1)),
                       m.get("forma", "?"),
                       "%+.3f s" % est.degradacao_por_volta(m),
                       ("%+.4f s" % est.ganho_por_litro(m)) if sep
                       else "não separável",
                       tc.num(m.get("sigma", 0.0), 3) + " s",
                       tc.num(m.get("consumo_l_volta", 0.0), 2) + " L",
                       "%.0f" % (m.get("idade_max_treinada", 0) + 1)])
        self.area.tabela(("Composto", "Voltas de treino", "Curva",
                          "Pneu (s/volta)", "Combustível (s/litro)",
                          "Desvio da pilotagem", "Consumo",
                          "Treinado até"), ln,
                         (130, 110, 85, 105, 130, 120, 75, 85), altura=6)
        self.area.nota(
            "A curva é escolhida pelos dados (reta, parábola ou com joelho), "
            "pelo critério AICc — que mede o ajuste descontando o preço de "
            "cada parâmetro. R² sozinho sempre elegeria a mais complexa.")

        nao_sep = [n for n, m in self._modelos.items()
                   if not m.get("combustivel_separavel")]
        if nao_sep:
            self.area.nota(
                "Sem separação pneu/combustível em: %s. Dentro de um stint os "
                "dois andam juntos (a volta 5 sempre tem 5 voltas de pneu E 5 "
                "de tanque queimado), então a coluna do pneu está na verdade "
                "misturada. Para separar, rode um stint desse composto com "
                "carga de combustível bem diferente." % ", ".join(sorted(nao_sep)))

        # regressão de cada composto
        g = tc.GraficoLinhas(self.area.corpo,
                             titulo="Tempo de volta ao longo do stint",
                             rot_x="volta do stint", rot_y="s", casas=2,
                             altura=260)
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
            g.plotar(list(range(maior)), series)

    # ------------------------------------------------------------------
    def _calcular(self):
        if not self._modelos:
            self.lbl.configure(text="rotule os pneus dos stints primeiro",
                               foreground="#e8474b")
            return
        try:
            corrida = est.Corrida(
                max(1, int(self.var_voltas.get())),
                paradas_min=max(0, int(self.var_pmin.get())),
                paradas_max=max(0, int(self.var_pmax.get())),
                compostos_disponiveis=sorted(self._modelos),
                compostos_obrigatorios=([self.var_obrig.get()]
                                        if self.var_obrig.get() else []),
                perda_pit_s=float(self.var_perda.get()),
                troca_pneu_s=float(self.var_troca.get()),
                reabastece_l_por_s=float(self.var_reab.get()),
                tanque_l=float(self.var_tanque.get()),
                mult_consumo=float(self.var_mcons.get()),
                mult_desgaste=float(self.var_mdesg.get()),
            )
        except (TypeError, ValueError) as exc:
            self.lbl.configure(text="parâmetro inválido: %s" % exc,
                               foreground="#e8474b")
            return

        self.lbl.configure(text="calculando...", foreground=MUTED)
        self.update_idletasks()
        res = est.avaliar(corrida, self._modelos, finalistas=8, n_mc=3000)
        self.lbl.configure(text="", foreground=MUTED)

        self.area.limpar()
        self._desenhar_modelos()
        if "erro" in res:
            self.area.titulo("Não deu para calcular")
            self.area.nota(res["erro"])
            return

        self.area.titulo("Estratégias")
        self.area.nota("%d combinações viáveis; as %d melhores foram para o "
                       "Monte Carlo (%s)."
                       % (res["n_candidatas"], len(res["finalistas"]),
                          corrida.resumo()))
        ln = []
        for e in res["finalistas"]:
            mc = e["mc"]
            ln.append([est.descrever(e),
                       str(e["paradas"]),
                       est.tempo_str(mc["mediana_s"]),
                       "%+.2f s" % e["delta_s"] if e["delta_s"] else "—",
                       "%.1f – %.1f s" % (mc["p10_s"], mc["p90_s"]),
                       "%.0f%%" % e["prob_melhor"]])
        self.area.tabela(("Estratégia", "Paradas", "Tempo provável",
                          "Diferença", "Faixa p10–p90", "Vence a 1ª"), ln,
                         (300, 70, 120, 90, 150, 90), altura=10)

        melhor = res["melhor"]["mc"]
        faixa = melhor["p90_s"] - melhor["p10_s"]
        self.area.nota(
            "A faixa da melhor estratégia tem %.1f s de largura. Qualquer "
            "diferença menor que isso entre duas linhas está dentro do ruído "
            "— a coluna \"Vence a 1ª\" é a leitura honesta: perto de 50%% "
            "significa empate técnico." % faixa)

        for a in res.get("avisos", []):
            self.area.nota("⚠ " + a)

        g = tc.GraficoBarras(self.area.corpo,
                             titulo="Tempo provável — diferença para a melhor",
                             rot_y="s", casas=2, altura=220)
        self.area.grafico(g)
        g.plotar([str(i + 1) for i in range(len(res["finalistas"]))],
                 [e["delta_s"] for e in res["finalistas"]],
                 [tc.SERIE[2] if e["delta_s"] <= 0 else tc.SERIE[1]
                  for e in res["finalistas"]])

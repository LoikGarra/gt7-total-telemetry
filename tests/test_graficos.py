"""Zoom e cursor ligado nos gráficos, e o mapa que segue o carro (0.9.0)."""

import math
import os
import sys
import tkinter as tk
import types
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))
sys.path.insert(0, AQUI)

from gt7 import tkcharts as tc  # noqa: E402


class Membro:
    """Um gráfico de mentira, para a `Sincronia` sem Tk."""

    fila = []                       # o "ocioso" do Tk: roda quando o teste pede

    def __init__(self, x0, x1):
        self.faixa = (x0, x1)
        self.zooms = 0
        self.cursores = []

    def winfo_exists(self):
        return True

    def faixa_dados(self):
        return self.faixa

    def _ao_zoom(self):
        self.zooms += 1

    def _ao_cursor(self, x):
        self.cursores.append(x)

    def after_idle(self, f):
        Membro.fila.append(f)
        return "x"


def ocioso():
    while Membro.fila:
        Membro.fila.pop(0)()


class Decimar(unittest.TestCase):

    def test_interpolar(self):
        x, y = [0, 10, 20], [0, 100, 50]
        self.assertEqual(tc.interpolar(x, y, 10), 100)
        self.assertEqual(tc.interpolar(x, y, 5), 50)
        self.assertEqual(tc.interpolar(x, y, 15), 75)
        self.assertEqual(tc.interpolar(x, y, -5), 0)        # fora: a ponta
        self.assertEqual(tc.interpolar(x, y, 99), 50)
        self.assertIsNone(tc.interpolar([], [], 1))

    def test_poucos_pontos_vem_todos_com_as_pontas_exatas(self):
        x = [0, 1, 2, 3, 4, 5]
        y = [0, 10, 20, 30, 40, 50]
        xs, ys = tc.decimar(x, y, 1.5, 4.5, 100)
        self.assertEqual(xs, [1.5, 2, 3, 4, 4.5])
        self.assertEqual(ys, [15, 20, 30, 40, 45])

    def test_muitos_pontos_ficam_com_os_picos(self):
        n = 10000
        x = [i * 0.4 for i in range(n)]
        y = [50 + 40 * math.sin(i / 50.0) for i in range(n)]
        y[3333] = 100.0                       # pico de uma amostra só
        y[7777] = -5.0
        xs, ys = tc.decimar(x, y, x[0], x[-1], 200)
        self.assertLessEqual(len(xs), 2 * 200 + 2)
        self.assertIn(100.0, ys)
        self.assertIn(-5.0, ys)
        self.assertEqual(xs, sorted(xs))      # na ordem: a linha não volta

    def test_zero_sem_sinal(self):
        self.assertEqual(tc.num(-0.0, 3), "0,000")
        self.assertEqual(tc.num(-1e-9, 3), "0,000")       # o zero do eixo
        self.assertEqual(tc.num(-0.0006, 3), "-0,001")
        self.assertEqual(tc.num(-1.5, 1), "-1,5")

    def test_janela_fora_dos_dados(self):
        self.assertEqual(tc.decimar([0, 1, 2], [1, 2, 3], 5, 9, 100), ([], []))
        self.assertEqual(tc.decimar([0, 1, 2], [1, 2, 3], 2, 2, 100), ([], []))


class Sincronia(unittest.TestCase):

    def setUp(self):
        self.s = tc.Sincronia()
        self.a, self.b = Membro(0, 4000), Membro(10, 3900)
        self.s.inscrever(self.a)
        self.s.inscrever(self.b)

    def test_limites_e_tudo(self):
        self.assertEqual(self.s.limites(), (0, 4000))
        self.assertEqual(self.s.visivel(), (0, 4000))
        self.assertEqual(self.s.percentual(), 100)

    def test_ampliar_avisa_todos_e_mede_o_zoom(self):
        pcts = []
        self.s.ao_mudar(pcts.append)
        self.s.ampliar(1000, 1400)
        self.assertEqual(self.s.faixa, (1000, 1400))
        ocioso()
        self.assertEqual((self.a.zooms, self.b.zooms), (1, 1))
        self.assertEqual(pcts, [1000])        # 4000 m em 400 m
        self.s.tudo()
        self.assertIsNone(self.s.faixa)
        ocioso()
        self.assertEqual(pcts[-1], 100)

    def test_varios_zooms_seguidos_redesenham_uma_vez(self):
        # a roda manda vários eventos antes de o Tk ficar ocioso
        for _ in range(5):
            self.s.zoom(1.25)
        ocioso()
        self.assertEqual((self.a.zooms, self.b.zooms), (1, 1))
        self.assertAlmostEqual(self.s.faixa[1] - self.s.faixa[0], 4000 / 1.25 ** 5)

    def test_preso_dentro_dos_dados_e_com_largura_minima(self):
        self.s.ampliar(-300, 200)             # passa do começo: anda para dentro
        self.assertEqual(self.s.faixa, (0, 500))
        self.s.ampliar(3900, 4500)
        self.assertEqual(self.s.faixa, (3400, 4000))
        self.s.ampliar(2000, 2001)            # 1 m: abre até o mínimo
        x0, x1 = self.s.faixa
        self.assertAlmostEqual(x1 - x0, tc.Sincronia.MINIMO)
        self.assertAlmostEqual((x0 + x1) / 2, 2000.5)
        self.s.ampliar(-100, 9000)            # mais que tudo = tudo
        self.assertIsNone(self.s.faixa)

    def test_zoom_mantem_a_ancora_no_lugar(self):
        self.s.zoom(4, ancora=1000)
        x0, x1 = self.s.faixa
        self.assertAlmostEqual(x0, 750)
        self.assertAlmostEqual(x1, 1750)
        # a âncora continua a 1/4 da largura, como estava em 0..4000
        self.assertAlmostEqual((1000 - x0) / (x1 - x0), 0.25)
        self.s.zoom(0.1)                       # afasta além de tudo
        self.assertIsNone(self.s.faixa)

    def test_deslocar(self):
        self.s.deslocar(0.5)                   # sem zoom não há para onde
        self.assertIsNone(self.s.faixa)
        self.s.ampliar(1000, 2000)
        self.s.deslocar(0.5)
        self.assertEqual(self.s.faixa, (1500, 2500))
        self.s.deslocar(-10)
        self.assertEqual(self.s.faixa, (0, 1000))

    def test_cursor_vai_para_todos_e_os_mortos_saem(self):
        self.s.mover_cursor(123.0)
        self.assertEqual(self.a.cursores, [123.0])
        self.assertEqual(self.b.cursores, [123.0])
        self.b.winfo_exists = lambda: False
        self.s.mover_cursor(None)
        self.assertEqual(self.a.cursores, [123.0, None])
        self.assertEqual(self.b.cursores, [123.0])


class ComTk(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.raiz = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest("sem display: %s" % exc)
        cls.raiz.geometry("900x700+20+20")

    @classmethod
    def tearDownClass(cls):
        cls.raiz.destroy()

    def tearDown(self):
        for w in self.raiz.winfo_children():
            w.destroy()


class Graficos(ComTk):

    def _par(self):
        s = tc.Sincronia()
        x = [i * 0.8 for i in range(5000)]
        g1 = tc.GraficoLinhas(self.raiz, titulo="Velocidade", rot_x="m",
                              rot_y="km/h", altura=200, sincronia=s)
        g2 = tc.GraficoLinhas(self.raiz, titulo="Pedais", rot_x="m", rot_y="%",
                              altura=200, faixa_y=(0, 100), sincronia=s)
        for g in (g1, g2):
            g.pack(fill="x")
        self.raiz.update()
        g1.plotar(x, [("Velocidade", tc.SERIE[0], [100 + v / 40 for v in x])])
        g2.plotar(x, [("Freio", tc.SERIE[1], [(v / 40) % 100 for v in x])])
        self.raiz.update()
        return s, g1, g2, x

    @staticmethod
    def _ev(**k):
        k.setdefault("y", 100)
        return types.SimpleNamespace(**k)

    def test_cursor_de_um_aparece_nos_dois(self):
        s, g1, g2, _x = self._par()
        px = (g1._px[0] + g1._px[1]) / 2
        g1._hover(self._ev(x=px))
        alvo = g1._x_de(px)
        self.assertAlmostEqual(s.cursor, alvo)
        for g in (g1, g2):
            self.assertEqual(g.itemcget(g._cross, "state"), "normal")
            self.assertAlmostEqual(g.coords(g._cross)[0], px, delta=1)
        self.assertIn("Velocidade  %s" % tc.num(100 + alvo / 40, 1),
                      g1.itemcget(g1._tip, "text"))
        g1._saiu()
        self.assertEqual(g2.itemcget(g2._cross, "state"), "hidden")

    def test_arrastar_amplia_o_trecho_e_duplo_clique_volta(self):
        s, g1, g2, _x = self._par()
        p0, p1 = g1._px
        a, b = p0 + 100, p0 + 300
        xa, xb = g1._x_de(a), g1._x_de(b)
        g1._apertou(self._ev(x=a))
        g1._arrastou(self._ev(x=b))
        self.assertEqual(g1.itemcget(g1._selecao, "state"), "normal")
        g1._soltou(self._ev(x=b))
        self.raiz.update()
        self.assertAlmostEqual(s.faixa[0], xa, delta=0.01)
        self.assertAlmostEqual(s.faixa[1], xb, delta=0.01)
        self.assertEqual(g2._vx, s.faixa)      # o outro foi junto
        # um clique sem arrastar não amplia
        g1._apertou(self._ev(x=a))
        g1._soltou(self._ev(x=a + 2))
        self.raiz.update()
        self.assertAlmostEqual(s.faixa[0], xa, delta=0.01)
        s.tudo()
        self.raiz.update()
        self.assertIsNone(s.faixa)

    def test_roda_com_ctrl_amplia_no_mouse_e_nao_rola_a_pagina(self):
        s, g1, _g2, _x = self._par()
        p0, p1 = g1._px
        px = p0 + (p1 - p0) * 0.25
        ancora = g1._x_de(px)
        self.assertEqual(g1._roda_zoom(self._ev(x=px, delta=240)), "break")
        self.raiz.update()
        x0, x1 = s.faixa
        self.assertAlmostEqual(x1 - x0, 3999.2 / 1.25 ** 2, delta=0.5)
        self.assertAlmostEqual(g1._x_de(px), ancora, delta=0.5)
        self.assertEqual(g1._roda_anda(self._ev(x=px, delta=-120)), "break")
        self.raiz.update()
        self.assertGreater(s.faixa[0], x0)

    def test_com_zoom_a_linha_nao_vaza_do_grafico(self):
        s, g1, g2, _x = self._par()
        s.ampliar(1234.5, 1456.7)
        self.raiz.update()
        for g in (g1, g2):
            p0, p1 = g._px
            for item in g.find_all():
                if g.type(item) == "line" and g.itemcget(item, "fill") in tc.SERIE:
                    xs = g.coords(item)[0::2]
                    self.assertGreaterEqual(min(xs), p0 - 0.5)
                    self.assertLessEqual(max(xs), p1 + 0.5)

    def test_linha_em_pedacos(self):
        _s, g1, _g2, _x = self._par()
        series = [i for i in g1.find_all() if g1.type(i) == "line"
                  and g1.itemcget(i, "fill") == tc.SERIE[0]]
        self.assertGreater(len(series), 3)
        for item in series:
            self.assertLessEqual(len(g1.coords(item)) // 2, tc.PEDACO + 1)

    def test_x_fora_de_ordem_e_ordenado(self):
        g = tc.GraficoLinhas(self.raiz, altura=150)
        g.pack(fill="x")
        self.raiz.update()
        g.plotar([3, 1, 2], [("a", tc.SERIE[0], [30, 10, 20])])
        self.assertEqual(g.x, [1, 2, 3])
        self.assertEqual(g.series[0][2], [10, 20, 30])

    def test_sozinho_tambem_amplia(self):
        g = tc.GraficoLinhas(self.raiz, altura=150)
        g.pack(fill="x")
        self.raiz.update()
        g.plotar(list(range(100)), [("a", tc.SERIE[0], list(range(100)))])
        g.sinc.ampliar(10, 40)
        self.raiz.update()
        self.assertEqual(g._vx, (10, 40))


class Mapa(ComTk):

    def _mapa(self, modo_seguir=False):
        s = tc.Sincronia()
        # círculo de 150 m de raio, sentido anti-horário na tela
        n = 900
        pontos = [(150 * math.cos(2 * math.pi * k / n), 150 * math.sin(2 * math.pi * k / n))
                  for k in range(n)]
        dist = [2 * math.pi * 150 * k / n for k in range(n)]
        corr = {"borda_esq": [(160 * math.cos(2 * math.pi * k / n),
                               160 * math.sin(2 * math.pi * k / n)) for k in range(n)],
                "borda_dir": [(140 * math.cos(2 * math.pi * k / n),
                               140 * math.sin(2 * math.pi * k / n)) for k in range(n)],
                "fontes": {"borda_esq": "M" * n, "borda_dir": "E" * n}}
        m = tc.MapaPista(self.raiz, altura=400)
        m.configure(width=360)
        m.pack()
        self.raiz.update()
        m.ligar(s)
        cores = [tc.SERIE[1] if k % 100 < 20 else tc.SERIE[2] for k in range(n)]
        m.plotar(pontos, [0] * n, corredor=corr, dist=dist, cores=cores,
                 legenda=[(tc.SERIE[2], "acelerador"), (tc.SERIE[1], "freio")])
        if modo_seguir:
            m.seguir(True)
        self.raiz.update()
        return s, m, pontos, dist

    def test_seguindo_o_carro_fica_no_centro(self):
        s, m, pontos, dist = self._mapa(True)
        for k in (100, 450, 800):
            s.mover_cursor(dist[k])
            self.raiz.update()
            cx = m.canvasx(m.winfo_width() / 2.0)
            cy = m.canvasy(m.winfo_height() / 2.0)
            px, py = m._T(pontos[k])
            self.assertAlmostEqual(cx, px, delta=2)
            self.assertAlmostEqual(cy, py, delta=2)
            # a seta está no carro e aponta para a frente (sentido da volta)
            c = m.coords("carro")
            self.assertEqual(m.itemcget("carro", "state"), "normal")
            ponta = (c[0], c[1])
            frente = m._T(pontos[k + 5])
            atras = m._T(pontos[k - 5])
            d = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1])
            self.assertLess(d(ponta, frente), d(ponta, atras))
        # a barra de escala e a legenda ficam na tela
        for item in m.find_withtag("fixo"):
            x0, y0, x1, y1 = m.bbox(item)
            self.assertGreaterEqual(x0, m.canvasx(0) - 1)
            self.assertLessEqual(y1, m.canvasy(m.winfo_height()) + 1)

    def test_bordas_com_boa_resolucao_no_modo_seguir(self):
        _s, m, _p, _d = self._mapa(True)
        # 1 px por metro ou mais: os 20 m de pista viram 20 px ou mais
        self.assertGreaterEqual(m.escala_atual(), 1.0)
        poly = [i for i in m.find_all() if m.type(i) == "polygon"
                and m.itemcget(i, "fill") == "#2a3240"]
        self.assertEqual(len(poly), 1)
        textos = [m.itemcget(i, "text") for i in m.find_withtag("fixo")
                  if m.type(i) == "text"]
        self.assertIn("acelerador", textos)
        self.assertTrue(any(t.endswith(" m") for t in textos))   # a escala

    def test_zoom_do_mapa_tem_limites_e_passa_a_seguir(self):
        _s, m, _p, _d = self._mapa(False)
        m.ampliar_mapa(1000)
        self.assertEqual(m.modo, "seguir")
        self.assertEqual(m.escala, tc.MapaPista.ESCALA_MAX)
        m.ampliar_mapa(0.0001)
        self.assertEqual(m.escala, tc.MapaPista.ESCALA_MIN)
        m.seguir(False)
        self.assertEqual(m.modo, "inteira")

    def test_mouse_no_tracado_move_o_cursor(self):
        s, m, pontos, dist = self._mapa(False)
        px, py = m._T(pontos[300])
        m._hover(types.SimpleNamespace(x=px, y=py))
        self.assertAlmostEqual(s.cursor, dist[300])
        # 5 px para o lado (atravessando a pista, não ao longo dela)
        ang = 2 * math.pi * 300 / len(pontos)
        m._hover(types.SimpleNamespace(x=px + 5 * math.cos(ang),
                                       y=py + 5 * math.sin(ang)))
        self.assertAlmostEqual(s.cursor, dist[300], delta=1.01 * dist[1])
        m._saiu()
        self.assertIsNone(s.cursor)
        m._hover(types.SimpleNamespace(x=-500, y=-500))      # longe: nada
        self.assertIsNone(s.cursor)

    def _no_mouse(self, m, ev):
        """O ponto da pista (m) que está sob o mouse."""
        return m._mundo(m.canvasx(ev.x), m.canvasy(ev.y))

    def test_roda_amplia_no_ponto_do_mouse(self):
        _s, m, pontos, _d = self._mapa(False)
        modos = []
        m.ao_mudar_modo = modos.append
        px, py = m._T(pontos[200])
        ev = types.SimpleNamespace(x=px, y=py, delta=360)
        antes = self._no_mouse(m, ev)
        k0 = m._transf[0]
        self.assertEqual(m._roda(ev), "break")
        self.raiz.update()
        self.assertEqual(m.modo, "livre")          # da pista inteira: solta
        self.assertEqual(modos, ["livre"])
        self.assertAlmostEqual(m._transf[0], k0 * 1.25 ** 3, delta=1e-6)
        depois = self._no_mouse(m, ev)
        self.assertAlmostEqual(depois[0], antes[0], delta=0.5)   # metros
        self.assertAlmostEqual(depois[1], antes[1], delta=0.5)
        # de novo, noutro ponto, já na vista livre
        ev2 = types.SimpleNamespace(x=40, y=60, delta=120)
        antes = self._no_mouse(m, ev2)
        m._roda(ev2)
        depois = self._no_mouse(m, ev2)
        self.assertAlmostEqual(depois[0], antes[0], delta=0.5)
        self.assertAlmostEqual(depois[1], antes[1], delta=0.5)

    def test_roda_seguindo_continua_seguindo(self):
        s, m, _p, dist = self._mapa(True)
        s.mover_cursor(dist[100])
        ev = types.SimpleNamespace(x=50, y=70, delta=120)
        antes = self._no_mouse(m, ev)
        m._roda(ev)
        self.assertEqual(m.modo, "seguir")
        depois = self._no_mouse(m, ev)
        self.assertAlmostEqual(depois[0], antes[0], delta=0.5)
        s.mover_cursor(dist[300])                    # o cursor volta a mandar
        cx = m.canvasx(m.winfo_width() / 2.0)
        self.assertAlmostEqual(cx, m._T(m.pontos[300])[0], delta=2)

    def test_arrastar_com_o_botao_do_meio_solta_o_mapa(self):
        s, m, pontos, dist = self._mapa(True)
        modos = []
        m.ao_mudar_modo = modos.append
        s.mover_cursor(dist[100])
        self.raiz.update()
        x0, y0 = m.canvasx(0), m.canvasy(0)
        m._agarrou(types.SimpleNamespace(x=200, y=200))
        self.assertEqual(m.cget("cursor"), "fleur")
        m._arrastou(types.SimpleNamespace(x=150, y=260))
        m._soltou(types.SimpleNamespace(x=150, y=260))
        self.assertEqual(modos, ["livre"])
        self.assertEqual(m.cget("cursor"), "")
        self.assertAlmostEqual(m.canvasx(0) - x0, 50, delta=1)     # a pista andou
        self.assertAlmostEqual(m.canvasy(0) - y0, -60, delta=1)
        # o cursor dos gráficos move a seta, não a vista
        vista = (m.canvasx(0), m.canvasy(0))
        s.mover_cursor(dist[400])
        self.raiz.update()
        self.assertEqual((m.canvasx(0), m.canvasy(0)), vista)
        c = m.coords("carro")
        self.assertAlmostEqual(c[0], m._T(pontos[400])[0], delta=12)
        # a escala e a legenda continuam na tela
        for item in m.find_withtag("fixo"):
            b = m.bbox(item)
            self.assertGreaterEqual(b[0], m.canvasx(0) - 1)
            self.assertLessEqual(b[3], m.canvasy(m.winfo_height()) + 1)
        # "Seguir o carro" volta a centrar
        m.seguir(True)
        s.mover_cursor(dist[500])
        self.raiz.update()
        self.assertAlmostEqual(m.canvasx(m.winfo_width() / 2.0),
                               m._T(pontos[500])[0], delta=2)

    def test_arrastar_da_pista_inteira_mantem_o_desenho(self):
        _s, m, pontos, _d = self._mapa(False)
        antes = m._T(pontos[123])                   # na tela, na pista inteira
        m._agarrou(types.SimpleNamespace(x=100, y=100))
        self.raiz.update()
        self.assertEqual(m.modo, "livre")
        depois = m._T(pontos[123])
        tela = (depois[0] - m.canvasx(0), depois[1] - m.canvasy(0))
        self.assertAlmostEqual(tela[0], antes[0], delta=1.5)
        self.assertAlmostEqual(tela[1], antes[1], delta=1.5)
        m._soltou()

    def test_com_o_mapa_solto_o_mouse_no_tracado_move_o_cursor(self):
        s, m, pontos, dist = self._mapa(True)
        m._agarrou(types.SimpleNamespace(x=100, y=100))
        m._soltou()
        px, py = m._T(pontos[60])
        m._hover(types.SimpleNamespace(x=px - m.canvasx(0), y=py - m.canvasy(0)))
        self.assertAlmostEqual(s.cursor, dist[60])
        # seguindo o carro, não (o mapa andaria junto com o mouse)
        m.seguir(True)
        s.mover_cursor(None)
        m._hover(types.SimpleNamespace(x=10, y=10))
        self.assertIsNone(s.cursor)

    def test_legenda_explica_os_circulos(self):
        _s, m, pontos, _d = self._mapa(False)
        m.plotar(pontos, [0] * len(pontos), marcas=[pontos[10]],
                 cores=[tc.SERIE[2]] * len(pontos),
                 legenda=[(tc.SERIE[2], "acelerador")])
        textos = [m.itemcget(i, "text") for i in m.find_all() if m.type(i) == "text"]
        self.assertIn(tc.MapaPista.TEXTO_MARCAS, textos)
        m.plotar(pontos, list(range(len(pontos))), marcas=[pontos[10]])  # rampa
        textos = [m.itemcget(i, "text") for i in m.find_all() if m.type(i) == "text"]
        self.assertIn(tc.MapaPista.TEXTO_MARCAS, textos)
        m.plotar(pontos, list(range(len(pontos))))                        # sem marcas
        textos = [m.itemcget(i, "text") for i in m.find_all() if m.type(i) == "text"]
        self.assertNotIn(tc.MapaPista.TEXTO_MARCAS, textos)

    def test_sem_cursor_a_seta_some(self):
        s, m, _p, dist = self._mapa(False)
        s.mover_cursor(dist[10])
        self.assertEqual(m.itemcget("carro", "state"), "normal")
        s.mover_cursor(None)
        self.assertEqual(m.itemcget("carro", "state"), "hidden")


class AbaVoltas(ComTk):

    def test_graficos_e_mapa_ligados_com_as_amostras_brutas(self):
        import ui_inventario
        from gt7 import ui_report
        sessao = ui_inventario.sessao_sintetica()
        p = ui_report.PainelVoltas(self.raiz)
        p.pack(fill="both", expand=True)
        self.raiz.update()
        p.mostrar(sessao)
        self.raiz.update()
        v = p._voltas[p.cb.current()]
        graficos = [w for w in p.area.corpo.winfo_children()
                    if isinstance(w, tc.GraficoLinhas)]
        self.assertGreaterEqual(len(graficos), 5)
        for g in graficos:
            self.assertIs(g.sinc, p.sinc)
        self.assertIs(p.mapa.sinc, p.sinc)
        canais = [g for g in graficos if g.titulo in ("Velocidade", "Pedais")]
        for g in canais:
            self.assertEqual(len(g.x), len(v.amostras))   # nada reamostrado
        self.assertEqual(len(p.mapa.pontos), len(v.amostras))
        # a barra de zoom acompanha
        rotulos = [w for f in p.area.corpo.winfo_children()
                   for w in f.winfo_children() if w.winfo_class() == "TLabel"]
        p.sinc.zoom(2)
        self.raiz.update()
        self.assertIn("200%", [str(r.cget("text")) for r in rotulos])
        # o cursor dos gráficos põe o carro no mapa
        p.sinc.mover_cursor(v.distancia_m / 3)
        self.assertEqual(p.mapa.itemcget("carro", "state"), "normal")
        # o modo do mapa sobrevive à troca de volta
        p._modo_mapa(True)
        p.cb.current(1)
        p._desenhar()
        self.raiz.update()
        self.assertEqual(p.mapa.modo, "seguir")
        self.assertIs(p.mapa.sinc, p.sinc)
        # os botões acompanham o modo, inclusive quando o mouse o muda
        self.assertEqual(str(p.btn_seguir.cget("style")), "Accent.TButton")
        p.mapa._agarrou(types.SimpleNamespace(x=50, y=50))
        p.mapa._soltou()
        self.assertEqual(p.mapa.modo, "livre")
        self.assertEqual(str(p.btn_seguir.cget("style")), "TButton")
        self.assertEqual(str(p.btn_inteira.cget("style")), "TButton")
        p._zoom_mapa(1.5)                        # + na vista solta: continua solta
        self.assertEqual(p.mapa.modo, "livre")
        p._modo_mapa(False)
        self.assertEqual(str(p.btn_inteira.cget("style")), "Accent.TButton")
        p._zoom_mapa(1.5)                        # + na pista inteira: segue o carro
        self.assertEqual(p.mapa.modo, "seguir")
        self.assertEqual(str(p.btn_seguir.cget("style")), "Accent.TButton")

    def test_cores_dos_pedais(self):
        from gt7 import ui_report
        self.assertEqual(ui_report.cores_pedais([100, 0, 50, 0], [0, 80, 30, 0]),
                         [tc.SERIE[2], tc.SERIE[1], tc.SERIE[1], tc.TINTA])


if __name__ == "__main__":
    unittest.main()

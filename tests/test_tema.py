"""Tema da interface (`gt7/tema.py`) e o Painel mais leve (0.8.0)."""

import base64
import json
import math
import os
import shutil
import struct
import sys
import tempfile
import time
import tkinter as tk
import types
import unittest
import zlib
from tkinter import ttk

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gt7 import tema  # noqa: E402


def _decodificar(png):
    assert png[:8] == b"\x89PNG\r\n\x1a\n"
    i, dados, cab = 8, b"", None
    while i < len(png):
        n = struct.unpack(">I", png[i:i + 4])[0]
        tipo, corpo = png[i + 4:i + 8], png[i + 8:i + 8 + n]
        crc = struct.unpack(">I", png[i + 8 + n:i + 12 + n])[0]
        assert crc == zlib.crc32(tipo + corpo) & 0xFFFFFFFF, "CRC errado"
        if tipo == b"IHDR":
            cab = struct.unpack(">IIBBBBB", corpo)
        elif tipo == b"IDAT":
            dados += corpo
        i += 12 + n
    return cab, zlib.decompress(dados)


def _lento(l, a, r, p, b=None, e=1.0, bi=None, bh=2):
    """O retângulo calculado pixel a pixel, sem atalho nenhum."""
    out = bytearray()
    for y in range(a):
        out.append(0)
        for x in range(l):
            d = tema._sd_retangulo(x + .5, y + .5, l / 2, a / 2, l / 2, a / 2, r)
            dentro = max(0, min(1, .5 - d))
            pix = (0., 0., 0., 0.)
            if p:
                pix = tema._mistura(pix, tema._rgb(p), dentro)
            if b:
                miolo = max(0, min(1, .5 - (d + e)))
                pix = tema._mistura(pix, tema._rgb(b), max(0, dentro - miolo))
            if bi and y >= a - bh:
                pix = tema._mistura(pix, tema._rgb(bi), 1.0)
            out += bytes((int(round(pix[0])), int(round(pix[1])),
                          int(round(pix[2])), int(round(pix[3] * 255))))
    return bytes(out)


class Paleta(unittest.TestCase):

    def test_contraste_do_texto(self):
        # WCAG 2.1: 4,5 para texto normal, 3 para texto grande
        for nome, texto, fundo, minimo in tema.PARES_DE_TEXTO:
            self.assertGreaterEqual(tema.contraste(texto, fundo), minimo,
                                    "%s: %.2f" % (nome, tema.contraste(texto, fundo)))

    def test_cores_bem_formadas(self):
        for nome in ("FUNDO", "SUPERFICIE", "SUPERFICIE2", "SUPERFICIE3", "LINHA",
                     "LINHA_FORTE", "TEXTO", "TEXTO2", "MUDO", "APAGADO", "ACENTO",
                     "ACENTO_HOVER", "ACENTO_PRESS", "ACENTO_FUNDO", "OK", "AVISO",
                     "ERRO", "ZONA_ALERTA"):
            cor = getattr(tema, nome)
            self.assertRegex(cor, r"^#[0-9a-f]{6}$", nome)

    def test_o_azul_e_o_da_paleta_dos_graficos(self):
        from gt7 import tkcharts
        self.assertEqual(tema.ACENTO, tkcharts.SERIE[0])
        self.assertEqual(tkcharts.SERIE, ["#3987e5", "#d95926", "#199e70", "#c98500"])


class Imagens(unittest.TestCase):

    def test_png_valido(self):
        cab, dados = _decodificar(tema.retangulo_png(96, 40, 6, tema.SUPERFICIE2,
                                                     tema.LINHA_FORTE))
        self.assertEqual(cab[:4], (96, 40, 8, 6))           # RGBA 8 bits
        self.assertEqual(len(dados), 40 * (96 * 4 + 1))

    def test_atalho_igual_ao_calculo_pixel_a_pixel(self):
        for caso in [(96, 40, 6, tema.SUPERFICIE2, tema.LINHA_FORTE),
                     (256, 256, 8, tema.SUPERFICIE, tema.LINHA),
                     (96, 40, 0, tema.FUNDO, None, 1, tema.ACENTO, 2),
                     (8, 128, 4, tema.LINHA_FORTE), (10, 10, 5, tema.OK),
                     (96, 40, 6, tema.FUNDO, tema.ACENTO, 1.4)]:
            _, dados = _decodificar(tema.retangulo_png(*caso))
            self.assertEqual(dados, _lento(*caso), caso[:3])

    def test_cantos_transparentes_e_miolo_opaco(self):
        _, d = _decodificar(tema.retangulo_png(24, 24, 8, tema.SUPERFICIE))
        linha = 24 * 4 + 1
        self.assertEqual(d[1 + 3], 0)                        # canto (0,0)
        meio = 12 * linha + 1 + 12 * 4
        self.assertEqual(d[meio + 3], 255)

    def test_caixa_marcada_tem_o_visto(self):
        _, vazia = _decodificar(tema.caixa_png(16, False, tema.MUDO, tema.FUNDO))
        _, marcada = _decodificar(tema.caixa_png(16, True, tema.MUDO, tema.FUNDO))
        self.assertNotEqual(vazia, marcada)
        self.assertIn(b"\xff\xff\xff", marcada)              # o visto branco

    def test_geracao_rapida(self):
        t = time.perf_counter()
        tema.retangulo_png(256, 256, 8, tema.SUPERFICIE, tema.LINHA)
        self.assertLess(time.perf_counter() - t, 0.05)

    def test_opaca_e_a_transparente_composta_sobre_o_fundo(self):
        caso = (40, 24, 6, tema.SUPERFICIE2, tema.LINHA_FORTE)
        cab, rgb = _decodificar(tema.retangulo_png(*caso, sobre=tema.FUNDO))
        self.assertEqual(cab[3], 2)                          # RGB, sem alfa
        _, rgba = _decodificar(tema.retangulo_png(*caso))
        f = tema._rgb(tema.FUNDO)
        for y in range(24):
            for x in range(40):
                p = rgba[y * (40 * 4 + 1) + 1 + x * 4:][:4]
                q = rgb[y * (40 * 3 + 1) + 1 + x * 3:][:3]
                for c in range(3):
                    esperado = p[c] * p[3] / 255 + f[c] * (1 - p[3] / 255)
                    self.assertAlmostEqual(q[c], esperado, delta=1.01, msg=(x, y))
        self.assertEqual(tuple(rgb[1:4]), f)                 # canto: o fundo

    def test_caixa_opaca(self):
        cab, d = _decodificar(tema.caixa_png(16, True, tema.MUDO, tema.FUNDO,
                                             sobre=tema.FUNDO))
        self.assertEqual((cab[0], cab[1], cab[3]), (23, 16, 2))
        self.assertEqual(len(d), 16 * (23 * 3 + 1))
        self.assertEqual(tuple(d[1 + 22 * 3:1 + 23 * 3]), tema._rgb(tema.FUNDO))


class Aplicar(unittest.TestCase):

    def setUp(self):
        try:
            self.raiz = tk.Tk()
        except tk.TclError as exc:
            self.skipTest("sem display: %s" % exc)
        self.raiz.withdraw()

    def tearDown(self):
        self.raiz.destroy()

    def test_tema_ligado_e_estilos_existem(self):
        st = tema.aplicar(self.raiz)
        self.assertEqual(st.theme_use(), tema.NOME_TEMA)
        for estilo in ("TButton", "Accent.TButton", "TEntry", "TCombobox",
                       "TCheckbutton", "Card.TFrame", "TNotebook.Tab",
                       "Vertical.TScrollbar", "Horizontal.TScrollbar", "Treeview"):
            self.assertTrue(st.layout(estilo), estilo)
        # cada widget nasce, desenha e responde aos estados sem erro
        f = ttk.Frame(self.raiz, style="Card.TFrame", padding=10)
        f.pack()
        b = ttk.Button(f, text="Abrir", style="Accent.TButton")
        b.pack()
        e = ttk.Entry(f)
        e.pack()
        c = ttk.Combobox(f, values=["a"], state="readonly")
        c.pack()
        k = ttk.Checkbutton(f, text="x")
        k.pack()
        nb = ttk.Notebook(f)
        nb.add(ttk.Frame(nb), text="Aba")
        nb.pack()
        for w, estado in ((b, "pressed"), (b, "disabled"), (e, "focus"),
                          (k, "selected"), (c, "hover")):
            w.state([estado])
        self.raiz.update()
        # controles com a altura do texto, não da imagem (que tem 40 px)
        self.assertLess(b.winfo_reqheight(), 34)
        self.assertLess(e.winfo_reqheight(), 34)

    def test_aplicar_duas_vezes_nao_quebra(self):
        tema.aplicar(self.raiz)
        tema.aplicar(self.raiz)
        ttk.Button(self.raiz, text="ok").pack()
        self.raiz.update()

    def test_fontes_existem(self):
        tema.aplicar(self.raiz)
        from tkinter import font as tkfont
        fam = set(tkfont.families(self.raiz))
        for f in (tema.FAMILIA, tema.FAMILIA_NUM, tema.FAMILIA_DISPLAY):
            self.assertIn(f, fam)

    def test_bolinha_guardada_por_cor(self):
        a = tema.ponto(self.raiz, tema.OK)
        self.assertIs(a, tema.ponto(self.raiz, tema.OK))
        self.assertIsNot(a, tema.ponto(self.raiz, tema.ERRO))
        self.assertIsNot(a, tema.ponto(self.raiz, tema.OK, sobre=tema.SUPERFICIE))

    def test_imagens_opacas(self):
        # Com pixel semitransparente o Tk lê a tela de volta e mistura a cada
        # desenho (a troca de aba ficou mais lenta que na 0.7.1 por isso).
        # Só a seta da lista fica transparente: ela vai sobre campos de
        # cores diferentes.
        tema.aplicar(self.raiz)
        self.assertEqual(sorted(self.raiz._tema_com_alfa), ["seta", "seta_h"])

    def test_cantos_do_cartao(self):
        no, ne, so, se = tema.cantos(self.raiz, 8, tema.SUPERFICIE, tema.LINHA,
                                     tema.FUNDO)
        for img in (no, ne, so, se):
            self.assertEqual((img.width(), img.height()), (8, 8))
        fundo, sup = tema._rgb(tema.FUNDO), tema._rgb(tema.SUPERFICIE)
        linha = tema._rgb(tema.LINHA)
        self.assertEqual(tuple(no.get(0, 0)), fundo)          # fora do arco
        self.assertEqual(tuple(se.get(7, 7)), fundo)
        self.assertEqual(tuple(no.get(7, 7)), sup)            # dentro
        self.assertEqual(tuple(ne.get(0, 0)), linha)          # emenda com a borda
        self.assertEqual(tuple(so.get(0, 0)), linha)
        self.assertEqual(tuple(so.get(0, 7)), fundo)
        self.assertIs(no, tema.cantos(self.raiz, 8, tema.SUPERFICIE, tema.LINHA,
                                      tema.FUNDO)[0])

    def test_faixa_de_numeros_num_canvas_so(self):
        from gt7 import tkcharts
        tema.aplicar(self.raiz)
        self.raiz.deiconify()
        self.raiz.geometry("900x200")
        t = tkcharts.Tiles(self.raiz)
        t.pack(fill="x")
        itens = [("v%d" % i, "Número %d" % i, "%d.0" % i) for i in range(8)]
        t.definir(itens)
        self.raiz.update()
        self.assertEqual(t.winfo_children(), [])
        rot = sorted(t.itemcget(i, "text") for i in t.find_withtag("rotulo"))
        self.assertEqual(rot, sorted("NÚMERO %d" % i for i in range(8)))
        # 6 por linha, dividindo a largura; duas linhas
        caixas = [i for i in t.find_all() if t.type(i) == "rectangle"]
        self.assertEqual(len(caixas), 8)
        xs = sorted({round(t.coords(i)[0]) for i in caixas})
        self.assertEqual(len(xs), 6)
        self.assertLessEqual(max(t.coords(i)[2] for i in caixas), t.winfo_width())
        self.assertEqual(len({round(t.coords(i)[1]) for i in caixas}), 2)
        self.assertGreaterEqual(t.winfo_height(),
                                max(t.coords(i)[3] for i in caixas))
        t.atualizar("v3", "99.9")
        self.raiz.geometry("700x200")                        # redesenha
        self.raiz.update()
        textos = [t.itemcget(i, "text") for i in t.find_all() if t.type(i) == "text"]
        self.assertIn("99.9", textos)                        # o valor sobrevive
        caixas = [i for i in t.find_all() if t.type(i) == "rectangle"]
        self.assertEqual(len(caixas), 8)
        self.assertLessEqual(max(t.coords(i)[2] for i in caixas), t.winfo_width())


class PainelMaisLeve(unittest.TestCase):
    """Só a aba visível se atualiza, e o Painel não reescreve o que não
    mudou (era 24 ms por atualização, 20 vezes por segundo)."""

    @classmethod
    def setUpClass(cls):
        try:
            tk.Tk().destroy()
        except tk.TclError as exc:
            raise unittest.SkipTest("sem display: %s" % exc)
        import gt7_monitor
        cls.gm = gt7_monitor
        cls.tmp = tempfile.mkdtemp()
        with open(os.path.join(cls.tmp, "c.json"), "w") as fh:
            json.dump({}, fh)
        cls._cfg = gt7_monitor.CONFIG_PATH
        gt7_monitor.CONFIG_PATH = os.path.join(cls.tmp, "c.json")

    @classmethod
    def tearDownClass(cls):
        cls.gm.CONFIG_PATH = cls._cfg
        shutil.rmtree(cls.tmp, ignore_errors=True)

    def setUp(self):
        self.app = self.gm.App()
        self.app.withdraw()
        self.app.update()

    def tearDown(self):
        sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
        import ui_inventario
        ui_inventario.fechar(self.app)

    def _pacote(self):
        from gt7 import protocol as proto
        d = {f.name: 0 for f in proto.LAYOUTS["C"]}
        d.update(speed_kmh=180.0, current_gear=4, engine_rpm=6500.0,
                 rpm_alert_min=6800, rpm_alert_max=7000, suggested_gear=0,
                 calc_max_speed=280, throttle_pct=80.0, brake_pct=0.0, clutch=0.0,
                 lap_count=2, total_laps=0, current_lap_str="0:12.000",
                 last_lap_str="1:26.000", best_lap_str="1:25.900",
                 race_start_position=1, pre_race_num_cars=1,
                 time_of_day_str="14:00:00", fuel_level=50.0, fuel_capacity=100.0,
                 fuel_pct=50.0, boost_kpa=0.0, oil_pressure=5.0, oil_temp=100.0,
                 water_temp=85.0, ride_height_mm=80.0, powertrain="Combustao",
                 car_name="Carro", car_category_str="Gr.3", car_code=1,
                 surface_type_str="TTTT", packet_type="C",
                 flags_decoded={n: False for _, n, _ in proto.FLAGS})
        for w in ("fl", "fr", "rl", "rr"):
            d["tyre_temp_" + w] = 80.0
            d["tyre_speed_%s_kmh" % w] = 180.0
            d["slip_ratio_" + w] = 1.0
            d["susp_height_" + w] = 0.02
            d["tyre_radius_" + w] = 0.33
        return d

    def test_painel_nao_reescreve_o_que_nao_mudou(self):
        d = self._pacote()
        self.app._update_dashboard(d)
        chamadas = []
        original = tk.Canvas.itemconfigure

        def contando(cv, item, *a, **k):
            chamadas.append((cv, item))
            return original(cv, item, *a, **k)
        tk.Canvas.itemconfigure = contando
        try:
            self.app._update_dashboard(d)               # nada mudou
            self.assertEqual(chamadas, [])
            d["speed_kmh"] = 181.0                      # só a velocidade
            self.app._update_dashboard(d)
            v = self.app.lbl_speed
            self.assertEqual(chamadas, [(v.cv, v.item)])
        finally:
            tk.Canvas.itemconfigure = original
        self.assertEqual(self.app.lbl_speed.cget("text"), "181")

    def test_painel_mostra_os_valores(self):
        d = self._pacote()
        d["tyre_temp_fl"] = 105.0
        d["flags_decoded"]["car_on_track"] = True
        self.app._update_dashboard(d)
        self.assertEqual(self.app.lbl_gear.cget("text"), "4")
        self.assertEqual(self.app.race_labels["last"].cget("text"), "1:26.000")
        self.assertEqual(self.app.eng_labels["fuel"].cget("text"),
                         "50.0 L de 100 L (50%)")
        self.assertEqual(self.app.eng_labels["car"].cget("text"), "Carro")
        temp = self.app.tyre_labels["fl"][0]
        self.assertEqual(temp.cget("text"), "105.0")
        self.assertEqual(temp.cget("foreground"), self.gm.RED)
        self.assertEqual(self.app.tyre_labels["rr"][5].cget("text"), "T")
        led = self.app.leds["car_on_track"]
        self.assertEqual(led._estado, (True, self.gm.GREEN))
        self.assertEqual(led.cv.itemcget(led._dot, "image"),
                         str(tema.ponto(led.cv, self.gm.GREEN, sobre=self.gm.PANEL)))

    def test_painel_com_poucas_janelas(self):
        # Cada widget é uma janela do Windows e se redesenha ao trocar de aba
        # (perto de 1 ms cada): eram 121 no Painel, 197 ms por troca.
        def contar(w):
            return sum(1 + contar(f) for f in w.winfo_children())
        self.assertLessEqual(contar(self.app.tab_dash), 15)

    def test_cartao_estica_as_barras_e_prende_a_marcha(self):
        self.app.geometry("1300x860")
        abas = {self.app.nb.tab(t, "text"): t for t in self.app.nb.tabs()}
        self.app.nb.select(abas["Painel"])
        self.app.deiconify()
        self.app.update()
        r = self.app.rpm_bar
        cv = r.master
        W = cv.winfo_width()
        self.assertEqual(r.winfo_x() + r.winfo_width(), W - cv.MX)
        b = self.app.bar_thr
        self.assertEqual(b.winfo_x() + b.winfo_width(), W - cv.MX)
        # a marcha fica do lado direito, dentro do cartão
        x0, _y0, x1, _y1 = cv.bbox(self.app.lbl_gear.item)
        self.assertGreater(x0, W / 2)
        self.assertLessEqual(x1, W - cv.MX)
        # e todo texto cabe no cartão
        for item in cv.find_withtag("rotulo"):
            self.assertLessEqual(cv.bbox(item)[2], W, cv.itemcget(item, "text"))

    def test_so_a_aba_visivel_e_atualizada(self):
        d = self._pacote()
        chamou = []
        self.app._update_dashboard = lambda dd: chamou.append("painel")
        self.app._update_tree = lambda dd: chamou.append("campos")
        self.app.client = types.SimpleNamespace(snapshot=lambda: {
            "state": "conectado", "detected_type": "C", "packets_received": 1,
            "packets_decoded": 1, "packets_lost": 0, "decode_errors": 0,
            "heartbeats_sent": 1, "heartbeat_char": "C", "rate": 60.0,
            "last_error": "", "data": d, "raw": b"", "plain": b""})
        abas = {self.app.nb.tab(t, "text"): t for t in self.app.nb.tabs()}
        for aba, esperado in (("Painel", ["painel"]), ("Sessão", []),
                              ("Todos os campos", ["campos"]), ("Relatório", [])):
            chamou.clear()
            self.app.nb.select(abas[aba])
            self.app._update()
            self.assertEqual(chamou, esperado, aba)
        self.app.client = None

    def test_barras_enchem_o_trilho_todo(self):
        self.app.geometry("1300x860")
        abas = {self.app.nb.tab(t, "text"): t for t in self.app.nb.tabs()}
        self.app.nb.select(abas["Painel"])
        self.app.deiconify()
        self.app.update()
        b = self.app.bar_thr
        b.set(100.0, "100%")
        self.app.update()
        x0, _, x1, _ = b.coords(b._trilho)
        self.assertEqual(b.coords(b._rect)[2], x1)
        self.assertGreater(x1, b.winfo_width() * 0.85)
        b.set(50.0, "50%")
        self.assertAlmostEqual(b.coords(b._rect)[2], x0 + (x1 - x0) / 2, delta=1)

    def test_conta_giros_acende_por_faixa(self):
        r = self.app.rpm_bar
        r.set(7500, 6800, 7000)
        cores = set(r._cores)
        self.assertIn(self.gm.GREEN, cores)
        self.assertIn(self.gm.YELLOW, cores)
        self.assertIn(self.gm.RED, cores)
        r.set(1000, 6800, 7000)
        self.assertIn(tema.ZONA_ALERTA, r._cores)            # faixa apagada
        self.assertNotIn(self.gm.RED, r._cores)


if __name__ == "__main__":
    unittest.main()

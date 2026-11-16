"""Barras de pedal do Painel (0.16.0).

No replay o GT7 manda o pedal no fundo alternando 254 e 255 (99,6 e 100%)
a cada pacote — ao vivo é 255 estável, com o mesmo controle (medido em
13/11/2026). O número arredondava os dois para "100%", mas a barra usava o
valor exato e tremia uns 4 px. A barra anda agora em passos de 1%, iguais
ao número.
"""

import os
import sys
import tkinter as tk
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))


class BarraDoPedal(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            tk.Tk().destroy()
        except tk.TclError as exc:
            raise unittest.SkipTest("sem display: %s" % exc)

    def setUp(self):
        import gt7_monitor as gm
        self.gm = gm
        self.raiz = tk.Tk()
        self.raiz.withdraw()
        self.barra = gm.Bar(self.raiz, width=1020, height=18)

    def tearDown(self):
        self.raiz.destroy()

    def _desenho(self, pct):
        self.gm.pedal(self.barra, pct)
        return (tuple(self.barra.coords(self.barra._rect)),
                self.barra.itemcget(self.barra._text, "text"))

    def test_254_e_255_desenham_igual(self):
        # 254/255 = 99,6% e 255/255 = 100%: mesma barra, mesmo número
        a = self._desenho(254 * 100.0 / 255.0)
        b = self._desenho(100.0)
        self.assertEqual(a, b)
        self.assertEqual(a[1], "100%")

    def test_barra_cheia_no_fundo(self):
        coords, _ = self._desenho(254 * 100.0 / 255.0)
        x0, _y0, x1, _y1 = coords
        trilho = self.barra.coords(self.barra._trilho)
        self.assertAlmostEqual(x1 - x0, trilho[2] - trilho[0])

    def test_numero_e_barra_concordam(self):
        # meio curso: a barra é exatamente o número mostrado
        coords, texto = self._desenho(42.7)
        self.assertEqual(texto, "43%")
        trilho = self.barra.coords(self.barra._trilho)
        self.assertAlmostEqual((coords[2] - coords[0]) / (trilho[2] - trilho[0]),
                               0.43)

    def test_sem_pedal(self):
        coords, texto = self._desenho(0.3)
        self.assertEqual(texto, "0%")
        self.assertEqual(coords[2], coords[0])


if __name__ == "__main__":
    unittest.main()

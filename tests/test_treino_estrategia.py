"""A aba Estratégia mostra o que o treino cobre (0.17.0).

Uma linha por pneu × mapa CONSIDERADOS: as voltas, o consumo (medido,
desligado no treino ou não medido), quanto o tanque dura, o stint mais
longo que a prova pode pedir, a confiança e o que falta treinar. Pneu
considerado sem treino aparece como "sem treino" — é o piloto que diz o que
não vale treinar, tirando-o dos considerados. A conta exige o treino mínimo
e diz quem ficou de fora.
"""

import os
import random
import sys
import tkinter as tk
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from gt7 import analysis as an, estrategia as est, ui_report  # noqa: E402
from test_estrategia import FOTO_MACIO, MACIO, MEDIO, _sessao  # noqa: E402


def _treino(nome, base, n, consumo=3.0, mapa=None, semente=1):
    r = random.Random(semente)
    s = _sessao(nome, [base + r.gauss(0, 0.05) for _ in range(n)], consumo=consumo,
                pista="Road Atlanta")
    for v in s.voltas:
        v.mapa = mapa
    return s


def _widgets(w):
    for f in w.winfo_children():
        yield f
        yield from _widgets(f)


class Cobertura(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.raiz = tk.Tk()
        except tk.TclError as exc:
            raise unittest.SkipTest("sem display para o Tk: %s" % exc)
        cls.raiz.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.raiz.destroy()

    def setUp(self):
        self.macio = _treino(MACIO, 86.0, 12, consumo=3.0)
        self.macio.caminho = "macio.db"
        self.arquivos = {"desligado.db": _treino(MEDIO, 87.0, 8, consumo=0.0, semente=2),
                         "mapa2.db": _treino(MACIO, 86.5, 5, consumo=2.6, mapa=2,
                                             semente=3)}
        self.rotular = []
        self.p = ui_report.PainelEstrategia(self.raiz, lambda: [],
                                            self.arquivos.__getitem__,
                                            abrir_stints=lambda: self.rotular.append(1))
        self.p.pack()
        self.p.mostrar(self.macio)
        self.p.var_parada.set("30")
        self.p.var_voltas.set("30")

    def tearDown(self):
        self.p.destroy()

    def _linhas(self):
        """As linhas da tabela "O que o treino cobre" (a primeira tabela da área)."""
        self.p._recalcular_modelos()
        self.raiz.update()
        arvores = [w for w in _widgets(self.p.area.corpo) if w.winfo_class() == "Treeview"]
        t = arvores[0]
        cab = [t.heading(c, "text") for c in t["columns"]]
        self.assertEqual(cab[0], "Pneu")
        self.assertIn("Confiança", cab)
        return [dict(zip(cab, t.item(i, "values"))) for i in t.get_children()]

    def _textos(self):
        return [str(w.cget("text")) for w in _widgets(self.p.area.corpo)
                if w.winfo_class() in ("TLabel", "Label")]

    def test_considerados_sem_treino_aparecem(self):
        linhas = self._linhas()
        por = {(l["Pneu"], l["Mapa"]): l for l in linhas}
        self.assertEqual(por[(MACIO, "1 (não marcado)")]["Confiança"], "média")
        self.assertEqual(por[(MACIO, "1 (não marcado)")]["Consumo"], "3,00 L/volta")
        self.assertEqual(por[(MACIO, "1 (não marcado)")]["Tanque dura"], "33 voltas")
        # Duro e Médio (sem nenhum treino) entram como "sem treino"
        self.assertEqual(por[("Duro", "1")]["Confiança"], "sem treino")
        self.assertEqual(por[("Médio", "1")]["Confiança"], "sem treino")
        self.assertTrue(any("com o treino mínimo para esta prova" in t
                            for t in self._textos()))

    def test_tirar_dos_considerados_tira_da_tabela(self):
        self.p.var_permitidos.set("Só alguns")
        self.p.sel_permitidos.marcar(["Macio"])
        pneus = {l["Pneu"] for l in self._linhas()}
        self.assertEqual(pneus, {MACIO})

    def test_consumo_desligado_e_mapa_com_pouco_treino(self):
        self.p._outras = ["desligado.db", "mapa2.db"]
        por = {(l["Pneu"], l["Mapa"]): l for l in self._linhas()}
        desl = por[(MEDIO, "1 (não marcado)")]
        self.assertEqual(desl["Consumo"], "desligado no treino")
        self.assertEqual(desl["Tanque dura"], "a prova toda?")
        m2 = por[(MACIO, "2")]
        self.assertEqual(m2["Confiança"], "insuficiente")
        self.assertEqual(m2["Voltas"], "5")
        # o médio com o consumo desligado pede o tanque
        self.assertIn(MEDIO, self.p._autonomia)
        self.p._autonomia[MEDIO].set("10")
        por = {(l["Pneu"], l["Mapa"]): l for l in self._linhas()}
        self.assertEqual(por[(MEDIO, "1 (não marcado)")]["Tanque dura"],
                         "10 voltas (informado)")
        self.assertEqual(por[(MEDIO, "1 (não marcado)")]["Stint mais longo da prova"],
                         "10 voltas")

    def test_a_conta_tira_o_insuficiente_e_diz(self):
        self.p._outras = ["mapa2.db"]
        self.p._recalcular_modelos()
        res = self.p.calcular_agora()
        self.assertNotIn("erro", res)
        self.assertEqual(res["confianca"][MACIO + " · mapa 2"]["nivel"], "insuficiente")
        self.assertTrue(all(c != MACIO + " · mapa 2"
                            for e in res["finalistas"] for c, _n in e["stints"]))
        self.raiz.update()
        self.assertTrue(any("fica fora da conta" in t for t in self._textos()))

    def test_vida_informada_diminui_o_que_falta(self):
        self.p._outras = ["mapa2.db"]
        por = {(l["Pneu"], l["Mapa"]): l for l in self._linhas()}
        self.assertEqual(por[(MACIO, "2")]["Confiança"], "insuficiente")
        self.p._pneus[MACIO]["vida"].set("15")             # 5 × 3 = 15
        por = {(l["Pneu"], l["Mapa"]): l for l in self._linhas()}
        self.assertNotEqual(por[(MACIO, "2")]["Confiança"], "insuficiente")

    def test_botao_rotular_abre_os_stints(self):
        botoes = [w for w in _widgets(self.p) if w.winfo_class() == "TButton"
                  and w.cget("text") == "Rotular pneus e mapas..."]
        self.assertTrue(botoes)
        botoes[0].invoke()
        self.assertEqual(self.rotular, [1])

    def test_sem_callback_sem_botao(self):
        p = ui_report.PainelEstrategia(self.raiz, lambda: [], lambda c: None)
        try:
            self.assertFalse([w for w in _widgets(p) if w.winfo_class() == "TButton"
                              and w.cget("text") == "Rotular pneus e mapas..."])
        finally:
            p.destroy()


class ConsumoDoStint(unittest.TestCase):

    def test_ligado_desligado_e_sem_dado(self):
        self.assertAlmostEqual(an.consumo_do_stint(_treino(MACIO, 86.0, 5, consumo=3.2).voltas),
                               3.2, places=6)
        self.assertEqual(an.consumo_do_stint(_treino(MACIO, 86.0, 5, consumo=0.0).voltas), 0.0)
        self.assertIsNone(an.consumo_do_stint([]))


if __name__ == "__main__":
    unittest.main()

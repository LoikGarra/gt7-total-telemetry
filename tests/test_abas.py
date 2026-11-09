"""Montagem das abas de relatório e o custo do diagrama G-G (0.15.0).

Abrir uma sessão montava Relatório, Voltas e Estratégia de uma vez (1,5 a
2,8 s com as sessões reais); agora cada uma é montada quando fica à vista.
"""

import json
import os
import shutil
import sys
import tempfile
import tkinter as tk
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from gt7 import log, session as ses, tkcharts as tc, tracks  # noqa: E402


class _ComTk(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            tk.Tk().destroy()
        except tk.TclError as exc:
            raise unittest.SkipTest("sem display: %s" % exc)


class DiagramaGGLeve(_ComTk):

    def _itens(self, pontos):
        raiz = tk.Tk()
        raiz.withdraw()
        try:
            g = tc.DiagramaGG(raiz, altura=320)
            # janela escondida tem 1 px: o tamanho vem fixo
            g.winfo_width = lambda: 600
            g.winfo_height = lambda: 320
            g.plotar(pontos)
            itens = len(g.find_all())
            self.assertGreater(itens, 10)          # desenhou de fato
            return itens
        finally:
            raiz.destroy()

    def test_pontos_sobrepostos_viram_um(self):
        # 1200 instantes quase no mesmo lugar: poucos círculos
        import random
        r = random.Random(1)
        juntos = [(0.5 + r.uniform(-0.005, 0.005), 0.5 + r.uniform(-0.005, 0.005),
                   150.0 + r.random()) for _ in range(1200)]
        self.assertLess(self._itens(juntos), 60)

    def test_pontos_separados_aparecem_todos(self):
        import math
        separados = [(1.5 * math.cos(2 * math.pi * k / 200), 1.5 * math.sin(2 * math.pi * k / 200),
                      100.0 + k) for k in range(200)]
        base = self._itens([separados[0]])
        self.assertEqual(self._itens(separados) - base, 199)


class AbasMontadasSoQuandoAbertas(_ComTk):

    def setUp(self):
        import gt7_monitor as gm
        from test_estrategia import FOTO_MACIO, MACIO, _sessao
        self.gm = gm
        self.tmp = tempfile.mkdtemp()
        self.orig = (gm.CONFIG_PATH, gm.SESSION_DIR, ses.SESSION_DIR, log.DIR_LOGS,
                     tracks.PISTAS_USUARIO)
        cfg = os.path.join(self.tmp, "cfg.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"ip": "192.168.0.10"}, fh)
        gm.CONFIG_PATH = cfg
        gm.SESSION_DIR = ses.SESSION_DIR = self.tmp
        log.DIR_LOGS = os.path.join(self.tmp, "logs")
        tracks.PISTAS_USUARIO = os.path.join(self.tmp, "pu.json")
        self.app = gm.App()
        self.app.withdraw()
        self.montados = []
        for nome in ("painel_sessao", "painel_voltas", "painel_estr"):
            painel = getattr(self.app, nome)
            original = painel.mostrar
            painel.mostrar = (lambda s, _n=nome, _o=original:
                              (self.montados.append(_n), _o(s)))
        self.app.sessao = _sessao(MACIO, FOTO_MACIO, pista="Teste")
        self.abas = {self.app.nb.tab(t, "text"): t for t in self.app.nb.tabs()}

    def tearDown(self):
        for ident in self.app.tk.splitlist(self.app.tk.call("after", "info")):
            try:
                self.app.after_cancel(ident)
            except tk.TclError:
                pass
        self.app.destroy()
        (self.gm.CONFIG_PATH, self.gm.SESSION_DIR, ses.SESSION_DIR, log.DIR_LOGS,
         tracks.PISTAS_USUARIO) = self.orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _abrir(self, aba):
        self.app.nb.select(self.abas[aba])
        self.app.update()

    def test_monta_so_a_aba_aberta(self):
        self._abrir("Sessão")
        self.app._atualizar_paineis()
        self.assertEqual(self.montados, [])           # nenhuma à vista
        self._abrir("Relatório")
        self.assertEqual(self.montados, ["painel_sessao"])
        self._abrir("Voltas")
        self.assertEqual(self.montados, ["painel_sessao", "painel_voltas"])
        self._abrir("Relatório")                       # já montada: não remonta
        self._abrir("Estratégia")
        self.assertEqual(self.montados, ["painel_sessao", "painel_voltas",
                                         "painel_estr"])

    def test_sessao_nova_suja_todas_de_novo(self):
        self._abrir("Voltas")
        self.app._atualizar_paineis()                  # à vista: monta já
        self.assertEqual(self.montados, ["painel_voltas"])
        self.app._atualizar_paineis()
        self.assertEqual(self.montados, ["painel_voltas", "painel_voltas"])
        self._abrir("Relatório")
        self.assertEqual(self.montados[-1], "painel_sessao")

    def test_compatibilidade_com_quem_marca_tudo_sujo(self):
        self.app._paineis_sujos = True
        self.assertTrue(self.app._paineis_sujos)
        self._abrir("Estratégia")
        self.app._remontar_paineis()
        self.assertEqual(self.montados, ["painel_estr"])
        self.assertTrue(self.app._paineis_sujos)       # as outras continuam sujas
        self.app._paineis_sujos = False
        self.assertFalse(self.app._paineis_sujos)


if __name__ == "__main__":
    unittest.main()

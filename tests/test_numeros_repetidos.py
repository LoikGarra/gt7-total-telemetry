"""Números de volta repetidos na mesma sessão (0.15.0).

O `lap_count` do GT7 reinicia ao voltar do menu: a sessão pode ter quatro
"volta 1". O programa identificava a volta pelo número em alguns lugares —
a média térmica trocava uma volta pela outra, uma parada na volta 7 cortava
também a outra volta 7, o relatório marcava duas voltas como a melhor e a
lista mostrava nomes iguais.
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

from gt7 import analysis as an, limites, log, mapa, report  # noqa: E402
from gt7 import session as ses, tracks  # noqa: E402
from gt7.session import Session  # noqa: E402
from test_box import _corrida, _volta  # noqa: E402


def _duas_rodadas():
    """A corrida do test_box (voltas 1 a 10, parada na 7) e mais dez voltas
    numeradas de 1 a 10 de novo, sem parada: o contador reiniciou."""
    s = _corrida()
    for n in range(1, 11):
        s.voltas.append(_volta(n, 87.5, lambda f: 196.0, lambda f: 60.0 - 0.1 * f))
    return s


class Nomes(unittest.TestCase):

    def test_sem_repeticao_nada_muda(self):
        s = _corrida()
        ordens = an.ordens_se_repetem(s.voltas)
        self.assertEqual(ordens, {})
        v = s.voltas[2]
        self.assertEqual(an.nome_volta(v, ordens), "volta 3")
        self.assertEqual(an.nome_volta(v, ordens, curto=True), "V3")
        self.assertEqual(an.nome_volta(v, ordens, maiuscula=True), "Volta 3")

    def test_com_repeticao_vem_a_posicao(self):
        s = _duas_rodadas()
        ordens = an.ordens_se_repetem(s.voltas)
        a, b = s.voltas[2], s.voltas[12]          # as duas "volta 3"
        self.assertEqual(an.nome_volta(a, ordens), "volta 3 (3ª da sessão)")
        self.assertEqual(an.nome_volta(b, ordens), "volta 3 (13ª da sessão)")
        self.assertEqual(an.nome_volta(b, ordens, curto=True), "V3 (13ª)")
        self.assertEqual(an.nome_volta(b, ordens, maiuscula=True),
                         "Volta 3 (13ª da sessão)")
        nomes = [an.nome_volta(v, ordens) for v in s.voltas]
        self.assertEqual(len(set(nomes)), len(nomes))


def _com_zeros():
    """Como quase toda sessão real: volta 0 parcial na saída, 1 a 3 inteiras
    e outra volta 0 parcial no fim (a que sobra ao sair para o menu)."""
    s = Session(pista="")
    for n in (0, 1, 2, 3, 0):
        v = _volta(n, 87.0, lambda f: 196.0, lambda f: 50.0, temp=70.0 + 5 * n)
        v.parcial = n == 0
        s.voltas.append(v)
    return s


class SoAsRepetidas(unittest.TestCase):

    def test_so_as_voltas_zero_ganham_a_posicao(self):
        s = _com_zeros()
        ordens = an.ordens_se_repetem(s.voltas)
        self.assertEqual([an.nome_volta(v, ordens, curto=True) for v in s.voltas],
                         ["V0 (1ª)", "V1", "V2", "V3", "V0 (5ª)"])

    def test_stint_e_grafico_pelo_numero(self):
        s = _com_zeros()
        self.assertEqual([an.rotulo_stint(st) for st in an.segmentar_stints(s)],
                         ["voltas 1 a 3"])
        t = an.termica_por_ponto(s)
        self.assertEqual([e["x"] for e in t["evolucao"]], [1, 2, 3])
        self.assertFalse(t["eixo_ordem"])
        self.assertFalse(an.evolucao_temperatura(s)["ordem"])


class Stints(unittest.TestCase):

    def test_parada_nao_corta_a_outra_volta_de_mesmo_numero(self):
        stints = an.segmentar_stints(_duas_rodadas())
        # 1-6 | parada na 7: 7-10 | contador reiniciou: 1-10 inteiro
        self.assertEqual([st["numeros"] for st in stints],
                         [[1, 2, 3, 4, 5, 6], [7, 8, 9, 10], list(range(1, 11))])

    def test_rotulos_distintos(self):
        stints = an.segmentar_stints(_duas_rodadas())
        rotulos = [an.rotulo_stint(st) for st in stints]
        self.assertEqual(len(set(rotulos)), len(rotulos))
        self.assertEqual(rotulos[2], "voltas 1 a 10 (11ª a 20ª da sessão)")

    def test_sem_repeticao_rotulo_de_sempre(self):
        stints = an.segmentar_stints(_corrida())
        self.assertEqual(an.rotulo_stint(stints[0]), "voltas 1 a 6")

    def test_contador_que_volta_dentro_do_stint(self):
        st = {"numeros": [9, 10, 1, 2], "posicoes": [8, 9, 10, 11], "repete": True}
        self.assertEqual(an.rotulo_stint(st),
                         "4 voltas, 9ª a 12ª da sessão (contador reiniciou)")


class Termica(unittest.TestCase):

    def test_media_usa_as_duas_voltas_de_mesmo_numero(self):
        s = Session(pista="")
        s.voltas.append(_volta(1, 87.0, lambda f: 196.0, lambda f: 50.0, temp=70.0))
        s.voltas.append(_volta(1, 87.0, lambda f: 196.0, lambda f: 50.0, temp=90.0))
        t = an.termica_por_ponto(s)
        for r in an.RODAS:
            self.assertAlmostEqual(t["por_roda"][r][10], 80.0, places=6)
        self.assertEqual([e["x"] for e in t["evolucao"]], [1, 2])
        self.assertTrue(t["eixo_ordem"])
        ev = an.evolucao_temperatura(s)
        self.assertEqual(ev["voltas"], [1, 2])
        self.assertTrue(ev["ordem"])

    def test_sem_repeticao_eixo_pelo_numero(self):
        t = an.termica_por_ponto(_corrida())
        self.assertFalse(t["eixo_ordem"])
        self.assertEqual([e["x"] for e in t["evolucao"]][:3], [1, 2, 3])


class RelatorioHTML(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = (mapa.PASTA, limites.ARQUIVO)
        mapa.PASTA = os.path.join(self.tmp, "mapas")
        limites.ARQUIVO = os.path.join(self.tmp, "limites.json")

    def tearDown(self):
        mapa.PASTA, limites.ARQUIVO = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_uma_so_melhor_volta(self):
        s = _duas_rodadas()
        s.pista = ""
        s.voltas[12].tempo_ms = 85000              # a segunda "volta 3"
        caminho = report.gerar(s, os.path.join(self.tmp, "r.html"))
        with open(caminho, encoding="utf-8") as fh:
            html = fh.read()
        self.assertEqual(html.count("<tr class='melhor'>"), 1)
        self.assertIn("Volta 3 (13ª da sessão)", html)
        self.assertIn("Melhor volta em detalhe (V3 (13ª)", html)


class _ComTk(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            tk.Tk().destroy()
        except tk.TclError as exc:
            raise unittest.SkipTest("sem display: %s" % exc)


class Telas(_ComTk):

    def test_aba_voltas_e_lista_do_monitor(self):
        import gt7_monitor as gm
        from gt7 import ui_report
        tmp = tempfile.mkdtemp()
        orig = (gm.CONFIG_PATH, gm.SESSION_DIR, ses.SESSION_DIR, log.DIR_LOGS,
                tracks.PISTAS_USUARIO, mapa.PASTA, limites.ARQUIVO)
        try:
            cfg = os.path.join(tmp, "cfg.json")
            with open(cfg, "w", encoding="utf-8") as fh:
                json.dump({"ip": "192.168.0.10"}, fh)
            gm.CONFIG_PATH = cfg
            gm.SESSION_DIR = ses.SESSION_DIR = tmp
            log.DIR_LOGS = os.path.join(tmp, "logs")
            tracks.PISTAS_USUARIO = os.path.join(tmp, "pu.json")
            mapa.PASTA = os.path.join(tmp, "mapas")
            limites.ARQUIVO = os.path.join(tmp, "limites.json")
            app = gm.App()
            app.withdraw()
            try:
                s = _duas_rodadas()
                app.sessao = s
                app._atualizar_lista_voltas()
                textos = [app.tree_voltas.item(i, "text")
                          for i in app.tree_voltas.get_children()]
                self.assertEqual(len(set(textos)), len(textos))
                self.assertIn("Volta 3 (13ª da sessão)", textos)

                painel = ui_report.PainelVoltas(app)
                painel.mostrar(s)
                valores = list(painel.cb.cget("values"))
                self.assertEqual(len(set(valores)), len(valores))
                self.assertTrue(any(x.startswith("V7 (17ª) — ") for x in valores))
            finally:
                for ident in app.tk.splitlist(app.tk.call("after", "info")):
                    try:
                        app.after_cancel(ident)
                    except tk.TclError:
                        pass
                app.destroy()
        finally:
            (gm.CONFIG_PATH, gm.SESSION_DIR, ses.SESSION_DIR, log.DIR_LOGS,
             tracks.PISTAS_USUARIO, mapa.PASTA, limites.ARQUIVO) = orig
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

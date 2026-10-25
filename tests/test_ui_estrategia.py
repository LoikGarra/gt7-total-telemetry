"""Testes da aba Estratégia: os campos da tela viram a conta certa.

Abre uma janela Tk de verdade (escondida). Sem display, os testes são
pulados.
"""

import os
import sys
import tkinter as tk
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_estrategia import (FOTO_MACIO, FOTO_MEDIO, MACIO, MEDIO,  # noqa: E402
                             _sessao)
from gt7 import ui_report  # noqa: E402


def _widgets(raiz):
    for w in raiz.winfo_children():
        yield w
        yield from _widgets(w)


class PainelDaEstrategia(unittest.TestCase):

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
        self.macio = _sessao(MACIO, FOTO_MACIO, pista="Road Atlanta")
        self.macio.caminho = "macio.db"
        self.medio = _sessao(MEDIO, FOTO_MEDIO, consumo=2.4, pista="Road Atlanta")
        lista = [
            {"caminho": "outra_pista.db", "pista": "Suzuka", "car_name": "GT-R",
             "criada_em": "2026-10-20T10:00", "voltas": 10, "mtime": 3},
            {"caminho": "medio.db", "pista": "Road Atlanta", "car_name": "GT-R",
             "criada_em": "2026-10-24T10:00", "voltas": 9, "mtime": 2},
        ]
        arquivos = {"medio.db": self.medio}
        self.p = ui_report.PainelEstrategia(self.raiz, lambda: list(lista),
                                            arquivos.__getitem__)
        self.p.pack()
        self.p.mostrar(self.macio)

    def tearDown(self):
        self.p.destroy()

    def _preencher_como_nas_fotos(self):
        self.p._outras = ["medio.db"]
        self.p._recalcular_modelos()
        p = self.p
        p.var_voltas.set("27")
        p.var_pmin.set("0")
        p.var_pmax.set("2")
        p.var_parada.set("33,4")          # vírgula, como se digita no Brasil
        p.var_var_parada.set("0")
        p._pneus[MACIO]["vida"].set("14")
        p._pneus[MACIO]["queda_volta"].set("10")
        p._pneus[MACIO]["queda_s"].set("0,3")
        p._pneus[MEDIO]["forma"].set(ui_report._ROTULO_FORMA["constante"])
        p._recalcular_modelos()

    def test_sessao_aberta_sozinha_so_tem_o_macio(self):
        self.assertEqual(set(self.p._modelos), {MACIO})

    def test_outra_sessao_traz_o_outro_pneu(self):
        self.p._outras = ["medio.db"]
        self.p._recalcular_modelos()
        self.assertEqual(set(self.p._modelos), {MACIO, MEDIO})
        self.assertIn(MEDIO, self.p.lbl_sessoes.cget("text"))

    def test_mesma_pista_aparece_primeiro(self):
        self.assertEqual(self.p._candidatas()[0]["caminho"], "medio.db")

    def test_campos_viram_a_corrida(self):
        self._preencher_como_nas_fotos()
        self.p._novo_extra("pelotão", "0,4", "0,1", "volta")
        c = self.p.montar_corrida()
        self.assertEqual(c.voltas, 27)
        self.assertAlmostEqual(c.perda_pit_s, 33.4)
        self.assertEqual(c.vida_pneu, {MACIO: 14})
        self.assertEqual(c.queda_pneu, {MACIO: (10, 0.3)})
        self.assertEqual(len(c.extras), 1)
        self.assertEqual(c.extras[0]["modo"], "volta")
        self.assertAlmostEqual(c.extras[0]["valor_s"], 0.4)
        self.assertAlmostEqual(c.extras[0]["desvio_s"], 0.1)
        self.assertEqual(self.p._modelos[MEDIO]["forma"], "constante")

    def test_pneus_obrigatorios(self):
        self._preencher_como_nas_fotos()
        self.p._pneus[MACIO]["obrig"].set(True)
        self.p._pneus[MEDIO]["obrig"].set(True)
        self.assertEqual(self.p.montar_corrida().compostos_obrigatorios,
                         sorted([MACIO, MEDIO]))

    def test_extra_removido_nao_conta(self):
        self._preencher_como_nas_fotos()
        self.p._novo_extra("largada", "2", "", "prova")
        self.p._remover_extra(0)
        self.assertEqual(self.p.montar_corrida().extras, [])

    def test_campo_invalido_diz_qual(self):
        self.p.var_parada.set("trinta")
        with self.assertRaises(ValueError) as ctx:
            self.p.montar_corrida()
        self.assertIn("Tempo de cada parada", str(ctx.exception))
        self.p.var_parada.set("30")
        self.p.var_voltas.set("27,5")
        with self.assertRaises(ValueError):
            self.p.montar_corrida()

    def test_calculo_completo_na_tela(self):
        self._preencher_como_nas_fotos()
        res = self.p.calcular_agora()
        melhor = res["melhor"]
        self.assertEqual(sorted(n for _c, n in melhor["stints"]), [13, 14])
        self.assertAlmostEqual(melhor["mc"]["media_s"], 2379.9, delta=0.6)
        self.raiz.update()
        textos = [w.cget("text") for w in _widgets(self.p.area.corpo)
                  if isinstance(w, (tk.Label,))]
        self.assertTrue(any(t.startswith("Tempo total estimado: 39:3")
                            for t in textos), textos)

    def _painel_com_memoria(self, memoria):
        p = ui_report.PainelEstrategia(
            self.raiz, lambda: [], lambda c: None,
            ler_preferencias=memoria.get,
            gravar_preferencias=memoria.__setitem__)
        p.pack()
        return p

    def test_valores_digitados_voltam_na_mesma_pista(self):
        memoria = {}
        a = self._painel_com_memoria(memoria)
        try:
            a.mostrar(self.macio)
            a.var_voltas.set("27")
            a.var_parada.set("33,4")
            a._pneus[MACIO]["vida"].set("14")
            a._pneus[MACIO]["obrig"].set(True)
            a._novo_extra("pelotão", "0,4", "0,1", "volta")
            a.calcular_agora()
        finally:
            a.destroy()
        self.assertIn("Road Atlanta", memoria)

        b = self._painel_com_memoria(memoria)
        try:
            b.mostrar(_sessao(MACIO, FOTO_MACIO, pista="Road Atlanta"))
            self.assertEqual(b.var_parada.get(), "33,4")
            self.assertEqual(b._pneus[MACIO]["vida"].get(), "14")
            self.assertTrue(b._pneus[MACIO]["obrig"].get())
            c = b.montar_corrida()
            self.assertAlmostEqual(c.perda_pit_s, 33.4)
            self.assertEqual(c.extras[0]["modo"], "volta")
            self.assertAlmostEqual(c.extras[0]["valor_s"], 0.4)
        finally:
            b.destroy()

    def test_outra_pista_tem_os_proprios_valores(self):
        memoria = {"Suzuka": {"parada": "25", "voltas": "15"}}
        p = self._painel_com_memoria(memoria)
        try:
            p.mostrar(_sessao(MACIO, FOTO_MACIO, pista="Suzuka"))
            self.assertEqual(p.var_parada.get(), "25")
            self.assertEqual(p.var_voltas.get(), "15")
        finally:
            p.destroy()

    def test_memoria_estragada_nao_impede_a_aba(self):
        memoria = {"Road Atlanta": {"pneus": "isto não é um dicionário"}}
        p = self._painel_com_memoria(memoria)
        try:
            p.mostrar(self.macio)
            self.assertIn(MACIO, p._modelos)
        finally:
            p.destroy()

    def test_tanque_do_carro_preenche_o_campo(self):
        memoria = {"Road Atlanta": {"tanque": "100"}}
        p = self._painel_com_memoria(memoria)
        try:
            s = _sessao(MACIO, FOTO_MACIO, pista="Road Atlanta")
            s.tanque_l = 65.0
            p.mostrar(s)
            self.assertEqual(p.var_tanque.get(), "65")    # o carro vale mais
            self.assertIn("65 L", p.lbl_sessoes.cget("text"))
            p.var_tanque.set("40")                       # o piloto mudou
            p.mostrar(s)                                 # aba remontada
            self.assertEqual(p.var_tanque.get(), "40")
        finally:
            p.destroy()

    def test_erro_de_regulamento_aparece(self):
        self._preencher_como_nas_fotos()
        self.p.var_pmin.set("40")
        self.p.var_pmax.set("40")
        res = self.p.calcular_agora()
        self.assertIn("erro", res)


if __name__ == "__main__":
    unittest.main()

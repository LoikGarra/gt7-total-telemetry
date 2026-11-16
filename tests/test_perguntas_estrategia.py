"""A aba Estratégia por perguntas (0.16.0).

O regulamento vira perguntas: por voltas ou por tempo (e o campo de um ou
do outro), tem parada obrigatória (e quantas), tem pneu obrigatório (e
quais, numa lista suspensa com caixas de marcar), pneus permitidos (todos
ou só alguns), o evento fixa o combustível da largada, o treino teve os
multiplicadores da prova. O campo de cada pergunta só aparece quando ela
vale, e o valor escondido não entra na conta.
"""

import os
import random
import sys
import tkinter as tk
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from gt7 import estrategia as est, ui_report  # noqa: E402
from test_estrategia import DURO, FOTO_MACIO, FOTO_MEDIO, MACIO, MEDIO, _sessao  # noqa: E402


def _com_mapa(nome, base, consumo, mapa, n=10, semente=1):
    r = random.Random(semente)
    s = _sessao(nome, [base + r.gauss(0, 0.04) for _ in range(n)], consumo=consumo,
                pista="Road Atlanta")
    for v in s.voltas:
        v.mapa = mapa
    return s


class Perguntas(unittest.TestCase):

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
        self.arquivos = {
            "medio.db": _sessao(MEDIO, FOTO_MEDIO, consumo=2.4, pista="Road Atlanta"),
            "mapa3.db": _com_mapa(MACIO, 86.9, 2.6, 3, semente=2),
            "medio_esporte.db": _sessao("Sports Medium", FOTO_MEDIO, pista="Road Atlanta"),
        }
        lista = [{"caminho": c, "pista": "Road Atlanta", "car_name": "GT-R",
                  "criada_em": "2026-10-24T10:00", "voltas": 9, "mtime": 2}
                 for c in self.arquivos]
        self.p = ui_report.PainelEstrategia(self.raiz, lambda: list(lista),
                                            self.arquivos.__getitem__)
        self.p.pack()
        self.p.mostrar(self.macio)
        self.p.var_parada.set("30")         # obrigatório desde a 0.17.0

    def tearDown(self):
        self.p.destroy()

    def _com(self, *caminhos):
        self.p._outras = list(caminhos)
        self.p._recalcular_modelos()

    @staticmethod
    def _visivel(w):
        return bool(w.winfo_manager())

    # ---- cada campo aparece só quando a pergunta vale ------------------
    def test_voltas_ou_tempo(self):
        p = self.p
        self.assertTrue(self._visivel(p.fr_voltas))
        self.assertFalse(self._visivel(p.fr_duracao))
        p.var_tipo.set("Tempo")
        p._tipo_mudou()
        self.assertFalse(self._visivel(p.fr_voltas))
        self.assertTrue(self._visivel(p.fr_duracao))

    def test_parada_obrigatoria(self):
        p = self.p
        self.assertFalse(self._visivel(p.fr_pmin))
        p.var_tem_parada.set(True)
        p._marcou_parada()
        self.assertTrue(self._visivel(p.fr_pmin))
        self.assertEqual(p.var_pmin.get(), "1")          # 0 vira 1 ao marcar
        self.assertEqual(p.montar_corrida().paradas_min, 1)
        p.var_pmin.set("2")
        self.assertEqual(p.montar_corrida().paradas_min, 2)
        p.var_tem_parada.set(False)
        p._regras_mudaram()
        self.assertFalse(self._visivel(p.fr_pmin))
        self.assertEqual(p.montar_corrida().paradas_min, 0)   # escondido não vale
        self.assertEqual(p.var_pmin.get(), "2")               # mas fica guardado

    def test_parada_marcada_sem_numero_explica(self):
        p = self.p
        p.var_tem_parada.set(True)
        p.var_pmin.set("0")
        with self.assertRaises(ValueError) as ctx:
            p.montar_corrida()
        self.assertIn("Paradas obrigatórias", str(ctx.exception))

    def test_pneu_obrigatorio_numa_lista_com_caixas(self):
        p = self.p
        self._com("medio.db")
        self.assertFalse(self._visivel(p.fr_obrig))
        p.var_tem_obrig.set(True)
        p._regras_mudaram()
        self.assertTrue(self._visivel(p.fr_obrig))
        menu = p.sel_obrig.menu
        rotulos = [menu.entrycget(i, "label") for i in range(menu.index("end") + 1)]
        self.assertEqual(rotulos, ["Duro", "Médio", "Macio"])
        self.assertTrue(all(menu.type(i) == "checkbutton" for i in range(len(rotulos))))
        with self.assertRaises(ValueError) as ctx:          # marcado sem escolher
            p.montar_corrida()
        self.assertIn("marque quais pneus", str(ctx.exception))
        p.sel_obrig.vars["Médio"].set(True)
        p.sel_obrig._mudou()
        self.assertEqual(p.sel_obrig.botao.cget("text"), "Médio")
        self.assertEqual(p.montar_corrida().compostos_obrigatorios, [MEDIO])
        p.var_tem_obrig.set(False)
        self.assertEqual(p.montar_corrida().compostos_obrigatorios, [])

    def test_obrigatorio_com_dois_medios_vale_qualquer(self):
        p = self.p
        self._com("medio.db", "medio_esporte.db")
        p.var_tem_obrig.set(True)
        p.sel_obrig.marcar(["Médio"])
        self.assertEqual(p.montar_corrida().compostos_obrigatorios, ["Médio"])

    def test_obrigatorio_sem_treino_explica_no_resultado(self):
        p = self.p
        p._pneus[MACIO]["vida"].set("9")     # o macio com o treino mínimo
        p.var_tem_obrig.set(True)
        p.sel_obrig.marcar(["Duro"])
        res = p.calcular_agora()
        self.assertIn("Duro", res["erro"])

    def test_pneus_permitidos(self):
        p = self.p
        self._com("medio.db")
        self.assertEqual(p.montar_corrida().compostos_disponiveis, sorted([MACIO, MEDIO]))
        self.assertFalse(self._visivel(p.fr_permitidos))
        p.var_permitidos.set("Só alguns")
        p._regras_mudaram()
        self.assertTrue(self._visivel(p.fr_permitidos))
        # ao abrir, todos marcados; desmarca o médio
        self.assertEqual(p.sel_permitidos.marcadas(), ["Duro", "Médio", "Macio"])
        p.sel_permitidos.vars["Médio"].set(False)
        self.assertEqual(p.montar_corrida().compostos_disponiveis, [MACIO])
        p.sel_permitidos.marcar(["Duro"])
        with self.assertRaises(ValueError) as ctx:
            p.montar_corrida()
        self.assertIn("nenhum pneu", str(ctx.exception))
        p.sel_permitidos.marcar([])
        with self.assertRaises(ValueError) as ctx:
            p.montar_corrida()
        self.assertIn("marque quais", str(ctx.exception))

    def test_mapas_a_considerar(self):
        # 0.17.0: sempre à vista, de 1 a 6; de início, os mapas do treino
        p = self.p
        self.assertTrue(self._visivel(p.l_mapas))
        menu = p.sel_mapas.menu
        self.assertEqual([menu.entrycget(i, "label") for i in range(menu.index("end") + 1)],
                         ["mapa %d" % i for i in range(1, 7)])
        self.assertEqual(p.sel_mapas.marcadas(), ["mapa 1"])
        self._com("mapa3.db")
        self.assertIn(MACIO + " · mapa 3", p._modelos)
        self.assertEqual(p.sel_mapas.marcadas(), ["mapa 1", "mapa 3"])
        self.assertEqual(set(p.montar_corrida().compostos_disponiveis),
                         {MACIO, MACIO + " · mapa 3"})
        p.sel_mapas.vars["mapa 3"].set(False)
        p.sel_mapas._mudou("mapa 3")                     # o piloto desmarcou
        self.assertEqual(p.montar_corrida().compostos_disponiveis, [MACIO])
        self.assertEqual(p.estado()["mapas"], ["mapa 1"])
        p._recalcular_modelos()                          # não volta a marcar
        self.assertEqual(p.sel_mapas.marcadas(), ["mapa 1"])

    def test_combustivel_da_largada(self):
        p = self.p
        self.assertFalse(self._visivel(p.fr_comb))
        self.assertIsNone(p.montar_corrida().combustivel_inicial_l)
        p.var_comb_fixo.set("Sim")
        p._regras_mudaram()
        self.assertTrue(self._visivel(p.fr_comb))
        with self.assertRaises(ValueError) as ctx:          # "Sim" sem litros
            p.montar_corrida()
        self.assertIn("com quantos litros", str(ctx.exception))
        p.var_comb_ini.set("40")
        self.assertAlmostEqual(p.montar_corrida().combustivel_inicial_l, 40.0)
        p.var_comb_fixo.set("Não")
        self.assertIsNone(p.montar_corrida().combustivel_inicial_l)

    def test_multiplicadores_sairam(self):
        # 0.17.0: o piloto treina numa sala com as regras e os multiplicadores
        # da prova; o que a telemetria mede já é o da prova
        p = self.p
        for nome in ("var_mult_iguais", "var_mcons", "var_mdesg", "fr_mult"):
            self.assertFalse(hasattr(p, nome), nome)
        c = p.montar_corrida()
        self.assertEqual((c.mult_consumo, c.mult_desgaste), (1.0, 1.0))
        self.assertNotIn("consumo", p.estado())

    def test_tempo_de_parada_e_obrigatorio(self):
        p = self.p
        p.var_parada.set("")
        with self.assertRaises(ValueError) as ctx:
            p.montar_corrida()
        self.assertIn("é obrigatório", str(ctx.exception))
        novo = ui_report.PainelEstrategia(self.raiz, lambda: [], self.arquivos.__getitem__)
        try:
            self.assertEqual(novo.var_parada.get(), "")    # começa vazio
        finally:
            novo.destroy()

    # ---- guardar e reabrir ---------------------------------------------
    def test_respostas_ficam_guardadas(self):
        memoria = {}
        a = ui_report.PainelEstrategia(self.raiz, lambda: [], self.arquivos.__getitem__,
                                       ler_preferencias=memoria.get,
                                       gravar_preferencias=memoria.__setitem__)
        try:
            a.mostrar(self.macio)
            a.var_tem_parada.set(True)
            a.var_pmin.set("2")
            a.var_tem_obrig.set(True)
            a.sel_obrig.marcar(["Macio"])
            a.var_permitidos.set("Só alguns")
            a.sel_permitidos.marcar(["Macio", "Médio"])
            a.var_comb_fixo.set("Sim")
            a.var_comb_ini.set("45")
            a.var_parada.set("31")
            a.var_tem_parada.set(False)                # o piloto mudou de ideia
            a._guardar()
        finally:
            a.destroy()
        b = ui_report.PainelEstrategia(self.raiz, lambda: [], self.arquivos.__getitem__,
                                       ler_preferencias=memoria.get,
                                       gravar_preferencias=memoria.__setitem__)
        try:
            b.mostrar(_sessao(MACIO, FOTO_MACIO, pista="Road Atlanta"))
            self.assertFalse(b.var_tem_parada.get())
            self.assertEqual(b.var_pmin.get(), "2")
            self.assertTrue(b.var_tem_obrig.get())
            self.assertEqual(b.sel_obrig.marcadas(), ["Macio"])
            self.assertEqual(b.var_permitidos.get(), "Só alguns")
            self.assertEqual(b.sel_permitidos.marcadas(), ["Médio", "Macio"])
            c = b.montar_corrida()
            self.assertEqual(c.paradas_min, 0)
            self.assertEqual(c.compostos_obrigatorios, [MACIO])
            self.assertAlmostEqual(c.combustivel_inicial_l, 45.0)
        finally:
            b.destroy()

    def test_preferencia_de_antes_das_perguntas(self):
        # como a 0.15.0 guardava: sem as respostas, com os valores
        antiga = {"Road Atlanta": {
            "voltas": "20", "paradas_min": "2", "combustivel_inicial": "40",
            "consumo": "1,5", "desgaste": "1", "parada": "30",
            "pneus": {MACIO: {"obrigatorio": True, "vida": "12"}}}}
        p = ui_report.PainelEstrategia(self.raiz, lambda: [], self.arquivos.__getitem__,
                                       ler_preferencias=antiga.get)
        try:
            p.mostrar(self.macio)
            self.assertTrue(p.var_tem_parada.get())
            self.assertTrue(p.var_tem_obrig.get())
            self.assertEqual(p.sel_obrig.marcadas(), ["Macio"])
            self.assertEqual(p.var_comb_fixo.get(), "Sim")
            c = p.montar_corrida()
            self.assertEqual((c.voltas, c.paradas_min), (20, 2))
            self.assertEqual(c.compostos_obrigatorios, [MACIO])
            self.assertAlmostEqual(c.combustivel_inicial_l, 40.0)
            # os multiplicadores saíram (0.17.0): o treino é na sala da prova
            self.assertEqual((c.mult_consumo, c.mult_desgaste), (1.0, 1.0))
            self.assertEqual(c.vida_pneu, {MACIO: 12})
        finally:
            p.destroy()

    def test_tabela_de_pneus_sem_obrigatorio(self):
        textos = [str(w.cget("text")) for w in self._todos(self.p.fr_pneus)
                  if w.winfo_class() == "TLabel"]
        self.assertNotIn("Obrigatório", textos)
        self.assertIn("Vida máx. (voltas)", textos)

    def test_conta_com_as_perguntas(self):
        p = self.p
        self._com("medio.db")
        p.var_voltas.set("27")
        p.var_parada.set("33,4")
        p.var_var_parada.set("0")
        p._pneus[MACIO]["vida"].set("14")
        p._pneus[MACIO]["queda_volta"].set("10")
        p._pneus[MACIO]["queda_s"].set("0,3")
        p._pneus[MEDIO]["forma"].set(ui_report._ROTULO_FORMA["constante"])
        p._recalcular_modelos()
        p.var_tem_obrig.set(True)
        p.sel_obrig.marcar(["Médio"])
        res = p.calcular_agora()
        self.assertTrue(any(c == MEDIO for c, _n in res["melhor"]["stints"]))

    @staticmethod
    def _todos(w):
        for f in w.winfo_children():
            yield f
            yield from Perguntas._todos(f)


if __name__ == "__main__":
    unittest.main()

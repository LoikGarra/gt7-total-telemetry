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
        self.p.var_parada.set("30")         # obrigatório desde a 0.17.0

    def tearDown(self):
        self.p.destroy()

    def _preencher_como_nas_fotos(self):
        self.p._outras = ["medio.db"]
        self.p._recalcular_modelos()
        p = self.p
        p.var_voltas.set("27")
        p.var_pmin.set("0")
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
        # 0.16.0: pergunta da prova, por dureza ("Médio", "Macio")
        self.p.var_tem_obrig.set(True)
        self.p.sel_obrig.marcar(["Macio", "Médio"])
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
        self.assertIn("Tempo médio de cada parada", str(ctx.exception))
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
        p.var_parada.set("30")              # obrigatório desde a 0.17.0
        return p

    def test_valores_digitados_voltam_na_mesma_pista(self):
        memoria = {}
        a = self._painel_com_memoria(memoria)
        try:
            a.mostrar(self.macio)
            a.var_voltas.set("27")
            a.var_parada.set("33,4")
            a._pneus[MACIO]["vida"].set("14")
            a.var_tem_obrig.set(True)
            a.sel_obrig.marcar(["Macio"])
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
            self.assertTrue(b.var_tem_obrig.get())
            self.assertEqual(b.sel_obrig.marcadas(), ["Macio"])
            self.assertEqual(b.montar_corrida().compostos_obrigatorios, [MACIO])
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

    # ---- prova por tempo (0.11.0) ----------------------------------------
    def _por_tempo(self, p, minutos):
        p.var_tipo.set("Tempo")
        p._tipo_mudou()
        p.var_duracao.set(minutos)

    def test_prova_por_tempo_vira_a_corrida(self):
        self._preencher_como_nas_fotos()
        self.assertFalse(self.p.montar_corrida().por_tempo)
        self.assertTrue(self.p.ent_duracao.instate(["disabled"]))
        self._por_tempo(self.p, "40")
        c = self.p.montar_corrida()
        self.assertTrue(c.por_tempo)
        self.assertAlmostEqual(c.duracao_s, 2400.0)
        self.assertAlmostEqual(c.perda_pit_s, 33.4)       # o resto continua
        self.assertTrue(self.p.ent_voltas.instate(["disabled"]))
        self.assertFalse(self.p.ent_duracao.instate(["disabled"]))
        self.assertIn("Por tempo", self.p.lbl_prova.cget("text"))
        self.p.var_voltas.set("isto nem é número")       # não vale: é por tempo
        self.assertTrue(self.p.montar_corrida().por_tempo)

    def test_duracao_invalida_diz_qual(self):
        self._por_tempo(self.p, "quarenta")
        with self.assertRaises(ValueError) as ctx:
            self.p.montar_corrida()
        self.assertIn("Duração", str(ctx.exception))
        self.p.var_duracao.set("0")
        with self.assertRaises(ValueError) as ctx:
            self.p.montar_corrida()
        self.assertIn("maior que zero", str(ctx.exception))
        self.p.var_duracao.set("45,5")                   # vírgula decimal
        self.assertAlmostEqual(self.p.montar_corrida().duracao_s, 2730.0)

    def test_calculo_por_tempo_na_tela(self):
        self._preencher_como_nas_fotos()
        self._por_tempo(self.p, "40")
        res = self.p.calcular_agora()
        self.assertTrue(res["por_tempo"])
        self.assertEqual(res["melhor"]["mc"]["voltas_moda"], 28)
        self.raiz.update()
        textos = [w.cget("text") for w in _widgets(self.p.area.corpo)
                  if isinstance(w, (tk.Label,))]
        self.assertTrue(any(t.startswith("Voltas estimadas: 28") for t in textos),
                        textos)
        self.assertTrue(any("(o último até o fim)" in t for t in textos), textos)

    def test_tipo_e_duracao_ficam_guardados(self):
        memoria = {}
        a = self._painel_com_memoria(memoria)
        try:
            a.mostrar(self.macio)
            self._por_tempo(a, "45,5")
            a.calcular_agora()
        finally:
            a.destroy()
        self.assertEqual(memoria["Road Atlanta"]["tipo"], "tempo")
        b = self._painel_com_memoria(memoria)
        try:
            b.mostrar(_sessao(MACIO, FOTO_MACIO, pista="Road Atlanta"))
            self.assertEqual(b.var_tipo.get(), "Tempo")
            self.assertEqual(b.var_duracao.get(), "45,5")
            self.assertTrue(b.ent_voltas.instate(["disabled"]))
            self.assertAlmostEqual(b.montar_corrida().duracao_s, 2730.0)
        finally:
            b.destroy()

    def test_preferencia_antiga_e_por_voltas(self):
        # gravada antes da 0.11.0: sem "tipo"
        p = self._painel_com_memoria({"Road Atlanta": {"voltas": "15"}})
        try:
            p.mostrar(self.macio)
            self.assertEqual(p.var_tipo.get(), "Voltas")
            self.assertEqual(p.montar_corrida().voltas, 15)
            self.assertTrue(p.ent_duracao.instate(["disabled"]))
        finally:
            p.destroy()

    def test_erro_de_regulamento_aparece(self):
        self._preencher_como_nas_fotos()
        self.p.var_pmin.set("40")
        res = self.p.calcular_agora()
        self.assertIn("erro", res)

    # ---- as paradas saem da conta (0.12.0) ----------------------------------
    def test_nao_pede_maximo_de_paradas(self):
        textos = [str(w.cget("text")) for w in _widgets(self.p)
                  if w.winfo_class() == "TLabel"]
        self.assertNotIn("Paradas no máximo:", textos)
        self.assertIn("Paradas obrigatórias:", textos)
        self._preencher_como_nas_fotos()
        self.assertIsNone(self.p.montar_corrida().paradas_max)
        self.assertNotIn("paradas_max", self.p.estado())
        self.assertIn("a conta decide", self.p.lbl_prova.cget("text"))

    def test_descricao_curta_cabe_na_tabela(self):
        d = ui_report._descrever_curto
        self.assertEqual(d({"stints": [(MACIO, 9), (MACIO, 10), (MACIO, 8)]}),
                         "9 → 10 → 8 %s" % MACIO)
        self.assertEqual(d({"stints": [(MACIO, 12), (MEDIO, 15)]}),
                         "12 %s → 15 %s" % (MACIO, MEDIO))
        self.assertEqual(d({"stints": [(MACIO, 1), (MEDIO, 2), (MACIO, 3)]}),
                         "1 %s → 2 %s → 3 %s" % (MACIO, MEDIO, MACIO))
        # 0.16.0: com outro mapa na estratégia, o mapa 1 também aparece,
        # como no título do resultado
        self.assertEqual(d({"stints": [(MEDIO, 1), (MACIO + " · mapa 3", 14),
                                       (MACIO + " · mapa 3", 15)]}),
                         "1 %s · mapa 1 → 14 → 15 %s · mapa 3" % (MEDIO, MACIO))

    def test_preferencia_antiga_com_maximo_e_ignorada(self):
        p = self._painel_com_memoria({"Road Atlanta": {"paradas_max": "1",
                                                       "paradas_min": "1"}})
        try:
            p.mostrar(self.macio)
            c = p.montar_corrida()
            self.assertIsNone(c.paradas_max)
            self.assertEqual(c.paradas_min, 1)
        finally:
            p.destroy()

    def test_a_conta_decide_quantas_paradas(self):
        # só o macio, caindo 1 s por volta (acumulando) desde a 2ª, e parada
        # de 8 s: a melhor tem mais paradas do que o antigo máximo padrão (2)
        # deixaria (à mão: 6 paradas, ~87 s de perda contra 125 s com 2)
        p = self.p
        p.var_voltas.set("27")
        p.var_pmin.set("0")
        p.var_parada.set("8")
        p.var_var_parada.set("0")
        # 0.17.0: com 5 voltas de treino, a conta só usa o macio em stints de
        # até 15 voltas (3×); a vida de 9 deixa isso dito
        p._pneus[MACIO]["vida"].set("9")
        p._pneus[MACIO]["queda_volta"].set("2")
        p._pneus[MACIO]["queda_s"].set("1")
        res = p.calcular_agora()
        self.assertGreaterEqual(res["melhor"]["paradas"], 3)
        self.raiz.update()
        textos = [w.cget("text") for w in _widgets(self.p.area.corpo)
                  if w.winfo_class() == "TLabel"]
        self.assertTrue(any("a conta sobe o número de paradas" in str(t)
                            for t in textos))

    # ---- combustível inicial e pneu digitado (0.14.0) ----------------------
    def test_combustivel_inicial_vira_a_corrida(self):
        p = self.p
        self.assertIsNone(p.montar_corrida().combustivel_inicial_l)   # vazio
        p.var_comb_ini.set("37,5")
        self.assertAlmostEqual(p.montar_corrida().combustivel_inicial_l, 37.5)
        for ruim, trecho in (("0", "de 1 a 100"), ("150", "de 1 a 100"),
                             ("muito", "não é número")):
            p.var_comb_ini.set(ruim)
            with self.assertRaises(ValueError) as ctx:
                p.montar_corrida()
            self.assertIn("Combustível inicial", str(ctx.exception))
            self.assertIn(trecho, str(ctx.exception))
        p.var_tanque.set("65")
        p.var_comb_ini.set("80")
        with self.assertRaises(ValueError) as ctx:
            p.montar_corrida()
        self.assertIn("não cabe no tanque de 65 L", str(ctx.exception))

    def test_formatos_de_tempo_de_volta(self):
        t = ui_report._tempo_de_volta
        self.assertAlmostEqual(t("1:38.500", "x"), 98.5)
        self.assertAlmostEqual(t("1:38,5", "x"), 98.5)
        self.assertAlmostEqual(t("98,5", "x"), 98.5)
        self.assertAlmostEqual(t(" 2:05.03 ", "x"), 125.03)
        for ruim in ("", "1:75.0", "um minuto", "1:-3", "5", "2:00:00:00"):
            with self.assertRaises(ValueError):
                t(ruim, "Tempo de volta de X")

    # ---- voltas digitadas, volta a volta (0.17.0) -------------------------
    def _digitar(self, p, pneu, tempos, mapa="1"):
        p._novo_manual(pneu, mapa, tempos)
        p._manuais_editados()

    def test_stint_digitado_entra_na_tabela_e_na_corrida(self):
        p = self.p
        self._digitar(p, MEDIO, " ".join(["1:28.528"] * 6))
        m = p._modelos[MEDIO]
        self.assertAlmostEqual(m["media_s"], 88.528)
        self.assertEqual((m["voltas_digitadas"], m["consumo"]), (6, "sem dado"))
        self.assertIn(MEDIO, p._pneus)                 # vida, queda, curva
        p.var_tem_obrig.set(True)
        p.sel_obrig.marcar(["Médio"])
        c = p.montar_corrida()
        self.assertEqual(c.compostos_disponiveis, sorted([MACIO, MEDIO]))
        self.assertEqual(c.compostos_obrigatorios, [MEDIO])

    def test_digitadas_sem_consumo_pedem_o_tanque(self):
        p = self.p
        self._digitar(p, MEDIO, "1:28.5 1:28.6 1:28.5 1:28.7 1:28.6 1:28.8", mapa="2")
        chave = MEDIO + " · mapa 2"
        self.assertIn(chave, p._autonomia)             # o campo apareceu
        self.assertEqual(p.montar_corrida().autonomia_voltas, {})
        p._autonomia[chave].set("14")
        self.assertEqual(p.montar_corrida().autonomia_voltas, {chave: 14})
        p._autonomia[chave].set("muitas")
        with self.assertRaises(ValueError) as ctx:
            p.montar_corrida()
        self.assertIn("O tanque de " + chave, str(ctx.exception))

    def test_digitado_no_lugar_do_treino_da_a_conta_das_fotos(self):
        p = self.p
        p.var_voltas.set("27")
        p.var_parada.set("33,4")
        p.var_var_parada.set("0")
        p._pneus[MACIO]["vida"].set("14")
        p._pneus[MACIO]["queda_volta"].set("10")
        p._pneus[MACIO]["queda_s"].set("0,3")
        self._digitar(p, MEDIO, " ".join("%.3f" % t for t in FOTO_MEDIO))
        p._pneus[MEDIO]["forma"].set(ui_report._ROTULO_FORMA["constante"])
        p._recalcular_modelos()
        res = p.calcular_agora()
        self.assertEqual(sorted(n for _c, n in res["melhor"]["stints"]), [13, 14])
        medio = next(e for e in res["finalistas"] if e["stints"] == [(MEDIO, 27)])
        self.assertAlmostEqual(medio["determinista"]["tempo_s"], 2390.27, delta=0.05)

    def test_digitadas_somam_ao_treino_do_mesmo_pneu_e_mapa(self):
        gravadas = self.p._modelos[MACIO]["n_voltas"]
        self._digitar(self.p, MACIO, "1:26.8 1:26.9 1:26.7 1:27.0 1:26.9")
        m = self.p._modelos[MACIO]
        self.assertEqual(m["n_voltas"], gravadas + 5)
        self.assertEqual(m["voltas_digitadas"], 5)
        self.assertEqual(m["consumo"], "medido")       # das gravadas

    def test_tempo_invalido_diz_qual(self):
        self.p._novo_manual(MEDIO, "1", "1:28.5 1:75")
        with self.assertRaises(ValueError) as ctx:
            self.p.calcular_agora()
        self.assertIn("Voltas digitadas de " + MEDIO, str(ctx.exception))
        self.p._manuais = []
        self.p._novo_manual("", "1", "1:28.0")
        with self.assertRaises(ValueError) as ctx:
            self.p.calcular_agora()
        self.assertIn("escolha o pneu", str(ctx.exception))

    def test_poucas_voltas_digitadas_avisam(self):
        self._digitar(self.p, MEDIO, "1:28.5 1:28.6")
        self.assertNotIn(MEDIO, self.p._modelos)
        self.assertTrue(any("2 volta(s) digitada(s)" in a
                            for a in self.p._avisos_manuais))

    def test_linha_removida_sai_da_conta(self):
        self._digitar(self.p, MEDIO, " ".join(["1:28.5"] * 6))
        self.p._remover_manual(0)
        self.assertNotIn(MEDIO, self.p._modelos)

    def test_digitados_e_combustivel_ficam_guardados(self):
        memoria = {}
        a = self._painel_com_memoria(memoria)
        voltas = " ".join(["1:28.5"] * 6)
        try:
            a.mostrar(self.macio)
            self._digitar(a, MEDIO, voltas, mapa="2")
            a._autonomia[MEDIO + " · mapa 2"].set("20")
            a.var_comb_ini.set("40")
            a.calcular_agora()
        finally:
            a.destroy()
        guardado = memoria["Road Atlanta"]
        self.assertEqual(guardado["combustivel_inicial"], "40")
        self.assertEqual(guardado["manuais"],
                         [{"pneu": MEDIO, "mapa": "2", "voltas": voltas}])
        self.assertEqual(guardado["autonomia"], {MEDIO + " · mapa 2": "20"})
        b = self._painel_com_memoria(memoria)
        try:
            b.mostrar(_sessao(MACIO, FOTO_MACIO, pista="Road Atlanta"))
            self.assertEqual(b.var_comb_ini.get(), "40")
            self.assertIn(MEDIO + " · mapa 2", b._modelos)
            c = b.montar_corrida()
            self.assertAlmostEqual(c.combustivel_inicial_l, 40.0)
            self.assertEqual(c.autonomia_voltas, {MEDIO + " · mapa 2": 20})
        finally:
            b.destroy()

    def test_sem_sessao_so_com_stints_digitados(self):
        memoria = {}
        p = self._painel_com_memoria(memoria)
        try:
            p.mostrar(None)
            self.assertEqual(p._modelos, {})
            self._digitar(p, MACIO, "1:26.6 1:26.7 1:26.6 1:26.8 1:26.7 1:26.9")
            self._digitar(p, MEDIO, "1:28.5 1:28.5 1:28.6 1:28.5 1:28.6 1:28.7")
            p.var_voltas.set("27")
            p._pneus[MACIO]["vida"].set("14")
            res = p.calcular_agora()
            self.assertNotIn("erro", res)
            self.assertIn("", memoria)                  # guardado sem pista
        finally:
            p.destroy()
        q = self._painel_com_memoria(memoria)
        try:
            q.mostrar(None)                             # ao abrir o programa
            self.assertEqual(set(q._modelos), {MACIO, MEDIO})
        finally:
            q.destroy()

    def test_consumo_nao_se_digita(self):
        # 0.16.0: o consumo depende da tocada e do mapa de combustível, então
        # vem do treino; o "consumo na prova" e o consumo do pneu digitado
        # saíram. Preferência antiga com eles abre normalmente — e o pneu
        # digitado de antes (um tempo só) vira um stint de uma volta (0.17.0).
        p = self.p
        self.assertFalse(hasattr(p, "var_cons_prova"))
        self.assertNotIn("consumo_prova", p.estado())
        p._aplicar_estado({"consumo_prova": "6,5", "voltas": "27",
                           "manuais": [{"pneu": MEDIO, "tempo": "1:28.5",
                                        "consumo": "2,4"}]})
        self.assertEqual(p.var_voltas.get(), "27")
        self.assertEqual(p.estado()["manuais"],
                         [{"pneu": MEDIO, "mapa": "1", "voltas": "1:28.5"}])
        self.assertFalse(hasattr(p.montar_corrida(), "consumo_prova_l"))

    def test_parada_zero_e_recusada(self):
        for valor in ("0", "-5"):
            self.p.var_parada.set(valor)
            with self.assertRaises(ValueError) as ctx:
                self.p.montar_corrida()
            self.assertIn("maior que zero", str(ctx.exception))

    def test_cancelar_no_meio_do_calculo(self):
        import time
        self._preencher_como_nas_fotos()
        anterior = self.p.calcular_agora()          # um resultado na tela
        self.raiz.update()
        widgets_antes = len(list(_widgets(self.p.area.corpo)))
        self.assertEqual(str(self.p.btn_cancelar.cget("state")), "disabled")
        self.p._calcular()
        self.assertEqual(str(self.p.btn_cancelar.cget("state")), "normal")
        self.p._cancelar_calculo()
        # A thread da conta devolve o resultado pelo `after` do Tk, que só
        # funciona com o laço principal rodando — como no programa.
        limite = time.time() + 30

        def conferir():
            if not self.p._calculando or time.time() > limite:
                self.raiz.quit()
            else:
                self.raiz.after(20, conferir)
        self.raiz.after(20, conferir)
        self.raiz.mainloop()
        self.assertFalse(self.p._calculando)
        self.assertEqual(self.p.lbl.cget("text"), "cálculo cancelado")
        self.assertEqual(str(self.p.btn_calc.cget("state")), "normal")
        self.assertEqual(str(self.p.btn_cancelar.cget("state")), "disabled")
        # o resultado anterior continua na tela
        self.assertEqual(len(list(_widgets(self.p.area.corpo))), widgets_antes)
        self.assertIs(self.p._ultimo, anterior)




if __name__ == "__main__":
    unittest.main()

"""Motor da estratégia, 0.17.0: o que o piloto pediu em 16/11/2026.

- Confiança mínima: opção (pneu · mapa) sem o treino mínimo para a prova fica
  fora da conta, e o resultado diz o que falta treinar (5 voltas limpas, e um
  stint de pelo menos 1/3 do stint mais longo que a prova pode pedir dela;
  confiança alta com 12 voltas e 2/3).
- Consumo ligado ou desligado identificado em cada opção; sem consumo medido,
  vale a autonomia que o piloto informar (voltas por tanque), ou a prova toda.
- Voltas digitadas, volta a volta, por pneu e mapa: um stint a mais.
- O efeito do mapa não passa de um pneu para outro (`test_mapa_combustivel`).
"""

import os
import random
import sys
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from gt7 import estrategia as est  # noqa: E402
from test_estrategia import DURO, MACIO, MEDIO, _sessao  # noqa: E402


def _treino(nome, base, n, consumo=3.0, mapa=None, deg=0.0, semente=1):
    r = random.Random(semente)
    s = _sessao(nome, [base + deg * k + r.gauss(0, 0.05) for k in range(n)],
                consumo=consumo)
    for v in s.voltas:
        v.mapa = mapa
    return s


class Confianca(unittest.TestCase):

    @staticmethod
    def _m(n, alcance=None):
        return {"n_voltas": n, "idade_max_treinada": float((alcance or n) - 1)}

    def test_niveis(self):
        c = est.confianca
        self.assertEqual(c(self._m(4), 10)["nivel"], "insuficiente")      # < 5 voltas
        self.assertEqual(c(self._m(5), 15)["nivel"], "média")             # 5 × 3 = 15
        self.assertEqual(c(self._m(5), 16)["nivel"], "insuficiente")      # 5 × 3 < 16
        self.assertEqual(c(self._m(12), 18)["nivel"], "alta")             # 12 ≥ 2/3 de 18
        self.assertEqual(c(self._m(12), 19)["nivel"], "média")
        self.assertEqual(c(self._m(11), 9)["nivel"], "média")             # < 12 voltas

    def test_diz_o_que_falta(self):
        i = est.confianca(self._m(6), 27)
        self.assertEqual(i["nivel"], "insuficiente")
        self.assertEqual(i["minimo"], 9)
        self.assertIn("pelo menos 9 voltas", i["falta"])
        i = est.confianca(self._m(10), 27)
        self.assertEqual(i["nivel"], "média")
        self.assertIn("18 voltas", i["falta"])
        self.assertIn("mais 2 volta",
                      est.confianca({"n_voltas": 3, "idade_max_treinada": 9.0}, 12)["falta"])

    def test_stint_maximo_pela_prova_vida_e_tanque(self):
        m = est.modelos_das_sessoes([_treino(MACIO, 86.0, 8, consumo=4.0)],
                                    forma="constante")
        c = est.Corrida(40, tanque_l=100.0)
        self.assertEqual(est.stint_maximo(c, m, MACIO), 25)               # 100 L / 4
        c = est.Corrida(40, tanque_l=100.0, vida_pneu={MACIO: 12})
        self.assertEqual(est.stint_maximo(c, m, MACIO), 12)
        self.assertEqual(est.stint_maximo(est.Corrida(10, tanque_l=100.0), m, MACIO), 10)
        tempo = est.Corrida(0, duracao_s=15 * 60.0, tanque_l=100.0)
        self.assertEqual(est.stint_maximo(tempo, m, MACIO), 12)           # 900/86 → 11 + 1


class ExigirConfianca(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.m = est.modelos_das_sessoes(
            [_treino(MACIO, 86.0, 14, consumo=3.0, deg=0.05),
             _treino(MEDIO, 87.0, 4, consumo=2.5, semente=2)], forma="auto")

    def test_opcao_sem_o_minimo_fica_fora_e_o_resultado_diz(self):
        c = est.Corrida(30, perda_pit_s=25.0, tanque_l=100.0)
        res = est.avaliar(c, self.m, n_mc=50, exigir_confianca=True)
        self.assertNotIn("erro", res)
        self.assertEqual(res["confianca"][MEDIO]["nivel"], "insuficiente")
        self.assertFalse(any(cp == MEDIO for e in res["finalistas"]
                             for cp, _n in e["stints"]))
        self.assertTrue(any(a.startswith(MEDIO + " fica fora da conta")
                            for a in res["avisos"]), res["avisos"])
        # sem exigir (uso direto do motor), o médio entra como antes
        livre = est.avaliar(c, self.m, n_mc=50)
        self.assertNotIn("confianca", livre)

    def test_obrigatorio_sem_o_minimo_explica(self):
        c = est.Corrida(30, perda_pit_s=25.0, compostos_obrigatorios=["Médio"])
        res = est.avaliar(c, self.m, n_mc=50, exigir_confianca=True)
        self.assertIn("erro", res)
        self.assertIn("Médio", res["erro"])
        self.assertIn("falta", res["erro"])

    def test_nada_com_o_minimo(self):
        m = est.modelos_das_sessoes([_treino(MACIO, 86.0, 4)], forma="constante")
        res = est.avaliar(est.Corrida(30, perda_pit_s=25.0), m, n_mc=50,
                          exigir_confianca=True)
        self.assertIn("nenhum pneu com o treino mínimo", res["erro"])
        self.assertEqual(res["confianca"][MACIO]["nivel"], "insuficiente")

    def test_confianca_media_na_vencedora_vira_nota(self):
        c = est.Corrida(30, perda_pit_s=25.0, tanque_l=100.0)
        res = est.avaliar(c, self.m, n_mc=50, exigir_confianca=True)
        if res["confianca"][MACIO]["nivel"] == "média":
            self.assertTrue(any("confiança média" in n_ for n_ in res["notas"]))

    def test_prova_por_tempo_tambem_exige(self):
        c = est.Corrida(0, duracao_s=40 * 60.0, perda_pit_s=25.0, tanque_l=100.0)
        res = est.avaliar(c, self.m, n_mc=30, exigir_confianca=True)
        self.assertTrue(res.get("por_tempo"))
        self.assertEqual(res["confianca"][MEDIO]["nivel"], "insuficiente")


class ConsumoEAutonomia(unittest.TestCase):

    def test_consumo_medido_ou_desligado(self):
        m = est.modelos_das_sessoes([_treino(MACIO, 86.0, 8, consumo=3.0),
                                     _treino(MEDIO, 87.0, 8, consumo=0.0)],
                                    forma="constante")
        self.assertEqual(m[MACIO]["consumo"], "medido")
        self.assertEqual(m[MEDIO]["consumo"], "desligado")

    def test_autonomia_informada_limita_o_stint(self):
        m = est.modelos_das_sessoes([_treino(MEDIO, 87.0, 12, consumo=0.0)],
                                    forma="constante")
        sem = est.Corrida(30, perda_pit_s=25.0)
        self.assertEqual(est._tetos_por_composto(sem, m, [MEDIO], 30)[MEDIO], 30)
        com = est.Corrida(30, perda_pit_s=25.0, autonomia_voltas={MEDIO: 12})
        self.assertEqual(est._tetos_por_composto(com, m, [MEDIO], 30)[MEDIO], 12)
        res = est.avaliar(com, m, n_mc=30)
        self.assertGreaterEqual(res["melhor"]["paradas"], 2)              # 30 / 12
        self.assertTrue(any("vale a autonomia informada" in n_ for n_ in res["notas"]))
        res = est.avaliar(sem, m, n_mc=30)
        self.assertTrue(any("supõe que o tanque dura a prova toda" in a
                            for a in res["avisos"]))

    def test_consumo_medido_vale_mais_que_a_autonomia(self):
        m = est.modelos_das_sessoes([_treino(MACIO, 86.0, 8, consumo=4.0)],
                                    forma="constante")
        c = est.Corrida(30, autonomia_voltas={MACIO: 5})
        self.assertEqual(est._tetos_por_composto(c, m, [MACIO], 30)[MACIO], 25)


class VoltasDigitadas(unittest.TestCase):

    def test_so_digitadas_viram_uma_opcao(self):
        tempos = [87.0, 87.1, 87.2, 87.2, 87.3, 87.4]
        m = est.modelos_das_sessoes([], digitadas=[
            {"pneu": DURO, "mapa": 2, "tempos": tempos}], forma="auto")
        d = m[DURO + " · mapa 2"]
        self.assertEqual((d["composto"], d["mapa"]), (DURO, 2))
        self.assertEqual((d["voltas_gravadas"], d["voltas_digitadas"]), (0, 6))
        self.assertEqual(d["consumo"], "sem dado")
        self.assertEqual(d["consumo_l_volta"], 0.0)
        self.assertEqual(d["idade_max_treinada"], 5.0)
        self.assertAlmostEqual(d["media_s"], sum(tempos) / 6)

    def test_somam_ao_treino_gravado_do_mesmo_pneu_e_mapa(self):
        gravado = _treino(MACIO, 86.0, 5, consumo=3.0)
        m = est.modelos_das_sessoes([gravado], digitadas=[
            {"pneu": MACIO, "mapa": 1, "tempos": [86.1, 86.0, 86.2, 86.1, 86.3, 86.2]}],
            forma="constante")
        x = m[MACIO]
        self.assertEqual((x["voltas_gravadas"], x["voltas_digitadas"]), (5, 6))
        self.assertEqual(x["n_voltas"], 11)
        self.assertEqual(x["n_stints"], 2)
        self.assertEqual(x["consumo"], "medido")                     # das gravadas
        self.assertAlmostEqual(x["consumo_l_volta"], 3.0, places=6)
        self.assertFalse(x["combustivel_separavel"])                  # sem tanque
        res = est.avaliar(est.Corrida(20, perda_pit_s=25.0), m, n_mc=20)
        self.assertTrue(any("digitada" in n_ for n_ in res["notas"]))

    def test_volta_ruim_digitada_fica_fora(self):
        m = est.modelos_das_sessoes([], digitadas=[
            {"pneu": MEDIO, "mapa": 1, "tempos": [87.0, 87.1, 95.0, 87.1, 87.2, 87.2]}],
            forma="constante")
        self.assertEqual(m[MEDIO]["n_voltas"], 5)
        self.assertEqual(m[MEDIO]["atipicas"][0][0], 3)              # a 3ª volta

    def test_poucas_voltas_digitadas_nao_viram_modelo(self):
        m = est.modelos_das_sessoes([], digitadas=[
            {"pneu": MEDIO, "mapa": 1, "tempos": [87.0, 87.1]}])
        self.assertEqual(m, {})


if __name__ == "__main__":
    unittest.main()

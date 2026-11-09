"""Testes do módulo de estratégia.

Rodar da pasta do projeto:

    python -m unittest discover -s tests -v

As sessões são montadas em memória (`_sessao`), sem tocar em `sessoes/`.
"""

import os
import random
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gt7 import estrategia as est  # noqa: E402
from gt7.session import CHANNEL_IDX, CHANNEL_NAMES, Lap, Session  # noqa: E402

MACIO, MEDIO, DURO = "Racing Soft", "Racing Medium", "Racing Hard"

# Os dados das fotos de 25/10/2026, que o piloto usou para pedir esta função.
FOTO_MACIO = [86.833, 86.923, 86.422, 86.244, 86.730]
FOTO_MEDIO = [88.506, 88.571, 88.460, 88.559, 88.460, 88.266, 88.487,
              88.719, 88.728]


def _amostras(tempo_s, comb_ini, comb_fim, temp=80.0, n=80):
    """Uma volta sintética: velocidade e temperatura constantes, tanque
    descendo em linha reta. O suficiente para stints, consumo e boxes."""
    vazio = [0] * len(CHANNEL_NAMES)
    vazio[CHANNEL_IDX["surface"]] = "TTTT"
    saida = []
    for i in range(n):
        f = i / (n - 1)
        a = list(vazio)
        a[CHANNEL_IDX["t_ms"]] = int(tempo_s * 1000 * f)
        a[CHANNEL_IDX["dist_m"]] = 4000.0 * f
        a[CHANNEL_IDX["speed_kmh"]] = 160.0
        a[CHANNEL_IDX["fuel"]] = comb_ini + (comb_fim - comb_ini) * f
        for r in ("fl", "fr", "rl", "rr"):
            a[CHANNEL_IDX["tyre_temp_" + r]] = temp
        saida.append(tuple(a))
    return saida


def _sessao(pneu, tempos, tanque=100.0, consumo=3.0, pista="Teste"):
    """Uma sessão com um stint só, voltas numeradas a partir de 1."""
    s = Session(pista=pista)
    bordo = tanque
    for i, t in enumerate(tempos):
        v = Lap(i + 1)
        v.tempo_ms = int(round(t * 1000))
        v.pneu = pneu
        v.amostras = _amostras(t, bordo, bordo - consumo)
        bordo -= consumo
        s.voltas.append(v)
    return s


def _corrida_das_fotos(**extra):
    kw = dict(paradas_min=0, paradas_max=2, perda_pit_s=33.4,
              variacao_pit_s=0.0, vida_pneu={MACIO: 14},
              queda_pneu={MACIO: (10, 0.3)})
    kw.update(extra)
    return est.Corrida(27, **kw)


def _modelos_das_fotos():
    return est.modelos_das_sessoes(
        [_sessao(MACIO, FOTO_MACIO, consumo=3.2),
         _sessao(MEDIO, FOTO_MEDIO, consumo=2.4)],
        formas={MEDIO: "constante"})


def _modelos_constantes(**ritmos):
    """Compostos com ritmo constante e pouco ruído, um por argumento.

    Consumo de 2 L/volta: um tanque de 100 L aguenta 50 voltas, então nos
    testes quem limita o stint é a regra que o teste põe, não o combustível.
    """
    r = random.Random(1)
    sessoes = [_sessao(nome, [base + r.gauss(0, 0.05) for _ in range(8)],
                       consumo=2.0)
               for nome, base in ritmos.items()]
    return est.modelos_das_sessoes(sessoes, forma="constante")


def _achar(res, stints):
    return next((e for e in res["finalistas"] if e["stints"] == stints), None)


class CenarioDasFotos(unittest.TestCase):
    """A conta feita à mão em 25/10/2026 tem de sair igual do programa:
    macio 13 + parada 33,4 s + macio 14 em 39:39.9, médio 27 em 39:50.3."""

    @classmethod
    def setUpClass(cls):
        cls.modelos = _modelos_das_fotos()
        cls.res = est.avaliar(_corrida_das_fotos(), cls.modelos,
                              finalistas=8, n_mc=6000, semente=7)

    def test_modelos_saem_das_voltas(self):
        m, d = self.modelos[MACIO], self.modelos[MEDIO]
        self.assertAlmostEqual(m["media_s"], 86.6304, places=3)
        self.assertAlmostEqual(m["sigma"], 0.2869, places=3)
        self.assertEqual(m["forma"], "constante")
        self.assertAlmostEqual(d["media_s"], 88.5284, places=3)
        self.assertAlmostEqual(d["sigma"], 0.1411, places=3)
        self.assertEqual(d["forma"], "constante")
        self.assertFalse(m["combustivel_separavel"])

    def test_melhor_estrategia_e_dois_stints_de_macio(self):
        melhor = self.res["melhor"]
        self.assertEqual(melhor["paradas"], 1)
        self.assertEqual(sorted(n for _c, n in melhor["stints"]), [13, 14])
        self.assertTrue(all(c == MACIO for c, _n in melhor["stints"]))

    def test_tempo_determinista_bate_com_a_conta_a_mao(self):
        a = est.tempo_determinista({"stints": [(MACIO, 13), (MACIO, 14)]},
                                   _corrida_das_fotos(), self.modelos)
        # 27 x 86,6304 + queda (3,0 + 4,5) + 33,4
        self.assertAlmostEqual(a["tempo_s"], 2379.921, places=2)
        self.assertAlmostEqual(a["tempo_pit_total_s"], 33.4, places=6)
        b = est.tempo_determinista({"stints": [(MEDIO, 27)]},
                                   _corrida_das_fotos(), self.modelos)
        self.assertAlmostEqual(b["tempo_s"], 2390.268, places=2)

    def test_monte_carlo_bate_com_a_conta_a_mao(self):
        a = self.res["melhor"]["mc"]
        b = _achar(self.res, [(MEDIO, 27)])
        self.assertIsNotNone(b, "o médio sem parada tem de estar entre as finalistas")
        self.assertAlmostEqual(a["media_s"], 2379.9, delta=0.5)
        self.assertAlmostEqual(b["mc"]["media_s"], 2390.3, delta=0.3)
        # desvio: oscilação volta a volta + incerteza da média de cada pneu
        self.assertTrue(3.2 < a["desvio_s"] < 4.4, a["desvio_s"])
        self.assertTrue(1.2 < b["mc"]["desvio_s"] < 1.8, b["mc"]["desvio_s"])
        self.assertAlmostEqual(b["delta_s"], 10.3, delta=0.6)
        self.assertLess(b["prob_melhor"], 3.0)
        self.assertLess(a["p05_s"], a["media_s"])
        self.assertGreater(a["p95_s"], a["media_s"])

    def test_espelho_empata(self):
        # 13+14 e 14+13 são a mesma corrida: vencem uma da outra ~50%.
        # (Regressão: comparar vetores ORDENADOS dava 0% ou 100%.)
        espelho = [e for e in self.res["finalistas"]
                   if e["paradas"] == 1 and all(c == MACIO for c, _ in e["stints"])
                   and e is not self.res["melhor"]]
        self.assertTrue(espelho)
        self.assertTrue(35.0 < espelho[0]["prob_melhor"] < 65.0,
                        espelho[0]["prob_melhor"])

    def test_parada_cara_inverte_a_escolha(self):
        # o ponto de virada calculado à mão: ~43,7 s
        res = est.avaliar(_corrida_das_fotos(perda_pit_s=46.0), self.modelos,
                          n_mc=2000)
        self.assertEqual(res["melhor"]["stints"], [(MEDIO, 27)])
        res = est.avaliar(_corrida_das_fotos(perda_pit_s=41.0), self.modelos,
                          n_mc=2000)
        self.assertEqual(res["melhor"]["paradas"], 1)


class TempoDeParadaETemposExtras(unittest.TestCase):

    def setUp(self):
        self.m = _modelos_constantes(**{MACIO: 90.0})
        self.base = est.tempo_determinista(
            {"stints": [(MACIO, 20)]}, est.Corrida(20), self.m)["tempo_s"]

    def _tempo(self, stints, **kw):
        return est.tempo_determinista({"stints": stints},
                                      est.Corrida(20, **kw), self.m)

    def test_parada_entra_com_o_valor_informado(self):
        t = self._tempo([(MACIO, 10), (MACIO, 10)], perda_pit_s=33.4)
        self.assertAlmostEqual(t["tempo_s"] - self.base, 33.4, places=6)
        self.assertEqual(t["paradas_s"], [33.4])

    def test_detalhamento_opcional_da_parada(self):
        t = self._tempo([(MACIO, 10), (MACIO, 10)], perda_pit_s=20.0,
                        troca_pneu_s=9.0)
        self.assertAlmostEqual(t["tempo_s"] - self.base, 29.0, places=6)

    def test_extra_uma_vez_na_prova(self):
        t = self._tempo([(MACIO, 20)],
                        extras=[est.tempo_extra("largada", 2.5, "prova")])
        self.assertAlmostEqual(t["tempo_s"] - self.base, 2.5, places=6)
        self.assertAlmostEqual(t["extras_s"], 2.5, places=6)

    def test_extra_por_volta(self):
        t = self._tempo([(MACIO, 20)],
                        extras=[est.tempo_extra("pelotão", 0.4, "volta")])
        self.assertAlmostEqual(t["tempo_s"] - self.base, 0.4 * 20, places=6)

    def test_extra_por_parada(self):
        extra = [est.tempo_extra("tráfego na saída do box", 3.0, "parada")]
        sem = self._tempo([(MACIO, 20)], extras=extra)
        self.assertAlmostEqual(sem["extras_s"], 0.0, places=6)
        duas = self._tempo([(MACIO, 7), (MACIO, 7), (MACIO, 6)],
                           perda_pit_s=30.0, extras=extra)
        self.assertAlmostEqual(duas["tempo_s"] - self.base, 2 * 30.0 + 2 * 3.0,
                               places=6)

    def test_extras_somam(self):
        t = self._tempo([(MACIO, 10), (MACIO, 10)], perda_pit_s=30.0,
                        extras=[est.tempo_extra("a", 1.0, "prova"),
                                est.tempo_extra("b", 0.1, "volta"),
                                est.tempo_extra("c", 2.0, "parada")])
        self.assertAlmostEqual(t["extras_s"], 1.0 + 2.0 + 2.0, places=6)

    def test_extra_negativo_e_permitido(self):
        # vácuo, safety car que favorece: o piloto decide o sinal
        t = self._tempo([(MACIO, 20)],
                        extras=[est.tempo_extra("vácuo", -0.1, "volta")])
        self.assertAlmostEqual(t["tempo_s"] - self.base, -2.0, places=6)

    def test_modo_invalido(self):
        with self.assertRaises(ValueError):
            est.tempo_extra("x", 1.0, "por_semana")

    def test_desvio_do_extra_alarga_a_faixa(self):
        estr = {"stints": [(MACIO, 20)]}
        firme = est.monte_carlo(estr, est.Corrida(20, extras=[
            est.tempo_extra("pelotão", 5.0, "prova", 0.0)]), self.m, n=3000,
            rnd=random.Random(3))
        incerto = est.monte_carlo(estr, est.Corrida(20, extras=[
            est.tempo_extra("pelotão", 5.0, "prova", 4.0)]), self.m, n=3000,
            rnd=random.Random(3))
        self.assertAlmostEqual(incerto["media_s"], firme["media_s"], delta=0.4)
        self.assertGreater(incerto["desvio_s"], firme["desvio_s"] + 2.0)

    def test_extras_mudam_a_escolha(self):
        # sem extras a parada compensa; com tráfego caro na saída do box, não
        m = _modelos_constantes(**{MACIO: 86.0, MEDIO: 88.0})
        kw = dict(paradas_max=1, perda_pit_s=25.0, vida_pneu={MACIO: 14})
        livre = est.avaliar(est.Corrida(27, **kw), m, n_mc=1000)
        self.assertEqual(livre["melhor"]["paradas"], 1)
        caro = est.avaliar(est.Corrida(27, extras=[
            est.tempo_extra("tráfego", 40.0, "parada")], **kw), m, n_mc=1000)
        self.assertEqual(caro["melhor"]["stints"], [(MEDIO, 27)])


class QuedaEVidaDoPneu(unittest.TestCase):

    def test_queda_acumulada(self):
        c = est.Corrida(27, queda_pneu={MACIO: (10, 0.3)})
        # idade 0 = 1ª volta do jogo de pneus
        self.assertEqual(c.queda(MACIO, 8), 0.0)          # volta 9
        self.assertAlmostEqual(c.queda(MACIO, 9), 0.3)    # volta 10
        self.assertAlmostEqual(c.queda(MACIO, 12), 1.2)   # volta 13
        self.assertEqual(c.queda(MEDIO, 20), 0.0)

    def test_vida_do_pneu_limita_o_stint(self):
        m = _modelos_constantes(**{MACIO: 86.0})
        corrida = est.Corrida(27, paradas_max=3, perda_pit_s=30.0,
                              vida_pneu={MACIO: 10})
        for e in est.enumerar(corrida, m):
            self.assertTrue(all(n <= 10 for _c, n in e["stints"]), e)
        res = est.avaliar(corrida, m, n_mc=500)
        self.assertEqual(res["melhor"]["paradas"], 2)

    def test_tanque_limita_o_stint(self):
        m = _modelos_constantes(**{MACIO: 86.0})
        self.assertAlmostEqual(m[MACIO]["consumo_l_volta"], 2.0, places=3)
        m[MACIO]["consumo_l_volta"] = 5.0
        corrida = est.Corrida(27, paradas_max=2, tanque_l=100.0)
        for e in est.enumerar(corrida, m):
            self.assertTrue(all(n <= 20 for _c, n in e["stints"]), e)


class Regulamento(unittest.TestCase):

    def setUp(self):
        # o macio é tão melhor que, livre, a prova é só de macio
        self.m = _modelos_constantes(**{MACIO: 86.0, MEDIO: 88.0, DURO: 89.0})

    def _avaliar(self, **kw):
        base = dict(paradas_min=0, paradas_max=2, perda_pit_s=30.0)
        base.update(kw)
        return est.avaliar(est.Corrida(27, **base), self.m, n_mc=400)

    def test_livre_usa_so_o_mais_rapido(self):
        res = self._avaliar()
        self.assertEqual(res["melhor"]["stints"], [(MACIO, 27)])

    def test_um_pneu_obrigatorio(self):
        res = self._avaliar(compostos_obrigatorios=[DURO])
        for e in res["finalistas"]:
            self.assertIn(DURO, [c for c, _n in e["stints"]])

    def test_dois_pneus_obrigatorios(self):
        res = self._avaliar(compostos_obrigatorios=[MEDIO, DURO])
        for e in res["finalistas"]:
            usados = {c for c, _n in e["stints"]}
            self.assertTrue({MEDIO, DURO} <= usados, e["stints"])

    def test_paradas_obrigatorias(self):
        res = self._avaliar(paradas_min=2)
        for e in res["finalistas"]:
            self.assertGreaterEqual(e["paradas"], 2)

    def test_regras_combinadas(self):
        res = self._avaliar(paradas_min=1, compostos_obrigatorios=[MEDIO])
        for e in res["finalistas"]:
            self.assertGreaterEqual(e["paradas"], 1)
            self.assertIn(MEDIO, [c for c, _n in e["stints"]])
        # com uma parada só e o médio obrigatório, o melhor é encurtar o médio
        melhor = res["melhor"]["stints"]
        self.assertEqual(min(n for c, n in melhor if c == MEDIO), 1)

    def test_obrigatorio_sem_treino_explica(self):
        m = _modelos_constantes(**{MACIO: 86.0})
        res = est.avaliar(est.Corrida(27, compostos_obrigatorios=[MEDIO]), m)
        self.assertIn("erro", res)
        self.assertIn(MEDIO, res["erro"])

    def test_paradas_que_nao_cabem(self):
        res = self._avaliar(paradas_min=30, paradas_max=30)
        self.assertIn("erro", res)

    def test_maximo_menor_que_minimo_vale_o_minimo(self):
        c = est.Corrida(27, paradas_min=2, paradas_max=1)
        self.assertEqual(c.paradas_max, 2)


class SessoesETreino(unittest.TestCase):

    def test_compostos_de_sessoes_diferentes(self):
        m = est.modelos_das_sessoes([_sessao(MACIO, FOTO_MACIO),
                                     _sessao(MEDIO, FOTO_MEDIO)])
        self.assertEqual(set(m), {MACIO, MEDIO})
        self.assertEqual(m[MACIO]["n_sessoes"], 1)

    def test_mesmo_composto_em_duas_sessoes(self):
        a = _sessao(MEDIO, FOTO_MEDIO, tanque=100.0)
        b = _sessao(MEDIO, FOTO_MEDIO[:6], tanque=40.0)
        m = est.modelos_das_sessoes([a, b])[MEDIO]
        self.assertEqual(m["n_stints"], 2)
        self.assertEqual(m["n_sessoes"], 2)
        self.assertEqual(m["n_voltas"], 15)
        # cada stint recomeça com pneu novo
        self.assertEqual(m["idades"].count(0.0), 2)

    def test_uma_sessao_continua_funcionando(self):
        m = est.modelos_da_sessao(_sessao(MACIO, FOTO_MACIO))
        self.assertIn(MACIO, m)

    def test_consumo_medido(self):
        m = est.modelos_das_sessoes([_sessao(MEDIO, FOTO_MEDIO, consumo=2.4)])
        self.assertAlmostEqual(m[MEDIO]["consumo_l_volta"], 2.4, places=3)

    def test_volta_excluida_nao_entra_mas_conta_idade(self):
        tempos = [86.5, 86.6, 95.5, 86.7, 86.8, 86.9]
        s = _sessao(MACIO, tempos)
        s.voltas[2].incluida = False          # a volta do erro
        s.voltas[2].flags = ["batida"]
        m = est.modelos_da_sessao(s)[MACIO]
        self.assertNotIn(95.5, m["voltas_s"])
        self.assertEqual(m["idades"], [0.0, 1.0, 3.0, 4.0, 5.0])

    def test_pico_isolado_fica_fora_e_e_explicado(self):
        # as voltas reais do macio em Road Atlanta, 25/10/2026, com a volta 7
        # (o erro de propósito) no meio
        tempos = [86.611, 86.631, 86.587, 86.398, 86.866, 95.466, 86.752,
                  86.425, 88.215, 89.483, 87.269]
        m = est.modelos_da_sessao(_sessao(MACIO, tempos))[MACIO]
        self.assertNotIn(95.466, m["voltas_s"])
        # 0.15.0: 88,215 e 89,483 em sequência (o ritmo volta a 87,3 depois)
        # também saem — antes ficavam e viravam "desgaste" de +0,18 s/volta
        self.assertEqual(len(m["voltas_s"]), 8)
        self.assertEqual([a[0] for a in m["atipicas"]], [6, 9, 10])
        self.assertLess(m["sigma"], 0.3)       # era 2,7 com tudo, 0,82 sem a 6
        self.assertLess(abs(est.degradacao_por_volta(m)), 0.08)
        # a idade das voltas seguintes continua contando a volta descartada
        self.assertIn(6.0, m["idades"])
        self.assertNotIn(5.0, m["idades"])
        self.assertIn(10.0, m["idades"])        # a última, 87,269, fica
        frases = est.descrever_atipicas({MACIO: m})
        self.assertEqual(len(frases), 3)
        self.assertIn("volta 6", frases[0])
        self.assertIn("1:35.466", frases[0])

    def test_desgaste_progressivo_nao_e_pico(self):
        tempos = [86.6, 86.6, 86.7, 86.9, 87.4, 88.2, 89.3, 90.8]
        self.assertEqual(est._voltas_atipicas(tempos), {})

    def test_pneu_despencando_no_fim_nao_e_pico(self):
        tempos = [86.6, 86.6, 86.7, 86.7, 86.8, 92.5]
        self.assertEqual(est._voltas_atipicas(tempos), {})

    def test_incidente_de_varias_voltas_fica_fora(self):
        # duas voltas ruins seguidas e o ritmo voltando depois
        tempos = [86.6, 86.6, 86.5, 86.7, 88.3, 89.5, 86.8, 86.7]
        self.assertEqual(sorted(est._voltas_atipicas(tempos)), [4, 5])
        # três seguidas
        tempos = [86.6, 86.6, 88.0, 88.4, 88.1, 86.7, 86.6]
        self.assertEqual(sorted(est._voltas_atipicas(tempos)), [2, 3, 4])

    def test_tanque_esvaziando_e_pneu_esquentando_nao_sao_incidente(self):
        self.assertEqual(est._voltas_atipicas([88.0, 87.8, 87.6, 87.5, 87.6, 87.8]), {})
        self.assertEqual(est._voltas_atipicas([88.4, 87.6, 87.0, 86.9, 86.9, 87.0]), {})
        self.assertEqual(est._voltas_atipicas([86.6, 86.8, 87.1, 87.5, 88.0, 88.6]), {})

    def test_oscilacao_normal_nao_e_pico(self):
        self.assertEqual(est._voltas_atipicas(FOTO_MACIO), {})
        self.assertEqual(est._voltas_atipicas(FOTO_MEDIO), {})

    def test_sem_rotulo_nao_vira_modelo(self):
        self.assertEqual(est.modelos_das_sessoes([_sessao("", FOTO_MACIO)]), {})

    def test_forma_forcada_que_nao_cabe_cai_para_constante(self):
        m = est.modelos_das_sessoes([_sessao(MACIO, FOTO_MACIO[:3])],
                                    formas={MACIO: "joelho"})
        self.assertEqual(m[MACIO]["forma"], "constante")

    def test_diagnostico_separa_pendencia_de_sugestao(self):
        dg = est.diagnostico_treino([_sessao(MACIO, FOTO_MACIO)])
        c = dg["compostos"][0]
        self.assertTrue(c["pronto"])           # 5 voltas bastam para calcular
        self.assertTrue(c["sugestoes"])        # mas um 2º stint ajudaria
        dg = est.diagnostico_treino(_sessao(MACIO, FOTO_MACIO[:3]))
        self.assertFalse(dg["compostos"][0]["pronto"])


class RegressoesDoAjuste(unittest.TestCase):
    """Os erros que o CHANGELOG de 12/09/2026 registra não podem voltar."""

    def test_um_stint_nao_separa_pneu_de_combustivel(self):
        idades = [float(k) for k in range(10)]
        comb = [100.0 - 3.0 * k for k in range(10)]
        tempos = [90.0 + 0.1 * k + random.Random(k).gauss(0, 0.05)
                  for k in range(10)]
        m = est.ajustar(idades, comb, tempos)
        self.assertFalse(m["combustivel_separavel"])
        self.assertLess(m["correlacao_idade_combustivel"], -0.99)

    def test_cargas_diferentes_separam(self):
        r = random.Random(5)
        idades, comb, tempos = [], [], []
        for tanque in (100.0, 35.0):
            for k in range(10):
                c = tanque - 3.0 * k
                idades.append(float(k))
                comb.append(c)
                tempos.append(90.0 + 0.12 * k + 0.03 * c + r.gauss(0, 0.03))
        m = est.ajustar(idades, comb, tempos, forma="linear")
        self.assertTrue(m["combustivel_separavel"])
        self.assertAlmostEqual(m["coef"]["idade"], 0.12, delta=0.02)
        self.assertAlmostEqual(m["coef"]["combustivel"], 0.03, delta=0.005)

    def test_extrapolacao_nao_despenca(self):
        # parábola para baixo nas 5 primeiras voltas: estendida até a 25,
        # já previu volta de 18 s
        idades = [0.0, 1.0, 2.0, 3.0, 4.0]
        tempos = [90.0, 89.6, 89.4, 89.35, 89.4]
        m = est.ajustar(idades, [0.0] * 5, tempos, usar_combustivel=False,
                        forma="quadratica")
        m["melhor_s"] = min(tempos)
        borda = est.prever(m, 4.0)
        for k in (10, 20, 25):
            self.assertGreaterEqual(est.prever(m, float(k)), borda - 1e-9)

    def test_enumeracao_nao_fica_so_no_primeiro_composto(self):
        # "tudo Soft" saía de um teto global que cortava a lista no meio
        m = _modelos_constantes(**{MACIO: 90.0, MEDIO: 86.0})
        res = est.avaliar(est.Corrida(40, paradas_max=3, perda_pit_s=20.0),
                          m, n_mc=300)
        self.assertEqual(res["melhor"]["stints"], [(MEDIO, 40)])

    def test_semente_reproduz(self):
        m, c = _modelos_das_fotos(), _corrida_das_fotos()
        a = est.avaliar(c, m, n_mc=500, semente=11)
        b = est.avaliar(c, m, n_mc=500, semente=11)
        self.assertEqual(a["melhor"]["mc"]["media_s"],
                         b["melhor"]["mc"]["media_s"])


def _forca_bruta(corrida, modelos, teto):
    """O melhor tempo sem sorteio testando TODAS as sequências de pneus e
    todas as divisões de voltas, até `teto` paradas — o jeito de antes."""
    import itertools
    compostos = list(modelos)
    tetos = est._tetos_por_composto(corrida, modelos, compostos, corrida.voltas)
    melhor = float("inf")
    for p in range(corrida.paradas_min, teto + 1):
        for combo in itertools.product(compostos, repeat=p + 1):
            if corrida.compostos_obrigatorios and not all(
                    c in combo for c in corrida.compostos_obrigatorios):
                continue
            for div in est._divisoes(corrida.voltas, p + 1, 1,
                                     [tetos[c] for c in combo]):
                t = est.tempo_determinista({"stints": list(zip(combo, div))},
                                           corrida, modelos)["tempo_s"]
                melhor = min(melhor, t)
    return melhor


class ParadasDecididasPelaConta(unittest.TestCase):
    """0.12.0: o piloto só dá o mínimo de paradas e os pneus obrigatórios;
    quantas paradas fazer sai da conta."""

    @staticmethod
    def _desgaste_forte(**kw):
        # macio perde 0,8 s por volta desde a 1ª, médio 0,4 s, duro 0,15 s
        base = dict(perda_pit_s=20.0,
                    queda_pneu={MACIO: (1, 0.8), MEDIO: (1, 0.4), DURO: (1, 0.15)})
        base.update(kw)
        return base

    def test_igual_a_forca_bruta(self):
        # tamanhos em que a força bruta ainda é rápida (3 pneus e 13 voltas
        # já são milhões de casos); medido fora do teste com 25 casos maiores:
        # diferença zero em todos
        r = random.Random(3)
        for caso in range(12):
            ritmos = {MACIO: 86 + r.random(), MEDIO: 87.5 + r.random()}
            if caso % 3 == 0:
                ritmos[DURO] = 89 + r.random()
            m = _modelos_constantes(**ritmos)
            voltas = r.randint(5, 7 if DURO in ritmos else 10)
            kw = dict(perda_pit_s=r.choice([5.0, 15.0, 30.0]),
                      queda_pneu={MACIO: (r.randint(1, 4), r.choice([0.3, 0.8, 1.5])),
                                  MEDIO: (r.randint(2, 6), r.choice([0.2, 0.5]))},
                      vida_pneu={MACIO: r.randint(3, 8)},
                      paradas_min=r.choice([0, 0, 1, 2]))
            if r.random() < 0.3:
                kw["compostos_obrigatorios"] = [r.choice(sorted(ritmos))]
            c = est.Corrida(voltas, **kw)
            cands = est.enumerar(c, m)
            if not cands:
                continue
            achado = min(est.tempo_determinista(e, c, m)["tempo_s"] for e in cands)
            teto = min(max(e["paradas"] for e in cands) + 1, voltas - 1)
            self.assertAlmostEqual(achado, _forca_bruta(c, m, teto), places=6, msg=kw)

    def test_desgaste_forte_pede_mais_paradas(self):
        m = _modelos_constantes(**{MACIO: 86.0, MEDIO: 87.5})
        livre = est.avaliar(est.Corrida(40, **self._desgaste_forte()), m, n_mc=200)
        self.assertGreaterEqual(livre["melhor"]["paradas"], 3)
        p0, p1 = livre["paradas_testadas"]
        # a busca passou da melhor e voltou a piorar antes de parar
        self.assertGreater(p1, livre["melhor"]["paradas"])
        com_teto = est.avaliar(est.Corrida(40, paradas_max=1, **self._desgaste_forte()),
                               m, n_mc=200)
        self.assertLessEqual(com_teto["melhor"]["paradas"], 1)
        self.assertGreater(com_teto["melhor"]["mc"]["media_s"],
                           livre["melhor"]["mc"]["media_s"])

    def test_sem_desgaste_nao_inventa_paradas(self):
        m = _modelos_constantes(**{MACIO: 86.0})
        cands = est.enumerar(est.Corrida(30, perda_pit_s=30.0), m)
        self.assertEqual(max(e["paradas"] for e in cands), 2)   # 0, e duas piores
        res = est.avaliar(est.Corrida(30, perda_pit_s=30.0), m, n_mc=200)
        self.assertEqual(res["melhor"]["paradas"], 0)

    def test_minimo_do_regulamento_vale_sem_teto(self):
        m = _modelos_constantes(**{MACIO: 86.0})
        cands = est.enumerar(est.Corrida(30, paradas_min=2, perda_pit_s=30.0), m)
        self.assertTrue(cands)
        self.assertTrue(all(e["paradas"] >= 2 for e in cands))

    def test_prova_longa_e_rapida(self):
        import time
        m = _modelos_constantes(**{MACIO: 86.0, MEDIO: 87.5, DURO: 89.0})
        c = est.Corrida(60, mult_consumo=3.0, **self._desgaste_forte())
        t = time.perf_counter()
        cands = est.enumerar(c, m)
        self.assertLess(time.perf_counter() - t, 3.0)
        # tanque de 100 L a 6 L/volta: 16 voltas por tanque, 3 paradas no mínimo
        self.assertEqual(min(e["paradas"] for e in cands), 3)
        tetos = est._tetos_por_composto(c, m, list(m), 60)
        for e in cands:
            self.assertEqual(sum(n for _c, n in e["stints"]), 60)
            self.assertTrue(all(n <= tetos[cp] for cp, n in e["stints"]))

    def test_por_tempo_tambem_decide(self):
        # a escolha sem teto não perde para nenhum teto fixo de paradas
        m = _modelos_constantes(**{MACIO: 86.0, MEDIO: 87.5})
        kw = dict(duracao_s=45 * 60.0, variacao_pit_s=0.0, **self._desgaste_forte())
        livre = est.avaliar(est.Corrida(0, **kw), m, n_mc=200)
        self.assertGreaterEqual(livre["melhor"]["paradas"], 2)
        self.assertGreater(livre["paradas_testadas"][1], livre["melhor"]["paradas"])
        pontos_livre = livre["melhor"]["determinista"]["pontos"]
        for teto in range(0, 6):
            com_teto = est.avaliar(est.Corrida(0, paradas_max=teto, **kw), m, n_mc=50)
            if "erro" in com_teto:
                continue
            self.assertLessEqual(pontos_livre,
                                 com_teto["melhor"]["determinista"]["pontos"] + 1e-6,
                                 teto)
        for e in livre["finalistas"]:
            self.assertEqual(e["determinista"]["voltas"],
                             sum(n for _c, n in e["stints"]))

    def test_finalistas_variadas(self):
        m = _modelos_constantes(**{MACIO: 86.0, MEDIO: 87.5})
        res = est.avaliar(est.Corrida(40, **self._desgaste_forte()), m, n_mc=100)
        contagem = {}
        for e in res["finalistas"]:
            chave = (tuple(sorted(c for c, _n in e["stints"])), e["paradas"])
            contagem[chave] = contagem.get(chave, 0) + 1
        self.assertLessEqual(max(contagem.values()), 2)
        self.assertGreater(len(contagem), 2)        # mais de uma alternativa


class ProvaPorTempo(unittest.TestCase):
    """Prova por tempo (0.11.0): acaba na primeira passagem pela linha depois
    que o relógio zera; vence quem estiver mais adiante quando o tempo acaba."""

    @staticmethod
    def _tempo(**kw):
        return est.Corrida(0, **kw)

    def test_sem_parada_conta_as_voltas(self):
        m = _modelos_constantes(**{MACIO: 90.0})
        volta = est.prever(m[MACIO], 0.0)
        res = est.avaliar(self._tempo(duracao_s=1845, paradas_max=0), m, n_mc=300)
        self.assertTrue(res["por_tempo"])
        melhor = res["melhor"]
        # 20 voltas (~1800 s) não chegam ao fim do tempo; a 21ª termina a prova
        self.assertEqual(melhor["stints"], [(MACIO, 21)])
        d = melhor["determinista"]
        self.assertEqual(d["voltas"], 21)
        self.assertAlmostEqual(d["distancia"], 20 + (1845 - 20 * volta) / volta,
                               places=9)
        self.assertAlmostEqual(d["termino_s"], 21 * volta, places=6)
        self.assertEqual(melhor["mc"]["voltas_freq"], {21: 100.0})

    def test_prova_mais_curta_que_uma_volta(self):
        m = _modelos_constantes(**{MACIO: 90.0})
        res = est.avaliar(self._tempo(duracao_s=60), m, n_mc=100)
        self.assertEqual(res["melhor"]["stints"], [(MACIO, 1)])
        self.assertAlmostEqual(res["melhor"]["determinista"]["distancia"],
                               60 / est.prever(m[MACIO], 0.0), places=6)

    def test_candidatas_terminam_nas_voltas_planejadas(self):
        m = _modelos_das_fotos()
        for minutos in (40, 60):
            c = _corrida_das_fotos(duracao_s=minutos * 60.0, paradas_max=None)
            candidatas = est.enumerar_por_tempo(c, m)
            self.assertTrue(candidatas)
            for e in candidatas:
                det = {}
                est._simular_tempo(e, c, m, detalhe=det)
                # toda parada planejada acontece antes do fim do tempo, e o
                # último stint é o que levou a prova até o fim
                self.assertTrue(det["acabou"])
                self.assertEqual(det["stints_feitos"], e["stints"])
                self.assertEqual(det["voltas"], sum(n for _c, n in e["stints"]))
                self.assertTrue(all(n >= 1 for _c, n in e["stints"]))

    def test_mesmas_voltas_vence_quem_termina_antes(self):
        # macio 86 s (até 14 voltas) com uma parada de 30 s contra médio 88 s
        # sem parar, em 40 min: os dois fazem 28 voltas; o macio termina em
        # 28 x 86 + 30 = 2438 s, o médio em 28 x 88 = 2464 s
        m = _modelos_constantes(**{MACIO: 86.0, MEDIO: 88.0})
        res = est.avaliar(self._tempo(duracao_s=2400, paradas_max=1,
                                      perda_pit_s=30.0, variacao_pit_s=0.0,
                                      vida_pneu={MACIO: 14}), m, n_mc=500)
        melhor = res["melhor"]
        self.assertEqual(melhor["stints"], [(MACIO, 14), (MACIO, 14)])
        self.assertEqual(melhor["mc"]["voltas_moda"], 28)
        self.assertAlmostEqual(melhor["mc"]["termino_media_s"], 2438.0, delta=1.5)
        medio = _achar(res, [(MEDIO, 28)])
        self.assertIsNotNone(medio)
        self.assertEqual(medio["mc"]["voltas_moda"], 28)
        self.assertAlmostEqual(medio["delta_s"], 26.0, delta=1.5)
        self.assertLess(medio["prob_melhor"], 1.0)

    def test_uma_volta_a_mais_vence(self):
        # 40 min e 40 s: o macio cruza a 28ª em 2438 s, antes do fim do tempo,
        # e faz a 29ª; o médio cruza a 28ª em 2464 s, depois, e para ali. A
        # volta a mais vale a distância entre os dois na linha da 28ª: 26 s.
        m = _modelos_constantes(**{MACIO: 86.0, MEDIO: 88.0})
        c = self._tempo(duracao_s=2440, paradas_max=1, perda_pit_s=30.0,
                        variacao_pit_s=0.0, vida_pneu={MACIO: 20})
        res = est.avaliar(c, m, n_mc=500)
        self.assertTrue(all(cp == MACIO for cp, _n in res["melhor"]["stints"]))
        self.assertEqual(res["melhor"]["mc"]["voltas_moda"], 29)
        ref = est._volta_referencia(c, m)
        det_macio, det_medio = {}, {}
        est._simular_tempo({"stints": [(MACIO, 14), (MACIO, 15)]}, c, m,
                           detalhe=det_macio)
        est._simular_tempo({"stints": [(MEDIO, 28)]}, c, m, detalhe=det_medio)
        self.assertEqual((det_macio["voltas"], det_medio["voltas"]), (29, 28))
        diferenca = (est._pontos(det_medio["termino_s"], 28, ref)
                     - est._pontos(det_macio["termino_s"], 29, ref))
        self.assertAlmostEqual(diferenca, 26.0, delta=2.0)

    def test_parada_logo_antes_do_fim_custa_a_parada(self):
        # Regressão: com a distância no instante em que o tempo zera como
        # critério, uma parada na última volta (que acontece quase toda depois
        # do zero) quase não contava: "13 → 14 → 1" ficava 2 s atrás de
        # "14 → 14" terminando 26 s depois, com as mesmas 28 voltas.
        m = _modelos_das_fotos()
        c = _corrida_das_fotos(duracao_s=2400.0, variacao_pit_s=0.0)
        ref = est._volta_referencia(c, m)
        pontos = {}
        for nome, stints in (("uma", [(MACIO, 14), (MACIO, 14)]),
                             ("duas", [(MACIO, 13), (MACIO, 14), (MACIO, 1)])):
            det = {}
            est._simular_tempo({"stints": stints}, c, m, detalhe=det)
            self.assertEqual(det["voltas"], 28, nome)
            pontos[nome] = est._pontos(det["termino_s"], det["voltas"], ref)
        self.assertGreater(pontos["duas"] - pontos["uma"], 25.0)
        res = est.avaliar(c, m, n_mc=300)
        self.assertEqual(res["melhor"]["paradas"], 1)

    def test_vida_do_pneu_obriga_paradas(self):
        m = _modelos_constantes(**{MACIO: 86.0})
        res = est.avaliar(self._tempo(duracao_s=1800, paradas_max=3,
                                      perda_pit_s=25.0, vida_pneu={MACIO: 8}),
                          m, n_mc=200)
        self.assertEqual(res["melhor"]["paradas"], 2)
        for e in res["finalistas"]:
            self.assertTrue(all(n <= 8 for _c, n in e["stints"]), e["stints"])

    def test_extras_entram_onde_acontecem(self):
        m = _modelos_constantes(**{MACIO: 90.0})
        volta = est.prever(m[MACIO], 0.0)
        plano = {"stints": [(MACIO, 21)], "paradas": 0}
        por_volta = self._tempo(duracao_s=1845, extras=[
            est.tempo_extra("pelotão", 1.0, "volta")])
        det = {}
        d = est._simular_tempo(plano, por_volta, m, detalhe=det)
        self.assertEqual(det["voltas"], 21)
        self.assertAlmostEqual(det["extras_s"], 21.0)          # as voltas corridas
        self.assertAlmostEqual(d, 20 + (1845 - 20 * (volta + 1)) / (volta + 1))
        uma_vez = self._tempo(duracao_s=1845, extras=[
            est.tempo_extra("largada", 10.0, "prova")])
        det = {}
        d = est._simular_tempo(plano, uma_vez, m, detalhe=det)
        self.assertAlmostEqual(det["extras_s"], 10.0)
        self.assertAlmostEqual(d, 20 + (1845 - 20 * volta - 10) / volta)
        por_parada = self._tempo(duracao_s=1845, perda_pit_s=20.0, extras=[
            est.tempo_extra("saída do box", 5.0, "parada")])
        det = {}
        est._simular_tempo({"stints": [(MACIO, 10), (MACIO, 11)], "paradas": 1},
                           por_parada, m, detalhe=det)
        self.assertAlmostEqual(det["extras_s"], 5.0)
        self.assertEqual(det["paradas_s"], [20.0])

    def test_paradas_obrigatorias_acontecem(self):
        m = _modelos_constantes(**{MACIO: 90.0})
        res = est.avaliar(self._tempo(duracao_s=1845, paradas_min=1,
                                      paradas_max=1, perda_pit_s=20.0), m,
                          n_mc=200)
        for e in res["finalistas"]:
            self.assertEqual(e["paradas"], 1)
            self.assertEqual(len(e["determinista"]["paradas_s"]), 1)

    def test_pneu_obrigatorio(self):
        m = _modelos_constantes(**{MACIO: 86.0, MEDIO: 88.0})
        res = est.avaliar(self._tempo(duracao_s=1800, paradas_max=1,
                                      compostos_obrigatorios=[MEDIO]), m,
                          n_mc=200)
        for e in res["finalistas"]:
            self.assertIn(MEDIO, [c for c, _n in e["stints"]])

    def test_nada_cabe_explica(self):
        m = _modelos_constantes(**{MACIO: 90.0})
        res = est.avaliar(self._tempo(duracao_s=100, paradas_min=3,
                                      paradas_max=3), m)
        self.assertIn("erro", res)
        self.assertIn("duração", res["erro"])

    def test_monte_carlo_por_tempo(self):
        m = _modelos_das_fotos()
        res = est.avaliar(_corrida_das_fotos(duracao_s=2400.0), m, n_mc=800)
        mc = res["melhor"]["mc"]
        self.assertAlmostEqual(sum(mc["voltas_freq"].values()), 100.0)
        self.assertAlmostEqual(mc["media_d"],
                               res["melhor"]["determinista"]["distancia"],
                               delta=0.05)
        self.assertLessEqual(mc["termino_p05_s"], mc["termino_media_s"])
        self.assertLessEqual(mc["termino_media_s"], mc["termino_p95_s"])
        # o término mostrado é o das provas com o número de voltas mais
        # provável — perto do determinista, que fez essas mesmas voltas
        self.assertEqual(mc["voltas_moda"], res["melhor"]["determinista"]["voltas"])
        self.assertAlmostEqual(mc["termino_moda_s"],
                               res["melhor"]["determinista"]["termino_s"], delta=3.0)
        self.assertLessEqual(mc["termino_moda_p05_s"], mc["termino_moda_s"])
        self.assertLessEqual(mc["termino_moda_s"], mc["termino_moda_p95_s"])
        self.assertAlmostEqual(mc["media_pontos"],
                               res["melhor"]["determinista"]["pontos"], delta=4.0)
        for e in res["finalistas"]:
            self.assertGreaterEqual(e["delta_s"], -1e-9)
            self.assertTrue(0.0 <= e["prob_melhor"] <= 100.0)
        a = est.avaliar(_corrida_das_fotos(duracao_s=2400.0), m, n_mc=300,
                        semente=5)
        b = est.avaliar(_corrida_das_fotos(duracao_s=2400.0), m, n_mc=300,
                        semente=5)
        self.assertEqual(a["melhor"]["mc"]["media_pontos"],
                         b["melhor"]["mc"]["media_pontos"])

    def test_resumo_e_duracao(self):
        self.assertTrue(self._tempo(duracao_s=3600).resumo().startswith("1 h de prova"))
        self.assertEqual(est.duracao_str(2730), "45,5 min")
        self.assertEqual(est.duracao_str(5400), "1 h 30 min")
        self.assertEqual(est.duracao_str(1800), "30 min")
        c = est.Corrida(27)
        self.assertFalse(c.por_tempo)
        self.assertTrue(c.resumo().startswith("27 voltas"))
        self.assertNotIn("por_tempo", est.avaliar(_corrida_das_fotos(),
                                                  _modelos_das_fotos(), n_mc=100))


class PneuDigitado(unittest.TestCase):
    """0.14.0: pneu sem treino, com o tempo de volta digitado pelo piloto."""

    def test_e_constante_e_sem_incerteza_de_ajuste(self):
        m = est.modelo_manual(MEDIO, 88.5, consumo_l_volta=2.4, sigma=0.2)
        for k in (0, 5, 30):
            self.assertAlmostEqual(est.prever(m, k, 50.0), 88.5)
            self.assertEqual(est.erro_previsao(m, k), 0.0)
        self.assertEqual(est.sortear_coeficientes(m, random.Random(1)), [88.5])
        self.assertEqual(est.degradacao_por_volta(m, 3), 0.0)

    def test_no_lugar_do_treino_da_a_mesma_conta(self):
        # o médio das fotos é constante: digitar a média dele tem de dar o
        # mesmo tempo que o treino (2390,268 s em 27 voltas)
        treino = _modelos_das_fotos()
        m = {MACIO: treino[MACIO],
             MEDIO: est.modelo_manual(MEDIO, treino[MEDIO]["media_s"], 2.4)}
        b = est.tempo_determinista({"stints": [(MEDIO, 27)]}, _corrida_das_fotos(), m)
        self.assertAlmostEqual(b["tempo_s"], 2390.268, places=2)
        res = est.avaliar(_corrida_das_fotos(), m, n_mc=300, semente=7)
        self.assertEqual(sorted(n for _c, n in res["melhor"]["stints"]), [13, 14])
        self.assertTrue(all(c == MACIO for c, _n in res["melhor"]["stints"]))
        self.assertIsNotNone(_achar(res, [(MEDIO, 27)]))

    def test_so_pneus_digitados(self):
        m = {MACIO: est.modelo_manual(MACIO, 86.0, 3.0),
             MEDIO: est.modelo_manual(MEDIO, 87.0, 3.0)}
        c = est.Corrida(30, perda_pit_s=25.0, variacao_pit_s=0.0,
                        queda_pneu={MACIO: (5, 0.4)})
        res = est.avaliar(c, m, n_mc=200, semente=3)
        self.assertNotIn("erro", res)
        self.assertTrue(any("tempo digitado" in n for n in res["notas"]))
        self.assertTrue(any("Sem oscilação medida" in n for n in res["notas"]))
        # nenhum aviso de "o treino foi até a volta 1"
        self.assertFalse(any("o treino foi até" in a for a in res["avisos"]))
        self.assertFalse(any("volta(s) de treino" in a for a in res["avisos"]))

    def test_queda_vida_e_desgaste_valem_para_o_digitado(self):
        m = {MACIO: est.modelo_manual(MACIO, 86.0, 2.0)}
        c = est.Corrida(20, queda_pneu={MACIO: (10, 0.3)}, vida_pneu={MACIO: 12})
        a = est.tempo_determinista({"stints": [(MACIO, 12)]}, c, m)["voltas_s"]
        # voltas 10, 11 e 12 do jogo: +0,3 +0,6 +0,9
        self.assertAlmostEqual(a, 12 * 86.0 + 1.8, places=6)
        c2 = est.Corrida(20, queda_pneu={MACIO: (10, 0.3)}, vida_pneu={MACIO: 12},
                         mult_desgaste=2.0)
        self.assertEqual(est._tetos_por_composto(c2, m, [MACIO], 20)[MACIO], 6)
        b = est.tempo_determinista({"stints": [(MACIO, 6)]}, c2, m)["voltas_s"]
        # com desgaste ×2 a prova anda de 2 em 2 voltas do pneu: a 6ª volta é
        # a 11ª do pneu (+0,6); a 10ª (+0,3) cai entre duas voltas da prova
        self.assertAlmostEqual(b, 6 * 86.0 + 0.6, places=6)

    def test_obrigatorio_digitado_conta(self):
        m = {MACIO: est.modelo_manual(MACIO, 86.0, 2.0),
             MEDIO: est.modelo_manual(MEDIO, 87.0, 2.0)}
        res = est.avaliar(est.Corrida(20, compostos_obrigatorios=[MEDIO]), m,
                          n_mc=100)
        self.assertIn(MEDIO, [c for c, _n in res["melhor"]["stints"]])


def _modelos_com_combustivel(consumos, r):
    """Dois stints por pneu, com tanque cheio e baixo: o ajuste separa o
    pneu do combustível (o tanque passa a pesar no tempo)."""
    sess = []
    for nome, (base, consumo) in consumos.items():
        sess.append(_sessao(nome, [base + 0.05 * k + r.gauss(0, 0.03)
                                   for k in range(8)], tanque=100.0, consumo=consumo))
        sess.append(_sessao(nome, [base - 1.2 + 0.05 * k + r.gauss(0, 0.03)
                                   for k in range(8)], tanque=30.0, consumo=consumo))
    return est.modelos_das_sessoes(sess)


def _forca_bruta_inicial(corrida, modelos, teto):
    """Como `_forca_bruta`, com o 1º stint limitado pelo combustível inicial:
    todas as sequências (a ordem agora importa) e todas as divisões."""
    import itertools
    compostos = list(modelos)
    tetos = est._tetos_por_composto(corrida, modelos, compostos, corrida.voltas)
    primeiro = est._tetos_primeiro(corrida, modelos, tetos)
    melhor = float("inf")
    for p in range(corrida.paradas_min, teto + 1):
        for combo in itertools.product(compostos, repeat=p + 1):
            if corrida.compostos_obrigatorios and not all(
                    c in combo for c in corrida.compostos_obrigatorios):
                continue
            limites = [primeiro[combo[0]]] + [tetos[c] for c in combo[1:]]
            if limites[0] < 1:
                continue
            for div in est._divisoes(corrida.voltas, p + 1, 1, limites):
                t = est.tempo_determinista({"stints": list(zip(combo, div))},
                                           corrida, modelos)["tempo_s"]
                melhor = min(melhor, t)
    return melhor


class CombustivelInicial(unittest.TestCase):
    """0.14.0: o carro larga com o combustível que o evento fixa."""

    def test_sem_ele_nada_muda(self):
        c = _corrida_das_fotos()
        self.assertIsNone(c.combustivel_inicial_l)
        self.assertNotIn("larga com", c.resumo())
        self.assertIsNone(est.Corrida(10, combustivel_inicial_l=0).combustivel_inicial_l)

    def test_maior_que_o_tanque_fica_no_tanque(self):
        c = est.Corrida(10, tanque_l=50.0, combustivel_inicial_l=80.0)
        self.assertEqual(c.combustivel_inicial_l, 50.0)
        self.assertIn("larga com 50 L", c.resumo())

    def test_limita_o_primeiro_stint(self):
        # macio a 3,2 L/volta: 20 L dão 6 voltas; sem isso, 14 + 13
        m = _modelos_das_fotos()
        res = est.avaliar(_corrida_das_fotos(combustivel_inicial_l=20.0,
                                             paradas_max=None), m,
                          n_mc=300, semente=7)
        for e in res["finalistas"]:
            c0, n0 = e["stints"][0]
            self.assertLessEqual(n0, {MACIO: 6, MEDIO: 8}[c0], e["stints"])
        self.assertEqual(res["melhor"]["stints"][0], (MACIO, 6))
        self.assertTrue(any(n.startswith("Larga com 20 L: dá 6 volta(s) de "
                                         "Racing Soft") for n in res["notas"]))

    def test_a_ordem_passa_a_importar(self):
        # 40 L: o macio só abre 12 voltas, e a vida dele é 14 — abrir com o
        # médio (16 voltas) ganha de três stints de macio
        m = _modelos_das_fotos()
        res = est.avaliar(_corrida_das_fotos(combustivel_inicial_l=40.0,
                                             paradas_max=None), m,
                          n_mc=300, semente=7)
        self.assertEqual(res["melhor"]["stints"][0][0], MEDIO)
        self.assertEqual(len(res["melhor"]["stints"]), 2)

    def test_que_nao_da_uma_volta_explica(self):
        m = _modelos_das_fotos()
        res = est.avaliar(_corrida_das_fotos(combustivel_inicial_l=2.0), m, n_mc=50)
        self.assertIn("combustível inicial", res["erro"])

    def test_sobra_desconta_do_abastecimento(self):
        m = {MACIO: est.modelo_manual(MACIO, 86.0, 2.0)}
        kw = dict(perda_pit_s=20.0, reabastece_l_por_s=2.0, variacao_pit_s=0.0)
        plano = {"stints": [(MACIO, 5), (MACIO, 5)]}
        # sem combustível inicial: abastece os 12 L do 2º stint (6 s)
        a = est.tempo_determinista(plano, est.Corrida(10, **kw), m)
        self.assertAlmostEqual(a["paradas_s"][0], 26.0)
        # larga com 20 L: sobram 10, abastece 2 (1 s)
        b = est.tempo_determinista(plano, est.Corrida(
            10, combustivel_inicial_l=20.0, **kw), m)
        self.assertAlmostEqual(b["paradas_s"][0], 21.0)
        # larga com 40 L: sobram 30, não abastece nada
        c = est.tempo_determinista(plano, est.Corrida(
            10, combustivel_inicial_l=40.0, **kw), m)
        self.assertAlmostEqual(c["paradas_s"][0], 20.0)

    def test_tanque_cheio_pesa_quando_o_ajuste_separa(self):
        m = _modelos_com_combustivel({MACIO: (86.0, 3.0)}, random.Random(2))
        self.assertTrue(m[MACIO]["combustivel_separavel"])
        self.assertGreater(est.ganho_por_litro(m[MACIO]), 0.0)
        plano = {"stints": [(MACIO, 5)]}
        leve = est.tempo_determinista(plano, est.Corrida(5), m)["tempo_s"]
        pesado = est.tempo_determinista(plano, est.Corrida(
            5, combustivel_inicial_l=100.0), m)["tempo_s"]
        # larga com 100 L em vez dos 18 que precisa
        esperado = 5 * (100.0 - 18.0) * est.ganho_por_litro(m[MACIO])
        self.assertAlmostEqual(pesado - leve, esperado, places=6)

    def test_igual_a_forca_bruta(self):
        # a ordem importa e o 2º stint depende do 1º (o que sobrou): a busca
        # tem de achar o mesmo ótimo que testar todas as sequências.
        # Medido fora do teste com 30 casos: diferença zero em todos.
        r = random.Random(5)
        for caso in range(10):
            pneus = {MACIO: (86 + r.random(), r.choice([2.0, 3.0, 4.5])),
                     MEDIO: (87.5 + r.random(), r.choice([2.0, 3.0]))}
            if caso % 4 == 0:
                pneus[DURO] = (89 + r.random(), 2.5)
            m = _modelos_com_combustivel(pneus, r)
            voltas = r.randint(5, 6 if DURO in pneus else 9)
            kw = dict(perda_pit_s=r.choice([5.0, 15.0, 30.0]),
                      tanque_l=r.choice([40.0, 100.0]),
                      reabastece_l_por_s=r.choice([0.0, 2.0]),
                      queda_pneu={MACIO: (r.randint(1, 4), r.choice([0.3, 0.8])),
                                  MEDIO: (r.randint(2, 6), 0.2)},
                      paradas_min=r.choice([0, 0, 1]),
                      combustivel_inicial_l=r.choice([6.0, 10.0, 15.0, 25.0, 40.0]))
            c = est.Corrida(voltas, **kw)
            cands = est.enumerar(c, m)
            if not cands:
                continue
            achado = min(est.tempo_determinista(e, c, m)["tempo_s"] for e in cands)
            teto = min(max(e["paradas"] for e in cands) + 1, voltas - 1)
            self.assertAlmostEqual(achado, _forca_bruta_inicial(c, m, teto),
                                   places=6, msg=kw)

    def test_prova_por_tempo(self):
        m = _modelos_das_fotos()
        res = est.avaliar(_corrida_das_fotos(duracao_s=2400.0,
                                             combustivel_inicial_l=20.0,
                                             paradas_max=None), m,
                          n_mc=200, semente=5)
        self.assertNotIn("erro", res)
        for e in res["finalistas"]:
            c0, n0 = e["stints"][0]
            self.assertLessEqual(n0, {MACIO: 6, MEDIO: 8}[c0])
            self.assertEqual(e["determinista"]["voltas"],
                             sum(n for _c, n in e["stints"]))

    def test_digitado_sem_consumo_avisa(self):
        m = {MACIO: est.modelo_manual(MACIO, 86.0)}
        res = est.avaliar(est.Corrida(10, combustivel_inicial_l=20.0), m, n_mc=50)
        self.assertTrue(any("sem consumo conhecido" in a for a in res["avisos"]))


class ConsumoNaProva(unittest.TestCase):
    """0.15.0: treino num modo sem consumo (o tanque fica em 100 L, como em
    Suzuka, Spa e Yas Marina em 03-04/11) e o consumo informado da prova."""

    @staticmethod
    def _sem_consumo():
        r = random.Random(4)
        sessoes = [_sessao(MACIO, [86.0 + r.gauss(0, 0.05) for _ in range(8)],
                           consumo=0.0) for _ in range(2)]
        return est.modelos_das_sessoes(sessoes, forma="constante")

    def test_treino_sem_consumo_avisa(self):
        m = self._sem_consumo()
        self.assertEqual(m[MACIO]["consumo_l_volta"], 0.0)
        self.assertTrue(m[MACIO]["combustivel_constante"])
        res = est.avaliar(est.Corrida(30, perda_pit_s=30.0), m, n_mc=100)
        self.assertTrue(any("o combustível não baixou no treino" in a
                            for a in res["avisos"]), res["avisos"])
        # e não a mensagem enganosa de antes
        self.assertFalse(any("correlação 0.000" in a for a in res["avisos"]))
        self.assertEqual(res["melhor"]["paradas"], 0)     # tanque infinito

    def test_consumo_da_prova_vale_no_lugar_do_medido(self):
        m = self._sem_consumo()
        c = est.Corrida(30, perda_pit_s=30.0, consumo_prova_l=6.0, mult_consumo=3.0)
        self.assertEqual(est._tetos_por_composto(c, m, [MACIO], 30)[MACIO], 16)
        res = est.avaliar(c, m, n_mc=100)
        self.assertGreaterEqual(res["melhor"]["paradas"], 1)
        self.assertTrue(all(n <= 16 for _c, n in res["melhor"]["stints"]))
        self.assertFalse(any("não baixou" in a for a in res["avisos"]))
        self.assertTrue(any("vale o consumo informado da prova" in n_
                            for n_ in res["notas"]))
        self.assertIn("consumo 6 L/volta", c.resumo())

    def test_consumo_da_prova_tambem_vale_para_o_treino_com_consumo(self):
        m = _modelos_das_fotos()                       # macio 3,2 L, médio 2,4 L
        c = _corrida_das_fotos(consumo_prova_l=10.0)
        tetos = est._tetos_por_composto(c, m, list(m), 27)
        self.assertEqual(tetos[MEDIO], 10)             # 100 L / 10 L
        sem = est.tempo_determinista({"stints": [(MACIO, 13), (MACIO, 14)]},
                                     _corrida_das_fotos(), m)["tempo_s"]
        com = est.tempo_determinista({"stints": [(MACIO, 13), (MACIO, 14)]}, c, m)["tempo_s"]
        self.assertAlmostEqual(sem, com, places=6)    # pneu e tanque juntos: só limita


class AvisoECancelamento(unittest.TestCase):
    """0.15.0: a conta diz em que etapa está e pode ser cancelada."""

    def test_aviso_conta_as_etapas_e_nao_muda_a_conta(self):
        etapas = []
        m = _modelos_das_fotos()
        a = est.avaliar(_corrida_das_fotos(), m, n_mc=300, semente=9,
                        aviso=lambda t: etapas.append(t) or True)
        b = est.avaliar(_corrida_das_fotos(), m, n_mc=300, semente=9)
        self.assertEqual(a["melhor"]["mc"]["media_s"], b["melhor"]["mc"]["media_s"])
        self.assertIn("testando 0 parada(s)", etapas)
        self.assertTrue(any(t.startswith("Monte Carlo: finalista 1 de") for t in etapas))

    def test_aviso_falso_cancela(self):
        chamadas = []

        def aviso(texto):
            chamadas.append(texto)
            return len(chamadas) < 2
        with self.assertRaises(est.Cancelado):
            est.avaliar(_corrida_das_fotos(), _modelos_das_fotos(), n_mc=300,
                        aviso=aviso)
        self.assertEqual(len(chamadas), 2)

    def test_prova_por_tempo_tambem_avisa(self):
        etapas = []
        est.avaliar(_corrida_das_fotos(duracao_s=1800.0), _modelos_das_fotos(),
                    n_mc=100, aviso=lambda t: etapas.append(t) or True)
        self.assertTrue(any(t.startswith("testando provas de") for t in etapas))


if __name__ == "__main__":
    unittest.main()

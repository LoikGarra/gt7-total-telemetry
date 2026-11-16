"""O motor da estratégia otimizado (0.16.0) dá exatamente o que dava antes.

Três mudanças de velocidade, nenhuma de conta:

- a busca guarda as camadas de cada prefixo de stints e o último stint só
  fecha a conta (`_divisoes_com_prefixos`);
- a prova por tempo reaproveita tabelas e camadas entre os números de voltas;
- o Monte Carlo monta uma vez o que não muda entre sorteios (`_Plano`) e o
  fator de Cholesky de cada pneu.

Aqui cada uma é conferida contra o jeito antigo, mantido no teste. E uma
correção: a ordem em que os coeficientes de cada pneu são sorteados era a de
um `set`, que muda a cada vez que o programa abre — a mesma conta com a mesma
semente dava números diferentes (3994,121 e 3994,136 s).
"""

import itertools
import os
import random
import subprocess
import sys
import tempfile
import time
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, AQUI)
sys.path.insert(0, RAIZ)

from gt7 import estrategia as est  # noqa: E402
from test_estrategia import DURO, MACIO, MEDIO, _sessao  # noqa: E402


def _modelos_variados(semente=5):
    """Três pneus com desgaste, dois stints de tanques diferentes cada (o
    ajuste separa pneu e combustível) e treinos curtos (há extrapolação)."""
    r = random.Random(semente)
    ss = []
    for nome, base, deg, cons in ((MACIO, 86.0, 0.12, 3.2), (MEDIO, 87.0, 0.06, 2.9),
                                  (DURO, 88.0, 0.03, 2.6)):
        for n, bordo in ((9, 100.0), (7, 45.0)):
            ss.append(_sessao(nome, [base + deg * k + 0.03 * bordo / 10
                                     + r.gauss(0, 0.15) for k in range(n)],
                              tanque=bordo, consumo=cons))
    return est.modelos_das_sessoes(ss)


def _simular_antigo(estrategia, corrida, modelos, betas=None, r=None, tempo=False):
    """A volta como era calculada até a 0.15.0: `_prever_com` volta a volta."""
    stints = estrategia["stints"]
    total, pits, sobra = 0.0, [], None      # voltas e paradas somadas à parte,
    relogio, voltas = 0.0, 0                # como em `_simular`
    for i, (composto, planejadas) in enumerate(stints):
        ultimo = i == len(stints) - 1
        m = modelos[composto]
        beta = (betas or {}).get(composto) or m["beta"]
        consumo = est._consumo(m, corrida)
        litros = (estrategia.get("combustivel_ultimo", planejadas)
                  if tempo and ultimo else planejadas)
        bordo = est._bordo_na_largada(m, corrida, litros, i, sobra)
        piso = m.get("melhor_s", 0.0) * 0.99
        sigma = m.get("sigma", 0.0)
        limite = planejadas + (1000 if tempo and ultimo else 0)
        for k in range(limite):
            idade = k * corrida.mult_desgaste
            t = est._prever_com(m, beta, idade, bordo) + corrida.queda(composto, idade)
            if r is not None and sigma > 0:
                t += r.gauss(0.0, sigma)
            t = max(t, piso) if piso > 0 else t
            total += t
            relogio += t
            voltas += 1
            bordo = max(0.0, bordo - consumo)
            if tempo and relogio >= corrida.duracao_s:
                return total, voltas
        sobra = bordo if i == 0 and corrida.combustivel_inicial_l is not None else None
        if not ultimo:
            prox, prox_n = stints[i + 1]
            prox_l = (estrategia.get("combustivel_ultimo", prox_n)
                      if tempo and i + 1 == len(stints) - 1 else prox_n)
            p = est._tempo_pit(corrida, est._litros_da_parada(modelos[prox], corrida,
                                                              prox_l, sobra))
            if r is not None and corrida.variacao_pit_s > 0:
                p = max(0.0, p + r.gauss(0.0, corrida.variacao_pit_s))
            pits.append(p)
            relogio += p
    return total + sum(pits) + corrida.extras_total(len(stints) - 1), voltas


class DivisoesComPrefixos(unittest.TestCase):

    def test_igual_a_programacao_dinamica_de_antes(self):
        r = random.Random(11)
        for caso in range(40):
            opcoes = ["a", "b", "c", "d"][:r.randint(1, 4)]
            custos = {(c, n, u): r.uniform(80, 95) * n + (r.random() if u else 0)
                      for c in opcoes for n in range(1, 41) for u in range(0, 41)}

            def custo(i, c, n, u):
                # o 2º stint depende do que o 1º fez, como com combustível
                # inicial fixado
                return custos[(c, n, u if i == 1 else 0)] + 7.0 * i

            total = r.randint(4, 30)
            total_max = total + r.randint(0, 8)
            # teto por pneu, como na busca: o mesmo prefixo tem os mesmos
            # tetos, e as camadas guardadas valem para todo conjunto que o
            # continua (o teto cortado em `total` vira `total_max`)
            teto = {c: r.randint(1, total) for c in opcoes}
            memo = {}
            for s in range(1, 5):
                for ordem in itertools.combinations_with_replacement(opcoes, s):
                    tetos = [teto[c] for c in ordem]
                    tetos_memo = [t if t < total else total_max for t in tetos]
                    k = 3
                    antes = est._melhores_divisoes(list(ordem), total, tetos, custo, k)
                    agora = est._divisoes_com_prefixos(list(ordem), total, tetos_memo,
                                                       custo, k, memo, total_max)
                    self.assertEqual(antes, agora, (caso, ordem, tetos, total))


class BuscaIgualAntes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.m = _modelos_variados()

    def _antigo(self, corrida):
        """`enumerar` com a busca de antes, sem camadas guardadas."""
        original = est._divisoes_com_prefixos

        def sem_memo(ordem, total, tetos, custo, k, memo, total_max):
            return est._melhores_divisoes(ordem, total, [min(t, total) for t in tetos],
                                          custo, k)
        est._divisoes_com_prefixos = sem_memo
        try:
            return est.enumerar(corrida, self.m)
        finally:
            est._divisoes_com_prefixos = original

    def test_prova_por_voltas(self):
        for kw in (dict(), dict(vida_pneu={MACIO: 15, MEDIO: 25}),
                   dict(combustivel_inicial_l=40.0, vida_pneu={MACIO: 15}),
                   dict(compostos_obrigatorios=[MEDIO, DURO], paradas_min=1),
                   dict(queda_pneu={MACIO: (3, 0.6)}, mult_desgaste=2.0)):
            c = est.Corrida(45, perda_pit_s=25.0, **kw)
            self.assertEqual(est.enumerar(c, self.m), self._antigo(c), kw)

    def test_prova_por_tempo_reaproveita_sem_mudar(self):
        c = est.Corrida(0, duracao_s=50 * 60.0, perda_pit_s=28.0,
                        vida_pneu={MACIO: 15}, combustivel_inicial_l=55.0)
        agora = est.enumerar_por_tempo(c, self.m)
        original = est._divisoes_com_prefixos

        def sem_memo(ordem, total, tetos, custo, k, memo, total_max):
            return est._melhores_divisoes(ordem, total, [min(t, total) for t in tetos],
                                          custo, k)
        est._divisoes_com_prefixos = sem_memo
        try:
            antes = est.enumerar_por_tempo(c, self.m)
        finally:
            est._divisoes_com_prefixos = original
        self.assertEqual(agora, antes)

    def test_prova_por_tempo_ficou_rapida(self):
        c = est.Corrida(0, duracao_s=90 * 60.0, perda_pit_s=28.0,
                        vida_pneu={MACIO: 15, MEDIO: 30})
        t = time.perf_counter()
        est.enumerar_por_tempo(c, self.m)
        # 2,6 s antes da 0.16.0, 0,4 s depois (medido em 16/11/2026)
        self.assertLess(time.perf_counter() - t, 2.0)


class SimulacaoIgualAntes(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        cls.m = _modelos_variados()

    def _estrategias(self, r, n):
        pneus = sorted(self.m)
        for _ in range(n):
            stints = [(r.choice(pneus), r.randint(3, 22)) for _ in range(r.randint(1, 4))]
            yield {"stints": stints, "paradas": len(stints) - 1,
                   "combustivel_ultimo": stints[-1][1] + r.randint(0, 2)}

    def _corridas(self):
        yield est.Corrida(30, perda_pit_s=25.0, variacao_pit_s=0.7)
        yield est.Corrida(30, perda_pit_s=25.0, combustivel_inicial_l=30.0,
                          queda_pneu={MACIO: (5, 0.4)}, mult_desgaste=1.5)
        yield est.Corrida(30, perda_pit_s=25.0, mult_consumo=2.0,
                          reabastece_l_por_s=3.0)

    def test_sem_sorteio(self):
        r = random.Random(3)
        for corrida in self._corridas():
            for e in self._estrategias(r, 25):
                novo = est._simular(e, corrida, self.m)
                antigo, _v = _simular_antigo(e, corrida, self.m)
                self.assertEqual(novo, antigo, e)

    def test_com_sorteio_mesma_sequencia(self):
        r = random.Random(4)
        for corrida in self._corridas():
            for e in self._estrategias(r, 10):
                betas = {c: est.sortear_coeficientes(self.m[c], random.Random(9))
                         for c in est._na_ordem(e)}
                a = est._simular(e, corrida, self.m, betas, random.Random(21))
                b, _v = _simular_antigo(e, corrida, self.m, betas, random.Random(21))
                self.assertEqual(a, b, e)

    def test_prova_por_tempo(self):
        r = random.Random(5)
        for corrida in self._corridas():
            corrida.duracao_s = 33 * 60.0
            for e in self._estrategias(r, 15):
                det = {}
                est._simular_tempo(e, corrida, self.m, r=random.Random(8), detalhe=det)
                _t, voltas = _simular_antigo(e, corrida, self.m, r=random.Random(8),
                                             tempo=True)
                self.assertEqual(det["voltas"], voltas, e)


class SorteioNaoDependeDaAbertura(unittest.TestCase):
    """A mesma conta com a mesma semente dá o mesmo número em qualquer
    abertura do programa (o hash de texto do Python muda a cada processo)."""

    def test_mesmo_numero_com_hash_diferente(self):
        codigo = (
            "import sys, tempfile\n"
            "sys.path.insert(0, %r); sys.path.insert(0, %r)\n"
            "from gt7 import log\n"
            "log.DIR_LOGS = tempfile.mkdtemp()\n"
            "from gt7 import estrategia as est\n"
            "import test_motor_estrategia as t\n"
            "m = t._modelos_variados()\n"
            "e = {'stints': [(t.MACIO, 12), (t.MEDIO, 14), (t.DURO, 10)]}\n"
            "c = est.Corrida(36, perda_pit_s=25.0)\n"
            "print(repr(est.monte_carlo(e, c, m, n=300)['media_s']))\n"
            % (RAIZ, AQUI))
        saidas = set()
        for semente in ("1", "2", "3"):
            amb = dict(os.environ, PYTHONHASHSEED=semente)
            p = subprocess.run([sys.executable, "-c", codigo], env=amb,
                               capture_output=True, text=True, timeout=120)
            self.assertEqual(p.returncode, 0, p.stderr)
            saidas.add(p.stdout.strip())
        self.assertEqual(len(saidas), 1, saidas)


if __name__ == "__main__":
    unittest.main()

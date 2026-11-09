"""O compasso de envio do simulador (0.15.0): rajadas quando o laço atrasa,
para --hz acima de ~64 funcionar no Windows (relógio de ~15,6 ms)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gt7_simulator as simu  # noqa: E402

P600 = 1.0 / 600
P60 = 1.0 / 60


class Compasso(unittest.TestCase):

    def test_antes_da_hora_nao_manda(self):
        self.assertEqual(simu._agenda(10.0, 10.005, P600), (0, 10.005))

    def test_na_hora_manda_um(self):
        n, prox = simu._agenda(10.0, 10.0, P60)
        self.assertEqual(n, 1)
        self.assertAlmostEqual(prox, 10.0 + P60)

    def test_um_tique_do_windows_a_600_hz_vira_rajada_de_10(self):
        # o laço acorda ~15,6 ms depois do previsto: manda os 10 atrasados
        n, prox = simu._agenda(10.0156, 10.0, P600)
        self.assertEqual(n, 10)
        self.assertAlmostEqual(prox, 10.0 + 10 * P600)
        self.assertGreater(prox, 10.0156)        # e volta ao compasso

    def test_rajada_tem_teto(self):
        n, prox = simu._agenda(10.5, 10.0, P600)
        self.assertEqual(n, simu.RAJADA_MAX)
        self.assertAlmostEqual(prox, 10.0 + simu.RAJADA_MAX * P600)

    def test_muito_atrasado_recomeca_sem_despejar(self):
        # cliente que sumiu e voltou, ou a espera pelo primeiro heartbeat
        n, prox = simu._agenda(25.0, 10.0, P60)
        self.assertEqual(n, 1)
        self.assertAlmostEqual(prox, 25.0 + P60)

    def test_taxa_media_bate_com_o_pedido(self):
        # laço que só acorda de 15,6 em 15,6 ms durante 10 s simulados
        for hz in (60.0, 120.0, 600.0):
            periodo, prox, agora, total = 1.0 / hz, 0.0, 0.0, 0
            while agora < 10.0:
                n, prox = simu._agenda(agora, prox, periodo)
                total += n
                agora += 0.0156
            self.assertAlmostEqual(total / 10.0, hz, delta=hz * 0.03, msg=hz)


if __name__ == "__main__":
    unittest.main()

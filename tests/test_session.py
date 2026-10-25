"""Testes da classificação das voltas de uma sessão."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_estrategia import _amostras  # noqa: E402
from gt7 import session as ses  # noqa: E402
from gt7.session import CHANNEL_IDX, Lap, Session  # noqa: E402


def _sessao_por_distancia(distancias, tempo=87.0):
    s = Session(pista="Teste")
    for i, d in enumerate(distancias):
        v = Lap(i + 1)
        v.tempo_ms = int(tempo * 1000)
        a = _amostras(tempo, 100.0, 97.0)
        i_d = CHANNEL_IDX["dist_m"]
        v.amostras = [x[:i_d] + (x[i_d] * d / 4000.0,) + x[i_d + 1:] for x in a]
        s.voltas.append(v)
    return s


class VoltasParciais(unittest.TestCase):

    def test_volta_de_saida_do_box_e_parcial(self):
        # Road Atlanta, 25/10: a volta 1 do fim do pit lane à linha, 87%
        s = _sessao_por_distancia([3525, 4038, 4036, 4038, 4042, 4045])
        ses.marcar_parciais(s)
        self.assertTrue(s.voltas[0].parcial)
        self.assertFalse(any(v.parcial for v in s.voltas[1:]))
        self.assertEqual(s.melhor_volta.numero, 2)

    def test_saida_pelo_limitador_a_95_por_cento(self):
        # Autopolis, 07/09: voltas de saída a ~95%, que passavam como inteiras
        s = _sessao_por_distancia([4365, 4586, 4590, 4583, 4592])
        ses.marcar_parciais(s)
        self.assertTrue(s.voltas[0].parcial)

    def test_volta_completa_com_variacao_normal_fica(self):
        # completas reais variam menos de 1,5%
        s = _sessao_por_distancia([3990, 4040, 4045, 4038, 4010, 4052])
        ses.marcar_parciais(s)
        self.assertFalse(any(v.parcial for v in s.voltas))

    def test_pedacos_curtos_nao_puxam_a_mediana(self):
        # Autopolis, 09/09: fragmentos de volta eram maioria, a mediana caía
        # para 4330 m e as voltas de saída do box (4330 m) passavam inteiras
        s = _sessao_por_distancia([34, 4328, 1667, 34, 4337, 4598, 326, 34,
                                   4330, 2228, 34, 4327, 4590, 4598, 4600,
                                   4598, 176])
        ses.marcar_parciais(s)
        inteiras = [round(v.distancia_m) for v in s.voltas if not v.parcial]
        self.assertEqual(inteiras, [4598, 4590, 4598, 4600, 4598])

    def test_pedaco_curto_continua_parcial(self):
        s = _sessao_por_distancia([660, 4040, 4045, 4038])
        ses.marcar_parciais(s)
        self.assertTrue(s.voltas[0].parcial)


if __name__ == "__main__":
    unittest.main()

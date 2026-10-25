"""Testes do reconhecimento de pista pelo catálogo (`dados/course.csv`)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gt7 import tracks  # noqa: E402


class Catalogo(unittest.TestCase):
    """Só o catálogo: as pistas já aprendidas ficam de fora do teste."""

    def setUp(self):
        self._original = tracks._ler_conhecidas
        tracks._ler_conhecidas = lambda: {}

    def tearDown(self):
        tracks._ler_conhecidas = self._original

    def _primeira(self, comp, curvas, reta, desnivel):
        return tracks.identificar(comp, curvas, [], reta_maior=reta,
                                  desnivel=desnivel)[0]["nome"]

    def test_road_atlanta_pelas_medianas(self):
        # medianas das 12 voltas de 25/10/2026
        self.assertEqual(self._primeira(4042, 14, 661, 37.6),
                         "Michelin Raceway Road Atlanta")

    def test_road_atlanta_com_os_numeros_ruins_do_log(self):
        # o que o monitor mediu em 25/10 (média com a volta de saída, curvas
        # da volta do incidente) e que dava Willow Springs: a reta medida
        # agora vale como piso, e isso basta para a pista certa ganhar
        self.assertEqual(self._primeira(3999, 26, 652, 38.0),
                         "Michelin Raceway Road Atlanta")

    def test_autopolis(self):
        self.assertEqual(self._primeira(4597, 16, 610, 51.0),
                         "Autopolis International Racing Course")
        self.assertEqual(self._primeira(4590, 14, 614, 51.0),
                         "Autopolis International Racing Course")

    def test_reta_maior_que_o_catalogo_ainda_conta_contra(self):
        # piso, não passe livre: 2000 m de reta não é Road Atlanta (1275)
        alvo = "Michelin Raceway Road Atlanta"
        boa = tracks.identificar(4042, 14, [], reta_maior=661, desnivel=37.6)
        ruim = tracks.identificar(4042, 14, [], reta_maior=2000, desnivel=37.6)
        conf = {c["nome"]: c["confianca"] for c in boa}
        conf_ruim = {c["nome"]: c["confianca"] for c in ruim}
        self.assertLess(conf_ruim.get(alvo, 0.0), conf[alvo])


class ContarCurvas(unittest.TestCase):

    def test_apices_proximos_sao_uma_curva(self):
        # ápices reais da melhor volta de Road Atlanta: 19 viram 13
        apices = [1, 503, 641, 837, 881, 1032, 1198, 1338, 1396, 1961, 2136,
                  2309, 2974, 2999, 3491, 3515, 3605, 3639, 3658]
        self.assertEqual(tracks.contar_curvas(apices, 4042), 13)

    def test_curva_na_linha_de_chegada_conta_uma_vez(self):
        self.assertEqual(tracks.contar_curvas([3, 900, 2000, 4035], 4040), 3)

    def test_curvas_separadas_continuam_separadas(self):
        self.assertEqual(tracks.contar_curvas([100, 400, 800, 1500], 3000), 4)

    def test_sem_curvas(self):
        self.assertEqual(tracks.contar_curvas([], 3000), 0)


if __name__ == "__main__":
    unittest.main()

"""Testes do reconhecimento de pista pelo catálogo (`dados/course.csv`)."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gt7 import tracks  # noqa: E402

_PISTAS_USUARIO = tracks.PISTAS_USUARIO


def setUpModule():
    # o reconhecimento pela posição inclui as pistas que o piloto adicionou
    # (dados/pistas_usuario.json): aqui só a base conta
    tracks.PISTAS_USUARIO = os.path.join(os.path.dirname(__file__), "dados",
                                         "nao_existe_pistas_usuario.json")


def tearDownModule():
    tracks.PISTAS_USUARIO = _PISTAS_USUARIO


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


def _volta_sobre(seq, ruido=0.0, semente=1):
    """Uma volta que passa pelas células do traçado, um ponto a cada ~4 m,
    com um desvio lateral aleatório de até `ruido` metros."""
    import random
    r = random.Random(semente)
    seq = list(seq) + list(seq[:1])
    pts = []
    for (x0, z0), (x1, z1) in zip(seq, seq[1:]):
        for k in range(4):
            pts.append((x0 + (x1 - x0) * k / 4.0 + r.uniform(-ruido, ruido),
                        z0 + (z1 - z0) * k / 4.0 + r.uniform(-ruido, ruido)))
    return pts


class CatalogoInteiro(unittest.TestCase):

    def test_comprimento_com_casa_decimal_nao_some(self):
        # int("2977.0") falhava e 11 de 122 pistas eram descartadas
        tracks._pistas = None
        nomes = {p["nome"] for p in tracks.catalogo()}
        self.assertEqual(len(nomes), 122)
        for n in ("Lake Louise Long Track", "Watkins Glen Short Course",
                  "Circuit de Barcelona-Catalunya National"):
            self.assertIn(n, nomes)

    def test_grafias_de_fontes_diferentes(self):
        n = tracks.normalizar_nome
        self.assertEqual(n("Autódromo de Interlagos"), n("Autodromo de Interlagos"))
        self.assertEqual(n("Nürburgring Nordeschleife"), n("Nurburgring Nordschleife"))
        self.assertEqual(n("24 Heures du Mans race track, no chicane"),
                         n("24 Heures du Mans Racing Circuit No Chicane"))
        self.assertEqual(n("Circuit de Saint-Croix - A"), n("Circuit de Sainte-Croix - A"))
        self.assertEqual(n("Watkins Glen International"), n("Watkins Glen Short Course"))


@unittest.skipUnless(tracks.tracados(), "sem dados/tracados_gt_telemetry.json")
class PelaPosicao(unittest.TestCase):
    """Reconhecimento pela posição contra os 85 traçados do gt-telemetry."""

    def _tracado(self, nome):
        return next(t for t in tracks.tracados() if t["nome"] == nome)

    def test_celula_trunca_para_zero_como_no_gt_telemetry(self):
        self.assertEqual(tracks.celula(-15.9, 15.9), (0, 0))
        self.assertEqual(tracks.celula(-17.0, 31.0), (-16, 16))
        self.assertEqual(tracks.celula(32.0, -768.5), (32, -768))

    def test_todos_os_tracados_se_reconhecem(self):
        for t in tracks.tracados():
            r = tracks.identificar_por_posicao([_volta_sobre(t["seq"])])
            self.assertEqual(r[0]["nome_catalogo"],
                             tracks._nome_no_catalogo(t["nome"]), t["nome"])

    def test_road_atlanta_com_desvio_de_tracado(self):
        # regressão: pelo comprimento e curvas saía como Willow Springs
        t = self._tracado("Michelin Raceway Road Atlanta")
        r = tracks.identificar_por_posicao([_volta_sobre(t["seq"], ruido=8.0)])
        self.assertEqual(r[0]["nome_catalogo"], "Michelin Raceway Road Atlanta")
        self.assertTrue(r[0]["aceito"])
        self.assertGreater(r[0]["sentido"], 0.9)

    def test_tracado_curto_nao_se_confunde_com_o_longo(self):
        t = self._tracado("Autopolis International Racing Course")
        r = tracks.identificar_por_posicao([_volta_sobre(t["seq"])])
        curto = next(c for c in r if "Short" in c["nome"])
        self.assertEqual(r[0]["nome"], "Autopolis International Racing Course")
        self.assertLess(curto["confianca"], 0.8)

    def test_ao_contrario_vira_a_versao_reverse_do_catalogo(self):
        t = self._tracado("Lake Louise Long Track")
        r = tracks.identificar_por_posicao([_volta_sobre(t["seq"][::-1])])
        self.assertEqual(r[0]["nome_catalogo"], "Lake Louise Long Track Reverse")
        self.assertTrue(r[0]["aceito"])

    def test_sentidos_opostos_no_mesmo_lugar(self):
        t = self._tracado("Tokyo Expressway - Central Clockwise")
        ida = tracks.identificar_por_posicao([_volta_sobre(t["seq"])])
        volta = tracks.identificar_por_posicao([_volta_sobre(t["seq"][::-1])])
        self.assertEqual(ida[0]["nome"], "Tokyo Expressway - Central Clockwise")
        self.assertEqual(volta[0]["nome"], "Tokyo Expressway - Central Counterclockwise")
        self.assertTrue(ida[0]["aceito"] and volta[0]["aceito"])

    def test_ao_contrario_sem_versao_invertida_nao_e_aceito(self):
        t = self._tracado("Michelin Raceway Road Atlanta")
        r = tracks.identificar_por_posicao([_volta_sobre(t["seq"][::-1])])
        self.assertFalse(r[0]["aceito"])
        self.assertIn("sentido contrário", r[0]["motivo"])

    def test_variantes_quase_iguais_decididas_pelo_trecho_proprio(self):
        # Até a 0.14.0 pediam confirmação (a nota difere 0,02). Desde a
        # 0.15.0 decide o trecho que só uma tem: a chicane, o S do 24h.
        pares = (("Autodromo Nazionale Monza", "Autodromo Nazionale Monza No Chicane"),
                 ("Circuit de Spa-Francorchamps", "Spa 24h layout"),
                 ("24 Heures du Mans race track", "24 Heures du Mans race track, no chicane"))
        for a, b in pares:
            for nome in (a, b):
                r = tracks.identificar_por_posicao([_volta_sobre(self._tracado(nome)["seq"])])
                self.assertEqual(r[0]["nome"], nome)
                self.assertTrue(r[0]["aceito"], (nome, r[0]["motivo"]))
                self.assertIn("trecho só de", r[0]["motivo"])
        # com ruído, em dúvida ele não decide — mas nunca decide errado
        # (ver test_desempate_nunca_aceita_o_traçado_errado)

    def test_desempate_nunca_aceita_o_traçado_errado(self):
        errados = []
        for t in tracks.tracados():
            for ruido in (0.0, 6.0):
                r = tracks.identificar_por_posicao([_volta_sobre(t["seq"], ruido=ruido)])
                if r[0]["aceito"] and r[0]["nome_catalogo"] != tracks._nome_no_catalogo(t["nome"]):
                    errados.append((t["nome"], ruido, r[0]["nome"]))
        self.assertEqual(errados, [])

    def test_pedaco_de_volta_nao_vira_o_tracado_curto(self):
        # 0.15.0: 30% de uma volta de Suzuka cabe inteiro no East Course,
        # que começa igual, e era aceito como ele
        t = self._tracado("Suzuka Circuit")
        volta = _volta_sobre(t["seq"])
        for frac in (0.3, 0.6, 0.95):
            r = tracks.identificar_por_posicao([volta[:int(len(volta) * frac)]])
            self.assertFalse(r[0]["aceito"], (frac, r[0]["nome"]))
            self.assertIn("pedaços de volta", r[0]["motivo"])
        r = tracks.identificar_por_posicao([volta])
        self.assertEqual(r[0]["nome"], "Suzuka Circuit")
        self.assertTrue(r[0]["aceito"])

    def test_um_pedaco_junto_de_uma_volta_inteira_nao_atrapalha(self):
        t = self._tracado("Michelin Raceway Road Atlanta")
        volta = _volta_sobre(t["seq"], ruido=4.0)
        r = tracks.identificar_por_posicao([volta[:len(volta) // 3], volta])
        self.assertTrue(r[0]["aceito"])

    def test_pouco_dado_nao_decide(self):
        t = self._tracado("Michelin Raceway Road Atlanta")
        self.assertEqual(tracks.identificar_por_posicao([_volta_sobre(t["seq"])[:50]]), [])
        r = tracks.identificar_por_posicao([_volta_sobre(t["seq"])[:300]])
        self.assertFalse(r[0]["aceito"])


if __name__ == "__main__":
    unittest.main()

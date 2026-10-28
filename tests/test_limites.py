"""Testes dos limites de pista medidos pelos pneus (`gt7/limites.py`)."""

import math
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gt7 import limites, session as ses, tracks  # noqa: E402
from gt7.session import CHANNEL_IDX, CHANNEL_NAMES, Lap, Session  # noqa: E402

I = CHANNEL_IDX


def _amostra(x, z, piso="TTTT", t_ms=0, dist=0.0, vel=80.0):
    a = [0] * len(CHANNEL_NAMES)
    a[I["pos_x"]], a[I["pos_z"]] = x, z
    a[I["surface"]] = piso
    a[I["t_ms"]], a[I["dist_m"]], a[I["speed_kmh"]] = t_ms, dist, vel
    return tuple(a)


def _circulo(raio, n=400):
    """Volta anti-horária no plano x-z: o centro fica do lado (-dz, dx), que
    é o lado dos pneus DIREITOS (ver o cabeçalho de limites.py)."""
    return [(raio * math.cos(2 * math.pi * k / n),
             raio * math.sin(2 * math.pi * k / n)) for k in range(n)]


class Piso(unittest.TestCase):

    def test_letra_g_e_fora_da_pista(self):
        # regressão: o programa contava só "D", e o jogo manda "G"
        self.assertEqual(ses.rodas_fora("TTGG"), 2)
        self.assertEqual(ses.rodas_fora("GGGG"), 4)
        self.assertEqual(ses.rodas_fora("TCTC"), 0)
        self.assertEqual(ses.rodas_fora("SSTT"), 2)     # areia/terra também
        self.assertEqual(ses.rodas_fora(""), 0)         # pacotes A/B: sem piso

    def test_sessao_antiga_recalcula_fora(self):
        a = [_amostra(0, 0, "TTTT"), _amostra(1, 0, "GTGT"), _amostra(2, 0, "GGGG")]
        refeitas = ses._refazer_fora(a)
        self.assertEqual([x[I["off_track"]] for x in refeitas], [0, 1, 1])

    def test_tipo_da_troca(self):
        self.assertEqual(limites.tipo_da_troca("T", "C"), "linha")
        self.assertEqual(limites.tipo_da_troca("C", "T"), "linha")
        self.assertEqual(limites.tipo_da_troca("C", "G"), "zebra")
        self.assertEqual(limites.tipo_da_troca("T", "G"), "borda")
        self.assertEqual(limites.tipo_da_troca("G", "S"), None)    # fora → fora
        self.assertEqual(limites.tipo_da_troca("T", "T"), None)


class Eventos(unittest.TestCase):

    def test_pneu_direito_na_reta(self):
        # reta no sentido +x; na amostra 10 os pneus direitos (1 e 3) entram
        # na zebra
        v = Lap(1)
        v.amostras = [_amostra(float(k), 0.0, "TCTC" if k >= 10 else "TTTT",
                               dist=float(k)) for k in range(20)]
        ev = limites.eventos(v)
        self.assertEqual(len(ev), 2)
        for e in ev:
            self.assertEqual(e["lado"], "dir")
            self.assertEqual(e["tipo"], "linha")
            # rumo (1, 0) → lado direito em (-dz, dx) = (0, 1): z positivo
            self.assertAlmostEqual(e["z"], limites.MEIA_BITOLA, places=6)
        xs = sorted(e["x"] for e in ev)
        self.assertAlmostEqual(xs[0], 9.5 - limites.MEIO_ENTREEIXOS, places=6)
        self.assertAlmostEqual(xs[1], 9.5 + limites.MEIO_ENTREEIXOS, places=6)

    def test_parado_nao_gera_ponto(self):
        v = Lap(1)
        v.amostras = [_amostra(0.0, 0.0, "TCTC" if k >= 10 else "TTTT", vel=0.0)
                      for k in range(20)]
        self.assertEqual(limites.eventos(v), [])


def _corredor_circular(raio=100.0):
    return tracks.corredor([_circulo(raio, 260)] * 3, n=260)


class Bordas(unittest.TestCase):

    def test_largura_medida_numa_pista_circular(self):
        # pista de 13 m: borda direita (dentro) a 94 m do centro, esquerda a 107
        corr = _corredor_circular()
        pontos = ([[x, z, "dir", "borda"] for x, z in _circulo(94.0, 500)]
                  + [[x, z, "esq", "borda"] for x, z in _circulo(107.0, 500)])
        novo = limites.aplicar(corr, pontos)
        self.assertAlmostEqual(novo["medido"]["cobertura_dir"], 1.0)
        self.assertAlmostEqual(novo["medido"]["cobertura_esq"], 1.0)
        self.assertAlmostEqual(novo["largura_media"], 13.0, delta=0.05)
        # a estimativa antiga, com as voltas na mesma linha, era bem mais
        # estreita — é justamente o que a medida corrige
        self.assertLess(corr["largura_media"], 6.0)

    def test_so_a_linha_da_zebra_vira_borda_mais_a_zebra(self):
        corr = _corredor_circular()
        pontos = ([[x, z, "dir", "linha"] for x, z in _circulo(95.0, 500)]
                  + [[x, z, "dir", "zebra"] for x, z in _circulo(94.0, 250)[:60]])
        med = limites.bordas_medidas(corr["referencia"], pontos)
        self.assertAlmostEqual(med["largura_zebra"], 1.0, delta=0.05)
        novo = limites.aplicar(corr, pontos)
        self.assertAlmostEqual(novo["medido"]["cobertura_dir"], 1.0)
        # onde só a linha foi medida, a borda fica uma zebra além dela: 94 m
        raio = [math.hypot(*p) for p in novo["borda_esq"]]   # lado + = direito
        self.assertAlmostEqual(sorted(raio)[len(raio) // 2], 94.0, delta=0.1)

    def test_ponto_do_lado_errado_e_ignorado(self):
        corr = _corredor_circular()
        pontos = [[x, z, "esq", "borda"] for x, z in _circulo(94.0, 500)]
        med = limites.bordas_medidas(corr["referencia"], pontos)
        self.assertEqual(med["cobertura_esq"], 0.0)

    def test_lacuna_curta_preenchida_longa_nao(self):
        off = [1.0, None, None, 2.0] + [None] * 10 + [3.0]
        limites._preencher(off, max_lacuna=4)
        self.assertAlmostEqual(off[1], 1.0 + 1 / 3)
        self.assertAlmostEqual(off[2], 1.0 + 2 / 3)
        self.assertIsNone(off[8])

    def test_resumo(self):
        self.assertIn("Mapear limites", limites.resumo({"largura": [1.0]}))
        corr = limites.aplicar(_corredor_circular(),
                               [[x, z, "dir", "borda"] for x, z in _circulo(94.0, 500)])
        self.assertIn("100% do direito", limites.resumo(corr))


class Acumulo(unittest.TestCase):

    def setUp(self):
        self._original = limites.ARQUIVO
        self.tmp = tempfile.mkdtemp()
        limites.ARQUIVO = os.path.join(self.tmp, "limites.json")

    def tearDown(self):
        limites.ARQUIVO = self._original

    def _sessao(self, nome):
        s = Session(pista="Teste")
        s.caminho = nome
        v = Lap(1)
        v.amostras = [_amostra(float(k), 0.0, "TCTC" if k >= 10 else "TTTT")
                      for k in range(20)]
        s.voltas.append(v)
        return s

    def test_soma_e_nao_duplica(self):
        self.assertEqual(limites.aprender("Teste", self._sessao("a.db")), 2)
        self.assertEqual(limites.aprender("Teste", self._sessao("a.db")), 0)
        # outra sessão, mesmos pontos: a grade de 25 cm deduplica
        self.assertEqual(limites.aprender("Teste", self._sessao("b.db")), 0)
        self.assertEqual(len(limites.pontos_da_pista("Teste")), 2)
        self.assertEqual(limites.pontos_da_pista("Outra"), [])

    def test_sem_pista_nao_grava(self):
        self.assertEqual(limites.aprender("", self._sessao("a.db")), 0)
        self.assertFalse(os.path.exists(limites.ARQUIVO))


def _registro(x, z, lado, votos):
    return {"x": x, "z": z, "y": -30.0, "hx": 1.0, "hz": 0.0, "side": lado,
            "kind": "edge", "votes": votos, "run": 1, "tw": 1.13}


class Comunidade(unittest.TestCase):
    """O importador do gt7-datalogger-track-data, sem rede: `baixar` falso."""

    INDICE = {"configurations": [
        {"official_name": "Autopolis International Racing Course",
         "bundle": {"file": "tracks/autopolis.json", "points": 4, "runs": 2,
                    "updated_at": "2026-09-23T08:52:59+00:00"}},
        {"official_name": "Circuit de Barcelona-Catalunya GP Layout",
         "bundle": {"file": "tracks/cat.json", "points": 0, "runs": 1,
                    "updated_at": "2026-09-01"}},
        {"official_name": "Michelin Raceway Road Atlanta", "bundle": None},
    ]}
    BUNDLE = {"edges": [
        _registro(1.0, 2.0, "L", {"edge": {"a": [2, 2]}}),
        _registro(3.0, 4.0, "R", {"auto": {"a": [1, 1]}}),
        # manual vence inferido, mesmo com menos votos: é muro, não entra
        _registro(5.0, 6.0, "R", {"auto": {"a": [3, 3]}, "wall": {"b": [1, 1]}}),
        _registro(7.0, 8.0, "L", {"runoff": {"a": [1, 1]}}),
        _registro(9.0, 10.0, "L", {"straddle": {"a": [2, 2]}}),
        # o campo kind não vale: o formato manda recalcular pelos votos
        dict(_registro(11.0, 12.0, "R", {"edge": {"a": [1, 1]}}), kind="wall"),
    ]}

    def setUp(self):
        self._original = limites.ARQUIVO
        self.tmp = tempfile.mkdtemp()
        limites.ARQUIVO = os.path.join(self.tmp, "limites.json")
        self.pedidos = []

    def tearDown(self):
        limites.ARQUIVO = self._original

    def _baixar(self, url):
        self.pedidos.append(url)
        if url.endswith("index.json"):
            return self.INDICE
        return self.BUNDLE

    def test_nomes_que_diferem_so_na_escrita(self):
        n = limites.normalizar_nome
        self.assertEqual(n("Circuit de Barcelona-Catalunya Grand Prix Layout"),
                         n("Circuit de Barcelona-Catalunya GP Layout"))
        self.assertEqual(n("BB Raceway Reverse"), n("BB Raceway (Reverse)"))
        self.assertEqual(n("Circuit de Barcelona-Catalunya Rallycross"),
                         n("Circuit de Barcelona-Catalunya Rallycross Layout"))
        self.assertNotEqual(n("Circuit de Barcelona-Catalunya GP Layout No Chicane"),
                            n("Circuit de Barcelona-Catalunya GP Layout"))

    def test_so_entram_borda_e_troca_de_piso(self):
        pts = limites.pontos_do_levantamento(self.BUNDLE)
        self.assertEqual([p[:3] for p in pts],
                         [[1.0, 2.0, "esq"], [3.0, 4.0, "dir"], [11.0, 12.0, "dir"]])
        self.assertTrue(all(p[3] == "asfalto" for p in pts))

    def test_importa_uma_vez_e_guarda_a_fonte(self):
        pista = "Autopolis International Racing Course"
        r = limites.importar_comunidade(pista, self._baixar)
        self.assertTrue(r["achou"])
        self.assertEqual((r["importados"], r["novos"]), (3, 3))
        self.assertTrue(self.pedidos[-1].endswith("tracks/autopolis.json"))
        self.assertEqual(limites.importar_comunidade(pista, self._baixar)["novos"], 0)
        reg = limites._ler()[pista]
        self.assertEqual(reg["fontes"][0]["licenca"], "CC0 1.0")
        self.assertEqual(len(reg["pontos"]), 3)

    def test_nome_do_catalogo_daqui_acha_o_deles(self):
        r = limites.importar_comunidade(
            "Circuit de Barcelona-Catalunya Grand Prix Layout", self._baixar)
        self.assertTrue(r["achou"])

    def test_pista_sem_levantamento(self):
        r = limites.importar_comunidade("Michelin Raceway Road Atlanta",
                                        self._baixar)
        self.assertFalse(r["achou"])
        self.assertIn("Autopolis International Racing Course", r["disponiveis"])
        self.assertFalse(os.path.exists(limites.ARQUIVO))

    def test_juntar_nao_conta_duas_vezes(self):
        a = [[1.0, 2.0, "esq", "linha"], [3.0, 4.0, "dir", "zebra"]]
        self.assertEqual(len(limites.juntar(a, a, [[1.05, 2.05, "esq", "linha"]])), 2)
        self.assertEqual(len(limites.juntar(a, [[1.0, 2.0, "dir", "linha"]])), 3)


if __name__ == "__main__":
    unittest.main()

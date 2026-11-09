"""Robustez e propriedades, com dados sintéticos (revisão de 09/11/2026).

Os casos que a revisão geral rodou fora do projeto e que valem guardar:
protocolo contra lixo, Salsa20 próprio contra o pycryptodome, gravador com
pacotes embaralhados, ida e volta do banco, importar duas vezes, análises
com voltas degeneradas, e propriedades da estratégia em provas sorteadas.
Nada aqui lê `sessoes/`; o que o programa grava vai para pasta temporária.
"""

import math
import os
import random
import shutil
import sys
import tempfile
import traceback
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from gt7 import analysis as an, estrategia as est, limites, log, mapa  # noqa: E402
from gt7 import protocol as proto, salsa20, session as ses, trackgen, tracks  # noqa: E402
from gt7.session import CHANNEL_IDX as I, CHANNEL_NAMES, Lap, Session  # noqa: E402
import gt7_simulator as simu  # noqa: E402


class _Isolado(unittest.TestCase):
    """Tudo que o programa poderia gravar vai para uma pasta temporária."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = (ses.SESSION_DIR, log.DIR_LOGS, tracks.CONHECIDAS,
                      tracks.PISTAS_USUARIO, mapa.PASTA, limites.ARQUIVO,
                      an.ARQ_ADERENCIA, trackgen.DIR_SESSOES)
        ses.SESSION_DIR = os.path.join(self.tmp, "sessoes")
        os.makedirs(ses.SESSION_DIR)
        log.DIR_LOGS = os.path.join(self.tmp, "logs")
        tracks.CONHECIDAS = os.path.join(self.tmp, "pistas_conhecidas.json")
        tracks.PISTAS_USUARIO = os.path.join(self.tmp, "pistas_usuario.json")
        mapa.PASTA = os.path.join(self.tmp, "mapas")
        limites.ARQUIVO = os.path.join(self.tmp, "limites.json")
        an.ARQ_ADERENCIA = os.path.join(self.tmp, "aderencia.json")
        trackgen.DIR_SESSOES = ses.SESSION_DIR

    def tearDown(self):
        (ses.SESSION_DIR, log.DIR_LOGS, tracks.CONHECIDAS, tracks.PISTAS_USUARIO,
         mapa.PASTA, limites.ARQUIVO, an.ARQ_ADERENCIA,
         trackgen.DIR_SESSOES) = self._orig
        shutil.rmtree(self.tmp, ignore_errors=True)


def _pacotes(n, comprimento=800, curvas=5):
    """Pacotes de verdade (cifrados e decifrados) do simulador."""
    carro = simu.Carro(simu.Config(), trackgen.sintetico(comprimento, curvas))
    return [proto.decode(simu.build_packet(carro, pid, "C")) for pid in range(1, n)]


def _volta(numero, n=300, raio=100.0):
    """Volta redonda de raio dado, com tudo que o banco grava preenchido."""
    v = Lap(numero)
    vazio = [0] * len(CHANNEL_NAMES)
    vazio[I["surface"]] = "TTTT"
    d = 0.0
    for k in range(n):
        th = 2 * math.pi * k / n
        a = list(vazio)
        a[I["t_ms"]] = int(k * 1000 / 60)
        a[I["packet_id"]] = numero * 10000 + k
        a[I["pos_x"]] = raio * math.cos(th)
        a[I["pos_z"]] = raio * math.sin(th)
        a[I["speed_kmh"]] = 120.0
        a[I["fuel"]] = 50.0 - k * 0.001
        a[I["dist_m"]] = d
        d += 2 * math.pi * raio / n
        v.amostras.append(tuple(a))
    v.tempo_ms = int(n * 1000 / 60)
    return v


class Protocolo(unittest.TestCase):

    def test_pacotes_do_simulador_decifram_nos_quatro_tipos(self):
        carro = simu.Carro(simu.Config(), trackgen.sintetico(1500, 20))
        for tipo in ("A", "B", "~", "C"):
            for pid in range(1, 60):
                d = proto.decode(simu.build_packet(carro, pid, tipo))
                self.assertEqual(d["packet_id"], pid, tipo)

    def test_lixo_e_pacote_truncado_so_viram_decode_error(self):
        r = random.Random(2026)
        for n in (0, 1, 50, 295, 296, 297, 316, 344, 368, 400, 1500):
            for _ in range(10):
                dado = bytes(r.getrandbits(8) for _ in range(n))
                with self.assertRaises(proto.DecodeError, msg="%d bytes" % n):
                    proto.decode(dado)


class Salsa20(unittest.TestCase):

    def test_igual_ao_pycryptodome(self):
        try:
            from Crypto.Cipher import Salsa20 as S
        except ImportError:
            self.skipTest("pycryptodome ausente")
        r = random.Random(7)
        for _ in range(60):
            k = bytes(r.getrandbits(8) for _ in range(32))
            nonce = bytes(r.getrandbits(8) for _ in range(8))
            dado = bytes(r.getrandbits(8) for _ in range(r.randint(0, 700)))
            self.assertEqual(salsa20.salsa20_xor(dado, nonce, k),
                             S.new(key=k, nonce=nonce).encrypt(dado), len(dado))


class Gravador(_Isolado):

    @staticmethod
    def _gravar(pacotes):
        rec = ses.SessionRecorder("", "", "", modo="sessao")
        rec.iniciar()
        for d in pacotes:
            rec.alimentar(dict(d))
        return rec.encerrar()

    def test_pacotes_fora_de_ordem_e_duplicados(self):
        """As voltas saem as mesmas. As amostras repetidas o cliente já
        barra antes (`JANELA_FORA_DE_ORDEM`, test_cliente)."""
        r = random.Random(3)
        pacotes = _pacotes(60 * 70)
        embaralhados = []
        for i in range(0, len(pacotes), 7):
            bloco = pacotes[i:i + 7]
            r.shuffle(bloco)
            embaralhados += bloco + bloco[:1]
        voltas = lambda s: [(v.numero, v.parcial, v.tempo_ms) for v in s.voltas]
        em_ordem = voltas(self._gravar(pacotes))
        self.assertIn(False, [p for _n, p, _t in em_ordem])     # há volta inteira
        self.assertEqual(voltas(self._gravar(embaralhados)), em_ordem)

    def test_pausa_teleporte_e_contador_que_reinicia(self):
        rec = ses.SessionRecorder("", "", "", modo="sessao")
        rec.iniciar()
        for i, d in enumerate(_pacotes(60 * 70)):
            d = dict(d)
            if 1500 <= i < 1530:
                d["flags_decoded"] = dict(d["flags_decoded"], paused=True)
            if i == 2500:
                d["position_x"] += 500.0
            if i >= 3000:
                d["lap_count"] = max(0, d["lap_count"] - 3)
            rec.alimentar(d)
        s = rec.encerrar()
        self.assertTrue(s.voltas)
        # e as análises aguentam a sessão que saiu
        an.resumo_sessao(s)
        an.segmentar_stints(s)


class Banco(_Isolado):

    def test_salvar_e_carregar_devolvem_a_mesma_sessao(self):
        s = Session(pista="Pista X", pneu="", notas="nota ç ã")
        s.car_name, s.tanque_l = "Carro Á", 63.5
        for n in range(1, 5):
            v = _volta(n)
            v.flags = ["trafego"] if n == 2 else []
            v.nota = "nota %d" % n
            v.pneu = "Racing Soft"
            s.voltas.append(v)
        s2 = ses.carregar(ses.salvar(s, os.path.join(self.tmp, "ida_volta.db")))
        self.assertEqual((s2.pista, s2.notas, s2.car_name, s2.tanque_l),
                         (s.pista, s.notas, s.car_name, s.tanque_l))
        self.assertEqual([v.numero for v in s2.voltas], [1, 2, 3, 4])
        self.assertEqual(s2.voltas[1].flags, ["trafego"])
        self.assertEqual([v.nota for v in s2.voltas], [v.nota for v in s.voltas])
        self.assertEqual([v.pneu for v in s2.voltas], ["Racing Soft"] * 4)
        for a, b in zip(s.voltas, s2.voltas):
            self.assertEqual(len(a.amostras), len(b.amostras))
            for x, y in zip(a.amostras[::37], b.amostras[::37]):
                for i, (p, q) in enumerate(zip(x, y)):
                    if isinstance(p, float):
                        self.assertAlmostEqual(p, q, delta=1e-3, msg=CHANNEL_NAMES[i])

    def test_importar_duas_vezes_nao_sobrescreve(self):
        s = Session(pista="Z")
        s.voltas.append(_volta(1))
        exp = ses.exportar(s, os.path.join(self.tmp, "x"))
        a = ses.importar(exp)
        b = ses.importar(exp)
        self.assertNotEqual(a, b)
        self.assertTrue(os.path.exists(a) and os.path.exists(b))


class VoltasDegeneradas(_Isolado):

    def test_vazia_uma_amostra_parada_e_nan_nao_quebram(self):
        parada = _volta(1, n=200)
        parada.amostras = [tuple(0 if isinstance(x, (int, float)) and i != I["t_ms"] else x
                                 for i, x in enumerate(a)) for a in parada.amostras]
        com_nan = _volta(1, n=200)
        com_nan.amostras = [tuple(float("nan") if i == I["speed_kmh"] and k % 50 == 0 else x
                                  for i, x in enumerate(a))
                            for k, a in enumerate(com_nan.amostras)]
        problemas = []
        for rot, v in (("vazia", Lap(1)), ("1 amostra", _volta(1, n=1)),
                       ("parada", parada), ("com NaN", com_nan)):
            for nome in ("estatisticas_volta", "metricas_volta", "setores",
                         "detectar_curvas", "diagrama_gg", "balanco_direcao",
                         "uso_motor", "microsetores"):
                try:
                    getattr(an, nome)(v)
                except Exception:
                    problemas.append("%s/%s: %s" % (rot, nome,
                                                    traceback.format_exc(limit=-1)))
            try:
                limites.eventos(v)
            except Exception:
                problemas.append("%s/limites.eventos: %s" % (rot, traceback.format_exc(limit=-1)))
        for rot, voltas in (("sessão vazia", []), ("só volta vazia", [Lap(1)])):
            s = Session(pista="W")
            s.voltas = voltas
            for nome in ("resumo_sessao", "detectar_boxes", "segmentar_stints",
                         "identificar_composto", "termica_por_ponto",
                         "evolucao_temperatura", "medir_paradas"):
                try:
                    getattr(an, nome)(s)
                except Exception:
                    problemas.append("%s/%s: %s" % (rot, nome, traceback.format_exc(limit=-1)))
            for nome, f in (("mapa.resumir_sessao", mapa.resumir_sessao),
                            ("estrategia.diagnostico_treino", est.diagnostico_treino)):
                try:
                    f(s)
                except Exception:
                    problemas.append("%s/%s: %s" % (rot, nome, traceback.format_exc(limit=-1)))
        self.assertEqual(problemas, [])


def _modelos(r, n_pneus):
    nomes = ["Racing Soft", "Racing Medium", "Racing Hard"][:n_pneus]
    return {nome: est.modelo_manual(nome, 86 + 1.3 * i + r.random(),
                                    r.choice([0, 1.5, 2.5, 4]),
                                    sigma=r.choice([0, 0.2]))
            for i, nome in enumerate(nomes)}


class EstrategiaSorteada(unittest.TestCase):
    """Provas sorteadas: o resultado obedece às regras que o piloto deu."""

    def test_invariantes(self):
        erros, calcularam = [], 0
        for k in range(60):
            r = random.Random(k)
            m = _modelos(r, r.choice([1, 2, 3]))
            nomes = list(m)
            por_tempo = r.random() < 0.3
            kw = dict(paradas_min=r.choice([0, 0, 1, 2]),
                      perda_pit_s=r.choice([0.0, 8.0, 30.0, 90.0]),
                      variacao_pit_s=r.choice([0.0, 1.0]),
                      tanque_l=r.choice([10.0, 50.0, 100.0]),
                      mult_consumo=r.choice([1.0, 2.0, 5.0]),
                      mult_desgaste=r.choice([1.0, 3.0]),
                      vida_pneu={nomes[0]: r.choice([0, 3, 10])},
                      queda_pneu={nomes[-1]: (r.randint(1, 8), r.choice([0.1, 0.5]))},
                      combustivel_inicial_l=r.choice([None, None, 5.0, 30.0, 100.0]),
                      extras=[est.tempo_extra("x", r.choice([-2.0, 0.4]),
                                              r.choice(list(est.MODOS_EXTRA)),
                                              r.choice([0.0, 0.5]))])
            if r.random() < 0.3:
                kw["compostos_obrigatorios"] = [r.choice(nomes)]
            voltas = r.choice([1, 2, 5, 17, 40])
            c = est.Corrida(0 if por_tempo else voltas,
                            duracao_s=r.choice([60.0, 600.0, 1800.0]) if por_tempo else 0.0,
                            **kw)
            try:
                res = est.avaliar(c, m, finalistas=4, n_mc=40, semente=k)
            except Exception:
                erros.append("caso %d: %s" % (k, traceback.format_exc(limit=-2)))
                continue
            if "erro" in res:
                continue                      # recusa com mensagem é resposta
            calcularam += 1
            tetos = est._tetos_por_composto(c, m, list(m), c.voltas or 1000)
            for e in res["finalistas"]:
                ns = [n for _c, n in e["stints"]]
                if e["paradas"] != len(e["stints"]) - 1:
                    erros.append("caso %d: %d paradas com %d stints"
                                 % (k, e["paradas"], len(e["stints"])))
                if not 0 <= e.get("prob_melhor", 0) <= 100:
                    erros.append("caso %d: prob_melhor %s" % (k, e.get("prob_melhor")))
                if por_tempo:
                    continue
                if sum(ns) != voltas:
                    erros.append("caso %d: %d voltas em vez de %d" % (k, sum(ns), voltas))
                if e["paradas"] < c.paradas_min:
                    erros.append("caso %d: menos paradas que o mínimo" % k)
                for comp in c.compostos_obrigatorios:
                    if comp not in [cc for cc, _n in e["stints"]]:
                        erros.append("caso %d: faltou o obrigatório %s" % (k, comp))
                mc = e["mc"]
                if not mc["p05_s"] - 1e-6 <= mc["media_s"] <= mc["p95_s"] + 1e-6:
                    erros.append("caso %d: média fora de p5-p95" % k)
                for i, (comp, n) in enumerate(e["stints"]):
                    if i > 0 and n > tetos[comp]:
                        erros.append("caso %d: stint de %s com %d > teto %d"
                                     % (k, comp, n, tetos[comp]))
        self.assertEqual(erros, [])
        self.assertGreater(calcularam, 30)

    def test_parada_mais_cara_nunca_pede_mais_paradas(self):
        m = {"Racing Soft": est.modelo_manual("Racing Soft", 86.0, 2.0),
             "Racing Medium": est.modelo_manual("Racing Medium", 87.2, 2.0)}
        for queda in (0.2, 0.5, 1.0):
            antes = None
            for pit in (5, 10, 20, 30, 45, 60, 90):
                c = est.Corrida(40, perda_pit_s=float(pit), variacao_pit_s=0.0,
                                queda_pneu={"Racing Soft": (1, queda),
                                            "Racing Medium": (1, queda / 2)})
                melhor = min(est.enumerar(c, m),
                             key=lambda e: est.tempo_determinista(e, c, m)["tempo_s"])
                if antes is not None:
                    self.assertLessEqual(melhor["paradas"], antes,
                                         "queda %.1f, parada de %d s" % (queda, pit))
                antes = melhor["paradas"]


if __name__ == "__main__":
    unittest.main()

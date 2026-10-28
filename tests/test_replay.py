"""Gravação de replay e o que a interrompe (testes de 28/10/2026).

Durante o replay o console manda o pacote C inteiro com o bit 0 das flags
("carro na pista") desligado; o gravador exigia o bit e não gravava nada.
Os pacotes daqui imitam o que o CSV daquele teste mostrou.
"""

import math
import os
import shutil
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_session import _pacote  # noqa: E402
from gt7 import session as ses  # noqa: E402

VOLTA = 600            # pacotes por volta (10 s)
RAIO = 150.0           # a volta é um círculo de ~942 m: 94 m/s, 1,6 m/pacote


def _pkt(pid, volta, k, replay=True, cur_ms=None, ultima_ms=-1, marcha=True,
         vel=180.0, pos=None, flags=None):
    """Pacote do quadro k da volta: posição andando no círculo."""
    d = _pacote(pid, volta, vel, ultima_ms=ultima_ms)
    ang = 2 * math.pi * k / VOLTA
    d["position_x"], d["position_z"] = pos or (RAIO * math.cos(ang),
                                               RAIO * math.sin(ang))
    d["current_lap_ms"] = int(k * 1000 / 60) if cur_ms is None else cur_ms
    d["flags_decoded"] = flags if flags is not None else {
        "car_on_track": not replay, "in_gear": marcha}
    return d


def _voltas(rec, primeira, ultima, pid=0, replay=True, tempos=None):
    """Alimenta voltas inteiras [primeira, ultima]; devolve o próximo pid."""
    for v in range(primeira, ultima + 1):
        for k in range(VOLTA):
            ultima_ms = (tempos or {}).get(v - 1, 10000) if v > 1 else -1
            # no 1º pacote de cada volta o tempo da volta do replay ainda é
            # o da volta anterior
            cur = 9990 if (k == 0 and v > 0) else None
            rec.alimentar(_pkt(pid, v, k, replay, cur_ms=cur, ultima_ms=ultima_ms))
            pid += 1
    return pid


def _novo(modo="sessao"):
    rec = ses.SessionRecorder("Teste", modo=modo)
    rec.iniciar()
    return rec


class GravaReplay(unittest.TestCase):

    def test_replay_grava_as_voltas_com_o_tempo_do_jogo(self):
        rec = _novo()
        _voltas(rec, 0, 3, tempos={1: 83680, 2: 82643})
        s = rec.encerrar()
        self.assertTrue(rec.replay)
        inteiras = [v for v in s.voltas if not v.parcial]
        self.assertEqual([v.numero for v in inteiras], [1, 2])
        self.assertEqual([v.tempo_ms for v in inteiras], [83680, 82643])
        self.assertTrue(all("replay" in v.flags for v in s.voltas))
        # as voltas 2+ não viram parciais pelo tempo velho do 1º pacote
        self.assertFalse(s.voltas[2].parcial)

    def test_telas_paradas_ficam_de_fora(self):
        rec = _novo()
        pid = _voltas(rec, 0, 1)
        n = sum(len(v.amostras) for v in rec.sessao.voltas) + len(
            rec._volta_atual.amostras)
        # replay parado / menu: volta -1, valores congelados
        for i in range(300):
            rec.alimentar(_pkt(pid + i, -1, 0, flags={}))
        # fim do replay: carro parado, sem marcha
        for i in range(300):
            rec.alimentar(_pkt(pid + 300 + i, 1, 0, marcha=False, vel=0.0))
        depois = sum(len(v.amostras) for v in rec.sessao.voltas) + len(
            rec._volta_atual.amostras)
        self.assertEqual(depois, n)
        self.assertEqual(rec.pacotes_ignorados, 600)
        self.assertIn("nenhum carro andando", rec.espera)

    def test_pausa_nao_vira_buraco_no_tempo_da_volta(self):
        rec = _novo()
        pid = _voltas(rec, 0, 0)
        for k in range(VOLTA // 2):                 # meia volta 1
            rec.alimentar(_pkt(pid, 1, k)); pid += 1
        pid += 3000                                 # 50 s parado (pacotes ignorados)
        for k in range(VOLTA // 2, VOLTA):
            rec.alimentar(_pkt(pid, 1, k)); pid += 1
        rec.alimentar(_pkt(pid, 2, 0, ultima_ms=10000))
        v1 = next(v for v in rec.sessao.voltas if v.numero == 1)
        self.assertFalse(v1.parcial)
        self.assertLess(v1.amostras[-1][0], 10100)  # 10 s, não 60 s

    def test_replay_que_recomeca_encerra_sem_repetir_voltas(self):
        rec = _novo()
        pid = _voltas(rec, 0, 3)
        # o replay volta ao começo: volta 0, carro do outro lado da pista
        rec.alimentar(_pkt(pid, 0, VOLTA // 2))
        self.assertFalse(rec.ativo)
        self.assertTrue(rec.concluido)
        self.assertIn("voltou", rec.motivo_fim)
        s = rec.encerrar()
        numeros = [v.numero for v in s.voltas]
        self.assertEqual(len(numeros), len(set(numeros)))

    def test_rebobinar_dentro_da_volta_corta_em_parciais(self):
        rec = _novo()
        pid = _voltas(rec, 0, 1)
        for k in range(VOLTA // 2):
            rec.alimentar(_pkt(pid, 2, k)); pid += 1
        # parado e rebobinado: muitos pacotes depois, tempo da volta menor
        # e o carro em outro lugar
        pid += 2000
        for k in range(VOLTA // 8, VOLTA):
            rec.alimentar(_pkt(pid, 2, k)); pid += 1
        rec.alimentar(_pkt(pid, 3, 0, ultima_ms=10000))
        s = rec.encerrar()
        dois = [v for v in s.voltas if v.numero == 2]
        self.assertEqual(len(dois), 2)
        self.assertTrue(all(v.parcial for v in dois))


class AoVivoEReplay(unittest.TestCase):

    def test_aberta_na_pista_e_depois_replay_fica_so_o_replay(self):
        rec = _novo()
        for k in range(160):                        # resto da volta ao vivo
            rec.alimentar(_pkt(k, 5, k, replay=False))
        _voltas(rec, 0, 2, pid=200)
        s = rec.encerrar()
        self.assertTrue(rec.replay)
        self.assertTrue(all("replay" in v.flags for v in s.voltas))
        self.assertNotIn(5, [v.numero for v in s.voltas])

    def test_volta_inteira_ao_vivo_e_depois_replay_encerra(self):
        rec = _novo()
        pid = _voltas(rec, 0, 2, replay=False)
        rec.alimentar(_pkt(pid, 0, 10))             # o jogo foi para o replay
        self.assertTrue(rec.concluido)
        self.assertIn("replay", rec.motivo_fim)
        s = rec.encerrar()
        self.assertFalse(any("replay" in v.flags for v in s.voltas))

    def test_ao_vivo_continua_como_antes(self):
        rec = _novo()
        pid = _voltas(rec, 0, 3, replay=False)
        # pausado e carregando: ignorados, ao vivo e no replay
        rec.alimentar(_pkt(pid, 3, 5, replay=False,
                           flags={"car_on_track": True, "paused": True}))
        s = rec.encerrar()
        self.assertFalse(rec.replay)
        self.assertEqual([v.numero for v in s.voltas if not v.parcial], [1, 2])
        self.assertEqual(rec.pacotes_ignorados, 1)

    def test_fiapo_de_volta_nao_vira_volta(self):
        # 28/10: a sessão começou com uma "volta 2" de 2 amostras
        rec = _novo()
        rec.alimentar(_pkt(0, 2, 0, replay=False))
        rec.alimentar(_pkt(1, 2, 1, replay=False))
        _voltas(rec, 0, 1, pid=2, replay=False)
        s = rec.encerrar()
        self.assertNotIn(2, [v.numero for v in s.voltas])


class FechaSozinho(unittest.TestCase):
    """O monitor tem de SALVAR a sessão que parou sozinha. Antes, o
    fechamento automático do "Uma volta só" caía no "abrir sessão" e
    trocava a sessão gravada por uma nova, vazia."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._pasta = ses.SESSION_DIR
        ses.SESSION_DIR = self.tmp

    def tearDown(self):
        ses.SESSION_DIR = self._pasta
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_uma_volta_so_e_salva(self):
        import gt7_monitor
        rec = _novo(modo="volta_unica")
        _voltas(rec, 0, 2)
        self.assertTrue(rec.concluido)
        rotulo = {}
        nada = lambda *a, **k: None
        falso = types.SimpleNamespace(
            recorder=rec, sessao=None, client=object(), _mapeando=False,
            btn_sessao=types.SimpleNamespace(configure=nada),
            lbl_sessao=types.SimpleNamespace(
                configure=lambda **k: rotulo.update(k)),
            _detectar_pista=nada, _marcar_boxes=nada, _aprender_pista=nada,
            _atualizar_lista_voltas=nada, _atualizar_paineis=nada)
        gt7_monitor.App._toggle_sessao(falso)
        self.assertIsNone(falso.recorder)            # não abriu outra sessão
        self.assertEqual([v.numero for v in falso.sessao.voltas if not v.parcial], [1])
        self.assertTrue(os.listdir(self.tmp))        # e salvou
        self.assertIn("de replay", rotulo["text"])


if __name__ == "__main__":
    unittest.main()

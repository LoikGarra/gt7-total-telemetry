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


def _pacote(pid, volta, vel_kmh=180.0, total_voltas=0, ultima_ms=-1,
            capacidade=100.0):
    """Um pacote decodificado com os campos que o gravador lê."""
    d = {"packet_id": pid, "lap_count": volta, "total_laps": total_voltas,
         "last_lap_ms": ultima_ms, "speed_kmh": vel_kmh,
         "speed_mps": vel_kmh / 3.6, "car_code": 1, "car_name": "Teste",
         "car_category_str": "Gr.4", "packet_type": "C",
         "flags_decoded": {"car_on_track": True}, "fuel_level": 50.0,
         "fuel_capacity": capacidade, "surface_type_str": "TTTT"}
    for k in ("position_x", "position_y", "position_z", "engine_rpm",
              "current_gear", "throttle_pct", "brake_pct", "clutch",
              "rotation_yaw", "angular_velocity_y", "boost_kpa",
              "ride_height_mm", "water_temp", "oil_temp", "oil_pressure"):
        d[k] = 0.0
    for r in ("fl", "fr", "rl", "rr"):
        d["tyre_temp_" + r] = d["slip_ratio_" + r] = d["susp_height_" + r] = 0.0
    return d


def _gravar(voltas, total_voltas=0, parado_no_inicio=False, capacidade=100.0):
    """Grava `voltas` voltas de 10 s pelo SessionRecorder."""
    rec = ses.SessionRecorder("Teste")
    rec.iniciar()
    pid = 0
    for v in range(0, voltas + 1):
        # largada parada: 2 s parado no grid ANTES da volta normal — a volta
        # 1 de verdade é mais longa, não mais curta (o grid fica atrás da
        # linha)
        parada = 120 if parado_no_inicio and v == 1 else 0
        for k in range(600 + parada):
            rec.alimentar(_pacote(pid, v, 0.0 if k < parada else 180.0,
                                  total_voltas, 10000 if v > 1 else -1,
                                  capacidade))
            pid += 1
    return rec.encerrar()


class Largada(unittest.TestCase):

    def test_volta_1_de_corrida_sai_das_contas(self):
        s = _gravar(3, total_voltas=10)
        v1 = next(v for v in s.voltas if v.numero == 1)
        self.assertIn("largada", v1.flags)
        self.assertFalse(v1.incluida)
        v2 = next(v for v in s.voltas if v.numero == 2)
        self.assertNotIn("largada", v2.flags)

    def test_fora_de_corrida_a_volta_1_vale(self):
        s = _gravar(3, total_voltas=0)
        v1 = next(v for v in s.voltas if v.numero == 1)
        self.assertNotIn("largada", v1.flags)
        self.assertTrue(v1.incluida)

    def test_volta_que_comeca_parada(self):
        # sessão antiga, sem a informação de corrida: a largada parada basta
        s = _gravar(3, total_voltas=0, parado_no_inicio=True)
        v1 = next(v for v in s.voltas if v.numero == 1)
        self.assertIn("largada", v1.flags)
        self.assertFalse(v1.incluida)

    def test_reincluir_a_mao_e_respeitado(self):
        s = _gravar(3, total_voltas=0, parado_no_inicio=True)
        v1 = next(v for v in s.voltas if v.numero == 1)
        v1.incluida = True                    # o piloto quis a volta de volta
        ses.marcar_largadas(s)
        self.assertTrue(v1.incluida)


class Tanque(unittest.TestCase):

    def test_capacidade_vem_do_pacote_e_e_gravada(self):
        s = _gravar(2, capacidade=65.0)
        self.assertEqual(s.tanque_l, 65.0)
        import tempfile
        caminho = os.path.join(tempfile.mkdtemp(), "t.db")
        ses.salvar(s, caminho)
        self.assertEqual(ses.carregar(caminho).tanque_l, 65.0)

    def test_eletrico_nao_tem_tanque(self):
        self.assertEqual(_gravar(2, capacidade=0.0).tanque_l, 0.0)

    def test_sessao_antiga_abre_sem_tanque(self):
        import sqlite3
        import tempfile
        caminho = os.path.join(tempfile.mkdtemp(), "antiga.db")
        ses.salvar(_gravar(2), caminho)
        con = sqlite3.connect(caminho)        # tira a coluna nova, como antes
        con.execute("CREATE TABLE s2 AS SELECT criada_em, pista, pneu, notas, "
                    "car_code, car_name, packet_type, car_category, pista_auto, "
                    "pista_confianca, encerrada_em FROM sessao")
        con.execute("DROP TABLE sessao")
        con.execute("ALTER TABLE s2 RENAME TO sessao")
        con.commit()
        con.close()
        self.assertEqual(ses.carregar(caminho).tanque_l, 0.0)

class ArquivoEstragado(unittest.TestCase):
    """0.15.0: abrir um arquivo que não é sessão falha, mas não deixa o
    banco aberto (no Windows o arquivo ficava preso até fechar o programa)."""

    def test_falha_e_solta_o_arquivo(self):
        import sqlite3
        import tempfile
        pasta = tempfile.mkdtemp()
        try:
            ruins = []
            caminho = os.path.join(pasta, "lixo.db")
            with open(caminho, "wb") as fh:
                fh.write(b"isto nao e sqlite" * 50)
            ruins.append(caminho)
            caminho = os.path.join(pasta, "sem_tabela.db")
            con = sqlite3.connect(caminho)
            con.execute("create table x(a)")
            con.close()
            ruins.append(caminho)
            for caminho in ruins:
                with self.assertRaises(Exception):
                    ses.carregar(caminho)
                os.remove(caminho)               # PermissionError se ficou preso
                self.assertFalse(os.path.exists(caminho))
        finally:
            import shutil
            shutil.rmtree(pasta, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()

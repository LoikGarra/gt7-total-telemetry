"""O cliente UDP com pacotes de verdade (cifrados pelo simulador) num
socket local: ordem, perdas, atrasados, repetidos e o jogo recomeçando a
contagem (0.15.0)."""

import os
import socket
import sys
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import gt7_simulator as simu  # noqa: E402
from gt7 import trackgen  # noqa: E402
from gt7.client import GT7Client  # noqa: E402


def _porta_livre() -> int:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    s.bind(("127.0.0.1", 0))
    porta = s.getsockname()[1]
    s.close()
    return porta


class OrdemDosPacotes(unittest.TestCase):

    def setUp(self):
        self.carro = simu.Carro(simu.Config(), trackgen.sintetico(800, 5))
        self.recebidos = []
        self.porta = _porta_livre()
        self.cli = GT7Client("127.0.0.1", recv_port=self.porta,
                             send_port=_porta_livre(),
                             on_packet=lambda d: self.recebidos.append(d["packet_id"]))
        self.cli.start()
        limite = time.time() + 3
        while self.cli._sock is None and time.time() < limite:
            time.sleep(0.01)
        self.envio = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

    def tearDown(self):
        self.envio.close()
        self.cli.stop()

    def _mandar(self, ids):
        pacotes = {pid: simu.build_packet(self.carro, pid, "A") for pid in sorted(set(ids))}
        for pid in ids:
            self.envio.sendto(pacotes[pid], ("127.0.0.1", self.porta))
            time.sleep(0.002)
        limite = time.time() + 2
        while len(self.recebidos) < len(set(ids)) - 3 and time.time() < limite:
            time.sleep(0.01)
        time.sleep(0.2)

    def test_atrasado_e_repetido_nao_chegam_ao_gravador(self):
        self._mandar([1, 2, 3, 5, 4, 4, 6, 7, 7])
        self.assertEqual(self.recebidos, [1, 2, 3, 5, 6, 7])
        snap = self.cli.snapshot()
        self.assertEqual(snap["packets_lost"], 1)        # o 4 não foi usado
        self.assertEqual(snap["packets_out_of_order"], 3)  # 4, 4 e 7

    def test_em_ordem_nada_muda(self):
        self._mandar(list(range(1, 31)))
        self.assertEqual(self.recebidos, list(range(1, 31)))
        snap = self.cli.snapshot()
        self.assertEqual((snap["packets_lost"], snap["packets_out_of_order"]), (0, 0))

    def test_jogo_recomecando_a_contagem_vale_como_fluxo_novo(self):
        self._mandar([1000, 1001, 1002, 5, 6, 7])
        self.assertEqual(self.recebidos, [1000, 1001, 1002, 5, 6, 7])
        self.assertEqual(self.cli.snapshot()["packets_out_of_order"], 0)

    def test_buraco_conta_uma_vez(self):
        self._mandar([1, 2, 6, 7, 8])
        self.assertEqual(self.recebidos, [1, 2, 6, 7, 8])
        self.assertEqual(self.cli.snapshot()["packets_lost"], 3)


if __name__ == "__main__":
    unittest.main()

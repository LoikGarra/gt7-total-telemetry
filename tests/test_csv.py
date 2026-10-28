"""CSV de uma sessão ou de voltas escolhidas (botão "Salvar CSV...") — e o
"Gravar CSV" da barra, que tem de continuar gravando tudo o que chega."""

import csv
import os
import shutil
import sys
import tempfile
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from test_replay import _novo, _pkt, _voltas  # noqa: E402
from gt7 import protocol as proto, session as ses  # noqa: E402
from gt7.session import CHANNEL_IDX as I, CHANNEL_NAMES  # noqa: E402


def _sessao():
    """Sessão ao vivo de 4 voltas (0 parcial, 1-3 inteiras), com o contador
    reiniciando: a volta 1 aparece duas vezes."""
    rec = _novo()
    pid = _voltas(rec, 0, 2, replay=False, tempos={1: 83680})
    _voltas(rec, 1, 2, pid=pid + 50, replay=False)   # reinício: 1 de novo
    s = rec.encerrar()
    s.voltas[1].flags = ["box", "trafego"]
    s.voltas[1].incluida = False
    s.voltas[1].pneu = "Racing Soft"
    return s


def _ler(caminho):
    with open(caminho, newline="", encoding="utf-8") as fh:
        return list(csv.reader(fh, delimiter=";"))


class ExportarCsv(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.s = _sessao()

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_sessao_inteira_uma_linha_por_amostra(self):
        destino = os.path.join(self.tmp, "s.csv")
        n = ses.exportar_csv(self.s, destino)
        linhas = _ler(destino)
        self.assertEqual(linhas[0], ses.COLUNAS_VOLTA_CSV + CHANNEL_NAMES)
        self.assertEqual(n, sum(len(v.amostras) for v in self.s.voltas))
        self.assertEqual(len(linhas) - 1, n)
        # a "ordem" separa as duas voltas 1
        uns = {(l[0], l[1]) for l in linhas[1:] if l[0] == "1"}
        self.assertEqual(len(uns), 2)

    def test_valores_voltam_iguais(self):
        destino = os.path.join(self.tmp, "s.csv")
        ses.exportar_csv(self.s, destino)
        cab, primeira = _ler(destino)[:2]
        a = self.s.voltas[0].amostras[0]
        col = {nome: i for i, nome in enumerate(cab)}
        for canal in ("pos_x", "pos_z", "speed_kmh", "dist_m"):
            self.assertEqual(float(primeira[col[canal]]), a[I[canal]])
        self.assertEqual(primeira[col["surface"]], "TTTT")

    def test_so_as_voltas_escolhidas_com_marcacoes(self):
        destino = os.path.join(self.tmp, "v.csv")
        v = self.s.voltas[1]
        n = ses.exportar_csv(self.s, destino, [v])
        linhas = _ler(destino)[1:]
        self.assertEqual(n, len(v.amostras))
        volta, ordem, parcial, incluida, tempo, marcas, pneu = linhas[0][:7]
        self.assertEqual((volta, ordem, parcial, incluida), ("1", "2", "0", "0"))
        self.assertEqual((tempo, marcas, pneu), ("83680", "box,trafego", "Racing Soft"))
        # sem tempo oficial (volta parcial), a coluna fica vazia, não -1
        ses.exportar_csv(self.s, destino, [self.s.voltas[0]])
        self.assertEqual(_ler(destino)[1][4], "")

    def test_nenhuma_volta_nao_cria_arquivo(self):
        destino = os.path.join(self.tmp, "nada.csv")
        with self.assertRaises(ValueError):
            ses.exportar_csv(self.s, destino, [])
        self.assertFalse(os.path.exists(destino))

    def test_falha_nao_deixa_arquivo_pela_metade(self):
        # destino é uma pasta: a troca final falha
        destino = os.path.join(self.tmp, "pasta")
        os.makedirs(destino)
        with self.assertRaises(OSError):
            ses.exportar_csv(self.s, destino)
        self.assertEqual(os.listdir(self.tmp), ["pasta"])

    def test_sessao_lida_do_arquivo_sai_igual(self):
        db = os.path.join(self.tmp, "s.db")
        ses.salvar(self.s, db)
        a, b = os.path.join(self.tmp, "a.csv"), os.path.join(self.tmp, "b.csv")
        ses.exportar_csv(self.s, a)
        ses.exportar_csv(ses.carregar(db), b)
        self.assertEqual(len(_ler(a)), len(_ler(b)))


def _app_falso(sessao, selecionadas=(), destino=""):
    import gt7_monitor
    rotulo, pedidos = {}, {}
    nada = lambda *a, **k: None
    falso = types.SimpleNamespace(
        sessao=sessao, configure=nada, update_idletasks=nada,
        lbl_sessao=types.SimpleNamespace(configure=lambda **k: rotulo.update(k)),
        tree_voltas=types.SimpleNamespace(
            selection=lambda: [str(id(v)) for v in selecionadas]))
    falso._volta_do_item = lambda iid: gt7_monitor.App._volta_do_item(falso, iid)
    falso._perguntar_csv = lambda sel: gt7_monitor.App._perguntar_csv(falso, sel)
    falso._csv_salvo = lambda *a: gt7_monitor.App._csv_salvo(falso, *a)
    falso.after = lambda ms, f: f()

    def pedir(**k):
        pedidos.update(k)
        return destino
    return falso, rotulo, pedidos, pedir


class _ThreadNaHora:
    """No teste, o trabalho de segundo plano roda na hora."""

    def __init__(self, target, **_k):
        self.target = target

    def start(self):
        self.target()


class BotaoSalvarCsv(unittest.TestCase):

    def setUp(self):
        import gt7_monitor
        self.m = gt7_monitor
        self.tmp = tempfile.mkdtemp()
        self.s = _sessao()
        self._pedir = gt7_monitor.filedialog.asksaveasfilename
        self._info = gt7_monitor.messagebox.showinfo
        self._erro = gt7_monitor.messagebox.showerror
        self._thread = gt7_monitor.threading.Thread
        self.avisos, self.erros = [], []
        gt7_monitor.messagebox.showinfo = lambda *a, **k: self.avisos.append(a)
        gt7_monitor.messagebox.showerror = lambda *a, **k: self.erros.append(a)
        gt7_monitor.threading.Thread = _ThreadNaHora

    def tearDown(self):
        self.m.filedialog.asksaveasfilename = self._pedir
        self.m.messagebox.showinfo = self._info
        self.m.messagebox.showerror = self._erro
        self.m.threading.Thread = self._thread
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_erro_ao_salvar_aparece(self):
        pasta = os.path.join(self.tmp, "pasta")
        os.makedirs(pasta)
        _, rotulo, _ = self._salvar(None, destino=pasta)
        self.assertTrue(self.erros)
        self.assertIn("não foi salvo", rotulo["text"])

    def _salvar(self, escolha, selecionadas=(), destino=None):
        destino = os.path.join(self.tmp, "x.csv") if destino is None else destino
        falso, rotulo, pedidos, pedir = _app_falso(self.s, selecionadas, destino)
        self.m.filedialog.asksaveasfilename = pedir
        self.m.App._salvar_csv(falso, escolha)
        return destino, rotulo, pedidos

    def test_volta_do_menu(self):
        v = self.s.voltas[2]
        destino, rotulo, pedidos = self._salvar("voltas", [v])
        self.assertEqual(len(_ler(destino)) - 1, len(v.amostras))
        self.assertTrue(pedidos["initialfile"].endswith("_V%d.csv" % v.numero))
        self.assertIn("1 volta(s)", rotulo["text"])

    def test_sem_selecao_salva_a_sessao_inteira_sem_perguntar(self):
        destino, rotulo, _ = self._salvar(None)
        self.assertEqual(len(_ler(destino)) - 1,
                         sum(len(v.amostras) for v in self.s.voltas))
        self.assertIn("sessão inteira", rotulo["text"])

    def test_cancelar_no_dialogo_nao_grava(self):
        destino, rotulo, _ = self._salvar(None, destino="")
        self.assertEqual(os.listdir(self.tmp), [])
        self.assertEqual(rotulo, {})

    def test_menu_sem_volta_selecionada_avisa(self):
        self._salvar("voltas", [])
        self.assertTrue(self.avisos)
        self.assertEqual(os.listdir(self.tmp), [])

    def test_sem_sessao_avisa(self):
        self.s = None
        self._salvar(None)
        self.assertTrue(self.avisos)


class GravarCsvDaBarra(unittest.TestCase):
    """O checkbox continua como era: grava TODO pacote que chega, até no
    replay e com o jogo pausado — é o de investigar o protocolo."""

    def setUp(self):
        import gt7_monitor
        self.m = gt7_monitor
        self.tmp = tempfile.mkdtemp()
        self._pasta = gt7_monitor.SESSION_DIR
        gt7_monitor.SESSION_DIR = self.tmp

    def tearDown(self):
        self.m.SESSION_DIR = self._pasta
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_grava_todo_pacote_que_chega(self):
        import threading
        marcado = {"v": True}
        pkt = _pkt(1, 0, 0)
        pkt["flags"] = 24
        falso = types.SimpleNamespace(
            var_record=types.SimpleNamespace(get=lambda: marcado["v"],
                                             set=lambda v: marcado.update(v=v)),
            client=types.SimpleNamespace(latest=pkt), recorder=None,
            lbl_status=types.SimpleNamespace(configure=lambda **k: None),
            _csv_lock=threading.Lock(), _csv_file=None, _csv_writer=None,
            _csv_fields=[], _csv_rows=0)
        self.m.App._toggle_record(falso)
        pausado = _pkt(3, -1, 0, flags={"paused": True})
        for d in (_pkt(1, 0, 0), _pkt(2, 0, 1), pausado):
            self.m.App._on_packet(falso, d)
        marcado["v"] = False
        self.m.App._toggle_record(falso)
        arquivos = os.listdir(self.tmp)
        self.assertEqual(len(arquivos), 1)
        linhas = _ler(os.path.join(self.tmp, arquivos[0]))
        self.assertEqual(len(linhas), 4)                    # cabeçalho + 3
        cab = linhas[0]
        self.assertEqual(cab[:len(proto.LAYOUTS["C"])],
                         [f.name for f in proto.LAYOUTS["C"]])
        self.assertEqual(linhas[3][cab.index("lap_count")], "-1")


if __name__ == "__main__":
    unittest.main()

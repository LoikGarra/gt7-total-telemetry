"""Corrigir a pista de uma sessão gravada (0.16.0).

O programa não troca sozinho o nome gravado numa sessão. As 4 sessões de
Spa de 04/11/2026 ficaram como "Spa 24h Layout" sendo do traçado normal, e
não havia como corrigir: mudar o campo Pista com a sessão aberta não
gravava nada. O botão "Corrigir pista da sessão" grava a pista do campo no
arquivo, tira a sessão do mapa da pista antiga e a põe no da nova.
"""

import json
import os
import shutil
import sys
import tempfile
import tkinter as tk
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from gt7 import log, mapa, session as ses, tracks  # noqa: E402

ERRADA, CERTA = "Spa 24h Layout", "Circuit de Spa-Francorchamps"


class _Imediata:
    """threading.Thread que roda na hora (o teste não espera thread)."""

    def __init__(self, target=None, daemon=None, **_kw):
        self._alvo = target

    def start(self):
        self._alvo()


class CorrigirPista(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            tk.Tk().destroy()
        except tk.TclError as exc:
            raise unittest.SkipTest("sem display: %s" % exc)

    def setUp(self):
        import gt7_monitor as gm
        from test_estrategia import FOTO_MACIO, MACIO, _sessao
        self.gm = gm
        self.tmp = tempfile.mkdtemp()
        self.orig = (gm.CONFIG_PATH, gm.SESSION_DIR, ses.SESSION_DIR, log.DIR_LOGS,
                     tracks.PISTAS_USUARIO, tracks.CONHECIDAS, mapa.PASTA,
                     gm.messagebox.askyesno, gm.messagebox.showinfo,
                     gm.messagebox.showwarning, gm.messagebox.showerror,
                     mapa.remover_sessao, mapa.existe, gm.threading.Thread)
        cfg = os.path.join(self.tmp, "cfg.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"ip": "192.168.0.10"}, fh)
        gm.CONFIG_PATH = cfg
        gm.SESSION_DIR = ses.SESSION_DIR = self.tmp
        log.DIR_LOGS = os.path.join(self.tmp, "logs")
        tracks.PISTAS_USUARIO = os.path.join(self.tmp, "pu.json")
        tracks.CONHECIDAS = os.path.join(self.tmp, "pc.json")
        mapa.PASTA = os.path.join(self.tmp, "mapas")
        self.perguntas, self.avisos, self.tiradas = [], [], []
        self.resposta = True
        gm.messagebox.askyesno = lambda t, m, **k: (self.perguntas.append(m),
                                                    self.resposta)[1]
        for nome in ("showinfo", "showwarning", "showerror"):
            setattr(gm.messagebox, nome,
                    lambda t, m, _n=nome, **k: self.avisos.append((_n, m)))
        mapa.remover_sessao = lambda pista, chave: self.tiradas.append((pista, chave))
        mapa.existe = lambda pista: True
        gm.threading.Thread = _Imediata
        self.app = gm.App()
        self.app.withdraw()
        self.aprendidas = []
        self.app._aprender_pista = lambda s, avisar=False: self.aprendidas.append(s.pista)
        s = _sessao(MACIO, FOTO_MACIO, pista=ERRADA)
        self.caminho = ses.salvar(s, os.path.join(self.tmp, "spa.db"))
        self.app.sessao = ses.carregar(self.caminho)

    def tearDown(self):
        for ident in self.app.tk.splitlist(self.app.tk.call("after", "info")):
            try:
                self.app.after_cancel(ident)
            except tk.TclError:
                pass
        self.app.destroy()
        (self.gm.CONFIG_PATH, self.gm.SESSION_DIR, ses.SESSION_DIR, log.DIR_LOGS,
         tracks.PISTAS_USUARIO, tracks.CONHECIDAS, mapa.PASTA,
         self.gm.messagebox.askyesno, self.gm.messagebox.showinfo,
         self.gm.messagebox.showwarning, self.gm.messagebox.showerror,
         mapa.remover_sessao, mapa.existe, self.gm.threading.Thread) = self.orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_grava_no_arquivo_e_troca_o_mapa(self):
        chave = mapa.chave_sessao(self.app.sessao)
        self.app.var_pista.set(CERTA)
        self.assertTrue(self.app._corrigir_pista())
        self.assertIn(ERRADA, self.perguntas[0])
        self.assertIn(CERTA, self.perguntas[0])
        # gravado no arquivo, não só na memória
        self.assertEqual(ses.carregar(self.caminho).pista, CERTA)
        self.assertEqual(self.app.sessao.pista, CERTA)
        self.assertEqual(self.tiradas, [(ERRADA, chave)])
        self.assertEqual(self.aprendidas, [CERTA])
        listada = [x for x in ses.listar_sessoes() if x["caminho"] == self.caminho]
        self.assertEqual(listada[0]["pista"], CERTA)

    def test_nome_digitado_vira_o_da_lista(self):
        self.app.var_pista.set("  circuit de spa-francorchamps ")
        self.assertTrue(self.app._corrigir_pista())
        self.assertEqual(ses.carregar(self.caminho).pista, CERTA)

    def test_piloto_desistiu_nada_muda(self):
        self.resposta = False
        self.app.var_pista.set(CERTA)
        self.assertFalse(self.app._corrigir_pista())
        self.assertEqual(ses.carregar(self.caminho).pista, ERRADA)
        self.assertEqual(self.tiradas, [])

    def test_mesmo_nome_explica(self):
        self.app.var_pista.set(ERRADA)
        self.assertFalse(self.app._corrigir_pista())
        self.assertEqual(self.perguntas, [])
        self.assertIn("já está gravada", self.avisos[-1][1])

    def test_pista_fora_da_lista_manda_para_nova_pista(self):
        self.app.var_pista.set("Pista Que Não Existe")
        self.assertFalse(self.app._corrigir_pista())
        self.assertIn("Nova pista", self.avisos[-1][1])
        self.assertEqual(ses.carregar(self.caminho).pista, ERRADA)

    def test_sem_sessao_gravada_explica(self):
        self.app.sessao = None
        self.app.var_pista.set(CERTA)
        self.assertFalse(self.app._corrigir_pista())
        self.assertIn("Abrir sessão salva", self.avisos[-1][1])

    def test_falha_ao_gravar_avisa(self):
        self.app.var_pista.set(CERTA)
        os.remove(self.caminho)                 # o arquivo sumiu
        os.makedirs(self.caminho)               # e no lugar há uma pasta
        self.assertFalse(self.app._corrigir_pista())
        self.assertEqual(self.avisos[-1][0], "showerror")
        self.assertEqual(self.app.sessao.pista, ERRADA)


if __name__ == "__main__":
    unittest.main()

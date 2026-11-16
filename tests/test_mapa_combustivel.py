"""Mapa de combustível na estratégia (0.16.0).

O pacote não diz o mapa de combustível. O piloto marca o de cada stint em
"Pneus / stints..." (um para a sessão inteira preenche todos), e a
estratégia passa a escolher, para cada stint, o pneu E o mapa: o mapa muda o
ritmo e o consumo, e às vezes um mapa mais econômico poupa uma parada. O
"consumo na prova" digitado da 0.15.0 saiu: o consumo depende da tocada e do
mapa, então vem do treino.

Sem mapa marcado é o mapa 1, o padrão do jogo: as sessões de antes continuam
dando a mesma conta, com os mesmos nomes.
"""

import csv
import json
import os
import random
import shutil
import sqlite3
import sys
import tempfile
import tkinter as tk
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, AQUI)
sys.path.insert(0, os.path.dirname(AQUI))

from gt7 import analysis as an, estrategia as est, log, session as ses, tracks  # noqa: E402
from test_estrategia import (DURO, FOTO_MACIO, MACIO, MEDIO, _corrida_das_fotos,  # noqa: E402
                             _modelos_das_fotos, _sessao)


def _com_mapa(nome, base, consumo, mapa, n=10, semente=1, tanque=100.0):
    """Um stint de treino no mapa `mapa`, ritmo quase constante."""
    r = random.Random(semente)
    s = _sessao(nome, [base + r.gauss(0, 0.04) for _ in range(n)],
                tanque=tanque, consumo=consumo)
    for v in s.voltas:
        v.mapa = mapa
    return s


class Gravacao(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.orig = (ses.SESSION_DIR, log.DIR_LOGS)
        ses.SESSION_DIR = self.tmp
        log.DIR_LOGS = os.path.join(self.tmp, "logs")

    def tearDown(self):
        ses.SESSION_DIR, log.DIR_LOGS = self.orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_vai_e_volta_do_arquivo(self):
        s = _com_mapa(MACIO, 86.0, 3.0, 3, n=4)
        s.voltas[0].mapa = None
        caminho = ses.salvar(s, os.path.join(self.tmp, "a.db"))
        lida = ses.carregar(caminho)
        self.assertEqual([v.mapa for v in lida.voltas], [None, 3, 3, 3])

    def test_arquivo_antigo_abre_e_ganha_a_coluna_ao_marcar(self):
        s = _sessao(MACIO, FOTO_MACIO)
        caminho = ses.salvar(s, os.path.join(self.tmp, "antigo.db"))
        con = sqlite3.connect(caminho)           # como gravava a 0.15.0
        con.execute("CREATE TABLE v2 AS SELECT id, numero, tempo_ms, incluida, "
                    "parcial, flags, nota, pneu FROM volta")
        con.execute("DROP TABLE volta")
        con.execute("ALTER TABLE v2 RENAME TO volta")
        con.commit()
        con.close()
        lida = ses.carregar(caminho)
        self.assertTrue(all(v.mapa is None for v in lida.voltas))
        self.assertEqual(lida.voltas[0].pneu, MACIO)
        for v in lida.voltas:
            v.mapa = 2
        ses.atualizar_voltas(caminho, lida.voltas)     # ALTER TABLE
        self.assertEqual({v.mapa for v in ses.carregar(caminho).voltas}, {2})

    def test_csv_traz_o_mapa(self):
        s = _com_mapa(MACIO, 86.0, 3.0, 4, n=2)
        destino = os.path.join(self.tmp, "x.csv")
        ses.exportar_csv(s, destino)
        with open(destino, encoding="utf-8") as fh:
            linhas = list(csv.reader(fh, delimiter=";"))
        i = linhas[0].index("mapa_combustivel")
        self.assertEqual(linhas[1][i], "4")


class ModelosPorMapa(unittest.TestCase):

    def test_stint_traz_o_mapa(self):
        st = an.segmentar_stints(_com_mapa(MACIO, 86.0, 3.0, 3))
        self.assertEqual(st[0]["mapa"], 3)
        self.assertIsNone(an.segmentar_stints(_sessao(MACIO, FOTO_MACIO))[0]["mapa"])

    def test_sem_mapa_e_o_mapa_1_com_o_nome_de_sempre(self):
        m = _modelos_das_fotos()
        self.assertEqual(sorted(m), sorted([MACIO, MEDIO]))
        self.assertEqual(m[MACIO]["mapa"], 1)
        self.assertEqual(m[MACIO]["composto"], MACIO)
        um = est.modelos_das_sessoes([_com_mapa(MACIO, 86.0, 3.0, 1)], forma="constante")
        self.assertEqual(list(um), [MACIO])

    def test_mesmo_pneu_em_dois_mapas_sao_duas_opcoes(self):
        m = est.modelos_das_sessoes([_com_mapa(MACIO, 86.0, 4.0, 1),
                                     _com_mapa(MACIO, 86.6, 3.2, 3, semente=2)],
                                    forma="constante")
        self.assertEqual(sorted(m), [MACIO, MACIO + " · mapa 3"])
        m3 = m[MACIO + " · mapa 3"]
        self.assertEqual((m3["composto"], m3["mapa"]), (MACIO, 3))
        self.assertAlmostEqual(m3["consumo_l_volta"], 3.2, places=6)
        self.assertAlmostEqual(m3["media_s"] - m[MACIO]["media_s"], 0.6, delta=0.05)
        # a curva pedida para o pneu vale nos dois mapas
        f = est.modelos_das_sessoes([_com_mapa(MACIO, 86.0, 4.0, 1),
                                     _com_mapa(MACIO, 86.6, 3.2, 3, semente=2)],
                                    formas={MACIO: "constante"})
        self.assertEqual({x["forma_pedida"] for x in f.values()}, {"constante"})

    def test_cobertura_do_treino_por_mapa(self):
        dg = est.diagnostico_treino([_com_mapa(MACIO, 86.0, 4.0, 1),
                                     _com_mapa(MACIO, 86.6, 3.2, 3, semente=2)])
        self.assertEqual([c["composto"] for c in dg["compostos"]],
                         [MACIO, MACIO + " · mapa 3"])


def _treino_tres_pneus():
    """Macio nos mapas 1 e 3; médio e duro só no 1."""
    return est.modelos_das_sessoes(
        [_com_mapa(MACIO, 86.0, 4.0, 1), _com_mapa(MACIO, 86.5, 3.2, 3, semente=2),
         _com_mapa(MEDIO, 87.0, 3.6, None, semente=3),
         _com_mapa(DURO, 88.0, 3.0, 1, semente=4)], forma="constante")


class EfeitoDoMapa(unittest.TestCase):

    def test_efeito_medido_no_pneu_dos_dois_mapas(self):
        e = est.efeitos_dos_mapas(_treino_tres_pneus())
        self.assertEqual(list(e), [(1, 3)])
        self.assertAlmostEqual(e[(1, 3)]["dt_s"], 0.5, delta=0.05)
        self.assertAlmostEqual(e[(1, 3)]["consumo_x"], 0.8, places=6)
        self.assertEqual(e[(1, 3)]["pneus"], [MACIO])

    def test_os_outros_pneus_ganham_o_mapa_estimado(self):
        base = _treino_tres_pneus()
        m = est.com_mapas_derivados(base)
        medio3 = m[MEDIO + " · mapa 3"]
        self.assertTrue(medio3["derivado"])
        self.assertEqual(medio3["derivado"]["de"], MEDIO)
        self.assertAlmostEqual(medio3["media_s"] - base[MEDIO]["media_s"],
                               medio3["derivado"]["dt_s"], places=9)
        self.assertAlmostEqual(medio3["consumo_l_volta"], 3.6 * 0.8, places=6)
        self.assertIn(DURO + " · mapa 3", m)
        # quem foi treinado não é trocado por estimativa
        self.assertNotIn("derivado", m[MACIO + " · mapa 3"])
        self.assertEqual(len(m), len(base) + 2)

    def test_sem_dois_mapas_no_mesmo_pneu_nada_e_estimado(self):
        m = est.modelos_das_sessoes([_com_mapa(MACIO, 86.0, 4.0, 1),
                                     _com_mapa(MEDIO, 87.0, 3.2, 3, semente=2)],
                                    forma="constante")
        self.assertEqual(est.com_mapas_derivados(m), m)

    def test_pneu_digitado_tambem_ganha_o_mapa(self):
        m = dict(_treino_tres_pneus())
        m["Racing Medium"] = est.modelo_manual("Racing Medium", 87.2, 3.5, 0.1)
        d = est.com_mapas_derivados(m)
        self.assertAlmostEqual(d[MEDIO + " · mapa 3"]["consumo_l_volta"], 3.5 * 0.8)


def _corrida_economia(perda_pit_s, voltas=30, **kw):
    return est.Corrida(voltas, perda_pit_s=perda_pit_s, variacao_pit_s=0.0,
                       tanque_l=100.0, **kw)


class ConsumoEscolheOMapa(unittest.TestCase):
    """30 voltas, tanque de 100 L. Macio no mapa 1: 86,0 s e 4,0 L/volta —
    precisa de uma parada. No mapa 3: 86,5 s e 3,2 L/volta — faz a prova
    inteira. Parada cara, vale economizar; parada barata, vale o mapa 1."""

    @classmethod
    def setUpClass(cls):
        cls.m = est.modelos_das_sessoes([_com_mapa(MACIO, 86.0, 4.0, 1),
                                         _com_mapa(MACIO, 86.5, 3.2, 3, semente=2)],
                                        forma="constante")

    def test_parada_cara_economiza_combustivel(self):
        res = est.avaliar(_corrida_economia(30.0), self.m, n_mc=200)
        self.assertEqual(res["melhor"]["stints"], [(MACIO + " · mapa 3", 30)])
        self.assertEqual(res["melhor"]["paradas"], 0)

    def test_parada_barata_anda_no_mapa_1(self):
        res = est.avaliar(_corrida_economia(5.0), self.m, n_mc=200)
        self.assertEqual({c for c, _n in res["melhor"]["stints"]}, {MACIO})
        self.assertEqual(res["melhor"]["paradas"], 1)

    def test_descricao_diz_o_mapa_de_cada_stint(self):
        e = {"stints": [(MACIO, 12), (MACIO + " · mapa 3", 18)]}
        self.assertEqual(est.descrever(e),
                         "12 Racing Soft · mapa 1 → 18 Racing Soft · mapa 3")
        self.assertEqual(est.descrever({"stints": [(MACIO, 12), (MACIO, 18)]}),
                         "12 Racing Soft → 18 Racing Soft")

    def test_estimado_na_vencedora_e_explicado(self):
        m = est.com_mapas_derivados(est.modelos_das_sessoes(
            [_com_mapa(MEDIO, 86.0, 4.0, 1), _com_mapa(MEDIO, 86.5, 3.2, 3, semente=2),
             _com_mapa(MACIO, 85.5, 4.2, 1, semente=3)], forma="constante"))
        c = _corrida_economia(40.0, compostos_obrigatorios=[MACIO], paradas_min=0)
        res = est.avaliar(c, m, n_mc=100)
        usados = [x for x, _n in res["melhor"]["stints"]]
        if MACIO + " · mapa 3" in usados:
            self.assertTrue(any("não foi treinado" in n_ for n_ in res["notas"]))

    def test_treino_num_mapa_so_sugere_outro(self):
        m = est.modelos_das_sessoes([_com_mapa(MACIO, 86.0, 4.0, 1)], forma="constante")
        res = est.avaliar(_corrida_economia(30.0), m, n_mc=50)
        self.assertEqual(res["melhor"]["paradas"], 1)
        self.assertTrue(any("Todo o treino foi no mapa de combustível 1" in n_
                            for n_ in res["notas"]))


class RegrasPorPneu(unittest.TestCase):

    def setUp(self):
        self.m = est.com_mapas_derivados(_treino_tres_pneus())

    def test_dureza(self):
        self.assertEqual(est.dureza("Racing Medium"), "Médio")
        self.assertEqual(est.dureza("Sports Hard"), "Duro")
        self.assertEqual(est.dureza("Comfort Soft"), "Macio")
        self.assertEqual(est.dureza("Heavy Wet"), "Chuva")
        self.assertEqual(est.dureza("Intermediate"), "Intermediário")

    def test_obrigatorio_vale_em_qualquer_mapa(self):
        self.assertTrue(est.cumpre(self.m, MEDIO + " · mapa 3", "Médio"))
        self.assertTrue(est.cumpre(self.m, MEDIO + " · mapa 3", MEDIO))
        self.assertFalse(est.cumpre(self.m, MACIO, "Médio"))
        c = _corrida_economia(30.0, compostos_obrigatorios=["Médio"])
        res = est.avaliar(c, self.m, n_mc=50)
        self.assertTrue(any(est.composto_de(self.m, x) == MEDIO
                            for x, _n in res["melhor"]["stints"]))

    def test_obrigatorio_fora_dos_permitidos_explica(self):
        c = _corrida_economia(30.0, compostos_obrigatorios=["Duro"],
                              compostos_disponiveis=[MACIO, MEDIO])
        res = est.avaliar(c, self.m, n_mc=50)
        self.assertIn("Duro", res["erro"])
        self.assertIn("permitidos", res["erro"])

    def test_vida_e_queda_do_pneu_valem_em_todos_os_mapas(self):
        c = _corrida_economia(30.0, vida_pneu={MACIO: 8}, queda_pneu={MACIO: (2, 0.5)})
        tetos = est._tetos_por_composto(c, self.m, list(self.m), 30)
        self.assertEqual(tetos[MACIO], 8)
        self.assertEqual(tetos[MACIO + " · mapa 3"], 8)
        a = est.tempo_determinista({"stints": [(MACIO + " · mapa 3", 5)]}, c, self.m)
        b = est.tempo_determinista({"stints": [(MACIO + " · mapa 3", 5)]},
                                   _corrida_economia(30.0), self.m)
        self.assertAlmostEqual(a["tempo_s"] - b["tempo_s"], 0.5 * (1 + 2 + 3 + 4))

    def test_conta_das_fotos_nao_mudou(self):
        a = est.tempo_determinista({"stints": [(MACIO, 13), (MACIO, 14)]},
                                   _corrida_das_fotos(), _modelos_das_fotos())
        self.assertAlmostEqual(a["tempo_s"], 2379.921, places=2)


class DialogoDeStints(unittest.TestCase):
    """O mapa marcado em "Pneus / stints..." chega às voltas e ao arquivo."""

    @classmethod
    def setUpClass(cls):
        try:
            tk.Tk().destroy()
        except tk.TclError as exc:
            raise unittest.SkipTest("sem display: %s" % exc)

    def setUp(self):
        import gt7_monitor as gm
        self.gm = gm
        self.tmp = tempfile.mkdtemp()
        self.orig = (gm.CONFIG_PATH, gm.SESSION_DIR, ses.SESSION_DIR, log.DIR_LOGS,
                     tracks.PISTAS_USUARIO, an.ARQ_ADERENCIA)
        cfg = os.path.join(self.tmp, "cfg.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"ip": "192.168.0.10"}, fh)
        gm.CONFIG_PATH = cfg
        gm.SESSION_DIR = ses.SESSION_DIR = self.tmp
        log.DIR_LOGS = os.path.join(self.tmp, "logs")
        tracks.PISTAS_USUARIO = os.path.join(self.tmp, "pu.json")
        an.ARQ_ADERENCIA = os.path.join(self.tmp, "aderencia.json")
        # caixa de mensagem esperaria um clique para sempre: falha na hora
        self.caixas_orig = (gm.messagebox.showinfo, gm.messagebox.showwarning,
                            gm.messagebox.showerror, gm.messagebox.askyesno)

        def nao_espera(*a, **_k):
            raise AssertionError("caixa de mensagem inesperada: %r" % (a,))
        (gm.messagebox.showinfo, gm.messagebox.showwarning,
         gm.messagebox.showerror, gm.messagebox.askyesno) = (nao_espera,) * 4
        self.app = gm.App()
        self.app.withdraw()
        s = _sessao(MACIO, FOTO_MACIO + FOTO_MACIO, pista="Teste")
        # gravada (tem arquivo e id por volta) e usada como está: relida, as
        # voltas sintéticas (80 amostras) viram "gravação incompleta"
        self.caminho = ses.salvar(s, os.path.join(self.tmp, "s.db"))
        self.app.sessao = s

    def tearDown(self):
        for ident in self.app.tk.splitlist(self.app.tk.call("after", "info")):
            try:
                self.app.after_cancel(ident)
            except tk.TclError:
                pass
        self.app.destroy()
        (self.gm.CONFIG_PATH, self.gm.SESSION_DIR, ses.SESSION_DIR, log.DIR_LOGS,
         tracks.PISTAS_USUARIO, an.ARQ_ADERENCIA) = self.orig
        (self.gm.messagebox.showinfo, self.gm.messagebox.showwarning,
         self.gm.messagebox.showerror, self.gm.messagebox.askyesno) = self.caixas_orig
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _todos(w):
        for f in w.winfo_children():
            yield f
            yield from DialogoDeStints._todos(f)

    def test_mapa_da_sessao_preenche_os_stints_e_grava(self):
        self.app._abrir_stints()
        jan = [w for w in self.app.winfo_children() if isinstance(w, tk.Toplevel)][-1]
        caixas = [w for w in self._todos(jan) if w.winfo_class() == "TCombobox"
                  and tuple(w.cget("values")) == tuple(ses.MAPAS_COMBUSTIVEL)]
        self.assertGreaterEqual(len(caixas), 2)      # a da sessão e a do stint
        caixas[0].set("4")
        caixas[0].event_generate("<<ComboboxSelected>>")
        self.app.update()
        self.assertEqual(caixas[1].get(), "4")
        aplicar = next(w for w in self._todos(jan) if w.winfo_class() == "TButton"
                       and w.cget("text") == "Aplicar")
        aplicar.invoke()
        boas = [v for v in self.app.sessao.voltas if v.pneu]
        self.assertTrue(boas)
        self.assertEqual({v.mapa for v in boas}, {4})
        self.assertEqual({v.mapa for v in ses.carregar(self.caminho).voltas if v.pneu},
                         {4})
        jan.destroy()


if __name__ == "__main__":
    unittest.main()

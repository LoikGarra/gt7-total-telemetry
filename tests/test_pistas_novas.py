"""Pista que não está na lista (lançada depois da base): o piloto dá o nome,
uma volta inteira vira o traçado, e daí em diante ela é reconhecida pela
posição como as da base (0.13.0).

A pista nova de teste é uma elipse com uma ondulação, ~2,6 km, longe de
todas as pistas do jogo (centro em 40 km, 40 km). Tudo grava em pasta
temporária: `dados/pistas_usuario.json` e `dados/pistas_conhecidas.json` de
verdade não são tocados.
"""

import math
import os
import shutil
import sys
import tempfile
import types
import unittest

AQUI = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(AQUI))

from gt7 import mapa, session as ses, tracks  # noqa: E402
from gt7.session import CHANNEL_IDX as I, CHANNEL_NAMES, Lap, Session  # noqa: E402

CENTRO = (40000.0, 40000.0)
NOVA = "Pista Nova de Teste"
SUGO = "Sugo International Racing Course"
ATLANTA = "Michelin Raceway Road Atlanta"


def _volta_de(pontos, numero=1, parcial=False):
    """Uma volta que passa pelos pontos (fechada: da linha à linha)."""
    v = Lap(numero, parcial=parcial)
    vazio = [0] * len(CHANNEL_NAMES)
    dist = 0.0
    for i, (x, z) in enumerate(pontos):
        if i:
            dist += math.dist(pontos[i - 1], (x, z))
        a = list(vazio)
        a[I["t_ms"]] = int(i * 1000 / 60)
        # o relógio bate com o packet_id: senão, ao abrir a sessão salva, a
        # carga "conserta" o tempo e marca a volta como incompleta
        a[I["packet_id"]] = numero * 100000 + i
        a[I["dist_m"]] = dist
        a[I["pos_x"]], a[I["pos_z"]] = x, z
        a[I["speed_kmh"]] = 200.0
        a[I["fuel"]] = 50.0
        for roda in ("fl", "fr", "rl", "rr"):
            a[I["tyre_temp_" + roda]] = 80.0
        a[I["surface"]] = "TTTT"
        v.amostras.append(tuple(a))
    v.tempo_ms = int(len(pontos) * 1000 / 60)
    return v


def _pontos_nova(desvio=0.0, centro=CENTRO, n=2800):
    return [(centro[0] + (500 + desvio) * math.cos(t) + 60 * math.cos(3 * t),
             centro[1] + (300 + desvio) * math.sin(t))
            for t in (2 * math.pi * i / n for i in range(n))]


def _voltas_nova(desvios=(0.0, 4.0, -4.0)):
    return [_volta_de(_pontos_nova(d), numero=i + 1)
            for i, d in enumerate(desvios)]


def _pontos_base(nome, ruido=0.0):
    """Uma volta sobre as células de um traçado da base (centro da célula),
    um ponto a cada ~2 m."""
    import random
    r = random.Random(3)
    t = next(t for t in tracks.tracados() if t["nome"] == nome)
    seq = list(t["seq"]) + [t["seq"][0]]
    pts = []
    for (x0, z0), (x1, z1) in zip(seq, seq[1:]):
        for k in range(8):
            pts.append((x0 + 8 + (x1 - x0) * k / 8.0 + r.uniform(-ruido, ruido),
                        z0 + 8 + (z1 - z0) * k / 8.0 + r.uniform(-ruido, ruido)))
    return pts


class _Isolado(unittest.TestCase):
    """Pistas novas, pistas conhecidas e sessões numa pasta temporária."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._orig = (tracks.PISTAS_USUARIO, tracks.CONHECIDAS, ses.SESSION_DIR)
        tracks.PISTAS_USUARIO = os.path.join(self.tmp, "pistas_usuario.json")
        tracks.CONHECIDAS = os.path.join(self.tmp, "pistas_conhecidas.json")
        ses.SESSION_DIR = os.path.join(self.tmp, "sessoes")
        os.makedirs(ses.SESSION_DIR)
        tracks._usuario_cache = (None, [])

    def tearDown(self):
        tracks.PISTAS_USUARIO, tracks.CONHECIDAS, ses.SESSION_DIR = self._orig
        tracks._usuario_cache = (None, [])
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _caminhos(voltas):
        from gt7 import analysis as an
        return [an.tracado(v, passo=2) for v in voltas]


@unittest.skipUnless(tracks.tracados(), "sem dados/tracados_gt_telemetry.json")
class PistasNovas(_Isolado):

    def test_fora_da_base_nao_e_reconhecida_ate_ser_adicionada(self):
        caminhos = self._caminhos(_voltas_nova())
        self.assertEqual(tracks.identificar_por_posicao(caminhos), [])
        tracks.adicionar_pista(NOVA, caminhos[0], comprimento_m=2600)
        r = tracks.identificar_por_posicao(caminhos)
        self.assertEqual(r[0]["nome_catalogo"], NOVA)
        self.assertTrue(r[0]["aceito"])
        self.assertTrue(r[0]["usuario"])

    def test_sessao_seguinte_com_outro_tracado_continua_reconhecida(self):
        # o traçado saiu de uma volta pelo meio; as próximas passam 5 m para
        # dentro e para fora (rente às bordas, como no "Mapear limites")
        tracks.adicionar_pista(NOVA, _pontos_nova(), comprimento_m=2600)
        r = tracks.identificar_por_posicao(
            self._caminhos(_voltas_nova((5.0, -5.0))))
        self.assertEqual(r[0]["nome"], NOVA)
        self.assertTrue(r[0]["aceito"])
        self.assertGreater(r[0]["sentido"], 0.9)

    def test_ao_contrario_nao_e_aceita(self):
        tracks.adicionar_pista(NOVA, _pontos_nova(), comprimento_m=2600)
        r = tracks.identificar_por_posicao([_pontos_nova()[::-1]])
        self.assertEqual(r[0]["nome"], NOVA)
        self.assertFalse(r[0]["aceito"])

    def test_so_o_nome_entra_na_lista_sem_reconhecer(self):
        tracks.adicionar_pista(NOVA)
        self.assertIn(NOVA, tracks.nomes())
        self.assertTrue(tracks.sem_tracado(NOVA))
        self.assertIsNone(tracks.tracado_de(NOVA))
        self.assertEqual(
            tracks.identificar_por_posicao(self._caminhos(_voltas_nova())), [])

    def test_nome_da_base_nao_vira_pista_nova(self):
        for nome in ("Suzuka Circuit", "sugo international racing course", "  "):
            with self.assertRaises(ValueError):
                tracks.adicionar_pista(nome)
        self.assertEqual(tracks.pistas_usuario(), {})

    def test_sugo_esta_na_lista_e_o_nome_curto_acha_ela(self):
        # está nos traçados da base mas não no course.csv: não aparecia no
        # campo Pista, embora fosse reconhecida pela posição
        self.assertIn(SUGO, tracks.nomes())
        self.assertEqual(tracks.parecidas("SUGO"), [SUGO])
        self.assertIsNone(tracks.na_lista("SUGO"))
        r = tracks.identificar_por_posicao([_pontos_base(SUGO, ruido=4.0)])
        self.assertEqual(r[0]["nome"], SUGO)
        self.assertTrue(r[0]["aceito"])

    def test_lista_sem_nomes_repetidos(self):
        tracks.adicionar_pista(NOVA)
        n = tracks.nomes()
        self.assertEqual(len(n), len({tracks.normalizar_nome(x) for x in n}))
        self.assertEqual(n, sorted(n))
        self.assertEqual(len(n), 122 + 1 + 1)        # catálogo, Sugo, a nova

    def test_pistas_da_base_continuam_reconhecidas(self):
        tracks.adicionar_pista(NOVA, _pontos_nova(), comprimento_m=2600)
        r = tracks.identificar_por_posicao([_pontos_base(ATLANTA, ruido=6.0)])
        self.assertEqual(r[0]["nome"], ATLANTA)
        self.assertTrue(r[0]["aceito"])

    def test_celulas_sem_vaivem(self):
        # anda na divisa de duas células (x = 16), indo e vindo entre elas
        pts = [(16 + (0.5 if i % 2 else -0.5), 2.0 * i) for i in range(400)]
        cel = tracks.celulas_da_volta(pts)
        for a, b, c in zip(cel, cel[1:], cel[2:]):
            self.assertNotEqual(a, c)
        for a, b in zip(cel, cel[1:]):
            self.assertLessEqual(max(abs(a[0] - b[0]), abs(a[1] - b[1])), 32)

    def test_volta_fechada_nao_repete_a_largada_no_fim(self):
        cel = tracks.celulas_da_volta(_pontos_nova() + _pontos_nova()[:5])
        self.assertNotEqual(cel[-1], cel[0])

    def test_ja_tem_tracado_so_troca_com_substituir(self):
        tracks.adicionar_pista(NOVA, _pontos_nova(), comprimento_m=2600)
        with self.assertRaises(ValueError):
            tracks.adicionar_pista(NOVA, _pontos_nova(10.0), comprimento_m=2650)
        p = tracks.adicionar_pista("pista nova de TESTE", _pontos_nova(10.0),
                                   comprimento_m=2650, substituir=True)
        self.assertEqual(p["nome"], NOVA)              # a mesma, pelo nome
        self.assertEqual(list(tracks.pistas_usuario()), [NOVA])
        self.assertEqual(tracks.pistas_usuario()[NOVA]["comprimento"], 2650)

    def test_volta_curta_nao_vira_tracado(self):
        with self.assertRaises(ValueError):
            tracks.adicionar_pista(NOVA, [(0.0, 0.0), (20.0, 0.0), (40.0, 0.0)])

    def test_remover_guarda_o_tracado_em_removidas(self):
        import json
        tracks.adicionar_pista(NOVA, _pontos_nova(), comprimento_m=2600)
        self.assertTrue(tracks.remover_pista(NOVA))
        self.assertNotIn(NOVA, tracks.nomes())
        self.assertIsNone(tracks.tracado_de(NOVA))
        with open(tracks.PISTAS_USUARIO, encoding="utf-8") as fh:
            d = json.load(fh)
        self.assertTrue(d["removidas"][NOVA]["celulas"])
        self.assertIn("removida_em", d["removidas"][NOVA])
        self.assertFalse(tracks.remover_pista(NOVA))

    def test_arquivo_ilegivel_nao_e_sobrescrito(self):
        with open(tracks.PISTAS_USUARIO, "w", encoding="utf-8") as fh:
            fh.write("{ isto não é JSON")
        with self.assertLogs("gt7.pistas", level="ERROR"):
            with self.assertRaises(OSError):
                tracks.adicionar_pista(NOVA)
        with open(tracks.PISTAS_USUARIO, encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "{ isto não é JSON")
        with self.assertLogs("gt7.pistas", level="ERROR"):
            self.assertEqual(tracks.pistas_usuario(), {})   # lê vazio, sem quebrar

    def test_falha_ao_gravar_sobe_e_vai_para_o_log(self):
        # a pasta do arquivo é um arquivo: não dá para gravar
        bloqueio = os.path.join(self.tmp, "bloqueio")
        with open(bloqueio, "w") as fh:
            fh.write("x")
        tracks.PISTAS_USUARIO = os.path.join(bloqueio, "pistas_usuario.json")
        with self.assertLogs("gt7.pistas", level="ERROR"):
            with self.assertRaises(OSError):
                tracks.adicionar_pista(NOVA)

    def test_mapa_confere_a_sessao_contra_o_tracado_da_pista_nova(self):
        tracks.adicionar_pista(NOVA, _pontos_nova(), comprimento_m=2600)
        self.assertGreater(mapa._no_tracado_conhecido(NOVA, _pontos_nova(5.0)), 0.95)
        self.assertLess(mapa._no_tracado_conhecido(
            NOVA, _pontos_nova(centro=(41000.0, 40000.0))), 0.2)
        self.assertIsNone(mapa._no_tracado_conhecido("Pista Sem Traçado", _pontos_nova()))


class NomeDoArquivo(unittest.TestCase):

    def test_nome_de_pista_vira_nome_de_arquivo_valido(self):
        from datetime import datetime
        s = Session(pista="Willow Springs International Raceway: Horse Thief Mile")
        s.criada_em = datetime(2026, 11, 9, 10, 0, 0)
        self.assertEqual(s.nome_padrao(), "willow_springs_international_raceway__"
                                          "horse_thief_mile_20261109_100000")
        s.pista = 'Pista/Nova? "A"'
        self.assertNotRegex(s.nome_padrao(), r'[<>:"/\\|?*]')
        s.pista = ""
        self.assertTrue(s.nome_padrao().startswith("sessao_"))


@unittest.skipUnless(tracks.tracados(), "sem dados/tracados_gt_telemetry.json")
class AoEncerrarASessao(_Isolado):
    """O que `App._detectar_pista` faz com a pista do campo, num monitor
    falso (só o que o método usa) e com as caixas de mensagem respondidas
    pelo teste."""

    def setUp(self):
        super().setUp()
        import gt7_monitor as gm
        self.gm = gm
        self.perguntas = []
        self.respostas = {}
        self._caixas = {f: getattr(gm.messagebox, f)
                        for f in ("askyesno", "showinfo", "showwarning", "showerror")}

        def perguntar(titulo, texto, **k):
            self.perguntas.append((titulo, texto))
            return self.respostas.get(titulo, False)
        gm.messagebox.askyesno = perguntar
        for f in ("showinfo", "showwarning", "showerror"):
            setattr(gm.messagebox, f,
                    lambda titulo, texto, **k: self.perguntas.append((titulo, texto)))

    def tearDown(self):
        for f, orig in self._caixas.items():
            setattr(self.gm.messagebox, f, orig)
        super().tearDown()

    def _monitor(self, campo=""):
        estado = {"pista": campo}
        status = []
        falso = types.SimpleNamespace(
            var_pista=types.SimpleNamespace(
                get=lambda: estado["pista"],
                set=lambda x: estado.__setitem__("pista", x)),
            lbl_status=types.SimpleNamespace(
                configure=lambda **k: status.append(k.get("text", ""))),
            status=status, estado=estado)
        for nome in ("_detectar_pista", "_conferir_pista_informada",
                     "_guardar_tracado", "_atualizar_nomes_pista"):
            setattr(falso, nome, types.MethodType(getattr(self.gm.App, nome), falso))
        return falso

    def _encerrar(self, campo, voltas):
        app = self._monitor(campo)
        s = Session(pista=campo)
        s.voltas = voltas
        app._detectar_pista(s)
        return app, s

    def _titulos(self):
        return [t for t, _ in self.perguntas]

    def test_nome_novo_digitado_vira_pista_nova_com_o_tracado(self):
        self.respostas["Pista nova"] = True
        app, s = self._encerrar(NOVA, _voltas_nova())
        self.assertEqual(self._titulos(), ["Pista nova"])
        self.assertEqual(s.pista, NOVA)
        self.assertIsNotNone(tracks.tracado_de(NOVA))
        self.assertIn("reconhecida sozinha", app.status[-1])

    def test_nome_novo_recusado_fica_so_na_sessao(self):
        app, s = self._encerrar(NOVA, _voltas_nova())
        self.assertEqual(self._titulos(), ["Pista nova"])
        self.assertEqual(s.pista, NOVA)
        self.assertEqual(tracks.pistas_usuario(), {})

    def test_pista_adicionada_antes_aprende_sem_perguntar(self):
        tracks.adicionar_pista(NOVA)                     # "Nova pista..." sem sessão
        app, s = self._encerrar(NOVA, _voltas_nova())
        self.assertEqual(self.perguntas, [])
        self.assertEqual(s.pista, NOVA)
        self.assertFalse(tracks.sem_tracado(NOVA))

    def test_sessao_seguinte_reconhece_sozinha(self):
        tracks.adicionar_pista(NOVA, _pontos_nova(), comprimento_m=2600)
        app, s = self._encerrar("", _voltas_nova((3.0, -3.0)))
        self.assertEqual(self.perguntas, [])
        self.assertEqual(s.pista, NOVA)
        self.assertEqual(app.estado["pista"], NOVA)
        self.assertIn("pela posição", app.status[-1])

    def test_campo_esquecido_com_a_pista_anterior(self):
        # foi para a pista nova com "Road Atlanta" ainda no campo: antes, a
        # sessão ficava com Road Atlanta e a assinatura dela era sobrescrita
        self.respostas["Pista diferente"] = True
        app, s = self._encerrar(ATLANTA, _voltas_nova())
        self.assertEqual(self._titulos()[0], "Pista diferente")
        self.assertIn("0%", self.perguntas[0][1])
        self.assertEqual(s.pista, "")
        self.assertEqual(app.estado["pista"], "")
        self.assertNotIn(ATLANTA, tracks._ler_conhecidas())
        # o palpite pelo catálogo, se vier, lembra da "Nova pista..."
        for titulo, texto in self.perguntas[1:]:
            self.assertIn("Nova pista...", texto)

    def test_campo_com_a_pista_anterior_mantida_se_o_piloto_quiser(self):
        app, s = self._encerrar(ATLANTA, _voltas_nova())
        self.assertEqual(self._titulos(), ["Pista diferente"])
        self.assertEqual(s.pista, ATLANTA)

    def test_nome_curto_de_pista_da_base_vira_o_nome_da_base(self):
        # adicionou "SUGO" sem saber que a base tem a Sugo
        tracks.adicionar_pista("SUGO")
        self.respostas["Pista diferente"] = True
        voltas = [_volta_de(_pontos_base(SUGO, ruido=r), numero=i + 1)
                  for i, r in enumerate((2.0, 5.0))]
        app, s = self._encerrar("SUGO", voltas)
        self.assertEqual(self._titulos(), ["Pista diferente"])
        self.assertEqual(s.pista, SUGO)
        self.assertEqual(app.estado["pista"], SUGO)
        self.assertNotIn("SUGO", tracks.pistas_usuario())     # foi para removidas

    def test_spa_com_o_campo_no_24h_pergunta(self):
        # 0.15.0: as sessões de Spa de 04/11 eram do traçado normal com o
        # campo em "Spa 24h"; o desempate pelo trecho próprio pega isso
        self.respostas["Pista diferente"] = True
        voltas = [_volta_de(_pontos_base("Circuit de Spa-Francorchamps", ruido=r),
                            numero=i + 1) for i, r in enumerate((2.0, 5.0))]
        app, s = self._encerrar("Spa 24h Layout", voltas)
        self.assertEqual(self._titulos(), ["Pista diferente"])
        self.assertEqual(s.pista, "Circuit de Spa-Francorchamps")

    def test_pista_da_base_certa_nao_pergunta_nada(self):
        voltas = [_volta_de(_pontos_base(ATLANTA, ruido=r), numero=i + 1)
                  for i, r in enumerate((2.0, 5.0))]
        app, s = self._encerrar(ATLANTA, voltas)
        self.assertEqual(self.perguntas, [])
        self.assertEqual(s.pista, ATLANTA)
        self.assertEqual(tracks.pistas_usuario(), {})


class JanelaNovaPista(_Isolado):
    """A janela "Nova pista..." no monitor de verdade."""

    @classmethod
    def setUpClass(cls):
        import tkinter as tk
        try:
            tk.Tk().destroy()
        except tk.TclError as exc:
            raise unittest.SkipTest("sem display: %s" % exc)

    def setUp(self):
        super().setUp()
        import json
        import gt7_monitor as gm
        from gt7 import log
        self.gm = gm
        self._orig_app = (gm.CONFIG_PATH, gm.SESSION_DIR, log.DIR_LOGS)
        cfg = os.path.join(self.tmp, "cfg.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"ip": "192.168.0.10", "pista": ""}, fh)
        gm.CONFIG_PATH = cfg
        gm.SESSION_DIR = ses.SESSION_DIR
        log.DIR_LOGS = os.path.join(self.tmp, "logs")
        self.avisos = []
        self._caixas = {f: getattr(gm.messagebox, f)
                        for f in ("askyesno", "showinfo", "showwarning", "showerror")}
        for f in self._caixas:
            setattr(gm.messagebox, f,
                    lambda *a, **k: self.avisos.append(a) or True)
        self.app = gm.App()
        self.aprendidas = []
        self.app._aprender_pista = lambda s, avisar=False: self.aprendidas.append(s)

    def tearDown(self):
        from gt7 import log
        import tkinter as tk
        for ident in self.app.tk.splitlist(self.app.tk.call("after", "info")):
            try:
                self.app.after_cancel(ident)
            except tk.TclError:
                pass
        self.app.destroy()
        for f, orig in self._caixas.items():
            setattr(self.gm.messagebox, f, orig)
        self.gm.CONFIG_PATH, self.gm.SESSION_DIR, log.DIR_LOGS = self._orig_app
        super().tearDown()

    def _janela(self):
        import tkinter as tk
        self.app._abrir_pistas_novas()
        self.app.update()
        jan = [w for w in self.app.winfo_children() if isinstance(w, tk.Toplevel)][-1]
        return jan

    @staticmethod
    def _widgets(raiz, classe):
        achados, pilha = [], [raiz]
        while pilha:
            w = pilha.pop()
            pilha.extend(w.winfo_children())
            if w.winfo_class() == classe:
                achados.append(w)
        return achados

    def _preencher_e_adicionar(self, jan, nome):
        campo = self._widgets(jan, "TEntry")[0]
        campo.delete(0, "end")
        campo.insert(0, nome)
        botao = next(b for b in self._widgets(jan, "TButton")
                     if b.cget("text") == "Adicionar")
        botao.invoke()
        self.app.update()

    def test_com_a_sessao_aberta_guarda_o_tracado_e_a_pista_da_sessao(self):
        s = Session()
        s.voltas = [_volta_de(_pontos_nova(), numero=0, parcial=True)] + _voltas_nova()
        caminho = ses.salvar(s)
        self.app.sessao = ses.carregar(caminho)
        jan = self._janela()
        self._preencher_e_adicionar(jan, NOVA)
        self.assertIsNotNone(tracks.tracado_de(NOVA))
        self.assertEqual(self.app.var_pista.get(), NOVA)
        self.assertIn(NOVA, self.app.cb_pista.cget("values"))
        self.assertEqual(ses.carregar(caminho).pista, NOVA)   # gravou no arquivo
        self.assertEqual(self.aprendidas, [self.app.sessao])  # soma ao mapa
        lista = self._widgets(jan, "Treeview")[0]
        self.assertEqual(list(lista.get_children()), [NOVA])

    def test_sem_sessao_guarda_so_o_nome(self):
        jan = self._janela()
        self._preencher_e_adicionar(jan, NOVA)
        self.assertTrue(tracks.sem_tracado(NOVA))
        self.assertEqual(self.app.var_pista.get(), NOVA)
        self.assertEqual(self.aprendidas, [])

    def test_nome_que_ja_esta_na_lista(self):
        jan = self._janela()
        self._preencher_e_adicionar(jan, "suzuka circuit")
        self.assertEqual(tracks.pistas_usuario(), {})
        self.assertIn("já está na lista", self.avisos[-1][1])


if __name__ == "__main__":
    unittest.main()

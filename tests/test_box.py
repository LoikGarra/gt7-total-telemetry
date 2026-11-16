"""Paradas nos boxes, voltas de entrada e marcações (corrida de 26/10/2026)."""

import os
import sys
import tkinter as tk
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gt7 import analysis as an, estrategia as est, session as ses  # noqa: E402
from gt7.session import CHANNEL_IDX as I, CHANNEL_NAMES, Lap, Session  # noqa: E402

N = 600          # amostras por volta (o detector só olha voltas com 60+)


def _volta(numero, tempo_s, vel, comb, temp=80.0):
    """Volta com perfis de velocidade e combustível dados por função de
    f = 0..1 (fração da volta)."""
    v = Lap(numero)
    v.tempo_ms = int(tempo_s * 1000)
    vazio = [0] * len(CHANNEL_NAMES)
    vazio[I["surface"]] = "TTTT"
    dist = 0.0
    for k in range(N):
        f = k / (N - 1.0)
        a = list(vazio)
        a[I["t_ms"]] = int(tempo_s * 1000 * f)
        a[I["speed_kmh"]] = vel(f)
        dist += vel(f) / 3.6 * tempo_s / N
        a[I["dist_m"]] = dist
        a[I["fuel"]] = comb(f)
        for r in ("fl", "fr", "rl", "rr"):
            a[I["tyre_temp_" + r]] = temp
        v.amostras.append(tuple(a))
    return v


def _corrida():
    """Voltas 1-5 normais; a 6 entra no box (termina a 50 km/h); a 7 para
    logo depois da linha e reabastece; 8-10 normais."""
    s = Session(pista="Teste")
    comb = [100.0]

    def normal(n):
        c0 = comb[0]
        comb[0] -= 6.0
        return _volta(n, 87.0, lambda f: 196.0, lambda f: c0 - 6.0 * f)

    for n in range(1, 6):
        s.voltas.append(normal(n))
    c0 = comb[0]
    comb[0] -= 6.0
    s.voltas.append(_volta(6, 89.0, lambda f: 196.0 if f < 0.95 else 50.0,
                           lambda f: c0 - 6.0 * f))
    c0 = comb[0]
    comb[0] = 80.0
    s.voltas.append(_volta(7, 118.0,
                           lambda f: 50.0 if f < 0.05 else 0.0 if f < 0.3 else 196.0,
                           lambda f: c0 if f < 0.1 else 80.0 if f >= 0.3 else
                           c0 + (80.0 - c0) * (f - 0.1) / 0.2))
    for n in range(8, 11):
        s.voltas.append(normal(n))
    return s


class Boxes(unittest.TestCase):

    def test_parada_e_entrada(self):
        achados = {(b["volta"], b["tipo"]) for b in an.detectar_boxes(_corrida())}
        self.assertIn((7, "parada"), achados)
        self.assertIn((6, "entrada"), achados)
        self.assertEqual(len(achados), 2)

    def test_so_o_trecho_lento_fica_marcado_como_tal(self):
        # "so_lento" deixa o monitor ignorar o trecho lento numa volta de
        # "Mapear limites"; reabastecer é box de verdade (0.12.1)
        achados = {b["volta"]: b for b in an.detectar_boxes(_corrida())}
        self.assertFalse(achados[7]["so_lento"])       # reabasteceu
        self.assertFalse(achados[6]["so_lento"])       # entrada dessa parada
        devagar = Session(pista="Teste")
        devagar.voltas = [_volta(1, 120.0, lambda f: 50.0, lambda f: 60.0 - 3 * f)]
        b = an.detectar_boxes(devagar)
        self.assertEqual(len(b), 1)
        self.assertTrue(b[0]["so_lento"])

    def test_entrada_nao_corta_o_stint(self):
        stints = an.segmentar_stints(_corrida())
        self.assertEqual([st["numeros"] for st in stints],
                         [[1, 2, 3, 4, 5, 6], [7, 8, 9, 10]])

    def test_deteccao_fica_no_cache_da_volta(self):
        s = _corrida()
        an.detectar_boxes(s)
        parada = s.voltas[6]
        self.assertIn("box", parada._cache_analise)
        # uma segunda chamada devolve o mesmo achado, sem recalcular
        self.assertIs(an.detectar_boxes(s)[0], parada._cache_analise["box"])

    def test_parada_logo_depois_da_linha_nao_e_largada(self):
        # a volta 7 começa a 50 km/h e para: é box, não largada
        s = _corrida()
        ses.marcar_largadas(s)
        self.assertNotIn("largada", s.voltas[6].flags)


class MarcacoesEModelo(unittest.TestCase):

    def test_volta_marcada_reincluida_fica_fora_do_modelo_do_pneu(self):
        s = _corrida()
        for v in s.voltas:
            v.pneu = "Racing Soft"
        s.voltas[6].flags = ["box"]            # a parada, 1:58
        s.voltas[6].incluida = True            # reincluída à mão
        m = est.modelos_da_sessao(s)["Racing Soft"]
        self.assertNotIn(118.0, m["voltas_s"])
        s.voltas[3].flags = ["trafego"]        # tráfego também não mede o pneu
        m = est.modelos_da_sessao(s)["Racing Soft"]
        # 1º stint sem a idade 3 (tráfego); 2º sem a idade 0 (a parada) —
        # e a idade continua contando as voltas que ficaram de fora
        self.assertEqual(m["idades"], [0.0, 1.0, 2.0, 4.0, 5.0, 1.0, 2.0, 3.0])

    def test_incluir_todas_respeita_as_marcacoes(self):
        import gt7_monitor
        s = _corrida()
        for v in s.voltas:
            v.incluida = False
        s.voltas[0].flags = ["largada"]
        s.voltas[5].flags = ["box"]
        s.voltas[5].incluida = True            # reincluída antes: volta ao padrão
        rotulo = {}
        falso = types.SimpleNamespace(
            sessao=s, lbl_sessao=types.SimpleNamespace(
                configure=lambda **k: rotulo.update(k)),
            _salvar_inclusao=lambda: None, _atualizar_lista_voltas=lambda: None,
            _atualizar_paineis=lambda: None)
        gt7_monitor.App._marcar_todas(falso, True)
        self.assertFalse(s.voltas[0].incluida)
        self.assertFalse(s.voltas[5].incluida)
        self.assertTrue(all(v.incluida for k, v in enumerate(s.voltas)
                            if k not in (0, 5)))
        self.assertIn("2 volta(s)", rotulo["text"])
        gt7_monitor.App._marcar_todas(falso, False)   # excluir todas, todas
        self.assertFalse(any(v.incluida for v in s.voltas))


class MenuDaVolta(unittest.TestCase):

    def test_rotulo_diz_se_marca_ou_desmarca(self):
        import gt7_monitor
        try:
            raiz = tk.Tk()
        except tk.TclError as exc:
            self.skipTest("sem display: %s" % exc)
        raiz.withdraw()
        try:
            menu = tk.Menu(raiz, tearoff=0)
            for rotulo in ses.FLAGS_VOLTA.values():
                menu.add_command(label="Marcar: " + rotulo)
            falso = types.SimpleNamespace(menu_volta=menu)
            v = Lap(14)
            v.flags = ["box"]
            gt7_monitor.App._rotular_menu(falso, v)
            chaves = list(ses.FLAGS_VOLTA)
            self.assertTrue(menu.entrycget(chaves.index("box"), "label")
                            .startswith("Desmarcar:"))
            self.assertTrue(menu.entrycget(chaves.index("batida"), "label")
                            .startswith("Marcar:"))
        finally:
            raiz.destroy()

class LargadaAntigaNaParada(unittest.TestCase):
    """0.15.0: a 0.5.0 marcava "largada" na volta da parada (corrida de
    26/10/2026, volta 14) e a marcação ficou gravada. Ao abrir, vira "box"."""

    def setUp(self):
        import tempfile
        self.tmp = tempfile.mkdtemp()

    def tearDown(self):
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _abrir(self, marcar):
        s = _corrida()
        for numero, flags in marcar.items():
            s.voltas[numero - 1].flags = list(flags)
        caminho = ses.salvar(s, os.path.join(self.tmp, "corrida.db"))
        return {v.numero: v for v in ses.carregar(caminho).voltas}

    def test_largada_na_volta_da_parada_vira_box(self):
        v = self._abrir({7: ["largada"]})
        self.assertNotIn("largada", v[7].flags)
        self.assertIn("box", v[7].flags)
        self.assertFalse(v[7].incluida)

    def test_largada_da_volta_1_fica(self):
        v = self._abrir({1: ["largada"], 7: ["largada"]})
        self.assertIn("largada", v[1].flags)

    def test_largada_posta_a_mao_numa_volta_sem_parada_fica(self):
        v = self._abrir({3: ["largada"]})
        self.assertIn("largada", v[3].flags)


class TempoDaParadaMedido(unittest.TestCase):
    """0.15.0: o custo de cada parada pela telemetria (entrada + parada −
    2 × a volta típica), sugerido na aba Estratégia."""

    def test_entrada_mais_parada_menos_duas_tipicas(self):
        m = an.medir_paradas(_corrida())
        self.assertEqual(len(m), 1)
        self.assertEqual((m[0]["entrada"], m[0]["volta"]), (6, 7))
        self.assertAlmostEqual(m[0]["tipica_s"], 87.0)
        self.assertAlmostEqual(m[0]["perda_s"], 89.0 + 118.0 - 2 * 87.0)

    def test_sem_parada_nao_mede(self):
        s = _corrida()
        s.voltas = [v for v in s.voltas if v.numero not in (6, 7)]
        self.assertEqual(an.medir_paradas(s), [])

    def test_mapeamento_nao_e_parada(self):
        s = _corrida()
        for v in s.voltas:
            v.flags.append("mapeamento")
        self.assertEqual(an.medir_paradas(s), [])

    def test_a_aba_estrategia_sugere_e_o_botao_preenche(self):
        try:
            raiz = tk.Tk()
        except tk.TclError as exc:
            self.skipTest("sem display: %s" % exc)
        raiz.withdraw()
        try:
            from gt7 import ui_report
            p = ui_report.PainelEstrategia(raiz, lambda: [], lambda c: None)
            p.pack()
            p.mostrar(_corrida())
            raiz.update()
            botoes = []
            pilha = [p.area.corpo]
            while pilha:
                w = pilha.pop()
                pilha.extend(w.winfo_children())
                if w.winfo_class() == "TButton" and "Tempo médio de cada parada" in str(w.cget("text")):
                    botoes.append(w)
            self.assertEqual(len(botoes), 1)
            self.assertIn("33,0", botoes[0].cget("text"))
            p.var_parada.set("30")
            botoes[0].invoke()
            self.assertEqual(p.var_parada.get(), "33,0")
        finally:
            raiz.destroy()


if __name__ == "__main__":
    unittest.main()

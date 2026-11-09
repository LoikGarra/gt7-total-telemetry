"""Mapa acumulado da pista (`gt7/mapa.py`): sessões que se completam,
divergentes que ficam de fora, bordas filtradas, gravação por pista.

A pista de teste é um círculo de raio R e 12 m de largura, percorrido no
sentido anti-horário: os pneus DIREITOS ficam do lado de dentro (lado + da
referência) e os esquerdos do lado de fora. Tem zebra de 1 m do lado de fora
num trecho e um pit lane asfaltado 20 m para fora.
"""

import math
import os
import shutil
import sys
import tempfile
import unittest
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gt7 import limites, mapa, session as ses  # noqa: E402
from gt7.session import CHANNEL_IDX as I, CHANNEL_NAMES, Lap, Session  # noqa: E402

R = 150.0
R_IN, R_OUT = R - 6.0, R + 6.0
ZEBRA_M = 1.0
ZEBRA = (3.6, 4.4)             # trecho (rad) com zebra do lado de fora
PIT = (5.0, 5.6)               # trecho com o pit lane ao lado
PISTA = "Pista Circular de Teste"
VEL = 250.0


def _piso(rho, th):
    if 17.0 <= rho - R <= 23.0:
        return "T"                                   # pit lane
    if rho < R_IN or rho > R_OUT:
        return "G"
    if ZEBRA[0] <= th <= ZEBRA[1] and rho > R_OUT - ZEBRA_M:
        return "C"
    return "T"


def _rampa(th, de, ate, borda=0.2):
    """0 fora de [de, ate], 1 dentro, com subida suave de `borda` rad."""
    if th <= de - borda or th >= ate + borda:
        return 0.0
    if th < de:
        f = (th - (de - borda)) / borda
    elif th > ate:
        f = ((ate + borda) - th) / borda
    else:
        return 1.0
    return f * f * (3 - 2 * f)


def _volta(numero, desvio, sentido=1, centro=(0.0, 0.0), flags=(),
           parcial=False):
    """Uma volta no raio R + desvio(θ) (desvio > 0: para fora).

    O piso de cada pneu sai da posição dele calculada como o programa
    calcula (centro + bitola na normal do rumo + entre-eixos no rumo): com o
    carro de lado numa zigue-zague, o pneu da frente não fica na mesma
    distância do centro que o carro.
    """
    v = Lap(numero, parcial=parcial)
    v.flags = list(flags)
    passo = VEL / 3.6 / 60.0
    n = int(2 * math.pi * R / passo)
    pos = []
    for i in range(n):
        th = 2 * math.pi * i / n
        r = R + desvio(th)
        ang = th if sentido > 0 else -th
        pos.append((centro[0] + r * math.cos(ang), centro[1] + r * math.sin(ang)))

    def piso(x, z):
        dx, dz = x - centro[0], z - centro[1]
        th = math.atan2(dz, dx) * (1 if sentido > 0 else -1) % (2 * math.pi)
        return _piso(math.hypot(dx, dz), th)

    vazio = [0] * len(CHANNEL_NAMES)
    dist = 0.0
    for i in range(n):
        x, z = pos[i]
        a0, a1 = pos[max(0, i - 3)], pos[min(n - 1, i + 3)]
        hx, hz = a1[0] - a0[0], a1[1] - a0[1]
        norma = math.hypot(hx, hz)
        hx, hz = hx / norma, hz / norma
        nx, nz = -hz, hx                       # lado dos pneus direitos
        letras = ""
        for lat, lon in ((-0.8, 1.3), (0.8, 1.3), (-0.8, -1.3), (0.8, -1.3)):
            letras += piso(x + nx * lat + hx * lon, z + nz * lat + hz * lon)
        a = list(vazio)
        a[I["t_ms"]] = int(i * 1000 / 60)
        a[I["dist_m"]] = dist
        a[I["pos_x"]], a[I["pos_z"]] = x, z
        a[I["speed_kmh"]] = VEL
        a[I["fuel"]] = 50.0
        for roda in ("fl", "fr", "rl", "rr"):
            a[I["tyre_temp_" + roda]] = 80.0
        a[I["surface"]] = letras
        a[I["off_track"]] = 1 if ses.rodas_fora(letras) >= 2 else 0
        v.amostras.append(tuple(a))
        dist += passo
    v.tempo_ms = int(n * 1000 / 60)
    return v


def por_dentro(i):
    return lambda th: -3.0 + 0.3 * math.sin(3 * th + i)


def por_fora(i):
    return lambda th: 3.0 + 0.3 * math.sin(3 * th + i)


def raspando_dentro(i):
    """Vai e vem sobre a borda de dentro em [1,0; 1,8] rad."""
    base = por_dentro(i)
    return lambda th: (base(th) + _rampa(th, 1.0, 1.8)
                       * (-5.0 + 0.8 * math.sin(60 * th + i) - base(th)))


def raspando_fora(i):
    """Vai e vem sobre a zebra e a borda de fora em ZEBRA."""
    base = por_fora(i)
    return lambda th: (base(th) + _rampa(th, *ZEBRA)
                       * (5.0 + 0.8 * math.sin(60 * th + i) - base(th)))


def pelo_box(i):
    base = por_fora(i)
    return lambda th: base(th) + _rampa(th, *PIT) * (20.0 - base(th))


def _sessao(voltas, hora, pista=PISTA):
    s = Session(pista=pista)
    s.criada_em = datetime(2026, 10, 27, hora, 0, 0)
    s.voltas = voltas
    s.car_name = "Carro de teste"
    return s


def sessao_a():
    """Duas voltas limpas por dentro e três raspando a borda de dentro. A
    linha da sessão sai de uma limpa (a de menos amostras fora da pista)."""
    return _sessao([_volta(n, por_dentro(n)) for n in (1, 2)]
                   + [_volta(n, raspando_dentro(n)) for n in (3, 4, 5)], 9)


def sessao_b():
    return _sessao([_volta(n, por_fora(n)) for n in (1, 2)]
                   + [_volta(n, raspando_fora(n)) for n in (3, 4, 5)], 10)


def _resumos(*sessoes):
    return {r["chave"]: r for r in (mapa.resumir_sessao(s) for s in sessoes)}


def _bordas(m):
    """(θ, raio da borda direita, raio da esquerda, fonte dir, fonte esq)."""
    ref = mapa.Linha(m["referencia"])
    saida = []
    for k in range(ref.n):
        x, z = ref.p[k]
        th = math.atan2(z, x) % (2 * math.pi)
        d = math.hypot(*ref.ponto(k, m["dir"][k]))
        e = math.hypot(*ref.ponto(k, m["esq"][k]))
        saida.append((th, d, e, m["fonte_dir"][k], m["fonte_esq"][k]))
    return saida


class Projecao(unittest.TestCase):

    def test_segue_a_volta_e_marca_o_que_esta_longe(self):
        linha = mapa.Linha(mapa.reamostrar_fechada(
            [(R * math.cos(t / 100.0), R * math.sin(t / 100.0))
             for t in range(628)]))
        self.assertAlmostEqual(linha.n, round(2 * math.pi * R / mapa.PASSO_M),
                               delta=2)
        xs = [R * math.cos(0.01 * i) for i in range(50)] + [1000.0] + \
             [R * math.cos(0.01 * i) for i in range(51, 60)]
        zs = [R * math.sin(0.01 * i) for i in range(50)] + [1000.0] + \
             [R * math.sin(0.01 * i) for i in range(51, 60)]
        ks = mapa.projetar(linha, xs, zs)
        self.assertEqual(ks[50], -1)                  # longe: perdida
        self.assertTrue(all(k >= 0 for k in ks[:50] + ks[51:]))
        self.assertGreater(ks[59], ks[51])            # voltou a seguir

    def test_eventos_so_entre_amostras_validas(self):
        v = _volta(1, raspando_dentro(0))
        todos = limites.eventos(v)
        self.assertTrue(todos)
        # a zigue-zague começa em 1,0 rad: o primeiro décimo da volta não
        # cruza borda nenhuma
        inicio = [i < len(v.amostras) // 10 for i in range(len(v.amostras))]
        self.assertEqual(limites.eventos(v, validas=inicio), [])
        fim = [not x for x in inicio]
        self.assertEqual(len(limites.eventos(v, validas=fim)), len(todos))


class Montagem(unittest.TestCase):

    def test_sessoes_se_completam(self):
        a, b = sessao_a(), sessao_b()
        so_a = mapa.montar(_resumos(a), PISTA)
        junto = mapa.montar(_resumos(a, b), PISTA)
        self.assertEqual(len(junto["sessoes"]), 2)
        self.assertFalse(junto["divergentes"])
        for th, d, e, fd, fe in _bordas(junto):
            if 1.15 <= th <= 1.65:           # borda de dentro: medida por A
                self.assertIn(fd, "MLI")
                self.assertAlmostEqual(d, R_IN, delta=0.4)
            if 3.75 <= th <= 4.25:           # borda de fora: medida por B
                self.assertIn(fe, "MLI")
                self.assertAlmostEqual(e, R_OUT, delta=0.4)
        # sem B, a borda de fora naquele trecho é só estimativa, por dentro
        for th, d, e, fd, fe in _bordas(so_a):
            if 3.75 <= th <= 4.25:
                self.assertEqual(fe, "E")
                self.assertLess(e, R_OUT - 1.0)

    def test_estimada_nunca_fica_por_dentro_da_faixa(self):
        m = mapa.montar(_resumos(sessao_a(), sessao_b()), PISTA)
        for lado, sinal in (("dir", 1.0), ("esq", -1.0)):
            for k, f in enumerate(m["fonte_" + lado]):
                fx = m["faixa_" + lado][k]
                if f == "E" and fx is not None:
                    self.assertGreaterEqual(sinal * (m[lado][k] - fx), -1e-6)

    def test_volta_de_box_so_entra_onde_concorda(self):
        voltas = [_volta(n, por_fora(n)) for n in range(1, 5)]
        voltas.append(_volta(5, pelo_box(5), flags=["box"]))
        s = _sessao(voltas, 11)
        r = mapa.resumir_sessao(s)
        self.assertEqual((r["voltas"]["livres"], r["voltas"]["restritas"]), (4, 1))
        m = mapa.montar({r["chave"]: r}, PISTA)
        for th, d, e, fd, fe in _bordas(m):
            if PIT[0] <= th <= PIT[1]:
                # o pit lane (20 m para fora, asfalto) não alarga a pista
                self.assertLess(e, R + 6.0)
        # nem as bordas que o pneu cruzou no caminho do pit lane
        self.assertTrue(all(math.hypot(p[0], p[1]) < R + 7.0 for p in r["bordas"]))

    def test_volta_livre_fora_da_linha_e_descartada(self):
        voltas = [_volta(n, por_fora(n)) for n in range(1, 5)]
        voltas.append(_volta(5, lambda th: 3.0 + 60.0 * _rampa(th, 2.0, 3.0)))
        r = mapa.resumir_sessao(_sessao(voltas, 12))
        self.assertEqual(r["voltas"]["livres"], 4)
        self.assertEqual([d[0] for d in r["voltas"]["descartadas"]], [5])

    def test_outra_pista_e_sentido_contrario_ficam_de_fora(self):
        longe = _sessao([_volta(n, por_dentro(n), centro=(900.0, 0.0))
                         for n in range(1, 4)], 13)
        contraria = _sessao([_volta(n, por_dentro(n), sentido=-1)
                             for n in range(1, 4)], 14)
        a, b = sessao_a(), sessao_b()
        m = mapa.montar(_resumos(a, b, longe, contraria), PISTA)
        self.assertEqual(sorted(m["sessoes"]), sorted([mapa.chave_sessao(a),
                                                       mapa.chave_sessao(b)]))
        self.assertIn("fora do traçado", m["divergentes"][mapa.chave_sessao(longe)])
        self.assertIn("sentido contrário",
                      m["divergentes"][mapa.chave_sessao(contraria)])

    def test_referencia_nao_vem_de_sessao_de_mapeamento(self):
        mapeando = _sessao([_volta(n, raspando_fora(n), flags=["mapeamento"])
                            for n in range(1, 9)], 15)
        a = sessao_a()
        m = mapa.montar(_resumos(a, mapeando), PISTA)
        self.assertEqual(m["referencia_de"], mapa.chave_sessao(a))

    def test_ponto_de_borda_que_destoa_sai(self):
        extra = [[R_OUT * math.cos(t), R_OUT * math.sin(t), "esq", "borda"]
                 for t in [2.0 + 0.004 * i for i in range(150)]]
        extra.append([(R_OUT + 4) * math.cos(2.3), (R_OUT + 4) * math.sin(2.3),
                      "esq", "borda"])
        m = mapa.montar(_resumos(sessao_a()), PISTA, extra)
        self.assertGreaterEqual(m["estat"]["bordas_descartadas"], 1)
        for th, d, e, fd, fe in _bordas(m):
            if 2.1 <= th <= 2.5:
                self.assertEqual(fe, "M")
                self.assertAlmostEqual(e, R_OUT, delta=0.3)

    def test_importado_so_onde_nao_ha_medida_propria(self):
        # o levantamento marca o fim do asfalto: na zebra, a linha dela
        extra = [[(R_OUT - ZEBRA_M) * math.cos(t), (R_OUT - ZEBRA_M) * math.sin(t),
                  "esq", "asfalto"]
                 for t in [i * 2 * math.pi / 1200 for i in range(1200)]]
        m = mapa.montar(_resumos(sessao_a(), sessao_b()), PISTA, extra)
        vistos = set()
        for th, d, e, fd, fe in _bordas(m):
            if 3.75 <= th <= 4.25:
                self.assertIn(fe, "MLI")              # a medida própria vence
                self.assertAlmostEqual(e, R_OUT, delta=0.4)
                vistos.add("própria")
            elif 0.5 <= th <= 3.0:
                self.assertEqual(fe, "C")
                self.assertAlmostEqual(e, R_OUT - ZEBRA_M, delta=0.3)
                vistos.add("C")
        self.assertEqual(vistos, {"própria", "C"})
        self.assertGreater(m["estat"]["importada_esq"], 0.5)


class Gravacao(unittest.TestCase):

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._pasta, self._limites = mapa.PASTA, limites.ARQUIVO
        mapa.PASTA = os.path.join(self.tmp, "mapas")
        limites.ARQUIVO = os.path.join(self.tmp, "limites.json")

    def tearDown(self):
        mapa.PASTA, limites.ARQUIVO = self._pasta, self._limites
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_contribuir_uma_vez_e_refazer_se_a_sessao_muda(self):
        chamadas = []
        original = mapa.resumir_sessao

        def contando(s):
            chamadas.append(s)
            return original(s)

        mapa.resumir_sessao = contando
        try:
            a = sessao_a()
            m = mapa.contribuir(PISTA, a)
            self.assertTrue(os.path.exists(mapa.arquivo(PISTA)))
            self.assertTrue(m["referencia"])
            mapa.contribuir(PISTA, a)                 # nada mudou
            copia = sessao_a()                        # mesma sessão, outro arquivo
            mapa.contribuir(PISTA, copia)
            self.assertEqual(len(chamadas), 1)
            a.voltas[0].flags = ["box"]               # marcação nova: refaz
            mapa.contribuir(PISTA, a)
            self.assertEqual(len(chamadas), 2)
            self.assertEqual(len(mapa.ler(PISTA)["sessoes"]), 1)
        finally:
            mapa.resumir_sessao = original

    def test_mapa_montado_por_versao_antiga_e_remontado_uma_vez(self):
        # mapa gravado antes da 0.15.0: sem "montagem" (= 1) e sem a borda
        # cercada. Abrir uma sessão dele remonta sem refazer o resumo.
        a = sessao_a()
        mapa.contribuir(PISTA, a)
        d = mapa.ler(PISTA)
        d["mapa"].pop("montagem")
        d["mapa"]["estat"].pop("montada_dir")
        mapa._gravar(PISTA, d)
        chamadas = []
        original = mapa.resumir_sessao
        mapa.resumir_sessao = lambda s: chamadas.append(s) or original(s)
        try:
            m = mapa.contribuir(PISTA, a)
            self.assertEqual(m["montagem"], mapa.MONTAGEM)
            self.assertIn("montada_dir", m["estat"])
            self.assertEqual(mapa.ler(PISTA)["mapa"]["montagem"], mapa.MONTAGEM)
            antes = os.path.getmtime(mapa.arquivo(PISTA))
            mapa.contribuir(PISTA, a)                 # já na montagem atual
            self.assertEqual(os.path.getmtime(mapa.arquivo(PISTA)), antes)
            self.assertEqual(chamadas, [])            # resumo não foi refeito
        finally:
            mapa.resumir_sessao = original

    def test_corredor_para_o_desenho_e_remover(self):
        a, b = sessao_a(), sessao_b()
        mapa.contribuir(PISTA, a)
        mapa.contribuir(PISTA, b)
        corr = mapa.corredor(PISTA, conferir=a)
        self.assertIsNotNone(corr)
        self.assertEqual(len(corr["borda_esq"]), len(corr["referencia"]))
        self.assertIn("2 sessão(ões)", mapa.resumo_texto(corr))
        longe = _sessao([_volta(1, por_dentro(1), centro=(900.0, 0.0))], 16)
        self.assertIsNone(mapa.corredor(PISTA, conferir=longe))
        m = mapa.remover_sessao(PISTA, mapa.chave_sessao(b))
        self.assertEqual(m["sessoes"], [mapa.chave_sessao(a)])
        self.assertEqual(len(mapa.corredor(PISTA)["mapa"]["sessoes"]), 1)

    def test_varrer_junta_as_sessoes_gravadas_da_pista(self):
        pasta = os.path.join(self.tmp, "sessoes")
        os.makedirs(pasta)
        a = sessao_a()
        caminho_a = ses.salvar(a, os.path.join(pasta, "a.db"))
        shutil.copy(caminho_a, os.path.join(pasta, "a_1.db"))   # cópia
        b = sessao_b()
        b.pista, b.pista_auto, b.pista_confianca = "", PISTA, 0.9
        ses.salvar(b, os.path.join(pasta, "b.db"))
        outra = _sessao([_volta(1, por_dentro(1))], 17, pista="Outra Pista")
        ses.salvar(outra, os.path.join(pasta, "outra.db"))
        achadas = mapa.sessoes_da_pista(PISTA, pasta)
        self.assertEqual(sorted(x["arquivo"] for x in achadas),
                         ["a.db", "a_1.db", "b.db"])
        m = mapa.varrer(PISTA, pasta)
        self.assertEqual(len(m["sessoes"]), 2)
        self.assertEqual(len(mapa.ler(PISTA)["sessoes"]), 2)


def _devagar(v, kmh=50.0):
    """A mesma volta com o canal de velocidade baixo: o detector de box olha
    o canal (13,6 s abaixo de 60 km/h aqui), não o espaço entre as posições."""
    iv = I["speed_kmh"]
    v.amostras = [a[:iv] + (kmh,) + a[iv + 1:] for a in v.amostras]
    return v


def _reabastece(v, litros=10.0):
    """O tanque sobe na segunda metade da volta: parou no box de verdade."""
    ic, meio = I["fuel"], len(v.amostras) // 2
    v.amostras = [a if i < meio else a[:ic] + (a[ic] + litros,) + a[ic + 1:]
                  for i, a in enumerate(v.amostras)]
    return v


class BordaCercada(unittest.TestCase):
    """0.15.0: carro montado na borda (pneus de um lado fora, do outro
    dentro) cerca a borda entre os pneus — o que o "Mapear limites" mais
    produz e que antes só virava estimativa."""

    @staticmethod
    def _mapa(desvio, hora):
        voltas = [_volta(n, desvio) for n in range(1, 4)]
        r = mapa.resumir_sessao(_sessao(voltas, hora))
        return mapa.montar({"s": r}, pista=PISTA)

    def test_montado_na_borda_de_fora_cerca_a_borda(self):
        # centro do carro em cima da borda de fora: pneus esquerdos na grama
        m = self._mapa(lambda th: R_OUT - R, 23)
        e = m["estat"]
        self.assertGreater(e["montada_esq"], 0.8)
        self.assertEqual(e["montada_dir"], 0.0)
        # a referência é a própria volta (a borda): a borda cercada fica nela
        offs = sorted(abs(o) for o, f in zip(m["esq"], m["fonte_esq"]) if f == "B")
        self.assertLess(offs[len(offs) // 2], 0.3)
        self.assertIn("cercada pelos pneus", mapa.resumo_texto({"mapa": m}))

    def test_longe_da_borda_nada_e_cercado(self):
        m = self._mapa(por_fora(1), 1)
        self.assertEqual((m["estat"]["montada_esq"], m["estat"]["montada_dir"]), (0.0, 0.0))

    def test_medida_pela_troca_de_piso_continua_valendo(self):
        # raspando a borda de fora num trecho: a troca de piso mede ali
        m = self._mapa(raspando_fora(1), 2)
        self.assertGreater(m["estat"]["medida_esq"], 0.0)


class MapearLimites(unittest.TestCase):
    """Regressão da 0.12.1: a volta de "Mapear limites" é devagar de
    propósito. O detector de box via o trecho lento, o monitor a marcava como
    box e a sessão de mapeamento inteira ficava fora do mapa ("sem volta
    inteira livre")."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._pasta = ses.SESSION_DIR
        ses.SESSION_DIR = self.tmp

    def tearDown(self):
        ses.SESSION_DIR = self._pasta
        shutil.rmtree(self.tmp, ignore_errors=True)

    @staticmethod
    def _voltas(flags=("mapeamento",)):
        return [_devagar(_volta(n, raspando_fora(n), flags=flags))
                for n in range(1, 5)]

    def test_trecho_lento_nao_tira_a_volta_de_mapeamento(self):
        from gt7 import analysis as an
        s = _sessao(self._voltas(), 18)
        boxes = an.detectar_boxes(s)
        self.assertEqual(len(boxes), 4)                 # o detector vê o trecho
        self.assertTrue(all(b["so_lento"] for b in boxes))
        self.assertEqual({cat for _, cat, _ in mapa.classificar(s)}, {"livre"})
        r = mapa.resumir_sessao(s)
        self.assertEqual((r["voltas"]["livres"], r["voltas"]["mapeamento"]), (4, 4))
        self.assertTrue(r["bordas"])

    def test_volta_lenta_fora_do_mapeamento_continua_box(self):
        voltas = [_volta(n, por_fora(n)) for n in range(1, 5)]
        voltas.append(_devagar(_volta(5, por_fora(5))))
        cats = {v.numero: cat for v, cat, _ in mapa.classificar(_sessao(voltas, 19))}
        self.assertEqual(cats[5], "restrita")
        self.assertEqual({cats[n] for n in range(1, 5)}, {"livre"})

    def test_mapeamento_que_reabasteceu_passou_pelo_box(self):
        voltas = [_volta(n, por_fora(n), flags=["mapeamento"]) for n in range(1, 5)]
        voltas.append(_reabastece(_volta(5, pelo_box(5), flags=["mapeamento"])))
        r = mapa.resumir_sessao(_sessao(voltas, 20))
        self.assertEqual((r["voltas"]["livres"], r["voltas"]["restritas"]), (4, 1))

    def test_encerrar_pelo_monitor_nao_marca_box_e_a_sessao_entra(self):
        import types
        import gt7_monitor
        rec = ses.SessionRecorder(PISTA, "", "", modo="sessao")
        rec.iniciar()
        rec.sessao.voltas = self._voltas(flags=())
        nada = lambda *a, **k: None
        aprendida = []
        falso = types.SimpleNamespace(
            recorder=rec, sessao=None, client=object(), _mapeando=True,
            btn_sessao=types.SimpleNamespace(configure=nada),
            lbl_sessao=types.SimpleNamespace(configure=nada),
            _detectar_pista=nada,
            _aprender_pista=lambda s, avisar=False: aprendida.append(avisar),
            _atualizar_lista_voltas=nada, _atualizar_paineis=nada)
        falso._marcar_boxes = (lambda s, **k:
                               gt7_monitor.App._marcar_boxes(falso, s, **k))
        gt7_monitor.App._toggle_sessao(falso)
        s = falso.sessao
        self.assertEqual(len(s.voltas), 4)
        for v in s.voltas:
            self.assertEqual(v.flags, ["mapeamento"])
            self.assertFalse(v.incluida)               # fora das contas
        self.assertEqual(aprendida, [True])
        self.assertTrue(os.listdir(self.tmp))          # salvou
        self.assertEqual(mapa.resumir_sessao(s)["voltas"]["livres"], 4)

    def test_fora_do_mapeamento_o_monitor_marca_o_trecho_lento(self):
        import types
        import gt7_monitor
        s = _sessao(self._voltas(flags=()), 21)
        gt7_monitor.App._marcar_boxes(types.SimpleNamespace(), s)
        self.assertTrue(all("box" in v.flags for v in s.voltas))


if __name__ == "__main__":
    unittest.main()

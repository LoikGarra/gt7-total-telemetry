"""Inventário da interface: tudo o que o usuário pode ver e acionar.

Monta o monitor de verdade, carrega uma sessão sintética, abre as abas e os
diálogos e anota, por tela: botões (com ou sem comando), caixas de marcar,
listas de opções, campos, abas, colunas de tabela, itens de menu, textos
fixos e quantos gráficos de cada tipo aparecem.

`tests/dados/inventario_ui.json` guarda o inventário de ANTES da troca de
visual (28/10/2026); `test_ui_inventario.py` exige que tudo dele continue
existindo. Para regravar a referência (só quando um recurso mudar de
propósito):

    python tests/ui_inventario.py --gravar
"""

import collections
import json
import math
import os
import shutil
import sys
import tempfile
import tkinter as tk
from datetime import datetime
from tkinter import ttk

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
sys.path.insert(0, RAIZ)
REFERENCIA = os.path.join(AQUI, "dados", "inventario_ui.json")

from gt7 import log, session as ses  # noqa: E402
from gt7.session import CHANNEL_IDX as I, CHANNEL_NAMES, Lap, Session  # noqa: E402

PISTA = "Pista Circular de Teste"


# ---------------------------------------------------------------------------
# sessão sintética: 5 voltas num círculo, com freada, aceleração, pneus e
# dois stints (o relógio bate com o packet_id: senão a carga "conserta" o
# tempo e marca as voltas como incompletas)
# ---------------------------------------------------------------------------
def sessao_sintetica(hora=10) -> Session:
    s = Session(pista=PISTA)
    s.criada_em = datetime(2026, 10, 28, hora, 0, 0)
    s.car_name, s.car_code, s.car_category = "Carro de teste", 1, "Gr.4"
    s.tanque_l = 100.0
    raio, n = 150.0, 900
    comb = 80.0
    for numero in range(0, 6):
        v = Lap(numero, parcial=(numero == 0))
        dist = 0.0
        for k in range(n):
            th = 2 * math.pi * k / n
            vel = 170 + 70 * math.sin(3 * th + numero * 0.1)
            a = [0] * len(CHANNEL_NAMES)
            a[I["t_ms"]] = int(round(k * 1000 / 60))
            a[I["dist_m"]] = dist
            a[I["packet_id"]] = numero * n + k
            a[I["pos_x"]] = raio * math.cos(th)
            a[I["pos_z"]] = raio * math.sin(th)
            a[I["speed_kmh"]] = vel
            a[I["rpm"]] = 4000 + vel * 20
            a[I["gear"]] = 3 + int(vel // 60)
            a[I["throttle"]] = max(0.0, min(100.0, 50 + 50 * math.cos(3 * th)))
            a[I["brake"]] = max(0.0, -60 * math.cos(3 * th) - 20)
            a[I["sway"]] = 9.0 * math.sin(3 * th)
            a[I["surge"]] = -4.0 * math.cos(3 * th)
            a[I["fuel"]] = comb - 2.0 * k / n
            # pneu novo na volta 3: entra 20 °C mais frio (abre outro stint)
            base = 90 + 2 * numero - (25 if numero >= 3 else 0)
            for j, r in enumerate(("fl", "fr", "rl", "rr")):
                a[I["tyre_temp_" + r]] = base + 5 * math.sin(th + j)
            a[I["surface"]] = "TTTT" if k % 97 else "CTCT"
            v.amostras.append(tuple(a))
            dist += vel / 3.6 / 60
        v.tempo_ms = int(round(n * 1000 / 60))
        comb -= 2.0
        v.pneu = "Racing Soft"
        s.voltas.append(v)
    return s


# ---------------------------------------------------------------------------
# inventário de uma árvore de widgets
# ---------------------------------------------------------------------------
def _texto(w):
    try:
        return str(w.cget("text")).strip()
    except tk.TclError:
        return ""


def _estatico(t):
    """Texto fixo (não um valor que muda com a telemetria)."""
    if not t or t in ("-", "—", "N") or len(t) > 160:
        return False
    return not any(ch.isdigit() for ch in t)


def inventariar(raiz) -> dict:
    tela = collections.defaultdict(list)
    graficos = collections.Counter()
    pilha = [raiz]
    while pilha:
        w = pilha.pop()
        pilha.extend(w.winfo_children())
        cls = w.winfo_class()
        nome = type(w).__name__
        if cls in ("TButton", "Button"):
            tela["botoes"].append("%s|%s" % (_texto(w), "cmd" if str(w.cget("command")) else "sem"))
        elif cls in ("TCheckbutton", "Checkbutton"):
            tela["marcar"].append(_texto(w))
        elif cls in ("TRadiobutton", "Radiobutton"):
            tela["opcoes"].append(_texto(w))
        elif cls == "TCombobox":
            tela["listas"].append("|".join(str(x) for x in w.cget("values")))
        elif cls in ("TEntry", "Entry"):
            tela["campos"].append("campo")
        elif cls == "TNotebook":
            tela["abas"].extend(w.tab(t, "text") for t in w.tabs())
        elif cls == "Treeview":
            cols = ["#0"] + list(w.cget("columns"))
            for c in cols:
                try:
                    h = w.heading(c, "text")
                except tk.TclError:
                    continue
                if h:
                    tela["colunas"].append(h)
        elif cls in ("TLabel", "Label", "TLabelframe", "Labelframe"):
            t = _texto(w)
            if _estatico(t):
                tela["rotulos"].append(t.casefold())
        if isinstance(w, tk.Canvas):
            if nome != "Canvas":
                graficos[nome] += 1
            # Textos e indicadores desenhados num canvas (os cartões do
            # Painel e as flags desde a 0.8.1, as faixas de números) levam as
            # etiquetas "rotulo" e "led": contam como os rótulos e os Led
            # (um canvas cada) que eram antes.
            for i in w.find_withtag("rotulo"):
                t = w.itemcget(i, "text").strip()
                if t:
                    tela["rotulos"].append(t.casefold())
            leds = len(w.find_withtag("led"))
            if leds:
                graficos["Led"] += leds
    saida = {k: sorted(v) for k, v in tela.items()}
    saida["graficos"] = dict(sorted(graficos.items()))
    return saida


def _menu(m) -> list:
    itens = []
    fim = m.index("end")
    for i in range(0 if fim is None else fim + 1):
        tipo = m.type(i)
        if tipo in ("command", "cascade", "checkbutton", "radiobutton"):
            rot = m.entrycget(i, "label")
            itens.append("%s:%s" % (tipo, rot.replace("Desmarcar: ", "Marcar: ")))
            if tipo == "cascade":
                sub = m.nametowidget(m.entrycget(i, "menu"))
                itens.extend("  " + x for x in _menu(sub))
    return itens


# ---------------------------------------------------------------------------
# o monitor inteiro, aba por aba e diálogo por diálogo
# ---------------------------------------------------------------------------
def coletar() -> dict:
    import gt7_monitor as gm
    from gt7 import tracks, ui_report
    tmp = tempfile.mkdtemp()
    salvo = (gm.CONFIG_PATH, gm.SESSION_DIR, ses.SESSION_DIR, log.DIR_LOGS)
    # a lista do campo Pista não pode depender das pistas que o piloto
    # adicionou (dados/pistas_usuario.json)
    pistas_usuario = tracks.PISTAS_USUARIO
    tracks.PISTAS_USUARIO = os.path.join(tmp, "pistas_usuario.json")
    avisos = []
    caixas = (gm.messagebox, ui_report.messagebox) if hasattr(ui_report, "messagebox") else (gm.messagebox,)
    originais = {}
    try:
        cfg = os.path.join(tmp, "cfg.json")
        with open(cfg, "w", encoding="utf-8") as fh:
            json.dump({"ip": "192.168.0.10", "pista": PISTA}, fh)
        gm.CONFIG_PATH = cfg
        gm.SESSION_DIR = ses.SESSION_DIR = os.path.join(tmp, "sessoes")
        os.makedirs(gm.SESSION_DIR)
        log.DIR_LOGS = os.path.join(tmp, "logs")
        # o botão "Log" só aparece com o registro ligado; configurar o de
        # verdade deixaria um arquivo aberto na pasta temporária
        ativo_orig = log.ativo
        log.ativo = lambda: True
        for caixa in caixas:
            for f in ("showinfo", "showwarning", "showerror", "askyesno"):
                originais[(id(caixa), f)] = (caixa, f, getattr(caixa, f))
                setattr(caixa, f, lambda *a, **k: avisos.append(a) or False)

        app = gm.App()
        erros = []
        app.report_callback_exception = lambda *e: erros.append(repr(e[1]))
        app.update()
        telas = {"principal": inventariar(app)}

        # com sessão
        s = sessao_sintetica()
        caminho = os.path.join(gm.SESSION_DIR, "sintetica.db")
        ses.salvar(s, caminho)
        app.sessao = ses.carregar(caminho)
        app._atualizar_lista_voltas()
        for t in app.nb.tabs():
            app.nb.select(t)
            app._paineis_sujos = True
            app._remontar_paineis()
            app.update()
        telas["com_sessao"] = inventariar(app)
        for nome in ("painel_sessao", "painel_voltas", "painel_estr", "painel_comp"):
            telas["graficos:" + nome] = {
                "graficos": inventariar(getattr(app, nome))["graficos"]}
        itens = app.tree_voltas.get_children()
        telas["menu_volta"] = {"itens": _menu(app.menu_volta)}

        def janelas():
            """Todas as Toplevel, em qualquer nível (a da Estratégia é filha
            do painel, não da janela principal)."""
            achadas, pilha = [], [app]
            while pilha:
                w = pilha.pop()
                for f in w.winfo_children():
                    if isinstance(f, tk.Toplevel):
                        achadas.append(f)
                    pilha.append(f)
            return achadas

        def dialogo(nome, abrir, modal=False):
            antes = {str(w) for w in janelas()}

            def capturar():
                novos = [w for w in janelas() if str(w) not in antes]
                for w in novos:
                    w.update()
                    inv = inventariar(w)
                    inv["titulo"] = [w.title()]
                    telas["dialogo:" + nome] = inv
                    w.destroy()
            if modal:
                app.after(300, capturar)
                abrir()
            else:
                abrir()
                app.update()
                capturar()
            if "dialogo:" + nome not in telas:
                telas["dialogo:" + nome] = {"titulo": ["(não abriu)"]}

        app.tree_voltas.selection_set(itens[2])
        dialogo("anotar", app._anotar_volta)
        dialogo("stints", app._abrir_stints)
        dialogo("mapa", app._abrir_mapa)
        dialogo("pistas_novas", app._abrir_pistas_novas)
        dialogo("log", app._mostrar_log)
        dialogo("abrir_sessao_salva", app._abrir_sessao_salva)
        v = app._volta_do_item(itens[2])
        dialogo("salvar_csv", lambda: app._perguntar_csv([v]), modal=True)
        app.painel_estr.mostrar(app.sessao)
        app.update()
        dialogo("estrategia_sessoes", app.painel_estr._escolher_sessoes)
        telas["_erros"] = {"itens": erros}
        fechar(app)
        return telas
    finally:
        for caixa, f, orig in originais.values():
            setattr(caixa, f, orig)
        gm.CONFIG_PATH, gm.SESSION_DIR, ses.SESSION_DIR, log.DIR_LOGS = salvo
        tracks.PISTAS_USUARIO = pistas_usuario
        if "ativo_orig" in locals():
            log.ativo = ativo_orig
        shutil.rmtree(tmp, ignore_errors=True)


def fechar(app) -> None:
    """Fecha o monitor sem deixar o próximo `_tick` agendado (senão o Tcl
    reclama de "invalid command name" depois da janela destruída)."""
    for ident in app.tk.splitlist(app.tk.call("after", "info")):
        try:
            app.after_cancel(ident)
        except tk.TclError:
            pass
    app.destroy()


def faltando(referencia: dict, atual: dict) -> list:
    """O que a referência tem e o atual não (contando repetições)."""
    falta = []
    for tela, grupos in referencia.items():
        if tela.startswith("_"):
            continue
        agora = atual.get(tela, {})
        for grupo, itens in grupos.items():
            if grupo == "graficos":
                for nome, qtd in itens.items():
                    if agora.get("graficos", {}).get(nome, 0) < qtd:
                        falta.append("%s/gráfico %s: %d → %d" % (
                            tela, nome, qtd, agora.get("graficos", {}).get(nome, 0)))
                continue
            sobra = collections.Counter(agora.get(grupo, []))
            for item in itens:
                if sobra[item] > 0:
                    sobra[item] -= 1
                else:
                    falta.append("%s/%s: %s" % (tela, grupo, item))
    return falta


if __name__ == "__main__":
    inv = coletar()
    if "--gravar" in sys.argv:
        os.makedirs(os.path.dirname(REFERENCIA), exist_ok=True)
        with open(REFERENCIA, "w", encoding="utf-8") as fh:
            json.dump(inv, fh, ensure_ascii=False, indent=1, sort_keys=True)
        print("referência gravada:", REFERENCIA)
    for tela, grupos in sorted(inv.items()):
        print(tela, {k: len(v) for k, v in grupos.items()})

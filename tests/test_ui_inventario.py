"""Nada da interface pode sumir com a troca de visual (0.8.0).

`dados/inventario_ui.json` é o inventário da interface ANTES do visual novo
(28/10/2026): botões (e se têm comando), abas, caixas de marcar, listas,
campos, colunas, itens do menu da volta, textos fixos, diálogos e quantos
gráficos de cada tipo cada painel desenha com uma sessão aberta. O teste
monta o monitor de verdade, abre tudo e exige que cada item continue lá.
"""

import json
import os
import sys
import tkinter as tk
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import ui_inventario as ui  # noqa: E402


class InventarioDaInterface(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            tk.Tk().destroy()
        except tk.TclError as exc:
            raise unittest.SkipTest("sem display: %s" % exc)
        with open(ui.REFERENCIA, encoding="utf-8") as fh:
            cls.referencia = json.load(fh)
        cls.atual = ui.coletar()

    def test_nada_sumiu(self):
        faltando = ui.faltando(self.referencia, self.atual)
        self.assertEqual(faltando, [], "\n".join(faltando))

    def test_nenhum_erro_nos_callbacks(self):
        self.assertEqual(self.atual["_erros"]["itens"], [])

    def test_todos_os_dialogos_abriram(self):
        for nome, tela in self.atual.items():
            if nome.startswith("dialogo:"):
                self.assertNotEqual(tela.get("titulo"), ["(não abriu)"], nome)

    def test_todo_botao_tem_comando(self):
        for nome, tela in self.atual.items():
            for b in tela.get("botoes", []):
                self.assertTrue(b.endswith("|cmd"), "%s: %s" % (nome, b))


if __name__ == "__main__":
    unittest.main()

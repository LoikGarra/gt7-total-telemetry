"""Abre o monitor sem a janela preta do console (duplo clique no Windows).

O Windows abre `.py` pelo `py.exe`, que cria um console; `.pyw` vai pelo
`pyw.exe`, que não cria. É o mesmo `gt7_monitor.py` — sem terminal, o
registro fica só no arquivo em `logs/` (como já ficava sem `--verboso`).

Se der erro antes da janela abrir (antes até de existir o registro), sem
console ninguém veria: o erro aparece numa caixa de mensagem e vai para
`logs/abertura.log`.
"""

import os
import sys
import traceback

PASTA = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PASTA)


def _falhou(detalhe: str) -> None:
    try:
        os.makedirs(os.path.join(PASTA, "logs"), exist_ok=True)
        with open(os.path.join(PASTA, "logs", "abertura.log"), "a",
                  encoding="utf-8") as fh:
            fh.write(detalhe + "\n")
    except OSError:
        pass                      # a caixa de mensagem abaixo ainda mostra
    try:
        import tkinter
        from tkinter import messagebox
        raiz = tkinter.Tk()
        raiz.withdraw()
        messagebox.showerror("Telemetria GT7 — não abriu",
                             detalhe[-1500:] + "\n\nDetalhes em logs/abertura.log")
        raiz.destroy()
    except Exception:
        pass


try:
    import gt7_monitor
    codigo = gt7_monitor.main()
except SystemExit as fim:
    codigo = fim.code
except Exception:
    _falhou(traceback.format_exc())
    codigo = 1
sys.exit(codigo)

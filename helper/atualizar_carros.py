"""Baixa a base atualizada de carros, fabricantes e circuitos do GT7.

A cada update do jogo entram carros novos; rode isto para atualizar
`dados/cars.csv`, `dados/maker.csv` e `dados/course.csv`.

    python helper/atualizar_carros.py
"""

from __future__ import annotations

import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gt7 import cars  # noqa: E402
from gt7 import tracks  # noqa: E402


def baixar(url: str, destino: str) -> int:
    req = urllib.request.Request(url, headers={"User-Agent": "gt7-telemetria/0.1"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        conteudo = resp.read()
    if not conteudo.startswith(b"ID,"):
        raise ValueError("resposta inesperada de %s (nao parece um CSV)" % url)
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    with open(destino, "wb") as fh:
        fh.write(conteudo)
    return conteudo.count(b"\n")


def main() -> int:
    for url, destino in ((cars.CARS_URL, cars.CARS_CSV),
                         (cars.MAKER_URL, cars.MAKER_CSV),
                         (tracks.COURSE_URL, tracks.COURSE_CSV)):
        try:
            linhas = baixar(url, destino)
            print("OK  %-14s %d linhas" % (os.path.basename(destino), linhas))
        except Exception as exc:
            print("ERRO %s: %s" % (os.path.basename(destino), exc))
            return 1
    cars.reload()
    print(cars.status())
    print("%d circuitos na base" % len(tracks.catalogo()))
    return 0


if __name__ == "__main__":
    sys.exit(main())

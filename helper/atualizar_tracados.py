"""Baixa os traçados de referência do gt-telemetry, para reconhecer a pista
pela posição do carro.

O projeto zetetos/gt-telemetry (MIT) publica, para 85 traçados do GT7, uma
volta gravada em coordenadas do jogo, arredondadas numa grade de 16 m. Este
script baixa todos, junta num arquivo compacto em `dados/` e guarda a licença
ao lado:

    python helper/atualizar_tracados.py

Rode de novo quando o jogo ganhar pistas novas.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.parse
import urllib.request
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from gt7 import tracks  # noqa: E402

REPO = "zetetos/gt-telemetry"
PASTA = "pkg/circuits/inventory"
API = "https://api.github.com/repos/%s/contents/%s?ref=main" % (REPO, PASTA)
RAW = "https://raw.githubusercontent.com/%s/main/" % REPO


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "gt7-telemetria/0.1"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read()


def compactar(d: dict) -> dict:
    """Um arquivo do inventário deles → o que o reconhecimento usa.

    Fica só o plano x-z (a altura não ajuda a separar pistas) e a sequência
    de células na ordem da volta, sem repetir a mesma célula seguida: a
    ordem é o que diz o sentido em que a pista é percorrida.
    """
    celulas = []
    for c in d.get("coordinates", []):
        p = [int(c["x"]), int(c["z"])]
        if not celulas or celulas[-1] != p:
            celulas.append(p)
    largada = d.get("startLine") or {}
    return {"id": d.get("id", ""), "nome": d.get("variation") or d.get("name", ""),
            "comprimento": d.get("length", 0),
            "largada": [int(largada.get("x", 0)), int(largada.get("z", 0))],
            "celulas": celulas}


def main() -> int:
    try:
        lista = json.loads(_get(API).decode("utf-8"))
        arquivos = sorted(i["path"] for i in lista if i["name"].endswith(".json"))
    except Exception as exc:
        print("ERRO ao listar %s: %s" % (API, exc))
        return 1
    tracados = []
    for caminho in arquivos:
        try:
            # nomes com acento (Autódromo, Nürburgring) precisam ir codificados
            url = RAW + urllib.parse.quote(caminho)
            tracados.append(compactar(json.loads(_get(url).decode("utf-8"))))
        except Exception as exc:
            print("ERRO %s: %s" % (caminho, exc))
            return 1
    try:
        licenca = _get(RAW + "LICENSE").decode("utf-8")
    except Exception as exc:
        print("ERRO ao baixar a licença: %s" % exc)
        return 1

    saida = {
        "fonte": "https://github.com/%s (%s)" % (REPO, PASTA),
        "licenca": "MIT — ver LICENCA-gt-telemetry.txt",
        "baixado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "grade_m": 16,
        "tracados": tracados,
    }
    with open(tracks.TRACADOS_JSON, "w", encoding="utf-8") as fh:
        json.dump(saida, fh, ensure_ascii=False, separators=(",", ":"))
    with open(tracks.TRACADOS_LICENCA, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("Os traçados em tracados_gt_telemetry.json vêm de\n"
                 "https://github.com/%s, sob esta licença:\n\n" % REPO)
        fh.write(licenca)
    tracks.recarregar_tracados()
    print("OK  %d traçados → %s (%d KB)"
          % (len(tracados), os.path.basename(tracks.TRACADOS_JSON),
             os.path.getsize(tracks.TRACADOS_JSON) // 1024))
    return 0


if __name__ == "__main__":
    sys.exit(main())

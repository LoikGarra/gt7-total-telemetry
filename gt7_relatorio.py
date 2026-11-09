"""Gera o relatório de uma sessão gravada, sem abrir a interface.

Exemplos:
    python gt7_relatorio.py --listar
    python gt7_relatorio.py                          # usa a sessão mais recente
    python gt7_relatorio.py sessoes/interlagos_*.db
    python gt7_relatorio.py --excluir 1 7            # tira voltas do relatório
    python gt7_relatorio.py --incluir 1 --abrir
"""

from __future__ import annotations

import argparse
import glob
import os
import sys
import webbrowser

from gt7 import analysis as an
from gt7 import log
from gt7 import report as rep
from gt7 import session as ses

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover
    pass


def listar() -> int:
    sessoes = ses.listar_sessoes()
    if not sessoes:
        print("Nenhuma sessão gravada em %s" % ses.SESSION_DIR)
        return 1
    print("%-34s %-22s %-26s %s" % ("ARQUIVO", "PISTA", "CARRO", "VOLTAS"))
    for s in sessoes:
        print("%-34s %-22s %-26s %d"
              % (s["arquivo"][:34], (s["pista"] or "-")[:22],
                 (s["car_name"] or "-")[:26], s["voltas"]))
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Relatório de sessão do GT7")
    ap.add_argument("arquivo", nargs="?", help="arquivo .db da sessão")
    ap.add_argument("--listar", action="store_true", help="lista as sessões gravadas")
    ap.add_argument("--incluir", nargs="*", type=int, metavar="N",
                    help="números de volta a INCLUIR no relatório")
    ap.add_argument("--excluir", nargs="*", type=int, metavar="N",
                    help="números de volta a EXCLUIR do relatório")
    ap.add_argument("--saida", default=None, help="caminho do HTML de saída")
    ap.add_argument("--abrir", action="store_true", help="abre no navegador ao final")
    args = ap.parse_args()
    log.configurar("relatorio", console=True)

    if args.listar:
        return listar()

    caminho = args.arquivo
    if caminho and any(c in caminho for c in "*?"):
        achados = sorted(glob.glob(caminho))
        caminho = achados[-1] if achados else None
    if not caminho:
        sessoes = ses.listar_sessoes()
        if not sessoes:
            print("Nenhuma sessão gravada. Abra uma sessão no gt7_monitor.py primeiro.")
            return 1
        caminho = sessoes[0]["caminho"]
        print("Usando a sessão mais recente: %s" % os.path.basename(caminho))
    if not os.path.exists(caminho):
        print("Arquivo não encontrado: %s" % caminho)
        return 1

    sessao = ses.carregar(caminho)

    if args.excluir:
        for v in sessao.voltas:
            if v.numero in args.excluir:
                v.incluida = False
    if args.incluir:
        for v in sessao.voltas:
            if v.numero in args.incluir:
                v.incluida = True
                v.parcial = False
    if args.excluir or args.incluir:
        ses.atualizar_inclusao(caminho,
                               {v.id: v.incluida for v in sessao.voltas if v.id})

    print("\n%s · %s · %s"
          % (sessao.pista or "pista não informada",
             sessao.car_name or "carro desconhecido",
             sessao.pneu or "pneu não informado"))
    print("%-16s %-11s %-10s %-10s %s" % ("VOLTA", "TEMPO", "DISTÂNCIA",
                                          "VEL. MÁX", "NO RELATÓRIO"))
    ordens = an.ordens_se_repetem(sessao.voltas)
    for v in sessao.voltas:
        st = an.estatisticas_volta(v)
        if not st:
            continue
        marca = "sim" if v.incluida and not v.parcial else "não"
        rot = an.nome_volta(v, ordens, maiuscula=True) + (" (parcial)" if v.parcial else "")
        print("%-16s %-11s %-10s %-10s %s"
              % (rot, st["tempo_str"], "%.0f m" % st["distancia_m"],
                 "%.1f km/h" % st["vel_max"], marca))

    resumo = an.resumo_sessao(sessao)
    if not resumo.get("voltas"):
        print("\nNenhuma volta marcada para o relatório. Use --incluir.")
        return 1
    print("\nmelhor %s · teórica %s · média %s · %d voltas no relatório"
          % (an.ms_para_str(resumo["melhor_ms"]),
             an.ms_para_str(resumo["teorica_ms"]),
             an.ms_para_str(resumo["media_ms"]), resumo["voltas"]))

    saida = rep.gerar(sessao, args.saida)
    print("Relatório gerado: %s" % saida)
    if args.abrir:
        webbrowser.open("file://" + os.path.abspath(saida))
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Investiga os campos ainda não identificados do pacote do GT7.

O protocolo foi todo mapeado por engenharia reversa da comunidade. Sobraram
algumas regiões cujo significado ninguém publicou ainda — principalmente os
32 bytes em 0xD4..0xF3. Este script coleta uma amostra e responde, para cada
campo desconhecido:

  * ele muda, ou é sempre zero / constante?
  * lido como float faz sentido? e como int32? e como 4 bytes separados?
  * com quais campos conhecidos ele mais se correlaciona?

Um campo que correlaciona ~1,00 com, por exemplo, `wheel_rps_fl` é quase
certamente uma variação daquela grandeza.

Uso:
    python gt7_desconhecidos.py 192.168.0.10 --segundos 60
    python gt7_desconhecidos.py --csv sessoes/sessao_20260905_181500.csv

Dica: para valer, dirija durante a coleta e varie o máximo possível —
acelere, freie forte, passe em zebra, esterce para os dois lados, suba e
desça marchas. Campo que só muda em situação específica não aparece se o
carro ficar parado no box.
"""

from __future__ import annotations

import argparse
import csv
import math
import os
import struct
import sys
import time
from typing import Any, Dict, List, Sequence

from gt7 import protocol as proto
from gt7.client import GT7Client

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover
    pass

# campos que a comunidade ainda não identificou
CAMPOS_DESCONHECIDOS = (
    ["padding"]
    + ["unknown_float_%d" % i for i in range(1, 9)]
    + ["powertrain_type_flag", "no_gas_consumption", "unknown_float_11"]
)


# ---------------------------------------------------------------------------
# estatística (sem numpy, para não criar dependência)
# ---------------------------------------------------------------------------
def media(v: Sequence[float]) -> float:
    return sum(v) / len(v) if v else 0.0


def desvio(v: Sequence[float]) -> float:
    if len(v) < 2:
        return 0.0
    m = media(v)
    return math.sqrt(sum((x - m) ** 2 for x in v) / (len(v) - 1))


def assinatura_temporal(v: Sequence[float], hz: float = 60.0) -> str:
    """Descreve como o sinal se comporta no tempo, não só na distribuição.

    Distingue um valor "de nível" (pedal, temperatura) de um sinal oscilatório
    (vibração, ressonância de suspensão/transmissão), que é justamente o que a
    correlação simples não enxerga.
    """
    n = len(v)
    if n < 30:
        return ""
    # remove a tendência com média móvel curta para achar a oscilação
    janela = max(3, int(hz / 4))
    detrend = []
    for i in range(n):
        ini, fim = max(0, i - janela), min(n, i + janela + 1)
        detrend.append(v[i] - media(v[ini:fim]))

    cruzamentos = sum(1 for i in range(1, n)
                      if (detrend[i - 1] < 0) != (detrend[i] < 0))
    freq = cruzamentos * hz / (2.0 * n) if n else 0.0

    # Só faz sentido falar em frequência se a parte rápida tiver amplitude de
    # verdade. Num sinal liso o resíduo é numérico e troca de sinal o tempo
    # todo, o que produz uma "frequência" alta que não existe.
    dp_total = desvio(v)
    dp_rapido = desvio(detrend)
    fracao = dp_rapido / dp_total if dp_total > 0 else 0.0

    # autocorrelação de defasagem 1: perto de 1 = suave, perto de 0 = ruído
    r1 = pearson(v[:-1], v[1:])

    partes = ["  assinatura: autocorrelação(1 amostra) = %.3f" % r1]
    if fracao > 0.15 and freq > 1.0:
        partes.append(" | OSCILA a ~%.1f Hz com %.0f%% da variação na parte "
                      "rápida -> vibração/ressonância, não é um nível"
                      % (freq, 100 * fracao))
    elif r1 < 0.5:
        partes.append(" -> ruidoso, quase sem memória entre amostras")
    else:
        partes.append(" -> liso (apenas %.0f%% da variação é rápida); varia devagar,"
                      " tipo nível/rampa" % (100 * fracao))
    return "".join(partes)


def pearson(a: Sequence[float], b: Sequence[float]) -> float:
    n = min(len(a), len(b))
    if n < 3:
        return 0.0
    ma, mb = media(a[:n]), media(b[:n])
    num = sa = sb = 0.0
    for i in range(n):
        da, db = a[i] - ma, b[i] - mb
        num += da * db
        sa += da * da
        sb += db * db
    if sa <= 0 or sb <= 0:
        return 0.0
    return num / math.sqrt(sa * sb)


# ---------------------------------------------------------------------------
# coleta
# ---------------------------------------------------------------------------
def coletar_ao_vivo(ip: str, ptype: str, segundos: float) -> tuple:
    """Captura na taxa cheia (60 Hz) usando o callback do cliente."""
    amostras: List[Dict[str, Any]] = []
    brutos: List[bytes] = []
    coletando = {"ativo": False}

    def ao_receber(d: Dict[str, Any]) -> None:
        if coletando["ativo"]:
            amostras.append(d)

    cli = GT7Client(ip, packet_type=ptype, on_packet=ao_receber)
    cli.start()
    print("Aguardando pacotes de %s..." % ip)
    t0 = time.monotonic()
    inicio = None
    try:
        while True:
            time.sleep(0.25)
            snap = cli.snapshot()
            if snap["data"] is None:
                if time.monotonic() - t0 > 15:
                    print("Nenhum pacote em 15 s. Verifique IP/rede/jogo em pista.")
                    break
                continue
            if inicio is None:
                inicio = time.monotonic()
                coletando["ativo"] = True
                print("Recebendo pacote %s. Dirija variando bastante por %.0f s...\n"
                      % (snap["detected_type"], segundos))
            decorrido = time.monotonic() - inicio
            sys.stdout.write("\r  %5d amostras | %5.1f s | %6.1f km/h | %5.0f rpm  "
                             % (len(amostras), decorrido, snap["data"]["speed_kmh"],
                                snap["data"]["engine_rpm"]))
            sys.stdout.flush()
            if decorrido >= segundos:
                break
    except KeyboardInterrupt:
        print("\nColeta interrompida.")
    finally:
        coletando["ativo"] = False
        snap = cli.snapshot()
        if snap["plain"]:
            brutos.append(snap["plain"])
        cli.stop()
    print()
    return amostras, brutos


def salvar_csv(amostras: List[Dict[str, Any]], caminho: str) -> None:
    """Grava as amostras coletadas para reanálise posterior (--csv)."""
    pasta = os.path.dirname(os.path.abspath(caminho))
    if pasta:
        os.makedirs(pasta, exist_ok=True)
    colunas = [k for k in amostras[0] if k != "flags_decoded"]
    with open(caminho, "w", newline="", encoding="utf-8") as fh:
        w = csv.writer(fh, delimiter=";")
        w.writerow(colunas)
        for a in amostras:
            w.writerow([a[k].hex() if isinstance(a.get(k), (bytes, bytearray))
                        else a.get(k) for k in colunas])
    print("Amostras salvas em %s (%d linhas, %d colunas)"
          % (caminho, len(amostras), len(colunas)))


def carregar_csv(caminho: str) -> tuple:
    with open(caminho, newline="", encoding="utf-8") as fh:
        linhas = list(csv.DictReader(fh, delimiter=";"))
    amostras = []
    for linha in linhas:
        d: Dict[str, Any] = {}
        for k, v in linha.items():
            if v is None or v == "":
                continue
            try:
                d[k] = float(v) if ("." in v or "e" in v.lower()) else int(v)
            except ValueError:
                d[k] = v
        amostras.append(d)
    return amostras, []


# ---------------------------------------------------------------------------
# análise
# ---------------------------------------------------------------------------
def numericos(amostras: List[Dict[str, Any]]) -> Dict[str, List[float]]:
    """Séries numéricas conhecidas que efetivamente variam na amostra."""
    colunas: Dict[str, List[float]] = {}
    for chave in amostras[0]:
        if chave in CAMPOS_DESCONHECIDOS or chave == "flags_decoded":
            continue
        valores = []
        for a in amostras:
            v = a.get(chave)
            if isinstance(v, bool) or not isinstance(v, (int, float)):
                valores = []
                break
            valores.append(float(v))
        if valores and desvio(valores) > 1e-9:
            colunas[chave] = valores
    return colunas


def analisar(amostras: List[Dict[str, Any]], brutos: List[bytes],
             minimo_kmh: float = 3.0) -> None:
    ptype = amostras[0].get("packet_type", proto.PACKET_C)
    if ptype not in proto.FIELD_OFFSETS:
        ptype = proto.PACKET_C
    offsets = proto.FIELD_OFFSETS[ptype]

    # ATENÇÃO METODOLÓGICA: com o carro parado quase tudo fica congelado, e o
    # degrau do instante em que ele para faz qualquer par de sinais parecer
    # correlacionado. Analisar só o trecho em movimento evita esse falso
    # positivo (foi ele que já produziu r = 0,978 com clutch_engagement).
    total = len(amostras)
    if minimo_kmh > 0:
        moveis = [a for a in amostras if float(a.get("speed_kmh") or 0) >= minimo_kmh]
    else:
        moveis = amostras
    descartadas = total - len(moveis)
    if len(moveis) < 30:
        print("AVISO: só %d amostras acima de %.0f km/h — o carro ficou parado "
              "quase o tempo todo.\nAs correlações abaixo usam a amostra inteira "
              "e NÃO são confiáveis." % (len(moveis), minimo_kmh))
        moveis = amostras
        descartadas = 0

    conhecidos = numericos(moveis)

    print("=" * 78)
    print("ANÁLISE DOS CAMPOS DESCONHECIDOS")
    print("%d amostras | pacote %s | %d campos conhecidos que variam na amostra"
          % (len(moveis), ptype, len(conhecidos)))
    if descartadas:
        print("%d amostras descartadas por estarem abaixo de %.0f km/h "
              "(carro parado distorce a correlação)" % (descartadas, minimo_kmh))
    print("=" * 78)
    amostras = moveis

    achados = []
    for campo in CAMPOS_DESCONHECIDOS:
        if campo not in amostras[0]:
            continue
        off = offsets.get(campo)
        valores = [float(a[campo]) for a in amostras
                   if isinstance(a.get(campo), (int, float))]
        if not valores:
            continue

        print("\n%s   (offset 0x%03X)" % (campo, off if off is not None else 0))
        print("-" * 78)

        distintos = len(set(valores))
        zeros = sum(1 for v in valores if v == 0.0)
        print("  como float : min %-14.6g max %-14.6g média %-14.6g dp %.6g"
              % (min(valores), max(valores), media(valores), desvio(valores)))
        print("  valores distintos: %d de %d amostras  |  zeros: %d (%.0f%%)"
              % (distintos, len(valores), zeros, 100.0 * zeros / len(valores)))

        # os mesmos 4 bytes lidos de outras formas
        if brutos and off is not None and proto.FIELD_BY_NAME[campo].code == "f":
            b = brutos[-1][off:off + 4]
            print("  últimos bytes: %s  ->  int32 %d | uint32 %d | bytes %s"
                  % (b.hex(" ").upper(), struct.unpack("<i", b)[0],
                     struct.unpack("<I", b)[0], list(b)))

        if distintos == 1:
            print("  >> CONSTANTE em %g. Provavelmente reservado/não usado nesta versão."
                  % valores[0])
            continue
        if desvio(valores) < 1e-9:
            print("  >> praticamente constante.")
            continue

        assinatura = assinatura_temporal(valores)
        if assinatura:
            print(assinatura)

        ranking = []
        for nome, serie in conhecidos.items():
            r = pearson(valores, serie)
            if not math.isnan(r):
                ranking.append((abs(r), r, nome))
        ranking.sort(reverse=True)

        print("  >> VARIA. Correlações mais fortes com campos conhecidos:")
        for _abs_r, r, nome in ranking[:6]:
            rotulo = (proto.FIELD_BY_NAME[nome].label
                      if nome in proto.FIELD_BY_NAME else "(calculado)")
            print("       %+.3f  %-26s %-26s %s"
                  % (r, nome, rotulo, "#" * int(abs(r) * 28)))
        if ranking and ranking[0][0] > 0.98:
            print("       ^ correlação quase perfeita: forte candidato a ser a mesma")
            print("         grandeza (ou uma escala dela).")
            achados.append((campo, ranking[0][2], ranking[0][1]))
        elif ranking and ranking[0][0] > 0.7:
            achados.append((campo, ranking[0][2], ranking[0][1]))

    print("\n" + "=" * 78)
    if achados:
        print("PISTAS ENCONTRADAS:")
        for campo, nome, r in achados:
            print("  %-20s ~ %-24s (r = %+.3f)" % (campo, nome, r))
    else:
        print("Nenhum campo desconhecido variou o suficiente nesta amostra.")
    print("""
Como interpretar:
  |r| > 0,98   quase certamente a mesma grandeza de outro campo
  |r| 0,7-0,9  relacionado (outra roda, versao filtrada, derivada)
  |r| < 0,3    independente; precisa de teste dirigido

Teste dirigido: repita a coleta isolando UMA variavel (so estercar parado,
so frear em linha reta, so passar em zebra, so ligar/desligar o ABS) e veja
qual campo desconhecido reage. Foi assim que o resto do protocolo foi mapeado.""")
    print("=" * 78)


def main() -> int:
    ap = argparse.ArgumentParser(description="Investiga campos desconhecidos do GT7")
    ap.add_argument("ip", nargs="?", help="IP do PlayStation")
    ap.add_argument("--type", default="auto", choices=["auto", "A", "B", "~", "C"])
    ap.add_argument("--segundos", type=float, default=60.0,
                    help="tempo de coleta ao vivo (padrão 60)")
    ap.add_argument("--csv", default=None,
                    help="analisa um CSV já gravado em vez de capturar ao vivo")
    ap.add_argument("--minimo-kmh", type=float, default=3.0, metavar="KMH",
                    help="ignora amostras abaixo desta velocidade; com o carro "
                         "parado tudo congela e a correlacao vira artefato "
                         "(padrao 3; use 0 para analisar tudo)")
    ap.add_argument("--salvar", default=None, metavar="ARQUIVO.CSV",
                    help="salva as amostras coletadas para reanalisar depois "
                         "sem precisar dirigir de novo")
    args = ap.parse_args()

    if args.csv:
        if not os.path.exists(args.csv):
            print("arquivo não encontrado: %s" % args.csv)
            return 1
        amostras, brutos = carregar_csv(args.csv)
        print("Carregadas %d amostras de %s" % (len(amostras), args.csv))
    elif args.ip:
        amostras, brutos = coletar_ao_vivo(args.ip, args.type, args.segundos)
    else:
        ap.error("informe o IP do PlayStation ou --csv")
        return 1

    if len(amostras) < 10:
        print("Amostras insuficientes (%d) para analisar." % len(amostras))
        return 1

    if args.salvar:
        salvar_csv(amostras, args.salvar)

    analisar(amostras, brutos, minimo_kmh=args.minimo_kmh)
    return 0


if __name__ == "__main__":
    sys.exit(main())

"""Captura de telemetria do GT7 no terminal (sem interface grafica).

Exemplos:
    python gt7_console.py 192.168.0.10                 # linha de status ao vivo
    python gt7_console.py 192.168.0.10 --dump          # imprime TODOS os campos e sai
    python gt7_console.py 192.168.0.10 --csv sessao.csv
    python gt7_console.py 127.0.0.1 --dump             # com o gt7_simulator.py rodando
"""

from __future__ import annotations

import argparse
import csv
import sys
import time
from typing import Any, Dict

from gt7 import log
from gt7 import protocol as proto
from gt7.client import GT7Client

try:  # o terminal do Windows nem sempre e UTF-8
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # pragma: no cover
    pass


def dump_all(data: Dict[str, Any]) -> None:
    ptype = data["packet_type"]
    offsets = proto.FIELD_OFFSETS[ptype]
    print("=" * 92)
    print("Pacote tipo %s - %d bytes - %d campos" % (ptype, data["packet_size"],
                                                     len(proto.LAYOUTS[ptype])))
    print("=" * 92)
    last_group = None
    for field in proto.LAYOUTS[ptype]:
        if field.group != last_group:
            last_group = field.group
            print("\n[%s]" % field.group)
        value = data[field.name]
        if isinstance(value, (bytes, bytearray)):
            shown = "%s (%s)" % (value.hex(" ").upper(),
                                 value.decode("ascii", "replace").replace("\x00", "."))
        elif isinstance(value, float):
            shown = "%.6f" % value
        else:
            shown = str(value)
        print("  0x%03X  %-28s %-24s %-8s %s" % (offsets[field.name], field.name,
                                                 shown, field.unit, field.note))

    print("\n[Valores calculados]")
    skip = set(offsets) | {"flags_decoded", "packet_type", "packet_size"}
    for key in sorted(data):
        if key in skip:
            continue
        value = data[key]
        shown = "%.6f" % value if isinstance(value, float) else str(value)
        print("  %-38s %s" % (key, shown))

    print("\n[Flags ativas]")
    active = [label for bit, name, label in proto.FLAGS if data["flags_decoded"][name]]
    print("  " + (", ".join(active) if active else "nenhuma"))


def main() -> int:
    ap = argparse.ArgumentParser(description="Telemetria GT7 no terminal")
    ap.add_argument("ip", help="IP do PlayStation (ou 127.0.0.1 com o simulador)")
    ap.add_argument("--type", default="auto", choices=["auto", "A", "B", "~", "C"])
    ap.add_argument("--dump", action="store_true",
                    help="imprime todos os campos do primeiro pacote e sai")
    ap.add_argument("--csv", default=None, help="grava todos os pacotes em CSV")
    ap.add_argument("--seconds", type=float, default=0.0,
                    help="encerra após N segundos (0 = infinito)")
    args = ap.parse_args()
    log.configurar("console", console=True)

    print("Salsa20: %s | escutando UDP %d | heartbeat '%s' para %s:%d"
          % (proto.SALSA20_BACKEND, proto.TELEMETRY_PORT,
             args.type, args.ip, proto.HEARTBEAT_PORT))

    writer = None
    csv_file = None
    fields: list = []

    def on_packet(data: Dict[str, Any]) -> None:
        nonlocal writer, csv_file, fields
        if args.csv and writer is None:
            csv_file = open(args.csv, "w", newline="", encoding="utf-8")
            writer = csv.writer(csv_file, delimiter=";")
            fields = [f.name for f in proto.LAYOUTS[data["packet_type"]]]
            fields += [k for k in sorted(data)
                       if k not in fields and k != "flags_decoded"]
            writer.writerow(fields)
        if writer is not None:
            writer.writerow([
                data[k].hex() if isinstance(data.get(k), (bytes, bytearray))
                else data.get(k) for k in fields
            ])

    client = GT7Client(args.ip, packet_type=args.type, on_packet=on_packet)
    client.start()

    t0 = time.monotonic()
    try:
        while True:
            time.sleep(0.2)
            snap = client.snapshot()
            data = snap["data"]

            if args.dump:
                if data:
                    dump_all(data)
                    break
                if time.monotonic() - t0 > 15:
                    print("Nenhum pacote recebido em 15 s. Verifique IP, rede e "
                          "se o jogo esta em uma corrida/tela de pista.")
                    break
                continue

            if data:
                sys.stdout.write(
                    "\r%s %s | %5.1f km/h | %6.0f rpm | M%s | acel %3.0f%% "
                    "freio %3.0f%% | volta %d | %.0f Hz | pac %d perd %d   "
                    % (snap["state"], snap["detected_type"], data["speed_kmh"],
                       data["engine_rpm"], data["current_gear"], data["throttle_pct"],
                       data["brake_pct"], data["lap_count"], snap["rate"],
                       snap["packets_decoded"], snap["packets_lost"]))
            else:
                sys.stdout.write("\r%s (heartbeat '%s' enviado %d vezes)   "
                                 % (snap["state"], snap["heartbeat_char"],
                                    snap["heartbeats_sent"]))
            sys.stdout.flush()

            if args.seconds and time.monotonic() - t0 > args.seconds:
                break
    except KeyboardInterrupt:
        pass
    finally:
        client.stop()
        if csv_file:
            csv_file.close()
            print("\nCSV gravado em %s" % args.csv)
        print()
    return 0


if __name__ == "__main__":
    sys.exit(main())

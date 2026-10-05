"""Tradução do `car_code` do pacote para o nome do carro.

O pacote traz apenas o id interno do veículo (campo `car_code`, offset 0x124).
A tabela id -> nome não vem na telemetria: ela é extraída dos arquivos do jogo
pela comunidade e publicada em ddm999/gt7info.

Os CSVs ficam em `dados/` e podem ser atualizados a qualquer momento com:

    python helper/atualizar_carros.py
"""

from __future__ import annotations

import csv
import os
from typing import Dict, NamedTuple, Optional

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "dados")
CARS_CSV = os.path.join(DATA_DIR, "cars.csv")
MAKER_CSV = os.path.join(DATA_DIR, "maker.csv")

CARS_URL = "https://ddm999.github.io/gt7info/data/db/cars.csv"
MAKER_URL = "https://ddm999.github.io/gt7info/data/db/maker.csv"


class Car(NamedTuple):
    code: int
    short_name: str   # "180SX Type X '96"
    maker_id: int
    maker: str        # "Nissan"

    @property
    def full_name(self) -> str:
        return ("%s %s" % (self.maker, self.short_name)).strip()


_cars: Optional[Dict[int, Car]] = None
_load_error = ""


def _load() -> Dict[int, Car]:
    global _cars, _load_error
    if _cars is not None:
        return _cars

    makers: Dict[int, str] = {}
    cars: Dict[int, Car] = {}
    try:
        with open(MAKER_CSV, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                makers[int(row["ID"])] = row["Name"]
    except (OSError, ValueError, KeyError) as exc:
        _load_error = "maker.csv: %s" % exc

    try:
        with open(CARS_CSV, newline="", encoding="utf-8") as fh:
            for row in csv.DictReader(fh):
                code = int(row["ID"])
                maker_id = int(row["Maker"])
                cars[code] = Car(code, row["ShortName"].strip(), maker_id,
                                 makers.get(maker_id, ""))
    except (OSError, ValueError, KeyError) as exc:
        _load_error = "cars.csv: %s" % exc

    _cars = cars
    return _cars


def get(car_code: int) -> Optional[Car]:
    """Retorna o carro, ou None se o id não estiver na base."""
    return _load().get(int(car_code))


def name(car_code: int) -> str:
    """Nome completo do carro, ou 'id N (desconhecido)' se não estiver na base."""
    car = get(car_code)
    if car:
        return car.full_name
    return "id %d (fora da base)" % int(car_code)


def count() -> int:
    return len(_load())


def status() -> str:
    n = count()
    if n:
        return "%d carros carregados de dados/cars.csv" % n
    return "base de carros indisponível (%s)" % (_load_error or "arquivo ausente")


def reload() -> None:
    """Força recarregar os CSVs (usar depois de atualizar os arquivos)."""
    global _cars, _load_error
    _cars = None
    _load_error = ""
    _load()

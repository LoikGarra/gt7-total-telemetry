"""Protocolo de telemetria UDP do Gran Turismo 7 (PS4/PS5).

Resumo do funcionamento
-----------------------
1. O PC envia um "heartbeat" (1 byte ASCII) para o console na porta UDP 33739.
2. O console passa a transmitir pacotes cifrados a 60 Hz para a porta 33740 do
   IP que enviou o heartbeat.
3. O heartbeat precisa ser reenviado a cada ~1000 pacotes (~16 s) ou a
   transmissao para.
4. Cada pacote e cifrado com Salsa20, chave = os 32 primeiros bytes da string
   "Simulator Interface Packet GT7 ver 0.0".
   O nonce sai do próprio pacote: iv1 = uint32 LE em 0x40,
   iv2 = iv1 XOR <constante do tipo de pacote>, nonce = iv2(LE) + iv1(LE).
5. Apos decifrar, os 4 primeiros bytes devem ser 0x47375330 ("0S7G").

Tipos de pacote (o byte do heartbeat define qual):
   A  -> 296 bytes  (formato original)
   B  -> 316 bytes  (update 1.42: volante + sway/heave/surge)
   ~  -> 344 bytes  (update 1.42: entradas filtradas, torque vetorial, energia)
   C  -> 368 bytes  (update ~1.68: tipo de piso, volta atual em ms, entre-eixos)

Referências: Nenkai/PDTools, MacManley/gt7-udp, snipem/gt7dashboard,
threads da GTPlanet sobre telemetria UDP do GT7.
"""

from __future__ import annotations

import os
import struct
from typing import Any, Dict, List, NamedTuple, Optional

from . import cars

# ---------------------------------------------------------------------------
# Constantes de rede / cripto
# ---------------------------------------------------------------------------

HEARTBEAT_PORT = 33739          # porta do console (destino do heartbeat)
TELEMETRY_PORT = 33740          # porta local onde recebemos os pacotes
SALSA20_KEY = b"Simulator Interface Packet GT7 ver 0.0"[:32]
PACKET_MAGIC = 0x47375330       # "0S7G" após decifrar

PACKET_A = "A"
PACKET_B = "B"
PACKET_TILDE = "~"
PACKET_C = "C"

# tamanho do datagrama -> tipo de pacote
SIZE_TO_TYPE: Dict[int, str] = {
    296: PACKET_A,
    316: PACKET_B,
    344: PACKET_TILDE,
    368: PACKET_C,
}
TYPE_TO_SIZE: Dict[str, int] = {v: k for k, v in SIZE_TO_TYPE.items()}

# constante XOR usada para derivar o nonce, por tipo de pacote
IV_XOR: Dict[str, int] = {
    PACKET_A: 0xDEADBEAF,
    PACKET_B: 0xDEADBEEF,
    PACKET_TILDE: 0x55FABB4F,
    PACKET_C: 0xDEADBEEF,
}

# ordem de tentativa quando o tipo e "auto" (do mais rico para o mais basico)
AUTO_ORDER = (PACKET_C, PACKET_TILDE, PACKET_B, PACKET_A)


# ---------------------------------------------------------------------------
# Salsa20: usa pycryptodome se existir, senao o fallback puro-Python
# ---------------------------------------------------------------------------

try:  # pragma: no cover - depende do ambiente
    from Crypto.Cipher import Salsa20 as _PyCryptoSalsa20

    def _salsa20_xor(data: bytes, nonce: bytes, key: bytes) -> bytes:
        return _PyCryptoSalsa20.new(key=key, nonce=nonce).decrypt(data)

    SALSA20_BACKEND = "pycryptodome"
except ImportError:  # pragma: no cover
    from .salsa20 import salsa20_xor as _salsa20_xor  # type: ignore

    SALSA20_BACKEND = "puro-Python"


# ---------------------------------------------------------------------------
# Descricao declarativa do layout binario
# ---------------------------------------------------------------------------

class Field(NamedTuple):
    name: str       # chave usada no dicionario de saida
    code: str       # codigo struct (little-endian, sem alinhamento)
    group: str      # grupo para exibicao na UI
    label: str      # rotulo legivel
    unit: str       # unidade
    note: str = ""  # observacao


G_ID = "Identificação"
G_MOV = "Posição e movimento"
G_ENG = "Motor e powertrain"
G_RACE = "Corrida e voltas"
G_IN = "Entradas do piloto"
G_TYRE = "Pneus e rodas"
G_SUS = "Suspensão e pista"
G_TRANS = "Transmissão"
G_UNK = "Desconhecidos / reservados"
G_B = "Extras do pacote B"
G_T = "Extras do pacote ~"
G_C = "Extras do pacote C"

GROUP_ORDER = [
    G_ID, G_MOV, G_ENG, G_TRANS, G_IN, G_TYRE, G_SUS, G_RACE,
    G_B, G_T, G_C, G_UNK,
]

# --- Pacote A (296 bytes) --------------------------------------------------
FIELDS_A: List[Field] = [
    Field("magic", "i", G_ID, "Magic", "", "0x47375330 identifica o GT7"),
    Field("position_x", "f", G_MOV, "Posição X", "m"),
    Field("position_y", "f", G_MOV, "Posição Y", "m"),
    Field("position_z", "f", G_MOV, "Posição Z", "m"),
    Field("velocity_x", "f", G_MOV, "Velocidade mundo X", "m/s"),
    Field("velocity_y", "f", G_MOV, "Velocidade mundo Y", "m/s"),
    Field("velocity_z", "f", G_MOV, "Velocidade mundo Z", "m/s"),
    Field("rotation_pitch", "f", G_MOV, "Rotação pitch", "-1..1"),
    Field("rotation_yaw", "f", G_MOV, "Rotação yaw", "-1..1"),
    Field("rotation_roll", "f", G_MOV, "Rotação roll", "-1..1"),
    Field("orientation_north", "f", G_MOV, "Orientação p/ norte", "1=N 0=S"),
    Field("angular_velocity_x", "f", G_MOV, "Vel. angular X", "rad/s"),
    Field("angular_velocity_y", "f", G_MOV, "Vel. angular Y", "rad/s"),
    Field("angular_velocity_z", "f", G_MOV, "Vel. angular Z", "rad/s"),
    Field("body_height", "f", G_MOV, "Altura da carroceria", "m"),
    Field("engine_rpm", "f", G_ENG, "RPM do motor", "rpm"),
    Field("iv_seed", "4s", G_ID, "Semente do IV", "bytes", "usada no nonce Salsa20"),
    Field("fuel_level", "f", G_ENG, "Combustível atual", "L", "100 = 100% em elétricos"),
    Field("fuel_capacity", "f", G_ENG, "Capacidade de combustível", "L", "0 = eletrico, 5 = kart"),
    Field("speed_mps", "f", G_MOV, "Velocidade", "m/s"),
    Field("boost_raw", "f", G_ENG, "Turbo (bruto)", "", "subtrair 1 e multiplicar por 100 kPa"),
    Field("oil_pressure", "f", G_ENG, "Pressão do óleo", "bar"),
    Field("water_temp", "f", G_ENG, "Temp. da água", "C", "constante 85 no GT7"),
    Field("oil_temp", "f", G_ENG, "Temp. do óleo", "C", "constante 110 no GT7"),
    Field("tyre_temp_fl", "f", G_TYRE, "Temp. pneu DE", "C"),
    Field("tyre_temp_fr", "f", G_TYRE, "Temp. pneu DD", "C"),
    Field("tyre_temp_rl", "f", G_TYRE, "Temp. pneu TE", "C"),
    Field("tyre_temp_rr", "f", G_TYRE, "Temp. pneu TD", "C"),
    Field("packet_id", "i", G_ID, "ID do pacote", "", "incrementa a 60 Hz"),
    Field("lap_count", "h", G_RACE, "Volta atual", ""),
    Field("total_laps", "h", G_RACE, "Total de voltas", ""),
    Field("best_lap_ms", "i", G_RACE, "Melhor volta", "ms", "-1 se não definida"),
    Field("last_lap_ms", "i", G_RACE, "Última volta", "ms", "-1 se não definida"),
    Field("day_progression_ms", "i", G_RACE, "Hora na pista", "ms"),
    Field("race_start_position", "h", G_RACE, "Posição de largada", "", "-1 após a largada"),
    Field("pre_race_num_cars", "h", G_RACE, "Carros no grid", "", "-1 após a largada"),
    Field("rpm_alert_min", "H", G_ENG, "RPM alerta (início)", "rpm"),
    Field("rpm_alert_max", "H", G_ENG, "RPM alerta (limitador)", "rpm"),
    Field("calc_max_speed", "h", G_TRANS, "Vel. máxima calculada", "km/h"),
    Field("flags", "H", G_ID, "Flags", "bitfield"),
    Field("gears_byte", "B", G_TRANS, "Byte de marchas", "", "4 bits baixos = atual, altos = sugerida"),
    Field("throttle_raw", "B", G_IN, "Acelerador (bruto)", "0-255"),
    Field("brake_raw", "B", G_IN, "Freio (bruto)", "0-255"),
    Field("padding", "B", G_UNK, "Padding", ""),
    Field("road_plane_x", "f", G_SUS, "Plano da pista X", ""),
    Field("road_plane_y", "f", G_SUS, "Plano da pista Y", ""),
    Field("road_plane_z", "f", G_SUS, "Plano da pista Z", ""),
    Field("road_plane_distance", "f", G_SUS, "Distância ao plano", "m"),
    Field("wheel_rps_fl", "f", G_TYRE, "Rotação roda DE", "rad/s"),
    Field("wheel_rps_fr", "f", G_TYRE, "Rotação roda DD", "rad/s"),
    Field("wheel_rps_rl", "f", G_TYRE, "Rotação roda TE", "rad/s"),
    Field("wheel_rps_rr", "f", G_TYRE, "Rotação roda TD", "rad/s"),
    Field("tyre_radius_fl", "f", G_TYRE, "Raio pneu DE", "m"),
    Field("tyre_radius_fr", "f", G_TYRE, "Raio pneu DD", "m"),
    Field("tyre_radius_rl", "f", G_TYRE, "Raio pneu TE", "m"),
    Field("tyre_radius_rr", "f", G_TYRE, "Raio pneu TD", "m"),
    Field("susp_height_fl", "f", G_SUS, "Curso susp. DE", "m"),
    Field("susp_height_fr", "f", G_SUS, "Curso susp. DD", "m"),
    Field("susp_height_rl", "f", G_SUS, "Curso susp. TE", "m"),
    Field("susp_height_rr", "f", G_SUS, "Curso susp. TD", "m"),
]
FIELDS_A += [
    Field("unknown_float_%d" % (i + 1), "f", G_UNK, "Float desconhecido %d" % (i + 1), "")
    for i in range(8)
]
FIELDS_A += [
    Field("clutch", "f", G_TRANS, "Embreagem", "0-1"),
    Field("clutch_engagement", "f", G_TRANS, "Engate da embreagem", "0-1"),
    Field("rpm_after_clutch", "f", G_TRANS, "RPM após embreagem", "rpm"),
    Field("transmission_top_speed", "f", G_TRANS, "Vel. máxima da transmissao", "", "valor de relacao"),
]
FIELDS_A += [
    Field("gear_ratio_%d" % (i + 1), "f", G_TRANS, "Relação da marcha %d" % (i + 1), "")
    for i in range(8)
]
FIELDS_A += [
    Field("car_code", "i", G_ID, "Código do carro", "",
          "id interno; carros com 9+ marchas (ex.: LC500) sobrescrevem este campo"),
]

# --- Pacote B (+20 bytes) --------------------------------------------------
FIELDS_B_EXTRA: List[Field] = [
    Field("wheel_rotation", "f", G_B, "Rotação do volante", "rad"),
    Field("steering_angular_velocity", "f", G_B, "Vel. angular do volante", "rad/s"),
    Field("sway", "f", G_B, "Sway (aceleração X)", "m/s2"),
    Field("heave", "f", G_B, "Heave (aceleração Y)", "m/s2"),
    Field("surge", "f", G_B, "Surge (aceleração Z)", "m/s2"),
]

# --- Pacote ~ (+28 bytes) --------------------------------------------------
FIELDS_TILDE_EXTRA: List[Field] = [
    Field("throttle_filtered", "B", G_T, "Acelerador filtrado", "0-255"),
    Field("brake_filtered", "B", G_T, "Freio filtrado", "0-255"),
    # Nomes vindos do PDTools (Nenkai), que identificou estes dois bytes.
    # Ainda não confirmados aqui: deram 0 em todas as coletas com carro a
    # combustão, que é justamente o valor esperado nesse caso.
    Field("powertrain_type_flag", "B", G_T, "Tipo de powertrain", "",
          "PDTools: 4 = elétrico (não confirmado)"),
    Field("no_gas_consumption", "B", G_T, "Sem consumo de combustível", "",
          "PDTools: flag de consumo desligado (não confirmado)"),
    Field("torque_vector_fl", "f", G_T, "Torque vetorial DE", "", "positivo = tração, negativo = frenagem"),
    Field("torque_vector_fr", "f", G_T, "Torque vetorial DD", ""),
    Field("torque_vector_rl", "f", G_T, "Torque vetorial TE", ""),
    Field("torque_vector_rr", "f", G_T, "Torque vetorial TD", ""),
    Field("energy_recovery", "f", G_T, "Energia recuperada", ""),
    # `Unk7` no PDTools, `UNKNOWNFLOAT11` no gt7-udp: ninguém publicou o que é.
    # Medido aqui: exatamente 0 com o carro parado, mesmo a 12964 rpm com
    # acelerador e freio pisados juntos; liga assim que há movimento e fica
    # entre ~0,5 e ~1,5; decai a 0 com constante de ~0,1 s ao parar; oscila a
    # ~4,6 Hz sob frenagem forte. Depende de MOVIMENTO, não do motor.
    Field("unknown_float_11", "f", G_UNK, "Float desconhecido 11", "",
          "0 parado, ~0,5-1,5 em movimento; não identificado (ver README)"),
]

# --- Pacote C (+24 bytes) --------------------------------------------------
FIELDS_C_EXTRA: List[Field] = [
    Field("surface_type", "4s", G_C, "Tipo de piso por pneu", "", "T=asfalto C=zebra G=grama (outras letras: fora)"),
    Field("current_lap_ms", "i", G_C, "Tempo da volta atual", "ms"),
    Field("wheel_steer_angle_l", "f", G_C, "Ângulo roda esquerda", "rad"),
    Field("wheel_steer_angle_r", "f", G_C, "Ângulo roda direita", "rad"),
    Field("wheel_base", "f", G_C, "Entre-eixos", "m"),
    Field("car_category", "4s", G_C, "Categoria do carro", "", "ex.: Gr.3, Gr.X"),
]

LAYOUTS: Dict[str, List[Field]] = {
    PACKET_A: FIELDS_A,
    PACKET_B: FIELDS_A + FIELDS_B_EXTRA,
    PACKET_TILDE: FIELDS_A + FIELDS_B_EXTRA + FIELDS_TILDE_EXTRA,
    PACKET_C: FIELDS_A + FIELDS_B_EXTRA + FIELDS_TILDE_EXTRA + FIELDS_C_EXTRA,
}

# struct compilado + offset de cada campo, por tipo de pacote
_STRUCTS: Dict[str, struct.Struct] = {}
FIELD_OFFSETS: Dict[str, Dict[str, int]] = {}
for _ptype, _fields in LAYOUTS.items():
    _STRUCTS[_ptype] = struct.Struct("<" + "".join(f.code for f in _fields))
    _off = 0
    _offsets: Dict[str, int] = {}
    for _f in _fields:
        _offsets[_f.name] = _off
        _off += struct.calcsize("<" + _f.code)
    FIELD_OFFSETS[_ptype] = _offsets
    if _STRUCTS[_ptype].size != TYPE_TO_SIZE[_ptype]:
        raise AssertionError(
            "layout do pacote %r tem %d bytes, esperado %d"
            % (_ptype, _STRUCTS[_ptype].size, TYPE_TO_SIZE[_ptype])
        )

FIELD_BY_NAME: Dict[str, Field] = {f.name: f for f in LAYOUTS[PACKET_C]}
ALL_FIELD_NAMES: List[str] = [f.name for f in LAYOUTS[PACKET_C]]


# ---------------------------------------------------------------------------
# Flags (bitfield de 16 bits em 0x8E)
# ---------------------------------------------------------------------------

FLAGS = [
    (0, "car_on_track", "Na pista (ao vivo)"),   # desligado em replay (28/10/2026)
    (1, "paused", "Jogo pausado"),
    (2, "loading", "Carregando/processando"),
    (3, "in_gear", "Marcha engatada"),
    (4, "has_turbo", "Possui turbo"),
    (5, "rev_limiter_alert", "Alerta do limitador"),
    (6, "handbrake", "Freio de mão"),
    (7, "lights", "Faróis ligados"),
    (8, "high_beam", "Farol alto"),
    (9, "low_beam", "Farol baixo"),
    (10, "asm", "ASM ativo"),
    (11, "tcs", "TCS ativo"),
]


def decode_flags(value: int) -> Dict[str, bool]:
    return {name: bool(value & (1 << bit)) for bit, name, _label in FLAGS}


# ---------------------------------------------------------------------------
# Decifragem e parsing
# ---------------------------------------------------------------------------

class DecodeError(Exception):
    """Pacote inválido (tamanho inesperado ou magic incorreto)."""


def decrypt(data: bytes, packet_type: Optional[str] = None) -> bytes:
    """Decifra o datagrama bruto. Levanta DecodeError se não for um pacote GT7."""
    if packet_type is None:
        packet_type = SIZE_TO_TYPE.get(len(data))
    if packet_type is None:
        raise DecodeError("tamanho de pacote desconhecido: %d bytes" % len(data))

    iv1 = int.from_bytes(data[0x40:0x44], "little")
    iv2 = (iv1 ^ IV_XOR[packet_type]) & 0xFFFFFFFF
    nonce = iv2.to_bytes(4, "little") + iv1.to_bytes(4, "little")

    plain = _salsa20_xor(data, nonce, SALSA20_KEY)
    if int.from_bytes(plain[0:4], "little") != PACKET_MAGIC:
        raise DecodeError("magic inválido após decifrar (chave/IV ou jogo diferente)")
    return plain


def encrypt(plain: bytes, packet_type: Optional[str] = None,
            iv1: Optional[int] = None) -> bytes:
    """Cifra um pacote (usado apenas pelo simulador de testes).

    Assim como o jogo faz, a semente do IV e gravada em claro no
    ciphertext em 0x40 - e de la que o receptor a le.
    """
    if packet_type is None:
        packet_type = SIZE_TO_TYPE.get(len(plain))
    if iv1 is None:
        iv1 = int.from_bytes(os.urandom(4), "little")
    iv2 = (iv1 ^ IV_XOR[packet_type]) & 0xFFFFFFFF
    nonce = iv2.to_bytes(4, "little") + iv1.to_bytes(4, "little")
    cipher = bytearray(_salsa20_xor(plain, nonce, SALSA20_KEY))
    cipher[0x40:0x44] = iv1.to_bytes(4, "little")
    return bytes(cipher)


def parse(plain: bytes, packet_type: Optional[str] = None) -> Dict[str, Any]:
    """Converte o pacote ja decifrado em um dicionario com todos os campos."""
    if packet_type is None:
        packet_type = SIZE_TO_TYPE.get(len(plain))
    if packet_type is None:
        raise DecodeError("tamanho de pacote desconhecido: %d bytes" % len(plain))

    fields = LAYOUTS[packet_type]
    values = _STRUCTS[packet_type].unpack(plain[:TYPE_TO_SIZE[packet_type]])
    out: Dict[str, Any] = dict(zip((f.name for f in fields), values))
    out["packet_type"] = packet_type
    out["packet_size"] = len(plain)
    return out


def ms_to_str(ms: Optional[int]) -> str:
    if ms is None or ms < 0:
        return "--:--.---"
    m, rest = divmod(int(ms), 60000)
    s, msec = divmod(rest, 1000)
    return "%d:%02d.%03d" % (m, s, msec)


def add_derived(d: Dict[str, Any]) -> Dict[str, Any]:
    """Acrescenta valores calculados (km/h, %, marcha, slip ratio, etc.)."""
    d["speed_kmh"] = d["speed_mps"] * 3.6
    d["current_gear"] = d["gears_byte"] & 0x0F
    d["suggested_gear"] = d["gears_byte"] >> 4
    d["throttle_pct"] = d["throttle_raw"] * 100.0 / 255.0
    d["brake_pct"] = d["brake_raw"] * 100.0 / 255.0
    d["boost_kpa"] = (d["boost_raw"] - 1.0) * 100.0
    d["ride_height_mm"] = d["body_height"] * 1000.0

    cap = d["fuel_capacity"]
    d["fuel_pct"] = (d["fuel_level"] * 100.0 / cap) if cap > 0 else d["fuel_level"]
    d["powertrain"] = "Elétrico" if cap == 0 else ("Kart" if 0 < cap <= 5 else "Combustao")

    for w in ("fl", "fr", "rl", "rr"):
        surf = abs(3.6 * d["tyre_radius_" + w] * d["wheel_rps_" + w])
        d["tyre_speed_%s_kmh" % w] = surf
        d["slip_ratio_%s" % w] = surf / d["speed_kmh"] if d["speed_kmh"] > 0.5 else 1.0

    d["best_lap_str"] = ms_to_str(d["best_lap_ms"])
    d["last_lap_str"] = ms_to_str(d["last_lap_ms"])
    if "current_lap_ms" in d:
        d["current_lap_str"] = ms_to_str(d["current_lap_ms"])

    tod = int(d["day_progression_ms"])
    d["time_of_day_str"] = "%02d:%02d:%02d" % (
        tod // 3600000 % 24, tod // 60000 % 60, tod // 1000 % 60,
    )

    d["flags_decoded"] = decode_flags(d["flags"])

    car = cars.get(d["car_code"])
    d["car_name"] = car.full_name if car else "id %d (fora da base)" % d["car_code"]
    d["car_maker"] = car.maker if car else ""
    d["car_short_name"] = car.short_name if car else ""

    for key in ("surface_type", "car_category"):
        val = d.get(key)
        if isinstance(val, (bytes, bytearray)):
            d[key + "_str"] = val.split(b"\x00")[0].decode("ascii", "replace")
    return d


def decode(data: bytes) -> Dict[str, Any]:
    """Atalho: decifra + parseia + calcula derivados a partir do datagrama bruto."""
    packet_type = SIZE_TO_TYPE.get(len(data))
    plain = decrypt(data, packet_type)
    return add_derived(parse(plain, packet_type))

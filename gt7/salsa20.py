"""Implementacao pura em Python do Salsa20 (fallback sem dependencias).

O GT7 cifra cada pacote UDP com Salsa20 (chave de 32 bytes + nonce de 8 bytes).
Se o pacote `pycryptodome` estiver instalado ele e usado (mais rapido);
caso contrario esta implementacao assume o trabalho.
"""

from __future__ import annotations

import struct

_MASK = 0xFFFFFFFF
_SIGMA = (0x61707865, 0x3320646E, 0x79622D32, 0x6B206574)  # "expand 32-byte k"

_UNPACK_16 = struct.Struct("<16I").unpack
_PACK_16 = struct.Struct("<16I").pack


def _rotl(v: int, c: int) -> int:
    return ((v << c) | (v >> (32 - c))) & _MASK


def _core(state):
    x = list(state)
    for _ in range(10):
        # --- column rounds ---
        x[4] ^= _rotl((x[0] + x[12]) & _MASK, 7)
        x[8] ^= _rotl((x[4] + x[0]) & _MASK, 9)
        x[12] ^= _rotl((x[8] + x[4]) & _MASK, 13)
        x[0] ^= _rotl((x[12] + x[8]) & _MASK, 18)

        x[9] ^= _rotl((x[5] + x[1]) & _MASK, 7)
        x[13] ^= _rotl((x[9] + x[5]) & _MASK, 9)
        x[1] ^= _rotl((x[13] + x[9]) & _MASK, 13)
        x[5] ^= _rotl((x[1] + x[13]) & _MASK, 18)

        x[14] ^= _rotl((x[10] + x[6]) & _MASK, 7)
        x[2] ^= _rotl((x[14] + x[10]) & _MASK, 9)
        x[6] ^= _rotl((x[2] + x[14]) & _MASK, 13)
        x[10] ^= _rotl((x[6] + x[2]) & _MASK, 18)

        x[3] ^= _rotl((x[15] + x[11]) & _MASK, 7)
        x[7] ^= _rotl((x[3] + x[15]) & _MASK, 9)
        x[11] ^= _rotl((x[7] + x[3]) & _MASK, 13)
        x[15] ^= _rotl((x[11] + x[7]) & _MASK, 18)

        # --- row rounds ---
        x[1] ^= _rotl((x[0] + x[3]) & _MASK, 7)
        x[2] ^= _rotl((x[1] + x[0]) & _MASK, 9)
        x[3] ^= _rotl((x[2] + x[1]) & _MASK, 13)
        x[0] ^= _rotl((x[3] + x[2]) & _MASK, 18)

        x[6] ^= _rotl((x[5] + x[4]) & _MASK, 7)
        x[7] ^= _rotl((x[6] + x[5]) & _MASK, 9)
        x[4] ^= _rotl((x[7] + x[6]) & _MASK, 13)
        x[5] ^= _rotl((x[4] + x[7]) & _MASK, 18)

        x[11] ^= _rotl((x[10] + x[9]) & _MASK, 7)
        x[8] ^= _rotl((x[11] + x[10]) & _MASK, 9)
        x[9] ^= _rotl((x[8] + x[11]) & _MASK, 13)
        x[10] ^= _rotl((x[9] + x[8]) & _MASK, 18)

        x[12] ^= _rotl((x[15] + x[14]) & _MASK, 7)
        x[13] ^= _rotl((x[12] + x[15]) & _MASK, 9)
        x[14] ^= _rotl((x[13] + x[12]) & _MASK, 13)
        x[15] ^= _rotl((x[14] + x[13]) & _MASK, 18)

    return _PACK_16(*[(a + b) & _MASK for a, b in zip(x, state)])


def salsa20_xor(data: bytes, nonce: bytes, key: bytes) -> bytes:
    """Aplica o keystream Salsa20/20 sobre `data` (cifrar == decifrar)."""
    if len(key) != 32:
        raise ValueError("a chave precisa ter 32 bytes")
    if len(nonce) != 8:
        raise ValueError("o nonce precisa ter 8 bytes")

    k = struct.unpack("<8I", key)
    n = struct.unpack("<2I", nonce)

    out = bytearray(len(data))
    counter = 0
    for off in range(0, len(data), 64):
        state = (
            _SIGMA[0], k[0], k[1], k[2],
            k[3], _SIGMA[1], n[0], n[1],
            counter & _MASK, (counter >> 32) & _MASK, _SIGMA[2], k[4],
            k[5], k[6], k[7], _SIGMA[3],
        )
        block = _core(state)
        chunk = data[off:off + 64]
        out[off:off + len(chunk)] = bytes(a ^ b for a, b in zip(chunk, block))
        counter += 1
    return bytes(out)

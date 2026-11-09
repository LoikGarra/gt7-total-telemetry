"""Identificação da pista e estimativa dos limites do asfalto.

O pacote do GT7 **não** traz identificação de circuito nem a geometria da pista.
O que dá para fazer, e é o que este módulo faz:

1. **Reconhecer a pista** pela posição do carro, contra os traçados do
   gt-telemetry e os das pistas que você adicionou; e, de reserva, cruzando o
   que a telemetria mede (comprimento da volta, número de curvas, reta, formato
   do traçado) com a base oficial de 122 circuitos do jogo (`dados/course.csv`,
   extraída por ddm999/gt7info).
2. **Aprender** — quando você confirma a pista, a assinatura de forma fica salva
   em `dados/pistas_conhecidas.json`. Pista que não está na base (lançada
   depois dela) ganha nome e traçado em `dados/pistas_usuario.json`, e daí em
   diante é reconhecida pela posição como as outras.
3. **Estimar os limites do asfalto** a partir do envelope das suas voltas,
   ancorado nos pontos em que a telemetria reporta zebra ou grama sob os pneus
   (campo `surfaceType` do pacote C). Quanto mais voltas e mais variação de
   traçado, mais perto do limite real.

Os limites são uma **estimativa** honesta: não existe base pública com o
polígono real das pistas do GT7.
"""

from __future__ import annotations

import csv
import json
import math
import os
import re
from datetime import datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import log

_reg = log.obter("pistas")

DATA_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                        "dados")
COURSE_CSV = os.path.join(DATA_DIR, "course.csv")
CONHECIDAS = os.path.join(DATA_DIR, "pistas_conhecidas.json")
COURSE_URL = "https://ddm999.github.io/gt7info/data/db/course.csv"
# traçados de referência do gt-telemetry (MIT); ver helper/atualizar_tracados.py
TRACADOS_JSON = os.path.join(DATA_DIR, "tracados_gt_telemetry.json")
TRACADOS_LICENCA = os.path.join(DATA_DIR, "LICENCA-gt-telemetry.txt")
# pistas que o piloto adicionou (fora da base), com o traçado de uma volta dele
PISTAS_USUARIO = os.path.join(DATA_DIR, "pistas_usuario.json")

# largura típica de um carro de corrida; usada para converter a linha percorrida
# na faixa que o carro realmente ocupa
LARGURA_CARRO = 1.95
N_ASSINATURA = 64


# ---------------------------------------------------------------------------
# base oficial de circuitos
# ---------------------------------------------------------------------------
_pistas: Optional[List[Dict[str, Any]]] = None


def catalogo() -> List[Dict[str, Any]]:
    global _pistas
    if _pistas is not None:
        return _pistas
    out: List[Dict[str, Any]] = []
    try:
        with open(COURSE_CSV, newline="", encoding="utf-8") as fh:
            for linha in csv.DictReader(fh):
                # As pistas novas vêm com "2977.0" no comprimento, e
                # int("2977.0") falha: 11 de 122 linhas (Watkins Glen,
                # Lake Louise, três de Catalunya) eram descartadas em
                # silêncio e nunca podiam ser reconhecidas.
                try:
                    out.append({
                        "id": int(float(linha["ID"])),
                        "nome": linha["Name"].strip(),
                        "categoria": linha.get("Category", ""),
                        "comprimento": int(float(linha["Length"] or 0)),
                        "reta_maior": int(float(linha.get("LongestStraight") or 0)),
                        "desnivel": float(linha.get("ElevationDiff") or 0),
                        "curvas": int(float(linha.get("NumCorners") or 0)),
                        "oval": (linha.get("IsOval") or "0") in ("1", "1.0"),
                        "invertida": (linha.get("IsReverse") or "0") in ("1", "1.0"),
                    })
                except (ValueError, KeyError) as exc:
                    _reg.warning("linha do catálogo de pistas ignorada (%s): %r",
                                 exc, linha.get("Name"))
                    continue
    except OSError as exc:
        # Sem a base o reconhecimento de pista simplesmente nunca acerta.
        _reg.error("nao foi possivel ler a base de circuitos: %s", exc)
    _pistas = out
    return out


def nomes() -> List[str]:
    """Os nomes do campo Pista: o catálogo, os traçados da base que ele não
    tem (Sugo) e as pistas que você adicionou. Grafias do mesmo traçado em
    fontes diferentes aparecem uma vez, como o catálogo escreve."""
    vistos: Dict[str, str] = {}
    for n in ([p["nome"] for p in catalogo()]
              + [t["nome"] for t in tracados()] + list(pistas_usuario())):
        vistos.setdefault(normalizar_nome(n), n)
    return sorted(vistos.values())


def na_lista(nome: str) -> Optional[str]:
    """O nome como a lista do campo Pista o escreve, ou None se não está lá."""
    alvo = normalizar_nome(nome)
    if not alvo:
        return None
    return next((n for n in nomes() if normalizar_nome(n) == alvo), None)


def na_base(nome: str) -> Optional[str]:
    """O nome no catálogo ou nos traçados da base (não nas suas), ou None."""
    alvo = normalizar_nome(nome)
    if not alvo:
        return None
    for n in [p["nome"] for p in catalogo()] + [t["nome"] for t in tracados()]:
        if normalizar_nome(n) == alvo:
            return n
    return None


def parecidas(nome: str) -> List[str]:
    """Nomes da lista que contêm o digitado ou estão contidos nele: "SUGO"
    acha "Sugo International Racing Course"."""
    alvo = normalizar_nome(nome)
    if len(alvo) < 3:
        return []
    saida = []
    for n in nomes():
        k = normalizar_nome(n)
        if k != alvo and (alvo in k or (len(k) >= 4 and k in alvo)):
            saida.append(n)
    return saida


# ---------------------------------------------------------------------------
# assinatura de forma (invariante a rotação e escala)
# ---------------------------------------------------------------------------
def assinatura_forma(pontos: Sequence[Tuple[float, float]],
                     n: int = N_ASSINATURA) -> List[float]:
    """Sequência de mudanças de direção ao longo da volta, normalizada.

    Não depende de onde fica a largada nem da orientação do mapa: o que a
    identifica é a sequência de curvas.
    """
    if len(pontos) < n + 2:
        return []
    # reamostra por comprimento de arco
    acum = [0.0]
    for i in range(1, len(pontos)):
        acum.append(acum[-1] + math.dist(pontos[i - 1], pontos[i]))
    total = acum[-1]
    if total <= 0:
        return []
    amostra, j = [], 0
    for k in range(n):
        alvo = total * k / n
        while j < len(acum) - 2 and acum[j + 1] < alvo:
            j += 1
        amostra.append(pontos[j])

    sig = []
    for k in range(n):
        a = amostra[(k - 1) % n]
        b = amostra[k]
        c = amostra[(k + 1) % n]
        ang1 = math.atan2(b[1] - a[1], b[0] - a[0])
        ang2 = math.atan2(c[1] - b[1], c[0] - b[0])
        d = (ang2 - ang1 + math.pi) % (2 * math.pi) - math.pi
        sig.append(d)
    return sig


def distancia_forma(a: Sequence[float], b: Sequence[float]) -> float:
    """Diferença entre duas assinaturas, testando todos os pontos de largada."""
    if not a or not b or len(a) != len(b):
        return 9e9
    n = len(a)
    melhor = 9e9
    for desloc in range(n):
        s = sum(abs(a[i] - b[(i + desloc) % n]) for i in range(n)) / n
        melhor = min(melhor, s)
        # o mesmo traçado percorrido ao contrário
        s2 = sum(abs(a[i] + b[(desloc - i) % n]) for i in range(n)) / n
        melhor = min(melhor, s2)
    return melhor


# ---------------------------------------------------------------------------
# pistas já confirmadas por você
# ---------------------------------------------------------------------------
def _ler_conhecidas() -> Dict[str, Any]:
    try:
        with open(CONHECIDAS, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {}


def _gravar_conhecidas(d: Dict[str, Any]) -> None:
    os.makedirs(DATA_DIR, exist_ok=True)
    try:
        with open(CONHECIDAS, "w", encoding="utf-8") as fh:
            json.dump(d, fh, indent=2, ensure_ascii=False)
    except OSError as exc:
        # O usuario confirma a pista, a tela diz que gravou, e nada foi gravado.
        _reg.error("nao foi possivel gravar %s: a pista confirmada "
                   "sera esquecida (%s)", CONHECIDAS, exc)


def registrar(nome: str, comprimento_m: float, curvas: int,
              pontos: Sequence[Tuple[float, float]]) -> None:
    """Guarda a assinatura desta pista para reconhecê-la sozinho depois."""
    if not nome:
        return
    d = _ler_conhecidas()
    d[nome] = {
        "comprimento": round(comprimento_m, 1),
        "curvas": curvas,
        "assinatura": [round(x, 4) for x in assinatura_forma(pontos)],
        "vezes": d.get(nome, {}).get("vezes", 0) + 1,
    }
    _gravar_conhecidas(d)


# ---------------------------------------------------------------------------
# identificação
# ---------------------------------------------------------------------------
def medir(lap) -> Dict[str, Any]:
    """Extrai da volta as grandezas que o catálogo também traz.

    Comprimento e número de curvas sozinhos não separam circuitos parecidos
    (Fuji e Autopolis têm quase o mesmo comprimento). A reta mais longa e o
    desnível resolvem quase sempre — e os dois são medidos direto da
    telemetria.
    """
    from . import analysis as an
    alturas = lap.canal("pos_y")
    sway = lap.canal("sway")
    dist = lap.canal("dist_m")

    # Reta mais longa: maior trecho contínuo com pouca aceleração lateral.
    # O limiar é generoso de propósito — em reta real o piloto corrige a
    # direção o tempo todo, e um limiar apertado parte a reta em pedaços.
    maior, ini = 0.0, None
    for i, x in enumerate(sway):
        if abs(x) < 4.0:
            if ini is None:
                ini = i
        else:
            if ini is not None:
                maior = max(maior, dist[i - 1] - dist[ini])
            ini = None
    if ini is not None:
        maior = max(maior, dist[-1] - dist[ini])

    return {
        "comprimento_m": lap.distancia_m,
        "curvas": contar_curvas([c["dist_apex"] for c in an.detectar_curvas(lap)],
                                lap.distancia_m),
        "reta_maior": maior,
        "desnivel": (max(alturas) - min(alturas)) if alturas else 0.0,
    }


def contar_curvas(apices: Sequence[float], volta_m: float,
                  junta_m: float = 60.0) -> int:
    """Curvas como o catálogo conta: ápices a menos de `junta_m` são uma só.

    O detector de curvas acha ÁPICES, e uma curva de raio variável ou de
    ápice duplo tem dois ou três. Em Road Atlanta (12 curvas no catálogo) ele
    achava de 18 a 26 por volta; juntando os próximos, 13 a 15. Também junta
    a curva que atravessa a linha de chegada e aparece nas duas pontas da
    volta (ápice no metro 3 e no 4035 de uma volta de 4040 m).
    """
    grupos: List[List[float]] = []
    for x in sorted(apices):
        if grupos and x - grupos[-1][-1] < junta_m:
            grupos[-1].append(x)
        else:
            grupos.append([x])
    if (len(grupos) > 1 and volta_m > 0
            and grupos[0][0] + volta_m - grupos[-1][-1] < junta_m):
        grupos.pop(0)
    return len(grupos)


def medir_voltas(voltas: Sequence[Any]) -> Dict[str, Any]:
    """`medir` em várias voltas, com a MEDIANA de cada grandeza.

    Uma volta só engana: a contagem de curvas variou de 18 a 26 entre voltas
    da mesma sessão, e a volta mais longa — que era a escolhida — costuma ser
    justamente a do incidente. A média também engana: uma volta de saída que
    não ficou marcada como parcial (3525 m entre voltas de 4040 m) derrubou o
    comprimento em 1%. A mediana ignora as duas.
    """
    medidas = [medir(v) for v in voltas]
    if not medidas:
        return {}

    def mediana(chave):
        vals = sorted(m[chave] for m in medidas)
        n = len(vals)
        return vals[n // 2] if n % 2 else (vals[n // 2 - 1] + vals[n // 2]) / 2.0

    return {"comprimento_m": mediana("comprimento_m"),
            "curvas": int(round(mediana("curvas"))),
            "reta_maior": mediana("reta_maior"),
            "desnivel": mediana("desnivel"),
            "n_voltas": len(medidas)}


# Grafias diferentes do mesmo traçado entre o course.csv e as outras fontes
# (já sem acento, minúsculas e só letras e números). "Watkins Glen
# International" é a Short Course: 3896 m contra 3942 m no catálogo.
_APELIDOS = (
    ("racetrack", "racingcircuit"),            # 24 Heures du Mans
    ("center", "centre"),                      # Autodrome Lago Maggiore
    ("saintcroix", "saintecroix"),             # Circuit de Sainte-Croix
    ("gilesvilleneuve", "gillesvilleneuve"),   # Circuit Gilles-Villeneuve
    ("nordeschleife", "nordschleife"),         # Nürburgring
    ("watkinsgleninternational", "watkinsglenshortcourse"),
)


def normalizar_nome(nome: str) -> str:
    """Nome de pista comparável entre catálogos de fontes diferentes.

    Diferenças vistas: "Grand Prix Layout" × "GP Layout", "BB Raceway
    Reverse" × "BB Raceway (Reverse)", "Rallycross" × "Rallycross Layout",
    "Autódromo" × "Autodromo", "Nürburgring" × "Nurburgring", e as grafias
    de `_APELIDOS`.
    """
    import unicodedata
    n = unicodedata.normalize("NFKD", nome or "")
    n = "".join(c for c in n if not unicodedata.combining(c))
    n = n.lower().replace("grand prix", "gp")
    n = "".join(c for c in n if c.isalnum())
    for velho, novo in _APELIDOS:
        n = n.replace(velho, novo)
    return n[:-len("layout")] if n.endswith("layout") else n


# ---------------------------------------------------------------------------
# reconhecimento pela posição (traçados do gt-telemetry)
# ---------------------------------------------------------------------------
# As coordenadas do jogo são fixas para cada traçado, e o gt-telemetry
# publica uma volta de cada um numa grade de 16 m. Conferido em 25/10/2026
# com as sessões gravadas aqui: 97-98% das amostras na célula exata do
# traçado certo (100% a até uma célula) e 3% no errado; a linha de largada
# deles cai na célula onde as nossas voltas começam. É o que o comprimento,
# as curvas e a reta não conseguiam: Road Atlanta saía como Willow Springs.
GRADE_TRACADO = 16
_tracados: Optional[List[Dict[str, Any]]] = None


def recarregar_tracados() -> None:
    global _tracados
    _tracados = None


def _preparar(t: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """O traçado com as células prontas para consulta (ou None, sem células)."""
    seq = [tuple(c) for c in t.get("celulas", [])]
    if not seq:
        return None
    indice: Dict[Tuple[int, int], int] = {}
    for i, c in enumerate(seq):
        indice.setdefault(c, i)
    return dict(t, seq=seq, conjunto=set(seq), indice=indice)


def tracados() -> List[Dict[str, Any]]:
    """Os traçados de referência da base (gt-telemetry). Os das pistas que
    você adicionou estão em `referencias`."""
    global _tracados
    if _tracados is None:
        try:
            with open(TRACADOS_JSON, "r", encoding="utf-8") as fh:
                bruto = json.load(fh).get("tracados", [])
        except FileNotFoundError:
            bruto = []
        except (OSError, ValueError) as exc:
            _reg.error("não li %s: %s", TRACADOS_JSON, exc)
            bruto = []
        _tracados = [p for p in map(_preparar, bruto) if p]
    return _tracados


def referencias() -> List[Dict[str, Any]]:
    """Contra o que a posição é comparada: a base e as pistas que você
    adicionou (com traçado)."""
    return tracados() + _tracados_usuario()


def tracado_de(nome: str) -> Optional[Dict[str, Any]]:
    """O traçado de uma pista pelo nome (da base ou seu), ou None."""
    alvo = normalizar_nome(nome)
    if not alvo:
        return None
    return next((t for t in referencias()
                 if normalizar_nome(t["nome"]) == alvo), None)


def no_tracado(nome: str, caminhos: Sequence[Sequence[Sequence[float]]]
               ) -> Optional[float]:
    """Fração dos pontos que cai no traçado da pista (a até uma célula de
    16 m), ou None se a pista não tem traçado ou não há pontos."""
    t = tracado_de(nome)
    if t is None:
        return None
    total = dentro = 0
    for caminho in caminhos:
        for p in caminho:
            total += 1
            if any(v in t["conjunto"] for v in _vizinhas(celula(p[0], p[1]))):
                dentro += 1
    return dentro / float(total) if total else None


# ---------------------------------------------------------------------------
# pistas que você adicionou (fora da base)
# ---------------------------------------------------------------------------
# Pista lançada depois da base (ou que a base não tem) não tem como ser
# reconhecida: nem traçado do gt-telemetry, nem linha no catálogo. O piloto dá
# o nome, e uma volta inteira dele vira o traçado, no mesmo formato e na mesma
# grade dos da base — daí em diante ela entra no reconhecimento pela posição
# como qualquer outra. Ficam em `dados/pistas_usuario.json`; remover põe em
# "removidas", que não entra no reconhecimento mas guarda o traçado.
_usuario_cache: Tuple[Any, List[Dict[str, Any]]] = (None, [])


def _ler_usuario(para_gravar: bool = False) -> Dict[str, Any]:
    try:
        with open(PISTAS_USUARIO, encoding="utf-8") as fh:
            d = json.load(fh)
        if not isinstance(d, dict):
            raise ValueError("não é um objeto JSON")
    except FileNotFoundError:
        d = {}
    except (OSError, ValueError) as exc:
        _reg.error("não li %s: %s", PISTAS_USUARIO, exc)
        if para_gravar:
            # Gravar por cima apagaria as pistas que estão lá.
            raise OSError("%s não pôde ser lido (%s); não vou gravar por cima"
                          % (os.path.basename(PISTAS_USUARIO), exc))
        d = {}
    d.setdefault("versao", 1)
    d.setdefault("pistas", {})
    d.setdefault("removidas", {})
    return d


def _gravar_usuario(d: Dict[str, Any]) -> None:
    """Grava inteiro, por um arquivo temporário (uma falha no meio não deixa
    o arquivo pela metade). Falha sobe para quem chamou: a tela tem de dizer
    que a pista não ficou guardada."""
    global _usuario_cache
    texto = json.dumps(d, ensure_ascii=False, indent=1)
    # uma célula por linha, não um número por linha
    texto = re.sub(r"\[\s+(-?\d+),\s+(-?\d+)\s+\]", r"[\1, \2]", texto)
    tmp = PISTAS_USUARIO + ".tmp"
    try:
        os.makedirs(os.path.dirname(PISTAS_USUARIO) or ".", exist_ok=True)
        with open(tmp, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(texto + "\n")
        os.replace(tmp, PISTAS_USUARIO)
    except OSError as exc:
        _reg.error("não gravei %s: a pista nova não ficou guardada (%s)",
                   PISTAS_USUARIO, exc)
        raise
    finally:
        _usuario_cache = (None, [])


def _chave_usuario(d: Dict[str, Any], nome: str) -> Optional[str]:
    alvo = normalizar_nome(nome)
    return next((k for k in d["pistas"] if normalizar_nome(k) == alvo), None)


def pistas_usuario() -> Dict[str, Dict[str, Any]]:
    """As pistas que você adicionou: nome → dados (células, comprimento...)."""
    return _ler_usuario()["pistas"]


def e_do_usuario(nome: str) -> bool:
    return _chave_usuario(_ler_usuario(), nome) is not None


def sem_tracado(nome: str) -> bool:
    """Pista sua que ainda não tem traçado (só o nome)."""
    d = _ler_usuario()
    k = _chave_usuario(d, nome)
    return k is not None and not d["pistas"][k].get("celulas")


def _tracados_usuario() -> List[Dict[str, Any]]:
    global _usuario_cache
    try:
        st = os.stat(PISTAS_USUARIO)
    except OSError:
        return []
    chave = (PISTAS_USUARIO, st.st_mtime_ns, st.st_size)
    if _usuario_cache[0] == chave:
        return _usuario_cache[1]
    lista = []
    for nome, p in _ler_usuario()["pistas"].items():
        t = _preparar({"id": "usuario:" + nome, "nome": nome,
                       "comprimento": p.get("comprimento", 0),
                       "largada": p.get("largada"),
                       "celulas": p.get("celulas", []), "usuario": True})
        if t:
            lista.append(t)
    _usuario_cache = (chave, lista)
    return lista


def celulas_da_volta(pontos: Sequence[Sequence[float]]) -> List[List[int]]:
    """Uma volta como a sequência de células de 16 m, no formato da base.

    Sem repetir a célula seguida e sem o vaivém de quem anda na divisa de
    duas células (A B A vira A): a ordem é o que diz o sentido da pista.
    A ponta final que volta à célula da largada sai (a volta é fechada).
    """
    seq: List[Tuple[int, int]] = []
    for p in pontos:
        c = celula(p[0], p[1])
        if seq and seq[-1] == c:
            continue
        if len(seq) >= 2 and seq[-2] == c:
            seq.pop()
            continue
        seq.append(c)
    while len(seq) > 2 and seq[-1] == seq[0]:
        seq.pop()
    return [list(c) for c in seq]


def adicionar_pista(nome: str, pontos: Optional[Sequence[Sequence[float]]] = None,
                    comprimento_m: float = 0.0, sessao: str = "",
                    substituir: bool = False) -> Dict[str, Any]:
    """Guarda uma pista que não está na base, com o nome que o piloto deu.

    Com `pontos` (uma volta inteira, da linha à linha), guarda o traçado: daí
    em diante a pista é reconhecida pela posição. Sem pontos, só o nome; o
    traçado vem da primeira sessão gravada com ele. Pista que já tem
    traçado só o troca com `substituir`. Devolve o que ficou guardado, com
    o `nome`. ValueError: nome vazio, da base, ou volta curta demais.
    OSError: não gravou (já está no log).
    """
    nome = " ".join((nome or "").split())
    if not nome:
        raise ValueError("Dê um nome à pista.")
    base = na_base(nome)
    if base:
        raise ValueError("\"%s\" já está na lista (como \"%s\")." % (nome, base))
    celulas: List[List[int]] = []
    if pontos:
        celulas = celulas_da_volta(pontos)
        if len(celulas) < 10:
            raise ValueError("A volta é curta demais para guardar o traçado "
                             "(%d células de 16 m)." % len(celulas))
    d = _ler_usuario(para_gravar=True)
    chave = _chave_usuario(d, nome) or nome
    agora = datetime.now().isoformat(timespec="seconds")
    p = d["pistas"].get(chave) or {"criada_em": agora, "celulas": []}
    if celulas:
        if p.get("celulas") and not substituir:
            raise ValueError("\"%s\" já tem traçado." % chave)
        p.update(celulas=celulas, largada=celulas[0],
                 comprimento=round(float(comprimento_m), 1),
                 sessao=sessao, tracado_em=agora)
    d["pistas"][chave] = p
    _gravar_usuario(d)
    _reg.info("pista adicionada: %s (%s)", chave,
              "%d células, %.0f m, de %s" % (len(celulas), comprimento_m,
                                             sessao or "?")
              if celulas else "sem traçado ainda")
    return dict(p, nome=chave)


def remover_pista(nome: str) -> bool:
    """Tira a pista da lista e do reconhecimento. Não apaga: ela vai para
    "removidas", com o traçado. False se não era uma pista sua."""
    d = _ler_usuario(para_gravar=True)
    chave = _chave_usuario(d, nome)
    if chave is None:
        return False
    p = d["pistas"].pop(chave)
    p["removida_em"] = datetime.now().isoformat(timespec="seconds")
    d["removidas"][chave] = p
    _gravar_usuario(d)
    _reg.info("pista removida da lista: %s", chave)
    return True


def celula(x: float, z: float) -> Tuple[int, int]:
    """A célula do gt-telemetry: `int16(x/16)*16`, que trunca para zero.

    (O truncamento faz a célula do zero ter 32 m de largura; é assim nos
    dados deles, então tem de ser assim aqui.)
    """
    return (int(x / GRADE_TRACADO) * GRADE_TRACADO,
            int(z / GRADE_TRACADO) * GRADE_TRACADO)


def _vizinhas(c: Tuple[int, int]):
    g = GRADE_TRACADO
    for dx in (-g, 0, g):
        for dz in (-g, 0, g):
            yield (c[0] + dx, c[1] + dz)


def _sentido(caminhos: Sequence[Sequence[Tuple[float, float]]],
             t: Dict[str, Any]) -> float:
    """~+1 se as voltas andam na ordem do traçado, ~-1 se ao contrário.

    Cada amostra que cai numa célula do traçado vira a posição dela na
    sequência, e soma-se o avanço COM SINAL entre posições seguidas (dando a
    volta no fim da sequência). Uma volta inteira avança o traçado inteiro;
    o vaivém de quem passa entre duas células se cancela na soma. Contar
    passos para frente e para trás, em vez de somar, deixava esse vaivém
    pesar igual e puxava o resultado para zero (0,62 numa volta certa com
    traçado variando ±8 m).
    """
    n = len(t["seq"])
    if n < 10 or not caminhos:
        return 0.0
    avanco = 0
    for caminho in caminhos:
        anterior = None
        for x, z in caminho:
            i = t["indice"].get(celula(x, z))
            if i is None or i == anterior:
                continue
            if anterior is not None:
                d = (i - anterior) % n
                if d > n // 2:
                    d -= n
                if abs(d) <= n // 4:          # salto grande = cruzamento
                    avanco += d
            anterior = i
    return max(-1.0, min(1.0, avanco / float(n * len(caminhos))))


def identificar_por_posicao(caminhos: Sequence[Sequence[Tuple[float, float]]],
                            limite: int = 5, minimo: float = 0.8,
                            margem: float = 0.1) -> List[Dict[str, Any]]:
    """Ranqueia os traçados pela posição das voltas. O primeiro é o melhor.

    `caminhos`: uma lista de pontos (x, z) por volta, de voltas inteiras.
    Duas medidas por traçado, combinadas em média harmônica:

    - precisão: quanto das amostras cai no traçado (a até uma célula);
    - cobertura: quanto do traçado as voltas percorreram.

    Precisão sozinha não separa o traçado curto do longo que o contém (uma
    volta no curto cai 100% dentro do longo); a cobertura separa. O `sentido`
    separa as pistas que têm versão nos dois sentidos no mesmo lugar.
    `aceito` diz se o primeiro passou da nota mínima com folga sobre o
    segundo e no sentido certo. `usuario`: é uma pista que você adicionou.
    """
    refs = referencias()
    contagem: Dict[Tuple[int, int], int] = {}
    total = 0
    for caminho in caminhos:
        for x, z in caminho:
            c = celula(x, z)
            contagem[c] = contagem.get(c, 0) + 1
            total += 1
    if not refs or total < 100:
        return []
    perto_nossas = set()
    for c in contagem:
        perto_nossas.update(_vizinhas(c))

    candidatos = []
    for t in refs:
        dentro = sum(k for c, k in contagem.items()
                     if any(v in t["conjunto"] for v in _vizinhas(c)))
        precisao = dentro / float(total)
        if precisao < 0.3:
            continue
        cobertura = (sum(1 for c in t["conjunto"] if c in perto_nossas)
                     / float(len(t["conjunto"])))
        nota = (2 * precisao * cobertura / (precisao + cobertura)
                if precisao + cobertura else 0.0)
        candidatos.append({"nome": t["nome"], "id": t.get("id"),
                           "comprimento": t.get("comprimento", 0),
                           "precisao": precisao, "cobertura": cobertura,
                           "confianca": round(nota, 3), "conhecida": False,
                           "usuario": bool(t.get("usuario")), "_t": t})
    candidatos.sort(key=lambda c: -c["confianca"])
    for c in candidatos[:3]:
        c["sentido"] = _sentido(caminhos, c["_t"])
    # duas versões no mesmo lugar (sentidos opostos): vence a do sentido certo
    candidatos.sort(key=lambda c: (-round(c["confianca"], 2),
                                   -c.get("sentido", 0.0)))
    desempate = _desempatar_variantes(candidatos, caminhos, minimo, margem)
    for c in candidatos:
        t = c.pop("_t")
        sentido = c.get("sentido")
        c["nome_catalogo"] = _nome_no_catalogo(t["nome"])
        contrario = sentido is not None and sentido <= -0.5
        if contrario:
            # o gt-telemetry tem um sentido só; o catálogo pode ter o outro
            invertida = _no_catalogo(t["nome"] + " Reverse")
            if invertida:
                c["nome_catalogo"] = invertida
                c["invertida"] = True
        c["motivo"] = ("posição: %.0f%% das amostras no traçado, %.0f%% dele "
                       "percorrido%s" % (100 * c["precisao"], 100 * c["cobertura"],
                                         ", no sentido contrário" if contrario
                                         else ""))
    if candidatos:
        a = candidatos[0]
        b = candidatos[1] if len(candidatos) > 1 else None
        folga = b is None or a["confianca"] - b["confianca"] >= margem
        if desempate:
            # variantes quase iguais, decididas pelo trecho que só uma tem
            folga = True
            a["motivo"] += "; " + desempate
        # mesmo lugar, sentidos opostos (Tokyo Expressway horário e
        # anti-horário): o sentido da volta decide
        gemeo = (b is not None and a.get("sentido", 0.0) >= 0.5
                 and b.get("sentido", 0.0) <= -0.5)
        sentido_ok = a.get("sentido", 1.0) >= -0.5 or a.get("invertida", False)
        # Só uma volta que fecha decide sozinha. Um pedaço de volta cabe
        # inteiro num traçado curto que começa igual: 30% de uma volta de
        # Suzuka era aceito como "Suzuka Circuit East Course" (0.15.0).
        fecha = any(_fecha(c) for c in caminhos)
        a["aceito"] = (a["confianca"] >= minimo and sentido_ok
                       and (folga or gemeo) and fecha)
        if not fecha:
            a["motivo"] += "; só pedaços de volta (nenhuma volta fecha)"
    return candidatos[:limite]


def _desempatar_variantes(candidatos: List[Dict[str, Any]],
                          caminhos: Sequence[Sequence[Tuple[float, float]]],
                          minimo: float, margem: float) -> str:
    """Duas variantes quase iguais no topo (Spa e Spa 24h, Monza com e sem
    chicane): decide pelo trecho que só uma delas tem (0.15.0).

    A nota não separa as duas — diferem menos que a grade de 16 m na maior
    parte da volta. Mas uma volta inteira de uma variante passa por TODO o
    traçado dela, inclusive pelas células que ficam longe da outra (a mais
    de uma célula de qualquer célula dela). Percorreu esse trecho próprio de
    A e não o de B: é A. Só uma delas tem trecho próprio: percorreu-o, é ela;
    não passou nem perto, é a outra. Em dúvida, não decide (a pergunta
    continua). Põe a vencedora em primeiro e devolve a explicação ("" se
    não decidiu).
    """
    if len(candidatos) < 2:
        return ""
    a, b = candidatos[0], candidatos[1]
    if a["confianca"] - b["confianca"] >= margem or min(
            a["confianca"], b["confianca"]) < minimo:
        return ""
    sa, sb = a.get("sentido", 0.0), b.get("sentido", 0.0)
    if not ((sa >= 0.5 and sb >= 0.5) or (sa <= -0.5 and sb <= -0.5)):
        return ""                    # sentidos opostos: o sentido já decide
    ca, cb = a["_t"]["conjunto"], b["_t"]["conjunto"]
    so_a = {c for c in ca if not any(v in cb for v in _vizinhas(c))}
    so_b = {c for c in cb if not any(v in ca for v in _vizinhas(c))}
    if not so_a and not so_b:
        return ""
    perto = set()
    for caminho in caminhos:
        for x, z in caminho:
            perto.update(_vizinhas(celula(x, z)))
    fa = len(so_a & perto) / float(len(so_a)) if so_a else None
    fb = len(so_b & perto) / float(len(so_b)) if so_b else None
    vence = None
    if fa is not None and fb is not None:
        if fa >= 0.6 and fb <= 0.2:
            vence = 0
        elif fb >= 0.6 and fa <= 0.2:
            vence = 1
    elif fa is not None:
        vence = 0 if fa >= 0.6 else 1 if fa <= 0.1 else None
    else:
        vence = 1 if fb >= 0.6 else 0 if fb <= 0.1 else None
    if vence is None:
        return ""
    if vence == 1:
        candidatos[0], candidatos[1] = b, a
    def pct(f):
        return "—" if f is None else "%.0f%%" % (100 * f)
    return ("trecho só de %s percorrido: %s; só de %s: %s"
            % (a["nome"], pct(fa), b["nome"], pct(fb)))


def _fecha(caminho: Sequence[Sequence[float]]) -> bool:
    """A volta termina perto de onde começou (a até 60 m, ou 3% do que
    ela andou): é uma volta inteira, não um pedaço."""
    if len(caminho) < 10:
        return False
    andou = sum(math.dist(caminho[i - 1], caminho[i]) for i in range(1, len(caminho)))
    if andou < 300:
        return False
    return math.dist(caminho[0], caminho[-1]) <= max(60.0, 0.03 * andou)


def _nome_no_catalogo(nome: str) -> str:
    """O nome do traçado como o catálogo daqui (course.csv) o escreve.

    Estratégia e limites são guardados pelo nome da pista; o mesmo traçado
    não pode ganhar dois nomes por vir de fontes diferentes.
    """
    return _no_catalogo(nome) or nome


def _no_catalogo(nome: str) -> Optional[str]:
    """O nome do catálogo que corresponde a `nome`, ou None se não houver."""
    alvo = normalizar_nome(nome)
    for p in catalogo():
        if normalizar_nome(p["nome"]) == alvo:
            return p["nome"]
    return None


def identificar(comprimento_m: float, curvas: int,
                pontos: Sequence[Tuple[float, float]],
                oval: Optional[bool] = None,
                limite: int = 5,
                reta_maior: float = 0.0,
                desnivel: float = 0.0) -> List[Dict[str, Any]]:
    """Ranqueia candidatos para a pista medida. O primeiro é o mais provável.

    Cada candidato traz `confianca` (0 a 1) e `motivo` explicando o palpite.
    """
    sig = assinatura_forma(pontos)
    candidatos: List[Dict[str, Any]] = []

    # 1) pistas que você já confirmou antes — batem por forma, não por tabela
    for nome, info in _ler_conhecidas().items():
        dif_comp = abs(info["comprimento"] - comprimento_m) / max(1.0, comprimento_m)
        dforma = distancia_forma(sig, info.get("assinatura", []))
        if dif_comp < 0.05 and dforma < 0.25:
            conf = max(0.0, 1.0 - dforma * 2.0 - dif_comp * 4.0)
            candidatos.append({
                "nome": nome, "id": None, "comprimento": info["comprimento"],
                "curvas": info["curvas"], "confianca": min(0.99, 0.6 + conf * 0.4),
                "motivo": "já gravada por você (forma %.3f, %+.1f%% no comprimento)"
                          % (dforma, 100 * (comprimento_m - info["comprimento"])
                             / max(1.0, info["comprimento"])),
                "conhecida": True,
            })

    # 2) base oficial: comprimento + número de curvas + oval
    for p in catalogo():
        if not p["comprimento"]:
            continue
        dif = abs(p["comprimento"] - comprimento_m) / p["comprimento"]
        if dif > 0.06:
            continue
        pontos_conf = max(0.0, 1.0 - dif / 0.06) * 0.34
        partes = ["%d m (%+.1f%%)" % (p["comprimento"],
                  100 * (comprimento_m - p["comprimento"]) / p["comprimento"])]

        if p["curvas"] and curvas:
            erro = abs(p["curvas"] - curvas) / max(p["curvas"], curvas)
            pontos_conf += max(0.0, 1.0 - erro * 2.0) * 0.18
            partes.append("%d curvas x %d" % (p["curvas"], curvas))

        # A reta mais longa separa circuitos de comprimento parecido — mas a
        # medida é um PISO: o catálogo conta as dobras feitas de pé embaixo,
        # e a telemetria parte a reta em cada uma delas. Medido: 69% do
        # catálogo em Autopolis, 52% em Road Atlanta. Só erra quem passa do
        # catálogo ou fica abaixo da metade dele; comparar o valor cru dava
        # nota zero à pista certa e Road Atlanta perdia para Willow Springs.
        if p["reta_maior"] and reta_maior > 50:
            lo, hi = 0.5 * p["reta_maior"], 1.1 * p["reta_maior"]
            fora = max(0.0, lo - reta_maior, reta_maior - hi)
            erro = fora / p["reta_maior"]
            pontos_conf += max(0.0, 1.0 - erro * 2.5) * 0.26
            partes.append("reta %d m x %d m" % (p["reta_maior"], round(reta_maior)))

        # desnível é medido direto da altura no pacote
        if p["desnivel"] and desnivel > 3:
            erro = abs(p["desnivel"] - desnivel) / p["desnivel"]
            pontos_conf += max(0.0, 1.0 - erro * 2.0) * 0.22
            partes.append("desnível %d m x %d m" % (p["desnivel"], round(desnivel)))

        if oval is not None and p["oval"] == oval:
            pontos_conf += 0.05
        candidatos.append({
            "nome": p["nome"], "id": p["id"], "comprimento": p["comprimento"],
            "curvas": p["curvas"], "confianca": round(min(1.0, pontos_conf), 3),
            "motivo": "catálogo: " + ", ".join(partes),
            "conhecida": False,
        })

    candidatos.sort(key=lambda c: -c["confianca"])
    # tira duplicados por nome, mantendo o de maior confiança
    vistos, saida = set(), []
    for c in candidatos:
        if c["nome"] in vistos:
            continue
        vistos.add(c["nome"])
        saida.append(c)
    return saida[:limite]


# ---------------------------------------------------------------------------
# limites estimados do asfalto
# ---------------------------------------------------------------------------
def corredor(tracados: List[Sequence[Tuple[float, float]]],
             marcas_borda: Optional[List[Sequence[int]]] = None,
             n: int = 260,
             folga: float = 1.2) -> Dict[str, Any]:
    """Estima a faixa de asfalto a partir de várias voltas.

    `tracados` são as voltas já reamostradas para o MESMO número de pontos.
    `marcas_borda[i][k]` != 0 indica que naquele ponto da volta i o carro
    pisou em zebra ou saiu — esses pontos empurram a borda daquele lado.

    Devolve a linha de referência, as bordas esquerda/direita e a largura
    estimada em cada ponto.
    """
    tracados = [t for t in tracados if len(t) >= n]
    if not tracados:
        return {}
    m = min(len(t) for t in tracados)
    n = min(n, m)
    tracados = [list(t[:n]) for t in tracados]

    # linha de referência = média das voltas ponto a ponto
    ref = []
    for k in range(n):
        ref.append((sum(t[k][0] for t in tracados) / len(tracados),
                    sum(t[k][1] for t in tracados) / len(tracados)))

    # normal em cada ponto
    normais = []
    for k in range(n):
        a, b = ref[(k - 1) % n], ref[(k + 1) % n]
        tx, tz = b[0] - a[0], b[1] - a[1]
        norma = math.hypot(tx, tz) or 1.0
        normais.append((-tz / norma, tx / norma))

    esq, dir_, larg = [], [], []
    for k in range(n):
        nx, nz = normais[k]
        desvios = []
        for i, t in enumerate(tracados):
            dx, dz = t[k][0] - ref[k][0], t[k][1] - ref[k][1]
            off = dx * nx + dz * nz
            extra = 0.0
            if marcas_borda and i < len(marcas_borda) and k < len(marcas_borda[i]):
                if marcas_borda[i][k]:
                    extra = 1.6      # pisou na zebra: a borda está aqui
            desvios.append(off + math.copysign(extra, off if off else 1.0))
        lo, hi = min(desvios), max(desvios)
        meia = LARGURA_CARRO / 2 + folga
        esq.append((ref[k][0] + nx * (hi + meia), ref[k][1] + nz * (hi + meia)))
        dir_.append((ref[k][0] + nx * (lo - meia), ref[k][1] + nz * (lo - meia)))
        larg.append((hi - lo) + LARGURA_CARRO + 2 * folga)

    return {"referencia": ref, "borda_esq": esq, "borda_dir": dir_,
            "largura": larg, "largura_media": sum(larg) / len(larg),
            "voltas_usadas": len(tracados)}

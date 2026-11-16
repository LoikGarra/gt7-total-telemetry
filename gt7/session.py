"""Gravação de sessões e detecção de voltas.

Uma *sessão* é um bloco de pilotagem que você abre e fecha. Dentro dela o
programa parte a telemetria em voltas automaticamente (pelo campo `lap_count`)
e deixa você escolher, volta a volta, quais entram no relatório — para excluir
a volta de saída, a de entrada nos boxes ou uma volta em que você errou.

Os dados ficam em um arquivo SQLite por sessão, em `sessoes/`.
"""

from __future__ import annotations

import csv
import math
import os
import shutil
import sqlite3
import threading
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

from . import log

_reg = log.obter("sessao")

SESSION_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "sessoes")

# Canais gravados por amostra. Ordem fixa: é a ordem das colunas no SQLite.
CHANNELS: List[tuple] = [
    ("t_ms", "INTEGER"),          # tempo dentro da volta
    ("dist_m", "REAL"),           # distância percorrida na volta
    ("packet_id", "INTEGER"),
    ("pos_x", "REAL"), ("pos_y", "REAL"), ("pos_z", "REAL"),
    ("speed_kmh", "REAL"),
    ("rpm", "REAL"),
    ("gear", "INTEGER"),
    ("throttle", "REAL"),         # 0-100
    ("brake", "REAL"),            # 0-100
    ("clutch", "REAL"),
    ("steer", "REAL"),            # rotação do volante (rad)
    ("yaw", "REAL"),
    ("ang_vel_y", "REAL"),
    ("sway", "REAL"), ("heave", "REAL"), ("surge", "REAL"),
    ("boost_kpa", "REAL"),
    ("fuel", "REAL"),
    ("ride_height_mm", "REAL"),
    ("water_temp", "REAL"), ("oil_temp", "REAL"), ("oil_pressure", "REAL"),
    ("tyre_temp_fl", "REAL"), ("tyre_temp_fr", "REAL"),
    ("tyre_temp_rl", "REAL"), ("tyre_temp_rr", "REAL"),
    ("slip_fl", "REAL"), ("slip_fr", "REAL"),
    ("slip_rl", "REAL"), ("slip_rr", "REAL"),
    ("susp_fl", "REAL"), ("susp_fr", "REAL"),
    ("susp_rl", "REAL"), ("susp_rr", "REAL"),
    ("surface", "TEXT"),          # 4 letras, uma por pneu (T/C/D)
    ("off_track", "INTEGER"),     # 1 quando 2+ rodas fora do asfalto
]
CHANNEL_NAMES = [c[0] for c in CHANNELS]
# Busca por nome vira dicionário: `.index()` numa lista de 39 itens era varredura
# linear, e isso roda centenas de milhares de vezes ao montar um relatório.
CHANNEL_IDX = {nome: i for i, nome in enumerate(CHANNEL_NAMES)}

# Compostos de pneu do GT7. O protocolo não informa o pneu: é você quem
# rotula o stint (aba Sessão) ou digita o pneu na aba Estratégia.
PNEUS = ["Comfort Hard", "Comfort Medium", "Comfort Soft",
         "Sports Hard", "Sports Medium", "Sports Soft",
         "Racing Hard", "Racing Medium", "Racing Soft",
         "Intermediate", "Heavy Wet", "Dirt"]

# Mapas de combustível do GT7 (1 a 6). O protocolo também não informa: o
# piloto marca o de cada stint (0.16.0). Sem marcar = 1, o padrão do jogo.
MAPAS_COMBUSTIVEL = ["1", "2", "3", "4", "5", "6"]

# Marcações que você pode pôr numa volta para o relatório tratá-la direito.
FLAGS_VOLTA = {
    "box": "parada nos boxes",
    "batida": "batida",
    "saida": "saída de pista",
    "erro_freio": "erro de frenagem",
    "trafego": "tráfego",
    "referencia": "volta de referência",
    "outro": "outro problema",
    "incompleta": "gravação incompleta",
    "mapeamento": "volta de mapeamento de limites",
    "largada": "largada",
    "replay": "gravada de replay",
}
# Marcações que tiram a volta do relatório sozinhas, e que "Incluir todas"
# não desfaz: volta com elas não é volta representativa. Reincluir uma a uma
# (duplo clique) continua valendo.
FLAGS_TIRAM = ("box", "batida", "saida", "erro_freio", "incompleta",
               "largada", "mapeamento")
# Para o modelo de pneu da estratégia, também as que o piloto marca sem tirar
# do relatório: volta com tráfego ou outro problema mede o tráfego, não o pneu.
FLAGS_FORA_DO_MODELO = FLAGS_TIRAM + ("trafego", "outro")


def rodas_fora(surf: str) -> int:
    """Quantos pneus estão fora do asfalto e da zebra.

    O jogo manda uma letra por pneu (FL FR RL RR): T asfalto, C zebra, G
    grama. A documentação da comunidade dizia "D" para fora da pista, e o
    programa contava só o D — que o GT7 não manda: em 25/10/2026, 4733
    amostras de G e nenhuma saída de pista registrada em sessão nenhuma.
    Qualquer letra que não seja T nem C conta (terra e areia também).
    """
    return sum(1 for c in surf or "" if c not in "TC")


def _amostra(d: Dict[str, Any], t_ms: int, dist_m: float) -> tuple:
    """Extrai de um pacote decodificado só os canais que a sessão guarda."""
    surf = d.get("surface_type_str", "")
    fora = rodas_fora(surf)
    return (
        t_ms, dist_m, d["packet_id"],
        d["position_x"], d["position_y"], d["position_z"],
        d["speed_kmh"], d["engine_rpm"], d["current_gear"],
        d["throttle_pct"], d["brake_pct"], d["clutch"],
        d.get("wheel_rotation", 0.0), d["rotation_yaw"], d["angular_velocity_y"],
        d.get("sway", 0.0), d.get("heave", 0.0), d.get("surge", 0.0),
        d["boost_kpa"], d["fuel_level"], d["ride_height_mm"],
        d["water_temp"], d["oil_temp"], d["oil_pressure"],
        d["tyre_temp_fl"], d["tyre_temp_fr"], d["tyre_temp_rl"], d["tyre_temp_rr"],
        d["slip_ratio_fl"], d["slip_ratio_fr"], d["slip_ratio_rl"], d["slip_ratio_rr"],
        d["susp_height_fl"], d["susp_height_fr"], d["susp_height_rl"], d["susp_height_rr"],
        surf, 1 if fora >= 2 else 0,
    )


class Lap:
    """Uma volta: metadados + amostras (lista de tuplas na ordem de CHANNELS)."""

    def __init__(self, numero: int, parcial: bool = False):
        self.numero = numero
        self.tempo_ms: int = -1
        self.incluida: bool = True
        self.parcial = parcial      # começou/terminou no meio (out lap, in lap)
        self.amostras: List[tuple] = []
        self.id: Optional[int] = None
        self.flags: List[str] = []  # ver FLAGS_VOLTA
        self.nota: str = ""
        self.pneu: str = ""         # composto deste stint, informado por você
        # mapa de combustível do stint (1 a 6), informado por você: o pacote
        # não diz qual é. None = não informado, que a estratégia trata como o
        # mapa 1, o padrão do jogo (0.16.0)
        self.mapa: Optional[int] = None
        self.em_corrida = False     # gravada numa corrida (total de voltas > 0)

    def rotulo_flags(self) -> str:
        return ", ".join(FLAGS_VOLTA.get(f, f) for f in self.flags)

    # ---- atalhos de leitura -------------------------------------------
    def canal(self, nome: str) -> List[float]:
        i = CHANNEL_IDX[nome]
        return [a[i] for a in self.amostras]

    @property
    def distancia_m(self) -> float:
        return self.amostras[-1][1] if self.amostras else 0.0

    @property
    def duracao_ms(self) -> int:
        if self.tempo_ms > 0:
            return self.tempo_ms
        return self.amostras[-1][0] if self.amostras else 0

    @property
    def cobertura_ms(self) -> int:
        """Quanto de tempo as amostras realmente cobrem."""
        if len(self.amostras) < 2:
            return 0
        return int(self.amostras[-1][0] - self.amostras[0][0])

    @property
    def buraco_ms(self) -> int:
        """Tempo declarado menos tempo gravado.

        A ~130 ms é só o intervalo entre a última amostra e a linha, a 60 Hz.
        Alguns segundos significa que a gravação começou (ou terminou) no meio
        da volta — típico da volta de saída, quando você aperta gravar com o
        carro já andando. Analisar essa volta por distância compara pedaços
        diferentes de pista, então ela precisa aparecer marcada.
        """
        if self.tempo_ms <= 0 or len(self.amostras) < 2:
            return 0
        return int(self.tempo_ms - self.cobertura_ms)

    @property
    def dados_incompletos(self) -> bool:
        return self.buraco_ms > 1000

    @property
    def saiu_da_pista(self) -> int:
        i = CHANNEL_IDX["off_track"]
        return sum(1 for a in self.amostras if a[i])

    def tempo_str(self) -> str:
        ms = self.duracao_ms
        if ms <= 0:
            return "--:--.---"
        m, resto = divmod(int(ms), 60000)
        s, mil = divmod(resto, 1000)
        return "%d:%02d.%03d" % (m, s, mil)


class Session:
    """Uma sessão de pilotagem: metadados + voltas."""

    def __init__(self, pista: str = "", pneu: str = "", notas: str = ""):
        self.criada_em = datetime.now()
        self.pista = pista
        self.pneu = pneu
        self.notas = notas
        self.car_code: int = -1
        self.car_name: str = ""
        self.car_category: str = ""        # Gr.3, Gr.X... (vem no pacote C)
        # capacidade do tanque do carro, do pacote (0 = não informado/elétrico)
        self.tanque_l: float = 0.0
        self.packet_type: str = ""
        self.pista_auto: str = ""          # palpite do reconhecimento automático
        self.pista_confianca: float = 0.0
        self.encerrada_em: Optional[datetime] = None
        self.voltas: List[Lap] = []
        self.caminho: Optional[str] = None

    @property
    def duracao_total_ms(self) -> int:
        """Tempo de relógio da sessão, do abrir ao fechar."""
        if self.encerrada_em:
            return max(0, int((self.encerrada_em - self.criada_em)
                              .total_seconds() * 1000))
        if self.voltas:
            # arquivo gravado antes de existir a marca de encerramento
            return sum(v.duracao_ms for v in self.voltas if v.duracao_ms > 0)
        return max(0, int((datetime.now() - self.criada_em).total_seconds() * 1000))

    @property
    def tempo_total_voltas_ms(self) -> int:
        """Soma dos tempos das voltas que entram no relatório."""
        return sum(v.duracao_ms for v in self.voltas_incluidas if v.duracao_ms > 0)

    @property
    def voltas_incluidas(self) -> List[Lap]:
        return [v for v in self.voltas if v.incluida and not v.parcial and v.amostras]

    @property
    def melhor_volta(self) -> Optional[Lap]:
        val = [v for v in self.voltas_incluidas if v.duracao_ms > 0]
        return min(val, key=lambda v: v.duracao_ms) if val else None

    def nome_padrao(self) -> str:
        # O nome da pista vira nome de arquivo: o que o Windows não aceita
        # vira "_". Com "/" o banco não abria. Com ":" (as duas "Willow
        # Springs International Raceway: ..." do catálogo, ou um nome
        # digitado) o SQLite gravava num fluxo alternativo do NTFS, dentro de
        # um arquivo "willow_springs_international_raceway" sem extensão: a
        # sessão sumia da lista de sessões salvas e do mapa (conferido).
        base = "".join("_" if c in '<>:"/\\|?*' or ord(c) < 32 else c
                       for c in (self.pista or "sessao")).strip(" .") or "sessao"
        return "%s_%s" % (base.replace(" ", "_").lower(),
                          self.criada_em.strftime("%Y%m%d_%H%M%S"))


# ---------------------------------------------------------------------------
# Gravador ao vivo
# ---------------------------------------------------------------------------
# Entre duas amostras seguidas, o carro não anda isto: é teletransporte —
# replay recomeçando ou rebobinado, sessão reiniciada, carro reposto na pista.
SALTO_M = 30.0


class SessionRecorder:
    """Consome pacotes decodificados e monta as voltas.

    Ligue em `GT7Client(on_packet=...)`. Enquanto `ativo` for False os pacotes
    são ignorados, então abrir e fechar a sessão é só chamar iniciar()/encerrar().

    Grava ao vivo e em replay. Medido em 28/10/2026 (Road Atlanta, contra o
    relógio): durante o replay o console manda o pacote C inteiro — piso por
    pneu, contador de volta, tempo de volta — com o bit 0 das flags ("carro
    na pista") DESLIGADO o tempo todo. O gravador exigia esse bit e jogava o
    replay inteiro fora (2 testes, 6 min cada: 166 e 0 amostras). Sem o bit
    0 também vêm telas paradas, que continuam de fora: volta -1 com todos os
    valores congelados (replay parado, menu) e o carro parado no box depois
    do replay.

    Uma sessão é toda ao vivo ou toda replay (`replay`): o mesmo trecho nas
    duas fontes viraria voltas repetidas e fora de ordem.
    """

    def __init__(self, pista: str = "", pneu: str = "", notas: str = "",
                 modo: str = "sessao"):
        self.sessao = Session(pista, pneu, notas)
        self.modo = modo            # "sessao" ou "volta_unica"
        self.concluido = False      # parou sozinho (volta única, replay voltou)
        self.motivo_fim = ""        # por que parou sozinho
        self.ativo = False
        self._lock = threading.Lock()
        self._volta_atual: Optional[Lap] = None
        self._ultimo_lap_count: Optional[int] = None
        self._ultimo_packet_id: Optional[int] = None
        self._ultima_pos: Optional[tuple] = None
        self._ultimo_cur_ms = 0
        self._dist = 0.0
        self._t0_ms = 0
        self._quadros = 0           # relógio do replay, em quadros de 1/60 s
        self.replay: Optional[bool] = None   # decidido no 1º pacote aceito
        self.pacotes_ignorados = 0
        self.espera = ""            # por que o último pacote foi ignorado
        self._ultimo_aceito = 0.0

    # ---- ciclo de vida -------------------------------------------------
    def iniciar(self) -> None:
        with self._lock:
            self.ativo = True
            self.concluido = False
            self.motivo_fim = ""
            self._volta_atual = None
            self._ultimo_lap_count = None
            self._ultimo_packet_id = None
            self._ultima_pos = None
            self._dist = 0.0
            self.replay = None
            self.sessao.criada_em = datetime.now()

    def encerrar(self) -> Session:
        """Fecha a sessão; a volta em andamento entra como parcial."""
        with self._lock:
            self.ativo = False
            self.sessao.encerrada_em = datetime.now()
            self._fechar_volta(parcial=True)
        if self.replay:
            for v in self.sessao.voltas:
                if "replay" not in v.flags:
                    v.flags.append("replay")
        marcar_parciais(self.sessao)
        marcar_incompletas(self.sessao)
        marcar_largadas(self.sessao)
        return self.sessao

    def _parar(self, motivo: str) -> None:
        """Encerra sozinho; o monitor fecha e salva a sessão. Chamar com o
        lock."""
        self._fechar_volta(parcial=True)
        self.ativo = False
        self.concluido = True
        self.motivo_fim = motivo
        _reg.info("gravacao encerrada sozinha: %s", motivo)

    def _fechar_volta(self, parcial: bool) -> None:
        """Guarda a volta em andamento. Fiapo de menos de 1 s (60 amostras)
        não é volta: em 28/10 a sessão começou com uma "volta 2" de 2
        amostras, resto da tentativa anterior do contra o relógio."""
        v = self._volta_atual
        self._volta_atual = None
        if v is None or len(v.amostras) < 60:
            return
        if parcial:
            v.parcial = True
        self.sessao.voltas.append(v)

    def _nova_volta(self, lap: int, d: Dict[str, Any], parcial: bool) -> None:
        self._ultimo_lap_count = lap
        self._volta_atual = Lap(lap, parcial=parcial)
        # numa corrida a volta 1 começa no grid, não na linha
        self._volta_atual.em_corrida = d.get("total_laps", 0) > 0
        self._dist = 0.0
        self._t0_ms = self._agora_ms(d)

    def _agora_ms(self, d: Dict[str, Any]) -> int:
        if self.replay:
            return int(round(self._quadros * 1000.0 / 60.0))
        return self._tempo_ms(d)

    def _ignorar(self, motivo: str) -> None:
        self.pacotes_ignorados += 1
        self.espera = motivo

    # ---- alimentação ---------------------------------------------------
    def alimentar(self, d: Dict[str, Any]) -> None:
        """Callback do GT7Client. Roda na thread de rede: mantenha barato."""
        if not self.ativo:
            return
        flags = d.get("flags_decoded", {})
        if flags.get("paused") or flags.get("loading"):
            self._ignorar("jogo pausado ou carregando")
            return
        replay = not flags.get("car_on_track")
        if replay and (d["lap_count"] < 0 or (not flags.get("in_gear")
                                              and d["speed_kmh"] < 5.0)):
            self._ignorar("nenhum carro andando (menu, replay parado ou "
                          "terminado)")
            return

        with self._lock:
            if not self.ativo:
                return
            if self.replay is None:
                self.replay = replay
            elif replay != self.replay:
                if any(not v.parcial for v in self.sessao.voltas):
                    self._parar("o jogo passou %s; para gravar %s, abra outra "
                                "sessão" % (("para o replay", "o replay") if replay
                                            else ("do replay para a pista",
                                                  "ao vivo")))
                    return
                # Até aqui, só pedaços de volta da outra fonte (abriu a
                # sessão ainda na pista e foi para o replay): recomeça.
                self.sessao.voltas = []
                self._volta_atual = None
                self._ultimo_lap_count = None
                self._ultimo_packet_id = None
                self._ultima_pos = None
                self.replay = replay
            self.espera = ""
            self._ultimo_aceito = time.monotonic()

            if not self.sessao.car_name:
                self.sessao.car_code = d["car_code"]
                self.sessao.car_name = d.get("car_name", "")
                self.sessao.car_category = d.get("car_category_str", "")
                self.sessao.packet_type = d["packet_type"]
            if not self.sessao.tanque_l and d.get("fuel_capacity", 0) > 0:
                self.sessao.tanque_l = float(d["fuel_capacity"])

            lap = d["lap_count"]
            pid = d["packet_id"]
            pos = (d["position_x"], d["position_z"])
            cur = d.get("current_lap_ms", 0) or 0
            dp = (pid - self._ultimo_packet_id
                  if self._ultimo_packet_id is not None else 0)
            if replay:
                # replay parado não manda pacote aceito: o relógio só anda
                # com ele rodando, e a pausa não vira buraco na volta
                self._quadros += min(max(dp, 1), 3)

            # primeira amostra da sessão
            if self._ultimo_lap_count is None:
                self._nova_volta(lap, d, parcial=True)   # não vimos o início

            else:
                ant = self._ultimo_lap_count
                pulou = (self._ultima_pos is not None
                         and math.hypot(pos[0] - self._ultima_pos[0],
                                        pos[1] - self._ultima_pos[1]) > SALTO_M)
                salto = pulou and 0 <= dp < 30
                # Replay rebobinado com ele parado: o packet_id andou muito
                # (então o salto acima não vale), mas o tempo da volta do
                # replay voltou E o carro mudou de lugar. Só o tempo não
                # basta: no primeiro pacote de cada volta ele ainda traz o
                # tempo da volta anterior (as voltas 2 a 4 do teste de 28/10
                # saíam como parciais).
                rebobinou = (replay and pulou and lap == ant
                             and 0 < cur < self._ultimo_cur_ms - 500)
                if replay and lap < ant:
                    # recomeçou do início, ou voltou para uma volta anterior:
                    # seguir gravaria voltas repetidas e fora de ordem
                    self._parar("o replay voltou para uma volta anterior "
                                "(recomeçou ou foi rebobinado)")
                    return
                if salto or rebobinou or lap < ant:
                    # o pedaço até aqui não fecha volta, e o que vem não
                    # começa na linha: os dois são parciais
                    self._fechar_volta(parcial=True)
                    self._nova_volta(lap, d, parcial=True)
                elif lap != ant:
                    # virada de volta: o tempo oficial vem em last_lap_ms
                    v = self._volta_atual
                    if v is not None and v.amostras:
                        if d["last_lap_ms"] > 0:
                            v.tempo_ms = d["last_lap_ms"]
                        if v.numero == 1 and v.em_corrida:
                            _marcar_largada(v)
                    self._fechar_volta(parcial=False)
                    self._nova_volta(lap, d, parcial=False)
                    # no modo "uma volta só", para assim que a primeira volta
                    # inteira (não parcial) fecha
                    if self.modo == "volta_unica" and any(
                            not x.parcial for x in self.sessao.voltas):
                        self.ativo = False
                        self.concluido = True
                        self._volta_atual = None
                        return

            # integra distância
            if 0 < dp < 120:                          # ignora saltos absurdos
                self._dist += d["speed_mps"] * (dp / 60.0)
            self._ultimo_packet_id = pid
            self._ultima_pos = pos
            self._ultimo_cur_ms = cur

            if self._volta_atual is not None:
                t = self._agora_ms(d) - self._t0_ms
                if t < 0:
                    t = (self._volta_atual.amostras[-1][0]
                         if self._volta_atual.amostras else 0)
                self._volta_atual.amostras.append(_amostra(d, t, self._dist))

    @staticmethod
    def _tempo_ms(d: Dict[str, Any]) -> int:
        """Relógio da volta ao vivo, derivado do `packet_id`.

        O `current_lap_ms` do pacote C parecia o caminho óbvio, mas em sessão
        real ele passa a reportar 0 depois das primeiras voltas. O
        `packet_id` incrementa sempre, a 60 Hz. (No replay o relógio é
        `_quadros`: o `packet_id` continua andando com o replay parado.)
        """
        return int(round(d["packet_id"] * 1000.0 / 60.0))

    # ---- estado para a UI ----------------------------------------------
    def resumo(self) -> Dict[str, Any]:
        with self._lock:
            atual = self._volta_atual
            # "GRAVANDO" sem nada entrando confunde: no teste de replay de
            # 28/10 a tela dizia gravando e o gravador jogava tudo fora
            parado = time.monotonic() - self._ultimo_aceito > 1.5
            return {
                "ativo": self.ativo,
                "modo": self.modo,
                "concluido": self.concluido,
                "motivo_fim": self.motivo_fim,
                "replay": bool(self.replay),
                "espera": (self.espera or "nenhum pacote chegando") if parado else "",
                "ignorados": self.pacotes_ignorados,
                "voltas": len(self.sessao.voltas),
                "volta_atual": atual.numero if atual else None,
                "amostras_atual": len(atual.amostras) if atual else 0,
                "dist_atual": self._dist,
                "car_name": self.sessao.car_name,
            }


# ---------------------------------------------------------------------------
# Persistência
# ---------------------------------------------------------------------------
def salvar(sessao: Session, caminho: Optional[str] = None) -> str:
    os.makedirs(SESSION_DIR, exist_ok=True)
    if caminho is None:
        caminho = os.path.join(SESSION_DIR, sessao.nome_padrao() + ".db")
    if os.path.exists(caminho):
        os.remove(caminho)

    con = sqlite3.connect(caminho)
    cur = con.cursor()
    cur.execute("""CREATE TABLE sessao (
        criada_em TEXT, pista TEXT, pneu TEXT, notas TEXT,
        car_code INTEGER, car_name TEXT, packet_type TEXT,
        car_category TEXT, pista_auto TEXT, pista_confianca REAL,
        encerrada_em TEXT, tanque_l REAL)""")
    cur.execute("""CREATE TABLE volta (
        id INTEGER PRIMARY KEY, numero INTEGER, tempo_ms INTEGER,
        incluida INTEGER, parcial INTEGER, flags TEXT, nota TEXT,
        pneu TEXT, mapa INTEGER)""")
    cols = ", ".join("%s %s" % (n, t) for n, t in CHANNELS)
    cur.execute("CREATE TABLE amostra (volta_id INTEGER, %s)" % cols)

    cur.execute("INSERT INTO sessao VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                (sessao.criada_em.isoformat(), sessao.pista, sessao.pneu,
                 sessao.notas, sessao.car_code, sessao.car_name,
                 sessao.packet_type, sessao.car_category, sessao.pista_auto,
                 sessao.pista_confianca,
                 sessao.encerrada_em.isoformat() if sessao.encerrada_em else None,
                 sessao.tanque_l or 0.0))

    marcadores = ",".join("?" * (len(CHANNELS) + 1))
    for v in sessao.voltas:
        cur.execute("INSERT INTO volta (numero, tempo_ms, incluida, parcial, "
                    "flags, nota, pneu, mapa) VALUES (?,?,?,?,?,?,?,?)",
                    (v.numero, v.tempo_ms, int(v.incluida), int(v.parcial),
                     ",".join(v.flags), v.nota, v.pneu or "", v.mapa))
        vid = cur.lastrowid
        v.id = vid
        cur.executemany("INSERT INTO amostra VALUES (%s)" % marcadores,
                        [(vid,) + a for a in v.amostras])
    cur.execute("CREATE INDEX idx_amostra_volta ON amostra(volta_id)")
    con.commit()
    con.close()
    sessao.caminho = caminho
    amostras = sum(len(v.amostras) for v in sessao.voltas)
    _reg.info("sessao gravada: %s | %d voltas, %d amostras, %.1f MB",
              os.path.basename(caminho), len(sessao.voltas), amostras,
              os.path.getsize(caminho) / 1e6)
    return caminho


_I_SURF = CHANNEL_IDX["surface"]
_I_FORA = CHANNEL_IDX["off_track"]


def _refazer_fora(amostras: List[tuple]) -> List[tuple]:
    """Recalcula `off_track` a partir do piso gravado.

    Sessões gravadas antes de 25/10/2026 têm `off_track` sempre 0 (o erro da
    letra D, ver `rodas_fora`), mas o piso de cada pneu ficou gravado certo —
    então dá para refazer na leitura, sem mexer no arquivo.
    """
    saida = amostras
    for k, a in enumerate(amostras):
        f = 1 if rodas_fora(a[_I_SURF]) >= 2 else 0
        if a[_I_FORA] != f:
            if saida is amostras:
                saida = list(amostras)
            saida[k] = a[:_I_FORA] + (f,) + a[_I_FORA + 1:]
    return saida


def carregar(caminho: str) -> Session:
    # Fecha o banco mesmo quando a leitura falha: no Windows, a conexão
    # esquecida aberta prendia o arquivo estragado (não dava para apagar nem
    # mover até fechar o programa).
    con = sqlite3.connect(caminho)
    try:
        s = _ler_sessao(con, caminho)
    finally:
        con.close()
    _consertar_tempos(s)
    marcar_parciais(s)
    marcar_incompletas(s)
    marcar_largadas(s)
    consertar_largadas_antigas(s)
    return s


def _ler_sessao(con: sqlite3.Connection, caminho: str) -> Session:
    cur = con.cursor()
    cur.execute("SELECT * FROM sessao")
    # lê por nome de coluna: arquivos gravados por versões antigas continuam abrindo
    nomes = [d[0] for d in cur.description]
    linha = dict(zip(nomes, cur.fetchone()))
    s = Session(linha.get("pista", ""), linha.get("pneu", ""),
                linha.get("notas", ""))
    s.criada_em = datetime.fromisoformat(linha["criada_em"])
    s.car_code = linha.get("car_code", -1)
    s.car_name = linha.get("car_name", "")
    s.packet_type = linha.get("packet_type", "")
    s.car_category = linha.get("car_category") or ""
    s.pista_auto = linha.get("pista_auto") or ""
    s.pista_confianca = linha.get("pista_confianca") or 0.0
    s.tanque_l = linha.get("tanque_l") or 0.0       # sessões antigas: não tem
    if linha.get("encerrada_em"):
        s.encerrada_em = datetime.fromisoformat(linha["encerrada_em"])
    s.caminho = caminho

    campos = ", ".join(CHANNEL_NAMES)
    # materializa antes: reusar o mesmo cursor dentro do laço zera a consulta
    colunas_volta = [d[1] for d in cur.execute("PRAGMA table_info(volta)")]
    # só as colunas que este arquivo tem: os antigos não têm flags, pneu ou
    # mapa (cada uma entrou por ALTER TABLE numa versão)
    nomes_v = ["id", "numero", "tempo_ms", "incluida", "parcial"] + [
        c for c in ("flags", "nota", "pneu", "mapa") if c in colunas_volta]
    voltas_db = cur.execute(
        "SELECT %s FROM volta ORDER BY id" % ", ".join(nomes_v)).fetchall()
    for linha_v in voltas_db:
        d = dict(zip(nomes_v, linha_v))
        v = Lap(d["numero"], parcial=bool(d["parcial"]))
        vid = d["id"]
        v.id, v.tempo_ms, v.incluida = vid, d["tempo_ms"], bool(d["incluida"])
        v.flags = [f for f in (d.get("flags") or "").split(",") if f]
        v.nota = d.get("nota") or ""
        v.pneu = d.get("pneu") or ""
        v.mapa = int(d["mapa"]) if d.get("mapa") else None
        v.amostras = _refazer_fora(list(cur.execute(
            "SELECT %s FROM amostra WHERE volta_id=? ORDER BY rowid" % campos,
            (vid,))))
        s.voltas.append(v)
    return s


def consertar_largadas_antigas(sessao: "Session") -> int:
    """Troca por "box" a marcação "largada" que a 0.5.0 pôs na volta da
    parada (só na memória: o arquivo fica como está até ser regravado).

    Até a 0.5.1, a volta que começava devagar no pit lane virava "largada"
    (corrida de 26/10/2026, volta 14: parou no box logo depois da linha). A
    regra foi corrigida, mas a marcação ficou gravada nas sessões daquela
    época. Só troca volta que não é a 1 e que o detector de box vê como
    parada — a "largada" de verdade é a volta 1.
    """
    suspeitas = [v for v in sessao.voltas
                 if v.numero != 1 and "largada" in v.flags]
    if not suspeitas:
        return 0
    from . import analysis as an          # aqui: analysis importa este módulo
    try:
        paradas = {id(b["lap"]) for b in an.detectar_boxes(sessao)
                   if b.get("tipo") == "parada"}
    except Exception:
        _reg.exception("falha ao conferir as marcações de largada antigas")
        return 0
    n = 0
    for v in suspeitas:
        if id(v) in paradas:
            v.flags = [f for f in v.flags if f != "largada"]
            if "box" not in v.flags:
                v.flags.append("box")
            v.incluida = False
            n += 1
    if n:
        _reg.info("%d volta(s) de parada marcadas como \"largada\" (defeito da "
                  "0.5.0) passaram a \"box\"", n)
    return n


def atualizar_inclusao(caminho: str, inclusoes: Dict[int, bool]) -> None:
    """Grava de volta quais voltas entram no relatório (id -> incluída)."""
    con = sqlite3.connect(caminho)
    con.executemany("UPDATE volta SET incluida=? WHERE id=?",
                    [(int(v), k) for k, v in inclusoes.items()])
    con.commit()
    con.close()


def _consertar_tempos(sessao: "Session") -> int:
    """Recalcula t_ms pelo packet_id nas voltas gravadas com relógio parado.

    Sessões gravadas antes desta correção têm t_ms constante quando o GT7
    parou de preencher `current_lap_ms`. Como `packet_id` foi gravado junto,
    dá para reconstruir o relógio sem perder nada.
    """
    it, ip = CHANNEL_NAMES.index("t_ms"), CHANNEL_NAMES.index("packet_id")
    consertadas = 0
    for v in sessao.voltas:
        if len(v.amostras) < 10:
            continue
        pid0 = v.amostras[0][ip]
        # o `packet_id` diz quanto tempo a volta durou de verdade; se o t_ms
        # gravado discorda disso, o relógio parou em algum ponto
        esperado = (v.amostras[-1][ip] - pid0) * 1000.0 / 60.0
        gravado = v.amostras[-1][it] - v.amostras[0][it]
        if esperado > 0 and abs(gravado - esperado) < esperado * 0.02:
            continue                      # relógio confere
        novas = []
        for a in v.amostras:
            linha = list(a)
            linha[it] = int(round((a[ip] - pid0) * 1000.0 / 60.0))
            novas.append(tuple(linha))
        v.amostras = novas
        consertadas += 1
    return consertadas


def marcar_parciais(sessao: "Session", fracao: float = 0.97) -> int:
    """Marca como parcial toda volta mais curta que a volta típica.

    O `lap_count` do GT7 reinicia quando você volta ao menu e entra de novo,
    a volta de entrada nos boxes fecha antes da linha, e a volta de SAÍDA do
    box começa no fim do pit lane. Sem isto, esses pedaços entram como voltas
    completas e estragam a melhor volta e a média.

    O corte era 72% e deixava passar justamente a volta de saída: em todas as
    sessões reais daqui, toda volta entre 72% e 98,5% da típica era de saída
    do box (Road Atlanta: 87%, "1:19.313" do fim do pit lane à linha; Autopolis:
    ~95%, começando a 60 km/h do limitador). Volta completa de verdade nunca
    ficou abaixo de 98,5%. 97% fica entre os dois.
    """
    dists = sorted(v.distancia_m for v in sessao.voltas if v.distancia_m > 50)
    if len(dists) < 3:
        return 0
    # A mediana sai só das voltas compridas. Numa sessão com várias idas ao
    # box (Autopolis, 09/09) os pedaços curtos eram maioria e puxavam a
    # mediana para 4330 m — o comprimento justamente das voltas de saída do
    # box, que então passavam como completas ao lado das de 4600 m.
    longas = [d for d in dists if d >= 0.72 * dists[-1]]
    if len(longas) >= 2:
        dists = longas
    mediana = dists[len(dists) // 2]
    n = 0
    for v in sessao.voltas:
        if not v.parcial and v.distancia_m < mediana * fracao:
            v.parcial = True
            n += 1
    return n


def _marcar_largada(v: "Lap") -> None:
    if "largada" not in v.flags:
        v.flags.append("largada")
        v.incluida = False


def marcar_largadas(sessao: "Session", vel_kmh: float = 15.0,
                    janela: int = 180) -> int:
    """Marca a volta 1 que começa com o carro parado (sessões antigas).

    A volta 1 de corrida não é volta lançada: na corrida real de 26/10/2026
    o contador ficou em 0 no grid e virou 1 na linha, mas o tempo que o jogo
    dá à volta 1 conta desde a largada (1:36.4 contra 1:26.7 das seguintes; a
    telemetria cobre 6,8 s a menos que isso). O gravador a marca pela
    informação do pacote (corrida = total de voltas > 0); isto cobre as
    sessões antigas, onde o modo em que o contador já está em 1 no grid
    deixa a volta 1 começar parada.

    Só a volta 1: na mesma corrida, a volta 14 começou a 50 km/h no pit lane
    e parou no box logo depois da linha — e virou "largada". Volta com parada
    é box, e o detector de box já a pega.
    """
    i_v = CHANNEL_IDX["speed_kmh"]
    n = 0
    for v in sessao.voltas:
        if (v.numero != 1 or v.parcial or "largada" in v.flags
                or not v.amostras):
            continue
        if min(a[i_v] for a in v.amostras[:janela]) < vel_kmh:
            _marcar_largada(v)
            n += 1
    return n


def marcar_incompletas(sessao: "Session", limite_ms: int = 1000) -> int:
    """Marca a volta cujas amostras não cobrem o tempo que ela declara.

    Acontece toda vez que você começa a gravar com o carro já rodando: o jogo
    informa o tempo cheio da volta, mas faltam os primeiros segundos de
    telemetria. A volta parece completa (a distância engana — mediu 95% da
    normal) e entra na análise levando um buraco junto, o que desloca tudo que
    é medido por distância. Fora do relatório ela para de contaminar; para
    olhar mesmo assim, é só reincluir na aba Voltas.
    """
    n = 0
    for v in sessao.voltas:
        if v.parcial or "incompleta" in v.flags:
            continue
        # tempo_ms <= 0 é o jogo dizendo que não sabe cronometrar esta volta.
        # Sem tempo válido ela não tem o que comparar, e pior: entrava no
        # relatório mesmo assim, porque a distância parecia normal (87% da
        # volta típica passa longe do corte das parciais).
        if v.tempo_ms <= 0 or v.buraco_ms > limite_ms:
            v.flags.append("incompleta")
            v.incluida = False
            n += 1
    return n


def atualizar_voltas(caminho: str, voltas: List[Lap]) -> None:
    """Grava inclusão, flags e nota de cada volta no arquivo da sessão."""
    con = sqlite3.connect(caminho)
    try:
        colunas = [d[1] for d in con.execute("PRAGMA table_info(volta)")]
        if "flags" not in colunas:
            con.execute("ALTER TABLE volta ADD COLUMN flags TEXT")
            con.execute("ALTER TABLE volta ADD COLUMN nota TEXT")
        if "pneu" not in colunas:
            con.execute("ALTER TABLE volta ADD COLUMN pneu TEXT")
        if "mapa" not in colunas:
            con.execute("ALTER TABLE volta ADD COLUMN mapa INTEGER")
        con.executemany(
            "UPDATE volta SET incluida=?, flags=?, nota=?, pneu=?, mapa=? "
            "WHERE id=?",
            [(int(v.incluida), ",".join(v.flags), v.nota, v.pneu or "",
              v.mapa, v.id) for v in voltas if v.id])
        con.commit()
    except sqlite3.Error as exc:
        # Silencioso este erro significava rotulo de pneu e inclusao de volta
        # perdidos sem aviso: o usuario marca, a tela mostra marcado, e o
        # arquivo nao tem nada.
        _reg.error("falha ao atualizar %d volta(s) em %s: %s",
                   len(voltas), os.path.basename(caminho), exc)
    finally:
        con.close()


def listar_sessoes() -> List[Dict[str, Any]]:
    """Lista as sessões gravadas, mais recente primeiro."""
    if not os.path.isdir(SESSION_DIR):
        return []
    out = []
    for nome in os.listdir(SESSION_DIR):
        if not nome.endswith(".db"):
            continue
        caminho = os.path.join(SESSION_DIR, nome)
        try:
            con = sqlite3.connect(caminho)
            linha = con.execute("SELECT criada_em, pista, pneu, car_name "
                                "FROM sessao").fetchone()
            n = con.execute("SELECT COUNT(*) FROM volta").fetchone()[0]
            con.close()
            out.append({"caminho": caminho, "arquivo": nome, "criada_em": linha[0],
                        "pista": linha[1], "pneu": linha[2], "car_name": linha[3],
                        "voltas": n, "mtime": os.path.getmtime(caminho)})
        except sqlite3.Error as exc:
            # Sem isto uma sessao corrompida simplesmente nao aparece na
            # lista, e o usuario conclui que o programa a perdeu.
            _reg.warning("ignorando %s: nao abriu como sessao (%s)", nome, exc)
            continue
    return sorted(out, key=lambda x: x["mtime"], reverse=True)


def atualizar_metadados(caminho: str, **campos: Any) -> bool:
    """Grava pista/pneu/notas/pista_auto de volta no arquivo da sessão.
    False se não gravou (o motivo vai para o log)."""
    permitidos = {"pista", "pneu", "notas", "pista_auto", "pista_confianca",
                  "car_category"}
    campos = {k: v for k, v in campos.items() if k in permitidos}
    if not campos:
        return False
    con = None
    try:
        # dentro do try: arquivo que nem abre também é falha de gravação
        con = sqlite3.connect(caminho)
        atrib = ", ".join("%s=?" % k for k in campos)
        con.execute("UPDATE sessao SET %s" % atrib, tuple(campos.values()))
        con.commit()
        return True
    except sqlite3.Error as exc:
        _reg.error("falha ao gravar metadados (%s) em %s: %s",
                   ", ".join(sorted(campos)), os.path.basename(caminho), exc)
        return False
    finally:
        if con is not None:
            con.close()


def exportar(sessao: Session, destino: str) -> str:
    """Salva a sessão num arquivo avulso, para levar para outra máquina."""
    if not sessao.caminho or not os.path.exists(sessao.caminho):
        sessao.caminho = salvar(sessao)
    if not destino.lower().endswith(".gt7db"):
        destino += ".gt7db"
    shutil.copy2(sessao.caminho, destino)
    return destino


# Na frente dos canais, em cada linha do CSV de sessão/volta. `ordem` é a
# posição da volta na sessão: o número se repete quando o contador do jogo
# reinicia (Autopolis, 07/09: V0, V1, V0, V1...).
COLUNAS_VOLTA_CSV = ["volta", "ordem", "parcial", "incluida", "tempo_volta_ms",
                     "marcacoes", "pneu", "mapa_combustivel"]


def exportar_csv(sessao: Session, destino: str,
                 voltas: Optional[List[Lap]] = None) -> int:
    """Grava num CSV as amostras da sessão, ou só das `voltas` dadas.
    Devolve quantas linhas de amostra foram gravadas.

    Uma linha por amostra, os canais como a sessão os guarda (`CHANNELS`) —
    não o pacote inteiro: para isso existe o "Gravar CSV" da barra, que grava
    tudo o que chega do console. Separador ";" e ponto decimal, como ele.
    Grava num temporário e troca no fim: um erro no meio não deixa CSV pela
    metade com o nome certo.
    """
    escolhidas = list(sessao.voltas) if voltas is None else list(voltas)
    if not escolhidas:
        raise ValueError("nenhuma volta para salvar")
    ordem = {id(v): i + 1 for i, v in enumerate(sessao.voltas)}
    tmp = destino + ".tmp"
    linhas = 0
    try:
        with open(tmp, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh, delimiter=";")
            w.writerow(COLUNAS_VOLTA_CSV + CHANNEL_NAMES)
            for v in escolhidas:
                fixas = [v.numero, ordem.get(id(v), ""), int(v.parcial),
                         int(v.incluida), v.tempo_ms if v.tempo_ms > 0 else "",
                         ",".join(v.flags), v.pneu or "", v.mapa or ""]
                for a in v.amostras:
                    w.writerow(fixas + list(a))
                    linhas += 1
        os.replace(tmp, destino)
    except OSError:
        try:
            os.remove(tmp)
        except OSError:
            pass                      # o erro que importa é o de cima
        raise
    _reg.info("csv salvo: %s | %d volta(s), %d amostras",
              os.path.basename(destino), len(escolhidas), linhas)
    return linhas


def importar(origem: str) -> str:
    """Traz uma sessão de fora para a pasta `sessoes/` e devolve o caminho."""
    if not os.path.exists(origem):
        raise FileNotFoundError(origem)
    con = sqlite3.connect(origem)          # valida antes de copiar
    try:
        con.execute("SELECT criada_em FROM sessao").fetchone()
        con.execute("SELECT COUNT(*) FROM volta").fetchone()
    except sqlite3.Error as exc:
        raise ValueError("arquivo não parece uma sessão do GT7: %s" % exc)
    finally:
        con.close()
    os.makedirs(SESSION_DIR, exist_ok=True)
    base = os.path.splitext(os.path.basename(origem))[0]
    destino = os.path.join(SESSION_DIR, base + ".db")
    n = 1
    while os.path.exists(destino):
        destino = os.path.join(SESSION_DIR, "%s_%d.db" % (base, n))
        n += 1
    shutil.copy2(origem, destino)
    return destino

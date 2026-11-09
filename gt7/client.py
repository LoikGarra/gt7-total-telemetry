"""Cliente UDP de telemetria do GT7.

Roda em uma thread separada: envia o heartbeat para o console, recebe os
pacotes na porta 33740, decifra, faz o parsing e entrega o dicionario pronto.
"""

from __future__ import annotations

import logging
import socket
import sys
import threading
import time
import traceback
from collections import deque
from typing import Any, Callable, Deque, Dict, Optional

from . import log
from . import protocol as proto

_reg = log.obter("cliente")

# reenvia o heartbeat a cada N pacotes recebidos (o console exige < 1000)
HEARTBEAT_EVERY_PACKETS = 100
# ...ou a cada N segundos se não estiver chegando nada
HEARTBEAT_EVERY_SECONDS = 2.0
# tempo sem pacotes antes de tentar o proximo tipo no modo automático
AUTO_FALLBACK_TIMEOUT = 3.0
# tempo sem pacotes para considerar a conexao caida
STALE_TIMEOUT = 2.0
# Pacote com packet_id até tantos atrás do último já entregue é atrasado ou
# repetido (a rede trocou a ordem): é descartado. Mais que isso é o jogo
# recomeçando a contagem, e vale como fluxo novo.
JANELA_FORA_DE_ORDEM = 120


class GT7Client:
    """Recebe e decodifica a telemetria do GT7.

    Uso:
        cli = GT7Client("192.168.0.10", packet_type="auto", on_packet=fn)
        cli.start()
        ...
        cli.stop()
    """

    def __init__(
        self,
        ps_ip: str,
        packet_type: str = "auto",
        bind_ip: str = "0.0.0.0",
        recv_port: int = proto.TELEMETRY_PORT,
        send_port: int = proto.HEARTBEAT_PORT,
        on_packet: Optional[Callable[[Dict[str, Any]], None]] = None,
    ) -> None:
        self.ps_ip = ps_ip
        self.requested_type = packet_type
        self.bind_ip = bind_ip
        self.recv_port = recv_port
        self.send_port = send_port
        self.on_packet = on_packet

        self._sock: Optional[socket.socket] = None
        self._thread: Optional[threading.Thread] = None
        self._stop = threading.Event()
        # reentrante: snapshot() segura o lock e consulta packet_rate
        self._lock = threading.RLock()

        # estado publico (leia via propriedades / snapshot())
        self.latest: Optional[Dict[str, Any]] = None
        self.latest_raw: Optional[bytes] = None
        self.latest_plain: Optional[bytes] = None
        self.detected_type: Optional[str] = None
        self.state = "parado"
        self.last_error = ""

        # estatísticas
        self.packets_received = 0
        self.packets_decoded = 0
        self.decode_errors = 0
        self.packets_lost = 0
        self.packets_out_of_order = 0
        self.heartbeats_sent = 0
        self._last_packet_id: Optional[int] = None
        self._times: Deque[float] = deque(maxlen=180)
        self.last_packet_time = 0.0

        self._auto_index = 0
        self._parado_de_proposito = False
        self._current_hb = (
            proto.AUTO_ORDER[0] if packet_type == "auto" else packet_type
        )

    # ------------------------------------------------------------------
    # ciclo de vida
    # ------------------------------------------------------------------
    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        _reg.info("conectando a %s (porta %d, heartbeat '%s' na %d, modo %s)",
                  self.ps_ip, self.recv_port, self._current_hb, self.send_port,
                  self.requested_type)
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, name="gt7-udp", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._thread:
            self._thread.join(timeout=2.0)
        self.state = "parado"
        # O resumo do fim é o que permite julgar a qualidade da captura
        # depois: 0,3% de perda é rede boa, 8% explica um gráfico serrilhado.
        total = self.packets_received or 1
        _reg.info("desconectado | %d recebidos, %d decodificados, %d erros, "
                  "%d perdidos (%.2f%%), %d fora de ordem, %d heartbeats",
                  self.packets_received, self.packets_decoded,
                  self.decode_errors, self.packets_lost,
                  100.0 * self.packets_lost / total, self.packets_out_of_order,
                  self.heartbeats_sent)
        log.zerar_limites("cliente.")

    # ------------------------------------------------------------------
    # informacoes
    # ------------------------------------------------------------------
    @property
    def packet_rate(self) -> float:
        """Pacotes por segundo medidos na janela recente."""
        with self._lock:
            if len(self._times) < 2:
                return 0.0
            span = self._times[-1] - self._times[0]
            return (len(self._times) - 1) / span if span > 0 else 0.0

    def snapshot(self) -> Dict[str, Any]:
        """Copia consistente do estado atual (para a UI)."""
        with self._lock:
            return {
                "state": self.state,
                "ps_ip": self.ps_ip,
                "requested_type": self.requested_type,
                "heartbeat_char": self._current_hb,
                "detected_type": self.detected_type,
                "packets_received": self.packets_received,
                "packets_decoded": self.packets_decoded,
                "decode_errors": self.decode_errors,
                "packets_lost": self.packets_lost,
                "packets_out_of_order": self.packets_out_of_order,
                "heartbeats_sent": self.heartbeats_sent,
                "rate": self.packet_rate,
                "last_error": self.last_error,
                "age": time.monotonic() - self.last_packet_time
                if self.last_packet_time
                else None,
                "data": self.latest,
                "raw": self.latest_raw,
                "plain": self.latest_plain,
            }

    # ------------------------------------------------------------------
    # interno
    # ------------------------------------------------------------------
    def definir_tipo(self, tipo: str) -> None:
        """Troca o tipo de pacote sem reconectar.

        O heartbeat é quem escolhe o formato: o console devolve o que for
        pedido. Trocar aqui e mandar um heartbeat na hora faz o fluxo mudar
        no pacote seguinte.

        Forçar um tipo desliga o rodízio automático — inclusive o
        `detected_type`, que antes sobrescrevia a escolha e prendia o
        programa no primeiro formato que respondeu.
        """
        with self._lock:
            self.requested_type = tipo
            if tipo == "auto":
                self._auto_index = 0
                self._current_hb = proto.AUTO_ORDER[0]
            else:
                self._current_hb = tipo
            # zera o histórico: o que valia para o tipo antigo não vale aqui
            self.detected_type = None
            # Todos os contadores da janela, não só parte deles: com
            # `packets_received` sobrevivendo ao zeramento o resumo saía
            # "480 recebidos, 180 decodificados, 0 erros" e a taxa de perda
            # era medida contra um total de outra era.
            self.packets_received = 0
            self.packets_decoded = 0
            self.decode_errors = 0
            self.packets_lost = 0
            self.packets_out_of_order = 0
            self._last_packet_id = None
            self.last_packet_time = 0.0
            self.last_error = ""
        _reg.info("tipo de pacote alterado para '%s'", tipo)
        # os erros do formato anterior não podem calar os do novo
        log.zerar_limites("cliente.")
        self._send_heartbeat()

    def _send_heartbeat(self) -> None:
        if not self._sock:
            return
        try:
            self._sock.sendto(self._current_hb.encode("ascii"), (self.ps_ip, self.send_port))
            self.heartbeats_sent += 1
        except OSError as exc:
            self.last_error = "falha ao enviar heartbeat: %s" % exc
            log.limitar(_reg, "cliente.hb", logging.WARNING,
                        "falha ao enviar heartbeat para %s: %s",
                        self.ps_ip, exc)

    def _run(self) -> None:
        try:
            self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            # No Windows, SO_REUSEADDR permite que dois processos escutem a mesma
            # porta e apenas um receba os pacotes - melhor falhar com erro claro.
            if not sys.platform.startswith("win"):
                self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            else:
                # Sem isso o Windows derruba o socket UDP com WinError 10054
                # quando o console responde ICMP "porta inalcancavel".
                try:
                    self._sock.ioctl(socket.SIO_UDP_CONNRESET, False)
                except (AttributeError, OSError):
                    pass
            self._sock.bind((self.bind_ip, self.recv_port))
            self._sock.settimeout(0.5)
        except OSError as exc:
            self.state = "erro"
            self.last_error = "não foi possível abrir a porta %d: %s" % (self.recv_port, exc)
            # Quase sempre é outra cópia do programa já escutando a porta.
            # Vale o traceback: o número do erro do Windows distingue os casos.
            _reg.exception("não foi possível abrir a porta %d em %s",
                           self.recv_port, self.bind_ip)
            return

        self.state = "aguardando"
        self._send_heartbeat()
        last_hb = time.monotonic()

        while not self._stop.is_set():
            now = time.monotonic()

            # heartbeat por tempo (quando não ha fluxo de pacotes)
            if now - last_hb >= HEARTBEAT_EVERY_SECONDS:
                self._maybe_rotate_type(now)
                self._send_heartbeat()
                last_hb = now

            try:
                data, addr = self._sock.recvfrom(4096)
            except socket.timeout:
                if self.last_packet_time and now - self.last_packet_time > STALE_TIMEOUT:
                    if self.state != "sem dados":
                        _reg.warning("fluxo interrompido: %.1f s sem pacote "
                                     "(último tipo %s)",
                                     now - self.last_packet_time,
                                     self.detected_type or "?")
                    self.state = "sem dados"
                continue
            except OSError as exc:
                if self._stop.is_set():
                    break
                self.last_error = "erro de socket: %s" % exc
                log.limitar(_reg, "cliente.socket", logging.WARNING,
                            "erro de socket ao receber: %s", exc)
                continue

            self.packets_received += 1
            try:
                ptype = proto.SIZE_TO_TYPE.get(len(data))
                plain = proto.decrypt(data, ptype)
                parsed = proto.add_derived(proto.parse(plain, ptype))
            except proto.DecodeError as exc:
                self.decode_errors += 1
                self.last_error = str(exc)
                # Limitado: um pacote que não decodifica costuma não
                # decodificar 60 vezes por segundo.
                log.limitar(_reg, "cliente.decode", logging.WARNING,
                            "falha ao decodificar (%d bytes, tipo %s): %s",
                            len(data), ptype or "?", exc)
                continue
            except Exception as exc:  # layout inesperado, não derruba a thread
                self.decode_errors += 1
                self.last_error = "%s: %s" % (type(exc).__name__, exc)
                log.limitar(_reg, "cliente.layout", logging.ERROR,
                            "layout inesperado (%d bytes, tipo %s): %s: %s",
                            len(data), ptype or "?", type(exc).__name__, exc)
                continue

            if self.state != "conectado":
                _reg.info("conectado: pacote %s (%d bytes) de %s",
                          parsed["packet_type"], len(data), addr[0])

            with self._lock:
                self.packets_decoded += 1
                self.detected_type = parsed["packet_type"]
                self.state = "conectado"
                self.last_packet_time = now
                self._times.append(now)
                pid = parsed["packet_id"]
                # Atrasado ou repetido: já passou, não vai para o gravador.
                # Antes ia, e o contador de perdas contava duas vezes: o
                # buraco quando o seguinte chegava antes, e de novo depois
                # que o atrasado puxava o último id para trás. O atrasado
                # conta como perdido (não foi usado) e como fora de ordem.
                atrasado = (self._last_packet_id is not None
                            and 0 <= self._last_packet_id - pid < JANELA_FORA_DE_ORDEM)
                if atrasado:
                    self.packets_out_of_order += 1
                    log.limitar(_reg, "cliente.ordem", logging.WARNING,
                                "pacote fora de ordem descartado: packet_id %d "
                                "depois do %d", pid, self._last_packet_id)
                else:
                    if self._last_packet_id is not None:
                        gap = pid - self._last_packet_id - 1
                        if 0 < gap < 1000:
                            self.packets_lost += gap
                            # Um buraco grande corta uma volta ao meio; o log
                            # diz se o dado estranho na análise tem causa na rede.
                            if gap >= 10:
                                log.limitar(_reg, "cliente.perda", logging.WARNING,
                                            "buraco de %d pacotes (~%.0f ms) "
                                            "no packet_id %d",
                                            gap, gap * 1000.0 / 60.0, pid)
                    self._last_packet_id = pid
                    self.latest = parsed
                    self.latest_raw = data
                    self.latest_plain = plain

            if self.on_packet and not atrasado:
                try:
                    self.on_packet(parsed)
                except Exception as exc:  # callback do usuário não derruba a thread
                    self.last_error = "callback: %s: %s" % (type(exc).__name__, exc)
                    # Com traceback: aqui mora o bug de gravação de volta, e
                    # sem a pilha não dá para saber em que ponto ele estourou.
                    log.limitar(_reg, "cliente.callback", logging.ERROR,
                                "erro no callback de pacote: %s: %s\n%s",
                                type(exc).__name__, exc,
                                "".join(traceback.format_exc()))

            # heartbeat por contagem de pacotes
            if self.packets_decoded % HEARTBEAT_EVERY_PACKETS == 0:
                self._send_heartbeat()
                last_hb = now

        try:
            if self._sock:
                self._sock.close()
        except OSError:
            pass
        self.state = "parado"

    def _maybe_rotate_type(self, now: float) -> None:
        """No modo automático, tenta o proximo tipo de pacote se nada chegou."""
        if self.requested_type != "auto":
            return
        if self.last_packet_time and now - self.last_packet_time < AUTO_FALLBACK_TIMEOUT:
            return
        if self.packets_decoded and self.detected_type:
            # já recebemos algo antes: mantém o tipo que funcionou
            self._current_hb = self.detected_type
            return
        if self._parado_de_proposito:
            return
        self._auto_index = (self._auto_index + 1) % len(proto.AUTO_ORDER)
        self._current_hb = proto.AUTO_ORDER[self._auto_index]
        # Limitado porque o rodízio gira a cada 2 s enquanto o console está
        # desligado — sem limite seriam 1.800 linhas por hora de espera.
        log.limitar(_reg, "cliente.rodizio", logging.INFO,
                    "sem resposta: tentando o heartbeat '%s'", self._current_hb,
                    intervalo=20.0)

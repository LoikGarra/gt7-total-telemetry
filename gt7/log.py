"""Registro de execução do programa.

Por que existe: o monitor roda por horas com a interface aberta e engole
exceções em vários pontos para não morrer no meio de uma sessão. Isso é o
certo para a interface e péssimo para diagnosticar — o erro aparece por um
instante numa etiqueta que é reescrita 20 vezes por segundo e acabou. Aqui
ele fica gravado.

Três restrições moldaram o módulo:

1. **O laço de 60 Hz não pode pesar.** Nada neste módulo é chamado por
   pacote. O que é por pacote passa por `limitar()`, que grava uma vez a
   cada 30 s e conta o resto.
2. **Um erro repetido não pode encher o disco.** Um pacote com layout
   inesperado vira 60 erros por segundo; sem limite são 3.600 linhas por
   minuto de uma mensagem só.
3. **Exceção não capturada tem de sobrar em algum lugar.** Vale para a
   thread principal, para as threads de trabalho e para os callbacks do
   Tk — cada um tem seu próprio mecanismo e nenhum deles é o outro.

Uso:

    from gt7 import log
    log.configurar("monitor")          # uma vez, no início do programa
    reg = log.obter("cliente")         # por módulo
    reg.info("conectado a %s", ip)
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import platform
import sys
import threading
import time
from datetime import datetime
from typing import Any, Dict, Optional, Tuple

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DIR_LOGS = os.path.join(RAIZ, "logs")

# 1 MB por arquivo, 5 arquivos: ~5 MB no total, que cobre várias sessões
# longas sem virar um problema de espaço.
TAMANHO_MAX = 1_000_000
ARQUIVOS_MANTIDOS = 5

# intervalo padrão do log limitado (segundos)
INTERVALO_LIMITE = 30.0

FORMATO = "%(asctime)s %(levelname)-5s %(name)-14s [%(threadName)s] %(message)s"

# Nomes curtos e em português, para a coluna caber em 5 caracteres sem cortar
# palavra ao meio — "WARNI" truncado era pior que não ter coluna.
for _nivel, _nome in ((logging.DEBUG, "DEBUG"), (logging.INFO, "INFO"),
                      (logging.WARNING, "AVISO"), (logging.ERROR, "ERRO"),
                      (logging.CRITICAL, "GRAVE")):
    logging.addLevelName(_nivel, _nome)

_raiz_log = logging.getLogger("gt7")
_configurado = False
_caminho = ""
_lock = threading.Lock()
_ultimas: Dict[str, Tuple[float, int]] = {}


# ---------------------------------------------------------------------------
# configuração
# ---------------------------------------------------------------------------
def configurar(nome: str = "gt7", nivel: Optional[int] = None,
               console: bool = False, capturar_excecoes: bool = True) -> str:
    """Liga o registro em `logs/<nome>.log`. Devolve o caminho do arquivo.

    Chamar duas vezes não duplica nada — a segunda chamada é ignorada, o que
    importa porque os programas acessórios importam uns aos outros.

    `nivel` vem do ambiente quando não é passado: `GT7_LOG=DEBUG` liga o
    detalhe sem mexer no código, que é o que se quer quando o problema só
    aparece na máquina do usuário.
    """
    global _configurado, _caminho
    if _configurado:
        return _caminho

    if nivel is None:
        nivel = _nivel_do_ambiente()

    try:
        os.makedirs(DIR_LOGS, exist_ok=True)
    except OSError:
        # sem pasta de log o programa continua: registrar é acessório, e
        # derrubar o monitor por causa disso seria o pior desfecho possível.
        return ""

    _caminho = os.path.join(DIR_LOGS, "%s.log" % nome)
    _raiz_log.setLevel(nivel)
    _raiz_log.propagate = False

    try:
        arq = logging.handlers.RotatingFileHandler(
            _caminho, maxBytes=TAMANHO_MAX, backupCount=ARQUIVOS_MANTIDOS,
            encoding="utf-8")
    except OSError:
        return ""
    arq.setFormatter(logging.Formatter(FORMATO))
    arq.setLevel(nivel)
    _raiz_log.addHandler(arq)

    if console:
        con = logging.StreamHandler(sys.stderr)
        con.setFormatter(logging.Formatter(
            "%(levelname)-5.5s %(name)-14s %(message)s"))
        con.setLevel(nivel)
        _raiz_log.addHandler(con)

    _configurado = True
    if capturar_excecoes:
        _instalar_hooks()
    _cabecalho(nome)
    return _caminho


_APELIDOS = {"AVISO": logging.WARNING, "ERRO": logging.ERROR,
             "GRAVE": logging.CRITICAL, "TUDO": logging.DEBUG}


def _nivel_do_ambiente() -> int:
    """`GT7_LOG=DEBUG` (ou AVISO, ERRO...) muda o nível sem tocar no código.

    Serve para quando o problema só aparece na máquina do usuário: ele roda
    uma vez com a variável ligada e manda o arquivo.
    """
    bruto = (os.environ.get("GT7_LOG") or "").strip().upper()
    if not bruto:
        return logging.INFO
    if bruto in _APELIDOS:
        return _APELIDOS[bruto]
    valor = getattr(logging, bruto, None)
    return valor if isinstance(valor, int) else logging.INFO


def obter(nome: str) -> logging.Logger:
    """O registrador de um módulo: `log.obter("cliente")` -> `gt7.cliente`."""
    return logging.getLogger("gt7." + nome if not nome.startswith("gt7") else nome)


def caminho() -> str:
    """Arquivo de log atual, ou string vazia se o registro não subiu."""
    return _caminho


def ativo() -> bool:
    return _configurado


def _cabecalho(nome: str) -> None:
    """Primeira linha de cada execução.

    O que está aqui é o que costuma faltar quando se lê um log alheio: qual
    versão rodou, em que Python, em que sistema. Sem isso metade dos relatos
    termina em "na minha máquina funciona".
    """
    reg = obter("inicio")
    try:
        from . import __version__ as versao
    except Exception:
        versao = "?"
    reg.info("=" * 60)
    reg.info("%s | gt7 %s | %s", nome, versao,
             datetime.now().strftime("%Y-%m-%d %H:%M:%S"))
    reg.info("python %s | %s %s", platform.python_version(),
             platform.system(), platform.release())
    reg.info("pasta: %s", RAIZ)


# ---------------------------------------------------------------------------
# log limitado — para o que acontece a 60 Hz
# ---------------------------------------------------------------------------
def limitar(registrador: logging.Logger, chave: str, nivel: int,
            msg: str, *args: Any, intervalo: float = INTERVALO_LIMITE) -> None:
    """Grava no máximo uma vez por `intervalo`, contando o que ficou de fora.

    Pensado para o caminho quente: erro de decodificação, pacote perdido,
    callback que falha. A linha gravada sai assim:

        layout inesperado: struct.error ... (+1798 vezes em 30.0 s)

    O número suprimido não é ruído: é ele que diz se o problema é um pacote
    estranho isolado ou um formato que mudou.
    """
    agora = time.monotonic()
    with _lock:
        ultimo, suprimidos = _ultimas.get(chave, (0.0, 0))
        if ultimo and agora - ultimo < intervalo:
            _ultimas[chave] = (ultimo, suprimidos + 1)
            return
        _ultimas[chave] = (agora, 0)
        decorrido = agora - ultimo if ultimo else 0.0

    if suprimidos:
        msg = msg + " (+%d vezes em %.1f s)" % (suprimidos, decorrido)
    registrador.log(nivel, msg, *args)


def zerar_limites(prefixo: str = "") -> None:
    """Esquece o histórico do log limitado.

    Chamado quando o contexto muda — trocar o tipo de pacote, por exemplo:
    os erros do formato anterior não devem suprimir os do novo.

    Antes de esquecer, grava o que ficou pendente: sem isso um erro que
    ocorreu três vezes e um que ocorreu três mil ficam idênticos no arquivo,
    porque o contador só sai junto da *próxima* emissão — que pode nunca vir.
    """
    reg = obter("limite")
    with _lock:
        chaves = [k for k in _ultimas if not prefixo or k.startswith(prefixo)]
        pendentes = [(k, _ultimas[k][1]) for k in chaves if _ultimas[k][1]]
        for k in chaves:
            del _ultimas[k]
    for chave, quantas in pendentes:
        reg.info("'%s' repetiu mais %d vez(es) sem ser gravada", chave, quantas)


# ---------------------------------------------------------------------------
# exceções que ninguém pegou
# ---------------------------------------------------------------------------
def _instalar_hooks() -> None:
    """Thread principal e threads de trabalho.

    São dois mecanismos separados: `sys.excepthook` não vê o que estoura
    dentro de uma thread. Como o cliente UDP e as chamadas de IA rodam em
    threads, sem o segundo hook o log perderia justamente os casos mais
    difíceis de reproduzir.
    """
    reg = obter("excecao")
    anterior = sys.excepthook

    def principal(tipo, valor, tb):
        if not issubclass(tipo, KeyboardInterrupt):
            reg.critical("exceção não tratada", exc_info=(tipo, valor, tb))
        anterior(tipo, valor, tb)

    sys.excepthook = principal

    hook_thread = getattr(threading, "excepthook", None)
    if hook_thread is not None:                     # Python 3.8+
        anterior_thread = hook_thread

        def em_thread(args):
            if not issubclass(args.exc_type, SystemExit):
                reg.critical("exceção não tratada na thread %s",
                             getattr(args, "thread", None)
                             and args.thread.name or "?",
                             exc_info=(args.exc_type, args.exc_value,
                                       args.exc_traceback))
            anterior_thread(args)

        threading.excepthook = em_thread


def instalar_hook_tk(raiz: Any) -> None:
    """O terceiro mecanismo: callbacks do Tkinter.

    O Tk captura o que estoura dentro de um callback e chama
    `report_callback_exception` — que por padrão só imprime no stderr, e num
    programa iniciado pelo Explorer do Windows não há stderr para ninguém
    ver. É por isso que um erro num clique de botão hoje desaparece sem
    deixar rastro.
    """
    reg = obter("interface")

    def relatar(tipo, valor, tb):
        reg.error("erro em callback da interface", exc_info=(tipo, valor, tb))

    try:
        raiz.report_callback_exception = relatar
    except Exception:
        pass


# ---------------------------------------------------------------------------
# utilidades
# ---------------------------------------------------------------------------
def excecao(registrador: logging.Logger, contexto: str, exc: BaseException,
            nivel: int = logging.WARNING) -> None:
    """Registra uma exceção que o código tratou de propósito.

    Uma linha só com o tipo e a mensagem — sem traceback, porque o ponto
    aqui é que o erro era esperado e a recuperação foi deliberada. Para
    traceback completo use `registrador.exception(...)`.
    """
    registrador.log(nivel, "%s: %s: %s", contexto, type(exc).__name__, exc)


def ler_recente(linhas: int = 200) -> str:
    """As últimas linhas do log, para mostrar dentro do próprio programa.

    Existe para não obrigar o usuário a caçar o arquivo no disco quando algo
    dá errado — a interface mostra e ele copia.
    """
    if not _caminho or not os.path.exists(_caminho):
        return "(sem registro)"
    try:
        with open(_caminho, "r", encoding="utf-8", errors="replace") as fh:
            return "".join(fh.readlines()[-linhas:])
    except OSError as exc:
        return "(não foi possível ler o log: %s)" % exc

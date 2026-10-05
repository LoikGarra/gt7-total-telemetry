"""Comentário e análise por IA da comparação entre duas voltas.

Desligado por padrão: só roda quando você marca a caixa na aba Comparar, e só
para comparações de voltas individuais. Nada é enviado sem esse clique.

O que sai daqui é um resumo **numérico** da comparação (tempos por setor,
velocidades em cada curva, uso de pedais, temperatura dos pneus) — nunca a
telemetria bruta. São algumas centenas de números, não os 150 mil pontos.

Há dois caminhos para falar com o Claude, e eles cobram de formas diferentes:

    "assinatura"  chama o Claude Code em modo headless (`claude -p`). Usa o
                  login que você já tem no app/CLI, então **não gera cobrança
                  avulsa** — consome a cota da sua assinatura Pro/Max, a mesma
                  que você gasta usando o Claude Code normalmente.

    "api"         usa o SDK `anthropic` com ANTHROPIC_API_KEY. É a API da
                  Anthropic, cobrada por token em console.anthropic.com, conta
                  separada da assinatura do claude.ai.

Por padrão o programa prefere a assinatura, e só cai para a API se o Claude
Code não estiver instalado ou logado. Automatizar a *janela* do app desktop
(colar prompt, ler a resposta da tela) não é opção: os termos de uso proíbem
acesso automatizado ao app, e o modo headless do CLI é o caminho suportado
que dá exatamente o mesmo resultado.
"""

from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import tempfile
import time
from typing import Any, Dict, List, Optional, Tuple

from . import analysis as an
from . import log
from .session import Lap, Session

_reg = log.obter("ia")

ASSINATURA = "assinatura"   # claude -p, cota da assinatura
API = "api"                 # SDK anthropic, cobra por token

# Na assinatura o que pesa é cota, não dinheiro: Sonnet resolve bem essa
# análise e gasta bem menos que Opus. Na API quem paga é você, então lá vale
# o modelo mais forte.
MODELO_ASSINATURA = "claude-sonnet-4-6"
MODELO_API = "claude-opus-5"
MODELO = MODELO_API  # compatibilidade

# Medido nesta máquina com uma comparação real (prompt de 10 KB):
#   raciocínio desligado ....  23 s
#   raciocínio à vontade .... 197 s, 10.150 tokens só de pensamento
# A resposta longa é um pouco mais afiada (pegou uma frenagem espúria que a
# curta não viu), mas 3 minutos numa janela de UI é inviável como padrão.
# Folgado de propósito: 25 s é o tempo em hora tranquila, mas quando a conta
# está perto do limite da cota o mesmo pedido passa de 5 min. Timeout curto
# aqui só transforma lentidão em erro na cara do usuário.
TIMEOUT_RAPIDO_S = 420
TIMEOUT_PROFUNDO_S = 900

SISTEMA = """Você é um engenheiro de pista experiente analisando telemetria de \
Gran Turismo 7 para um piloto brasileiro. Responda em português do Brasil.

Você recebe a comparação numérica entre duas voltas. Sua tarefa é dizer, de \
forma direta e acionável, onde está a diferença de tempo e o que fazer a \
respeito.

Regras:
- Vá direto ao ponto. Sem introdução, sem repetir os números de volta que o \
piloto já vê na tela.
- Ancore cada afirmação em um número concreto da telemetria (setor, curva, \
distância, velocidade, temperatura).
- Separe o que é ganho de pilotagem do que é característica do carro ou do \
pneu. Se a diferença vier de temperatura de pneu fora de janela, diga isso.
- No máximo 5 pontos, o mais importante primeiro.
- Se os dados não sustentarem uma conclusão, diga que não dá para afirmar. \
Não invente causa para diferença pequena (abaixo de 0,1 s por setor é ruído).
- Se uma das voltas tiver marcação de problema (box, batida, saída de pista, \
tráfego), leve isso em conta antes de atribuir a diferença à pilotagem.

Formato: linhas curtas começando com "- ". Sem markdown de cabeçalho."""


class IAIndisponivel(Exception):
    """Falta o pacote anthropic ou uma credencial."""


def _exe_claude() -> Optional[str]:
    """Caminho do CLI do Claude Code. No Windows isso resolve para claude.CMD."""
    return shutil.which("claude")


def _checar_assinatura() -> Tuple[bool, str]:
    exe = _exe_claude()
    if not exe:
        return False, ("Claude Code não encontrado no PATH — instale com "
                       "npm i -g @anthropic-ai/claude-code")
    return True, "assinatura (Claude Code headless, sem cobrança avulsa)"


def _checar_api() -> Tuple[bool, str]:
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False, "pacote 'anthropic' não instalado — pip install anthropic"
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True, "API (cobrada por token, conta separada da assinatura)"
    return False, "sem ANTHROPIC_API_KEY"


def backends() -> List[Tuple[str, bool, str]]:
    """[(id, disponivel, motivo)] para os dois caminhos, sem tocar na rede."""
    ok_a, m_a = _checar_assinatura()
    ok_p, m_p = _checar_api()
    return [(ASSINATURA, ok_a, m_a), (API, ok_p, m_p)]


def escolher_backend(preferido: str = "") -> Tuple[str, str]:
    """Resolve qual caminho usar. Levanta IAIndisponivel se nenhum serve."""
    tabela = {b: (ok, m) for b, ok, m in backends()}
    if preferido:
        ok, motivo = tabela.get(preferido, (False, "backend desconhecido"))
        if not ok:
            raise IAIndisponivel(motivo)
        return preferido, motivo
    for b in (ASSINATURA, API):          # assinatura primeiro: não cobra avulso
        ok, motivo = tabela[b]
        if ok:
            return b, motivo
    raise IAIndisponivel(
        "nenhum caminho disponível — instale o Claude Code (usa sua "
        "assinatura) ou defina ANTHROPIC_API_KEY (cobra por token)")


def disponivel(preferido: str = "") -> tuple:
    """(pode_usar, motivo). Não faz chamada de rede."""
    try:
        _, motivo = escolher_backend(preferido)
        return True, motivo
    except IAIndisponivel as exc:
        return False, str(exc)


# ---------------------------------------------------------------------------
# resumo numérico enviado ao modelo
# ---------------------------------------------------------------------------
def _resumo_volta(v: Lap, s: Optional[Session], rotulo: str) -> Dict[str, Any]:
    st = an.estatisticas_volta(v)
    met = an.metricas_volta(v)
    curvas = an.detectar_curvas(v)
    setores = an.setores(v, 3)
    d = {
        "rotulo": rotulo,
        "volta": v.numero,
        "tempo": st["tempo_str"],
        "tempo_ms": st["tempo_ms"],
        "distancia_m": round(st["distancia_m"]),
        "marcacoes": v.rotulo_flags() or "nenhuma",
        "nota_do_piloto": v.nota or "",
        "vel_max_kmh": round(st["vel_max"], 1),
        "vel_media_kmh": round(st["vel_media"], 1),
        "vel_media_em_curva_kmh": round(met["vel_media_curvas"], 1),
        "acelerador_cheio_pct": round(st["acel_cheio_pct"]),
        "tempo_freando_s": round(met["tempo_freio_s"], 1),
        "tempo_sem_pedal_s": round(met["tempo_coasting_s"], 1),
        "g_lateral_max": round(met["g_lat_max"], 2),
        "g_frenagem_max": round(met["g_lon_frenagem"], 2),
        "trocas_marcha": met["trocas_marcha"],
        "setores_s": [round(x["tempo_ms"] / 1000, 3) for x in setores],
        "temp_pneus_media_C": {an.RODA_LABEL[r]: round(st["temp_%s_med" % r], 1)
                               for r in an.RODAS},
        "temp_pneus_max_C": {an.RODA_LABEL[r]: round(st["temp_%s_max" % r], 1)
                             for r in an.RODAS},
        "curvas": [{"n": c["n"], "lado": c["lado"],
                    "dist_m": round(c["dist_apex"]),
                    "entrada_kmh": round(c["vel_entrada"], 1),
                    "apice_kmh": round(c["vel_apex"], 1),
                    "saida_kmh": round(c["vel_saida"], 1)}
                   for c in curvas[:20]],
        "frenagens": [{"dist_m": round(z["dist_inicio"]),
                       "de_kmh": round(z["vel_entrada"], 1),
                       "para_kmh": round(z["vel_saida"], 1),
                       "duracao_s": round(z["duracao_s"], 2)}
                      for z in met["zonas_freio"][:15]],
    }
    if s:
        d["carro"] = s.car_name
        d["categoria"] = s.car_category
        d["pneu_informado"] = v.pneu or ""
        d["pista"] = s.pista or s.pista_auto
    return d


def montar_contexto(vA: Lap, sA: Optional[Session],
                    vB: Lap, sB: Optional[Session]) -> Dict[str, Any]:
    a = _resumo_volta(vA, sA, "A")
    b = _resumo_volta(vB, sB, "B")
    ctx: Dict[str, Any] = {"volta_A": a, "volta_B": b}
    if a["tempo_ms"] > 0 and b["tempo_ms"] > 0:
        ctx["diferenca_s"] = round((a["tempo_ms"] - b["tempo_ms"]) / 1000, 3)
    if len(a["setores_s"]) == len(b["setores_s"]) == 3:
        ctx["diferenca_por_setor_s"] = [round(a["setores_s"][i] - b["setores_s"][i], 3)
                                        for i in range(3)]
    # delta acumulado ao longo da volta, amostrado
    total = min(vA.distancia_m, vB.distancia_m)
    if total > 100:
        dA = an.reamostrar(vA, ["t_ms", "speed_kmh"], n=40, dist_total=total)
        dB = an.reamostrar(vB, ["t_ms", "speed_kmh"], n=40, dist_total=total)
        ctx["delta_ao_longo_da_volta"] = [
            {"dist_m": round(dA["dist_m"][i]),
             "delta_s": round((dA["t_ms"][i] - dB["t_ms"][i]) / 1000, 2),
             "vel_A": round(dA["speed_kmh"][i]),
             "vel_B": round(dB["speed_kmh"][i])}
            for i in range(0, 40, 2)]
    return ctx


# ---------------------------------------------------------------------------
# chamada
# ---------------------------------------------------------------------------
def _montar_prompt(vA: Lap, sA, vB: Lap, sB, pergunta: str) -> str:
    ctx = montar_contexto(vA, sA, vB, sB)
    texto = ("Comparação de duas voltas em JSON:\n\n"
             + json.dumps(ctx, ensure_ascii=False, indent=1))
    if pergunta.strip():
        texto += "\n\nPergunta específica do piloto: " + pergunta.strip()
    else:
        texto += ("\n\nOnde a volta A perde ou ganha para a B, e o que o piloto "
                  "deve mudar? Comente também o comportamento térmico dos pneus "
                  "se ele estiver influenciando.")
    return texto


# ---------------------------------------------------------------------------
# caminho 1: assinatura, via Claude Code headless
# ---------------------------------------------------------------------------
def _via_assinatura(sistema: str, texto: str, modelo: str = "",
                   profundo: bool = False) -> str:
    """`claude -p` falando por arquivos, nunca por pipe.

    Duas armadilhas do Windows justificam esse jeito esquisito de chamar:

    1. O `claude` do PATH é um .CMD. O cmd.exe fica no meio repassando os
       fluxos e só drena ~4 KB de stdin antes de encher o buffer do pipe e
       travar de vez. Medido: 4 KB responde em 4 s, 10,6 KB não volta nunca.
    2. Quando o timeout estoura e o cmd.exe morre, o node filho sobrevive
       segurando o pipe de stdout — e o `subprocess.run` fica preso esperando
       um EOF que não vem, ignorando o próprio timeout.

    Com arquivos nos três fluxos, nenhum dos dois acontece. Passar o prompt
    como argumento também não serve: o cmd.exe corta a linha em 8191 chars.
    """
    exe = _exe_claude()
    if not exe:
        raise IAIndisponivel("Claude Code não encontrado no PATH")
    cmd = [exe, "-p",
           "--output-format", "json",
           "--model", modelo or MODELO_ASSINATURA,
           "--system-prompt", sistema,
           "--tools", "",                 # nenhuma ferramenta
           "--strict-mcp-config",         # nenhum servidor MCP
           "--setting-sources", "",       # ignora CLAUDE.md, skills, hooks
           "--no-session-persistence"]
    limite = TIMEOUT_PROFUNDO_S if profundo else TIMEOUT_RAPIDO_S
    amb = dict(os.environ)
    # sem isso o modelo gasta ~10 mil tokens pensando: 197 s em vez de 23 s
    amb["MAX_THINKING_TOKENS"] = "31999" if profundo else "0"
    extra = {"env": amb}
    if os.name == "nt":
        # sem isso pisca um console preto por cima da janela do programa
        extra["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)

    _reg.info("analise por assinatura: modelo %s, profundo=%s, "
              "%d caracteres de prompt",
              modelo or MODELO_ASSINATURA, profundo, len(texto))
    t0 = time.monotonic()
    pasta = tempfile.mkdtemp(prefix="gt7ia_")
    f_ent = os.path.join(pasta, "prompt.txt")
    f_sai = os.path.join(pasta, "saida.json")
    f_err = os.path.join(pasta, "erro.txt")
    try:
        with io.open(f_ent, "w", encoding="utf-8") as fh:
            fh.write(texto)
        with io.open(f_ent, "r", encoding="utf-8") as ent, \
             io.open(f_sai, "wb") as sai, io.open(f_err, "wb") as err:
            try:
                proc = subprocess.Popen(cmd, stdin=ent, stdout=sai, stderr=err,
                                        **extra)
            except OSError as exc:
                raise IAIndisponivel("não consegui executar o Claude Code: %s"
                                     % exc)
            try:
                proc.wait(timeout=limite)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait()
                _reg.warning("claude -p estourou %d s e foi morto "
                             "(profundo=%s)", limite, profundo)
                # Quando a cota da assinatura acaba o CLI não devolve erro:
                # fica esperando a janela renovar. Daqui isso é igualzinho a
                # lentidão, então a mensagem cita as duas possibilidades.
                raise IAIndisponivel(
                    "o Claude Code não respondeu em %d s — ou a análise é "
                    "pesada demais, ou a cota da assinatura acabou (ele "
                    "espera a renovação em silêncio). Tente mais tarde ou "
                    "use a API." % limite)

        saida = io.open(f_sai, encoding="utf-8", errors="replace").read().strip()
        erro = io.open(f_err, encoding="utf-8", errors="replace").read().strip()
        # Duracao e o numero que diz se vale usar o modo profundo e se a
        # cota esta apertada (quando aperta, o CLI so demora).
        _reg.info("claude -p terminou em %.1f s | codigo %s | "
                  "%d B de saida, %d B de erro",
                  time.monotonic() - t0, proc.returncode, len(saida), len(erro))
        if erro:
            _reg.debug("stderr do claude -p: %s", erro[:2000])
    finally:
        shutil.rmtree(pasta, ignore_errors=True)

    if not saida:
        ultima = erro.splitlines()[-1] if erro else ""
        raise IAIndisponivel("Claude Code não retornou nada"
                             + (": " + ultima if ultima else ""))
    try:
        d = json.loads(saida)
    except ValueError:
        raise IAIndisponivel("resposta do Claude Code ilegível: " + saida[:200])
    if d.get("is_error"):
        motivo = str(d.get("result") or d.get("error") or "erro não descrito")
        m = motivo.lower()
        if "login" in m or "auth" in m:
            motivo += " — rode 'claude' uma vez no terminal para entrar"
        elif "limit" in m or "quota" in m or "cota" in m:
            motivo += " — cota da assinatura esgotada"
        raise IAIndisponivel(motivo)
    return str(d.get("result") or "").strip() or "(resposta vazia)"


# ---------------------------------------------------------------------------
# caminho 2: API da Anthropic, cobrada por token
# ---------------------------------------------------------------------------
def _via_api(sistema: str, texto: str, modelo: str = "",
             profundo: bool = False) -> str:
    import anthropic
    cliente = anthropic.Anthropic()
    extra = {"thinking": {"type": "adaptive"}} if profundo else {}
    _reg.info("analise pela API: modelo %s, profundo=%s, "
              "%d caracteres de prompt", modelo or MODELO_API, profundo,
              len(texto))
    t0 = time.monotonic()
    try:
        resp = cliente.messages.create(
            model=modelo or MODELO_API,
            # o raciocínio conta dentro de max_tokens: com folga o comentário
            # não sai cortado no meio
            max_tokens=8000,
            system=sistema,
            messages=[{"role": "user", "content": texto}],
            **extra
        )
    except anthropic.AuthenticationError:
        raise IAIndisponivel("credencial recusada pela API")
    except anthropic.RateLimitError:
        raise IAIndisponivel("limite de uso atingido, tente de novo em instantes")
    except anthropic.APIConnectionError:
        raise IAIndisponivel("sem conexão com a API")

    uso = getattr(resp, "usage", None)
    _reg.info("API respondeu em %.1f s | modelo %s | entrada %s, saida %s tokens",
              time.monotonic() - t0, modelo or MODELO_API,
              getattr(uso, "input_tokens", "?"),
              getattr(uso, "output_tokens", "?"))
    if resp.stop_reason == "refusal":
        return "A IA recusou responder a esta análise."
    partes = [b.text for b in resp.content if b.type == "text"]
    return "\n".join(partes).strip() or "(resposta vazia)"


# ---------------------------------------------------------------------------
def analisar(vA: Lap, sA: Optional[Session], vB: Lap, sB: Optional[Session],
             pergunta: str = "", backend: str = "",
             modelo: str = "", profundo: bool = False) -> str:
    """Pede o comentário ao Claude. Bloqueia — chame de uma thread.

    `backend` vazio deixa o programa escolher: assinatura se der, API se não.
    `profundo` solta o raciocínio do modelo: responde melhor e demora muito
    mais (~3 min contra ~25 s).
    """
    escolhido, _ = escolher_backend(backend)
    texto = _montar_prompt(vA, sA, vB, sB, pergunta)
    if escolhido == ASSINATURA:
        return _via_assinatura(SISTEMA, texto, modelo, profundo)
    return _via_api(SISTEMA, texto, modelo, profundo)

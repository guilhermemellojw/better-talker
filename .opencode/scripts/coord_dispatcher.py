#!/usr/bin/env python3
"""Despachante mínimo da automação (P1.3/P1.4/P1.5): fila -> sessão certa.

Gatilho **manual** (sem daemon): lê missões JSON de um diretório local no
Fedora, valida destinatário/escopo/modelo **antes de qualquer POST**,
cria a sessão na worktree da missão com o kernel entregue no prompt,
coleta evidências e grava o registro de avaliação da D-014 ao fim
(modelo, custo, tokens, sucesso/falha, retrabalho).

Reutiliza as peças provadas: pool vivo da P1.1 (``coord_model_pool``),
criação de sessão/prompt/evidências da P1.2 (mesmos endpoints, id de
prompt ``msg_...``, estado persistido antes de cada POST) e as
primitivas do piloto (``coord_pilot``: cliente restrito a 127.0.0.1,
``--auth-env``). Seleção de modelo: gratuito do pool primeiro; pago da
franquia Go só com critério da D-014 registrado na missão
(``pool_esgotado`` | ``avaliacao`` | ``qualidade`` + justificativa);
consumo extraordinário além da assinatura nunca é selecionado.

Garantias:

- Sem ``--dispatch-next`` é somente leitura (dry-run): nenhum POST.
- Divergência de destinatário, escopo, worktree, modelo ou autorização
  bloqueia **sem enviar** e fica registrada no estado.
- WIP 1 por agente: missão em andamento/UNKNOWN do mesmo agente bloqueia
  novo despacho para ele.
- Ambiguidade em POST vira ``UNKNOWN`` persistido; nunca reenvio cego.
  ``--status`` reconcilia somente com GET.
- Estado numa fonte única local (JSON 0600): missões + avaliações.
- Merge/schema/TRUST/release continuam só com autorização do mantenedor;
  o despachante não mergeia nada.

P1.4 (troca em limite entre missões): erro de rate limit/quota na
criação, no prompt ou na execução marca o modelo como limitado com
cooldown registrado no estado; a missão seguinte seleciona outro
gratuito do pool (rotação por menor uso no tier de contexto), pool
esgotado cai em pago da franquia Go pelo critério da D-014 ou pausa
avisando. Rejeição definitiva antes da aceitação do prompt
(``BLOCKED_LIMIT``) deixa a missão elegível para novo despacho em outro
modelo; limite durante a execução não reenvia (retomada é a P1.5).
Dry-run e despacho compartilham o mesmo caminho de seleção, com
releitura limitada do catálogo quando o pool vem vazio (instância
aquecendo após restart devolveu pool vazio no dry-run e modelo no
despacho, evidência de 26/12/2026).

P1.5 (troca no meio da tarefa): limite durante a execução grava
checkpoint (missão, sessão, modelo, evidências parciais, confirmado),
reconcilia por leitura antes de qualquer novo envio e retoma em outro
modelo do pool — ou pago da franquia com critério D-014 se o pool
esgotar — com prompt de continuação que manda verificar o estado e
não repetir o já feito. Escrita ambígua vira ``UNKNOWN`` e bloqueia
com motivo, sem duplicar. Tentativas por missão têm teto configurável
com limite seguro; cada tentativa, incluindo a interrompida, entra na
avaliação integrada.

P1.6 (coordenador único e QA por risco, D-015): o despachante é o
único coordenador de despacho; o supervisor S só observa (SHADOW),
sem proposta paralela obrigatória por missão. Cada missão declara os
caminhos que pretende tocar (``paths``) e o classificador de risco
por **lista fechada** grava ``risk`` e ``qa_required`` no registro e
na avaliação: baixo risco (docs não-governança, testes, comentários)
= um revisor, sem camadas; alto risco (código de produto, schema,
TRUST, workflows, governança, permissões — e qualquer caminho fora
da lista ou missão sem ``paths``) = autor≠revisor e gates completos.
Tamanho de diff não entra no critério.

Falhas de campo de 26/12/2026 (operação de produto do PR #114):
modelo que devolve vazio (idle imediato, zero tokens) entra em
quarentena/cooldown e a missão retoma reconciliada em outro modelo,
sem depender de Ctrl+C; ``--close-unknown`` encerra oficialmente
missão UNKNOWN reconciliada somente leitura, liberando o WIP do
agente sem reenvio; timeout de polling configurável fecha em UNKNOWN
honesto com evidência de progresso, distinguindo sessão trabalhando
de sessão travada/vazia.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Callable, Optional, Sequence

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))

import coord_model_pool as pool_mod  # noqa: E402
import coord_pilot as pilot  # noqa: E402

KERNEL_REL = "docs/operations/AGENT_KERNEL.md"
AGENT_ID = "build"  # agente OpenCode das sessões; papel vai no prompt/estado
ROLES = {"A", "B", "C", "D", "E", "S", "coordenador"}
PAID_CRITERIA = {"pool_esgotado", "avaliacao", "qualidade"}
ACTIVE_STATES = {"DISPATCHING", "RUNNING", "UNKNOWN", "RESULT_NOT_OBSERVED"}
DEFAULT_COOLDOWN_SECONDS = 3600.0
DEFAULT_TIMEOUT_SECONDS = 1800.0
# Graça antes de declarar resposta vazia: sessão idle imediato com zero
# tokens (caso iceman-contributor-free, 26/12/2026) só conta depois
# desse prazo desde o aceite do prompt, para não confundir com a
# transição normal busy -> idle de uma resposta muito rápida ainda
# sem tokens contabilizados.
DEFAULT_EMPTY_GRACE_SECONDS = 15.0
DEFAULT_MAX_ATTEMPTS = 3
MAX_ATTEMPTS_CAP = 5  # teto seguro de tentativas por missão (P1.5)
# AUTO-8: detector de repetição/falta de progresso no polling.
DEFAULT_NO_PROGRESS_STALL_SECONDS = 300.0
DEFAULT_REPEAT_THRESHOLD = 3
MIN_REPEAT_THRESHOLD = 2
_LIMIT_PATTERNS = (
    "rate limit", "rate_limit", "ratelimit", "too many requests",
    "quota", "usage limit", "limit reached", "limit exceeded",
    "insufficient_quota", "overloaded", "capacity",
)
DEFAULT_QUEUE = os.path.expanduser("~/.local/state/better-talker/queue")
DEFAULT_STATE = os.path.expanduser(
    "~/.local/state/better-talker/dispatcher/state.json")
_MISSION_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{2,80}$")

# QA por risco (P1.6/D-015): lista fechada de caminhos de baixo risco.
# Qualquer caminho fora dela — ou missão sem paths declarados — é alto
# risco (falha fechado). Governança é alto mesmo sendo .md.
_GOVERNANCE_DOCS = {
    "docs/operations/AGENT_KERNEL.md", "docs/COORDINATOR.md",
    "docs/TEAM_COORDINATION.md", "docs/DECISIONS.md",
    "docs/AGENT_HANDOFF.md", "docs/ACTIVE_TASKS.md",
    "docs/DELIVERY_POLICY.md", "docs/FREEZE.md",
}
_LOW_RISK_PREFIXES = ("docs/",)  # exceto _GOVERNANCE_DOCS
_LOW_RISK_TEST_MARKERS = ("/test_", "Test.kt", "Test.java", "_test.py")


def classify_risk(paths: Optional[Sequence[str]]) -> dict[str, Any]:
    """Risco da missão por lista fechada de caminhos (P1.6/D-015).

    Baixo: docs não-governança, arquivos de teste. Alto: todo o resto
    (código de produto, schema, TRUST, workflows, governança,
    permissões, caminho desconhecido) e missão sem paths declarados.
    Comentário em código de produto segue o caminho: alto.
    """
    if not paths:
        return {"risk": "high", "qa_required": "author_ne_reviewer_full",
                "risk_reason": "sem paths declarados; falha fechado"}
    high = []
    for raw in paths:
        path = str(raw).replace("\\", "/")
        while path.startswith("./"):
            path = path[2:]
        if path in _GOVERNANCE_DOCS or path.startswith(".github/") \
                or path.startswith(".opencode/"):
            high.append(path)
        elif path.startswith(_LOW_RISK_PREFIXES) and path.endswith(".md"):
            continue
        elif any(marker in f"/{path}" for marker in _LOW_RISK_TEST_MARKERS) \
                or "/test/" in path or "/androidTest/" in path:
            continue
        else:
            high.append(path)
    if high:
        return {"risk": "high", "qa_required": "author_ne_reviewer_full",
                "risk_reason": f"caminhos de alto risco: {', '.join(high)}"}
    return {"risk": "low", "qa_required": "one_reviewer",
            "risk_reason": "só docs não-governança e/ou testes"}


class DispatchError(Exception):
    """Bloqueio explícito; nunca vira fallback silencioso."""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _data(payload: Any) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload, dict) else None
    return data if isinstance(data, dict) else {}


def _get(client: Any, path: str) -> dict[str, Any]:
    status, payload = client.request("GET", path)
    if status != 200:
        raise DispatchError(f"GET {path} falhou: HTTP {status}")
    return payload


def _error_summary(response: Any) -> Optional[str]:
    if not isinstance(response, dict):
        return None
    parts = []
    for key in ("_tag", "name", "message", "error"):
        value = response.get(key)
        if isinstance(value, str) and value:
            parts.append(f"{key}={value}")
    if not parts:
        return None
    return "; ".join(parts)[:500]


def _parse_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=timezone.utc)


def classify_limit(status: Optional[int], response: Any = None,
                   exc: Optional[BaseException] = None) -> Optional[str]:
    """Evidência de limite/indisponibilidade, ou None.

    HTTP 429 é limite por definição; 402/503 só com texto de
    quota/limite/capacidade no corpo. Nunca classifica erro genérico.
    """
    texts = []
    summary = _error_summary(response)
    if summary:
        texts.append(summary)
    if isinstance(response, dict):
        for key in ("message", "error", "detail"):
            value = response.get(key)
            if isinstance(value, str):
                texts.append(value)
            elif isinstance(value, dict):
                texts.append(json.dumps(value, ensure_ascii=False))
    if exc is not None:
        texts.append(f"{type(exc).__name__}: {exc}")
    blob = " ".join(texts).lower()
    matched = next((p for p in _LIMIT_PATTERNS if p in blob), None)
    if status == 429:
        return f"HTTP 429 ({matched or 'rate limit'})"
    if status in (402, 503) and matched:
        return f"HTTP {status} ({matched})"
    if status is None and matched:
        return f"limite detectado ({matched})"
    return None


def _base_ref(ref: str) -> str:
    """Modelo base sem variante: cooldown e rotação valem pela família.

    Caso de campo 29/12/2026: as 3 tentativas do diagnóstico do BL-093
    queimaram nas variantes do mesmo modelo de resposta vazia, porque
    variante contava como modelo diferente na rotação e no cooldown.
    """
    return ref.split("#", 1)[0]


def _active_limits(state: dict[str, Any],
                   now: Optional[datetime] = None) -> dict[str, dict]:
    """Modelos em cooldown vigente; expirado libera o modelo."""
    now = now or datetime.now(timezone.utc)
    active = {}
    for ref, info in (state.get("model_limits") or {}).items():
        until = _parse_time((info or {}).get("cooldown_until"))
        if until is not None and until > now:
            active[ref] = info
    return active


def _mark_limited(state: dict[str, Any], ref: str, *, evidence: str,
                  mission_id: str,
                  cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
                  now: Optional[datetime] = None) -> dict[str, Any]:
    now = now or datetime.now(timezone.utc)
    info = {
        "limited_at": now.isoformat(),
        "cooldown_until": (now + timedelta(seconds=cooldown_seconds)
                           ).isoformat(),
        "cooldown_seconds": cooldown_seconds,
        "evidence": evidence,
        "source_mission_id": mission_id,
    }
    state.setdefault("model_limits", {})[ref] = info
    return info


def _empty_response_evidence(evidence: dict[str, Any]) -> Optional[str]:
    """Evidência de resposta vazia do modelo, ou None.

    Assinatura do caso real de 26/12/2026 (iceman-contributor-free):
    prompt aceito, sessão ``busy`` e ``idle`` quase simultâneos, zero
    tokens em todas as categorias e nenhum resultado. Só declara vazio
    com ``idle`` observado depois do ``busy`` — sessão ainda trabalhando
    (sem idle) nunca é vazia, e qualquer token observado também não.
    """
    time_info = evidence.get("time") or {}
    busy = time_info.get("busy")
    idle = time_info.get("idle")
    if not isinstance(busy, (int, float)) \
            or not isinstance(idle, (int, float)) or idle < busy:
        return None
    if _tokens_total(evidence) > 0:
        return None
    return (f"resposta vazia do modelo: sessão idle {int(idle - busy)} ms "
            "após busy, zero tokens e nenhum resultado observado")


# ------------------------------------------------- AUTO-8: sem progresso

def _validate_progress_settings(stall_seconds: Any,
                                repeat_threshold: Any) -> tuple[float, int]:
    if isinstance(stall_seconds, bool) or \
            not isinstance(stall_seconds, (int, float)) or \
            stall_seconds <= 0:
        raise DispatchError(
            "no_progress_stall_seconds deve ser número > 0; "
            "nada despachado")
    if isinstance(repeat_threshold, bool) or \
            not isinstance(repeat_threshold, int) or \
            repeat_threshold < MIN_REPEAT_THRESHOLD:
        raise DispatchError(
            f"repeat_threshold deve ser inteiro >= "
            f"{MIN_REPEAT_THRESHOLD}; nada despachado")
    return float(stall_seconds), int(repeat_threshold)


def _resolve_progress_settings(
        state_path: str, *,
        stall_seconds: Optional[float] = None,
        repeat_threshold: Optional[int] = None,
        config_file: Optional[str] = None) -> tuple[float, int]:
    """Resolve limites do AUTO-8: explícito > auto.json > default."""
    if stall_seconds is None or repeat_threshold is None:
        try:
            import coord_dispatcher_auto as auto_mod
            config_path = auto_mod.config_path(state_path, config_file)
            if os.path.exists(config_path):
                config = auto_mod.load_config(state_path, config_file)
                if stall_seconds is None:
                    stall_seconds = config.get(
                        "no_progress_stall_seconds",
                        DEFAULT_NO_PROGRESS_STALL_SECONDS)
                if repeat_threshold is None:
                    repeat_threshold = config.get(
                        "repeat_threshold", DEFAULT_REPEAT_THRESHOLD)
        except ImportError:
            pass
    if stall_seconds is None:
        stall_seconds = DEFAULT_NO_PROGRESS_STALL_SECONDS
    if repeat_threshold is None:
        repeat_threshold = DEFAULT_REPEAT_THRESHOLD
    return _validate_progress_settings(stall_seconds, repeat_threshold)


def _strip_code_for_repetition(text: str) -> str:
    """Remove blocos/linhas de código para não confundir código legítimo."""
    cleaned = re.sub(r"```.*?```", "\n", text, flags=re.S)
    cleaned = re.sub(r"`[^`\n]*`", " ", cleaned)
    kept = []
    for line in cleaned.splitlines():
        if line.startswith(("    ", "\t")):
            continue
        stripped = line.strip()
        if not stripped:
            continue
        if re.search(r"[{};]", stripped):
            continue
        if re.match(
                r"^(def|fun|class|import|package|return|val|var|if|"
                r"for|while|when|try|catch|private|public)\b",
                stripped):
            continue
        kept.append(stripped)
    return "\n".join(kept)


def _normalize_repetition_text(text: str) -> str:
    text = unicodedata.normalize("NFKC", str(text or "")).lower()
    text = re.sub(r"[^\w\s]", " ", text, flags=re.UNICODE)
    return re.sub(r"\s+", " ", text).strip()


def _assistant_progress_snapshot(messages: list[dict[str, Any]]) -> tuple[
        str, list[str], list[str]]:
    """Texto visível, segmentos e assinaturas de tool-call/tool-result.

    Ignora partes de reasoning e conteúdo não-assistant; o snapshot de
    ferramentas inclui status, entrada, saída e erro para contar call e
    result como progresso real.
    """
    text_parts: list[str] = []
    segments: list[str] = []
    tool_signatures: list[str] = []
    for item in reversed(messages):
        if not isinstance(item, dict) or item.get("type") != "assistant":
            continue
        message_id = item.get("id")
        content = item.get("content")
        if not isinstance(content, list):
            continue
        for index, part in enumerate(content):
            if not isinstance(part, dict):
                continue
            kind = part.get("type")
            if kind == "text":
                raw = part.get("text")
                if isinstance(raw, str) and raw.strip():
                    segments.append(raw.strip())
                    text_parts.append(raw)
                continue
            if kind not in ("tool", "tool-call", "tool_call",
                            "function_call"):
                continue
            state = part.get("state")
            if isinstance(state, dict):
                status = state.get("status") or state.get("state") \
                    or state.get("phase")
                tool_input = state.get("input", part.get("input"))
                output = state.get("output", part.get("output"))
                error = state.get("error", part.get("error"))
                ident = part.get("id") or state.get("id") or \
                    state.get("callID")
            else:
                status = state or part.get("status")
                tool_input = part.get("input")
                output = part.get("output")
                error = part.get("error")
                ident = part.get("id")
            tool_name = part.get("tool") or part.get("name")
            if isinstance(state, dict):
                tool_name = tool_name or state.get("tool") or \
                    state.get("name")
            blob = json.dumps({
                "message": message_id, "index": index, "id": ident,
                "tool": tool_name, "status": status,
                "input": tool_input, "output": output, "error": error,
            }, sort_keys=True, ensure_ascii=False, default=str)
            tool_signatures.append(
                hashlib.sha256(blob.encode("utf-8")).hexdigest())
    return "\n".join(text_parts), segments, tool_signatures


def _repetition_evidence(segments: list[str], visible_text: str,
                         repeat_threshold: int) -> Optional[str]:
    """Repetição normalizada >= repeat_threshold no texto visível.

    Ignora reasoning (já fora de ``segments``/``visible_text``) e código
    em bloco/linha. Detecta segmento repetido, linha/frase repetida,
    n-grama consecutivo repetido e padrão periódico sem espaços, sem
    olhar palavras isoladas comuns em texto longo.
    """
    threshold = max(MIN_REPEAT_THRESHOLD, int(repeat_threshold))
    stripped_text = _strip_code_for_repetition(visible_text)
    normalized_segments = []
    for segment in segments:
        norm = _normalize_repetition_text(
            _strip_code_for_repetition(segment))
        if len(norm) >= 3:
            normalized_segments.append(norm)
    if normalized_segments:
        counts: dict[str, int] = {}
        for segment in normalized_segments:
            counts[segment] = counts.get(segment, 0) + 1
            if counts[segment] >= threshold:
                sample = segment[:60]
                return (
                    f"repetição normalizada detectada: segmento "
                    f"'{sample}' repetido {counts[segment]}x "
                    f"(limite repeat_threshold={threshold})")
    normalized = _normalize_repetition_text(stripped_text)
    if not normalized:
        return None
    # Linhas/frases normalizadas repetidas (inclusive não consecutivas).
    candidates = [line for line in stripped_text.splitlines()
                  if line.strip()]
    units = [part for part in re.split(r"[.!?\n]+", stripped_text)
             if part.strip()]
    for group in (candidates, units):
        counts = {}
        for raw in group:
            norm = _normalize_repetition_text(raw)
            if len(norm) < 3:
                continue
            counts[norm] = counts.get(norm, 0) + 1
            if counts[norm] >= threshold:
                return (
                    f"repetição normalizada detectada: trecho "
                    f"'{norm[:60]}' repetido {counts[norm]}x "
                    f"(limite repeat_threshold={threshold})")
    # N-gramas consecutivos (palavras ou frases curtas repetidas).
    tokens = normalized.split()
    max_ngram = min(4, len(tokens) // threshold)
    for ngram_len in range(1, max_ngram + 1):
        run = 1
        previous = None
        for i in range(0, len(tokens) - ngram_len + 1):
            ngram = tuple(tokens[i:i + ngram_len])
            if ngram == previous:
                run += 1
            else:
                previous = ngram
                run = 1
            if run >= threshold:
                unit_text = " ".join(ngram)
                if len(unit_text.replace(" ", "")) >= 3:
                    count = 1
                    pos = i + ngram_len
                    while tuple(tokens[pos:pos + ngram_len]) == ngram:
                        count += 1
                        pos += ngram_len
                    return (
                        f"repetição normalizada detectada: "
                        f"'{unit_text[:60]}' repetido {max(count, run)}x "
                        f"consecutivas (limite repeat_threshold={threshold})")
    # Padrão periódico sem espaços (ex.: "tytytytyty..."): olha o texto
    # compacto inteiro e a cauda, limitando o custo em texto longo.
    compact = re.sub(r"\s+", "", normalized)
    if len(compact) >= 6:
        if len(compact) <= 1024:
            windows = [compact]
        else:
            windows = [compact[:512], compact[-512:]]
        for window in windows:
            max_unit = min(64, len(window) // threshold)
            for unit_len in range(2, max_unit + 1):
                for start in range(0, len(window) -
                                   unit_len * threshold + 1):
                    unit = window[start:start + unit_len]
                    if window[start:start + unit_len * threshold] != \
                            unit * threshold:
                        continue
                    count = threshold
                    pos = start + unit_len * threshold
                    while window[pos:pos + unit_len] == unit:
                        count += 1
                        pos += unit_len
                    if unit_len >= 3 or count >= threshold + 2:
                        return (
                            f"repetição normalizada detectada: padrão "
                            f"'{unit[:40]}' repetido {count}x "
                            f"(limite repeat_threshold={threshold})")
    return None


def _no_progress_evidence(
        client: Any, session_id: str, mission_id: str, worktree: str,
        tracker: dict[str, Any], *, now: float,
        stall_seconds: float,
        repeat_threshold: int) -> Optional[str]:
    """Evidência de repetição normalizada ou stall sem progresso real.

    Progresso real = texto visível novo, tool-call/tool-result novo ou
    mudança de ``git status`` da worktree. Reasoning é ignorado. Atualiza
    ``tracker`` entre polls; retorna None enquanto há progresso saudável.
    """
    messages_ok = True
    try:
        messages = _session_messages(client, session_id)
    except Exception:
        messages = []
        messages_ok = False
    visible_text, segments, tool_signatures = \
        _assistant_progress_snapshot(messages)
    try:
        worktree_status = _worktree_status(worktree)
    except Exception:
        worktree_status = None
    if not isinstance(tracker, dict):
        raise DispatchError("tracker de no-progress inválido")
    if "last_progress_at" not in tracker:
        tracker["last_progress_at"] = now
        tracker["text_signature"] = (
            0, hashlib.sha256(b"").hexdigest())
        tracker["tool_signatures"] = set()
        tracker["worktree_status"] = tracker.get("initial_worktree_status")
    progress_source = None
    if messages_ok:
        text_signature = (
            len(visible_text),
            hashlib.sha256(visible_text.encode("utf-8")).hexdigest())
        if text_signature != tracker.get("text_signature"):
            tracker["text_signature"] = text_signature
            progress_source = "texto"
        known_tools = tracker.get("tool_signatures")
        if not isinstance(known_tools, set):
            known_tools = set(known_tools or [])
            tracker["tool_signatures"] = known_tools
        if any(sig not in known_tools for sig in tool_signatures):
            known_tools.update(tool_signatures)
            progress_source = progress_source or "tool"
    if worktree_status is not None:
        previous_status = tracker.get("worktree_status")
        if previous_status is not None and \
                worktree_status != previous_status:
            progress_source = progress_source or "worktree"
        tracker["worktree_status"] = worktree_status
    if progress_source:
        tracker["last_progress_at"] = now
        tracker["last_progress_source"] = progress_source
    if messages_ok:
        repetition = _repetition_evidence(
            segments, visible_text, repeat_threshold)
        if repetition:
            return repetition
    elapsed = now - float(tracker.get("last_progress_at", now))
    if stall_seconds > 0 and elapsed >= stall_seconds:
        return (
            f"sem progresso há {elapsed:.0f}s "
            f"(limite no_progress_stall_seconds={stall_seconds:g}s): "
            "nenhum texto novo, tool-call/tool-result ou mudança de "
            "arquivo observado")
    return None


def _interrupt_session(client: Any, session_id: str) -> dict[str, Any]:
    try:
        status, response = client.request(
            "POST", f"/api/session/{session_id}/interrupt", {})
        ok = 200 <= int(status) < 300
        return {
            "attempted": True, "ok": ok, "http_status": status,
            "error": None if ok else _error_summary(response),
        }
    except Exception as exc:
        return {
            "attempted": True, "ok": False, "http_status": None,
            "error": f"{type(exc).__name__}: {exc}",
        }


# ---------------------------------------------------------------- fila

def load_queue(queue_dir: str) -> list[dict[str, Any]]:
    """Missões *.json do diretório local, ordenadas por nome de arquivo."""
    if not os.path.isdir(queue_dir):
        raise DispatchError(f"diretório da fila inexistente: {queue_dir}")
    missions = []
    for name in sorted(os.listdir(queue_dir)):
        if not name.endswith(".json"):
            continue
        path = os.path.join(queue_dir, name)
        try:
            with open(path, encoding="utf-8") as handle:
                mission = json.load(handle)
        except (OSError, ValueError) as exc:
            raise DispatchError(f"missão inválida em {name}: {exc}") from exc
        if not isinstance(mission, dict):
            raise DispatchError(f"missão inválida em {name}: esperado objeto")
        mission["_queue_file"] = name
        missions.append(mission)
    return missions


def validate_mission(mission: dict[str, Any]) -> dict[str, Any]:
    """Valida o formato da missão; divergência bloqueia antes de POST."""
    def text(field: str) -> str:
        value = mission.get(field)
        if not isinstance(value, str) or not value.strip():
            raise DispatchError(f"campo obrigatório ausente/vazio: {field}")
        return value.strip()

    mission_id = text("mission_id")
    if not _MISSION_ID_RE.match(mission_id):
        raise DispatchError(f"mission_id inválido: {mission_id!r}")
    role = text("agent")
    if role not in ROLES:
        raise DispatchError(
            f"agente/papel desconhecido: {role!r} (esperado {sorted(ROLES)})")
    worktree = os.path.abspath(text("worktree"))
    if not os.path.isdir(worktree):
        raise DispatchError(f"worktree inexistente: {worktree}")
    kernel_path = os.path.join(worktree, KERNEL_REL)
    if not os.path.isfile(kernel_path):
        raise DispatchError(f"kernel ausente na worktree: {kernel_path}")
    profile = mission.get("permission_profile", "read_only")
    if profile not in ("read_only", "declared"):
        raise DispatchError(f"permission_profile desconhecido: {profile!r}")
    permissions = None
    if profile == "declared":
        permissions = mission.get("permissions")
        if not isinstance(permissions, list) or not permissions or \
                permissions[0] != {"action": "*", "resource": "*",
                                   "effect": "deny"}:
            raise DispatchError(
                "perfil 'declared' exige permissions começando com "
                "deny *; sem isso, nada é enviado")
        for rule in permissions:
            if not isinstance(rule, dict) or \
                    set(rule) != {"action", "resource", "effect"} or \
                    rule["effect"] not in ("allow", "deny", "ask"):
                raise DispatchError(f"regra de permissão inválida: {rule!r}")
    question_policy = mission.get("question_policy", "forbid")
    if question_policy not in ("allow", "forbid"):
        raise DispatchError(
            "question_policy deve ser 'allow' ou 'forbid'")
    question_auto_answer = mission.get("question_auto_answer", "off")
    if question_auto_answer not in ("off", "bounded"):
        raise DispatchError(
            "question_auto_answer deve ser 'off' ou 'bounded'")
    if question_auto_answer == "bounded" and question_policy != "allow":
        raise DispatchError(
            "question_auto_answer=bounded exige question_policy='allow'")
    interaction_mode = mission.get("interaction_mode", "standard")
    if interaction_mode not in ("standard", "guided"):
        raise DispatchError(
            "interaction_mode deve ser 'standard' ou 'guided'")
    if interaction_mode == "guided":
        if question_policy != "allow":
            raise DispatchError(
                "interação guiada exige question_policy='allow'")
        if question_auto_answer != "off":
            raise DispatchError(
                "interação guiada não aceita question_auto_answer='bounded'")
    model_ref = mission.get("model_ref")
    if model_ref is not None and not isinstance(model_ref, str):
        raise DispatchError("model_ref deve ser texto ou ausente")
    paths = mission.get("paths")
    if paths is not None and (not isinstance(paths, list) or not paths
                              or not all(isinstance(p, str) and p.strip()
                                         for p in paths)):
        raise DispatchError(
            "paths deve ser lista não vazia de caminhos ou ausente")
    execution_profile = mission.get("execution_profile", "code")
    if execution_profile not in ("docs", "code", "review"):
        raise DispatchError(
            "execution_profile deve ser 'docs', 'code' ou 'review'")
    if execution_profile == "docs":
        docs_paths = []
        if isinstance(paths, list):
            for raw_path in paths:
                normalized = str(raw_path).replace("\\", "/")
                while normalized.startswith("./"):
                    normalized = normalized[2:]
                docs_paths.append(
                    normalized.startswith("docs/")
                    and normalized.endswith(".md")
                    and ".." not in normalized.split("/"))
        if not docs_paths or not all(docs_paths):
            raise DispatchError(
                "execution_profile=docs exige paths somente docs/*.md")
    coordinator = mission.get("coordinator")
    if coordinator is not None:
        if not isinstance(coordinator, dict) or not coordinator or \
                not all(isinstance(k, str) and k.strip() and
                        isinstance(v, (str, int, float, bool))
                        and not isinstance(v, float)
                        for k, v in coordinator.items()):
            raise DispatchError(
                "coordinator deve ser objeto simples de textos/"
                "inteiros/booleanos (metadados da Fase 3)")
        coordinator = dict(coordinator)
    return {
        "mission_id": mission_id,
        "agent": role,
        "worktree": worktree,
        "scope": text("scope"),
        "instructions": text("instructions"),
        "task_type": text("task_type"),
        "authorization_reference": text("authorization_reference"),
        "model_ref": model_ref,
        "paid_criterion": mission.get("paid_criterion"),
        "paid_justification": mission.get("paid_justification"),
        "question_policy": question_policy,
        "question_auto_answer": question_auto_answer,
        "interaction_mode": interaction_mode,
        "execution_profile": execution_profile,
        "permission_profile": profile,
        "permissions": permissions,
        "paths": paths,
        "coordinator": coordinator,
        **classify_risk(paths),
        "queue_file": mission.get("_queue_file"),
    }


def permission_policy(mission: dict[str, Any]) -> list[dict[str, str]]:
    forbid_question = mission.get("question_policy", "forbid") == "forbid"
    if mission["permission_profile"] == "declared":
        policy = list(mission["permissions"])
        if forbid_question:
            policy = [rule for rule in policy
                      if not (rule.get("action") == "question"
                              and rule.get("effect") == "allow")]
            policy.append({"action": "question", "resource": "*",
                           "effect": "deny"})
        return policy
    worktree = mission["worktree"]
    # O recurso de `read` para arquivo interno é o caminho RELATIVO à
    # location da sessão (docs/...), não o absoluto — liberar só
    # worktree e worktree/* negava a leitura real (medição P1.7,
    # MISS-P17-MEDICAO-001). `*` casa qualquer caminho relativo
    # interno; as negações seguintes (última regra que casa vence)
    # fecham caminho absoluto externo, fuga com `..` e `.env`.
    # Escrita continua negada pelo deny inicial: nenhuma regra libera
    # edit/shell/subagent.
    policy = [
        {"action": "*", "resource": "*", "effect": "deny"},
        *([] if forbid_question else [
            {"action": "question", "resource": "*", "effect": "allow"}]),
        {"action": "read", "resource": "*", "effect": "allow"},
        {"action": "glob", "resource": "*", "effect": "allow"},
        {"action": "grep", "resource": "*", "effect": "allow"},
    ]
    # Caminhos declarados explicitamente, nas duas formas, como
    # reforço auditável do escopo da missão.
    for declared in mission.get("paths") or []:
        rel = declared.strip().lstrip("./")
        if rel:
            policy.append({"action": "read", "resource": rel,
                           "effect": "allow"})
            policy.append({"action": "read",
                           "resource": os.path.join(worktree, rel),
                           "effect": "allow"})
    policy += [
        {"action": "read", "resource": "/*", "effect": "deny"},
        {"action": "read", "resource": "..", "effect": "deny"},
        {"action": "read", "resource": "../*", "effect": "deny"},
        {"action": "read", "resource": "*/../*", "effect": "deny"},
        {"action": "glob", "resource": "/*", "effect": "deny"},
        {"action": "glob", "resource": "../*", "effect": "deny"},
        {"action": "read", "resource": "*.env", "effect": "deny"},
        {"action": "read", "resource": "*.env.*", "effect": "deny"},
        {"action": "read", "resource": "*.env.example",
         "effect": "allow"},
        {"action": "external_directory", "resource": "*",
         "effect": "deny"},
    ]
    if forbid_question:
        policy.append({"action": "question", "resource": "*",
                       "effect": "deny"})
    return policy


# ------------------------------------------------------------- modelos

def _catalog_rows(catalog: Any) -> list[dict[str, Any]]:
    rows = catalog.get("data") if isinstance(catalog, dict) else catalog
    if not isinstance(rows, list):
        raise DispatchError("catálogo inválido: esperado envelope 'data'")
    return [r for r in rows if isinstance(r, dict)]


def _parse_ref(ref: str) -> tuple[str, str, str]:
    base, _, variant = ref.partition("#")
    provider, _, model = base.partition("/")
    if not provider or not model:
        raise DispatchError(f"model_ref inválido: {ref!r}")
    return provider, model, variant or "none"


def _paid_candidates(catalog: Any) -> list[dict[str, Any]]:
    """Pagos da franquia Go elegíveis (ferramentas + disponibilidade)."""
    candidates = []
    for row in _catalog_rows(catalog):
        if str(row.get("providerID")) != "opencode-go":
            continue
        model = str(row.get("modelID") or row.get("id") or "")
        if not model:
            continue
        free, _ = pool_mod._zero_cost(row)
        if free or pool_mod._availability(row) is not None or \
                pool_mod._tools(row) is not True:
            continue
        for variant in pool_mod._variants(row):
            ref = f"opencode-go/{model}" + (
                "" if variant == "none" else f"#{variant}")
            candidates.append({
                "ref": ref, "provider_id": "opencode-go",
                "model_id": model, "variant": variant,
                "context_window_tokens": pool_mod._context(row),
                "tools": True, "cost_category": "included",
            })
    # DeepSeek Flash primeiro (exemplo da D-014), depois contexto/lexical.
    candidates.sort(key=lambda e: (
        0 if e["model_id"] == "deepseek-v4.1-flash" else 1,
        -(e["context_window_tokens"] or 0), e["ref"]))
    return candidates


def _usage_counts(state: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for evaluation in state.get("evaluations", []):
        ref = evaluation.get("model_ref")
        if ref:
            base = _base_ref(ref)
            counts[base] = counts.get(base, 0) + 1
    for record in state.get("missions", {}).values():
        if record.get("state") in ACTIVE_STATES:
            ref = (record.get("model") or {}).get("ref")
            if ref:
                base = _base_ref(ref)
                counts[base] = counts.get(base, 0) + 1
    return counts


# AUTO-9: rotação do pool gratuito ponderada por sucesso/falha
# recentes por modelo base e tipo de tarefa. Mantém exploração
# determinística ocasional de modelo novo sem voltar ao bug BL-093
# (modelo novo/zero-token vencia só por ter uso zero).
RECENT_MODEL_EVALUATIONS = 10
EXPLORATION_EVERY = 5
_ZERO_TOKEN_FAILURE_PENALTY = 3.0
_HISTORICAL_EMPTY_LIMIT_PENALTY = 4.0


def _evaluation_tokens_total(evaluation: dict[str, Any]) -> float:
    tokens = evaluation.get("tokens")
    if isinstance(tokens, (int, float)) and not isinstance(tokens, bool):
        return float(tokens)
    if not isinstance(tokens, dict):
        return 0.0
    total = 0.0
    for key, value in tokens.items():
        if key == "cache":
            continue
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            total += float(value)
        elif isinstance(value, dict):
            total += sum(float(item) for item in value.values()
                         if isinstance(item, (int, float))
                         and not isinstance(item, bool))
    return total


def _historical_empty_limits(state: dict[str, Any], base: str) -> int:
    """Limites históricos com resposta vazia/zero tokens por modelo base."""
    count = 0
    for ref, info in (state.get("model_limits") or {}).items():
        if not isinstance(ref, str) or _base_ref(ref) != base:
            continue
        evidence = str((info or {}).get("evidence") or "").lower() \
            if isinstance(info, dict) else ""
        if any(token in evidence for token in (
                "vazia", "vazio", "empty", "zero token", "0 token",
                "sem token")):
            count += 1
    return count


def _model_reliability(state: dict[str, Any],
                       task_type: Any) -> dict[str, dict[str, Any]]:
    evaluations = [
        e for e in (state.get("evaluations") or [])
        if isinstance(e, dict) and e.get("task_type") == task_type
        and isinstance(e.get("model_ref"), str)]
    bases = {_base_ref(e["model_ref"]) for e in evaluations}
    for ref in (state.get("model_limits") or {}):
        if isinstance(ref, str):
            bases.add(_base_ref(ref))
    result: dict[str, dict[str, Any]] = {}
    for base in bases:
        rows = [e for e in evaluations
                if _base_ref(e["model_ref"]) == base][
                    -RECENT_MODEL_EVALUATIONS:]
        weighted = 0.0
        weight_sum = 0.0
        successes = failures = zero_failures = 0
        for age, evaluation in enumerate(reversed(rows)):
            weight = 0.5 ** age
            outcome = str(evaluation.get("outcome") or "").lower()
            if outcome == "success":
                delta = 1.0
                successes += 1
            elif outcome in ("failure", "blocked", "unknown"):
                delta = -1.0
                failures += 1
                if _evaluation_tokens_total(evaluation) <= 0:
                    delta -= _ZERO_TOKEN_FAILURE_PENALTY
                    zero_failures += 1
            else:
                continue
            weighted += weight * delta
            weight_sum += weight
        historical_zero = _historical_empty_limits(state, base)
        if historical_zero:
            count = min(historical_zero, 3)
            weighted -= _HISTORICAL_EMPTY_LIMIT_PENALTY * count
            weight_sum += count
            zero_failures += count
        score = weighted / (weight_sum + 1.0)
        result[base] = {
            "score": round(score, 6),
            "successes": successes,
            "failures": failures,
            "zero_token_failures": zero_failures,
        }
    return result


def _exploration_due(state: dict[str, Any], mission: dict[str, Any]) -> bool:
    task_type = mission.get("task_type")
    total = sum(
        1 for evaluation in (state.get("evaluations") or [])
        if isinstance(evaluation, dict)
        and evaluation.get("task_type") == task_type
        and evaluation.get("cost_category") in (None, "free"))
    return total > 0 and total % EXPLORATION_EVERY == 0


def _pick_weighted_free(available: list[dict[str, Any]],
                        state: dict[str, Any],
                        mission: dict[str, Any]) -> Optional[dict[str, Any]]:
    if not available:
        return None
    reliability = _model_reliability(state, mission.get("task_type"))
    usage = _usage_counts(state)
    explore = _exploration_due(state, mission)
    ranked = []
    for index, entry in enumerate(available):
        base = _base_ref(entry["ref"])
        info = reliability.get(base, {
            "score": 0.0, "successes": 0, "failures": 0,
            "zero_token_failures": 0})
        used = usage.get(base, 0)
        if explore:
            # Exploração determinística: modelo novo/limpo (sem falha
            # zero-token) e menos usado primeiro; falha zero-token vai
            # para o fim mesmo na exploração.
            key = (1 if info["zero_token_failures"] > 0 else 0,
                   used, index)
        else:
            key = (-float(info["score"]), used, index)
        ranked.append((key, entry, info))
    ranked.sort(key=lambda item: item[0])
    _key, entry, info = ranked[0]
    return {
        **entry,
        "rotation": "exploration" if explore else "weighted",
        "rotation_score": info.get("score", 0.0),
        "zero_token_failures": info.get("zero_token_failures", 0),
    }


def select_model(mission: dict[str, Any], catalog: Any,
                 state: Optional[dict[str, Any]] = None,
                 now: Optional[datetime] = None,
                 exclude: Optional[set[str]] = None,
                 ignore_evaluation: bool = False,
                 allow_paid: bool = True) -> dict[str, Any]:
    """Gratuito do pool primeiro; pago da franquia só com critério D-014.

    P1.4 + AUTO-9: modelo em cooldown é pulado; no melhor tier de
    contexto a rotação pondera sucesso/falha recentes por modelo base
    e ``task_type`` (falha com zero tokens perde prioridade forte além
    do cooldown), com exploração determinística ocasional de modelo
    novo. Pool esgotado (vazio ou todo em cooldown) cai em pago da
    franquia com critério ``pool_esgotado`` registrado, ou pausa
    avisando quando nenhum pago elegível existe. ``model_ref`` explícito
    e ``default_model_ref`` preservam a precedência; D-014 continua
    exigindo critério e justificativa para pago.
    """
    state = state or {"missions": {}, "evaluations": [], "model_limits": {}}
    live = pool_mod.build_pool(catalog, observed_at=_now())
    pool = live["pool"]
    limited = _active_limits(state, now)
    exclude = exclude or set()
    limited_bases = {_base_ref(ref) for ref in limited}
    exclude_bases = {_base_ref(ref) for ref in exclude}
    available = [e for e in pool
                 if _base_ref(e["ref"]) not in limited_bases
                 and _base_ref(e["ref"]) not in exclude_bases]
    skipped = sorted(ref for ref in set(limited) | exclude
                     if any(_base_ref(e["ref"]) == _base_ref(ref)
                            for e in pool))
    wanted = mission.get("model_ref")

    def paid_fallback(criterion: str, justification: str) -> dict[str, Any]:
        if not allow_paid:
            # Fase 2 (D-016): teto de custo pago do dia é 0 (default) ou
            # já atingido — pool esgotado pausa, nunca cai em pago.
            raise DispatchError(
                f"escalação ao pago pelo critério {criterion} bloqueada: "
                "orçamento de custo pago do dia é zero ou já atingido "
                "(Fase 2/D-016); pausado, nada enviado — aguardar "
                "cooldown ou o mantenedor elevar o teto")
        for entry in _paid_candidates(catalog):
            if entry["ref"] in limited or entry["ref"] in exclude:
                continue
            return {**entry, "selection": f"paid_included:{criterion}",
                    "paid_criterion": criterion,
                    "paid_justification": justification,
                    "skipped_limited": skipped}
        raise DispatchError(
            "pool gratuito esgotado e nenhum pago da franquia Go "
            "elegível no catálogo vivo; pausado, nada enviado — "
            "aguardar cooldown ou registrar model_ref")

    if wanted is None:
        # 30/12/2026: falhas históricas do gratuito não escalam mais
        # direto ao pago; o pool gratuito disponível continua preferido.
        if not available:
            return paid_fallback(
                "pool_esgotado",
                "pool gratuito vazio ou todo em cooldown no catálogo "
                f"vivo (limitados: {skipped or 'nenhum'}); pago da "
                "franquia pelo critério da D-014")
        tier = [e for e in available
                if (e.get("context_window_tokens") or 0) >= 1_000_000] \
            or available
        entry = _pick_weighted_free(tier, state, mission)
        return {**entry, "selection": "pool_free_first",
                "skipped_limited": skipped}
    for entry in available:
        if entry["ref"] == wanted:
            return {**entry, "selection": "pool_free_requested",
                    "skipped_limited": skipped}
    if any(e["ref"] == wanted for e in pool):
        # Pedido exato em cooldown/excluído: substitui por outro gratuito
        # ou cai no pago da franquia se o pool inteiro estiver limitado.
        if available:
            entry = _pick_weighted_free(available, state, mission)
            return {**entry, "selection": "pool_free_substitute_limited",
                    "requested_model_ref": wanted,
                    "skipped_limited": skipped}
        return paid_fallback(
            "pool_esgotado",
            f"modelo pedido {wanted} em cooldown e pool esgotado; "
            "pago da franquia pelo critério da D-014")
    provider, model, variant = _parse_ref(wanted)
    if provider == "opencode-go" and not allow_paid:
        raise DispatchError(
            f"modelo pago {wanted!r} bloqueado: orçamento de custo "
            "pago do dia é zero ou já atingido (Fase 2/D-016); "
            "nada enviado")
    if provider != "opencode-go":
        raise DispatchError(
            f"modelo {wanted!r} fora do pool gratuito e fora da franquia "
            "Go; bloqueado sem enviar")
    if wanted in limited or wanted in exclude:
        raise DispatchError(
            f"modelo {wanted!r} em cooldown/excluído; pausado, "
            "nada enviado")
    criterion = mission.get("paid_criterion")
    justification = mission.get("paid_justification")
    if criterion not in PAID_CRITERIA or not (
            isinstance(justification, str) and justification.strip()):
        raise DispatchError(
            "pago da franquia exige paid_criterion "
            f"{sorted(PAID_CRITERIA)} + paid_justification (D-014)")
    for row in _catalog_rows(catalog):
        if str(row.get("providerID")) != provider or \
                str(row.get("modelID") or row.get("id")) != model:
            continue
        free, _ = pool_mod._zero_cost(row)
        if free:
            raise DispatchError(
                f"{wanted!r} consta gratuito mas fora do pool "
                "(critério mínimo); bloqueado sem enviar")
        if pool_mod._availability(row) is not None or \
                pool_mod._tools(row) is not True:
            raise DispatchError(
                f"{wanted!r} indisponível ou sem ferramentas no catálogo")
        return {"ref": wanted, "provider_id": provider, "model_id": model,
                "variant": variant,
                "context_window_tokens": pool_mod._context(row),
                "cost_category": "included",
                "selection": f"paid_included:{criterion}",
                "paid_criterion": criterion,
                "paid_justification": justification.strip(),
                "skipped_limited": skipped}
    raise DispatchError(f"modelo {wanted!r} ausente do catálogo vivo")


# -------------------------------------------------------------- estado

def load_state(state_path: str) -> dict[str, Any]:
    if not os.path.exists(state_path):
        return {"missions": {}, "evaluations": [], "model_limits": {}}
    with open(state_path, encoding="utf-8") as handle:
        state = json.load(handle)
    if not isinstance(state, dict) or \
            not isinstance(state.get("missions"), dict) or \
            not isinstance(state.get("evaluations"), list):
        raise DispatchError(f"estado inválido: {state_path}")
    if not isinstance(state.get("model_limits"), dict):
        state["model_limits"] = {}
    return state


def _write_state_raw(state_path: str, state: dict[str, Any]) -> None:
    directory = os.path.dirname(os.path.abspath(state_path))
    os.makedirs(directory, mode=0o700, exist_ok=True)
    tmp = state_path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(state, handle, ensure_ascii=False, indent=2, sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, state_path)


@contextlib.contextmanager
def _state_lock(state_path: str):
    directory = os.path.dirname(os.path.abspath(state_path))
    os.makedirs(directory, mode=0o700, exist_ok=True)
    lock_path = state_path + ".lock"
    fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _write_state(state_path: str, state: dict[str, Any]) -> None:
    with _state_lock(state_path):
        _write_state_raw(state_path, state)


def _record_closed(record: Any) -> bool:
    return isinstance(record, dict) and isinstance(
        record.get("closure"), dict)


def _fresh_terminal_wins(fresh_record: Any, local_record: Any) -> bool:
    """Fechamento externo (close_unknown/discard) não pode ser sobrescrito
    por um snapshot atrasado da thread de polling."""
    if not isinstance(fresh_record, dict):
        return False
    local = local_record if isinstance(local_record, dict) else {}
    if _record_closed(fresh_record) and not _record_closed(local):
        return True
    if fresh_record.get("state") in (
            "CLOSED_UNKNOWN", "COMPLETED", "DISCARDED") and \
            local.get("state") != fresh_record.get("state"):
        return True
    return False


def _save_dispatch_state(state_path: str, state: dict[str, Any],
                         mission_id: str) -> None:
    """Grava apenas o que este despacho mudou, mesclando com o estado
    atual sob lock de arquivo (pool de assentos concorrente)."""
    with _state_lock(state_path):
        fresh = load_state(state_path)
        record = state.get("missions", {}).get(mission_id)
        fresh_record = fresh.get("missions", {}).get(mission_id)
        if record is not None and not _fresh_terminal_wins(fresh_record,
                                                           record):
            fresh["missions"][mission_id] = record
        keys = {(e.get("mission_id"), e.get("attempt", 1))
                for e in fresh.get("evaluations", [])}
        for evaluation in state.get("evaluations", []):
            key = (evaluation.get("mission_id"),
                   evaluation.get("attempt", 1))
            if key not in keys:
                fresh["evaluations"].append(evaluation)
                keys.add(key)
        for ref, info in (state.get("model_limits") or {}).items():
            current = fresh["model_limits"].get(ref)
            if current is None or \
                    str((info or {}).get("cooldown_until") or "") >= \
                    str((current or {}).get("cooldown_until") or ""):
                fresh["model_limits"][ref] = info
        _write_state_raw(state_path, fresh)


def results_dir_for_state(state_path: str,
                          results_dir: Optional[str] = None) -> str:
    """Diretório de resultados: um arquivo por missão concluída.

    Default de campo: ``~/.local/state/better-talker/results`` (irmão
    de ``dispatcher/`` e ``queue/``). Estado customizado fora desse
    layout ganha ``results/`` ao lado do arquivo de estado, para
    testes e instalações alternativas não vazarem para o default.
    """
    if results_dir:
        return os.path.abspath(os.path.expanduser(results_dir))
    state_dir = os.path.dirname(os.path.abspath(state_path))
    if os.path.basename(state_dir) == "dispatcher":
        return os.path.join(os.path.dirname(state_dir), "results")
    return os.path.join(state_dir, "results")


def result_file_path(state_path: str, mission_id: str,
                     results_dir: Optional[str] = None) -> str:
    if not _MISSION_ID_RE.match(mission_id or ""):
        raise DispatchError(f"mission_id inválido: {mission_id!r}")
    return os.path.join(results_dir_for_state(state_path, results_dir),
                        f"{mission_id}.md")


def write_result_file(state_path: str, record: dict[str, Any],
                      result: Optional[dict[str, Any]],
                      results_dir: Optional[str] = None
                      ) -> Optional[str]:
    """Grava o texto do resultado em arquivo próprio (Fase 3, peça 1).

    Escrita atômica 0600 em diretório 0700, com cabeçalho de
    proveniência e o texto integral da resposta ``RESULTADO ...``.
    É a fonte que o coordenador lê para gerar a próxima missão —
    sem copia e cola e sem buscar sessão na API. Sem resultado
    observado, nada é gravado (UNKNOWN não ganha arquivo de sucesso).
    """
    text = (result or {}).get("text")
    if not isinstance(text, str) or not text.strip():
        return None
    path = result_file_path(state_path, record["mission_id"], results_dir)
    directory = os.path.dirname(path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    try:
        os.chmod(directory, 0o700)
    except OSError:
        pass
    header = [
        f"# Resultado — {record['mission_id']}",
        "",
        f"- agente: {record.get('agent')}",
        f"- task_type: {record.get('task_type')}",
        f"- modelo: {(record.get('model') or {}).get('ref')}",
        f"- sessão: {record.get('session_id')}",
        f"- tentativa: {record.get('attempt', 1)}",
        f"- gravado_em: {_now()}",
        "",
        "---",
        "",
    ]
    content = "\n".join(header) + text.strip() + "\n"
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    record["result_file"] = path
    record["result_sha256"] = hashlib.sha256(
        text.strip().encode("utf-8")).hexdigest()
    record.pop("result_file_error", None)
    return path


def _record_result_file(state_path: str, record: dict[str, Any],
                        result: Optional[dict[str, Any]],
                        results_dir: Optional[str] = None) -> None:
    """Grava o arquivo sem derrubar a missão se o disco falhar.

    O texto integral continua no estado; a falha fica registrada em
    ``result_file_error`` para o coordenador escalar em vez de
    adivinhar, e ``--export-results`` refaz o arquivo depois.
    """
    try:
        write_result_file(state_path, record, result, results_dir)
    except (OSError, DispatchError) as exc:
        record["result_file_error"] = f"{type(exc).__name__}: {exc}"


def export_results(state_path: str,
                   results_dir: Optional[str] = None) -> dict[str, Any]:
    """Backfill: arquivo para toda missão COMPLETED com resultado.

    Recupera missões concluídas antes da Fase 3 (texto já vive no
    estado) sem rede e sem POST. Idempotente: reescreve o mesmo
    conteúdo a partir do estado, que é a fonte.
    """
    state = load_state(state_path)
    written, skipped = [], []
    for mission_id, record in sorted(state["missions"].items()):
        result = record.get("result")
        if record.get("state") != "COMPLETED" or not result:
            skipped.append(mission_id)
            continue
        path = write_result_file(state_path, record, result, results_dir)
        if path:
            written.append({"mission_id": mission_id, "result_file": path})
        else:
            skipped.append(mission_id)
    if written:
        _write_state(state_path, state)
    return {"mode": "export_results", "posts": 0,
            "results_dir": results_dir_for_state(state_path, results_dir),
            "written": written, "skipped": skipped}


def _record_evaluation(state: dict[str, Any], record: dict[str, Any],
                       *, outcome: str, evidence: Optional[dict] = None,
                       reason: Optional[str] = None) -> None:
    """Coleta da avaliação integrada (D-014), uma por missão terminal."""
    attempt = record.get("attempt", 1)
    if any(e.get("mission_id") == record["mission_id"]
           and e.get("attempt", 1) == attempt
           for e in state["evaluations"]):
        return
    evidence = evidence or {}
    state["evaluations"].append({
        "mission_id": record["mission_id"],
        "attempt": attempt,
        "task_type": record["task_type"],
        "agent": record["agent"],
        "model_ref": (record.get("model") or {}).get("ref"),
        "cost_category": (record.get("model") or {}).get("cost_category"),
        "selection": (record.get("model") or {}).get("selection"),
        "risk": record.get("risk"),
        "qa_required": record.get("qa_required"),
        "outcome": outcome,  # success | failure | blocked | unknown
        "reason": reason,
        "cost": evidence.get("cost"),
        "tokens": evidence.get("tokens"),
        "rework_count": 0,
        "rework_notes": None,
        "dispatched_at": record.get("dispatched_at"),
        "finished_at": _now(),
    })


# ------------------------------------------------------------- sessão

def _session_evidence(client: Any, session_id: str) -> dict[str, Any]:
    session = _data(_get(client, f"/api/session/{session_id}"))
    model = session.get("model") or {}
    pending = _get(client, f"/api/session/{session_id}/permission")
    pending_data = pending.get("data") if isinstance(pending, dict) else None
    return {
        "session_id": session.get("id"),
        "agent_id": session.get("agent"),
        "model_observed": pilot.canonical_model_ref(
            model.get("providerID"), model.get("id"), model.get("variant")),
        "location": (session.get("location") or {}).get("directory"),
        "permissions_observed": session.get("permissions"),
        "permission_policy_sha256": pilot.canonical_policy_sha256(
            session.get("permissions")),
        "pending_permissions": (len(pending_data)
                                if isinstance(pending_data, list) else None),
        "cost": session.get("cost"),
        "tokens": session.get("tokens"),
        "time": session.get("time"),
    }


def _tokens_total(evidence: dict[str, Any]) -> float:
    tokens = evidence.get("tokens") or {}
    total = 0.0
    for value in tokens.values():
        if isinstance(value, (int, float)):
            total += value
        elif isinstance(value, dict):
            total += sum(v for v in value.values()
                         if isinstance(v, (int, float)))
    return total


def _final_evidence(client: Any, session_id: str, *,
                    sleep: Callable[[float], None],
                    poll_seconds: float,
                    clock: Callable[[], float],
                    deadline: float) -> dict[str, Any]:
    """Evidência final com releitura até idle/tokens assentarem.

    A mensagem de resultado pode aparecer antes de a sessão gravar
    idle e tokens/custo (medição P1.7, MISS-P17-MEDICAO-003: resultado
    presente, tokens 0/0/0). Relê de forma limitada — no máximo 10
    leituras extras, sem passar do prazo da missão — até haver idle
    e tokens observados; esgotado o limite, devolve a última leitura
    como está, sem inventar número.
    """
    evidence = _session_evidence(client, session_id)
    for _ in range(10):
        idle = (evidence.get("time") or {}).get("idle")
        if idle and _tokens_total(evidence) > 0:
            break
        if clock() >= deadline:
            break
        sleep(poll_seconds)
        evidence = _session_evidence(client, session_id)
    return evidence


def _result_marker(mission_id: str) -> str:
    return f"RESULTADO {mission_id}"


def _assistant_result(client: Any, session_id: str,
                      mission_id: str) -> Optional[dict[str, Any]]:
    payload = _get(
        client, f"/api/session/{session_id}/message?limit=20&order=desc")
    messages = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(messages, list):
        return None
    for item in messages:
        if not isinstance(item, dict) or item.get("type") != "assistant":
            continue
        text = "\n".join(
            part.get("text", "") for part in item.get("content", [])
            if isinstance(part, dict) and part.get("type") == "text")
        if _result_marker(mission_id) in text:
            return {"message_id": item.get("id"), "text": text.strip()}
    return None


def _stable_assistant_result(
        client: Any, session_id: str, mission_id: str, *,
        initial: Optional[dict[str, Any]],
        sleep: Callable[[float], None], poll_seconds: float,
        max_reads: int = 30, max_sleep: float = 2.0
) -> Optional[dict[str, Any]]:
    """Relê o resultado até texto/message_id estabilizarem com sessão idle.

    Evita gravar a primeira parcial do streaming (falha de campo
    30/12/2026: discovery de 39k chars gravado com 637 bytes).
    """
    previous = initial if isinstance(initial, dict) else None
    if previous is None:
        return initial
    stable = 0
    for _ in range(max_reads):
        try:
            current = _assistant_result(client, session_id, mission_id)
        except Exception:
            current = None
        try:
            evidence = _session_evidence(client, session_id)
        except Exception:
            evidence = {}
        idle = (evidence.get("time") or {}).get("idle")
        tokens = _tokens_total(evidence)
        if current is not None:
            same = (current.get("text") == previous.get("text")
                    and current.get("message_id") ==
                    previous.get("message_id"))
            if same:
                stable += 1
            else:
                stable = 0
            previous = current
            if stable >= 2 and idle and tokens > 0:
                return current
        if poll_seconds > 0:
            sleep(min(poll_seconds, max_sleep))
    return previous


def _limit_error_in_messages(client: Any,
                             session_id: str) -> Optional[str]:
    """Erro estruturado de limite nas mensagens; texto livre não conta."""
    payload = _get(
        client, f"/api/session/{session_id}/message?limit=20&order=desc")
    messages = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(messages, list):
        return None
    for item in messages:
        if not isinstance(item, dict):
            continue
        candidates = []
        if item.get("type") == "error" or item.get("error"):
            candidates.append(item.get("error") or item)
        for part in item.get("content", []) or []:
            if isinstance(part, dict) and part.get("type") == "error":
                candidates.append(part)
        for candidate in candidates:
            evidence = classify_limit(None, candidate)
            if evidence:
                return evidence
            if isinstance(candidate, dict):
                blob = json.dumps(candidate, ensure_ascii=False).lower()
                matched = next((p for p in _LIMIT_PATTERNS if p in blob),
                               None)
                if matched:
                    return f"erro na execução ({matched})"
    return None


_QUESTION_DENIED_RE = re.compile(
    r"permission\s+denied\s*:\s*['\"`]?question\b", re.IGNORECASE)


def _question_denied_text(value: Any) -> Optional[str]:
    if value is None:
        return None
    if isinstance(value, str):
        text = value
    else:
        try:
            text = json.dumps(value, ensure_ascii=False)
        except Exception:
            text = str(value)
    match = _QUESTION_DENIED_RE.search(text)
    if not match:
        return None
    start = max(0, match.start() - 80)
    end = min(len(text), match.end() + 80)
    return text[start:end]


def _question_denied_in_messages(client: Any,
                                 session_id: str) -> Optional[dict[str, Any]]:
    """Negação estruturada de question (Permission denied: question).

    Só considera itens/partes de erro ou resultado de ferramenta ``question``
    com ``state.status == "error"``; nunca texto livre de assistant. Reforça
    com ``GET /api/session/{id}/permission`` quando há negação explícita de
    question com status deny.
    """
    try:
        payload = _get(
            client, f"/api/session/{session_id}/message?limit=20&order=desc")
    except Exception:
        return None
    messages = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(messages, list):
        return None
    for item in messages:
        if not isinstance(item, dict):
            continue
        message_id = item.get("id")
        if item.get("type") == "error" or item.get("error"):
            candidate = item.get("error") if item.get("error") is not None \
                else item
            evidence = _question_denied_text(candidate)
            if evidence:
                return {"source": "message_error",
                        "message_id": message_id, "part_id": None,
                        "tool": None, "evidence": evidence}
        for part in item.get("content", []) or []:
            if not isinstance(part, dict):
                continue
            part_id = part.get("id")
            if part.get("type") == "error":
                evidence = _question_denied_text(part)
                if evidence:
                    return {"source": "part_error",
                            "message_id": message_id,
                            "part_id": part_id, "tool": None,
                            "evidence": evidence}
            if part.get("type") != "tool":
                continue
            state = part.get("state")
            if not isinstance(state, dict) or \
                    str(state.get("status") or "").lower() != "error":
                continue
            tool = str(part.get("name") or state.get("tool")
                       or state.get("name") or "")
            if tool and "question" not in tool.lower():
                continue
            for value in (state.get("error"), state.get("message"),
                          part.get("error")):
                evidence = _question_denied_text(value)
                if evidence:
                    return {"source": "tool_error",
                            "message_id": message_id,
                            "part_id": part_id,
                            "tool": tool or "question",
                            "evidence": evidence}
    try:
        permission = _get(
            client, f"/api/session/{session_id}/permission")
    except Exception:
        permission = None
    rows = permission.get("data") if isinstance(permission, dict) else None
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            perm = str(row.get("permission") or row.get("action") or "").lower()
            status = str(row.get("status") or "").lower()
            if perm == "question" and status == "deny":
                return {"source": "permission",
                        "message_id": None,
                        "part_id": row.get("id"),
                        "tool": "question",
                        "evidence": json.dumps(
                            row, ensure_ascii=False)[:300]}
    return None


def _session_messages(client: Any, session_id: str) -> list[dict[str, Any]]:
    payload = _get(
        client, f"/api/session/{session_id}/message?limit=50&order=desc")
    messages = payload.get("data") if isinstance(payload, dict) else None
    if not isinstance(messages, list):
        raise DispatchError("mensagens da sessão ilegíveis na reconciliação")
    return [m for m in messages if isinstance(m, dict)]


def _worktree_status(worktree: str) -> Optional[list[str]]:
    """`git status --porcelain` da worktree, ou None se não for repo."""
    try:
        proc = subprocess.run(
            ["git", "-C", worktree, "status", "--porcelain=v1", "-uall"],
            capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.SubprocessError):
        return None
    if proc.returncode != 0:
        return None
    return sorted(line for line in proc.stdout.splitlines() if line.strip())


def _write_capable(policy: list[dict[str, Any]]) -> bool:
    return any(rule.get("effect") == "allow"
               and rule.get("action") not in (
                   "question", "read", "glob", "grep")
               for rule in policy)


def _reconcile_interrupted(client: Any, mission: dict[str, Any],
                           record: dict[str, Any],
                           final: dict[str, Any]) -> dict[str, Any]:
    """Reconciliação somente leitura antes de qualquer retomada (P1.5).

    Seguro retomar só quando está confirmado o que a sessão interrompida
    fez/não fez: modelo/location conforme o esperado, sem permissão
    pendente, mensagens legíveis e nenhuma escrita ambígua (ferramenta
    de escrita em andamento ou em estado desconhecido). Qualquer
    ambiguidade = não seguro; a missão vira UNKNOWN e bloqueia.
    """
    session_id = record["session_id"]
    reasons = []
    if final.get("model_observed") != (record.get("model") or {}).get("ref"):
        reasons.append(
            f"modelo observado {final.get('model_observed')!r} diverge do "
            "despachado")
    if final.get("location") != mission["worktree"]:
        reasons.append(
            f"location observada {final.get('location')!r} diverge da "
            "worktree da missão")
    pending = final.get("pending_permissions")
    if pending not in (0, None):
        reasons.append(f"{pending} permissão(ões) pendente(s) na sessão "
                       "interrompida")
    partial_text = ""
    result = None
    tool_states = []
    try:
        messages = _session_messages(client, session_id)
    except Exception as exc:  # leitura falhou: não presumir nada
        messages = []
        reasons.append(f"mensagens ilegíveis ({type(exc).__name__})")
    for item in messages:
        if item.get("type") != "assistant":
            continue
        text = "\n".join(
            part.get("text", "") for part in item.get("content", []) or []
            if isinstance(part, dict) and part.get("type") == "text")
        if _result_marker(mission["mission_id"]) in text:
            result = {"message_id": item.get("id"), "text": text.strip()}
        elif text.strip() and not partial_text:
            partial_text = text.strip()[:2000]
        for part in item.get("content", []) or []:
            if not isinstance(part, dict):
                continue
            if part.get("type") in ("tool", "tool-call", "tool_call",
                                    "function_call"):
                state_value = part.get("state") or part.get("status")
                if isinstance(state_value, dict):
                    state_value = state_value.get("status")
                tool_states.append({
                    "tool": part.get("tool") or part.get("name"),
                    "state": state_value})
    write_capable = _write_capable(record.get("permission_policy") or [])
    for tool in tool_states:
        state_value = str(tool.get("state") or "").lower()
        if state_value in ("running", "pending", "in_progress", "unknown"):
            reasons.append(
                f"ferramenta {tool.get('tool')!r} em estado "
                f"{state_value!r}: escrita ambígua")
        elif write_capable and not state_value:
            reasons.append(
                f"ferramenta {tool.get('tool')!r} sem estado observado "
                "em perfil com escrita: escrita ambígua")
    before = record.get("worktree_status_before")
    after = _worktree_status(mission["worktree"])
    changed = (sorted(set(after) - set(before))
               if before is not None and after is not None else None)
    return {
        "safe_to_resume": not reasons,
        "reasons": reasons,
        "result": result,
        "partial_text": partial_text or None,
        "tool_states": tool_states,
        "confirmed": {
            "prompt_accepted": True,
            "result_observed": result is not None,
            "pending_permissions": pending,
            "changed_files": changed,
            "worktree_status_known": after is not None,
        },
        "reconciled_at": _now(),
    }


def build_prompt(mission: dict[str, Any], kernel_text: str) -> str:
    return (
        f"Missão {mission['mission_id']} para o agente {mission['agent']} "
        f"(tipo de tarefa: {mission['task_type']}).\n"
        f"Escopo autorizado: {mission['scope']}\n"
        "Fora desse escopo, pare e pergunte. Merge, schema, TRUST e "
        "release só com autorização explícita do mantenedor.\n\n"
        "=== AGENT_KERNEL (leitura obrigatória de retomada) ===\n"
        f"{kernel_text}\n"
        "=== FIM DO KERNEL ===\n\n"
        f"Instruções da missão:\n{mission['instructions']}\n\n"
        f"Ao concluir, responda começando com a linha "
        f"'{_result_marker(mission['mission_id'])}', seguida do resumo "
        "do que foi feito e das evidências."
    )


def build_continuation_prompt(mission: dict[str, Any], kernel_text: str,
                              checkpoint: dict[str, Any]) -> str:
    """Prompt de retomada P1.5: kernel + checkpoint, sem repetir o feito."""
    confirmed = checkpoint.get("confirmed") or {}
    changed = confirmed.get("changed_files")
    changed_text = ("\n".join(f"- {entry}" for entry in changed)
                    if changed else
                    "(nenhum arquivo novo confirmado no git status)"
                    if changed is not None else
                    "(git status indisponível: confira a worktree)")
    partial = checkpoint.get("partial_text") or "(sem texto parcial)"
    interruption = checkpoint.get("interruption_kind")
    reason = ("repetição/falta de progresso detectada no polling "
              "(AUTO-8)" if interruption == "no_progress"
              else "limite do modelo")
    return (
        f"RETOMADA da missão {mission['mission_id']} para o agente "
        f"{mission['agent']} (tipo de tarefa: {mission['task_type']}).\n"
        f"A tentativa anterior (modelo {checkpoint.get('model_ref')}, "
        f"sessão {checkpoint.get('session_id')}) foi interrompida por "
        f"{reason}: {checkpoint.get('limit_evidence')}.\n"
        f"Escopo autorizado: {mission['scope']}\n"
        "Fora desse escopo, pare e pergunte. Merge, schema, TRUST e "
        "release só com autorização explícita do mantenedor.\n\n"
        "=== AGENT_KERNEL (leitura obrigatória de retomada) ===\n"
        f"{kernel_text}\n"
        "=== FIM DO KERNEL ===\n\n"
        "=== CHECKPOINT DA TENTATIVA INTERROMPIDA ===\n"
        f"Confirmado: prompt aceito; resultado final NÃO observado; "
        f"permissões pendentes: {confirmed.get('pending_permissions')}.\n"
        f"Arquivos alterados confirmados na worktree:\n{changed_text}\n"
        f"Texto parcial da tentativa anterior:\n{partial}\n"
        "=== FIM DO CHECKPOINT ===\n\n"
        "Antes de continuar, VERIFIQUE o estado real da worktree "
        "(git status/diff e os arquivos acima). NÃO repita escrita já "
        "feita nem refaça o que o checkpoint confirma; continue do "
        "próximo passo. Se encontrar estado divergente do checkpoint, "
        "pare e pergunte em vez de improvisar.\n\n"
        f"Instruções originais da missão:\n{mission['instructions']}\n\n"
        f"Ao concluir, responda começando com a linha "
        f"'{_result_marker(mission['mission_id'])}', seguida do resumo "
        "do que foi feito (incluindo o que já vinha da tentativa "
        "anterior) e das evidências."
    )


def prompt_request_id(mission_id: str, attempt: int = 1) -> str:
    digest = hashlib.sha256(
        f"{mission_id}:prompt:{attempt}".encode()).hexdigest()
    return f"msg_{digest[:32]}"


# ------------------------------------------------------------ despacho

def eligible_missions(queue: list[dict[str, Any]],
                      state: dict[str, Any]) -> list[dict[str, Any]]:
    """Missões pendentes validadas, na ordem da fila (sem despachar)."""
    result = []
    for raw in queue:
        mission = validate_mission(raw)
        existing = state["missions"].get(mission["mission_id"])
        if existing is not None and not (
                existing.get("state") == "BLOCKED_LIMIT"
                and not isinstance(existing.get("closure"), dict)):
            continue
        result.append(mission)
    return result


def _pick_mission(queue: list[dict[str, Any]], state: dict[str, Any],
                  mission_id: Optional[str]) -> dict[str, Any]:
    if not queue:
        raise DispatchError("fila vazia; nada a despachar")
    validated = []
    for raw in queue:
        mission = validate_mission(raw)
        existing = state["missions"].get(mission["mission_id"])
        if existing is not None and not (
                existing.get("state") == "BLOCKED_LIMIT"
                and not isinstance(existing.get("closure"), dict)):
            continue  # já despachada/terminal: nunca reenviar
        # BLOCKED_LIMIT sem closure = rejeição definitiva antes da
        # aceitação do prompt; elegível para novo despacho em outro
        # modelo (P1.4). BLOCKED_LIMIT com closure (AUTO-7) só volta
        # pelo caminho explícito --resume-limited / painel.
        validated.append(mission)
    if mission_id:
        for mission in validated:
            if mission["mission_id"] == mission_id:
                return mission
        raise DispatchError(
            f"missão {mission_id!r} não está pendente na fila "
            "(ausente ou já registrada no estado)")
    if not validated:
        raise DispatchError("nenhuma missão pendente na fila")
    return validated[0]


def seat_key_for_worktree(worktree: Any) -> Optional[str]:
    try:
        base = os.path.basename(os.path.abspath(str(worktree or "")))
    except Exception:
        return None
    return base if re.fullmatch(r"worker-\d+", base) else None


def mission_is_writer(mission: dict[str, Any]) -> bool:
    """Missão pode escrever? read_only nunca; declared só com edit/write."""
    if mission.get("permission_profile", "read_only") == "read_only":
        return False
    for rule in mission.get("permissions") or []:
        if isinstance(rule, dict) and rule.get("effect") == "allow" and \
                rule.get("action") in ("edit", "write"):
            return True
    return False


def _norm_rel_path(path: Any) -> str:
    text = str(path or "").strip().replace("\\", "/")
    while text.startswith("./"):
        text = text[2:]
    return text.strip("/")


def paths_overlap(left: Sequence[str], right: Sequence[str]) -> bool:
    for a in left or []:
        na = _norm_rel_path(a)
        if not na:
            continue
        for b in right or []:
            nb = _norm_rel_path(b)
            if not nb:
                continue
            if na == nb or na.startswith(nb + "/") or \
                    nb.startswith(na + "/"):
                return True
    return False


def wip_conflict(state: dict[str, Any], mission: dict[str, Any],
                 extra_active: Sequence[dict[str, Any]] = ()) -> Optional[str]:
    active = [r for r in state.get("missions", {}).values()
              if r.get("state") in ACTIVE_STATES]
    active.extend(extra_active)
    seat = seat_key_for_worktree(mission.get("worktree"))
    if seat:
        for record in active:
            if record.get("mission_id") == mission.get("mission_id"):
                continue
            if seat_key_for_worktree(record.get("worktree")) == seat:
                return (f"WIP 1: assento {seat} já tem missão "
                        f"{record.get('mission_id')} em "
                        f"{record.get('state')}; nada enviado")
        return None
    role = mission.get("agent")
    for record in active:
        if record.get("mission_id") == mission.get("mission_id"):
            continue
        if record.get("agent") == role:
            return (f"WIP 1: agente {role} já tem missão "
                    f"{record.get('mission_id')} em "
                    f"{record.get('state')}; nada enviado")
    return None


def path_lock_conflict(state: dict[str, Any], mission: dict[str, Any],
                       extra_active: Sequence[dict[str, Any]] = ()) -> Optional[str]:
    paths = list(mission.get("paths") or [])
    if not paths:
        return None
    active = [r for r in state.get("missions", {}).values()
              if r.get("state") in ACTIVE_STATES]
    active.extend(extra_active)
    writer = mission_is_writer(mission)
    for record in active:
        if record.get("mission_id") == mission.get("mission_id"):
            continue
        rpaths = list(record.get("paths") or [])
        if not rpaths or not paths_overlap(paths, rpaths):
            continue
        if writer or mission_is_writer(record):
            common = [p for p in paths
                      if paths_overlap([p], rpaths)]
            return (f"trava por paths: {common} conflita com missão "
                    f"{record.get('mission_id')} em "
                    f"{record.get('state')}; aguardando sem consumir "
                    "tentativa")
    return None


def _check_wip(state: dict[str, Any], mission: dict[str, Any]) -> None:
    reason = wip_conflict(state, mission)
    if reason:
        raise DispatchError(reason)


def _check_path_lock(state: dict[str, Any], mission: dict[str, Any]) -> None:
    reason = path_lock_conflict(state, mission)
    if reason:
        raise DispatchError(reason)


def _prepare(client: Any, *, queue_dir: str, state_path: str,
             mission_id: Optional[str] = None,
             sleep: Callable[[float], None] = time.sleep,
             catalog_retries: int = 2,
             catalog_retry_seconds: float = 2.0,
             allow_paid: bool = True,
             claim: bool = False) -> dict[str, Any]:
    """Caminho único de seleção do dry-run e do despacho.

    Evidência de 26/12/2026: logo após restart da instância, o dry-run
    bloqueou com pool vazio e o despacho, segundos depois, achou modelo
    — catálogo ainda aquecendo. Pool vazio relê o catálogo um número
    limitado de vezes, igual nos dois modos, antes de concluir.
    """
    state = load_state(state_path)
    mission = _pick_mission(load_queue(queue_dir), state, mission_id)
    _check_wip(state, mission)
    _check_path_lock(state, mission)
    info = _get(client, pilot.INFO_PATH)
    catalog = _get(client, "/api/model")
    reads = 1
    while reads <= catalog_retries and \
            not pool_mod.build_pool(catalog, observed_at=_now())["pool"]:
        sleep(catalog_retry_seconds)
        catalog = _get(client, "/api/model")
        reads += 1
    if not claim:
        model = select_model(mission, catalog, state, allow_paid=allow_paid)
        return {"state": state, "mission": mission, "info": info,
                "catalog": catalog, "catalog_reads": reads, "model": model}
    # Claim atômico sob lock: revalida fila, WIP e trava por paths com
    # o estado mais novo antes de qualquer POST; outro processo que
    # tente a mesma missão/assento/path vê o claim DISPATCHING.
    with _state_lock(state_path):
        fresh = load_state(state_path)
        existing = fresh["missions"].get(mission["mission_id"])
        if existing is not None and not (
                existing.get("state") == "BLOCKED_LIMIT"
                and not isinstance(existing.get("closure"), dict)):
            raise DispatchError(
                f"missão {mission['mission_id']!r} já foi reivindicada/"
                f"registrada em {existing.get('state')}; nada enviado")
        conflict = (wip_conflict(fresh, mission) or
                    path_lock_conflict(fresh, mission))
        if conflict:
            raise DispatchError(conflict)
        model = select_model(mission, catalog, fresh,
                             allow_paid=allow_paid)
        claim_record = dict(existing) if isinstance(existing, dict) else {}
        claim_record.update({
            "mission_id": mission["mission_id"],
            "agent": mission["agent"],
            "worktree": mission["worktree"],
            "paths": mission.get("paths"),
            "permission_profile": mission.get("permission_profile"),
            "permissions": mission.get("permissions"),
            "task_type": mission.get("task_type"),
            "state": "DISPATCHING",
            "claim": True,
            "claim_previous_state": (existing or {}).get("state"),
            "attempt": int((existing or {}).get("attempt", 0)),
            "dispatched_at": (existing or {}).get("dispatched_at") or _now(),
        })
        fresh["missions"][mission["mission_id"]] = claim_record
        _write_state_raw(state_path, fresh)
        state = fresh
    return {"state": state, "mission": mission, "info": info,
            "catalog": catalog, "catalog_reads": reads, "model": model}


def dry_run(client: Any, *, queue_dir: str, state_path: str,
            mission_id: Optional[str] = None,
            sleep: Callable[[float], None] = time.sleep,
            allow_paid: bool = True
            ) -> dict[str, Any]:
    """Somente leitura: valida fila, WIP e modelo; nenhum POST."""
    prepared = _prepare(client, queue_dir=queue_dir,
                        state_path=state_path, mission_id=mission_id,
                        sleep=sleep, allow_paid=allow_paid, claim=False)
    mission = prepared["mission"]
    return {"mode": "dry_run", "read_only": True, "posts": 0,
            "endpoint": pilot.client_endpoint(client),
            "instance_id": pilot.instance_identity(prepared["info"]),
            "catalog_reads": prepared["catalog_reads"],
            "mission": {k: mission[k] for k in (
                "mission_id", "agent", "worktree", "task_type",
                "permission_profile", "authorization_reference",
                "risk", "qa_required", "risk_reason")},
            "model": prepared["model"]}


def _dispatch_attempt(client: Any, prepared: dict[str, Any], *,
                      state_path: str,
                      model_override: Optional[dict[str, Any]] = None,
                      continuation_checkpoint: Optional[dict[str, Any]] = None,
                      sleep: Callable[[float], None] = time.sleep,
                      poll_seconds: float = 5.0,
                      timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
                      empty_grace_seconds: float =
                      DEFAULT_EMPTY_GRACE_SECONDS,
                      cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
                      clock: Callable[[], float] = time.monotonic,
                      results_dir: Optional[str] = None,
                      no_progress_stall_seconds: float =
                      DEFAULT_NO_PROGRESS_STALL_SECONDS,
                      repeat_threshold: int = DEFAULT_REPEAT_THRESHOLD
                      ) -> dict[str, Any]:
    """Uma tentativa de despacho, com estado antes de cada POST."""
    no_progress_stall_seconds, repeat_threshold = \
        _validate_progress_settings(no_progress_stall_seconds,
                                    repeat_threshold)
    state, mission, info = (prepared["state"], prepared["mission"],
                            prepared["info"])
    model = model_override or prepared["model"]
    previous = state["missions"].get(mission["mission_id"]) or {}
    if previous.get("claim") and int(previous.get("attempt", 0)) == 0 \
            and not previous.get("previous_attempts"):
        previous = {}
    attempt = int(previous.get("attempt", 0)) + 1
    with open(os.path.join(mission["worktree"], KERNEL_REL),
              encoding="utf-8") as handle:
        kernel_text = handle.read()
    prompt = (build_continuation_prompt(mission, kernel_text,
                                        continuation_checkpoint)
              if continuation_checkpoint else
              build_prompt(mission, kernel_text))
    policy = permission_policy(mission)
    record: dict[str, Any] = {
        **{k: mission.get(k) for k in (
            "mission_id", "agent", "worktree", "scope", "instructions",
            "task_type", "authorization_reference", "model_ref",
            "paid_criterion", "paid_justification", "permission_profile",
            "permissions", "question_policy", "question_auto_answer",
            "interaction_mode", "execution_profile", "paths",
            "coordinator", "risk",
            "qa_required", "risk_reason", "queue_file")},
        "model": model,
        "endpoint": pilot.client_endpoint(client),
        "instance_id": pilot.instance_identity(info),
        "kernel_sha256": hashlib.sha256(kernel_text.encode()).hexdigest(),
        "prompt_sha256": pilot.sha256_text(prompt),
        "permission_policy": policy,
        "permission_policy_sha256": pilot.canonical_policy_sha256(policy),
        "state": "PLANNED", "session_id": None,
        "attempt": attempt,
        "checkpoints": previous.get("checkpoints", []),
        "resumed_from_checkpoint": bool(continuation_checkpoint),
        "worktree_status_before": _worktree_status(mission["worktree"]),
        "previous_attempts": previous.get("previous_attempts", []) + (
            [{k: (previous.get("claim_previous_state")
                  if k == "state" and previous.get("claim")
                  else previous.get(k))
              for k in ("attempt", "state", "block_reason", "session_id",
                        "dispatched_at")}
             | {"model_ref": (previous.get("model") or {}).get("ref")}]
            if previous else []),
        "catalog_reads": prepared["catalog_reads"],
        "dispatched_at": _now(),
    }
    # AUTO-7: metadados de retomada explícita sobrevivem à nova
    # tentativa (incremento de attempt com teto renovado e auditoria).
    for key in ("attempt_reset_reason", "authorized_by",
                "reconciled_before_resume", "attempt_reset_at",
                "attempt_reset_max_attempts", "resume_history",
                "resume_reconciliation"):
        if previous.get(key) is not None:
            record[key] = previous[key]
    if continuation_checkpoint is not None:
        record["checkpoint_reused_from"] = {
            k: continuation_checkpoint.get(k)
            for k in ("attempt", "model_ref", "session_id")}
    state["missions"][mission["mission_id"]] = record
    _save_dispatch_state(state_path, state, mission["mission_id"])

    def block(reason: str, outcome: str = "blocked",
              evidence: Optional[dict] = None,
              state_override: Optional[str] = None) -> DispatchError:
        record["state"] = state_override or (
            "BLOCKED" if outcome == "blocked" else "UNKNOWN")
        record["block_reason"] = reason
        _record_evaluation(state, record, outcome=outcome,
                           evidence=evidence, reason=reason)
        _save_dispatch_state(state_path, state, mission["mission_id"])
        return DispatchError(reason)

    def block_limit(evidence_text: str, *, phase: str,
                    evidence: Optional[dict] = None) -> DispatchError:
        """Limite detectado: marca cooldown; sem reenvio cego (P1.4)."""
        info = _mark_limited(state, model["ref"],
                             evidence=evidence_text,
                             mission_id=mission["mission_id"],
                             cooldown_seconds=cooldown_seconds)
        record["model_limit"] = {"ref": model["ref"], "phase": phase,
                                 **info}
        reason = (f"modelo {model['ref']} limitado na fase {phase}: "
                  f"{evidence_text}; cooldown até "
                  f"{info['cooldown_until']}; próxima missão seleciona "
                  "outro modelo")
        return block(reason, outcome="failure", evidence=evidence,
                     state_override="BLOCKED_LIMIT")

    payload = {
        "title": f"{mission['mission_id']} ({mission['agent']})",
        "agent": AGENT_ID,
        "model": {"id": model["model_id"], "providerID": model["provider_id"],
                  "variant": model.get("variant") or "none"},
        "location": {"directory": mission["worktree"]},
        "permissions": policy,
    }
    record["state"] = "DISPATCHING"
    _save_dispatch_state(state_path, state, mission["mission_id"])
    try:
        status, response = client.request("POST", "/api/session", payload)
    except Exception as exc:
        limit = classify_limit(None, exc=exc)
        if limit:
            raise block_limit(limit, phase="criacao") from exc
        raise block(f"criação indeterminada ({type(exc).__name__}); "
                    "UNKNOWN, não repetir", outcome="unknown") from exc
    session_id = _data(response).get("id")
    if status not in (200, 201) or not isinstance(session_id, str) \
            or not session_id:
        record["http_status"] = status
        record["http_error"] = _error_summary(response)
        limit = classify_limit(status, response)
        if limit:
            raise block_limit(limit, phase="criacao")
        raise block(f"criação sem sessão identificada (HTTP {status}); "
                    "UNKNOWN, não repetir", outcome="unknown")
    record["session_id"] = session_id
    record["state"] = "RUNNING"
    _save_dispatch_state(state_path, state, mission["mission_id"])

    evidence = _session_evidence(client, session_id)
    record["evidence_after_create"] = evidence
    _save_dispatch_state(state_path, state, mission["mission_id"])
    if evidence["model_observed"] != model["ref"] or \
            evidence["agent_id"] != AGENT_ID or \
            evidence["location"] != mission["worktree"]:
        raise block(
            "sessão criada diverge do esperado "
            f"(modelo={evidence['model_observed']!r}, "
            f"agente={evidence['agent_id']!r}, "
            f"location={evidence['location']!r}); prompt NÃO enviado",
            evidence=evidence)

    request_id = prompt_request_id(mission["mission_id"], attempt)
    body = {"id": request_id, "text": prompt,
            "metadata": {"mission_id": mission["mission_id"],
                         "agent": mission["agent"]}}
    record["prompt_request_id"] = request_id
    _save_dispatch_state(state_path, state, mission["mission_id"])
    try:
        status, response = client.request(
            "POST", f"/api/session/{session_id}/prompt", body)
    except Exception as exc:
        limit = classify_limit(None, exc=exc)
        if limit:
            raise block_limit(limit, phase="prompt",
                              evidence=evidence) from exc
        raise block(f"prompt indeterminado ({type(exc).__name__}); "
                    "UNKNOWN, não reenviar", outcome="unknown",
                    evidence=evidence) from exc
    observed_id = _data(response).get("id")
    if status not in (200, 201, 202) or observed_id != request_id:
        record["http_status"] = status
        record["http_error"] = _error_summary(response)
        limit = classify_limit(status, response)
        if limit:
            # Rejeição definitiva: prompt não aceito, missão elegível
            # para novo despacho em outro modelo (sem reenvio cego).
            raise block_limit(limit, phase="prompt", evidence=evidence)
        raise block(f"prompt sem confirmação exata (HTTP {status}, "
                    f"id={observed_id!r}, erro={record['http_error']!r}); "
                    "UNKNOWN, não reenviar", outcome="unknown",
                    evidence=evidence)

    started = clock()
    deadline = started + timeout_seconds
    result = None
    limit_evidence = None
    interruption_kind = None
    polls = 0
    last_evidence = evidence
    initial_updated = (evidence.get("time") or {}).get("updated")
    progress_observed = False
    last_progress_elapsed = None
    progress_tracker = {
        "last_progress_at": started,
        "text_signature": (0, hashlib.sha256(b"").hexdigest()),
        "tool_signatures": set(),
        "worktree_status": record.get("worktree_status_before"),
    }
    try:
        while clock() < deadline:
            polls += 1
            result = _assistant_result(client, session_id,
                                       mission["mission_id"])
            if result is not None:
                break
            limit_evidence = _limit_error_in_messages(client, session_id)
            if limit_evidence:
                interruption_kind = "limit"
                break
            if mission.get("question_policy", "forbid") == "forbid":
                denied = _question_denied_in_messages(client, session_id)
                if denied:
                    record["question_denied"] = denied
                    interruption_kind = "question_denied"
                    break
            last_evidence = _session_evidence(client, session_id)
            elapsed = clock() - started
            if _tokens_total(last_evidence) > 0 or \
                    (last_evidence.get("time") or {}).get("updated") \
                    != initial_updated:
                progress_observed = True
                last_progress_elapsed = elapsed
            empty = _empty_response_evidence(last_evidence)
            if empty and elapsed >= empty_grace_seconds:
                # Falha de campo 26/12/2026: modelo devolveu vazio e a
                # missão só fechou com Ctrl+C. Vazio é quarentena do
                # modelo (cooldown como limitado) + checkpoint e
                # reconciliação, igual ao limite no meio da tarefa.
                limit_evidence = empty
                interruption_kind = "empty_response"
                break
            no_progress = _no_progress_evidence(
                client, session_id, mission["mission_id"],
                mission["worktree"], progress_tracker, now=clock(),
                stall_seconds=no_progress_stall_seconds,
                repeat_threshold=repeat_threshold)
            if no_progress:
                interrupt_result = _interrupt_session(client, session_id)
                record["no_progress"] = {
                    "evidence": no_progress,
                    "interrupt": interrupt_result,
                    "detected_at": _now(),
                }
                limit_evidence = no_progress
                interruption_kind = "no_progress"
                break
            sleep(poll_seconds)
    except KeyboardInterrupt:
        # Ctrl+C do operador durante o polling (medição P1.7,
        # MISS-P17-MEDICAO-002): o prompt já foi aceito e a sessão
        # pode seguir rodando no servidor. Registra UNKNOWN
        # reconciliável, sem traceback e sem reenvio; a reconciliação
        # é somente leitura via --status.
        reason = (
            "interrompido pelo operador (Ctrl+C) durante o polling; "
            "prompt já aceito, estado da sessão desconhecido — "
            "UNKNOWN, não reenviar; reconcilie somente leitura com "
            f"--status {mission['mission_id']}")
        record["state"] = "UNKNOWN"
        record["block_reason"] = reason
        record["interrupted_by_operator"] = True
        _record_evaluation(state, record, outcome="unknown",
                           evidence=evidence, reason=reason)
        _save_dispatch_state(state_path, state, mission["mission_id"])
        raise DispatchError(reason) from None
    if interruption_kind == "empty_response":
        final = last_evidence  # reler não faz tokens aparecerem
    elif interruption_kind == "no_progress":
        try:
            final = _session_evidence(client, session_id)
        except Exception:
            final = last_evidence
    else:
        final = _final_evidence(client, session_id, sleep=sleep,
                                poll_seconds=poll_seconds, clock=clock,
                                deadline=deadline)
    if result is not None:
        result = _stable_assistant_result(
            client, session_id, mission["mission_id"], initial=result,
            sleep=sleep, poll_seconds=poll_seconds)
        if result is not None:
            try:
                final = _session_evidence(client, session_id)
            except Exception:
                pass
    record["polling"] = {
        "timeout_seconds": timeout_seconds,
        "empty_grace_seconds": empty_grace_seconds,
        "no_progress_stall_seconds": no_progress_stall_seconds,
        "repeat_threshold": repeat_threshold,
        "polls": polls,
        "elapsed_seconds": round(clock() - started, 3),
        "progress_observed": progress_observed,
        "last_progress_elapsed_seconds": (
            round(last_progress_elapsed, 3)
            if last_progress_elapsed is not None else None),
        "tokens_observed": _tokens_total(final),
        "session_time": final.get("time"),
        "interruption_kind": interruption_kind,
    }
    record["evidence_final"] = final
    record["result"] = result
    if mission.get("question_policy", "forbid") == "forbid":
        denied = record.get("question_denied")
        if not denied:
            denied = _question_denied_in_messages(client, session_id)
        if denied:
            record["question_denied"] = denied
            reason = (
                "question_policy=forbid: tentativa de pergunta negada pelo "
                f"harness ({denied.get('evidence') or 'Permission denied: question'}); "
                "missão bloqueada sem reenvio")
            try:
                import coord_seat_worktrees as _seats
                cycle_id = (mission.get("coordinator") or {}).get("cycle_id")
                if cycle_id:
                    _seats.release_cycle_seat(state_path, cycle_id)
            except Exception:
                pass
            raise block(reason, outcome="blocked", evidence=final,
                        state_override="BLOCKED")
    if result:
        record["state"] = "COMPLETED"
        _record_result_file(state_path, record, result, results_dir)
        _record_evaluation(state, record, outcome="success",
                           evidence=final)
    elif limit_evidence:
        # Limite durante a execução (P1.5): cooldown, checkpoint e
        # reconciliação por leitura antes de qualquer retomada. Quem
        # decide retomar/pausar/bloquear é o laço de dispatch_next.
        limit_key = (_base_ref(model["ref"])
                     if interruption_kind == "no_progress"
                     else model["ref"])
        info = _mark_limited(state, limit_key,
                             evidence=limit_evidence,
                             mission_id=mission["mission_id"],
                             cooldown_seconds=cooldown_seconds)
        record["model_limit"] = {
            "ref": limit_key, "model_ref": model["ref"],
            "phase": "execucao", **info}
        reconciliation = _reconcile_interrupted(client, mission, record,
                                                final)
        checkpoint = {
            "mission_id": mission["mission_id"],
            "attempt": attempt,
            "session_id": session_id,
            "model_ref": model["ref"],
            "phase": "execucao",
            "limit_evidence": limit_evidence,
            "interruption_kind": interruption_kind,
            "prompt_request_id": request_id,
            "evidence_final": final,
            "partial_text": reconciliation["partial_text"],
            "confirmed": reconciliation["confirmed"],
            "reconciliation": {
                "safe_to_resume": reconciliation["safe_to_resume"],
                "reasons": reconciliation["reasons"],
                "tool_states": reconciliation["tool_states"],
                "reconciled_at": reconciliation["reconciled_at"],
            },
            "created_at": _now(),
        }
        if interruption_kind == "no_progress":
            checkpoint["no_progress"] = record.get("no_progress")
        record["checkpoints"] = record.get("checkpoints", []) + [checkpoint]
        record["checkpoint"] = checkpoint
        if reconciliation["result"] is not None:
            # Resultado apareceu na reconciliação: missão concluída,
            # nada a retomar nem duplicar.
            record["result"] = reconciliation["result"]
            result = reconciliation["result"]
            record["state"] = "COMPLETED"
            _record_result_file(state_path, record, result, results_dir)
            _record_evaluation(state, record, outcome="success",
                               evidence=final)
        elif not reconciliation["safe_to_resume"]:
            record["state"] = "UNKNOWN"
            record["block_reason"] = (
                "escrita ambígua após interrupção durante a execução "
                f"({interruption_kind}); UNKNOWN, retomada bloqueada "
                "sem duplicar: " + "; ".join(reconciliation["reasons"]))
            _record_evaluation(state, record, outcome="unknown",
                               evidence=final,
                               reason=record["block_reason"])
        else:
            record["state"] = "MODEL_LIMITED"
            record["block_reason"] = (
                f"modelo {model['ref']} em quarentena/cooldown durante "
                f"a execução ({interruption_kind}): {limit_evidence}; "
                f"cooldown até {info['cooldown_until']}; checkpoint "
                "gravado e reconciliação segura")
            _record_evaluation(state, record, outcome="failure",
                               evidence=final,
                               reason=record["block_reason"])
    else:
        # Timeout de polling: UNKNOWN honesto (não falha presumida nem
        # RESULT_NOT_OBSERVED segurando o WIP sem saída). A evidência
        # distingue missão trabalhando de missão sem progresso.
        record["state"] = "UNKNOWN"
        if progress_observed:
            detail = (
                f"havia progresso observado (tokens="
                f"{record['polling']['tokens_observed']}, último "
                f"progresso aos {last_progress_elapsed:.0f}s); a sessão "
                "pode ainda estar trabalhando no servidor")
        else:
            detail = ("nenhum progresso observado (zero tokens e "
                      "updated inalterado); sessão travada ou vazia "
                      "sem idle")
        record["block_reason"] = (
            f"timeout de polling após {timeout_seconds:.0f}s sem "
            f"resultado; {detail} — UNKNOWN, não reenviar; reconcilie "
            f"somente leitura com --status {mission['mission_id']} e "
            f"encerre com --close-unknown {mission['mission_id']} "
            "se confirmado")
        _record_evaluation(state, record, outcome="unknown",
                           evidence=final, reason=record["block_reason"])
    _save_dispatch_state(state_path, state, mission["mission_id"])
    return {"mode": "dispatch", "state": record["state"],
            "mission_id": mission["mission_id"], "agent": mission["agent"],
            "model": model, "session_id": session_id,
            "attempt": attempt,
            "checkpoint": record.get("checkpoint"),
            "block_reason": record.get("block_reason"),
            "evidence_final": final, "result": result,
            "result_file": record.get("result_file"),
            "worktree": mission["worktree"],
            "state_path": state_path}


def dispatch_next(client: Any, *, queue_dir: str, state_path: str,
                  mission_id: Optional[str] = None,
                  sleep: Callable[[float], None] = time.sleep,
                  poll_seconds: float = 5.0,
                  timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
                  empty_grace_seconds: float =
                  DEFAULT_EMPTY_GRACE_SECONDS,
                  cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
                  max_attempts: int = DEFAULT_MAX_ATTEMPTS,
                  clock: Callable[[], float] = time.monotonic,
                  allow_paid: bool = True,
                  results_dir: Optional[str] = None,
                  no_progress_stall_seconds: Optional[float] = None,
                  repeat_threshold: Optional[int] = None
                  ) -> dict[str, Any]:
    """Despacha UMA missão; limite no meio retoma em outro modelo (P1.5).

    A troca automática dentro do pool — e, pool esgotado, para pago da
    franquia pelo critério da D-014 — está aprovada pelo plano/D-014 e
    registrada tentativa a tentativa na avaliação integrada. Teto de
    tentativas configurável, limitado a ``MAX_ATTEMPTS_CAP``; atingido
    o teto, pausa avisando com o checkpoint preservado.
    """
    if timeout_seconds <= 0:
        raise DispatchError(
            f"timeout_seconds deve ser positivo: {timeout_seconds}")
    if empty_grace_seconds < 0:
        raise DispatchError(
            f"empty_grace_seconds não pode ser negativo: "
            f"{empty_grace_seconds}")
    if not 1 <= max_attempts <= MAX_ATTEMPTS_CAP:
        raise DispatchError(
            f"max_attempts fora do teto seguro 1..{MAX_ATTEMPTS_CAP}: "
            f"{max_attempts}")
    no_progress_stall_seconds, repeat_threshold = \
        _resolve_progress_settings(
            state_path, stall_seconds=no_progress_stall_seconds,
            repeat_threshold=repeat_threshold)
    prepared = _prepare(client, queue_dir=queue_dir,
                        state_path=state_path, mission_id=mission_id,
                        sleep=sleep, allow_paid=allow_paid, claim=True)
    state, mission = prepared["state"], prepared["mission"]
    model = prepared["model"]
    checkpoint = None
    for attempt_index in range(1, max_attempts + 1):
        outcome = _dispatch_attempt(
            client, prepared, state_path=state_path,
            model_override=model, continuation_checkpoint=checkpoint,
            sleep=sleep, poll_seconds=poll_seconds,
            timeout_seconds=timeout_seconds,
            empty_grace_seconds=empty_grace_seconds,
            cooldown_seconds=cooldown_seconds, clock=clock,
            results_dir=results_dir,
            no_progress_stall_seconds=no_progress_stall_seconds,
            repeat_threshold=repeat_threshold)
        if outcome["state"] == "UNKNOWN" and outcome.get("checkpoint"):
            raise DispatchError(outcome["block_reason"])
        if outcome["state"] != "MODEL_LIMITED":
            outcome["attempts_used"] = attempt_index
            return outcome
        checkpoint = outcome["checkpoint"]
        record = state["missions"][mission["mission_id"]]
        if attempt_index >= max_attempts:
            record["block_reason"] = (
                f"teto de {max_attempts} tentativa(s) atingido após "
                f"interrupção durante a execução; pausado com checkpoint "
                f"preservado para decisão do mantenedor "
                f"(último modelo {model['ref']})")
            _save_dispatch_state(state_path, state, mission["mission_id"])
            outcome["block_reason"] = record["block_reason"]
            outcome["attempts_used"] = attempt_index
            outcome["paused"] = True
            return outcome
        try:
            model = select_model(mission, prepared["catalog"], state,
                                 exclude={model["ref"]},
                                 ignore_evaluation=True,
                                 allow_paid=allow_paid)
        except DispatchError as exc:
            record["block_reason"] = (
                f"retomada pausada sem enviar: {exc}; checkpoint "
                "preservado para decisão do mantenedor")
            _save_dispatch_state(state_path, state, mission["mission_id"])
            outcome["block_reason"] = record["block_reason"]
            outcome["attempts_used"] = attempt_index
            outcome["paused"] = True
            return outcome
    raise AssertionError("inalcançável")  # pragma: no cover


def list_queue(queue_dir: str, state_path: str) -> dict[str, Any]:
    """Fila + estado, sem rede."""
    state = load_state(state_path)
    pending, invalid = [], []
    for raw in load_queue(queue_dir):
        try:
            mission = validate_mission(raw)
        except DispatchError as exc:
            invalid.append({"file": raw.get("_queue_file"),
                            "reason": str(exc)})
            continue
        existing = state["missions"].get(mission["mission_id"])
        if existing is None or (
                existing.get("state") == "BLOCKED_LIMIT"
                and not isinstance(existing.get("closure"), dict)):
            pending.append({k: mission[k] for k in (
                "mission_id", "agent", "worktree", "task_type",
                "risk", "qa_required")})
    return {"mode": "list", "pending": pending, "invalid": invalid,
            "missions": {mid: r.get("state")
                         for mid, r in state["missions"].items()},
            "model_limits": _active_limits(state),
            "evaluations": len(state["evaluations"])}


def status(client: Any, *, state_path: str,
           mission_id: str) -> dict[str, Any]:
    """Reconciliação somente leitura de uma missão registrada."""
    state = load_state(state_path)
    record = state["missions"].get(mission_id)
    if record is None:
        raise DispatchError(f"missão {mission_id!r} sem registro no estado")
    session_id = record.get("session_id")
    if not session_id:
        return {"mode": "status", "read_only": True, "record": record,
                "note": "sem sessão registrada; nada a reconciliar"}
    return {"mode": "status", "read_only": True,
            "recorded_state": record.get("state"),
            "evidence": _session_evidence(client, session_id),
            "result": _assistant_result(client, session_id, mission_id)}


CLOSABLE_STATES = {"UNKNOWN", "RESULT_NOT_OBSERVED", "RUNNING",
                   "DISPATCHING"}


DISCARDABLE_STATES = {"MODEL_LIMITED", "BLOCKED_LIMIT", "BLOCKED", "FAILED"}


def discard_mission(*, state_path: str, mission_id: str,
                    reason: Optional[str] = None) -> dict[str, Any]:
    """Descarta uma missão sem reexecutá-la (decisão do mantenedor)."""
    state = load_state(state_path)
    record = state["missions"].get(mission_id)
    if record is None:
        raise DispatchError(f"missão {mission_id!r} sem registro no estado")
    previous_state = record.get("state")
    if previous_state not in DISCARDABLE_STATES:
        raise DispatchError(
            f"missão {mission_id!r} está em {previous_state}; descarte "
            "só é permitido em MODEL_LIMITED/BLOCKED_LIMIT/BLOCKED/FAILED "
            "(UNKNOWN/RUNNING exigem reconciliação e --close-unknown)")
    closure = {
        "action": "discard",
        "discarded_at": _now(),
        "previous_state": previous_state,
        "reason": reason or "descartada pelo mantenedor no painel",
        "posts": 0,
    }
    record["closure"] = closure
    record["state"] = "DISCARDED"
    record["discarded_at"] = closure["discarded_at"]
    record["block_reason"] = (
        f"descartada pelo mantenedor de {previous_state}: "
        f"{closure['reason']}; sem reenvio")
    for evaluation in state.get("evaluations", []):
        if evaluation.get("mission_id") == mission_id and \
                evaluation.get("attempt", 1) == record.get("attempt", 1):
            evaluation["discarded_at"] = closure["discarded_at"]
            evaluation["discard_reason"] = closure["reason"]
            evaluation["discarded_from_state"] = previous_state
    _write_state(state_path, state)
    cycle_id = (record.get("coordinator") or {}).get("cycle_id")
    if cycle_id:
        try:
            import coord_seat_worktrees as _seats
            _seats.release_cycle_seat(state_path, cycle_id)
        except Exception:
            pass
    return {"mode": "discard_mission", "mission_id": mission_id,
            "agent": record.get("agent"),
            "previous_state": previous_state, "state": "DISCARDED",
            "closure": closure, "posts": 0, "state_path": state_path}


def _closed_response(record: dict[str, Any], closure: Any,
                     mission_id: str, state_path: str, *,
                     result: Any = None, idempotent: bool = False
                     ) -> dict[str, Any]:
    response = {
        "mode": "close_unknown", "read_only_reconciliation": True,
        "posts": 0, "mission_id": mission_id,
        "agent": record.get("agent"),
        "previous_state": (closure or {}).get("previous_state")
        if isinstance(closure, dict) else None,
        "state": record.get("state"), "closure": closure,
        "result": result if result is not None else record.get("result"),
        "state_path": state_path,
    }
    if idempotent:
        response["idempotent"] = True
    return response


def close_unknown(client: Any, *, state_path: str, mission_id: str,
                  reason: Optional[str] = None,
                  results_dir: Optional[str] = None) -> dict[str, Any]:
    """Encerra oficialmente missão UNKNOWN reconciliada, sem reenvio.

    Falha de campo 26/12/2026: UNKNOWN (e RUNNING interrompido)
    segurava o WIP 1 do agente indefinidamente, consumindo agentes.
    O encerramento é decisão explícita do operador, precedida de
    reconciliação somente leitura (GET de sessão/mensagens): se o
    resultado aparecer, a missão fecha COMPLETED; senão fecha
    CLOSED_UNKNOWN com a evidência registrada, liberando o WIP.
    Nenhum POST é feito e a missão nunca volta a ser despachável.

    A gravação ocorre sob ``_state_lock`` com rechecagem idempotente:
    se outro processo já gravou ``closure`` (close_unknown/discard) ou
    o estado terminal mais recente, o fechamento existente é preservado.
    """
    state = load_state(state_path)
    record = state["missions"].get(mission_id)
    if record is None:
        raise DispatchError(f"missão {mission_id!r} sem registro no estado")
    if _record_closed(record) and record.get("state") in (
            "CLOSED_UNKNOWN", "COMPLETED", "DISCARDED"):
        return _closed_response(record, record.get("closure"), mission_id,
                                state_path, result=record.get("result"),
                                idempotent=True)
    previous_state = record.get("state")
    if previous_state not in CLOSABLE_STATES:
        raise DispatchError(
            f"missão {mission_id!r} está em {previous_state}; "
            "--close-unknown só encerra UNKNOWN/RESULT_NOT_OBSERVED/"
            "RUNNING/DISPATCHING reconciliados")
    session_id = record.get("session_id")
    evidence = None
    result = None
    if session_id:
        evidence = _session_evidence(client, session_id)
        result = _assistant_result(client, session_id, mission_id)
    with _state_lock(state_path):
        fresh = load_state(state_path)
        fresh_record = fresh["missions"].get(mission_id)
        if fresh_record is None:
            raise DispatchError(
                f"missão {mission_id!r} sem registro no estado")
        if _record_closed(fresh_record) and fresh_record.get("state") in (
                "CLOSED_UNKNOWN", "COMPLETED", "DISCARDED"):
            return _closed_response(
                fresh_record, fresh_record.get("closure"), mission_id,
                state_path, result=fresh_record.get("result"),
                idempotent=True)
        previous_state = fresh_record.get("state")
        if previous_state not in CLOSABLE_STATES:
            raise DispatchError(
                f"missão {mission_id!r} está em {previous_state}; "
                "--close-unknown só encerra UNKNOWN/RESULT_NOT_OBSERVED/"
                "RUNNING/DISPATCHING reconciliados")
        closure = {
            "closed_at": _now(),
            "previous_state": previous_state,
            "reason": reason or "encerrado pelo operador após reconciliação",
            "read_only_reconciliation": True,
            "evidence": evidence,
            "result_observed": result is not None,
        }
        fresh_record["closure"] = closure
        if result is not None:
            fresh_record["state"] = "COMPLETED"
            fresh_record["result"] = result
            fresh_record["evidence_final"] = evidence
            _record_result_file(state_path, fresh_record, result, results_dir)
            outcome = "success"
        else:
            fresh_record["state"] = "CLOSED_UNKNOWN"
            outcome = "unknown"
        fresh_record["block_reason"] = (
            f"encerrado oficialmente de {previous_state} para "
            f"{fresh_record['state']}: {closure['reason']}; sem reenvio, "
            "WIP do agente liberado")
        # Avaliação: registra se faltava (ex.: RUNNING interrompido) e
        # anota o encerramento na existente, sem duplicar a contagem.
        _record_evaluation(fresh, fresh_record, outcome=outcome,
                           evidence=evidence,
                           reason=fresh_record["block_reason"])
        for evaluation in fresh["evaluations"]:
            if evaluation.get("mission_id") == mission_id and \
                    evaluation.get("attempt", 1) == \
                    fresh_record.get("attempt", 1):
                evaluation["closed_at"] = closure["closed_at"]
                evaluation["closure_reason"] = closure["reason"]
                evaluation["closed_from_state"] = previous_state
                if result is not None:
                    evaluation["outcome"] = "success"
        _write_state_raw(state_path, fresh)
    cycle_id = (fresh_record.get("coordinator") or {}).get("cycle_id")
    if cycle_id:
        try:
            import coord_seat_worktrees as _seats
            _seats.release_cycle_seat(state_path, cycle_id)
        except Exception:
            pass
    return {"mode": "close_unknown", "read_only_reconciliation": True,
            "posts": 0, "mission_id": mission_id,
            "agent": fresh_record.get("agent"),
            "previous_state": previous_state,
            "state": fresh_record["state"], "closure": closure,
            "result": result, "state_path": state_path}


# --------------------------------------------------- AUTO-7: retomada

def _paused_for_resume(state_path: str) -> bool:
    """PAUSED em qualquer camada (estado e dispatcher/) bloqueia retomada."""
    state_dir = os.path.dirname(os.path.abspath(state_path))
    candidates = [os.path.join(state_dir, "PAUSED")]
    if os.path.basename(state_dir) == "dispatcher":
        candidates.append(os.path.join(os.path.dirname(state_dir), "PAUSED"))
    return any(os.path.exists(path) for path in candidates)


def _approvals_path(state_path: str) -> str:
    state_dir = os.path.dirname(os.path.abspath(state_path))
    if os.path.basename(state_dir) == "dispatcher":
        state_dir = os.path.dirname(state_dir)
    return os.path.join(state_dir, "approvals.jsonl")


def _append_approval(state_path: str, record: dict[str, Any]) -> None:
    """Auditoria explícita da retomada em approvals.jsonl (falha fecha)."""
    path = _approvals_path(state_path)
    try:
        os.makedirs(os.path.dirname(path), mode=0o700, exist_ok=True)
        with open(path, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(record, ensure_ascii=False,
                                    sort_keys=True) + "\n")
    except OSError as exc:
        raise DispatchError(
            f"falha ao auditar retomada em {path}: {exc}; nada enviado") from exc


def _resume_budget_allow_paid(
        state_path: str, state: dict[str, Any], *,
        config_file: Optional[str] = None,
        allow_paid: Optional[bool] = None) -> bool:
    """Revalida orçamento diário do auto.json quando ele existe.

    Sem auto.json (chamada manual/CLI em instalação sem Fase 2), não há
    teto configurado; o override explícito de allow_paid continua valendo.
    """
    import coord_dispatcher_auto as auto_mod
    config_path = auto_mod.config_path(state_path, config_file)
    if os.path.exists(config_path):
        config = auto_mod.load_config(state_path, config_file)
        usage = auto_mod.daily_usage(state)
        blocked = auto_mod.budget_block(config, usage)
        if blocked:
            raise DispatchError(
                f"orçamento diário bloqueou a retomada: {blocked}; "
                "nada enviado")
        cap = float(config.get("max_paid_cost_per_day") or 0)
        allowed = cap > 0 and \
            float(usage.get("paid_cost") or 0) < cap
        if allow_paid is not None:
            allowed = allowed and bool(allow_paid)
        return allowed
    if allow_paid is not None:
        return bool(allow_paid)
    return True


def _mission_for_resume(record: dict[str, Any],
                        queue_dir: Optional[str] = None) -> dict[str, Any]:
    """Reconstrói e valida a missão a partir do registro do estado.

    Registros novos guardam model_ref/paid_*/permissions; para registros
    legados, a fila original (quando disponível) completa os campos que
    faltarem sem nunca sobrescrever o que o estado já tem.
    """
    keys = ("mission_id", "agent", "worktree", "scope", "instructions",
            "task_type", "authorization_reference", "model_ref",
            "paid_criterion", "paid_justification", "permission_profile",
            "permissions", "question_policy", "question_auto_answer",
            "interaction_mode", "execution_profile", "paths",
            "coordinator", "queue_file",
            "risk", "qa_required", "risk_reason")
    mission = {key: record.get(key) for key in keys if key in record}
    if mission.get("queue_file"):
        mission["_queue_file"] = mission["queue_file"]
    try:
        return validate_mission(dict(mission))
    except DispatchError as first_error:
        if not queue_dir:
            raise
        try:
            raw_queue = load_queue(queue_dir)
        except (DispatchError, OSError):
            raise first_error from None
        source = next(
            (item for item in raw_queue
             if item.get("mission_id") == record.get("mission_id")), None)
        if source is None:
            raise first_error
        merged = dict(source)
        for key in keys:
            if key in record and record.get(key) is not None:
                merged[key] = record.get(key)
        if record.get("queue_file"):
            merged["_queue_file"] = record.get("queue_file")
        return validate_mission(merged)


def _limited_exclude_refs(record: dict[str, Any]) -> set[str]:
    """Modelo base limitado a excluir na retomada (AUTO-9/cooldown)."""
    refs: set[str] = set()
    for source in ((record.get("model") or {}).get("ref"),
                   (record.get("model_limit") or {}).get("ref")):
        if isinstance(source, str) and source.strip():
            refs.add(source)
    checkpoints = [cp for cp in (record.get("checkpoints") or [])
                   if isinstance(cp, dict)]
    if checkpoints and isinstance(checkpoints[-1].get("model_ref"), str):
        refs.add(checkpoints[-1]["model_ref"])
    checkpoint = record.get("checkpoint")
    if isinstance(checkpoint, dict) and \
            isinstance(checkpoint.get("model_ref"), str):
        refs.add(checkpoint["model_ref"])
    return refs


def _checkpoint_zero_tokens(checkpoint: Any) -> bool:
    if not isinstance(checkpoint, dict):
        return False
    evidence = checkpoint.get("evidence_final")
    if isinstance(evidence, dict):
        tokens = evidence.get("tokens")
        if isinstance(tokens, (dict, int, float)) and \
                not isinstance(tokens, bool):
            return _tokens_total({"tokens": tokens}) <= 0
    text = str(checkpoint.get("limit_evidence") or "").lower()
    return any(token in text for token in (
        "vazia", "vazio", "empty", "zero token", "0 token", "sem token"))


def _zero_token_checkpoints(checkpoints: Any) -> list[dict[str, Any]]:
    return [cp for cp in (checkpoints or [])
            if isinstance(cp, dict) and _checkpoint_zero_tokens(cp)]


def _cooldown_for_ref(state: dict[str, Any], ref: str) -> Optional[str]:
    base = _base_ref(ref)
    for key, info in (state.get("model_limits") or {}).items():
        if not isinstance(key, str) or _base_ref(key) != base:
            continue
        until = (info or {}).get("cooldown_until") \
            if isinstance(info, dict) else None
        if isinstance(until, str) and until:
            return until
    return None


def _blocked_limit_reason_and_closure(
        state: dict[str, Any], record: dict[str, Any],
        checkpoints: list[dict[str, Any]], *, max_attempts: int,
        selection_error: Optional[str] = None
        ) -> tuple[str, dict[str, Any]]:
    models: list[str] = []
    evidences: list[str] = []
    cooldowns: list[str] = []
    for checkpoint in checkpoints:
        ref = checkpoint.get("model_ref")
        if isinstance(ref, str) and ref and ref not in models:
            models.append(ref)
        evidence = checkpoint.get("limit_evidence")
        if isinstance(evidence, str) and evidence and \
                evidence not in evidences:
            evidences.append(evidence)
    if not models:
        for source in ((record.get("model_limit") or {}).get("ref"),
                       (record.get("model") or {}).get("ref")):
            if isinstance(source, str) and source and source not in models:
                models.append(source)
    for ref in models:
        until = _cooldown_for_ref(state, ref)
        if until:
            cooldowns.append(f"{ref} até {until}")
    if not evidences:
        for source in ((record.get("model_limit") or {}).get("evidence"),
                       (record.get("block_reason") or "")):
            if isinstance(source, str) and source:
                evidences.append(source)
                break
    prefix = (f"seleção sem modelo disponível ({selection_error}); "
              if selection_error else "")
    reason = (
        f"{prefix}teto de {max_attempts} tentativa(s) renovado na retomada "
        "esgotado com falha zero-token repetida (0 tokens) no(s) modelo(s) "
        f"{', '.join(models) or 'desconhecido(s)'}; evidência: "
        f"{'; '.join(evidences) or 'resposta vazia/zero tokens'}; "
        f"cooldown: {'; '.join(cooldowns) or 'registrado em model_limits'}; "
        "missão encerrada em BLOCKED_LIMIT para não esgotar o tier em "
        "silêncio — retomar pelo painel após o cooldown")
    closure = {
        "action": "blocked_limit",
        "closed_at": _now(),
        "previous_state": "MODEL_LIMITED",
        "reason": reason,
        "zero_token": True,
        "max_attempts": max_attempts,
        "models": models,
        "zero_token_evidence": evidences,
        "cooldown_until": cooldowns,
    }
    return reason, closure


def _mark_blocked_limit_zero_tokens(
        state_path: str, state: dict[str, Any], mission_id: str,
        checkpoints: list[dict[str, Any]], *, max_attempts: int,
        selection_error: Optional[str] = None,
        save_state: bool = True) -> dict[str, Any]:
    """Encerra em BLOCKED_LIMIT (com closure) após zero-token repetido."""
    record = state["missions"][mission_id]
    reason, closure = _blocked_limit_reason_and_closure(
        state, record, checkpoints, max_attempts=max_attempts,
        selection_error=selection_error)
    record["state"] = "BLOCKED_LIMIT"
    record["block_reason"] = reason
    record["closure"] = closure
    record["blocked_limit"] = {
        "reason": reason, "models": closure["models"],
        "zero_token_evidence": closure["zero_token_evidence"],
        "cooldown_until": closure["cooldown_until"],
        "max_attempts": max_attempts, "at": closure["closed_at"],
    }
    if save_state:
        _save_dispatch_state(state_path, state, mission_id)
    return closure


def _reconcile_for_resume(client: Any, *, state_path: str,
                          mission: dict[str, Any], record: dict[str, Any],
                          sleep: Callable[[float], None],
                          poll_seconds: float) -> dict[str, Any]:
    """Reconciliação somente leitura da missão limitada (status + escrita)."""
    mission_id = mission["mission_id"]
    session_id = record.get("session_id")
    if not session_id:
        # BLOCKED_LIMIT de rejeição antes do prompt nunca executou nada;
        # qualquer outro caso sem sessão é ambíguo e escala.
        if record.get("state") == "BLOCKED_LIMIT" and \
                not record.get("checkpoint"):
            return {
                "safe_to_resume": True,
                "result": None,
                "partial_text": None,
                "reasons": [],
                "tool_states": [],
                "confirmed": {
                    "prompt_accepted": False,
                    "result_observed": False,
                    "pending_permissions": None,
                    "changed_files": None,
                    "worktree_status_known":
                        _worktree_status(mission["worktree"]) is not None,
                },
                "reconciled_at": _now(),
                "no_session": True,
            }
        return {
            "safe_to_resume": False,
            "result": None,
            "partial_text": None,
            "reasons": [
                "missão sem sessão registrada; estado da tentativa desconhecido"],
            "tool_states": [],
            "confirmed": {},
            "reconciled_at": _now(),
        }
    snapshot = status(client, state_path=state_path, mission_id=mission_id)
    evidence = snapshot.get("evidence") or {}
    result = snapshot.get("result")
    if result is not None:
        result = _stable_assistant_result(
            client, session_id, mission_id, initial=result,
            sleep=sleep, poll_seconds=poll_seconds)
    reconciliation = _reconcile_interrupted(
        client, mission, record, evidence)
    if result is not None:
        reconciliation["result"] = result
    elif reconciliation.get("result") is not None:
        reconciliation["result"] = _stable_assistant_result(
            client, session_id, mission_id,
            initial=reconciliation["result"], sleep=sleep,
            poll_seconds=poll_seconds)
    reconciliation["evidence"] = evidence
    return reconciliation


def _complete_reconciled_resume(
        state_path: str, mission_id: str, result: dict[str, Any],
        evidence: dict[str, Any], *, authorized_by: str,
        previous_state: str, results_dir: Optional[str] = None
        ) -> dict[str, Any]:
    """Fecha COMPLETED resultado integral visto na reconciliação (0 POST)."""
    closed_at = _now()
    reason = ("resultado integral observado na reconciliação somente "
              "leitura da retomada; missão concluída sem reenvio")
    with _state_lock(state_path):
        fresh = load_state(state_path)
        record = fresh["missions"].get(mission_id)
        if record is None:
            raise DispatchError(
                f"missão {mission_id!r} sem registro no estado")
        if _record_closed(record) and record.get("state") in (
                "COMPLETED", "CLOSED_UNKNOWN", "DISCARDED"):
            return record
        current = record.get("state")
        if current not in ("MODEL_LIMITED", "BLOCKED_LIMIT"):
            raise DispatchError(
                f"missão {mission_id!r} está em {current}; não pode ser "
                "concluída pela reconciliação da retomada")
        record.pop("closure", None)
        record["state"] = "COMPLETED"
        record["result"] = result
        record["evidence_final"] = evidence
        record["reconciled_at"] = closed_at
        record["block_reason"] = reason
        record["resume_reconciliation"] = {
            "authorized_by": authorized_by,
            "previous_state": previous_state,
            "result_observed": True,
            "posts": 0,
            "reconciled_at": closed_at,
        }
        _record_result_file(state_path, record, result, results_dir)
        _record_evaluation(fresh, record, outcome="success",
                           evidence=evidence, reason=reason)
        for evaluation in fresh.get("evaluations", []):
            if evaluation.get("mission_id") == mission_id and \
                    evaluation.get("attempt", 1) == \
                    record.get("attempt", 1):
                evaluation["outcome"] = "success"
                evaluation["closed_at"] = closed_at
                evaluation["closure_reason"] = reason
                evaluation["reconciled_from_state"] = previous_state
                evaluation["result_observed"] = True
                if evidence:
                    if evidence.get("cost") is not None:
                        evaluation["cost"] = evidence.get("cost")
                    if evidence.get("tokens") is not None:
                        evaluation["tokens"] = evidence.get("tokens")
        _write_state_raw(state_path, fresh)
        return record


def _escalate_resume_unknown(
        state_path: str, mission_id: str, reconciliation: dict[str, Any], *,
        authorized_by: str, previous_state: str) -> str:
    """Escala ambiguidade da retomada para UNKNOWN, sem nenhum POST."""
    reasons = reconciliation.get("reasons") or ["escrita ambígua"]
    reason = (
        "reconciliação somente leitura da retomada encontrou ambiguidade "
        "(escrita ambígua/divergência); missão vira UNKNOWN para decisão "
        "humana, nada reenviado: " + "; ".join(reasons))
    closed_at = _now()
    with _state_lock(state_path):
        fresh = load_state(state_path)
        record = fresh["missions"].get(mission_id)
        if record is None:
            raise DispatchError(
                f"missão {mission_id!r} sem registro no estado")
        if _record_closed(record) and record.get("state") in (
                "COMPLETED", "CLOSED_UNKNOWN", "DISCARDED"):
            raise DispatchError(
                f"missão {mission_id!r} já está {record.get('state')}; "
                "nada reenviado")
        current = record.get("state")
        if current not in ("MODEL_LIMITED", "BLOCKED_LIMIT"):
            raise DispatchError(
                f"missão {mission_id!r} está em {current}; nada reenviado")
        record["state"] = "UNKNOWN"
        record["block_reason"] = reason
        record["resume_reconciliation"] = {
            "authorized_by": authorized_by,
            "previous_state": previous_state,
            "safe_to_resume": False,
            "reasons": reasons,
            "tool_states": reconciliation.get("tool_states") or [],
            "reconciled_at":
                reconciliation.get("reconciled_at") or closed_at,
            "posts": 0,
        }
        for evaluation in fresh.get("evaluations", []):
            if evaluation.get("mission_id") == mission_id and \
                    evaluation.get("attempt", 1) == \
                    record.get("attempt", 1):
                evaluation["resume_reconciliation_failed_at"] = closed_at
                evaluation["resume_reconciliation_reasons"] = reasons
        _write_state_raw(state_path, fresh)
    try:
        _append_approval(state_path, {
            "action": "resume_limited_mission",
            "authorized_by": authorized_by,
            "mission_id": mission_id,
            "previous_state": previous_state,
            "result": "blocked_ambiguous_write",
            "state": "UNKNOWN",
            "reason": reason,
            "posts": 0,
            "at": closed_at,
        })
    except DispatchError:
        pass
    return reason


def _resume_outcome_metadata(outcome: dict[str, Any], *, previous_state: str,
                             authorized_by: str, attempt_reset_reason: str,
                             checkpoint_reused: bool,
                             attempt_reset_at: str) -> dict[str, Any]:
    outcome["mode"] = "resume_limited"
    outcome["previous_state"] = previous_state
    outcome["authorized_by"] = authorized_by
    outcome["attempt_reset_reason"] = attempt_reset_reason
    outcome["reconciled_before_resume"] = True
    outcome["checkpoint_reused"] = checkpoint_reused
    outcome["attempt_reset_at"] = attempt_reset_at
    return outcome


def resume_limited_mission(
        mission_id: str, *, state_path: str, client: Any,
        queue_dir: Optional[str] = None,
        authorized_by: str = "CLI",
        reason: Optional[str] = None,
        max_attempts: int = DEFAULT_MAX_ATTEMPTS,
        sleep: Callable[[float], None] = time.sleep,
        poll_seconds: float = 5.0,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        empty_grace_seconds: float = DEFAULT_EMPTY_GRACE_SECONDS,
        cooldown_seconds: float = DEFAULT_COOLDOWN_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        allow_paid: Optional[bool] = None,
        config_file: Optional[str] = None,
        results_dir: Optional[str] = None,
        no_progress_stall_seconds: Optional[float] = None,
        repeat_threshold: Optional[int] = None) -> dict[str, Any]:
    """Retoma missão MODEL_LIMITED/BLOCKED_LIMIT por decisão explícita.

    AUTO-7: reconcilia por leitura (resultado integral fecha COMPLETED
    com result_file/result_sha256; escrita ambígua vira UNKNOWN sem
    reenvio), reutiliza o checkpoint e renova o teto de tentativas com
    auditoria em approvals.jsonl. PAUSED, orçamento, WIP e trava por
    paths são revalidados sob ``_state_lock`` no claim DISPATCHING antes
    de qualquer POST. Falha zero-token repetida que esgota o teto
    renovado encerra BLOCKED_LIMIT com closure legível e só volta por
    nova decisão explícita (painel/CLI), sem esgotar o tier em silêncio.
    """
    if authorized_by not in ("painel", "CLI"):
        raise DispatchError(
            "authorized_by deve ser 'painel' ou 'CLI'; nada enviado")
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int):
        raise DispatchError(
            f"max_attempts inválido: {max_attempts!r}; nada enviado")
    if not 1 <= max_attempts <= MAX_ATTEMPTS_CAP:
        raise DispatchError(
            f"max_attempts fora do teto seguro 1..{MAX_ATTEMPTS_CAP}: "
            f"{max_attempts}")
    if timeout_seconds <= 0:
        raise DispatchError(
            f"timeout_seconds deve ser positivo: {timeout_seconds}")
    if empty_grace_seconds < 0:
        raise DispatchError(
            f"empty_grace_seconds não pode ser negativo: "
            f"{empty_grace_seconds}")
    if not isinstance(mission_id, str) or not mission_id.strip():
        raise DispatchError("mission_id inválido; nada enviado")
    mission_id = mission_id.strip()
    no_progress_stall_seconds, repeat_threshold = \
        _resolve_progress_settings(
            state_path, stall_seconds=no_progress_stall_seconds,
            repeat_threshold=repeat_threshold, config_file=config_file)
    if _paused_for_resume(state_path):
        raise DispatchError(
            "fila pausada (PAUSED); retome a fila antes de retomar a "
            "missão; nada enviado")
    state = load_state(state_path)
    record = state["missions"].get(mission_id)
    if record is None:
        raise DispatchError(
            f"missão {mission_id!r} sem registro no estado; nada enviado")
    previous_state = record.get("state")
    if _record_closed(record) and previous_state in (
            "COMPLETED", "CLOSED_UNKNOWN", "DISCARDED"):
        raise DispatchError(
            f"missão {mission_id!r} já está {previous_state}; não pode "
            "ser retomada")
    if previous_state not in ("MODEL_LIMITED", "BLOCKED_LIMIT"):
        raise DispatchError(
            f"missão {mission_id!r} está em {previous_state}; "
            "--resume-limited só retoma MODEL_LIMITED/BLOCKED_LIMIT")
    allow_paid = _resume_budget_allow_paid(
        state_path, state, config_file=config_file, allow_paid=allow_paid)
    mission = _mission_for_resume(record, queue_dir)
    reconciliation = _reconcile_for_resume(
        client, state_path=state_path, mission=mission, record=record,
        sleep=sleep, poll_seconds=poll_seconds)
    if reconciliation.get("result") is not None:
        result = reconciliation["result"]
        finished = _complete_reconciled_resume(
            state_path, mission_id, result,
            reconciliation.get("evidence") or {}, authorized_by=authorized_by,
            previous_state=previous_state, results_dir=results_dir)
        if finished.get("state") != "COMPLETED":
            raise DispatchError(
                f"missão {mission_id!r} já está "
                f"{finished.get('state')}; nada reenviado")
        try:
            _append_approval(state_path, {
                "action": "resume_limited_mission",
                "authorized_by": authorized_by,
                "mission_id": mission_id,
                "previous_state": previous_state,
                "result": "completed_by_reconciliation",
                "state": "COMPLETED",
                "posts": 0,
                "at": _now(),
            })
        except DispatchError:
            pass
        return {
            "mode": "resume_limited", "state": "COMPLETED",
            "mission_id": mission_id,
            "agent": finished.get("agent"),
            "previous_state": previous_state,
            "read_only_reconciliation": True,
            "posts": 0, "authorized_by": authorized_by,
            "reconciled_before_resume": True,
            "result": result,
            "result_file": finished.get("result_file"),
            "result_sha256": finished.get("result_sha256"),
            "attempt": finished.get("attempt"),
            "state_path": state_path,
        }
    if not reconciliation.get("safe_to_resume"):
        why = _escalate_resume_unknown(
            state_path, mission_id, reconciliation,
            authorized_by=authorized_by, previous_state=previous_state)
        raise DispatchError(why)
    checkpoint = record.get("checkpoint")
    if not isinstance(checkpoint, dict):
        previous_checkpoints = [cp for cp in (record.get("checkpoints") or [])
                                if isinstance(cp, dict)]
        checkpoint = previous_checkpoints[-1] if previous_checkpoints else None
    checkpoint_reused = bool(checkpoint)
    info = _get(client, pilot.INFO_PATH)
    catalog = _get(client, "/api/model")
    reads = 1
    while reads <= 2 and not pool_mod.build_pool(
            catalog, observed_at=_now())["pool"]:
        sleep(2.0)
        catalog = _get(client, "/api/model")
        reads += 1
    excluded = set(_limited_exclude_refs(record))
    attempt_reset_reason = reason or (
        f"retomada manual de {previous_state} via {authorized_by} com "
        "reconciliação somente leitura")
    claim: dict[str, Any] = {}
    with _state_lock(state_path):
        fresh = load_state(state_path)
        fresh_record = fresh["missions"].get(mission_id)
        if fresh_record is None:
            raise DispatchError(
                f"missão {mission_id!r} sem registro no estado")
        if _record_closed(fresh_record) and fresh_record.get("state") in (
                "COMPLETED", "CLOSED_UNKNOWN", "DISCARDED"):
            raise DispatchError(
                f"missão {mission_id!r} já está "
                f"{fresh_record.get('state')}; não pode ser retomada")
        fresh_state = fresh_record.get("state")
        if fresh_state not in ("MODEL_LIMITED", "BLOCKED_LIMIT"):
            raise DispatchError(
                f"missão {mission_id!r} está em {fresh_state}; "
                "--resume-limited só retoma MODEL_LIMITED/BLOCKED_LIMIT")
        if _paused_for_resume(state_path):
            raise DispatchError(
                "fila pausada (PAUSED); retome a fila antes de retomar a "
                "missão; nada enviado")
        allow_paid = _resume_budget_allow_paid(
            state_path, fresh, config_file=config_file,
            allow_paid=allow_paid)
        conflict = (wip_conflict(fresh, mission) or
                    path_lock_conflict(fresh, mission))
        if conflict:
            raise DispatchError(conflict)
        try:
            model = select_model(mission, catalog, fresh,
                                 exclude=excluded, allow_paid=allow_paid)
        except DispatchError as exc:
            zero_cps = _zero_token_checkpoints(
                fresh_record.get("checkpoints") or [])
            if zero_cps:
                closure = _mark_blocked_limit_zero_tokens(
                    state_path, fresh, mission_id, zero_cps,
                    max_attempts=max_attempts, selection_error=str(exc),
                    save_state=False)
                _write_state_raw(state_path, fresh)
                outcome = {
                    "mode": "resume_limited", "state": "BLOCKED_LIMIT",
                    "mission_id": mission_id,
                    "agent": fresh_record.get("agent"),
                    "model": fresh_record.get("model"),
                    "session_id": fresh_record.get("session_id"),
                    "attempt": fresh_record.get("attempt"),
                    "attempts_used": 0, "posts": 0,
                    "block_reason": fresh_record.get("block_reason"),
                    "closure": closure, "paused": False,
                    "blocked_limit": True, "state_path": state_path,
                }
            else:
                fresh_record["block_reason"] = (
                    f"retomada pausada sem enviar: {exc}; checkpoint "
                    "preservado para decisão do mantenedor")
                _write_state_raw(state_path, fresh)
                outcome = {
                    "mode": "resume_limited",
                    "state": fresh_record.get("state"),
                    "mission_id": mission_id,
                    "agent": fresh_record.get("agent"),
                    "model": fresh_record.get("model"),
                    "session_id": fresh_record.get("session_id"),
                    "attempt": fresh_record.get("attempt"),
                    "attempts_used": 0, "posts": 0,
                    "block_reason": fresh_record.get("block_reason"),
                    "paused": True, "state_path": state_path,
                }
            claim = {"outcome": outcome}
        else:
            previous_attempt = int(fresh_record.get("attempt", 0) or 0)
            claim_time = _now()
            reset_entry = {
                "at": claim_time,
                "authorized_by": authorized_by,
                "reason": attempt_reset_reason,
                "previous_state": fresh_state,
                "previous_attempt": previous_attempt,
                "next_attempt": previous_attempt + 1,
                "max_attempts": max_attempts,
                "reconciled_before_resume": True,
                "checkpoint_reused": checkpoint_reused,
                "excluded_models": sorted(excluded),
                "selected_model_ref": model["ref"],
            }
            audit_record = {
                "action": "resume_limited_mission",
                "authorized_by": authorized_by,
                "mission_id": mission_id,
                "previous_state": fresh_state,
                "previous_attempt": previous_attempt,
                "attempt": previous_attempt + 1,
                "attempt_reset_reason": attempt_reset_reason,
                "reconciled_before_resume": True,
                "checkpoint_reused": checkpoint_reused,
                "excluded_models": sorted(excluded),
                "selected_model_ref": model["ref"],
                "max_attempts": max_attempts,
                "at": claim_time,
            }
            claim_record = dict(fresh_record)
            claim_record.pop("closure", None)
            claim_record.update({
                "state": "DISPATCHING",
                "claim": True,
                "claim_previous_state": fresh_state,
                "attempt_reset_reason": attempt_reset_reason,
                "authorized_by": authorized_by,
                "reconciled_before_resume": True,
                "attempt_reset_at": claim_time,
                "attempt_reset_max_attempts": max_attempts,
                "resume_history": list(
                    fresh_record.get("resume_history") or []) + [reset_entry],
                "resume_reconciliation": {
                    "safe_to_resume": True,
                    "reasons": reconciliation.get("reasons") or [],
                    "partial_text": reconciliation.get("partial_text"),
                    "confirmed": reconciliation.get("confirmed"),
                    "reconciled_at": reconciliation.get("reconciled_at"),
                    "no_session": reconciliation.get("no_session", False),
                },
            })
            if checkpoint is not None:
                claim_record["checkpoint"] = checkpoint
            # Auditoria antes do claim/POST: se falhar, nada é enviado.
            _append_approval(state_path, audit_record)
            fresh["missions"][mission_id] = claim_record
            _write_state_raw(state_path, fresh)
            prepared = {
                "state": fresh, "mission": mission, "info": info,
                "catalog": catalog, "catalog_reads": reads, "model": model,
            }
            claim = {"prepared": prepared, "model": model,
                     "claim_time": claim_time}
    if "outcome" in claim:
        outcome = claim["outcome"]
        if outcome.get("state") == "BLOCKED_LIMIT":
            try:
                _append_approval(state_path, {
                    "action": "resume_limited_mission",
                    "authorized_by": authorized_by,
                    "mission_id": mission_id,
                    "previous_state": previous_state,
                    "result": "blocked_limit_zero_tokens",
                    "state": "BLOCKED_LIMIT",
                    "attempts_used": 0, "posts": 0,
                    "reason": outcome.get("block_reason"),
                    "at": _now(),
                })
            except DispatchError:
                pass
        return _resume_outcome_metadata(
            outcome, previous_state=previous_state,
            authorized_by=authorized_by,
            attempt_reset_reason=attempt_reset_reason,
            checkpoint_reused=checkpoint_reused,
            attempt_reset_at=outcome.get("attempt_reset_at") or _now())
    prepared = claim["prepared"]
    model = claim["model"]
    attempt_reset_at = claim["claim_time"]
    initial_checkpoint_count = len(
        ((prepared["state"]["missions"].get(mission_id) or {})
         .get("checkpoints") or []))
    for attempt_index in range(1, max_attempts + 1):
        outcome = _dispatch_attempt(
            client, prepared, state_path=state_path,
            model_override=model, continuation_checkpoint=checkpoint,
            sleep=sleep, poll_seconds=poll_seconds,
            timeout_seconds=timeout_seconds,
            empty_grace_seconds=empty_grace_seconds,
            cooldown_seconds=cooldown_seconds, clock=clock,
            results_dir=results_dir,
            no_progress_stall_seconds=no_progress_stall_seconds,
            repeat_threshold=repeat_threshold)
        if outcome["state"] == "UNKNOWN" and outcome.get("checkpoint"):
            raise DispatchError(outcome["block_reason"])
        if outcome["state"] != "MODEL_LIMITED":
            _resume_outcome_metadata(
                outcome, previous_state=previous_state,
                authorized_by=authorized_by,
                attempt_reset_reason=attempt_reset_reason,
                checkpoint_reused=checkpoint_reused,
                attempt_reset_at=attempt_reset_at)
            outcome["attempts_used"] = attempt_index
            return outcome
        checkpoint = outcome["checkpoint"]
        record = prepared["state"]["missions"][mission_id]
        new_checkpoints = [
            cp for cp in (record.get("checkpoints") or [])
            [initial_checkpoint_count:] if isinstance(cp, dict)]
        if attempt_index >= max_attempts:
            if new_checkpoints and \
                    len(_zero_token_checkpoints(new_checkpoints)) == \
                    len(new_checkpoints):
                closure = _mark_blocked_limit_zero_tokens(
                    state_path, prepared["state"], mission_id,
                    new_checkpoints, max_attempts=max_attempts)
                outcome.update({
                    "state": "BLOCKED_LIMIT",
                    "previous_state": "MODEL_LIMITED",
                    "block_reason": record.get("block_reason"),
                    "closure": closure, "paused": False,
                    "blocked_limit": True,
                })
            else:
                record["block_reason"] = (
                    f"teto de {max_attempts} tentativa(s) renovado na "
                    "retomada após interrupção durante a execução; pausado "
                    "com checkpoint preservado para decisão do mantenedor "
                    f"(último modelo {model['ref']}); retomar pelo painel")
                _save_dispatch_state(state_path, prepared["state"], mission_id)
                outcome["block_reason"] = record["block_reason"]
                outcome["paused"] = True
            _resume_outcome_metadata(
                outcome, previous_state=previous_state,
                authorized_by=authorized_by,
                attempt_reset_reason=attempt_reset_reason,
                checkpoint_reused=checkpoint_reused,
                attempt_reset_at=attempt_reset_at)
            outcome["attempts_used"] = attempt_index
            return outcome
        excluded.add(model["ref"])
        try:
            model = select_model(
                mission, prepared["catalog"], prepared["state"],
                exclude=excluded, ignore_evaluation=True,
                allow_paid=allow_paid)
        except DispatchError as exc:
            record = prepared["state"]["missions"][mission_id]
            new_checkpoints = [
                cp for cp in (record.get("checkpoints") or [])
                [initial_checkpoint_count:] if isinstance(cp, dict)]
            if new_checkpoints and \
                    len(_zero_token_checkpoints(new_checkpoints)) == \
                    len(new_checkpoints):
                closure = _mark_blocked_limit_zero_tokens(
                    state_path, prepared["state"], mission_id,
                    new_checkpoints, max_attempts=max_attempts,
                    selection_error=str(exc))
                outcome.update({
                    "state": "BLOCKED_LIMIT",
                    "previous_state": "MODEL_LIMITED",
                    "block_reason": record.get("block_reason"),
                    "closure": closure, "paused": False,
                    "blocked_limit": True,
                })
            else:
                record["block_reason"] = (
                    f"retomada pausada sem enviar: {exc}; checkpoint "
                    "preservado para decisão do mantenedor")
                _save_dispatch_state(state_path, prepared["state"], mission_id)
                outcome["block_reason"] = record["block_reason"]
                outcome["paused"] = True
            _resume_outcome_metadata(
                outcome, previous_state=previous_state,
                authorized_by=authorized_by,
                attempt_reset_reason=attempt_reset_reason,
                checkpoint_reused=checkpoint_reused,
                attempt_reset_at=attempt_reset_at)
            outcome["attempts_used"] = attempt_index
            return outcome
    raise AssertionError("inalcançável")  # pragma: no cover


def _client(endpoint: str, auth_env: Optional[str], *, write: bool) -> Any:
    endpoint = pilot.canonical_endpoint(endpoint)
    auth = None
    if auth_env:
        if not os.environ.get(auth_env):
            raise DispatchError(
                f"variável {auth_env} ausente ou vazia; defina a senha "
                "da instância nela (sem imprimir o valor)")
        auth = pilot.ExperimentalAuth(
            endpoint, password_provider=lambda: os.environ.get(auth_env, ""))
    return pilot.LocalHttpClient(
        endpoint, allowed_port=pilot.endpoint_port(endpoint),
        allow_write=write, auth=auth)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Despachante mínimo (P1.3/P1.4/P1.5); sem "
                    "--dispatch-next é "
                    "somente leitura")
    parser.add_argument("--endpoint",
                        help="http://127.0.0.1:<porta> da instância")
    parser.add_argument("--auth-env", metavar="NOME",
                        help="nome da variável com a senha da instância")
    parser.add_argument("--queue-dir", default=DEFAULT_QUEUE,
                        help="diretório local da fila de missões (*.json)")
    parser.add_argument("--state", default=DEFAULT_STATE,
                        help="arquivo de estado único do despachante")
    parser.add_argument("--mission-id",
                        help="despacha esta missão (default: primeira pendente)")
    parser.add_argument("--list", action="store_true",
                        help="lista fila e estado, sem rede")
    parser.add_argument("--export-results", action="store_true",
                        help="grava results/<mission_id>.md de toda "
                             "missão COMPLETED com resultado no "
                             "estado (backfill da Fase 3, sem rede)")
    parser.add_argument("--results-dir",
                        help="diretório dos arquivos de resultado "
                             "(default: results/ ao lado de "
                             "dispatcher/)")
    parser.add_argument("--dispatch-next", action="store_true",
                        help="despacha UMA missão (gatilho manual)")
    parser.add_argument("--status", metavar="MISSION_ID",
                        help="reconcilia uma missão, somente leitura")
    parser.add_argument("--close-unknown", metavar="MISSION_ID",
                        help="encerra oficialmente missão UNKNOWN "
                             "reconciliada (somente leitura, sem "
                             "reenvio), liberando o WIP do agente")
    parser.add_argument("--close-reason",
                        help="motivo registrado no encerramento "
                             "(--close-unknown)")
    parser.add_argument("--resume-limited", metavar="MISSION_ID",
                        help="retoma missão MODEL_LIMITED/BLOCKED_LIMIT "
                             "com reconciliação somente leitura, "
                             "checkpoint reaproveitado e teto renovado "
                             "(AUTO-7)")
    parser.add_argument("--resume-reason",
                        help="motivo registrado na retomada "
                             "(--resume-limited)")
    parser.add_argument("--resume-authorized-by", choices=("CLI", "painel"),
                        default="CLI",
                        help="origem da autorização da retomada "
                             "(default CLI)")
    parser.add_argument("--discard-mission", metavar="MISSION_ID",
                        help="descarta missão MODEL_LIMITED/BLOCKED/FAILED "
                             "sem reexecutar (sem rede)")
    parser.add_argument("--discard-reason",
                        help="motivo registrado no descarte "
                             "(--discard-mission)")
    parser.add_argument("--timeout-seconds", type=float,
                        default=DEFAULT_TIMEOUT_SECONDS,
                        help="timeout de polling por tentativa; ao "
                             "estourar, a missão fecha UNKNOWN honesto "
                             f"(default {DEFAULT_TIMEOUT_SECONDS:.0f}s)")
    parser.add_argument("--empty-grace-seconds", type=float,
                        default=DEFAULT_EMPTY_GRACE_SECONDS,
                        help="graça antes de declarar resposta vazia "
                             "do modelo (idle + zero tokens)")
    parser.add_argument("--cooldown-seconds", type=float,
                        default=DEFAULT_COOLDOWN_SECONDS,
                        help="cooldown do modelo limitado (P1.4)")
    parser.add_argument("--max-attempts", type=int,
                        default=DEFAULT_MAX_ATTEMPTS,
                        help="teto de tentativas por missão com retomada "
                             f"em limite (P1.5, máx. {MAX_ATTEMPTS_CAP})")
    parser.add_argument("--no-progress-stall-seconds", type=float,
                        default=None,
                        help="AUTO-8: segundos sem texto novo, "
                             "tool-call/tool-result ou mudança de "
                             "arquivo antes de interromper e retomar "
                             "(default do auto.json ou "
                             f"{DEFAULT_NO_PROGRESS_STALL_SECONDS:g}s)")
    parser.add_argument("--repeat-threshold", type=int, default=None,
                        help="AUTO-8: repetições normalizadas no texto "
                             "visível para interromper e retomar "
                             f"(default do auto.json ou "
                             f"{DEFAULT_REPEAT_THRESHOLD})")
    args = parser.parse_args(argv)
    try:
        if args.export_results:
            result = export_results(args.state, args.results_dir)
        elif args.list:
            result = list_queue(args.queue_dir, args.state)
        elif args.discard_mission:
            result = discard_mission(
                state_path=args.state, mission_id=args.discard_mission,
                reason=args.discard_reason)
        else:
            if not args.endpoint:
                raise DispatchError("--endpoint obrigatório fora de --list")
            client = _client(args.endpoint, args.auth_env,
                             write=bool(args.dispatch_next or
                                        args.resume_limited))
            if args.resume_limited:
                result = resume_limited_mission(
                    args.resume_limited, state_path=args.state,
                    client=client, queue_dir=args.queue_dir,
                    authorized_by=args.resume_authorized_by,
                    reason=args.resume_reason,
                    max_attempts=args.max_attempts,
                    timeout_seconds=args.timeout_seconds,
                    empty_grace_seconds=args.empty_grace_seconds,
                    cooldown_seconds=args.cooldown_seconds,
                    results_dir=args.results_dir,
                    no_progress_stall_seconds=(
                        args.no_progress_stall_seconds),
                    repeat_threshold=args.repeat_threshold)
            elif args.close_unknown:
                result = close_unknown(
                    client, state_path=args.state,
                    mission_id=args.close_unknown,
                    reason=args.close_reason,
                    results_dir=args.results_dir)
            elif args.status:
                result = status(client, state_path=args.state,
                                mission_id=args.status)
            elif args.dispatch_next:
                result = dispatch_next(
                    client, queue_dir=args.queue_dir, state_path=args.state,
                    mission_id=args.mission_id,
                    timeout_seconds=args.timeout_seconds,
                    empty_grace_seconds=args.empty_grace_seconds,
                    cooldown_seconds=args.cooldown_seconds,
                    max_attempts=args.max_attempts,
                    results_dir=args.results_dir,
                    no_progress_stall_seconds=(
                        args.no_progress_stall_seconds),
                    repeat_threshold=args.repeat_threshold)
            else:
                result = dry_run(client, queue_dir=args.queue_dir,
                                 state_path=args.state,
                                 mission_id=args.mission_id)
    except KeyboardInterrupt:
        print(json.dumps(
            {"blocked": True, "interrupted": True,
             "reason": "interrompido pelo operador (Ctrl+C); nada foi "
                       "reenviado — confira o estado com --list e "
                       "reconcilie a missão somente leitura com "
                       "--status <mission_id>"},
            ensure_ascii=False))
        return 130
    except (DispatchError, OSError, ValueError) as exc:
        print(json.dumps({"blocked": True, "reason": str(exc)},
                         ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

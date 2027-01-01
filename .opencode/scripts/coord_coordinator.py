#!/usr/bin/env python3
"""Coordenador da Fase 3 (visão do aprovador, D-016): próxima missão
a partir do resultado anterior, sem copia e cola.

Receita fechada por item do backlog:
``diagnóstico -> implementação -> revisão -> correção -> revisão``.
O coordenador lê o arquivo de resultado gravado pelo despachante
(``results/<mission_id>.md``; fallback: texto no estado) e o item em
``docs/operations/BACKLOG.md``, e **propõe** a próxima missão com
escopo fechado (``paths`` declarados, leitura por faixa, sem
exploração), autor diferente do revisor, teto de missões/tokens por
ciclo e escalação explícita quando algo é ambíguo.

Modo inicial: **proposta aprovada**. Gerar proposta não enfileira
nada; enfileirar exige ``--approve-proposal`` (ato do mantenedor) ou
configuração ``coordinator.json`` com ``"auto_enqueue": true`` —
ausente/desligada por padrão, aumento de autonomia é decisão de
Guilherme (D-016). Mesmo aprovado, o enfileiramento respeita o kill
switch (``PAUSED``) e o orçamento diário da Fase 2 (``auto.json``):
pausado, desligado ou orçamento estourado bloqueia sem enfileirar.

Limites que não mudam: merge/schema/TRUST/release/decisão de produto
continuam só com autorização expressa — revisão aprovada escala como
``pronto_para_pr`` em vez de abrir PR/mergear; UNKNOWN nunca é
reenviado nem fechado automaticamente — escala para reconciliação
somente leitura; item bloqueado/aguardando-decisão não vira missão.
"""
from __future__ import annotations

import argparse
import contextlib
import fcntl
import hashlib
import json
import os
import re
import sys
import unicodedata
from typing import Any, Optional, Sequence

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import coord_dispatcher as disp  # noqa: E402
import coord_seat_worktrees as seat_worktrees_mod  # noqa: E402
import coord_build_gate as build_gate  # noqa: E402
import coord_device_gate as device_gate  # noqa: E402

CONFIG_NAME = "coordinator.json"
# Calibração de 27/12/2026 a partir do ciclo BL-098: 6 missões não
# comportaram diagnóstico, implementação, duas revisões úteis, uma
# revisão cortada e correções. 10 é ajuste operacional a rever após
# mais ciclos, não constante fechada (ver CYCLE_LESSONS_BL098.md).
DEFAULT_MAX_MISSIONS_PER_CYCLE = 10
DEFAULT_MAX_TOKENS_PER_CYCLE = 500_000
AGENTS = ("A", "B", "C", "D", "E")
STAGES = ("diagnostico", "implementacao", "revisao", "correcao")
NEXT_STAGE = {
    "diagnostico": "implementacao",
    "implementacao": "revisao",
    "correcao": "revisao",
}
# Palavras que tiram a decisão do coordenador: só Guilherme decide.
ESCALATION_KEYWORDS = (
    "schema", "trust", "release", "merge", "decisao de produto",
    "decisão de produto", "politica trust", "política trust",
)
EXECUTION_PROFILES = ("docs", "code", "review")


def _normalize_rel_path(path: Any) -> str:
    normalized = str(path or "").strip().replace("\\", "/")
    while normalized.startswith("./"):
        normalized = normalized[2:]
    return normalized


def _docs_only_paths(paths: Sequence[str]) -> bool:
    if not paths:
        return False
    for raw in paths:
        path = _normalize_rel_path(raw)
        if not (path.startswith("docs/") and path.endswith(".md")):
            return False
        if ".." in path.split("/"):
            return False
    return True


def _derive_execution_profile(paths: Sequence[str], stage: str) -> str:
    if _docs_only_paths(paths):
        return "docs"
    if stage == "revisao":
        return "review"
    return "code"


def _norm(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text or "")
    return "".join(c for c in decomposed
                   if not unicodedata.combining(c)).lower()


# ------------------------------------------------------------- backlog

_ITEM_RE = re.compile(r"^###\s+([A-Z]+-\d+|AUTO-[\d…]+)\s+—\s+(.+)$", re.M)
_FIELD_RE = re.compile(r"^- \*\*(.+?):\*\*\s*(.*)$", re.M)


def parse_backlog(text: str) -> list[dict[str, Any]]:
    """Itens do backlog com campos fechados, na ordem do arquivo."""
    items = []
    matches = list(_ITEM_RE.finditer(text))
    for index, match in enumerate(matches):
        end = matches[index + 1].start() if index + 1 < len(matches) \
            else len(text)
        body = text[match.end():end]
        # O último item não pode absorver as seções seguintes do BACKLOG
        # (ex.: "## Decisões aguardando Guilherme" com outro campo
        # "Decisão de Guilherme" que sobrescreveria o do item).
        next_section = re.search(r"(?m)^##\s", body)
        if next_section is not None:
            body = body[:next_section.start()]
        fields: dict[str, str] = {}
        field_matches = list(_FIELD_RE.finditer(body))
        for f_index, f_match in enumerate(field_matches):
            f_end = field_matches[f_index + 1].start() \
                if f_index + 1 < len(field_matches) else len(body)
            value = body[f_match.start():f_end]
            value = value.split(":**", 1)[1] if ":**" in value else ""
            fields[_norm(f_match.group(1)).strip()] = " ".join(
                value.split())
        estado = fields.get("estado/proxima acao", "")
        state_word = ""
        found = re.search(r"`(pronto|bloqueado|aguardando-decisão|"
                          r"em-ciclo)`", estado)
        if found:
            state_word = found.group(1)
        items.append({
            "id": match.group(1),
            "title": match.group(2).strip(),
            "fields": fields,
            "state": state_word,
            "paths_hint": re.findall(r"`([^`]+)`",
                                     fields.get("paths provaveis", "")),
            "acceptance": fields.get("criterio de aceite", ""),
            "dependencies": fields.get("dependencias", ""),
            "decision": fields.get("decisao de guilherme", ""),
            "type_priority": fields.get("tipo/prioridade", ""),
        })
    return items


def load_backlog(path: str) -> list[dict[str, Any]]:
    with open(path, encoding="utf-8") as handle:
        return parse_backlog(handle.read())


def find_item(items: list[dict[str, Any]],
              item_id: str) -> Optional[dict[str, Any]]:
    return next((i for i in items if i["id"] == item_id), None)


def next_ready_item(items: list[dict[str, Any]]
                    ) -> Optional[dict[str, Any]]:
    """Primeiro ``pronto`` da ordem do arquivo (régua já aplicada)."""
    return next((i for i in items if i["state"] == "pronto"), None)


# -------------------------------------------------------------- config

def config_path(state_path: str,
                config_file: Optional[str] = None) -> str:
    if config_file:
        return config_file
    return os.path.join(
        os.path.dirname(os.path.abspath(state_path)), CONFIG_NAME)


def load_config(state_path: str,
                config_file: Optional[str] = None) -> dict[str, Any]:
    """Configuração do coordenador; ausente = só proposta aprovada."""
    path = config_path(state_path, config_file)
    config: dict[str, Any] = {
        "auto_enqueue": False,
        "max_missions_per_cycle": DEFAULT_MAX_MISSIONS_PER_CYCLE,
        "max_tokens_per_cycle": DEFAULT_MAX_TOKENS_PER_CYCLE,
        "config_present": False,
    }
    if not os.path.exists(path):
        return config
    try:
        with open(path, encoding="utf-8") as handle:
            raw = json.load(handle)
    except (OSError, ValueError) as exc:
        raise disp.DispatchError(
            f"configuração do coordenador ilegível ({path}): {exc}; "
            "nada proposto/enfileirado")
    if not isinstance(raw, dict):
        raise disp.DispatchError(
            f"configuração do coordenador inválida ({path})")
    config["config_present"] = True
    auto = raw.get("auto_enqueue", False)
    if not isinstance(auto, bool):
        raise disp.DispatchError(
            "coordinator.json: 'auto_enqueue' deve ser true/false")
    config["auto_enqueue"] = auto
    for field in ("max_missions_per_cycle", "max_tokens_per_cycle"):
        value = raw.get(field, config[field])
        if isinstance(value, bool) or not isinstance(value, int) \
                or value <= 0:
            raise disp.DispatchError(
                f"coordinator.json: '{field}' deve ser inteiro > 0")
        config[field] = value
    return config


# ------------------------------------------------------------ resultado

def read_result_text(state_path: str, record: dict[str, Any],
                     results_dir: Optional[str] = None
                     ) -> tuple[Optional[str], Optional[str]]:
    """Texto do resultado: arquivo primeiro, estado como fallback."""
    candidates = []
    if record.get("result_file"):
        candidates.append(record["result_file"])
    try:
        candidates.append(disp.result_file_path(
            state_path, record["mission_id"], results_dir))
    except disp.DispatchError:
        pass
    for path in candidates:
        if path and os.path.isfile(path):
            with open(path, encoding="utf-8") as handle:
                content = handle.read()
            # Texto integral: o veredito pode vir antes do marcador
            # RESULTADO (diagnóstico BL-101, 28/12/2026) e cortá-lo
            # transformava diagnóstico válido em "ambíguo".
            return content.strip(), path
    result = record.get("result") or {}
    text = result.get("text")
    if isinstance(text, str) and text.strip():
        return text.strip(), None
    return None, None


def stage_of(record: dict[str, Any]) -> Optional[str]:
    coordinator = record.get("coordinator") or {}
    if coordinator.get("stage") in STAGES:
        return coordinator["stage"]
    blob = _norm(" ".join(str(record.get(k) or "") for k in
                          ("task_type", "mission_id")))
    for stage in STAGES:
        if stage in blob:
            return stage
    return None


def verdict_of(text: str) -> Optional[str]:
    """Veredito explícito da revisão; ambíguo devolve None.

    A missão pede o veredito já na primeira linha, junto do marcador
    ``RESULTADO``; assim, uma resposta cortada no meio ainda carrega
    o essencial. A busca continua aceitando o formato antigo para
    resultados já gravados, e o primeiro veredito encontrado vence.
    """
    found = re.search(
        r"veredito[:\s]*\*?\*?(APROVADO COM RESSALVAS|APROVADO|"
        r"REPROVADO)\b", text or "", re.IGNORECASE)
    if not found:
        return None
    return _norm(found.group(1)).replace(" ", "_")


def diagnosis_confirmed(text: str) -> Optional[bool]:
    blob = _norm(text or "")
    # Primeiro veredito explícito vence: um "não confirmado" citado
    # depois no detalhe não pode derrubar o veredito da abertura.
    found = re.search(
        r"defeito (nao confirmado|inexistente|nao existe|"
        r"nao reproduz|confirmado)|exposicao confirmada", blob)
    if found:
        return found.group(1) in (None, "confirmado")
    if re.search(r"confirmado[.:]", blob):
        return True
    return None


def cycle_usage(state: dict[str, Any], cycle_id: str) -> dict[str, Any]:
    missions = [r for r in state.get("missions", {}).values()
                if (r.get("coordinator") or {}).get("cycle_id")
                == cycle_id]
    tokens = 0.0
    for evaluation in state.get("evaluations", []):
        record = state.get("missions", {}).get(
            evaluation.get("mission_id")) or {}
        if (record.get("coordinator") or {}).get("cycle_id") != cycle_id:
            continue
        counted = evaluation.get("tokens") or {}
        if isinstance(counted, dict):
            for field in ("input", "output", "reasoning"):
                value = counted.get(field)
                if isinstance(value, (int, float)):
                    tokens += value
    return {"missions": len(missions), "tokens": tokens}


def _other_agent(exclude: Sequence[str]) -> str:
    for agent in AGENTS:
        if agent not in exclude:
            return agent
    raise disp.DispatchError("sem agente disponível fora da exclusão")


def _is_android_paths(paths: Sequence[str]) -> bool:
    for raw in paths or ():
        normalized = str(raw).replace("\\", "/")
        while normalized.startswith("./"):
            normalized = normalized[2:]
        if normalized == "android" or normalized.startswith("android/"):
            return True
    return False


def _android_validation_instructions(worktree: str) -> str:
    cmds = build_gate.build_commands(worktree)
    return (
        "\n\nValidação Android obrigatória antes de concluir: rode "
        "exatamente estes comandos permitidos (sem gradlew cru): "
        f"`{cmds['compile']}`, `{cmds['test']}` e `{cmds['apk']}`. "
        f"Se precisar do APK de testes instrumentados, use "
        f"`{cmds['apk-test']}`. Informe na resposta o código de saída/"
        "resultado de cada comando e o caminho do APK; não declare "
        "sucesso se algum falhar.")


def _build_permission_rules(worktree: str) -> list[dict[str, str]]:
    rules: list[dict[str, str]] = []
    for command in build_gate.build_commands(worktree).values():
        rules.append({"action": "bash", "resource": command,
                      "effect": "allow"})
        rules.append({"action": "shell", "resource": command,
                      "effect": "allow"})
    return rules


def _device_permission_rules(worktree: str) -> list[dict[str, str]]:
    rules: list[dict[str, str]] = []
    for command in device_gate.device_commands(worktree).values():
        rules.append({"action": "bash", "resource": command,
                      "effect": "allow"})
        rules.append({"action": "shell", "resource": command,
                      "effect": "allow"})
    return rules


def _guided_permissions(worktree: str,
                        paths: Sequence[str]) -> list[dict[str, str]]:
    """Permissões da missão guiada: leitura + build + device gate + question."""
    rules: list[dict[str, str]] = [
        {"action": "*", "resource": "*", "effect": "deny"},
        {"action": "question", "resource": "*", "effect": "allow"},
        {"action": "read", "resource": "*", "effect": "allow"},
        {"action": "glob", "resource": "*", "effect": "allow"},
        {"action": "grep", "resource": "*", "effect": "allow"},
        {"action": "read", "resource": "/*", "effect": "deny"},
        {"action": "read", "resource": "..", "effect": "deny"},
        {"action": "read", "resource": "../*", "effect": "deny"},
        {"action": "read", "resource": "*/../*", "effect": "deny"},
        {"action": "glob", "resource": "/*", "effect": "deny"},
        {"action": "glob", "resource": "../*", "effect": "deny"},
        {"action": "read", "resource": "*.env", "effect": "deny"},
        {"action": "read", "resource": "*.env.*", "effect": "deny"},
        {"action": "read", "resource": "*.env.example", "effect": "allow"},
        {"action": "external_directory", "resource": "*", "effect": "deny"},
    ]
    rules.extend(_build_permission_rules(worktree))
    rules.extend(_device_permission_rules(worktree))
    return rules


GUIDED_STAGE = "teste_guiado"


def build_guided_mission(*, item: dict[str, Any], agent: str,
                         worktree: str, paths: list[str],
                         cycle_id: str, step: int,
                         state: dict[str, Any],
                         queue_dir: Optional[str],
                         default_model_ref: Optional[str] = None,
                         question_policy: str = "allow",
                         question_auto_answer: str = "off"
                         ) -> dict[str, Any]:
    """Missão guiada em aparelho real (A34): sem edição, perguntas ao vivo."""
    if question_policy != "allow":
        raise disp.DispatchError(
            "missão guiada exige question_policy='allow'")
    if question_auto_answer != "off":
        raise disp.DispatchError(
            "missão guiada não aceita question_auto_answer='bounded'")
    mission_id = _mission_id(item["id"], GUIDED_STAGE, state, queue_dir)
    commands = device_gate.device_commands(worktree)
    classes = device_gate.android_test_classes(worktree)
    build_cmds = build_gate.build_commands(worktree)
    classes_text = ", ".join(classes) if classes else "nenhuma"
    example = (device_gate.device_command(
        worktree, "device-instrumented", classes[0])
        if classes else "(sem classes androidTest na worktree)")
    instructions = (
        f"Item {item['id']} do docs/operations/BACKLOG.md: "
        f"{item['title']}. Critério de aceite do item: "
        f"{item['acceptance'] or 'o do backlog'}.\n\n"
        "Esta é uma MISSÃO GUIADA em aparelho Android real (A34): o "
        "mantenedor está acompanhando pelo painel. Não edite arquivos "
        "do repositório; use somente leitura e os comandos exatos "
        "permitidos de coord_device_gate.py e coord_build_gate.py, além "
        "da ferramenta question.\n\n"
        "Comunicação direta obrigatória: sempre que precisar de decisão "
        "humana, confirmação, observação do aparelho, permissão ou "
        "próximo passo, use a ferramenta question (opções claras e/ou "
        "texto livre) e aguarde a resposta; pode perguntar várias vezes. "
        "Se o aparelho exigir ação física (tocar, conceder permissão), "
        "descreva o que o mantenedor deve fazer e pergunte antes de "
        "prosseguir.\n\n"
        f"Dispositivo (exato): instalar/atualizar APK debug: "
        f"`{commands['install']}`; observar aparelho (screenshot/UI/"
        f"logcat): `{commands['observe']}`; teste instrumentado (exemplo/"
        f"classe disponível): `{example}`. Classes androidTest: "
        f"{classes_text}. Deixe apenas um aparelho conectado.\n\n"
        f"Build permitido se os APKs não existirem: `{build_cmds['apk']}` "
        f"e `{build_cmds['apk-test']}` (ou `{build_cmds['compile']}` / "
        f"`{build_cmds['test']}` se precisar). Não use adb cru, gradlew, "
        "uninstall, pm clear, outro pacote ou variante release.\n\n"
        f"Ao concluir, responda começando com 'RESULTADO {mission_id}' e "
        "relate passos, perguntas/respostas, evidências (caminhos "
        "DEVICE_RESULTS) e resultado."
    )
    mission: dict[str, Any] = {
        "mission_id": mission_id,
        "agent": agent,
        "worktree": worktree,
        "scope": "teste guiado em aparelho real; sem edição de arquivos; "
                 "perguntas ao vivo ao mantenedor",
        "instructions": instructions,
        "task_type": "teste-guiado",
        "paths": list(paths),
        "question_policy": "allow",
        "question_auto_answer": "off",
        "interaction_mode": "guided",
        "execution_profile": "code",
        "permission_profile": "declared",
        "permissions": _guided_permissions(worktree, paths),
        "authorization_reference": f"guiado-{item['id'].lower()}-{cycle_id}",
        "coordinator": {
            "cycle_id": cycle_id,
            "item_id": item["id"],
            "stage": GUIDED_STAGE,
            "step": step,
            "source_mission_id": "",
        },
    }
    if default_model_ref:
        mission["model_ref"] = default_model_ref
        mission["coordinator"]["default_model_ref"] = default_model_ref
    return mission


def _declared_permissions(worktree: str,
                          paths: Sequence[str],
                          question_policy: str = "allow"
                          ) -> list[dict[str, str]]:
    """Escrita só nos paths declarados; deny total primeiro."""
    forbid_question = question_policy == "forbid"
    policy = [
        {"action": "*", "resource": "*", "effect": "deny"},
        *([] if forbid_question else [
            {"action": "question", "resource": "*", "effect": "allow"}]),
        *_build_permission_rules(worktree),
    ]
    for path in paths:
        for action in ("read", "grep", "edit"):
            policy.append({"action": action, "resource": path,
                           "effect": "allow"})
            policy.append({"action": action,
                           "resource": os.path.join(worktree, path),
                           "effect": "allow"})
            policy.append({"action": action,
                           "resource": path.rstrip("/") + "/**",
                           "effect": "allow"})
            policy.append({"action": action,
                           "resource": os.path.join(
                               worktree, path.rstrip("/")) + "/**",
                           "effect": "allow"})
    policy += [
        {"action": "read", "resource": "*.env", "effect": "deny"},
        {"action": "read", "resource": "*.env.*", "effect": "deny"},
        {"action": "external_directory", "resource": "*",
         "effect": "deny"},
    ]
    if forbid_question:
        policy.append({"action": "question", "resource": "*",
                       "effect": "deny"})
    return policy


def _diagnosis_permissions(worktree: str,
                           paths: Sequence[str],
                           question_policy: str = "allow"
                           ) -> list[dict[str, str]]:
    """Diagnóstico: leitura + compilação, sem edit/write nos paths."""
    forbid_question = question_policy == "forbid"
    policy = [
        {"action": "*", "resource": "*", "effect": "deny"},
        *([] if forbid_question else [
            {"action": "question", "resource": "*", "effect": "allow"}]),
        *_build_permission_rules(worktree),
    ]
    for path in paths:
        for action in ("read", "grep"):
            policy.append({"action": action, "resource": path,
                           "effect": "allow"})
            policy.append({"action": action,
                           "resource": os.path.join(worktree, path),
                           "effect": "allow"})
            policy.append({"action": action,
                           "resource": path.rstrip("/") + "/**",
                           "effect": "allow"})
            policy.append({"action": action,
                           "resource": os.path.join(
                               worktree, path.rstrip("/")) + "/**",
                           "effect": "allow"})
    policy += [
        {"action": "read", "resource": "*.env", "effect": "deny"},
        {"action": "read", "resource": "*.env.*", "effect": "deny"},
        {"action": "external_directory", "resource": "*",
         "effect": "deny"},
    ]
    if forbid_question:
        policy.append({"action": "question", "resource": "*",
                       "effect": "deny"})
    return policy


def _escalation(reason: str, *, item: Optional[dict] = None,
                source: Optional[dict] = None) -> dict[str, Any]:
    return {"mode": "coordinator", "action": "escalate",
            "reason": reason,
            "item_id": (item or {}).get("id"),
            "source_mission_id": (source or {}).get("mission_id"),
            "mission": None, "posts": 0, "enqueued": False}


def _mission_id(item_id: str, stage: str, state: dict[str, Any],
                queue_dir: Optional[str]) -> str:
    base = f"MISS-{item_id.replace('-', '')}-{stage.upper()}"
    taken = set(state.get("missions", {}))
    if queue_dir and os.path.isdir(queue_dir):
        try:
            taken.update(m.get("mission_id")
                         for m in disp.load_queue(queue_dir))
        except disp.DispatchError:
            pass
    number = 1
    while f"{base}-{number:03d}" in taken:
        number += 1
    return f"{base}-{number:03d}"


def build_mission(*, item: dict[str, Any], stage: str, agent: str,
                  worktree: str, paths: list[str],
                  source: Optional[dict[str, Any]],
                  result_text: Optional[str], cycle_id: str, step: int,
                  state: dict[str, Any],
                  queue_dir: Optional[str],
                  default_model_ref: Optional[str] = None,
                  question_policy: str = "forbid",
                  question_auto_answer: str = "off",
                  execution_profile: Optional[str] = None
                  ) -> dict[str, Any]:
    if question_policy not in ("allow", "forbid"):
        raise disp.DispatchError(
            "question_policy deve ser 'allow' ou 'forbid'")
    if question_auto_answer not in ("off", "bounded"):
        raise disp.DispatchError(
            "question_auto_answer deve ser 'off' ou 'bounded'")
    if question_auto_answer == "bounded" and question_policy != "allow":
        raise disp.DispatchError(
            "question_auto_answer=bounded exige question_policy='allow'")
    if execution_profile is None:
        execution_profile = _derive_execution_profile(paths, stage)
    if execution_profile not in EXECUTION_PROFILES:
        raise disp.DispatchError(
            "execution_profile deve ser 'docs', 'code' ou 'review'")
    if execution_profile == "docs" and not _docs_only_paths(paths):
        raise disp.DispatchError(
            "execution_profile=docs exige paths somente docs/*.md")
    read_only_profile = (execution_profile in ("docs", "review")
                         or stage == "revisao")
    forbid_question = question_policy == "forbid"
    mission_id = _mission_id(item["id"], stage, state, queue_dir)
    excerpt = (result_text or "").strip()
    if len(excerpt) > 6000:
        excerpt = excerpt[:6000] + "\n[resultado truncado na proposta; " \
            "texto integral no arquivo de resultado]"
    paths_text = ", ".join(paths)
    common = (
        f"Item {item['id']} do docs/operations/BACKLOG.md: "
        f"{item['title']}. Critério de aceite do item: "
        f"{item['acceptance'] or 'o do backlog'}. Escopo fechado: "
        f"somente {paths_text}, leitura por faixa ao redor das "
        "ocorrências relevantes; não explore o repositório, não leia "
        "nem toque nenhum outro arquivo, sem commit, sem push, sem "
        "PR, sem merge, sem schema/TRUST/release. ")
    if stage == "diagnostico":
        if read_only_profile:
            instructions = common + (
                f"Diagnóstico somente leitura ({execution_profile}), "
                "sem BUILD: não execute compilação nem o build gate. "
                "Confirme ou negue o defeito na referência atual com "
                "arquivo e linhas, onde ele nasce, o delta mínimo "
                "sugerido sem aplicar e sobreposição com itens da "
                "mesma família se visível nos paths. Veredito "
                "explícito obrigatório já na primeira linha da resposta, "
                "no formato exato "
                f"'RESULTADO {mission_id} — Defeito confirmado' ou "
                f"'RESULTADO {mission_id} — Defeito não confirmado' "
                "— nunca só no fim, para um corte da resposta não "
                "perder o essencial. Depois detalhe arquivo, linhas e "
                "delta mínimo sugerido.")
            scope = (f"somente leitura; sem BUILD; diagnóstico do "
                     f"{item['id']}")
            profile, permissions = "read_only", None
        else:
            diag_tail = (
                "confirme ou negue o defeito na main atual com arquivo "
                "e linhas, onde ele nasce, o delta mínimo sugerido sem "
                "aplicar e sobreposição com itens da mesma família se "
                "visível nos paths. Veredito explícito obrigatório já "
                "na primeira linha da resposta, no formato exato "
                f"'RESULTADO {mission_id} — Defeito confirmado' ou "
                f"'RESULTADO {mission_id} — Defeito não confirmado' "
                "— nunca só no fim, para um corte da resposta não "
                "perder o essencial. Depois detalhe arquivo, linhas e "
                "delta mínimo sugerido.")
            if _is_android_paths(paths):
                build_cmd = build_gate.build_command(worktree, "compile")
                instructions = common + (
                    f"Diagnóstico com compilação: rode exatamente o "
                    f"comando `{build_cmd}` e " + diag_tail)
                scope = f"compilação; diagnóstico do {item['id']}"
            else:
                instructions = common + (
                    "Diagnóstico de código (paths não-Android, sem "
                    "obrigação de Gradle): " + diag_tail)
                scope = f"diagnóstico do {item['id']}"
            profile = "declared"
            permissions = _diagnosis_permissions(
                worktree, paths, question_policy=question_policy)
    elif stage == "implementacao":
        if read_only_profile:
            instructions = common + (
                f"Perfil de execução {execution_profile}: somente "
                "leitura, sem BUILD; não compile e não edite arquivos. "
                "Registre o delta mínimo/plano de edição a partir do "
                "diagnóstico anterior (abaixo), sem aplicar.\n\n"
                f"Diagnóstico anterior:\n{excerpt}")
            scope = (f"somente leitura; sem BUILD; plano do "
                     f"{item['id']}")
            profile, permissions = "read_only", None
        else:
            instructions = common + (
                "Implementação a partir do diagnóstico anterior (abaixo): "
                "aplique somente o delta mínimo confirmado, nos paths "
                "declarados. Revisão será de outro agente; não se "
                "autorrevise nem aprove o próprio delta.\n\n"
                f"Diagnóstico anterior:\n{excerpt}")
            if _is_android_paths(paths):
                instructions += _android_validation_instructions(worktree)
            scope = f"escrita somente em {paths_text}; sem commit/PR/merge"
            profile = "declared"
            permissions = _declared_permissions(
                worktree, paths, question_policy=question_policy)
    elif stage == "revisao":
        instructions = common + (
            "Revisão independente (autor diferente do revisor): "
            "verifique o delta local contra o critério de aceite e o "
            "resultado anterior (abaixo), critério a critério com "
            "arquivo e linhas. Veredito explícito obrigatório já "
            "na primeira linha da resposta, no formato exato "
            f"'RESULTADO {mission_id} — Veredito: APROVADO', "
            f"'RESULTADO {mission_id} — Veredito: APROVADO COM "
            f"RESSALVAS' ou 'RESULTADO {mission_id} — Veredito: "
            "REPROVADO' — nunca só no fim, para um corte da "
            "resposta não perder o essencial. Depois detalhe "
            "critério a critério, listando TODOS os defeitos como grafo: "
            "cada defeito é um nó com arquivo/linhas e dependências de outros nós, sem aplicar. Não aprove por "
            f"cortesia.\n\nResultado anterior:\n{excerpt}")
        scope = f"somente leitura; revisão independente do {item['id']}"
        profile, permissions = "read_only", None
    else:  # correcao
        if read_only_profile:
            instructions = common + (
                f"Perfil de execução {execution_profile}: somente "
                "leitura, sem BUILD; não compile e não edite arquivos. "
                "Registre o plano de correção do grafo de defeitos da "
                "revisão anterior (abaixo), sem aplicar.\n\n"
                f"Revisão anterior:\n{excerpt}")
            scope = (f"somente leitura; sem BUILD; plano de correção "
                     f"do {item['id']}")
            profile, permissions = "read_only", None
        else:
            instructions = common + (
                "Correção agrupada do grafo de defeitos da revisão anterior (abaixo): "
                "corrija TODOS os defeitos do grafo numa única missão, nos paths "
                "declarados, sem ampliar o delta. Nova revisão será de "
                f"outro agente.\n\nRevisão anterior:\n{excerpt}")
            if _is_android_paths(paths):
                instructions += _android_validation_instructions(worktree)
            scope = f"escrita somente em {paths_text}; correção agrupada"
            profile = "declared"
            permissions = _declared_permissions(
                worktree, paths, question_policy=question_policy)
    if execution_profile == "docs":
        instructions += (
            "\n\nPerfil de execução: docs — sem BUILD; não compile "
            "nem execute o build gate.")
    elif execution_profile == "review":
        instructions += (
            "\n\nPerfil de execução: review — somente leitura; "
            "sem BUILD.")
    if forbid_question:
        instructions += (
            "\n\nPolítica desta missão: question_policy=forbid — não use "
            "a ferramenta question nem faça perguntas; decida com o contexto "
            "e o escopo declarados.")
    if stage == "revisao":
        instructions += (
            f"\n\nAo concluir, a primeira linha da resposta deve "
            f"ser exatamente 'RESULTADO {mission_id} — Veredito: "
            "<APROVADO|APROVADO COM RESSALVAS|REPROVADO>', antes "
            "de qualquer detalhe.")
    elif stage == "diagnostico":
        instructions += (
            f"\n\nAo concluir, a primeira linha da resposta deve "
            f"ser exatamente 'RESULTADO {mission_id} — Defeito "
            "confirmado' ou "
            f"'RESULTADO {mission_id} — Defeito não confirmado', "
            "antes de qualquer detalhe.")
    else:
        instructions += (f"\n\nAo concluir, responda começando com "
                         f"'RESULTADO {mission_id}'.")
    mission: dict[str, Any] = {
        "mission_id": mission_id,
        "agent": agent,
        "worktree": worktree,
        "scope": scope,
        "instructions": instructions,
        "task_type": f"{stage}-produto",
        "paths": paths,
        "question_policy": question_policy,
        "question_auto_answer": question_auto_answer,
        "execution_profile": execution_profile,
        "permission_profile": profile,
        "authorization_reference":
            f"fase3-{item['id'].lower()}-{stage}",
        "coordinator": {
            "cycle_id": cycle_id,
            "item_id": item["id"],
            "stage": stage,
            "step": step,
            "source_mission_id":
                (source or {}).get("mission_id") or "",
        },
    }
    if permissions is not None:
        mission["permissions"] = permissions
    # Nível 2: padrão global só entra quando a missão não tem
    # model_ref próprio; override manual (painel) tem precedência e a
    # rotação automática continua valendo sem padrão configurado.
    if default_model_ref and not mission.get("model_ref"):
        mission["model_ref"] = default_model_ref
        mission["coordinator"]["default_model_ref"] = default_model_ref
    return mission


def _full_paths(item: dict[str, Any], worktree: str) -> list[str]:
    """Paths do backlog que existem inteiros na worktree.

    Dica parcial (``ui/copilot/...``) ou com curinga não vira escopo
    por adivinhação: sem path completo, o coordenador escala.
    """
    paths = []
    for hint in item.get("paths_hint", []):
        hint = hint.strip().strip(",;")
        if not hint or "*" in hint or " " in hint:
            continue
        if os.path.exists(os.path.join(worktree, hint)):
            paths.append(hint)
            continue
        # Dica abreviada do backlog (ui/copilot/Foo.kt): resolve só
        # se o sufixo casar com exatamente um arquivo da worktree.
        matches = []
        for root, dirs, files in os.walk(worktree):
            dirs[:] = [d for d in dirs if d != ".git"]
            for name in files:
                rel = os.path.relpath(os.path.join(root, name), worktree)
                if rel == hint or rel.endswith("/" + hint):
                    matches.append(rel)
        if len(matches) == 1:
            paths.append(matches[0])
    return paths


def _next_cycle_id(item_id: str, state: dict[str, Any]) -> str:
    prefix = f"{item_id}-ciclo-"
    highest = 0
    for record in (state.get("missions") or {}).values():
        cid = str(((record or {}).get("coordinator") or {}).get("cycle_id") or "")
        if cid.startswith(prefix):
            suffix = cid[len(prefix):]
            if suffix.isdigit():
                highest = max(highest, int(suffix))
    return f"{prefix}{highest + 1}"


def _configured_default_model_ref(state_path: str) -> Optional[str]:
    """Lê o padrão global do auto.json (Nível 2), já validado."""
    import coord_dispatcher_auto as auto  # tardio: evita ciclo
    return auto.load_config(state_path).get("default_model_ref")


def propose_next(*, backlog_path: str, state_path: str,
                 queue_dir: Optional[str] = None,
                 results_dir: Optional[str] = None,
                 source_mission_id: Optional[str] = None,
                 item_id: Optional[str] = None,
                 worktree: Optional[str] = None,
                 paths: Optional[list[str]] = None,
                 config_file: Optional[str] = None,
                 seat_worktrees: bool = False,
                 workers: Optional[int] = None,
                 question_auto_answer: str = "off",
                 question_policy: Optional[str] = None,
                 guided: bool = False,
                 execution_profile: Optional[str] = None) -> dict[str, Any]:
    """Propõe a próxima missão da receita; não enfileira nada.

    ``question_policy`` default é ``forbid`` (agente não usa a ferramenta
    ``question``); ``allow`` é opt-in explícito. Com
    ``question_auto_answer=bounded`` e política omitida, vale ``allow``
    (o opt-in da AUTO-12 implica permissão); ``forbid`` explícito com
    ``bounded`` é rejeitado. ``guided=True`` cria a missão guiada em
    aparelho real (A34), sempre com ``question_policy=allow`` e
    ``question_auto_answer=off``.
    """
    if question_auto_answer not in ("off", "bounded"):
        raise disp.DispatchError(
            "question_auto_answer deve ser 'off' ou 'bounded'")
    if guided:
        if question_policy is None:
            question_policy = "allow"
        if question_policy != "allow":
            raise disp.DispatchError(
                "missão guiada exige question_policy='allow'")
        if question_auto_answer != "off":
            raise disp.DispatchError(
                "missão guiada não aceita question_auto_answer='bounded'")
    if question_policy is None:
        question_policy = ("allow" if question_auto_answer == "bounded"
                           else "forbid")
    if question_policy not in ("allow", "forbid"):
        raise disp.DispatchError(
            "question_policy deve ser 'allow' ou 'forbid'")
    if question_auto_answer == "bounded" and question_policy != "allow":
        raise disp.DispatchError(
            "question_auto_answer=bounded exige question_policy='allow'")
    config = load_config(state_path, config_file)
    default_model_ref = _configured_default_model_ref(state_path)
    items = load_backlog(backlog_path)
    state = disp.load_state(state_path)
    source = None

    def escalate(reason: str, *, item: Optional[dict] = None,
                 source: Optional[dict] = None) -> dict[str, Any]:
        if seat_worktrees:
            cid = ((source or {}).get("coordinator") or {}).get("cycle_id")
            if cid:
                try:
                    seat_worktrees_mod.release_cycle_seat(state_path, cid)
                except Exception:
                    pass
        return _escalation(reason, item=item, source=source)
    result_text = None
    if source_mission_id:
        source = state.get("missions", {}).get(source_mission_id)
        if source is None:
            return escalate(
                f"missão {source_mission_id} sem registro no estado; "
                "nada a coordenar sem evidência")
        if source.get("state") in ("UNKNOWN", "CLOSED_UNKNOWN",
                                   "RESULT_NOT_OBSERVED", "RUNNING",
                                   "DISPATCHING"):
            return escalate(
                f"missão {source_mission_id} está "
                f"{source.get('state')}; UNKNOWN nunca é reenviado "
                "nem fechado automaticamente — reconcilie somente "
                "leitura com --status e decida o encerramento",
                source=source)
        if source.get("state") != "COMPLETED":
            return escalate(
                f"missão {source_mission_id} terminou "
                f"{source.get('state')} "
                f"({source.get('block_reason')}); coordenador não "
                "gera próxima missão sobre bloqueio/falha",
                source=source)
        result_text, _ = read_result_text(state_path, source, results_dir)
        if not result_text:
            return escalate(
                f"resultado de {source_mission_id} não encontrado em "
                "arquivo nem no estado; rode --export-results ou "
                "reconcilie antes de coordenar", source=source)
        coordinator = source.get("coordinator") or {}
        item_id = item_id or coordinator.get("item_id")
        if not item_id:
            found = re.search(r"\b(BL-\d+|AUTO-\d+)\b",
                              " ".join(str(source.get(k) or "") for k in
                                       ("mission_id", "instructions",
                                        "scope")))
            item_id = found.group(1) if found else None
        if not item_id:
            return escalate(
                "item do backlog não identificável na missão de "
                "origem; informe --item explicitamente", source=source)
    item = find_item(items, item_id) if item_id else next_ready_item(items)
    if item is None:
        return escalate(
            f"item {item_id!r} fora do backlog ou nenhum item pronto; "
            "reconciliar backlog antes de coordenar", source=source)
    if item["state"] in ("bloqueado", "aguardando-decisão"):
        return escalate(
            f"item {item['id']} está {item['state']} "
            f"({item['dependencies'] or item['decision']}); não vira "
            "missão sem destravar", item=item, source=source)
    decision_blob = _norm(item.get("decision", ""))
    if decision_blob and "so o merge" not in decision_blob and \
            "só o merge" not in item.get("decision", "") and \
            any(word in decision_blob for word in ESCALATION_KEYWORDS):
        return escalate(
            f"item {item['id']} pede decisão do mantenedor "
            f"({item['decision']}); coordenador não decide",
            item=item, source=source)
    worktree = worktree or (source or {}).get("worktree")
    if seat_worktrees:
        source_worktree = (source or {}).get("worktree")
        if source_worktree and os.path.isdir(source_worktree):
            worktree = os.path.abspath(source_worktree)
    if not worktree:
        # docs/operations/BACKLOG.md -> raiz da worktree.
        candidate = os.path.abspath(os.path.join(
            os.path.dirname(os.path.abspath(backlog_path)),
            "..", ".."))
        if os.path.isfile(os.path.join(candidate, disp.KERNEL_REL)):
            worktree = candidate
    if not worktree or not os.path.isdir(worktree):
        return escalate(
            "worktree ausente/inexistente; informe --worktree",
            item=item, source=source)
    paths = paths or (source or {}).get("paths") or \
        _full_paths(item, worktree)
    if not paths and not guided:
        return escalate(
            f"paths do item {item['id']} são parciais/ambíguos no "
            "backlog; informe --paths fechados para não adivinhar "
            "escopo", item=item, source=source)
    if not paths and guided:
        paths = ["android/app/src/androidTest"]
    if guided:
        if source is not None:
            return escalate(
                "missão guiada não encadeia receita a partir de missão "
                "anterior; inicie pelo item do backlog", item=item,
                source=source)
        agent = "A"
        cycle_id = _next_cycle_id(item["id"], state)
        step = 1
        cycle_worktree = worktree
        if seat_worktrees:
            try:
                cycle_worktree = seat_worktrees_mod.allocate_cycle_worktree(
                    repo=worktree, state_path=state_path,
                    cycle_id=cycle_id, workers=workers)
            except seat_worktrees_mod.SeatWorktreeError as exc:
                return escalate(str(exc), item=item, source=source)
        try:
            mission = build_guided_mission(
                item=item, agent=agent, worktree=cycle_worktree,
                paths=list(paths), cycle_id=cycle_id, step=step,
                state=state, queue_dir=queue_dir,
                default_model_ref=default_model_ref,
                question_policy=question_policy,
                question_auto_answer=question_auto_answer)
            disp.validate_mission(dict(mission))
        except (disp.DispatchError, OSError, ValueError) as exc:
            if seat_worktrees:
                try:
                    seat_worktrees_mod.release_cycle_seat(
                        state_path, cycle_id)
                except Exception:
                    pass
            return escalate(str(exc), item=item, source=source)
        proposal_id = hashlib.sha256(json.dumps(
            {"source": source_mission_id, "item": item["id"],
             "stage": GUIDED_STAGE, "guided": True,
             "result_sha256": hashlib.sha256(
                 (result_text or "").encode()).hexdigest()},
            sort_keys=True).encode()).hexdigest()[:16]
        return {"mode": "coordinator", "action": "propose",
                "proposal_id": proposal_id, "item_id": item["id"],
                "stage": GUIDED_STAGE, "agent": agent, "cycle_id": cycle_id,
                "step": step, "source_mission_id": source_mission_id,
                "mission": mission, "posts": 0, "enqueued": False,
                "reason": "proposta guiada gerada; enfileirar exige "
                          "aprovação (--approve-proposal) ou auto_enqueue "
                          "ligado pelo mantenedor"}
    if source is None:
        stage = "diagnostico"
        agent = "A"
        cycle_id = _next_cycle_id(item["id"], state)
        step = 1
    else:
        previous_stage = stage_of(source)
        if previous_stage is None:
            return escalate(
                f"etapa da missão {source_mission_id} não "
                "identificável; receita não anda por adivinhação",
                item=item, source=source)
        coordinator = source.get("coordinator") or {}
        cycle_id = coordinator.get("cycle_id") or f"{item['id']}-ciclo-1"
        step = int(coordinator.get("step") or 1) + 1
        usage = cycle_usage(state, cycle_id)
        if usage["missions"] >= config["max_missions_per_cycle"]:
            return escalate(
                f"teto do ciclo {cycle_id} atingido "
                f"({usage['missions']}/"
                f"{config['max_missions_per_cycle']} missões); "
                "decisão do mantenedor para continuar",
                item=item, source=source)
        if usage["tokens"] >= config["max_tokens_per_cycle"]:
            return escalate(
                f"teto de tokens do ciclo {cycle_id} atingido "
                f"({usage['tokens']:.0f}/"
                f"{config['max_tokens_per_cycle']}); decisão do "
                "mantenedor para continuar", item=item, source=source)
        if previous_stage == "diagnostico":
            confirmed = diagnosis_confirmed(result_text or "")
            if confirmed is False:
                return escalate(
                    "diagnóstico não confirmou o defeito; fechar/"
                    "repriorizar o item é decisão do mantenedor, "
                    "não implementação automática",
                    item=item, source=source)
            if confirmed is None:
                return escalate(
                    "diagnóstico ambíguo (sem 'defeito confirmado/"
                    "não confirmado'); escalando em vez de adivinhar",
                    item=item, source=source)
            stage = "implementacao"
            agent = _other_agent([source.get("agent")])
        elif previous_stage == "revisao":
            verdict = verdict_of(result_text or "")
            if verdict is None:
                return escalate(
                    "revisão sem veredito explícito; escalando em "
                    "vez de interpretar", item=item, source=source)
            if verdict == "aprovado":
                return {
                    "mode": "coordinator", "action": "pronto_para_pr",
                    "reason": "revisão aprovada; publicador da "
                              "Fase 4 (se ligado pelo mantenedor) "
                              "faz commit dos paths declarados, "
                              "push e PR; merge continua só com "
                              "autorização expressa",
                    "item_id": item["id"],
                    "title": f"{item['id']}: {item['title']}",
                    "worktree": worktree,
                    "paths": list(paths),
                    "cycle_id": cycle_id,
                    "source_mission_id": source_mission_id,
                    "mission": None, "posts": 0, "enqueued": False}
            stage = "correcao"
            author = coordinator.get("author_agent")
            agent = author if author and author != source.get("agent") \
                else _other_agent([source.get("agent")])
        else:
            stage = NEXT_STAGE[previous_stage]
            # Revisão: autor diferente do revisor, sempre.
            agent = _other_agent([source.get("agent")])
    cycle_worktree = worktree
    if seat_worktrees and source is None:
        try:
            cycle_worktree = seat_worktrees_mod.allocate_cycle_worktree(
                repo=worktree, state_path=state_path, cycle_id=cycle_id,
                workers=workers)
        except seat_worktrees_mod.SeatWorktreeError as exc:
            return escalate(str(exc), item=item, source=source)
    try:
        mission = build_mission(
            item=item, stage=stage, agent=agent, worktree=cycle_worktree,
            paths=list(paths), source=source, result_text=result_text,
            cycle_id=cycle_id, step=step, state=state, queue_dir=queue_dir,
            default_model_ref=default_model_ref,
            question_policy=question_policy,
            question_auto_answer=question_auto_answer,
            execution_profile=execution_profile)
        if stage in ("implementacao", "correcao"):
            mission["coordinator"]["author_agent"] = agent
        elif source is not None:
            author = (source.get("coordinator") or {}).get("author_agent") \
                or source.get("agent")
            if author:
                mission["coordinator"]["author_agent"] = author
        # Valida com o mesmo validador do despachante: proposta inválida
        # não nasce.
        disp.validate_mission(dict(mission))
    except (disp.DispatchError, OSError, ValueError) as exc:
        if seat_worktrees:
            try:
                seat_worktrees_mod.release_cycle_seat(state_path, cycle_id)
            except Exception:
                pass
        return escalate(str(exc), item=item, source=source)
    proposal_id = hashlib.sha256(json.dumps(
        {"source": source_mission_id, "item": item["id"],
         "stage": stage,
         "result_sha256": hashlib.sha256(
             (result_text or "").encode()).hexdigest()},
        sort_keys=True).encode()).hexdigest()[:16]
    return {"mode": "coordinator", "action": "propose",
            "proposal_id": proposal_id, "item_id": item["id"],
            "stage": stage, "agent": agent, "cycle_id": cycle_id,
            "step": step, "source_mission_id": source_mission_id,
            "mission": mission, "posts": 0, "enqueued": False,
            "reason": "proposta gerada; enfileirar exige aprovação "
                      "(--approve-proposal) ou auto_enqueue ligado "
                      "pelo mantenedor"}


def proposals_dir(state_path: str) -> str:
    state_dir = os.path.dirname(os.path.abspath(state_path))
    if os.path.basename(state_dir) == "dispatcher":
        return os.path.join(os.path.dirname(state_dir), "proposals")
    return os.path.join(state_dir, "proposals")


def write_proposal(state_path: str,
                   proposal: dict[str, Any]) -> Optional[str]:
    if proposal.get("action") not in ("propose", "pronto_para_pr"):
        return None
    directory = proposals_dir(state_path)
    os.makedirs(directory, mode=0o700, exist_ok=True)
    if proposal["action"] == "pronto_para_pr":
        # Fase 4 lê daqui: um arquivo por item/ciclo, idempotente.
        name = (f"pronto-para-pr-{proposal['item_id']}-"
                f"{proposal.get('cycle_id') or 'ciclo'}.json")
    else:
        name = (f"{proposal['mission']['mission_id']}-"
                f"{proposal['proposal_id']}.json")
    path = os.path.join(directory, name)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(proposal, handle, ensure_ascii=False, indent=2,
                  sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    proposal["proposal_file"] = path
    return path


@contextlib.contextmanager
def _queue_lock(queue_dir: str):
    os.makedirs(queue_dir, mode=0o700, exist_ok=True)
    parent = os.path.dirname(os.path.abspath(queue_dir))
    os.makedirs(parent, mode=0o700, exist_ok=True)
    lock_path = os.path.join(parent, ".queue-enqueue.lock")
    fd = os.open(lock_path, os.O_WRONLY | os.O_CREAT, 0o600)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX)
        yield
    finally:
        fcntl.flock(fd, fcntl.LOCK_UN)
        os.close(fd)


def _enqueue_mission_unlocked(mission: dict[str, Any], *, queue_dir: str,
                              state_path: str) -> str:
    """Enfileira com o lock de fila já tomado pelo chamador."""
    import coord_dispatcher_auto as auto  # tardio: evita ciclo
    import coord_dispatcher_shadow as shadow

    if os.path.exists(shadow.paused_path(state_path)):
        raise disp.DispatchError(
            "arquivo PAUSED presente (kill switch); nada enfileirado")
    config = auto.load_config(state_path)
    if not config["enabled"]:
        raise disp.DispatchError(
            "Fase 2 desligada (auto.json ausente ou enabled=false); "
            "nada enfileirado sem a fila autônoma ligada")
    usage = auto.daily_usage(disp.load_state(state_path))
    blocked = auto.budget_block(config, usage)
    if blocked:
        raise disp.DispatchError(
            f"orçamento diário da Fase 2: {blocked}; nada enfileirado")
    disp.validate_mission(dict(mission))
    state = disp.load_state(state_path)
    if mission["mission_id"] in state.get("missions", {}):
        raise disp.DispatchError(
            f"missão {mission['mission_id']} já registrada no estado; "
            "sem duplicar")
    existing = [name for name in os.listdir(queue_dir)
                if name.endswith(".json")]
    for name in existing:
        try:
            with open(os.path.join(queue_dir, name),
                      encoding="utf-8") as handle:
                queued = json.load(handle)
        except (OSError, ValueError):
            continue
        if queued.get("mission_id") == mission["mission_id"]:
            raise disp.DispatchError(
                f"missão {mission['mission_id']} já está na fila "
                f"({name}); sem duplicar")
    numbers = [int(m.group(1)) for name in existing
               if (m := re.match(r"(\d+)", name))]
    filename = f"{(max(numbers) + 1) if numbers else 1:03d}.json"
    path = os.path.join(queue_dir, filename)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as handle:
        json.dump(mission, handle, ensure_ascii=False, indent=2,
                  sort_keys=True)
        handle.write("\n")
        handle.flush()
        os.fsync(handle.fileno())
    os.replace(tmp, path)
    return path


def enqueue_mission(mission: dict[str, Any], *, queue_dir: str,
                    state_path: str) -> str:
    """Enfileira respeitando kill switch, orçamento e lock de fila."""
    with _queue_lock(queue_dir):
        return _enqueue_mission_unlocked(
            mission, queue_dir=queue_dir, state_path=state_path)


def approve_proposal(proposal_file: str, *, queue_dir: str,
                     state_path: str,
                     queue_locked: bool = False) -> dict[str, Any]:
    with open(proposal_file, encoding="utf-8") as handle:
        proposal = json.load(handle)
    if proposal.get("action") != "propose" or \
            not isinstance(proposal.get("mission"), dict):
        raise disp.DispatchError(
            "arquivo não é uma proposta enfileirável do coordenador")
    if queue_locked:
        path = _enqueue_mission_unlocked(
            proposal["mission"], queue_dir=queue_dir,
            state_path=state_path)
    else:
        path = enqueue_mission(proposal["mission"], queue_dir=queue_dir,
                               state_path=state_path)
    return {"mode": "coordinator", "action": "enqueued",
            "mission_id": proposal["mission"]["mission_id"],
            "queue_file": path, "posts": 0, "enqueued": True}

def _explain_paths(value: Any) -> list[str]:
    paths = []
    for item in (value or [])[:50] if isinstance(value, list) else []:
        text = str(item or "").strip()
        if not text:
            continue
        paths.append(text if not os.path.isabs(text)
                     else "<caminho-absoluto>")
    return paths


def explain_state(state_path: Optional[str] = None, *,
                  state_dir: Optional[str] = None,
                  backlog_path: Optional[str] = None,
                  queue_dir: Optional[str] = None,
                  results_dir: Optional[str] = None) -> dict[str, Any]:
    """Explica o estado do coordenador para o mentor, somente leitura.

    Não cria diretório, não toma lock de escrita, não enfileira, não
    chama LLM/rede e não altera estado/config. Devolve fatos verificáveis
    (propostas, por que existem, o que ainda exige decisão humana,
    missões ativas/fila e uso dos ciclos). Caminhos absolutos do host não
    entram no payload.
    """
    if state_path is None:
        if state_dir is None:
            state_dir = os.environ.get("BETTER_TALKER_STATE_DIR") or (
                os.path.join(os.path.expanduser("~"), ".local", "state",
                             "better-talker"))
        state_path = os.path.join(str(state_dir), "dispatcher",
                                  "state.json")
    raw_state_path = os.path.abspath(os.path.expanduser(str(state_path)))
    if os.path.isdir(raw_state_path) or (
            not raw_state_path.endswith(".json")
            and not os.path.exists(raw_state_path)
            and os.path.isdir(os.path.join(raw_state_path, "dispatcher"))):
        if os.path.basename(raw_state_path) == "dispatcher":
            raw_state_path = os.path.join(raw_state_path, "state.json")
        else:
            raw_state_path = os.path.join(raw_state_path, "dispatcher",
                                          "state.json")
    state_path = raw_state_path
    dispatcher_dir = os.path.dirname(state_path)
    root = (os.path.dirname(dispatcher_dir)
            if os.path.basename(dispatcher_dir) == "dispatcher"
            else dispatcher_dir)
    proposals_directory = os.path.join(root, "proposals")
    queue_directory = (os.path.abspath(str(queue_dir)) if queue_dir
                       else os.path.join(root, "queue"))
    paused = (os.path.exists(os.path.join(root, "PAUSED"))
              or os.path.exists(os.path.join(dispatcher_dir, "PAUSED")))

    state_error = None
    try:
        state = disp.load_state(state_path)
    except Exception as exc:
        state = {"missions": {}, "evaluations": []}
        state_error = str(exc)
    config_error = None
    try:
        config = load_config(state_path)
    except Exception as exc:
        config = {
            "auto_enqueue": False,
            "max_missions_per_cycle": DEFAULT_MAX_MISSIONS_PER_CYCLE,
            "max_tokens_per_cycle": DEFAULT_MAX_TOKENS_PER_CYCLE,
            "config_present": False,
        }
        config_error = str(exc)

    queued: list[dict[str, Any]] = []
    queued_ids: dict[str, str] = {}
    if os.path.isdir(queue_directory):
        try:
            names = sorted(os.listdir(queue_directory))
        except OSError:
            names = []
        for name in names:
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(queue_directory, name),
                          encoding="utf-8") as handle:
                    data = json.load(handle)
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            mid = str(data.get("mission_id") or "")
            meta = data.get("coordinator") if isinstance(
                data.get("coordinator"), dict) else {}
            entry = {
                "file": name,
                "mission_id": mid,
                "agent": data.get("agent"),
                "item_id": str(meta.get("item_id") or ""),
                "stage": str(meta.get("stage") or data.get("task_type")
                             or ""),
            }
            queued.append(entry)
            if mid:
                queued_ids[mid] = name

    missions = state.get("missions") or {}
    if not isinstance(missions, dict):
        missions = {}
    active_missions: list[dict[str, Any]] = []
    for mid in sorted(missions):
        record = missions.get(mid)
        if not isinstance(record, dict):
            continue
        if record.get("state") not in disp.ACTIVE_STATES:
            continue
        meta = record.get("coordinator") if isinstance(
            record.get("coordinator"), dict) else {}
        active_missions.append({
            "mission_id": str(record.get("mission_id") or mid),
            "state": record.get("state"),
            "agent": record.get("agent"),
            "item_id": str(meta.get("item_id") or ""),
            "stage": str(meta.get("stage") or record.get("task_type") or ""),
            "cycle_id": str(meta.get("cycle_id") or ""),
            "attempt": record.get("attempt"),
        })

    proposals: list[dict[str, Any]] = []
    seen_proposal_missions: set[str] = set()
    proposal_files: list[str] = []
    if os.path.isdir(proposals_directory):
        try:
            proposal_names = sorted(os.listdir(proposals_directory))
        except OSError:
            proposal_names = []
        for name in proposal_names:
            if not name.endswith(".json"):
                continue
            try:
                with open(os.path.join(proposals_directory, name),
                          encoding="utf-8") as handle:
                    proposal = json.load(handle)
            except (OSError, ValueError):
                continue
            if not isinstance(proposal, dict):
                continue
            action = proposal.get("action")
            if action not in ("propose", "pronto_para_pr"):
                continue
            proposal_files.append(name)
            if action == "pronto_para_pr":
                item_id = str(proposal.get("item_id") or "")
                cycle_id = str(proposal.get("cycle_id") or "")
                why = (
                    f"Revisão aprovada para o item {item_id or '—'}"
                    + (f" (ciclo {cycle_id})" if cycle_id else "")
                    + "; o coordenador registrou pronto_para_pr em vez de "
                    "abrir PR/mergear sozinho.")
                proposals.append({
                    "file": name,
                    "action": action,
                    "status": "ready_for_pr",
                    "mission_id": "",
                    "item_id": item_id,
                    "stage": "revisao",
                    "agent": "",
                    "cycle_id": cycle_id,
                    "source_mission_id": str(
                        proposal.get("source_mission_id") or ""),
                    "reason": str(proposal.get("reason") or ""),
                    "why": why,
                    "human_decision": (
                        "Decidir publicação/PR e merge com autorização "
                        "expressa; nada foi aberto ou mergeado."),
                })
                continue
            mission = proposal.get("mission")
            if not isinstance(mission, dict):
                continue
            mid = str(mission.get("mission_id") or "")
            meta = mission.get("coordinator") if isinstance(
                mission.get("coordinator"), dict) else {}
            item_id = str(meta.get("item_id") or mission.get("item_id")
                          or proposal.get("item_id") or "")
            stage = str(meta.get("stage") or mission.get("task_type")
                        or proposal.get("stage") or "")
            cycle_id = str(meta.get("cycle_id")
                           or proposal.get("cycle_id") or "")
            source_id = str(meta.get("source_mission_id")
                            or proposal.get("source_mission_id") or "")
            if mid and mid in missions:
                status = "already_registered"
                human = "Nenhuma: a missão já está registrada no estado."
            elif mid and mid in queued_ids:
                status = "queued"
                human = "Nenhuma: a missão já está na fila."
            elif mid and mid in seen_proposal_missions:
                status = "duplicate_proposal"
                human = ("Nenhuma: já existe outra proposta para esta "
                         "missão; deduplicar.")
            else:
                status = "pending_approval"
                human = ("Aprovar e enfileirar exige clique humano "
                         "(ou ignorar/rejeitar); o coordenador não "
                         "enfileira sozinho.")
                if mid:
                    seen_proposal_missions.add(mid)
            if source_id:
                why = (
                    f"Proposta gerada pelo coordenador a partir da missão "
                    f"{source_id} (etapa {stage or '—'}"
                    + (f", ciclo {cycle_id}" if cycle_id else "")
                    + "); o coordenador só propõe a próxima etapa da "
                    "receita e não enfileira sem aprovação.")
            else:
                why = (
                    f"Proposta gerada pelo coordenador para o item "
                    f"{item_id or '—'} (etapa {stage or '—'}"
                    + (f", ciclo {cycle_id}" if cycle_id else "")
                    + "); o coordenador só propõe e não enfileira sem "
                    "aprovação.")
            proposals.append({
                "file": name,
                "action": action,
                "status": status,
                "mission_id": mid,
                "item_id": item_id,
                "stage": stage,
                "agent": str(mission.get("agent") or ""),
                "cycle_id": cycle_id,
                "source_mission_id": source_id,
                "paths": _explain_paths(mission.get("paths")),
                "risk": str(mission.get("risk") or ""),
                "reason": str(proposal.get("reason") or ""),
                "why": why,
                "human_decision": human,
            })

    cycle_ids: set[str] = set()
    for record in missions.values():
        if isinstance(record, dict):
            meta = record.get("coordinator") if isinstance(
                record.get("coordinator"), dict) else {}
            if meta.get("cycle_id"):
                cycle_ids.add(str(meta["cycle_id"]))
    for proposal in proposals:
        if proposal.get("cycle_id"):
            cycle_ids.add(str(proposal["cycle_id"]))
    cycles = []
    for cid in sorted(cycle_ids):
        usage = cycle_usage(state, cid)
        cycles.append({
            "cycle_id": cid,
            "missions": int(usage.get("missions") or 0),
            "tokens": float(usage.get("tokens") or 0),
            "max_missions": config.get("max_missions_per_cycle"),
            "max_tokens": config.get("max_tokens_per_cycle"),
            "missions_exhausted": int(usage.get("missions") or 0) >=
            int(config.get("max_missions_per_cycle") or 0),
            "tokens_exhausted": float(usage.get("tokens") or 0) >=
            float(config.get("max_tokens_per_cycle") or 0),
        })

    pending = [item for item in proposals
               if item.get("status") == "pending_approval"]
    ready = [item for item in proposals
             if item.get("status") == "ready_for_pr"]
    explanation: list[str] = []
    if state_error:
        explanation.append(
            f"Estado do despachante ilegível: {state_error}")
    if config_error:
        explanation.append(
            f"Configuração do coordenador ilegível: {config_error}")
    if config.get("auto_enqueue"):
        explanation.append(
            "coordinator.json está com auto_enqueue=true; ainda assim "
            "propostas novas deste estado não foram enfileiradas por "
            "explain_state.")
    else:
        explanation.append(
            "O coordenador opera em modo proposta aprovada "
            "(auto_enqueue desligado): gerar proposta não enfileira; "
            "enfileirar exige aprovação humana.")
    if paused:
        explanation.append(
            "PAUSED presente: a fila está pausada e nenhuma missão nova "
            "inicia até retomar.")
    if active_missions:
        ids = ", ".join(item["mission_id"]
                        for item in active_missions[:5])
        explanation.append(
            f"Há {len(active_missions)} missão(ões) ativa(s): {ids}.")
    queued_pending = [item for item in queued
                      if item.get("mission_id") not in missions]
    if queued_pending:
        explanation.append(
            f"Há {len(queued_pending)} missão(ões) na fila aguardando "
            "despacho.")
    for item in pending:
        explanation.append(
            f"Proposta {item['file']} ({item['mission_id'] or 'sem id'}): "
            f"{item['why']} Decisão humana: {item['human_decision']}")
    for item in ready:
        explanation.append(
            f"Registro {item['file']}: {item['why']} Decisão humana: "
            f"{item['human_decision']}")
    if not pending and not ready:
        explanation.append(
            "Nenhuma proposta aguardando decisão do coordenador agora.")

    return {
        "ok": True,
        "mode": "coordinator_explain_state",
        "read_only": True,
        "autonomy": False,
        "paused": paused,
        "config": {
            "config_present": bool(config.get("config_present")),
            "auto_enqueue": bool(config.get("auto_enqueue")),
            "max_missions_per_cycle": config.get("max_missions_per_cycle"),
            "max_tokens_per_cycle": config.get("max_tokens_per_cycle"),
            "error": config_error,
        },
        "counts": {
            "missions": len(missions),
            "active_missions": len(active_missions),
            "queued": len(queued),
            "queued_pending": sum(
                1 for item in queued
                if item.get("mission_id") not in missions),
            "proposals": len(proposal_files),
            "pending_proposals": len(pending),
            "ready_for_pr": len(ready),
        },
        "active_missions": active_missions,
        "proposals": proposals,
        "cycles": cycles,
        "explanation": explanation,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Coordenador da Fase 3: propõe a próxima missão "
                    "da receita a partir do resultado anterior; "
                    "enfileirar exige aprovação")
    parser.add_argument("--backlog", required=True,
                        help="docs/operations/BACKLOG.md da worktree")
    parser.add_argument("--state", default=disp.DEFAULT_STATE)
    parser.add_argument("--queue-dir", default=disp.DEFAULT_QUEUE)
    parser.add_argument("--results-dir",
                        help="diretório results/ (default: ao lado "
                             "de dispatcher/)")
    parser.add_argument("--config",
                        help="coordinator.json (default: ao lado do "
                             "estado); ausente = só proposta aprovada")
    parser.add_argument("--source-mission-id",
                        help="missão concluída que gera a próxima")
    parser.add_argument("--item", help="item do backlog (BL-xxx)")
    parser.add_argument("--worktree",
                        help="worktree da missão proposta")
    parser.add_argument("--seat-worktrees", action="store_true",
                        help="AUTO-11: novo ciclo nasce na worktree "
                             "do assento (pool worker-1..N)")
    parser.add_argument("--workers", type=int, default=None,
                        help="número de assentos do pool (default: "
                             "workers do auto.json ou 1)")
    parser.add_argument("--paths", nargs="+",
                        help="paths fechados da missão proposta")
    parser.add_argument("--approve-proposal", metavar="ARQUIVO",
                        help="aprova e enfileira uma proposta gerada")
    parser.add_argument("--auto-enqueue", action="store_true",
                        help="enfileira a proposta gerada; exige "
                             "coordinator.json com auto_enqueue=true")
    parser.add_argument("--guided", action="store_true",
                        help="cria missão guiada em aparelho real (A34) "
                             "com perguntas ao vivo (question_policy="
                             "allow, question_auto_answer=off)")
    parser.add_argument("--question-policy",
                        choices=("allow", "forbid"), default=None,
                        help="política de perguntas da missão proposta "
                             "(default forbid; allow exige opt-in "
                             "explícito; omitida com "
                             "--question-auto-answer bounded implica "
                             "allow)")
    parser.add_argument("--question-auto-answer",
                        choices=("off", "bounded"), default="off",
                        help="AUTO-12: opt-in de resposta automática "
                             "limitada para a missão proposta "
                             "(default off; exige question_policy=allow "
                             "ou política omitida)")
    parser.add_argument("--execution-profile",
                        choices=EXECUTION_PROFILES, default=None,
                        help="perfil de execução derivado dos paths "
                             "(docs/code/review; default derivado)")
    args = parser.parse_args(argv)
    try:
        if args.approve_proposal:
            result = approve_proposal(
                args.approve_proposal, queue_dir=args.queue_dir,
                state_path=args.state)
        else:
            result = propose_next(
                backlog_path=args.backlog, state_path=args.state,
                queue_dir=args.queue_dir, results_dir=args.results_dir,
                source_mission_id=args.source_mission_id,
                item_id=args.item, worktree=args.worktree,
                paths=args.paths, config_file=args.config,
                seat_worktrees=args.seat_worktrees,
                workers=args.workers,
                question_auto_answer=args.question_auto_answer,
                question_policy=args.question_policy,
                guided=args.guided,
                execution_profile=args.execution_profile)
            write_proposal(args.state, result)
            if args.auto_enqueue:
                config = load_config(args.state, args.config)
                if not config["auto_enqueue"]:
                    raise disp.DispatchError(
                        "auto_enqueue desligado (coordinator.json "
                        "ausente ou false); proposta gravada, nada "
                        "enfileirado — ligar é decisão do mantenedor")
                if result.get("action") == "propose":
                    path = enqueue_mission(
                        result["mission"], queue_dir=args.queue_dir,
                        state_path=args.state)
                    result["action"] = "enqueued"
                    result["enqueued"] = True
                    result["queue_file"] = path
    except (disp.DispatchError, OSError, ValueError) as exc:
        print(json.dumps({"mode": "coordinator", "blocked": True,
                          "posts": 0, "reason": str(exc)},
                         ensure_ascii=False))
        return 2
    print(json.dumps(result, ensure_ascii=False, indent=2,
                     sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

package com.bettertalker.app.data.copilot

/**
 * BETA-TRUST/P16 — representação canônica do conteúdo de uma mensagem.
 *
 * O contrato de proveniência é gravado sobre o texto efetivamente utilizável
 * do card (extraído de `<texto-do-card>`), não sobre o envelope textual
 * completo do payload. Copiar/inserir/revisar devem comparar a mesma
 * representação — sem afrouxar hash, identidade, nota, escopo ou alvo.
 */
fun Map<String, String>.contentForProvenance(): String =
    extractCardText(this["text"].orEmpty()) ?: this["text"].orEmpty()

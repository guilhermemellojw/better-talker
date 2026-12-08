# COORD-TRANSPORT/P10.3 — ponte mínima verificável

**Baseline:** `main` `de3f8f48…`. Branch exclusiva `feat/coord-transport-bridge`. Transporte real desativado; nenhum POST/prompt real, ativação ASSISTED/DELEGATED, permissão operacional, LLM pago, merge, deploy ou alteração Android.

## Checkpoints/contratos recuperados
- P10.1 (`#92`, instrumentation release) e P10.2 (`#93`, cancelada inelegível) da trilha beta, preservados.
- Contratos de comunicação `#64`/`.opencode/COMMUNICATION.md`: `MissionEnvelope`, `TargetIdentity`, `Authorization`, `PreparedRequest`, `TransportReceipt`, `OperationObservation`, `MissionReport`, `DisabledRealTransport`, `SimulatedTransport`, estados e `UNKNOWN` sem reenvio.
- Ledger 1.1 `#80` + P14B `#82`/`#81`: `register_signed_proposed`, `authorize_signed`, `reserve_dispatch_signed`, `assert_dispatchable`, `record_dispatch_evidence`, `recover_stale_dispatching`, `reconcile_signed`, autoridade #77.

## Delta mínimo
`.opencode/scripts/coord_transport_bridge.py`: `SupervisedTransportBridge` com `claim()` (registro durável, autorização assinada, reserva/lease atômico, `assert_dispatchable` imediatamente antes do envio), `transmit()` (uma única tentativa, receipt validado, falha pós-transmissão → `UNKNOWN`, sem reenvio), `observe()` (sem transmissão; relatório associado à missão/operação antes da reconciliação). Nenhuma nova arquitetura de comunicação.

## Testes
`test_coord_transport_bridge.py` 6/6, host-only com `unshare -rn`: sucesso + relatório associado, timeout sem reenvio, restart sem reclaim/reenvio, destinatário inválido, transporte real desativado e relatório divergente. Recorte complementar de 199 testes (comunicação/ledger/autoridade/P14B/ponte/supervisor) OK. A suíte integral local tem 52 erros em `test_coord_trust_crossuid.py` por requisito de UID/ambiente do host — não relacionado a este delta; a CI do workflow coord-python é a fonte authoritative.

## Falta para o primeiro piloto real
1. Ambiente de execução com UID separado do serviço protegido e trust store/chaves inacessíveis aos agentes.
2. Envelope de autorização humana assinada efetiva (certificado/allowlist/digest), não `SyntheticSigner`.
3. Adaptador de transporte real revisado e explicitamente habilitado por autorização; hoje `DisabledRealTransport` falha fechado.
4. Verificação viva da identidade da sessão OpenCode (instância, projeto, location, sessão) contra o alvo autorizado.
5. Política de revogação distribuída e expiração operacional do lease/receipt.
6. Relatório autenticado do agente, associado à missão e vinculado ao receipt/lease.
7. Autorização expressa do mantenedor para envio supervisionado e execução física (A34/ADB); nenhuma foi presumida aqui.

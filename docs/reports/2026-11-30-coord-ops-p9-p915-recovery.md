# COORD-OPS/P9.15 — recuperação do piloto sintético (delta corretivo)

**Baseline:** `450b53ac9706384eb87e320bfd73ba885dcf60c8` (PR #105).
**Run failure:** `46396211390`, attempt 1. **Parecer:** B/P9.14
(`issuecomment-7275156308`). Nenhum dispatch, merge, deploy, POST real, LLM
pago, alteração Android ou modificação da ponte real de A. Sem repetir 754
testes nem 106/106.

## Causas exatas e correções mínimas

| ID | Causa observada | Correção |
|---|---|---|
| **F1** | As cinco probes encerraram com `RuntimeError("probe de identidade falhou")` — único gatilho é `returncode != 0`. Diferente do serviço e do signer, `Probe` rodava `setpriv` sob UIDs efêmeros **sem** o `/etc/passwd`/`/etc/group` sintéticos exigidos pelo NSS (o harness certificado usa esse padrão nas probes G). | `Probe` agora roda em `unshare -m` com bind dos arquivos de identidade de todos os papéis; `stderr` passa a ser capturado. Arquivos gravados no `work_root`, nunca no host. |
| **F2** | `UnsafeReconciliation` / `RECONCILIATION_NOT_YET_VALID: atestação ainda não válida`: o driver assinava `issued_at` com seu próprio relógio, enquanto o ledger amostrava `now` antes; além disso `_report()` usava `completed_at = now + 1 min`, violando `completed_at <= issued_at`. | `terminal_now` ancorado no `assert` de cada missão (após o despacho, antes da reconciliação) e reutilizado em `completed_at` e `issued_at`. Autorização cacheada por `mission_id` — regenerá-la mudava o digest e o ledger recusava a reserva. |
| **F3** | A reserva da primeira missão não foi liberada porque a reconciliação falhou (cascata de F2); a duplicidade deixava a reserva seguinte ocupada. | Com F2 corrigido, `reconcile_signed` encerra `COMPLETED` e remove a reserva. Cenários que não reconciliam (H5/H7/H8/H9/H10) agora fecham por reconciliação assinada `FAILED` com atestação válida — sem release artificial de UNKNOWN e sem alterar o ledger. |
| **F4** | Toda `OSError` em `/proc/*/environ` virava `UNAVAILABLE`, inclusive threads de kernel e processos externos. | A varredura agora distingue relevância: marcadores no `environ`, `cmdline` que referencia o piloto e descendência de processos marcados. Somente relevantes ilegíveis ⇒ `UNAVAILABLE`. Evidência adicional: `relevant_unreadable_pids`. |

**Divergência de contagem (B 93 × E 133):** o artifact `p9-external-verify.json.sanitized` do run `46396211390` registra `enumerated=173` e `unreadable_pids=133` (107 com PID < 300, 26 com PID ≥ 300). Não foi possível reproduzir o número 93 a partir do artifact; o novo campo `relevant_unreadable_pids` remove a ambiguidade entre "ilegível" e "relevante e ilegível".

**Pré-condição de chave (F1):** `key.executor_denied` e `key.signer_readable` continuam sendo medidos pelas probes sobre os mesmos paths; a correção de NSS é o que permite observar UIDs/GIDs distintos e tornar `signer_separate` observável.

## Evidência fail-first (antes → depois)

- Antes: `0/4` — probe sem NSS; digest divergente; `completed_at` no futuro; scan sem relevância.
- Depois: `5/5` — incluindo `ledger real: H3/H3b e negativos PASS :: OVERALL BLOCKED EXEC PASS`.
- Teste F4 dedicado: `3/3` (kernel/externo ilegível ⇒ `OBSERVED`; piloto ilegível ⇒ `UNAVAILABLE`; descendente de sobrevivente ⇒ `UNAVAILABLE`).
- `test_coord_ops_p9_pilot`: **23/23 OK**.
- Classificador P9.11: **19/19 OK** (formato de evidência preservado).

Com o serviço e o ledger reais em processo:

```text
OVERALL BLOCKED EXEC PASS
H3 PASS  9 passos concluídos; próxima missão PROPOSED
H3b PASS papéis separados; ações proibidas recusadas
H4..H10 PASS
H11/H12-real/H13/H15 BLOCKED  (contrato preservado)
```

`COMPLETED` foi observado seguido de próxima missão `PROPOSED`, sem despacho
implícito. Nenhuma reserva UNKNOWN foi liberada artificialmente.

## Handoff

Novo SHA publicado neste branch; CI registrado no comentário externo a B.
Nova janela exige recertificação de B e **nova autorização humana explícita**.

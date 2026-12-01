# MENTOR-EFFICIENCY/P2 — Antes/Depois

## Esclarecimento do 0/2 do P1
- O P1 comparou a estratégia produtiva atual (RollingSummary derivado do histórico de chat) com uma estratégia seletiva que injetava DecisionRecords elegíveis.
- As 2 decisões relevantes existiam como DecisionRecord no domínio, mas **não estavam nos turnos de chat** e **não eram consultadas/injetadas pelo caminho produtivo**.
- Portanto, 0/2 no braço 'atual' reflete um **gap produtivo real** (DecisionMemory elegível não integrado ao prompt), não apenas artefato de benchmark. O benchmark modelou o comportamento produtivo fielmente.
- `DecisionRecord.isEligibleForPromptMemory()` existe no domínio, mas o código declarava que não integrava prompts nesta fase.

## Comparativo antes/depois
| Cenário | total | tokens~ | system | user | memory | decisionMemory | sources | history | relevantes | removida | vazamento nota/seção | factual | pedagógico |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| antes (produtivo atual) | 11851 | 2963 | 8342 | 3507 | 199 | 0 | 2186 | 1360 | 0/2 | false | false/false | true | true |
| depois (P2 seletivo) | 12123 | 3031 | 8614 | 3507 | 199 | 270 | 2186 | 1360 | 2/2 | false | false/false | true | true |

## Delta
- Delta total: 272 chars (~68 tokens proxy).
- Recuperação de decisões relevantes: 0/2 -> 2/2.
- Isolamento/removidas/factual/pedagógico preservados: true.

## Block metrics (depois)
```
promptMetrics total=12121 estTokens~=3031 system=8614 user=3507 blockText=960 decisionMemory=270 history=1360 memory=199 noteLens=414 sources=2186
```

## Limitações
- `chars/4` é proxy; não é consumo real do provedor/modelo.
- Não mede qualidade semântica de LLM.
- O incremento adiciona contexto pequeno e elegível; não trunca instruções essenciais nem altera elegibilidade.

## Reprodução
```bash
cd /tmp/opencode/bt-mentor-p2/android
./gradlew :app:testPublicAppDebugUnitTest --tests com.bettertalker.app.data.copilot.DecisionPromptMemoryTest --tests com.bettertalker.app.data.copilot.PromptBlockMetricsTest --tests com.bettertalker.app.data.copilot.MentorContextEfficiencyP2BenchmarkTest
```

## Restrições respeitadas
- Sem APIs pagas, credenciais reais, ADB, merge ou release.
- Sem modificar regras de elegibilidade (`isEligibleForPromptMemory` inalterado).
- Sem truncar instruções essenciais do Mentor.
- Instruções obrigatórias do Mentor, fundamentação factual, isolamento nota/seção, exclusão de removidas, autoria/consentimento preservados.
- Incremento produtivo é aditivo e fail-open (leitura de DecisionMemory falha => prompt segue sem bloco seletivo).

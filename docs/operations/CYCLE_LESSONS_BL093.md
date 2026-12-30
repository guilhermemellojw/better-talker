# Lições do ciclo BL-093 — 29/12/2026

Ciclo: parcial cancelada nunca elegível. Diagnóstico confirmou o
defeito; implementação mínima; revisão independente reprovou duas
vezes com defeitos reais; correção final aprovada na revisão 008.
Registro para calibrar a automação, não para culpar modelo ou pessoa.

## O que a revisão pegou (autor ≠ revisor funcionou)

1. Teste não compilava (`fn` em vez de `fun`) e a prova negativa era
   tautológica: instanciava `DeliveryProvenance(rejected=true)` direto,
   sem exercitar o caminho de produção. Passaria sem a correção.
2. Prova negativa frágil: exercitava só a função pura, sem depender da
   construção real de `persistCancelledTurn`. Correção: fábrica pura
   `cancelledPartialProvenance` compartilhada entre produção e teste.
3. Import faltante da fábrica nova no `CopilotViewModel.kt`
   (`Unresolved reference`). Revisão por leitura pegou antes do CI.

## Atritos de operação observados

- **Gratuitos limitando com zero tokens**: diagnóstico e três revisões
  pausaram em `MODEL_LIMITED` (teto de 3 tentativas, interrupção por
  limite). A rotação por menor uso empurrou a fila para modelos
  `openrouter/*` nunca testados, enquanto os do OpenCode Go ficaram
  fora de uso. Registrado como AUTO-9 (rotação ponderada por sucesso).
- **Sem retomada de `MODEL_LIMITED`**: cada pausa exigiu gerar missão
  nova manualmente (diagnóstico 002, revisões 002–004, correções
  002–003). Registrado como AUTO-7.
- **Teto pago zero travou o ciclo**: com `max_paid_cost_per_day=0`, a
  escalação por avaliação não tinha para onde ir. Ao elevar para
  US$ 0,50, a revisão rodou no `opencode-go/deepseek-v4.1-flash#high`
  de primeira, com custo registrado zero (franquia da assinatura).
  DeepSeek Flash é a opção paga de baixo custo da D-014 e provou em
  campo: revisão 004, 005, 006, 007, 008 e correções 003, 004, 005,
  todas tentativa 1.
- **Pedido exato de modelo sem variante travou**: missão com
  `model_ref=opencode-go/deepseek-v4.1-flash` pausou por
  cooldown/exclusão do modelo base. Sem modelo fixo, a escalação por
  avaliação escolheu a variante certa sozinha.
- **Tetos contando missão limitada**: teto do ciclo (10 → 16 → 20),
  teto diário de missões (14 → 20) e teto de tokens do ciclo/dia
  (500 mil → 800/700 mil) estouraram contando missões que só
  limitaram com zero tokens. Calibrar: missão `MODEL_LIMITED` sem
  tokens não deveria consumir o mesmo orçamento de missão útil, ou os
  tetos precisam nascer maiores. Decisão do mantenedor no desenho da
  Fase 5.
- **Resultado truncado**: resultados de revisão/correção cortaram no
  meio (revisão 004 com 1.171 bytes; revisão 006 antes das ressalvas).
  O veredito na primeira linha salvou a leitura, mas o detalhe do
  defeito se perdeu uma vez e exigiu revisão nova. Missão deve pedir
  veredito + defeitos primeiro, detalhe depois.
- **Detector de repetição**: levantado pelo mantenedor; modelo em loop
  de texto repetido não tem detector hoje. Registrado como AUTO-8.

## Calibrações propostas para a Fase 5

- AUTO-7: retomada de `MODEL_LIMITED` com um toque no painel.
- AUTO-8: detector de repetição/falta de progresso.
- AUTO-9: rotação ponderada por sucesso recente.
- Tetos: não contar missão limitada sem tokens como missão útil, ou
  tetos padrão maiores com alerta no painel antes de estourar.
- Resultado: veredito e defeitos no topo, sempre.

## Nota de homologação A

Homologado pelo agente B em 30/12/2026.

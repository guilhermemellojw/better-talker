# Lições do ciclo BL-098 — 27/12/2026

Registro do primeiro ciclo longo pela receita da Fase 3
(diagnóstico → implementação → revisão → correção → revisão) com a
fila autônoma da Fase 2 e o publicador da Fase 4 já ligado, ainda em
modo proposta aprovada. O BL-098 **não** estava encerrado ao fim
deste registro: a segunda correção tinha concluído e uma nova
revisão estava proposta. Nada aqui fecha o item nem autoriza merge.

## Evidências do ciclo

- **Duas reprovações com defeito real da negação do #136.** A
  primeira revisão mostrou que uma consulta negada ao acervo podia
  cair no caminho `Chat → libraryIntent` e terminar lida
  deterministicamente, além de texto truncado sem aviso. Depois da
  correção, outra revisão achou um segundo vazamento: com pendente
  de escolha de nota, `resolveChoice` rodava antes da checagem de
  negação, então uma frase como "não quero o esboço Esperança"
  podia selecionar a nota em vez de voltar à conversa. Autor ≠
  revisor pagou o custo: os dois defeitos foram pegos antes de PR.
- **Revisão cortada sem veredito foi escalada corretamente.** Uma
  resposta de revisão terminou no meio de uma tabela, com 1.254
  bytes e sem veredito explícito. O coordenador escalou em vez de
  interpretar — comportamento certo. O custo foi repetir a revisão.
- **Tetos de 6 apertaram nos dois níveis.** O teto diário de 6
  missões foi atingido ainda no meio do ciclo e precisou ser
  elevado pelo mantenedor (6 → 9 → 12 ao longo do dia). O teto de
  ciclo de 6 missões também estourou antes de o ciclo fechar e
  exigiu `coordinator.json` com teto maior para continuar.
- **Comando pronto resumido falhou.** Um bloco de instalação do
  publicador montado de resumo gravou `pr.json` sem `owner`, `repo`
  e `base`; o serviço registrou `disabled` até o conteúdo ser
  conferido contra `PHASE4_PR_PUBLISHER.md`. O documento estava
  certo; o resumo, não.

## Ajustes feitos a partir das evidências

1. **Veredito na primeira linha da revisão.** A missão de revisão
   agora exige a primeira linha no formato
   `RESULTADO <mission_id> — Veredito: APROVADO|APROVADO COM
   RESSALVAS|REPROVADO`, antes de qualquer detalhe, e nunca só no
   fim. Se a resposta cortar no meio, o essencial já foi dito. O
   parser continua aceitando o formato antigo dos resultados já
   gravados e segue escalando quando não há veredito explícito.
2. **Tetos default calibrados, não fechados.** Ciclo: 6 → **10**
   missões (`DEFAULT_MAX_MISSIONS_PER_CYCLE`). Dia: 6 → **12**
   missões (`DEFAULT_MAX_MISSIONS_PER_DAY`). São calibração a
   partir de um único ciclo com correção dupla — que pode não ser o
   normal — e devem ser revistos após mais ciclos, com a medição de
   quantas missões cada ciclo realmente consumiu. Teto de tokens
   (500 mil) e teto de custo pago (0) não mudaram. Configuração já
   gravada em `auto.json`/`coordinator.json` continua valendo sobre
   o default; mudar o default não altera instalação existente.
3. **Comando pronto sai do doc, não de resumo.** Bloco para o
   mantenedor colar no Fedora deve ser copiado do documento
   operacional da fase (conteúdo de arquivo de configuração,
   caminho, nome de unidade), conferido contra ele antes de
   enviar. Resumo de memória omite campo obrigatório sem avisar;
   o doc é a fonte. Se o doc estiver errado ou incompleto,
   corrige-se o doc no mesmo PR.

## O que não muda

Merge/schema/TRUST/release/decisão de produto continuam só com
autorização expressa de Guilherme; silêncio nunca é aprovação.
UNKNOWN nunca é reenviado nem fechado automaticamente. Revisão sem
veredito explícito continua escalando. Elevar teto além do default
continua ato do mantenedor, registrado.

## Nota de homologação B

Homologação B: lições do BL-098 conferidas no escopo documental, sem alteração de produto.

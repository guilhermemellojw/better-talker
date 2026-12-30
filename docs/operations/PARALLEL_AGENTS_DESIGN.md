# Agentes em paralelo — desenho (AUTO-11)

Pedido do mantenedor em 29/12/2026: "penso poder ter vários agentes
trabalhando em paralelo". Este documento desenha o caminho; construir
cada corte exige autorização expressa (D-016).

## Onde estamos

- Papéis fixos A e B, WIP 1 por papel: no máximo 2 missões, e na
  prática 1, porque o ciclo diagnóstico→implementação→revisão é
  sequencial e autor≠revisor amarra os dois papéis.
- Todos trabalham na mesma árvore (`worktree` da missão aponta para o
  repo principal). Dois agentes editando ao mesmo tempo se atropelam:
  arquivo sujo de um vira ruído (ou commit errado) do outro.
- O despachante acorda a cada 30s e despacha uma missão por vez por
  papel; o publicador já é serial por desenho.

## Desenho

### 1. Pool de trabalhadores, não papéis fixos

- `workers: N` na configuração (começar com 3). Cada trabalhador é um
  assento: pega a próxima missão elegível da fila, roda, devolve.
- A missão declara o que precisa (tipo de tarefa, paths, permissões),
  não "agente A/B". A regra autor≠revisor vira: quem implementou um
  ciclo não revisa o mesmo ciclo — o coordenador registra o assento
  autor e exclui esse assento da revisão.
- Na casinha do painel, cada assento é uma mesinha; N configurável
  desenha N mesinhas.

### 2. Uma worktree por assento (a peça que destrava)

- Cada assento tem worktree própria (`git worktree add`) em
  `~/.local/state/better-talker/worktrees/worker-<n>`, branch própria
  por ciclo. Missão roda sempre na worktree do assento que a pegou.
- O repo principal do mantenedor sai do caminho dos agentes: nada de
  arquivo sujo dele entrando em commit de missão.
- Ao fechar o ciclo (PR aberto), a worktree volta para `origin/main`
  limpa antes do próximo ciclo. Worktree suja fora do escopo bloqueia
  o assento e escala — nunca descarta trabalho em silêncio.
- Permissões da missão são geradas para os paths declarados dentro da
  worktree do assento (relativo e absoluto), nunca copiadas de outra
  missão — lição do BL-096.

### 3. Paralelismo entre itens, sequência dentro do ciclo

- Itens independentes rodam ao mesmo tempo (ex.: BL-102, BL-090 e
  BL-109), cada um no seu ciclo e na sua worktree.
- Dentro de um ciclo, diagnóstico→implementação→revisão→correção
  continua sequencial: cada passo depende do veredito anterior.
- Correção volta para o ciclo, não necessariamente para o mesmo
  assento; revisão continua excluindo o autor da implementação.

### 4. Trava por paths

- Antes de despachar, o despachante compara os `paths` declarados com
  os das missões rodando. Interseção = espera na fila (sem consumir
  tentativa), com motivo visível no painel.
- Diagnóstico somente leitura pode rodar mesmo com interseção, desde
  que nenhum dos dois escreva nos paths em comum.

### 5. Publicador e CI

- Publicador continua serial: um PR de cada vez, a partir da worktree
  do ciclo. CI roda em paralelo no GitHub sem custo local.
- Merge continua só do mantenedor (D-016), um PR de cada vez; após
  merge, os demais ciclos rebaseiam na nova main antes de publicar,
  para o conflito aparecer no ciclo, não no PR.

### 6. Orçamento e limites

- Teto global do dia continua valendo para a soma dos assentos;
  teto por ciclo continua por ciclo. Paralelismo não multiplica
  gasto autorizado.
- Cooldown/quarentena por modelo base continua global (AUTO-9 pesa
  sucesso); assentos disputam o pool com a mesma régua.
- Pergunta do agente (AUTO-10) pausa só o assento dela; os outros
  seguem. UNKNOWN continua nunca reenviado nem fechado sozinho.

## Cortes propostos

1. **Worktree por assento com A/B atuais** — mesmo comportamento,
   isolamento provado: ciclo completo sem tocar o repo principal.
   Prova: `git status` do repo principal limpo durante o ciclo.
2. **Pool de 3 assentos + trava por paths** — dois itens independentes
   em paralelo. Prova: dois ciclos simultâneos, PRs separados, sem
   conflito de arquivo.
3. **Casinha com N mesinhas + orçamento por assento no painel.**
   Prova: acompanhar 3 agentes ao vivo, cada um na sua sessão.
4. **Subir N conforme o campo** — só com kill switch exercitado e
   tetos revistos pelo mantenedor.

## Fora de escopo

- Paralelismo dentro de um ciclo (revisão antes da implementação
  terminar) — o veredito é a dependência.
- Agentes em máquinas diferentes / nuvem — o estado local auditável é
  critério do projeto; revisitar só com decisão expressa.
- Auto-enqueue: continua desligado até visibilidade provada; com
  paralelismo, ligar auto-enqueue é decisão separada e posterior.

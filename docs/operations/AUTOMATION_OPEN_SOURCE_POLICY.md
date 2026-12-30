# Política de reaproveitamento seletivo de soluções Open Source — automação dos agentes

**Decisão D-012 · 07/12/2026 · Autoridade:** mantenedor.  
**Estado:** diretriz determinada pelo mantenedor nesta data; incorporação documental proposta, sujeita a revisão e merge expressamente autorizados.  
**Escopo:** automação de desenvolvimento P52–P55; não altera o produto, o runtime, a autorização operacional ou as homologações existentes. Meta de planejamento: 26/12/2026 (não garantia de entrega).

## 1. Princípio

Preservar a arquitetura existente e priorizar a capacidade de desenvolvimento, análise e validação dos agentes da equipe. Não substituir componentes apenas pela existência de alternativas públicas. Reutilizar soluções externas somente quando houver vantagem técnica e economia de tempo demonstráveis, sem comprometer segurança, qualidade, custo ou prazo.

## 2. Avaliação proporcional e limitada

Antes de implementar funcionalidade de alta complexidade, consultar primeiro os mecanismos existentes no projeto. Se persistir uma oportunidade concreta, realizar uma avaliação preliminar de soluções maduras dentro da missão pertinente, **limitada a duas horas acumuladas por missão**, somando a avaliação de todas as soluções e o esforço de todos os agentes participantes. O limite não se reinicia por troca de solução, agente ou sessão; não dividir artificialmente a mesma missão para contorná-lo. Ampliação somente mediante autorização expressa e prévia do mantenedor, com justificativa e novo teto registrados. Encerrar a avaliação antes quando não houver vantagem relevante. Não é obrigação consumir toda a janela; não criar pesquisas paralelas desnecessárias ou interromper o caminho crítico.

Comparar e registrar:
- Tempo de desenvolvimento próprio versus tempo de integração, incluindo adaptação, testes, recertificação, documentação e manutenção.
- Compatibilidade com arquitetura, contratos, invariantes, dependências e mecanismos já homologados.
- Segurança, procedência, manutenção e licenciamento (incluindo obrigações de distribuição).
- Consumo de RAM, CPU e armazenamento, custo operacional e impactos na franquia compartilhada.
- Complexidade de manutenção, risco de dependência de terceiros, possibilidade de substituição e reutilização em outros projetos.

Se não houver economia de tempo demonstrável, preferir desenvolvimento próprio. Preferir o componente mínimo necessário a frameworks completos. A avaliação não autoriza instalação, integração, chamadas pagas, transmissão externa, migração ou ampliação de privilégios. Adoção exige justificativa técnica, autorização conforme governança vigente e QA proporcional ao risco; migração arquitetural exige aprovação expressa do mantenedor. Nenhuma dispensa de gates por se tratar de código aberto.

## 3. Aplicação por fase

| Fase | Diretriz |
| --- | --- |
| P52 — certificação | Preservar arquitetura e homologações. Não introduzir dependências novas salvo necessidade comprovadamente bloqueante e aprovação. Concluir certificação; não ativar fallback automático. |
| P53 — coordenação multiagente | Avaliar seletivamente modelos, provedores, franquias, distribuição de tarefas e fallback autorizado. LiteLLM e OpenCode SDK são candidatos de avaliação, não decisões de adoção. Preservar Free First e distinguir franquia incluída de cobrança adicional; não reenviar missão UNKNOWN nem alterar autorizações por iniciativa do gerenciador. |
| P54 — operação contínua | Avaliar componentes menores para persistência, recuperação, monitoramento e supervisão; aproveitar mecanismos existentes do host e do projeto antes de frameworks completos. |
| P55 — reutilização | Preservar independência do núcleo e contratos, permitir perfis e isolamento por projeto (inclusive HealthAgentForms); não compartilhar automaticamente credenciais, autoridade ou estado entre projetos. |

## 4. Registro de decisão por solução

No relatório da missão, registrar: requisito e fase; tempo acumulado de avaliação na missão, saldo do limite e eventual autorização de ampliação; alternativa interna e externa (nome, URL, versão/ref e licença quando verificados); evidências; estimativa comparativa de esforço total com hipóteses; recursos, custo e riscos; impacto em testes/recertificação; decisão ADOTAR / REJEITAR / ADIAR e motivo; autoridade e estado de aprovação. Se necessário, referenciar uma decisão incremental em [DECISIONS.md](../DECISIONS.md). Não registrar segredos. Sem evidência suficiente dentro da janela, encerrar a avaliação e seguir pelo caminho próprio, ou escalar bloqueio real ao mantenedor.

## 5. Governança e limites

Aplicar esta política nas próximas missões pertinentes, sem gerar missões extras de pesquisa, interromper certificações, substituir mecanismos homologados ou reabrir fases concluídas sem defeito concreto. Preservar [TEAM_COORDINATION.md](../TEAM_COORDINATION.md), [COORDINATOR.md](../COORDINATOR.md), [DELIVERY_POLICY.md](../DELIVERY_POLICY.md), [DECISIONS.md](../DECISIONS.md) e seus gates. D-007/D-009 continuam sendo referências Free First e de custo, sujeitos à política autorizada da fase; suas alternativas de fallback não autorizam fallback automático na P52. A diretriz é aditiva, não altera autoridade, produto, código ou limites financeiros. Nenhum merge, deploy, mudança de runtime ou consumo adicional autorizado por este documento.

**Princípio estratégico:** aproveitar soluções prontas quando isso comprovadamente acelerar o trabalho, mas confiar nos agentes para desenvolver soluções próprias quando essa for a alternativa mais eficiente.

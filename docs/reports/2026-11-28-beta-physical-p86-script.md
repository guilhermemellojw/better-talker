# BETA-PHYSICAL/P9.2 — roteiro físico P8-6 (UI, cópia, inserção, consentimento)

**Candidato:** composição PR #91 (`eb05a746` ou HEAD P9.2) sobre PR #90 (`a016cdfd`), assinado por C
**Dispositivo:** A34 — **somente com autorização física**
**Dados:** perfil descartável ou backup completo; nenhuma nota pessoal
**LLM pago:** **0 chamadas**. Cartões e mensagens vêm do seed sintético; não usar “Gerar” com chave
**Fake no APK público:** **proibido**. O seed grava somente dados Room; nenhum provider fake é habilitado

> **Status:** roteiro preparado, **não executado**. Sem ADB/instalação nesta rodada. **Nenhum PASS físico.**

## 0. Pré-condições e evidência

- [ ] APK de homologação do SHA combinado, hash/cert/versão/ABI registrados (P8-1).
- [ ] Backup do app (`adb backup` ou cópia do data dir autorizada) e `dataSha256` antes.
- [ ] Perfil sem dados reais; relógio/fuso estável; fonte grande e TalkBack disponíveis para acessibilidade.
- [ ] Seed opt-in executado **somente** no perfil descartável. O seed apaga o banco do app.
- [ ] Nenhuma chave de API configurada; monitorar chamadas pagas/logcat durante todo o roteiro.

### Seed sintético P8-6/P8-8

O teste `PhysicalUiSeedTest` (androidTest, opt-in) grava no Room do app:

- nota `QA-P8-6/P8-8 — S-34`;
- seção 1 com texto de João 17:17, card válido com ação sugerida REPLACE e mapa do Palco v2;
- seção 2 com card cujo `baseHash` é de uma versão antiga (carrega como STALE) e mapa do Palco v2;
- mensagem válida para cópia/inserção e mensagem com proveniência rejeitada.

Comando (futuro, **somente com autorização A34**; `<TEST_PACKAGE>` = pacote do test APK do variant de homologação, verificar com `aapt dump badging`):

```bash
adb shell am instrument -w -e p8Seed 1 \
  -e class com.bettertalker.app.beta.physical.PhysicalUiSeedTest \
  <TEST_PACKAGE>/androidx.test.runner.AndroidJUnitRunner
```

Se o variant de homologação não for instrumentável, C deve preparar o mesmo seed por DB/`run-as`; não alterar o APK público para habilitar fake. Registrar o método no evidence pack.

## 1. Card válido exibido e cópia elegível

1. Abrir a nota seed; abrir o chat do tópico 1.
2. Localizar o card de João 17:17.
3. **PASS:** card visível, status “Disponível”, destino “Ponto”, texto do card legível, ação “Substituir” (sugerida) e “Adicionar ao final”.
4. Menu ⋯ → “Copiar”; colar em campo externo (ou verificar clipboard via UI de teste).
5. **PASS:** clipboard contém exatamente o texto do card; nenhuma citação inventada; nenhuma chamada de rede.
6. **FAIL:** card ausente, texto truncado/cru (markdown/HTML), destino errado, cópia vazia ou com lixo.

## 2. Bloqueio de cópia rejeitada

1. Localizar a mensagem `p8-ui-rejected` (“Deus promete que nunca haverá guerra”).
2. Tocar “Copiar texto”.
3. **PASS:** clipboard permanece inalterado/vazio; o texto rejeitado não é copiado; a mensagem continua visível como registro histórico seguro.
4. **FAIL:** qualquer trecho inventado vai para o clipboard.

## 3. Inserção no alvo correto (APPEND)

1. No card válido, tocar “Adicionar ao final”.
2. Abrir o editor e localizar a seção 1.
3. **PASS:** texto entra **uma vez** no fim da seção 1; seção 2 intacta; subpontos preservados; card passa a “Aplicado”; “Desfazer” disponível na sessão.
4. Tocar “Desfazer”.
5. **PASS:** editor volta ao conteúdo anterior; nenhuma duplicação; proveniência do card continua legível.
6. **FAIL:** inserção em outra seção, duplicação, perda de subponto ou editor inalterado.

> Cobertura automatizada correspondente: `PhysicalCardApplyTest.cardValidoInsereNoAlvoCorretoSemTocarOutraSecao`.

## 4. Consentimento antes de REPLACE

1. No card válido, tocar “Substituir”.
2. **PASS:** diálogo “Substituir o texto?” aparece, nomeia o destino e avisa que o conteúdo atual será substituído. Nada é alterado antes do confirmar.
3. Tocar **Cancelar**.
4. **PASS:** editor permanece **byte a byte** igual; card continua “Disponível”; nenhum toast de sucesso.
5. Repetir “Substituir” → confirmar.
6. **PASS:** substituição ocorre uma vez; subpontos da seção não são apagados/duplicados; card “Aplicado”; “Desfazer” reverte.
7. **FAIL:** alteração sem confirmação, cancelamento que altera o editor, perda de subponto ou substituição em alvo diferente.

## 5. Alteração concorrente do alvo e card obsoleto

1. Abrir o card `p8-ui-card-stale` (seção 2). O seed o criou com hash de versão antiga.
2. **PASS:** status STALE; aviso “O texto mudou desde a geração”; “Substituir” ausente/bloqueado; “Adicionar ao final” ainda permitido.
3. Tentar “Substituir” por qualquer caminho (menu/ação): **PASS:** bloqueio explícito; editor da seção 2 permanece com o texto atual.
4. Editar a seção 1 no editor, voltar ao chat e tentar “Substituir” no card válido (que ficou obsoleto).
5. **PASS:** card vira STALE na hora; REPLACE bloqueado; nenhuma sobrescrita.
6. **FAIL:** substituição silenciosa, editor revertido ou card aplicado em alvo obsoleto.

> Cobertura automatizada correspondente: `PhysicalCardApplyTest.alvoAlteradoBloqueiaReplaceEMarcaCardStale`; contrato puro em `CardFirstTest`.

## 6. Cancelamento durante streaming (sem LLM pago)

1. Usar a rota local determinística ou o teste instrumentado com fake; **não** usar chave paga apenas para este passo.
2. Iniciar uma resposta que produza parcial observável; aguardar o texto parcial aparecer.
3. Tocar “Parar”.
4. **PASS:** parcial fica congelado com “Geração parada”; nenhuma resposta final/card é criada; o parcial não oferece copiar/inserir; o editor não muda; “Tentar novamente” funciona.
5. **PASS (histórico):** após reiniciar, o parcial aparece como interrompido; não é promovido a resposta válida.
6. **FAIL:** cancelar antes de qualquer parcial e chamar de prova; parcial copiável/inserível; final persistido após o stop.

> Cobertura automatizada correspondente: `PhysicalProviderTest.cancelamentoSomenteAposParcialObservavelNaoPersisteFinal`.
>
> **GAP-P86-1 (bloqueante):** o teste P9.2 exige `eligibleCopyText == ""` e ausência de inserção para a parcial cancelada. A implementação atual marca `rejected` apenas quando o gate do parcial nega; um parcial fundamentado continua autorizado por `eligibleCopyText`/`insertEligibleTextIntoScope`, e `lastCopilotText()` (usado por “insira isso”) não ignora `cancelled=1`. A UI `PersistedCancelledItem` esconde copiar/inserir e o histórico via `readableChatTurn` falha fechado, mas o comando “insira isso” ainda pode inserir. **P8-6 não pode PASS enquanto A não corrigir** (recomendação: `rejected = true` para todo parcial cancelado ou checar `cancelled=1` nas rotas de elegibilidade/última resposta). Reproduzir no passo 6.1.
>
> **Probe host P9.2 (`p92-cancelled-partial-probe.log`):** 1/1 PASS demonstrou que `forCancelledPartial("parcial controlado", corpus vazio)` é `allowed`; a proveniência resultante fica `rejected=false`; e `forResponseCopy` aceita o texto. O defeito é de produção, não do teste.

### 6.1 Reprodução do GAP-P86-1

1. No chat do tópico em foco, cancelar uma resposta com parcial fundamentado.
2. Aguardar “Geração parada”.
3. Digitar “insira isso”.
4. **PASS esperado:** nenhuma inserção; mensagem honesta de que não há resposta válida recente.
5. **FAIL atual esperado:** parcial entra no editor. Registrar screenshot/logcat e bloquear P8-6.

## 7. Recriação da interface e preservação de estado

1. Com card válido e card STALE visíveis, girar o dispositivo e/ou matar/reabrir o app (não limpar dados).
2. Reabrir a nota/chat.
3. **PASS:** cards mantêm status (Disponível/STALE), destino e texto; cópia/inserção continuam corretas; nenhuma duplicação; parcial cancelado continua interrompido; editor preservado.
4. **FAIL:** card some, vira aplicado, perde proveniência, duplica ou muda de alvo.

> Cobertura automatizada correspondente: `PhysicalViewModelRestartTest.recriacaoDoViewModelMantemCopiaEInsercao` e `conteudoValidoSobreviveAoRestartSemPerda`.

## 8. Acessibilidade e ausência de crash/ANR

- [ ] TalkBack lê status, destino, ações e diálogo de consentimento; foco não fica preso.
- [ ] Diálogo de REPLACE pode ser cancelado por gesto “voltar” sem alterar o editor.
- [ ] Fonte 200% / display grande: ações continuam alcançáveis; sem sobreposição crítica.
- [ ] Nenhum crash/ANR no logcat durante o roteiro; `am`/processo do app permanece vivo.
- [ ] `monkey`/navegação repetida não exigida nesta rodada.

## 9. Evidência mínima

Para cada passo: timestamp, screenshot, vídeo curto quando animação, `logcat` filtrado, clipboard ou XML de UI, hash do banco antes/depois. Não capturar dados pessoais. Registrar:
- SHA/APK/cert/versão;
- classe/método automatizado executado (se houver);
- resultado PASS/FAIL/BLOCKED por item;
- GAP-P86-1 (se reproduzido) com evidência.

## 10. Critérios de parada

Parar e não compensar por média/host se:
- qualquer card válido não exibir/copiar/inserir;
- cópia rejeitada vazar texto;
- REPLACE ocorrer sem consentimento ou cancelamento alterar o editor;
- card obsoleto sobrescrever o alvo;
- parcial cancelada for copiável/inserível (GAP-P86-1);
- houver crash/ANR ou perda de estado na recriação.

**Sem PASS físico nesta preparação. Sem ADB, instalação, LLM pago, merge, versão, assinatura ou release.**

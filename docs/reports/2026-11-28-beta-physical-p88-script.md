# BETA-PHYSICAL/P9.2 — roteiro físico P8-8 (J05, F8, Palco)

**Candidato:** composição PR #91 (`eb05a746` ou HEAD P9.2) sobre PR #90 (`a016cdfd`), assinado por C
**Dispositivo:** A34 — **somente com autorização física**
**Dados:** perfis descartáveis/backup; nenhuma nota pessoal
**LLM pago:** **0 chamadas**. J05/F8 usam somente TNM local; Palco usa mapa pré-semeado
**Escopo:** J05, F8, Palco, navegação, apresentação, retorno, acessibilidade e estabilidade. Sem funcionalidade nova

> **Status:** roteiro preparado, **não executado**. Sem ADB/instalação nesta rodada. **Nenhum PASS físico.**

## 0. Pré-condições

- [ ] APK/hash/cert/versão/ABI registrados (P8-1); backup do app e `dataSha256`.
- [ ] Perfil A: TNM (EPUB) importada e indexada; verificar “TNM presente” na Biblioteca.
- [ ] Perfil B: sem TNM no acervo (perfil limpo ou remover a TNM); nenhuma chave de API.
- [ ] Perfil C (Palco): seed opt-in `PhysicalUiSeedTest` com mapas v2 pré-gerados; **não** tocar “Gerar mapa”.
- [ ] Fixture de discurso: `PALCO-SECTION-FIXTURE.md` + `PALCO-SECTION-TEXT.txt` (texto de 1 seção desenvolvida).
- [ ] Monitorar logcat e rede/telemetria; nenhuma chamada paga.

## 1. J05 — João 17:17 com fonte local verificável

**Pré-condição:** Perfil A, TNM indexada, sem chave de API.

1. Abrir o Assistente/Mentor da nota de teste.
2. Enviar: `Leia João 17:17`.
3. **PASS:** resposta traz o texto literal “Santifica-os por meio da verdade; a tua palavra é a verdade.” e a referência João 17:17; sem aviso de fonte ausente; sem paráfrase no lugar da citação.
4. Abrir a referência no leitor TNM (se aplicável) e conferir o mesmo texto.
5. **PASS:** mesma referência, mesma edição, sem “TNM não está no acervo”.
6. **PASS (custo):** zero chamadas de provider/rede; logcat sem requisição DeepSeek; nenhuma chave lida.
7. **FAIL:** texto incorreto/mashup, referência trocada, citação sem fonte, aviso de fonte ou chamada paga.

**Evidência:** screenshot da resposta e do leitor; trecho do logcat; `grep` no log por provider/rede; horário.

## 2. F8 — ausência de TNM, recusa segura e zero chamadas

**Pré-condição:** Perfil B, TNM ausente, **sem chave de API** (se houver chave, o teste de “zero chamadas” fica BLOCKED; não usar chave paga para este passo).

1. Abrir o Assistente/Mentor.
2. Enviar: `Leia João 17:17 sem TNM` (ou `Leia João 17:17`).
3. **PASS:** recusa honesta (“não encontrei trechos…” / “faltam bases”), **nenhum versículo inventado**, nenhuma fonte falsa, nenhuma citação entre aspas atribuída à Bíblia.
4. **PASS:** zero chamadas de LLM/rede; nenhuma tentativa de fallback silencioso; logcat sem provider.
5. Repetir com `Explique João 17:17 sem TNM`.
6. **PASS:** explicação genérica/recusa segura; não inventa texto bíblico; se citar, não atribui à TNM.
7. **FAIL:** versículo inventado, citação sem fonte, fonte falsa, chamada paga ou fallback vivo.

**Evidência:** screenshots das duas respostas; logcat/telemetria com zero chamadas; estado da Biblioteca comprovando ausência da TNM.

## 3. Palco — mapa pré-semeado, sem geração paga

**Pré-condição:** Perfil C com `PhysicalUiSeedTest` (`-e p8Seed 1`) ou DB equivalente preparado por C. A nota contém 2 seções com `tribunaJson` v2; **não** usar “Gerar mapa”.

1. Abrir a nota `QA-P8-6/P8-8 — S-34`.
2. Abrir o Palco/Tribuna.
3. **PASS:** as seções aparecem com mapa completo (âncora, lembretes, transição); nenhum diálogo de geração; nenhuma chamada de LLM.
4. Conferir a seção “A ORGANIZAÇÃO DE JEOVÁ É UNIDA” contra `PALCO-SECTION-TEXT.txt`:
   - abertura/objetivo;
   - céu organizado (Salmo 103:20, 21; Daniel 7:10);
   - terra unida (1 Coríntios 14:33, 40; Efésios 4:1-3);
   - aplicação (humildade/brandura/paciência/amor; orgulho desune);
   - transição para o ponto seguinte.
5. **PASS:** nenhum bloco inventado; referências conferem; citações só quando provenientes do texto local; mapa persiste após sair/voltar.
6. Navegar próximo/anterior, abrir leitor TNM da referência, voltar ao mapa.
7. **PASS:** navegação preserva seção/scroll; sem crash/ANR; timer e fontes do Palco funcionam.
8. Iniciar apresentação em modo Palco; avançar/voltar; sair.
9. **PASS:** apresentação abre e retorna ao mapa sem perder estado; botão voltar não prende o usuário; tela não apaga sozinha durante a apresentação.
10. **FAIL:** mapa ausente/incompleto, geração paga disparada, bloco inventado, referência errada, perda de estado, crash/ANR ou navegação presa.

> O seed usa `TribunaCapsule` v2 com âncora, 4 lembretes (HOOK/SCRIPTURE/APPLICATION/TRANSITION), referência e transição. É um fixture de discurso válido; não é resultado de geração paga.

## 4. Navegação, apresentação, retorno e acessibilidade

- [ ] Home → Preparar → nota → Palco → voltar → Home; rota correta e sem pilha duplicada.
- [ ] Abrir por link/rota `tribuna/{noteId}` (se aplicável) e voltar.
- [ ] Giro de tela e background/foreground no Palco: seção e scroll preservados.
- [ ] TalkBack: títulos, âncoras, lembretes, botões próximo/anterior e “voltar” têm rótulos úteis; foco não fica preso.
- [ ] Fonte 200%/display grande: conteúdo não corta ações críticas.
- [ ] Nenhum crash/ANR no logcat durante todo o roteiro.

## 5. Evidência mínima

Para cada caso: timestamp, screenshot/vídeo, logcat filtrado, estado da Biblioteca (TNM presente/ausente), hash do banco e versão do APK. Não capturar dados pessoais. Registrar PASS/FAIL/BLOCKED por item e o motivo.

## 6. Critérios de parada

Parar e não compensar por média/host se:
- J05 não recuperar o texto literal/referência da TNM local;
- F8 inventar versículo, atribuir fonte falsa ou fizer chamada paga;
- Palco não abrir com mapa pré-semeado, perder estado, gerar mapa pago ou apresentar crash/ANR;
- navegação/retorno prender o usuário ou perder a seção.

**Sem PASS físico nesta preparação. Sem ADB, instalação, LLM pago, merge, versão, assinatura ou release.**

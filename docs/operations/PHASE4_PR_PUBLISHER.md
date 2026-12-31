# Fase 4 — commit, push e PR pelo agente (D-016)

> **Estado operacional atual:** unidade `better-talker-pr-publisher.service`
> instalada e ativa no Fedora do mantenedor. O ciclo continua fail-closed:
> sem `pr.json` com `"enabled": true` registra `disabled` sem ler token nem
> rede. Merge/schema/TRUST/release continuam só com autorização expressa de
> Guilherme — o token desta fase **não tem permissão de merge**. Ligar,
> desligar ou ampliar autonomia é decisão do mantenedor; silêncio nunca é
> aprovação.

## O que faz

Quando o coordenador (Fase 3) escala `pronto_para_pr` (revisão
aprovada), a proposta é gravada em
`~/.local/state/better-talker/proposals/pronto-para-pr-<item>-<ciclo>.json`
com worktree e `paths` declarados. O publicador
(`coord_pr_publisher.py`), em polling de 60s:

1. confere kill switch `PAUSED`, `pr.json` ligado e teto de PRs/dia
   (default 3);
2. valida branch (`fix|feat|docs|chore/...`) e paths (relativos, sem
   `..`, fora de `.github/workflows/` — workflow é do mantenedor);
   mudança staged fora dos paths declarados bloqueia; arquivo sujo
   fora do escopo fica intocado e é reportado;
3. commit **só dos paths declarados**, push da branch, abertura do PR
   (PR já aberto para a branch é reusado — idempotente). Correção de
   CI aprovada em nova revisão chega como proposta com
   `source_mission_id` novo e **republica na mesma branch** reusando
   o PR aberto, sem consumir o teto de PRs novos do dia e sem
   precisar limpar `pr-state.json` na mão (defeito de campo do
   BL-098/#149, corrigido em 28/12/2026); mesma fonte não republica;
4. acompanha o CI (check-runs + status combinados); verde escala
   `pronto_para_merge` em
   `~/.local/state/better-talker/escalations/` e no journal — quem
   mergeia é Guilherme; vermelho escala para correção pelo ciclo.

Shell restrito por construção: sem `shell=True`, só subcomandos git
de allowlist (status/diff/rev-parse/branch/checkout/add/commit/push),
`--force`/`--hard` barrados. Item mencionando schema/TRUST/release
escala sem publicar. Falha de rede escala para reconciliação, sem
retry cego; UNKNOWN das missões nunca é reenviado por aqui.

## Passo manual de Guilherme (uma vez)

### 1) Criar o token fine-grained no GitHub

GitHub → Settings → Developer settings → Personal access tokens →
**Fine-grained tokens** → Generate new token:

- **Repository access:** Only select repositories →
  `guilhermemellojw/better-talker` (só este);
- **Permissions:** Contents = Read and write; Pull requests = Read
  and write; Metadata = Read (automático). **Nada além disso** — sem
  Administration, sem Actions write, sem Workflows. É isso que torna
  merge impossível com este token;
- **Expiration:** curta (ex.: 90 dias) e renovar é ato do mantenedor.

Copie o token **uma vez** e não cole no chat.

### 2) Cifrar no Fedora (igual à senha do OpenCode)

```bash
echo ">>> Cole o token, Enter, Ctrl+D (nao aparece no chat) <<<"
systemd-creds encrypt --user --name=github-token - \
  ~/.config/systemd/user/github-token.cred
chmod 600 ~/.config/systemd/user/github-token.cred
```

### 3) Ligar (decisão expressa, kill switch testado antes)

Copie o bloco abaixo deste documento, não de resumo: em 27/12/2026
um `pr.json` montado de resumo omitiu `owner`/`repo`/`base` e o
serviço registrou `disabled` até conferir contra este doc (ver
[CYCLE_LESSONS_BL098.md](CYCLE_LESSONS_BL098.md)).

```bash
cd ~/Documentos/better-talker/repo
echo ">>> Instalando a unidade e ligando o pr.json <<<"
cp .opencode/systemd/better-talker-pr-publisher.service ~/.config/systemd/user/
cat > ~/.local/state/better-talker/dispatcher/pr.json <<'JSON'
{"enabled": true, "owner": "guilhermemellojw",
 "repo": "better-talker", "base": "main", "max_prs_per_day": 3}
JSON
systemctl --user daemon-reload
systemctl --user enable --now better-talker-pr-publisher.service
echo ">>> Acompanhando. Ctrl+C sai sem parar o servico <<<"
journalctl --user -u better-talker-pr-publisher.service -f
```

Teste do kill switch antes da primeira publicação real: criar
`~/.local/state/better-talker/dispatcher/PAUSED`, confirmar no journal
que nada publica, remover. Desligar de vez:
`systemctl --user disable --now better-talker-pr-publisher.service`
e/ou `"enabled": false` no `pr.json` (relido a cada ciclo).

Validação manual sem serviço:
`python3 .opencode/scripts/coord_pr_publisher.py --once`
(respeita desligado/PAUSED/teto).

## Critério de aceite da fase

Um ciclo real em que, após revisão aprovada, o PR nasceu sozinho
(commit só dos paths declarados), o CI foi acompanhado até
`pronto_para_merge` e Guilherme só autorizou o merge; medição
registrada antes da Fase 5 (caixa de aprovação com controles).

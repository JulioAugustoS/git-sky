# git-sky — design

Data: 2026-12-14 · Autor: Julio (@JulioAugustoS) · Status: rascunho para aprovação

## 1. Intenção

Plugin aberto do Claude Code que monta a retrospectiva do ano de uma pessoa no GitHub, **limitada a uma organização que ela escolhe**, em formato de stories (9:16). Resultado: um HTML de stories navegável + PNGs 1080×1920 prontos para postar.

Por quê: dar a qualquer dev um "fim de ano" bonito e compartilhável do trabalho numa org, sem expor nada confidencial da empresa. Público: qualquer pessoa com GitHub e `gh` instalado; não amarrado à Starbem.

Inspiração direta: a skill `claude-wrapped` (MIT, @leolegends / @feBittar) — mesma arquitetura (script coleta → `dados.json` → nota do Claude → HTML de stories com exportação PNG no navegador). O git-sky é um projeto novo; reaproveita a técnica de exportação com crédito no README.

## 2. Objetivos

- Um comando (`/git-sky`) gera a retrospectiva do ano para a org escolhida.
- Usa só a credencial da própria pessoa (`gh` já autenticado). Nenhum token novo, nenhum servidor.
- Visual "Observatório": neutro, sofisticado, fora da curva (ver §6).
- Saída: HTML de stories + PNG 1080×1920 por cartão (no navegador) + pôster resumo.
- Saída LinkedIn (§16): carrossel em PDF 4:5 (1080×1350 por página) + pôster resumo 4:5 avulso em PNG.
- Distribuível por marketplace de plugin do Claude Code.

## 3. Não-objetivos

- Vídeo/MP4 (descartado; só imagens).
- Retrospectiva de usuário pessoal sem org, ou de várias orgs juntas (v1 = uma org por execução).
- Hospedagem, upload, compartilhamento automático.
- Comparação com colegas, rankings, leaderboards.

## 4. Anti-objetivos (falha mesmo que funcione)

- **Vazar dado confidencial da empresa** em imagem pública: nome de repo, título de PR/commit/issue, nome de colega, trecho de código, nome de branch. Só números agregados.
- Números errados ou inflados que a pessoa não consiga conferir.
- Parecer produto oficial do GitHub (ou "Wrapped" do Spotify).
- Exigir instalação pesada (Node, Chrome headless, dependências pip).

## 5. Restrições

- **Runtime:** Python ≥ 3.9 só com biblioteca padrão + `gh` CLI autenticado. Zero `pip install`.
- **Dados:** somente via `gh api graphql` / `gh api` com o token da pessoa. Somente o `viewer` (a própria pessoa).
- **Offline no HTML:** fontes embutidas (base64 ou arquivos locais), nenhum request externo ao abrir.
- **Nada sai da máquina.** O script só grava na pasta de saída (padrão `~/git-sky/`).
- **Marca:** sem logo/Octocat do GitHub; nome "GitHub" só descritivo. Disclaimer: "Projeto não oficial, sem vínculo com o GitHub, Inc." + crédito "feito por @JulioAugustoS" no último cartão e no README.
- **Licença:** MIT. Fontes sob SIL OFL (incluir `OFL.txt`).

## 6. Abordagens consideradas

| | Abordagem | Trade-off | Decisão |
|---|---|---|---|
| 1 | **Python stdlib + `gh` subprocess + template HTML único**, PNG no navegador (`foreignObject` → canvas) | Instala fácil (gh + python3); arquitetura já provada no claude-wrapped; template HTML grande | **Escolhida** por Julio |
| 2 | Script Node (npx) | Compartilha JS com template; exige Node e deps, pesa num plugin público | Descartada |
| 3 | Claude monta tudo a cada execução, sem script | Caro em tokens, visual e números variam por pessoa | Descartada |
| — | Vídeo via `/brag` ou HyperFrames/Remotion | `/brag` é para launch video de projeto e no Opus 5.5 vira `brag-slim` (render improvisado, sem contrato); vídeo exige Node/Chrome | Descartado — Julio optou por só imagens |

## 7. O que foi decidido (por Julio)

- Nome: **git-sky**.
- Escopo: uma org do GitHub escolhida pela pessoa; dados só dela mesma via `gh`.
- Saída: só imagens em formato stories (sem vídeo).
- Público: aberto para qualquer pessoa.
- Dados: **só números macro**. Exemplos dados por Julio: PRs abertos, PRs revisados, commits totais, nº de repos em que trabalhou.
- Visual: direção **A · Observatório** (mockup aprovado): fundo de céu noturno (azul-índigo profundo → preto), estrelas finas, órbitas em linha fina, serif itálico gigante para números/títulos (Instrument Serif ou equivalente OFL), mono minúsculo espaçado para rótulos (JetBrains Mono), um tom marfim/ouro pálido (`#ece4cc`) como cor de texto. Calendário vira "mapa celeste" (pontos/estrelas com brilho proporcional à atividade). Metáfora: commits = estrelas, dias ativos = "noites de céu aberto".
- Crédito final com @JulioAugustoS e disclaimer conservador.

## 8. Propostas minhas aceitas por Julio na conversa

- Nunca mostrar: nome de repo, título de PR/commit/issue, nome/login de colega, código, branch.
- Nome e avatar da **org** aparecem por padrão (é o tema da retro); flag `--sem-org` esconde (vira "sua org").
- Nota do Claude também segue a regra: só agregados do `dados.json`.
- Evitar "Wrapped" no nome e na copy.

## 9. Dados e cartões

### Fonte

**Desde a v0.2.0: API de busca do GitHub.** A v0.1.0 usava `viewer { contributionsCollection(organizationID, from, to) }`, validada em 2026-12-14 numa org pequena. No caso real (org de trabalho, repos privados) ela não serve: contribuições em repos privados da org viram `restrictedContributionsCount`, sem org, e somem do filtro por organização (15 PRs, 2 reviews e 353 commits no `contributionsCollection` contra ~2.000 PRs, 223 PRs revisados e ~3.000 commits na busca, com o mesmo token e permissão ADMIN nos repos). O problema era a fonte, não a permissão.

Fatiamento: a janela (`aggregate.window`) é dividida em meses civis; a busca devolve no máximo 1.000 resultados por consulta, então uma fatia acima disso é dividida ao meio (por dias) até caber. Um único dia acima de 1.000 fica com os 1.000 que a busca dá e entra em `limits`.

| Métrica | Origem |
|---|---|
| PRs abertos, mergeados, taxa, linhas +/− | GraphQL `search(type:ISSUE)` com `author:@me org:<ORG> type:pr created:A..B` (`merged`, `additions`, `deletions`) |
| PRs revisados / reviews | `reviewed-by:@me -author:@me org:<ORG> type:pr created:A..B` (sem `-author:@me` a busca também devolve PRs da própria pessoa); PRs distintos por id; reviews = soma de `reviews(author:<login>).totalCount` |
| issues | `author:@me org:<ORG> type:issue created:A..B` |
| commits | REST `search/commits` com `author:<login> org:<ORG> author-date:A..B`, até 10 páginas por fatia, dedupe por `sha`; desde a v0.3.0, mais os commits das branches de integração (abaixo) |
| repos | distintos entre commits ∪ PRs (só o número) |
| linguagens (%) | `primaryLanguage` dos repos dos commits (dos PRs ou via `nodes(ids:)` em lotes de 100), ponderado por commits; só o nome da linguagem sai |
| primeiro commit do ano | menor data de autor dos commits, no fuso da pessoa |
| horário de pico / turno | datas de autor dos commits da busca, convertidas para o fuso |
| calendário, dias ativos, maior sequência, maior dia | por dia local: commits + PRs abertos + issues abertas (reviews não têm data confiável) |
| listagem de orgs | por org: `issueCount` de PRs autorados (uma query GraphQL com aliases) + `total_count` de commits (REST) |

Busca REST: limite de 30 req/min. As chamadas são espaçadas (≥ 2,1 s). Limite atingido (texto "rate limit"/"abuse", HTTP 429 ou erro GraphQL `RATE_LIMITED`; um 403 sem esse texto não conta), no REST ou no GraphQL, espera 60/120/180 s (até 3 vezes) e depois falha com "limite de busca do GitHub atingido; tente de novo em alguns minutos". Página com `incomplete_results` é pedida de novo (até 2 vezes); se continuar incompleta, entra em `limits`. Os qualificadores de data da busca não têm fuso: as consultas da coleta pedem 1 dia a mais em cada ponta da janela (from−1 .. to+1, nunca além de amanhã; a primeira e a última fatia é que crescem, sem sobreposição) e commits, PRs, PRs revisados (pela data de criação do PR) e issues com data local fora de [from, to] no `--tz` são descartados antes de totais, calendário, primeiro commit e relógio. Erros transitórios da busca (HTTP 5xx/timeout, comuns em páginas pesadas) são tentados de novo até 3 vezes; no GraphQL, a página cai à metade a cada falha (100 → 50 → 25).

**Branches de integração (v0.3.0).** A busca de commits só indexa a branch padrão; times que trabalham em `develop`/`staging`/`release` ficavam subcontados. Depois da busca, para cada repo com atividade da pessoa na janela (repos dos commits da busca ∪ repos dos PRs autorados):
1. Branches: GraphQL com aliases, lotes de 10 repos, `repository { defaultBranchRef { name } refs(refPrefix:"refs/heads/", first:100, after:) }`, até 10 páginas por repo (acima de 1.000 branches: para e registra em `limits` "algum repo tinha branches demais; nem todas foram lidas"). Nomes casados localmente com `fnmatch`, sem diferenciar maiúsculas. Padrões default: `develop, dev, development, staging, stg, stage, homolog, hml, qa, release, release/*, releases/*`; `--branches` substitui a lista, `--so-padrao` desliga o passo (os dois juntos: erro de uso). A branch padrão do repo é sempre pulada (já vem da busca).
2. Histórico: GraphQL com aliases, lotes de 10 branches, `ref(qualifiedName:"refs/heads/<b>") { target { ... on Commit { history(first:100, after:, author:{id:<viewer.id>}, since:) { oid authoredDate messageHeadline parents { totalCount } } } } }`, até 50 páginas por branch (frase em `limits` se passar). `since` = início da janela alargada em 1 dia; sem `until`, porque o GitHub filtra `since/until` pela data de commit e um commit de autoria na janela que foi rebaseado/cherry-picked depois dela sumiria. O filtro da janela local (data de autoria) corta o excesso. Sem `viewer.id` o passo não roda e `limits` usa a frase da branch padrão.
3. Merge commits (`parents.totalCount > 1`) dessas branches não contam (promoções "Merge branch develop into staging" inflariam).
4. Dedupe contra a busca e entre branches: por `oid`/`sha`; e por (repo, data de autoria em UTC até o segundo, hash SHA-256 dos primeiros 60 caracteres do título), que pega rebase e cherry-pick (SHA muda, data de autoria e título ficam). O repo entra na chave para não juntar commits iguais de repos diferentes (ex.: "chore: update CI" disparado por script no mesmo segundo). Rebase com `--ignore-date`/`--reset-author-date` muda a data de autoria e pode contar o mesmo trabalho 2 vezes. Só os 60 primeiros caracteres porque o GitHub corta `messageHeadline` longo com "…" e a busca REST devolve a mensagem inteira. Títulos e nomes de branch só existem em memória.
5. Erros (passo opcional, não derruba a coleta): mesmo retry/backoff da busca GraphQL (limite 60/120/180 s; 5xx/timeout até 3 vezes, página de histórico cai à metade só dentro do lote e volta a 100 no seguinte). Lote que esgota as tentativas ou traz erro não transitório é refeito um alias por consulta; o que ainda falhar é pulado. Repo ou branch inacessível (`NOT_FOUND`/`FORBIDDEN` num alias) é pulado sem refazer (checado antes do teste de limite, que num erro de alias olha só o `type`). Se algo for pulado, `limits` ganha "algum repo não pôde ser lido além da branch padrão". Continuam fatais: SAML (`SsoRequired`), limite depois do backoff inteiro, falta de login/`gh`. Mensagens de erro GraphQL viram só o tipo (podem conter nomes).
6. Os commits extras alimentam tudo que usa commits: `totals.commits`, calendário, dias ativos, sequência, maior dia, `first_commit`, `clock`, linguagens (os repos já têm linguagem). `repos` não muda (os repos lidos já estão na união). O formato do `dados.json` não muda.
7. Progresso em stderr só com contadores ("lendo branches de integração: repo 12/75…", "histórico: 34 branches…", "+N commits (X repetidos, Y merges ignorados)").

Limites conhecidos, ditos com honestidade no cartão/README:
- Commits vêm da branch padrão (busca do GitHub) e de branches de integração (develop, staging, release…); merge commits dessas branches não contam e squash de release (N commits viram 1 novo) pode contar 1 a mais. Squash merge = 1 commit. Commits só em branches de integração de repos sem nenhum commit na padrão nem PR da pessoa na janela não são lidos. Com `--so-padrao`: só a branch padrão, como na 0.2.x.
- O calendário soma commits, PRs e issues (reviews não têm data) e pode não bater com o gráfico verde do perfil, que esconde contribuições privadas restritas.
- Linguagens são do repo, não do código escrito pela pessoa — rótulo "linguagens dos repos onde você mais commitou".
- Se a org exige SAML SSO e o token não está autorizado, os dados vêm zerados/restritos → detectar e orientar.

### Cartões (ordem)

1. **Abertura** — "O ano em órbita", org + @pessoa (avatar da pessoa opcional).
2. **Primeira luz** — data do primeiro commit do ano.
3. **Mapa celeste** — calendário de pontos, dias ativos, maior sequência.
4. **Jogo** — "quantos commits você acha que fez?" (input/escolha) → cartão seguinte revela.
5. **Commits** — número grande + média por dia ativo.
6. **PRs** — abertos, mergeados, taxa de merge, linhas +/−.
7. **Reviews** — total de reviews feitas.
8. **Repos** — "você deixou marcas em N repos" (só o número).
9. **Linguagens** — top 3–5 em %.
10. **Relógio** — turno e hora de pico.
11. **Maior dia** — data + total de contribuições.
12. **Personalidade** — 1 de N arquétipos derivados das proporções (ver §10).
13. **Nota do Claude** — 3–5 frases, ≤ 400 caracteres.
14. **Pôster resumo** — números principais + "Salvar pra story" + crédito/disclaimer.

Cartões com dado vazio/zero são omitidos (ex.: 0 reviews → some o cartão de reviews).

## 10. Personalidade (arquétipos)

Derivada só de proporções agregadas (commits/PR, reviews/PR, turno, sequência, linhas/PR). Nomes no tema céu, ex.: "Estrela-guia" (muitas reviews), "Cometa" (picos curtos e intensos), "Coruja de constelação" (madrugada), "Órbita estável" (sequência longa), "Supernova" (PRs grandes), "Navegador" (muitos repos). Quantidade final e regras exatas ficam para o builder (§12), desde que sejam determinísticas e documentadas.

## 11. Fluxo do comando

1. `/git-sky` → skill confere `gh auth status` e escopo `read:org`; se faltar, sugere `gh auth refresh -s read:org` (não roda sozinho).
2. Sem `--org`: lista as orgs da pessoa (com contagem de contribuições no ano) e pergunta qual.
3. `python3 scripts/gitsky.py coletar --org <login> [--ano 2026] [--tz ...] [--saida ~/git-sky] [--sem-org]` → `dados.json`.
4. Claude escreve `nota.txt` (voz de observador) e `legenda.txt` (voz da pessoa) — regras em §14; só agregados, sem citar repos/pessoas.
5. `python3 scripts/gitsky.py montar --abrir` → `git-sky-<org>-<ano>.html` abre no navegador.
6. Entrega: caminho, 3 números mais fortes, como navegar, como salvar PNG.

Opções de CLI esperadas: `--org`, `--ano`, `--tz`, `--saida`, `--sem-org`, `--abrir`.

## 12. Deixado para o builder

- Estrutura exata de pastas do plugin (`.claude-plugin/plugin.json`, `marketplace.json`, `skills/git-sky/SKILL.md`, `scripts/`, `assets/`).
- Paginação, retry e rate limit do GraphQL.
- Regras exatas dos arquétipos e textos de cada cartão (PT-BR na v1; inglês é opcional).
- Animações de entrada de cada cartão e fallback sem animação no PNG.
- Testes: unitários das agregações (sequência, maior dia, linguagens, arquétipo) com fixtures JSON; nenhum teste deve chamar a API real.
- Fontes específicas (desde que OFL e no espírito do mockup A).

## 13. Decisões do builder check (calls do Claude, revisáveis)

- **Navegadores do PNG:** alvo Chrome, Edge e Firefox, com a técnica `foreignObject` → canvas. No Safari, testar; se o canvas falhar, mostrar aviso "abra no Chrome/Edge para salvar as imagens" (mesmo comportamento do claude-wrapped). Não duplicar layout em canvas puro na v1.
- **Conferência dos números:** nenhum nome de repo é gravado em disco (nem `dados.json`, nem arquivo auxiliar). A conferência é pelo próprio perfil do GitHub filtrado pela org (o gráfico de contribuições tem esse filtro); o README explica como.
- **"PRs revisados":** métrica principal = PRs distintos revisados (deduplicar via `pullRequestReviewContributions`); total de reviews enviadas aparece como número secundário.
- **Distribuição:** repo `JulioAugustoS/git-sky` como marketplace próprio (`/plugin marketplace add JulioAugustoS/git-sky`). Comando no formato que o Claude Code registrar para plugin (provável `/git-sky:git-sky`); skill também dispara por linguagem natural ("faz meu git-sky", "retrospectiva do github"). Validar o nome exato do comando na implementação.

## 14. Voz da nota (decidido por Julio: opção c)

- **Cartão 13 — "Uma nota do observatório":** o Claude como observador, falando com a pessoa na 2ª pessoa ("Seu céu de 2026 teve 212 noites claras..."). Nunca finge ter acompanhado o trabalho ("eu vi você..."). 3–5 frases, ≤ 400 caracteres, só agregados do `dados.json`, sem bajulação, termina olhando para o próximo ano. Arquivo: `nota.txt`.
- **Legendas sugeridas** (voz da própria pessoa, 1ª pessoa, mesmas regras de dados), aparecem no pôster final com botão "copiar legenda" e são citadas na entrega do comando:
  - `legenda-stories.txt`: curta e casual, ≤ 280 caracteres ("Em 2026 abri 335 PRs...").
  - `legenda-linkedin.txt`: mais longa e profissional, ≤ 1.300 caracteres, sem autopromoção exagerada nem clichê de LinkedIn ("humildemente", "jornada", "feliz em compartilhar"), sem hashtags em excesso (máx. 3).

## 15. Questões em aberto

Nenhuma.

## 16. Formato LinkedIn (decidido por Julio: carrossel PDF + pôster 4:5)

- **Mesmo HTML, duas proporções.** Cartões usam medidas relativas (container units / variáveis CSS) e renderizam em 9:16 (1080×1920) ou 4:5 (1080×1350). Seletor "Stories / LinkedIn" no topo do HTML. Não é crop do 9:16: cada cartão precisa ficar bem composto nas duas proporções.
- **Carrossel:** botão "Baixar carrossel (PDF)" gera um PDF 1080×1350 por página no próprio navegador, sem biblioteca (cada página = JPEG embutido no PDF). Formato do post de documento do LinkedIn.
- **Pôster avulso:** PNG 1080×1350 do cartão resumo.
- **Cartões no carrossel:** todos os de stories, exceto o jogo (cartão 4) — no LinkedIn entra direto o cartão de commits. Ordem igual à de stories. Última página = pôster + crédito/disclaimer. Limite: ≤ 15 páginas.
- **Navegadores:** mesma regra do PNG (§13): Chrome/Edge/Firefox; aviso no Safari se o canvas falhar.
- **Por script:** expor função equivalente à de PNG para gerar o PDF sem clique (ex.: `window.__carrossel()`), para testes e automação.

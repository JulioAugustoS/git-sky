---
name: generate
description: Gera a retrospectiva do ano da pessoa no GitHub, para uma organização, em cartões de story (PNG 1080×1920) e carrossel de LinkedIn (PDF 1080×1350), no tema "Observatório". Use quando a pessoa pedir "/git-sky:generate", "/git-sky", "minha retrospectiva do github", "meu ano no github", "git-sky da org X", "faz meu git-sky".
---

# git-sky

Retrospectiva do ano no GitHub, por organização, com cartões de story e carrossel de LinkedIn. Tudo roda na máquina da pessoa.

## 1. Privacidade (vale para toda a execução)

- Os dados vêm só do `gh` da própria pessoa (usuário autenticado). Nenhum token novo, nenhum servidor, nada é enviado para fora.
- Nunca leia, grave nem cite nomes de repositório, títulos de PR/commit/issue, nomes ou logins de colegas, código ou branches. O `dados.json` só tem números agregados; trabalhe só com ele.
- Não publique nem envie o resultado a lugar nenhum. A pessoa decide o que postar.

## 2. Passos

Os comandos ficam em `scripts/gitsky.py`, dentro da pasta desta skill (use o diretório base da skill informado ao carregá-la). Nos exemplos, `SKILL_DIR` é essa pasta. Requer `gh` logado e Python 3.9+.

1. **Listar as orgs.** Rode `python3 SKILL_DIR/scripts/gitsky.py coletar` (sem `--org`). Ele termina com código 2 e imprime "Suas orgs em <ano>" com as contribuições de cada uma (pode listar orgs com 0). Se a pessoa não estiver em nenhuma org visível para o token, imprime "Você não faz parte de nenhuma org visível para este token." e termina com código 1: avise e pare. Se a listagem avisar que há orgs que exigem SSO e não puderam ser listadas, repasse o aviso (autorizar o token do `gh` em https://github.com/settings/connections/applications).
2. **Perguntar a org**, a menos que a pessoa já a tenha dito. Mostre a lista e pergunte qual. Orgs marcadas com "(exige SSO …)" precisam que a pessoa autorize o token do `gh` no SSO antes; avise isso ao listá-las.
3. **Coletar.** Rode `python3 SKILL_DIR/scripts/gitsky.py coletar --org <login>`. Opções: `--ano N`, `--tz <IANA>`, `--saida <pasta>` (padrão `~/git-sky`), `--sem-org` (esconde nome e avatar da org; vira "sua org"), `--branches "develop,stg,release/*"` (substitui a lista padrão de branches de integração lidas além da branch padrão: develop, dev, development, staging, stg, stage, homolog, hml, qa, release, release/*, releases/*), `--so-padrao` (só a branch padrão, sem branches de integração; não combine com `--branches`). Use `--branches`/`--so-padrao` só se a pessoa pedir. O script grava `dados.json` e os avatares na pasta de saída. A coleta usa a busca do GitHub (limite de 30 consultas de commits por minuto) e pode levar alguns minutos numa org grande; o progresso sai em stderr. Se terminar com "limite de busca do GitHub atingido", espere alguns minutos e rode de novo.
4. **Conferir `totals.contributions` em `dados.json`.** Se for `0`, avise que a org não tem contribuições no período e que uma causa possível é o SSO da org não autorizado para o token do `gh` (autorizar em https://github.com/settings/connections/applications e coletar de novo); depois pergunte se monta mesmo assim (cartões sem dado somem, exceto abertura, mapa e pôster; persona e linha de persona do pôster também somem sem contribuições).
5. **Escrever os 3 textos** na pasta de saída, seguindo a seção 4: `nota.txt`, `legenda-stories.txt`, `legenda-linkedin.txt`. Leia o `dados.json` para isso; não consulte nada mais.
6. **Montar.** Rode `python3 SKILL_DIR/scripts/gitsky.py montar --abrir` (use o mesmo `--saida` do passo 3, se tiver usado). Gera `git-sky-<org>-<ano>.html` (com `--sem-org`: `git-sky-voce-<ano>.html`) e abre no navegador.
7. **Entregar** (seção 5).

## 3. Erros

- Repasse a mensagem do script como está. Ela já diz o que fazer.
- **Nunca rode `gh auth refresh` nem `gh auth login` por conta própria.** São interativos e mudam a autorização da pessoa. Sugira que ela digite no prompt, com o prefixo `!`, por exemplo: `! gh auth refresh -s read:org`.
- Ordem das causas mais comuns:
  - `gh` ausente ou deslogado: instalar em https://cli.github.com e `! gh auth login`.
  - Falta de escopo `read:org`: `! gh auth refresh -s read:org`.
  - Org com SSO: a pessoa autoriza o token do `gh` em https://github.com/settings/connections/applications (ou `! gh auth refresh`) e roda de novo.
  - Org não encontrada: o login precisa estar entre as orgs listadas sem `--org`. Se o script acrescentar o aviso de SSO, a org pode estar bloqueada por SSO: autorizar o token e rodar de novo.
- Tokens de app ou fine-grained passam na checagem de escopo sem que `read:org` seja verificado; se for o caso, a falha aparece só nas consultas à org. Sugira usar o login normal do `gh`.
- Se `dados.json` estiver ausente ou inválido, `montar` avisa; rode `coletar` de novo.

## 4. Regras dos textos

Todos os números vêm exclusivamente de `dados.json`. Não invente, não arredonde para parecer maior, não estime. Se `window.partial` for `true`, deixe claro que o ano está em andamento (ex.: "até 14 dez", usando `window.to`). Respeite `limits` e use a frase sobre commits que estiver lá (por padrão, commits vêm da branch padrão e das branches de integração, como develop, staging e release; com `--so-padrao`, só da branch padrão). Também: reviews não entram no calendário e linguagens vêm dos repos onde a pessoa commitou. Nada de nomes de repo, PR, colega ou código. Sem bajulação.

- **Org oculta:** se `org` for `null` em `dados.json` (`--sem-org`), nunca cite nome, login nem descrição da org em nenhum texto; diga "minha org" / "sua org".

- **`nota.txt`** (cartão "Uma nota do observatório"): voz de observador, na 2ª pessoa ("Seu céu de 2026 teve..."). 3 a 5 frases, no máximo 400 caracteres, só agregados, termina olhando para o próximo ano. Nunca finja ter acompanhado o trabalho: nada de "eu vi você...".
- **`legenda-stories.txt`**: 1ª pessoa, curta e casual, no máximo 280 caracteres.
- **`legenda-linkedin.txt`**: 1ª pessoa, profissional, no máximo 1.300 caracteres. Sem "humildemente", "jornada", "feliz em compartilhar" nem autopromoção exagerada. No máximo 3 hashtags.
- Texto puro em PT-BR, sem markdown. Confira o tamanho de cada arquivo antes de montar.
- Não use a palavra "Wrapped" em nenhum texto.

## 5. Entrega

Responda à pessoa com:

1. O caminho do HTML gerado.
2. Os 3 números mais fortes (de `dados.json`) e a persona (`persona.name`).
3. Como navegar: setas do teclado ou clique nas laterais; o seletor "stories / linkedin" no topo troca a proporção.
4. Como salvar: o ícone no topo de cada cartão baixa o PNG; "Salvar pra story" baixa os PNGs de abertura, commits, persona e pôster (não todos os cartões); "Baixar todos (ZIP)" baixa todos os cartões de stories numerados em ordem (no celular, abre o compartilhar com os PNGs); "Baixar carrossel (PDF)" gera o PDF para o LinkedIn; "Salvar pôster 4:5" baixa o pôster.
5. Aviso: use Chrome ou Edge no computador (testados); Firefox deve funcionar, ainda não verificado. No Safari o navegador pode bloquear a imagem; no iPhone todos os navegadores usam o motor do Safari, então exporte no computador.
6. As legendas escritas (ou onde estão, e que há botão "Copiar legenda" no pôster) e o lembrete de que os números podem ser conferidos na busca do GitHub (consultas no README.pt-BR.md, seção "Como conferir os números"); o gráfico do perfil filtrado pela org não serve, porque esconde contribuições em repos privados.

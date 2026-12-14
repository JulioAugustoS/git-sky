# git-sky

Plugin do Claude Code que monta a retrospectiva do seu ano no GitHub, para uma organização, como cartões de story (PNG 1080×1920) e um carrossel de LinkedIn (PDF 1080×1350), no tema "Observatório": commits viram estrelas, dias ativos viram noites de céu aberto. Tudo roda na sua máquina.

*English summary: a Claude Code plugin that builds your yearly GitHub retrospective for one org as story cards (PNG) and a LinkedIn PDF carousel. It only reads your own data through `gh`, sends nothing anywhere, and never stores repo names. Texts are in Brazilian Portuguese.*

## Exemplo

Dados fictícios (pessoa e org inventadas):

<p>
  <img src="docs/assets/exemplo-mapa.png" width="240" alt="Cartão do mapa celeste">
  <img src="docs/assets/exemplo-commits.png" width="240" alt="Cartão de commits">
  <img src="docs/assets/exemplo-poster.png" width="240" alt="Pôster resumo">
</p>

## Instalação

No Claude Code:

```
/plugin marketplace add JulioAugustoS/git-sky
/plugin install git-sky@git-sky
```

## Uso

Comando: `/git-sky:generate`. Também dispara por linguagem natural: "faz meu git-sky", "minha retrospectiva do github", "git-sky da org X".

O fluxo:

1. O Claude lista as orgs em que você contribuiu no ano e pergunta qual usar.
2. Coleta os números via `gh` e grava `dados.json` em `~/git-sky/`.
3. Escreve a nota e as legendas (stories e LinkedIn) só com os números do `dados.json`.
4. Monta `git-sky-<org>-<ano>.html` (com `--sem-org`: `git-sky-voce-<ano>.html`) e abre no navegador.

Navegue com as setas do teclado ou clicando nas laterais. O seletor "stories / linkedin" troca a proporção. Salve cada cartão pelo ícone no topo, ou use os botões do pôster final ("Salvar pra story", que exporta abertura, commits, persona e pôster; "Baixar todos (ZIP)", com todos os cartões de stories numerados em ordem (01-abertura.png, 02-…; no celular abre o compartilhar com os PNGs); "Baixar carrossel (PDF)"; "Salvar pôster 4:5"; "Copiar legenda"). Cartões sem dado somem, exceto abertura, mapa e pôster.

Você também pode rodar o script direto:

```
python3 skills/generate/scripts/gitsky.py coletar                # lista as orgs
python3 skills/generate/scripts/gitsky.py coletar --org <login>  # --ano, --tz, --saida, --sem-org
python3 skills/generate/scripts/gitsky.py montar --abrir         # --saida
```

`--sem-org` esconde o nome e o avatar da org (vira "sua org").

## Requisitos

- [GitHub CLI](https://cli.github.com) (`gh`) instalado e logado.
- Escopo `read:org` no token do `gh`. Se faltar, o script avisa; rode `gh auth refresh -s read:org`.
- Tokens de app ou fine-grained passam na checagem de escopo sem que o `read:org` seja verificado. Se for o seu caso, a falha aparece só ao consultar a org; use o login normal do `gh`.
- Orgs com SSO: autorize o token do `gh` em https://github.com/settings/connections/applications.
- Python 3.9 ou mais novo. Só biblioteca padrão, nada de `pip install`.
- Para exportar imagens: Chrome ou Edge (testados); Firefox deve funcionar, ainda não verificado. De preferência no computador.
- Testado em macOS e Linux.

## Privacidade

- Os dados vêm só do `gh` da sua conta (apenas o seu usuário). Nenhum token novo, nenhum servidor, nada é enviado.
- O que entra no `dados.json` e nos cartões: números agregados (commits, PRs, reviews, issues, quantidade de repos, linhas, calendário de atividade, horário de pico, percentual por linguagem), seu nome/login e, por padrão, nome e avatar da org.
- O que nunca entra: nome de repositório, título de PR/commit/issue, nome ou login de colegas, código, branches. Nomes de repo existem só em memória durante a coleta.
- O HTML final não faz nenhuma requisição externa: fontes e imagens vão embutidas.
- O script só escreve na pasta de saída (padrão `~/git-sky/`).
- Nada é publicado por você nem pelo plugin; você decide o que postar.

## Como conferir os números

Como nenhum nome de repo é gravado, a conferência é pela própria busca do GitHub, a mesma fonte da coleta. Em github.com/search, troque `<org>` e as datas pela sua janela:

- PRs: `author:@me org:<org> type:pr created:2026-01-01..2026-12-31` (acrescente `is:merged` para os mergeados)
- PRs revisados: `reviewed-by:@me -author:@me org:<org> type:pr created:2026-01-01..2026-12-31`
- Issues: `author:@me org:<org> type:issue created:2026-01-01..2026-12-31`
- Commits (aba Commits): `author:<seu-login> org:<org> author-date:2026-01-01..2026-12-31`

Os totais devem bater com o `dados.json`, respeitando os limites abaixo. O gráfico verde do perfil filtrado pela org não serve para conferir: ele esconde contribuições em repos privados.

## Limites

- Commits vêm da busca do GitHub, que indexa só a branch padrão de cada repo; squash merge conta 1 commit.
- O calendário soma commits, PRs abertos e issues (reviews não têm data). Ele pode não bater com o gráfico verde do seu perfil, que esconde contribuições em repos privados como "restritas".
- A busca do GitHub limita 30 consultas de commits por minuto: a coleta espaça as chamadas e leva alguns minutos numa org grande.
- Linguagens vêm dos repos onde você commitou, não do código que você escreveu. O top 5 pode somar menos de 100%.
- "PRs revisados" conta PRs distintos; o total de reviews aparece como número secundário.
- Ano em andamento: os cartões indicam "até" a data da coleta.
- Exportar no iPhone pode falhar em qualquer navegador do iOS, porque todos usam o WebKit. Use um computador.
- Firefox deve funcionar, ainda não verificado; Safari no desktop também não foi verificado. O alvo testado é Chrome/Edge.

## Créditos e licença

Feito por @JulioAugustoS. A técnica de exportação em imagem foi inspirada no [claude-wrapped](https://github.com/leolegends/claude-wrapped) de @leolegends / @feBittar (MIT). Fontes: Instrument Serif e JetBrains Mono, sob a SIL Open Font License (ver `skills/generate/assets/fonts/OFL.txt`). Código sob licença MIT (ver `LICENSE`).

Projeto não oficial, sem vínculo com o GitHub, Inc.

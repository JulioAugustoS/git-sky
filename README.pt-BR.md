# git-sky

[English](README.md) · **Português (Brasil)**

[![tests](https://github.com/JulioAugustoS/git-sky/actions/workflows/tests.yml/badge.svg)](https://github.com/JulioAugustoS/git-sky/actions/workflows/tests.yml)
[![licença: MIT](https://img.shields.io/badge/license-MIT-ece4cc.svg)](LICENSE)
![python 3.9+](https://img.shields.io/badge/python-3.9%2B-1a1c3a.svg)
![plugin do Claude Code](https://img.shields.io/badge/Claude%20Code-plugin-07081a.svg)

Plugin do Claude Code que transforma o seu ano no GitHub, recortado por uma organização, em cartões de story do Instagram (PNG 1080×1920) e num carrossel de LinkedIn (PDF 1080×1350), no tema "Observatório": commits viram estrelas, dias ativos viram noites de céu aberto. Tudo roda na sua máquina.

## Exemplo

Dados fictícios (pessoa e org inventadas):

<p>
  <img src="docs/assets/exemplo-mapa.png" width="240" alt="Cartão do mapa celeste: o ano de atividade desenhado como estrelas">
  <img src="docs/assets/exemplo-commits.png" width="240" alt="Cartão de commits com o total em destaque">
  <img src="docs/assets/exemplo-poster.png" width="240" alt="Pôster resumo com os principais números do ano">
</p>

## Instalação

No Claude Code:

```
/plugin marketplace add JulioAugustoS/git-sky
/plugin install git-sky@git-sky
```

Para atualizar depois:

```
/plugin marketplace update git-sky
/plugin update git-sky@git-sky
```

## Uso

Rode `/git-sky:generate` ou peça em linguagem natural ("faz meu git-sky", "minha retrospectiva do github").

O que acontece:

1. O Claude lista as orgs em que você contribuiu no ano e pergunta qual usar.
2. Coleta os números via `gh` e grava `dados.json` em `~/git-sky/`. Numa org grande leva alguns minutos (limite de consultas da busca do GitHub).
3. Escreve uma nota curta e duas legendas (stories e LinkedIn) usando só os números do `dados.json`.
4. Monta `git-sky-<org>-<ano>.html` (ou `git-sky-voce-<ano>.html` com `--sem-org`) e abre no navegador.

Na página, navegue pelas setas do teclado ou clicando nas laterais; o seletor "stories / linkedin" troca a proporção. O ícone de download em cada cartão salva aquele cartão em PNG. O pôster final tem:

| Botão | O que faz |
|---|---|
| Salvar pra story | Abertura, commits, persona e pôster em PNG de story |
| Baixar todos (ZIP) | Todos os cartões de stories, numerados em ordem (`01-abertura.png`, `02-…`); no celular abre a folha de compartilhar |
| Baixar carrossel (PDF) | Carrossel do LinkedIn (suba como documento) |
| Salvar pôster 4:5 | O pôster para o LinkedIn |
| Copiar legenda | Copia a legenda do modo atual |

Cartões sem dado somem, exceto abertura, mapa celeste e pôster.

Também dá para rodar o script direto, a partir de um clone deste repositório:

```
python3 skills/generate/scripts/gitsky.py coletar                # lista as orgs
python3 skills/generate/scripts/gitsky.py coletar --org <login>  # --ano, --tz, --saida, --sem-org, --branches, --so-padrao
python3 skills/generate/scripts/gitsky.py montar --abrir         # --saida
```

`--sem-org` esconde o nome e o avatar da org (vira "sua org").

Além da branch padrão, por padrão entram os commits das branches de integração: `develop, dev, development, staging, stg, stage, homolog, hml, qa, release, release/*, releases/*` (glob, sem diferenciar maiúsculas). `--branches "develop,stg,release/*"` substitui essa lista; `--so-padrao` lê só a branch padrão (comportamento da 0.2.x). Os dois juntos dão erro.

## Requisitos

- [GitHub CLI](https://cli.github.com) (`gh`) instalado e logado, com o escopo `read:org`. Se faltar, o script avisa; rode `gh auth refresh -s read:org`.
- Tokens de app ou fine-grained passam na checagem de escopo sem que o `read:org` seja verificado; nesse caso a falha só aparece ao consultar a org. Prefira o `gh auth login` normal.
- Orgs com SSO (SAML): autorize o token do `gh` em https://github.com/settings/connections/applications.
- Python 3.9 ou mais novo. Só biblioteca padrão, nada de `pip install`.
- Para exportar as imagens: Chrome ou Edge no computador (testados). Firefox deve funcionar, ainda não verificado.
- Testado em macOS e Linux.

## Privacidade

- Os dados vêm só da sua sessão do `gh` (o seu usuário). Nenhum token novo, nenhum servidor, nada é enviado.
- O que entra no `dados.json` e nos cartões: números agregados (commits, PRs, reviews, issues, quantidade de repos, linhas alteradas, calendário de atividade, horário de pico, percentual por linguagem), seu nome/login e, por padrão, nome e avatar da org.
- O que nunca entra: nome de repositório, título de PR/commit/issue, nome ou login de colegas, código, branches. Nomes de repo existem só em memória durante a coleta.
- O HTML gerado não faz nenhuma requisição externa: fontes e imagens vão embutidas.
- O script só escreve na pasta de saída (padrão `~/git-sky/`).
- Nada é publicado por você. Você decide o que compartilhar.

## Como conferir os números

Como nenhum nome de repo é gravado, a conferência é pela busca do GitHub, a mesma fonte que o plugin usa. Em github.com/search, troque `<org>` e as datas pela sua janela:

- PRs: `author:@me org:<org> type:pr created:2026-01-01..2026-12-31` (acrescente `is:merged` para os mergeados)
- PRs revisados: `reviewed-by:@me -author:@me org:<org> type:pr created:2026-01-01..2026-12-31`
- Issues: `author:@me org:<org> type:issue created:2026-01-01..2026-12-31`
- Commits (aba Commits): `author:<seu-login> org:<org> author-date:2026-01-01..2026-12-31`

O gráfico verde do perfil filtrado pela org não serve de referência: ele esconde contribuições em repositórios privados como "restritas".

## Limites

- Commits vêm da branch padrão (busca de commits do GitHub, que só indexa ela) e das branches de integração (`develop`, `staging`, `release/*`…) dos repositórios onde você tem atividade (commits ou PRs na janela). Merge commits dessas branches não contam. O mesmo commit em várias branches conta uma vez (mesmo SHA, ou mesma data de autoria e título, o que cobre rebase e cherry-pick). Squash merge conta 1 commit, e squash de release (N commits viram um novo em outra branch) pode contar 1 a mais. Repositório com mais de 1.000 branches é lido só em parte.
- A conferência pela busca abaixo só cobre a branch padrão, então o total de commits pode ficar acima do número da aba Commits.
- O calendário soma commits, PRs abertos e issues (reviews não têm data confiável aqui).
- O GitHub permite 30 buscas de commits por minuto, então a coleta é espaçada e leva alguns minutos numa org grande.
- Linguagens vêm dos repositórios onde você commitou, não do código que você escreveu. O top 5 pode somar menos de 100%.
- "PRs revisados" conta PRs distintos; o total de reviews aparece como número secundário.
- Ano em andamento: os cartões dizem "até" a data da coleta.
- Exportar no iPhone pode falhar em qualquer navegador do iOS (todos usam WebKit). Use um computador.
- Firefox e Safari no desktop ainda não foram verificados.

## Contribuindo

Issues e pull requests são bem-vindos. Veja o [CONTRIBUTING.md](CONTRIBUTING.md) para rodar os testes e o [SECURITY.md](SECURITY.md) para reportar uma vulnerabilidade de forma privada. Este projeto segue um [Código de Conduta](CODE_OF_CONDUCT.md).

## Créditos e licença

Feito por [@JulioAugustoS](https://github.com/JulioAugustoS). A técnica de exportação em imagem foi inspirada no [claude-wrapped](https://github.com/leolegends/claude-wrapped) de @leolegends / @feBittar (MIT). Fontes: Instrument Serif e JetBrains Mono, sob a SIL Open Font License (ver `skills/generate/assets/fonts/OFL.txt`). Código sob a [Licença MIT](LICENSE).

Projeto não oficial, sem vínculo com o GitHub, Inc.

# git-sky

**English** · [Português (Brasil)](README.pt-BR.md)

[![tests](https://github.com/JulioAugustoS/git-sky/actions/workflows/tests.yml/badge.svg)](https://github.com/JulioAugustoS/git-sky/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-ece4cc.svg)](LICENSE)
![python 3.9+](https://img.shields.io/badge/python-3.9%2B-1a1c3a.svg)
![Claude Code plugin](https://img.shields.io/badge/Claude%20Code-plugin-07081a.svg)

A Claude Code plugin that turns your year on GitHub — scoped to one organization — into Instagram story cards (PNG 1080×1920) and a LinkedIn carousel (PDF 1080×1350), in an "Observatory" theme: commits become stars, active days become clear nights. Everything runs on your machine.

> The cards, captions and the plugin's messages are in **Brazilian Portuguese (PT-BR)**.

## Example

Fictional data (made-up person and org):

<p>
  <img src="docs/assets/exemplo-mapa.png" width="240" alt="Sky map card: a year of activity drawn as stars">
  <img src="docs/assets/exemplo-commits.png" width="240" alt="Commits card with a large commit count">
  <img src="docs/assets/exemplo-poster.png" width="240" alt="Summary poster with the year's main numbers">
</p>

## Install

In Claude Code:

```
/plugin marketplace add JulioAugustoS/git-sky
/plugin install git-sky@git-sky
```

To update later:

```
/plugin marketplace update git-sky
/plugin update git-sky@git-sky
```

## Usage

Run `/git-sky:generate`, or just ask in natural language ("faz meu git-sky", "my GitHub retrospective").

What happens:

1. Claude lists the orgs you contributed to this year and asks which one to use.
2. It collects your numbers through `gh` and writes `dados.json` to `~/git-sky/`. On a large org this takes a few minutes (GitHub search rate limits).
3. It writes a short note and two captions (stories and LinkedIn) using only the numbers in `dados.json`.
4. It builds `git-sky-<org>-<year>.html` (or `git-sky-voce-<year>.html` with `--sem-org`) and opens it in your browser.

In the page, use the arrow keys or click the sides to navigate; the "stories / linkedin" switch changes the aspect ratio. The download icon on each card saves that card as PNG. The final poster has:

| Button | What it does |
|---|---|
| Salvar pra story | Opening, commits, persona and poster as story PNGs |
| Baixar todos (ZIP) | Every story card, numbered in order (`01-abertura.png`, `02-…`); on mobile it opens the share sheet instead |
| Baixar carrossel (PDF) | LinkedIn carousel (upload it as a document) |
| Salvar pôster 4:5 | The poster for LinkedIn |
| Copiar legenda | Copies the caption for the current mode |

Cards with no data are hidden, except the opening, the sky map and the poster.

You can also run the script directly from a clone of this repo:

```
python3 skills/generate/scripts/gitsky.py coletar                # list your orgs
python3 skills/generate/scripts/gitsky.py coletar --org <login>  # --ano, --tz, --saida, --sem-org, --branches, --so-padrao
python3 skills/generate/scripts/gitsky.py montar --abrir         # --saida
```

`--sem-org` hides the org's name and avatar (it becomes "sua org").

Besides the default branch, commits on integration branches are counted by default: `develop, dev, development, staging, stg, stage, homolog, hml, qa, release, release/*, releases/*` (glob, case-insensitive). `--branches "develop,stg,release/*"` replaces that list; `--so-padrao` reads only the default branch (0.2.x behavior). They cannot be used together.

## Requirements

- [GitHub CLI](https://cli.github.com) (`gh`) installed and logged in, with the `read:org` scope. If it's missing the script tells you; run `gh auth refresh -s read:org`.
- App or fine-grained tokens pass the scope check without `read:org` being verified; if that's your case, errors only show up when querying the org. Prefer the regular `gh auth login`.
- Orgs with SAML SSO: authorize the `gh` token at https://github.com/settings/connections/applications.
- Python 3.9 or newer. Standard library only, no `pip install`.
- Exporting images: Chrome or Edge on a computer (tested). Firefox should work but is not verified yet.
- Tested on macOS and Linux.

## Privacy

- Data comes only from your own `gh` session (your user). No new token, no server, nothing is uploaded.
- What goes into `dados.json` and the cards: aggregate numbers (commits, PRs, reviews, issues, number of repos, lines changed, activity calendar, peak hour, language share), your name/login and, by default, the org's name and avatar.
- What never goes in: repository names, PR/commit/issue titles, colleagues' names or logins, code, branches. Repository names only exist in memory during collection.
- The generated HTML makes no external requests: fonts and images are embedded.
- The script only writes to the output folder (default `~/git-sky/`).
- Nothing is posted for you. You decide what to share.

## Checking the numbers

Since no repository names are stored, you can check the totals with GitHub search, which is the same source the plugin uses. On github.com/search, replace `<org>` and the dates with your window:

- PRs: `author:@me org:<org> type:pr created:2026-01-01..2026-12-31` (add `is:merged` for merged ones)
- Reviewed PRs: `reviewed-by:@me -author:@me org:<org> type:pr created:2026-01-01..2026-12-31`
- Issues: `author:@me org:<org> type:issue created:2026-01-01..2026-12-31`
- Commits (Commits tab): `author:<your-login> org:<org> author-date:2026-01-01..2026-12-31`

The green contribution graph on your profile, filtered by org, is not a good reference: it hides contributions to private repositories as "restricted".

## Limits

- Commits come from the default branch (GitHub's commit search, which only indexes it) and from integration branches (`develop`, `staging`, `release/*`…) of the repositories where you have activity (commits or PRs in the window). Merge commits from those branches are not counted. The same commit on several branches counts once (same SHA, or same author date and title, which covers rebase and cherry-pick). A squash merge counts as one commit, and a release squash (N commits turned into a new one on another branch) may count one extra. A repository with more than 1,000 branches is only partly read.
- The search check below only covers the default branch, so the commit total can be higher than the Commits tab count.
- The calendar adds up commits, opened PRs and issues (reviews have no reliable date here).
- GitHub allows 30 commit searches per minute, so collection is paced and takes a few minutes on a large org.
- Languages come from the repositories you committed to, not from the code you wrote. The top 5 may add up to less than 100%.
- "Reviewed PRs" counts distinct PRs; the total number of reviews is shown as a secondary number.
- For a year still in progress, the cards say "até" (until) the collection date.
- Exporting on iPhone may fail in every iOS browser (they all use WebKit). Use a computer.
- Desktop Firefox and Safari are not verified yet.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for how to run the tests, and [SECURITY.md](SECURITY.md) to report a vulnerability privately. This project follows a [Code of Conduct](CODE_OF_CONDUCT.md).

## Credits and license

Made by [@JulioAugustoS](https://github.com/JulioAugustoS). The image export technique was inspired by [claude-wrapped](https://github.com/leolegends/claude-wrapped) by @leolegends / @feBittar (MIT). Fonts: Instrument Serif and JetBrains Mono, under the SIL Open Font License (see `skills/generate/assets/fonts/OFL.txt`). Code under the [MIT License](LICENSE).

Unofficial project, not affiliated with GitHub, Inc.

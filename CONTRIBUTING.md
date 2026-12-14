# Contributing to git-sky

Thanks for your interest! Bug reports, ideas and pull requests are welcome.

## Ground rules

- **Privacy first.** git-sky must never store or render repository names, PR/commit/issue titles, colleagues' names or logins, code or branch names. Only aggregate numbers. Any change that touches data collection needs a test proving nothing leaks.
- **No dependencies.** Python standard library only (3.9+), and the generated HTML must stay offline (no CDNs, no external requests).
- **Never commit real data.** Use the synthetic fixtures in `tests/fixtures/`. Don't attach real `dados.json` files to issues.
- User-facing text (cards, captions, CLI messages) is in Brazilian Portuguese. Code, comments and docs can be in English or Portuguese.

## Development setup

```bash
git clone https://github.com/JulioAugustoS/git-sky.git
cd git-sky
python3 -m unittest discover -s tests -v
```

Node.js is optional: if it's installed, the tests also validate the in-browser PDF and ZIP builders.

To try the plugin locally without installing it from the marketplace:

```bash
claude --plugin-dir .
```

Then run `/git-sky:generate`. To check the manifests:

```bash
claude plugin validate .
```

## Project layout

```
.claude-plugin/              plugin + marketplace manifests
skills/generate/SKILL.md     instructions Claude follows
skills/generate/scripts/     gitsky.py (CLI), collect.py, aggregate.py, persona.py, build.py, ghcli.py
skills/generate/assets/      template.html (cards + export) and fonts
tests/                       unittest suite and synthetic fixtures
```

## Pull requests

1. Fork and create a branch from `main`.
2. Write a failing test first, then the change.
3. Make sure `python3 -m unittest discover -s tests` passes.
4. Use [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:` …).
5. Update `CHANGELOG.md` and both READMEs (`README.md` and `README.pt-BR.md`) when behavior changes.

## Reporting bugs

Open an issue with the template. Include your OS, Python and `gh` versions, the command you ran and the error message. Remove any repository or organization names you don't want to make public.

# Security Policy

## Supported versions

Only the latest release on `main` receives fixes.

## Reporting a vulnerability

Please **do not open a public issue** for security problems, especially anything that could leak private data (repository names, PR titles, colleagues' names) into the generated files.

Report privately through GitHub: go to the repository's **Security** tab and click **Report a vulnerability**.

You should get a first response within 7 days. Once confirmed, a fix and a note in the changelog will follow.

## Scope

git-sky runs locally with your own `gh` credentials and makes no network requests other than to the GitHub API (collection) and GitHub avatar URLs. Issues in GitHub CLI, the GitHub API or Claude Code itself should be reported to their respective maintainers.

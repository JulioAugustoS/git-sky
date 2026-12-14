# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [0.3.1] - 2026-12-14

### Fixed
- `SKILL.md`: the text rules no longer say commits come only from the default branch; they now follow the commits sentence in `limits` (default + integration branches, or default only with `--so-padrao`).

## [0.3.0] - 2026-12-14

### Added
- Commits on integration branches are now counted, not only the default branch: `develop, dev, development, staging, stg, stage, homolog, hml, qa, release, release/*, releases/*` in repositories where you have activity, read through GraphQL commit history (no extra commit-search calls).
- `coletar --branches "develop,stg,release/*"` replaces the branch list; `coletar --so-padrao` keeps the 0.2.x behavior (default branch only).

### Changed
- Merge commits from integration branches are ignored, and the same commit across branches counts once (same SHA, or same author date and title for rebase/cherry-pick). A release squash may still count one extra; this is stated in `limits`.
- The `limits` sentence about commits now describes the branches that were read.

## [0.2.1] - 2026-12-14

### Added
- "Baixar todos (ZIP)" button on the poster: every story card in one ZIP, numbered in order (`01-abertura.png`, `02-…`). On mobile it opens the share sheet with the PNGs instead.

## [0.2.0] - 2026-12-14

### Changed
- Data collection now uses GitHub search (GraphQL search for PRs, reviews and issues; REST commit search for commits) instead of `contributionsCollection`, which hid contributions to private organization repositories as "restricted".
- Reviewed PRs exclude your own PRs (`reviewed-by:@me -author:@me`).
- Items are filtered to the year window in your timezone.

### Added
- Pacing and backoff for GitHub search rate limits, retries on transient errors.

## [0.1.0] - 2026-12-14

### Added
- First release: `/git-sky:generate` skill, org-scoped collection through `gh`, "Observatory" story cards (1080×1920), LinkedIn carousel PDF (1080×1350), note and caption suggestions, offline single-file HTML with in-browser PNG/PDF export.


# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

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


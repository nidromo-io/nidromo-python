# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/); versions follow [Semantic Versioning](https://semver.org/).

## [0.1.0] - 2026-12-12

### Added

- First release: typed client for the Nidromo API, generated from the public OpenAPI document (API version 0.4.0).
- One method per endpoint that works with an API key or without one (62 operations), keyword arguments with type hints.
- TypedDicts for every answer in `nidromo.types`, `py.typed` marker, checked with `mypy --strict`.
- Python standard library only (urllib), Python 3.10+.
- `NidromoError` with status, body and `retry_after`; `last_rate_limit` from the rate limit headers.
- `paginate()` for cursor pagination and `events()` for live streams (server-sent events).
- Published on GitHub only (not on PyPI yet).

[0.1.0]: https://github.com/nidromo-io/nidromo-python/releases/tag/v0.1.0

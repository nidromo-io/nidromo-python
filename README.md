# nidromo-python

[![CI](https://github.com/nidromo-io/nidromo-python/actions/workflows/ci.yml/badge.svg)](https://github.com/nidromo-io/nidromo-python/actions/workflows/ci.yml)
[![API status](https://status.nidromo.io/badge.svg)](https://status.nidromo.io)

Python client for the [Nidromo API](https://nidromo.io/docs/): fixtures, results, standings and live scores across many
sports. **Standard library only** (no dependencies), fully typed (`py.typed`, TypedDicts for every answer), Python 3.10+.
Generated from the public [OpenAPI document](https://nidromo.io/docs/nidromo.openapi.json).

## Installation

> **Not published on PyPI yet.** Install it from GitHub:

```sh
pip install "git+https://github.com/nidromo-io/nidromo-python@v0.1.0"
```

Or download the wheel from the [v0.1.0 release](https://github.com/nidromo-io/nidromo-python/releases/tag/v0.1.0) and run
`pip install nidromo-0.1.0-py3-none-any.whl`.

## Example

```python
import os
from nidromo import Nidromo

# Without a key only the example URLs listed at https://api.nidromo.io/v1/examples answer.
api = Nidromo(os.environ.get("NIDROMO_API_KEY"))

sports = api.list_sports()["data"]
table = api.get_standings(season="1add41dc-6835-4af1-8d9a-cdb254ec76b6")
for row in table["data"]:
    print(row["rank"], row["team"], row["points"])
```

Every endpoint has a method (`list_matches`, `get_match`, `get_standings`, `get_team_stats`, …) with typed keyword
arguments; parameters named like Python keywords get a trailing underscore (`from_`). Answer types live in
`nidromo.types`. Keep your key on the server: whoever has it uses your limits.

### Pagination

```python
for match in api.paginate(lambda cursor: api.list_matches(season=season, cursor=cursor)):
    print(match["scheduled_at"], match["home_team"], match["away_team"])
```

### Errors and limits

Any status other than 2xx raises `NidromoError` with `status`, `body`, `headers` and `retry_after` (seconds, on 429/503).
`api.last_rate_limit` holds the limits of the last answer (per minute, per day, plan, sports).

```python
import time
from nidromo import NidromoError

try:
    api.get_match(match_id)
except NidromoError as err:
    if err.status != 429:
        raise
    time.sleep(err.retry_after or 1)
```

### Live streams

```python
for msg in api.events(api.stream_live_match(match_id)):  # needs a plan with live data
    print(msg["event"], msg["data"])
```

Calendar and CSV endpoints answer text, PDF/Excel reports the open HTTP response (close it when done).
`api.request(method, path, path_params, query)` reaches any other path.

### Why no dependencies?

The client only needs plain HTTPS requests, JSON and a line reader for server-sent events, all of which the standard
library (`urllib`) covers. Staying dependency-free keeps installs small and conflict-free in any project, mirrors the
dependency-free JavaScript client, and leaves the HTTP stack to you: the methods are thin, so wrapping them in
`asyncio.to_thread` or calling the API through `httpx` yourself (`api.url(...)` builds the URL) stays easy.

## Development

```sh
python -m unittest discover -s tests                       # unit tests (local test server)
NIDROMO_LIVE=1 python -m unittest tests.test_live          # smoke test against the real API (keyless)
pip install mypy && mypy src/nidromo tests/typing_usage.py # type check (strict)
python scripts/generate.py --update-spec                   # download the current OpenAPI document and regenerate
python scripts/generate.py --check                         # generated files up to date?
```

`src/nidromo/types.py` and `src/nidromo/_api.py` are generated; change `scripts/generate.py` or
`src/nidromo/_client.py` instead.

## Links

- Documentation: https://nidromo.io/docs/
- API status: https://status.nidromo.io
- Examples: https://github.com/nidromo-io/nidromo-examples
- JavaScript/TypeScript client: https://github.com/nidromo-io/nidromo-js

## License

MIT (the client code). Data received from the API is subject to the [Nidromo terms](https://nidromo.io/terms/).

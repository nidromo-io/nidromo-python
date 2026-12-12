"""Checked with mypy --strict in CI (never executed): the public types work in user code."""
from typing import List

from nidromo import Nidromo, NidromoError
from nidromo.types import Match, StandingRow


def usage() -> None:
    api = Nidromo("nid_…")
    rows: List[StandingRow] = api.get_standings(season="id")["data"]
    for row in rows:
        print(row["rank"], row["team"], row["points"])

    page = api.list_matches(season="id", limit=10, from_="2026-12-01")
    first: Match = page["data"][0]
    print(first["home_team"], page["meta"]["next_cursor"])

    calendar: str = api.get_team_calendar_ics("team")
    print(calendar)
    for message in api.events(api.stream_live_match("match")):
        print(message["event"])

    try:
        api.get_match("id")
    except NidromoError as err:
        print(err.status, err.retry_after)

    api.get_standings()  # type: ignore[call-arg]  # the season is required

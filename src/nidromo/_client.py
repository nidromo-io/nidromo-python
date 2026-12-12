"""The transport of the Nidromo client: requests, errors, rate limits, pagination and live streams.

Only the Python standard library is used (urllib), so the package installs without dependencies.
"""
import json
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from http.client import HTTPResponse
from typing import Any, Callable, Dict, Iterator, List, Mapping, Optional, Protocol

VERSION = "0.1.0"
"""Version of this package."""
DEFAULT_BASE_URL = "https://api.nidromo.io"


class Headers(Protocol):
    """Response headers: a dict, or the headers of an urllib response."""

    def get(self, name: str, /) -> Optional[str]: ...


@dataclass(frozen=True)
class RateLimit:
    """The limits reported with an answer (RateLimit-* and X-Daily-* headers); None where a header was missing."""

    limit: Optional[int]
    remaining: Optional[int]
    reset: Optional[int]
    daily_limit: Optional[int]
    daily_remaining: Optional[int]
    daily_reset: Optional[int]
    retry_after: Optional[int]
    plan: Optional[str]
    sports: Optional[str]


def _header_int(headers: Headers, name: str) -> Optional[int]:
    value = headers.get(name)
    if value is None or value.strip() == "":
        return None
    try:
        return int(float(value))
    except ValueError:
        return None


def read_rate_limit(headers: Headers) -> RateLimit:
    """Reads the limits from the headers of an answer."""
    return RateLimit(
        limit=_header_int(headers, "RateLimit-Limit"),
        remaining=_header_int(headers, "RateLimit-Remaining"),
        reset=_header_int(headers, "RateLimit-Reset"),
        daily_limit=_header_int(headers, "X-Daily-Limit"),
        daily_remaining=_header_int(headers, "X-Daily-Remaining"),
        daily_reset=_header_int(headers, "X-Daily-Reset"),
        retry_after=_header_int(headers, "Retry-After"),
        plan=headers.get("X-Plan"),
        sports=headers.get("X-Sports"),
    )


class NidromoError(Exception):
    """An answer other than 2xx: status, the parsed body (or its text), the headers and the reported limits."""

    def __init__(self, status: int, body: Any, headers: Headers, rate_limit: RateLimit) -> None:
        error = body.get("error") if isinstance(body, dict) else None
        super().__init__("Nidromo API %d: %s" % (status, error if isinstance(error, str) else "HTTP %d" % status))
        self.status = status
        self.body = body
        self.headers = headers
        self.rate_limit = rate_limit
        self.retry_after = rate_limit.retry_after
        """Seconds to wait before trying again (429, 503), or None."""


def _query_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (list, tuple)):
        return ",".join(_query_value(v) for v in value)
    return str(value)


class NidromoClient:
    """The transport of the client; the endpoint methods are in :class:`nidromo.Nidromo`."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: str = DEFAULT_BASE_URL,
        timeout: float = 30.0,
        headers: Optional[Mapping[str, str]] = None,
    ) -> None:
        """
        Args:
            api_key: Your API key (``nid_…``). Without one only the keyless example URLs (listed at ``/v1/examples``)
                and the public paths (status, coverage, plans) answer.
            base_url: Default ``https://api.nidromo.io``.
            timeout: Seconds until a request is given up (not for live streams and files, which have none).
            headers: Extra headers sent with every request.
        """
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.last_rate_limit: Optional[RateLimit] = None
        """The limits reported with the last answer (also after an error)."""
        self._api_key = api_key or None
        self._headers = dict(headers or {})

    def url(self, path: str, path_params: Optional[Mapping[str, Any]] = None, query: Optional[Mapping[str, Any]] = None) -> str:
        """The URL of a path with its path and query parameters filled in (None values are left out)."""
        filled = path
        for name, value in (path_params or {}).items():
            if value is None or value == "":
                raise TypeError("missing path parameter %s" % name)
            filled = filled.replace("{%s}" % name, urllib.parse.quote(str(value), safe=""))
        pairs = [(k, _query_value(v)) for k, v in (query or {}).items() if v is not None]
        return self.base_url + filled + ("?" + urllib.parse.urlencode(pairs) if pairs else "")

    def request(
        self,
        method: str,
        path: str,
        path_params: Optional[Mapping[str, Any]] = None,
        query: Optional[Mapping[str, Any]] = None,
        body: Any = None,
        as_: str = "json",
    ) -> Any:
        """Any path of the API (the endpoint methods use it).

        Args:
            as_: "json" (parsed answer), "text", or "response" (the open HTTP response; close it when done).
        """
        url = self.url(path, path_params, query)
        headers = {"Accept": "application/json" if as_ == "json" else "*/*", "User-Agent": "nidromo-python/" + VERSION}
        headers.update(self._headers)
        if self._api_key:
            headers["Authorization"] = "Bearer " + self._api_key
        data: Optional[bytes] = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, method=method, headers=headers)
        try:
            # a live stream may stay quiet for longer than any timeout: raw responses have none
            res: HTTPResponse = urllib.request.urlopen(req, timeout=None if as_ == "response" else self.timeout)
        except urllib.error.HTTPError as err:
            raw = err.read().decode("utf-8", "replace")
            rate_limit = read_rate_limit(err.headers)
            self.last_rate_limit = rate_limit
            try:
                parsed: Any = json.loads(raw)
            except ValueError:
                parsed = raw
            raise NidromoError(err.code, parsed, err.headers, rate_limit) from None
        self.last_rate_limit = read_rate_limit(res.headers)
        if as_ == "response":
            return res
        with res:
            text = res.read().decode("utf-8")
        if as_ == "text":
            return text
        return json.loads(text) if text else None

    def paginate(self, fetch_page: Callable[[Optional[str]], Any]) -> Iterator[Any]:
        """Every item of a list, page after page.

        ``fetch_page(cursor)`` loads one page (cursor None for the first); lists answer ``meta.next_cursor`` until the
        last page::

            for match in api.paginate(lambda cursor: api.list_matches(season=season, cursor=cursor)):
                print(match["home_team"], match["away_team"])
        """
        cursor: Optional[str] = None
        while True:
            page = fetch_page(cursor)
            for item in page.get("data") or []:
                yield item
            cursor = (page.get("meta") or {}).get("next_cursor")
            if not cursor:
                return

    def events(self, response: Any) -> Iterator[Dict[str, Any]]:
        """The messages of a live stream (the response of ``stream_live_match`` or ``stream_live_scope``) as they arrive.

        Each message is ``{"id", "event", "data"}`` with data parsed from JSON; pass the last id as ``last_event_id`` to
        resume. Comment lines are skipped; the response is closed at the end or when you leave the loop.
        """
        msg_id: Optional[str] = None
        event = "message"
        data: List[str] = []

        def flush() -> Optional[Dict[str, Any]]:
            if not data:
                return None
            text = "\n".join(data)
            try:
                parsed: Any = json.loads(text)
            except ValueError:
                parsed = text
            return {"id": msg_id, "event": event, "data": parsed}

        try:
            for raw in response:
                line = raw.decode("utf-8").rstrip("\r\n")
                if line == "":
                    message = flush()
                    if message is not None:
                        yield message
                    event, data = "message", []
                    continue
                if line.startswith(":"):
                    continue
                field, _, value = line.partition(":")
                if value.startswith(" "):
                    value = value[1:]
                if field == "data":
                    data.append(value)
                elif field == "event":
                    event = value
                elif field == "id":
                    msg_id = value
            message = flush()
            if message is not None:
                yield message
        finally:
            response.close()

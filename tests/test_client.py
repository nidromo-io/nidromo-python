"""Unit tests against a local HTTP server (no network needed)."""
import json
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, List, Tuple
from urllib.parse import parse_qs, urlparse

from nidromo import API_VERSION, VERSION, Nidromo, NidromoError

# path -> (status, headers, body); the handler records every request
ROUTES: Dict[str, Tuple[int, Dict[str, str], bytes]] = {}
REQUESTS: List[Dict[str, Any]] = []


class Handler(BaseHTTPRequestHandler):
    def _answer(self) -> None:
        length = int(self.headers.get("Content-Length") or 0)
        body = self.rfile.read(length) if length else b""
        REQUESTS.append({"method": self.command, "path": self.path, "headers": dict(self.headers), "body": body})
        parsed = urlparse(self.path)
        key = parsed.path
        if key == "/v1/matches" and "cursor" in parse_qs(parsed.query):
            key += "?cursor=" + parse_qs(parsed.query)["cursor"][0]
        status, headers, payload = ROUTES.get(key, (200, {"Content-Type": "application/json"}, b'{"data": null}'))
        self.send_response(status)
        for k, v in headers.items():
            self.send_header(k, v)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    do_GET = _answer
    do_POST = _answer

    def log_message(self, *args: Any) -> None:
        pass


def jsonr(body: Any, status: int = 200, **headers: str) -> Tuple[int, Dict[str, str], bytes]:
    return status, {"Content-Type": "application/json", **headers}, json.dumps(body).encode()


class ClientTest(unittest.TestCase):
    server: ThreadingHTTPServer

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.base = "http://127.0.0.1:%d/" % cls.server.server_address[1]

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()

    def setUp(self) -> None:
        ROUTES.clear()
        REQUESTS.clear()
        self.api = Nidromo("nid_test", base_url=self.base)

    def test_versions(self) -> None:
        self.assertEqual(VERSION, "0.1.0")
        self.assertRegex(API_VERSION, r"^\d+\.\d+\.\d+$")

    def test_query_path_and_key(self) -> None:
        ROUTES["/v1/matches"] = jsonr({"data": [], "meta": {"next_cursor": None}})
        self.api.list_matches(season="abc", limit=10, official=True, status=None)
        req = REQUESTS[0]
        self.assertEqual(req["path"], "/v1/matches?season=abc&official=true&limit=10")
        self.assertEqual(req["headers"]["Authorization"], "Bearer nid_test")
        self.assertEqual(req["headers"]["User-Agent"], "nidromo-python/0.1.0")

    def test_path_parameter_is_encoded(self) -> None:
        self.api.get_team("a/b c")
        self.assertEqual(REQUESTS[0]["path"], "/v1/teams/a%2Fb%20c")
        with self.assertRaises(TypeError):
            self.api.get_team("")

    def test_keyword_parameters_get_an_underscore(self) -> None:
        self.api.list_matches(from_="2026-12-01", to="2026-12-31")
        self.assertEqual(REQUESTS[0]["path"], "/v1/matches?from=2026-12-01&to=2026-12-31")

    def test_no_key_no_header(self) -> None:
        Nidromo(base_url=self.base).list_sports()
        self.assertNotIn("Authorization", REQUESTS[0]["headers"])

    def test_json_body(self) -> None:
        ROUTES["/v1/reports"] = jsonr({"data": {"id": "r1"}}, 201)
        res = self.api.create_report({"kind": "other", "description": "Something is wrong here."})
        self.assertEqual(res, {"data": {"id": "r1"}})
        self.assertEqual(REQUESTS[0]["method"], "POST")
        self.assertEqual(REQUESTS[0]["headers"]["Content-Type"], "application/json")
        self.assertEqual(json.loads(REQUESTS[0]["body"]), {"kind": "other", "description": "Something is wrong here."})

    def test_rate_limit_headers(self) -> None:
        ROUTES["/v1/sports"] = jsonr({"data": []}, **{"RateLimit-Limit": "60", "RateLimit-Remaining": "59",
                                                      "X-Daily-Limit": "1000", "X-Plan": "starter"})
        self.api.list_sports()
        rl = self.api.last_rate_limit
        assert rl is not None
        self.assertEqual((rl.limit, rl.remaining, rl.daily_limit, rl.plan, rl.retry_after), (60, 59, 1000, "starter", None))

    def test_error(self) -> None:
        ROUTES["/v1/sports"] = jsonr({"error": "rate limit exceeded"}, 429, **{"Retry-After": "7"})
        with self.assertRaises(NidromoError) as ctx:
            self.api.list_sports()
        err = ctx.exception
        self.assertEqual(err.status, 429)
        self.assertEqual(err.retry_after, 7)
        self.assertEqual(err.body, {"error": "rate limit exceeded"})
        self.assertEqual(str(err), "Nidromo API 429: rate limit exceeded")

    def test_error_text_body(self) -> None:
        ROUTES["/v1/status"] = (502, {"Content-Type": "text/plain"}, b"bad gateway")
        with self.assertRaises(NidromoError) as ctx:
            self.api.get_status()
        self.assertEqual(ctx.exception.body, "bad gateway")
        self.assertIn("HTTP 502", str(ctx.exception))

    def test_text_and_raw_answers(self) -> None:
        ROUTES["/v1/teams/t1/calendar.ics"] = (200, {"Content-Type": "text/calendar"}, b"BEGIN:VCALENDAR")
        ROUTES["/v1/teams/t1/season-report.pdf"] = (200, {"Content-Type": "application/pdf"}, b"%PDF")
        self.assertEqual(self.api.get_team_calendar_ics("t1"), "BEGIN:VCALENDAR")
        res = self.api.get_team_season_report_pdf("t1", lang="en")
        with res:
            self.assertEqual(res.read(), b"%PDF")
        self.assertEqual(REQUESTS[1]["path"], "/v1/teams/t1/season-report.pdf?lang=en")

    def test_paginate(self) -> None:
        ROUTES["/v1/matches"] = jsonr({"data": [1, 2], "meta": {"next_cursor": "c2"}})
        ROUTES["/v1/matches?cursor=c2"] = jsonr({"data": [3], "meta": {"next_cursor": None}})
        items = list(self.api.paginate(lambda cursor: self.api.list_matches(season="s", cursor=cursor)))
        self.assertEqual(items, [1, 2, 3])
        self.assertEqual(len(REQUESTS), 2)

    def test_events(self) -> None:
        stream = (b": ping\n\nid: 1\nevent: snapshot\ndata: {\"matches\": []}\n\n"
                  b"id: 2\nevent: event\ndata: {\"type\": \"goal\"}\n\nevent: end\ndata: plain text\n")
        ROUTES["/v1/live/m1/stream"] = (200, {"Content-Type": "text/event-stream"}, stream)
        messages = list(self.api.events(self.api.stream_live_match("m1")))
        self.assertEqual(messages, [
            {"id": "1", "event": "snapshot", "data": {"matches": []}},
            {"id": "2", "event": "event", "data": {"type": "goal"}},
            {"id": "2", "event": "end", "data": "plain text"},
        ])

    def test_every_method_maps_to_a_request(self) -> None:
        import inspect

        names = [n for n, f in inspect.getmembers(Nidromo, inspect.isfunction)
                 if f.__qualname__.startswith("Nidromo.") and not n.startswith("_")]
        self.assertGreater(len(names), 40)
        for name in names:
            fn = getattr(self.api, name)
            params = [p for p in inspect.signature(fn).parameters.values()
                      if p.default is inspect.Parameter.empty and p.kind is not inspect.Parameter.VAR_KEYWORD]
            args = [{"kind": "other", "description": "x" * 10} if p.name == "body" else "x"
                    for p in params if p.kind is inspect.Parameter.POSITIONAL_OR_KEYWORD]
            kwargs = {p.name: "x" for p in params if p.kind is inspect.Parameter.KEYWORD_ONLY}
            res = fn(*args, **kwargs)
            if hasattr(res, "close"):
                res.close()
        self.assertEqual(len(REQUESTS), len(names))


if __name__ == "__main__":
    unittest.main()

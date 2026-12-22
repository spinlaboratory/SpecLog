"""Read-only JSON service for local dashboards and authenticated integrations."""

import argparse
from contextlib import closing
from hmac import compare_digest
import json
import os
from pathlib import Path
import sqlite3
from urllib.parse import parse_qs
from wsgiref.simple_server import make_server, WSGIRequestHandler

from .alarms.manager import AlarmHistory
from .config.settings import loggerConfig
from .storage.sqlite import DATABASE


class MonitoringAPI:
    def __init__(self, database, token):
        if not token or not token.isascii() or len(token) < 32 or any(c.isspace() for c in token):
            raise ValueError("Set SPECLOG_API_TOKEN to a random token of at least 32 ASCII characters")
        self.token = ("Bearer " + token).encode()
        self.path = Path(database)

    def __call__(self, environ, start_response):
        def send(status, data, extra=()):
            payload = json.dumps(data, allow_nan=False).encode()
            start_response(status, [("Content-Type", "application/json"),
                                    ("Cache-Control", "no-store"),
                                    ("Content-Length", str(len(payload))), *extra])
            return [payload]

        authorization = environ.get("HTTP_AUTHORIZATION", "").encode()
        if not compare_digest(authorization, self.token):
            return send("401 Unauthorized", {"error": "Unauthorized"},
                        [("WWW-Authenticate", "Bearer")])
        if environ["REQUEST_METHOD"] != "GET":
            return send("405 Method Not Allowed", {"error": "Read only"}, [("Allow", "GET")])
        route = environ["PATH_INFO"]
        if route not in {"/v1/latest", "/v1/history", "/v1/alarms", "/v1/health"}:
            return send("404 Not Found", {"error": "Unknown endpoint"})
        try:
            args = parse_qs(environ.get("QUERY_STRING", ""), max_num_fields=6, strict_parsing=True)
            limit = int(args.get("limit", ["100"])[0])
            after = int(args.get("after", ["0"])[0])
            if not 1 <= limit <= 1000 or not 0 <= after < 2**63:
                raise ValueError()
            if not self.path.exists():
                return send("503 Service Unavailable", {"error": "No database"})
            if route == "/v1/alarms":
                return send("200 OK", AlarmHistory(self.path).recent(limit, args.get("active") == ["1"]))
            with closing(sqlite3.connect(self.path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                db.row_factory = sqlite3.Row
                if route == "/v1/health":
                    row = db.execute("SELECT id,timestamp FROM batches ORDER BY id DESC LIMIT 1").fetchone()
                    return send("200 OK", {"last_batch": dict(row) if row else None})
                query = ("SELECT max(id) FROM batches" if route == "/v1/latest" else
                         "SELECT id FROM batches WHERE id>? ORDER BY id LIMIT ?")
                params = () if route == "/v1/latest" else (after, limit)
                rows = db.execute(
                    f"""SELECT m.batch_id,m.timestamp,d.name AS device,c.name AS channel,
                               c.unit,m.value,m.display_value,m.quality,m.warning
                        FROM measurements m JOIN channels c ON c.id=m.channel_id
                        JOIN devices d ON d.id=c.device_id
                        WHERE m.batch_id IN ({query}) ORDER BY m.batch_id,m.channel_id""", params
                )
                return send("200 OK", [dict(r) for r in rows])
        except ValueError:
            return send("400 Bad Request", {"error": "Invalid parameters"})
        except sqlite3.Error:
            return send("503 Service Unavailable", {"error": "Database unavailable"})


def create_app():
    config = loggerConfig(os.getenv("SPECLOG_CONFIG"))
    return MonitoringAPI(Path(config.settings["log_folder_location"]) / "LOG" / DATABASE,
                         os.getenv("SPECLOG_API_TOKEN"))


class LocalHandler(WSGIRequestHandler):
    timeout = 5


def main():
    parser = argparse.ArgumentParser(prog="SpecLog-api")
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    try:
        app = create_app()
    except ValueError as error:
        parser.error(str(error))
    with make_server("127.0.0.1", args.port, app, handler_class=LocalHandler) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()

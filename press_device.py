import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event, Lock

from storage import connect, initialize, transaction
from wire import JsonHandler, Problem, fields, loopback_server, running, text


DEVICE_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS presses ("
    "device_sequence INTEGER PRIMARY KEY, token TEXT NOT NULL UNIQUE, "
    "mark TEXT NOT NULL, back TEXT NOT NULL)"
)


class ReplyLost(Exception):
    pass


def read_presses(db):
    rows = db.execute("SELECT * FROM presses ORDER BY device_sequence")
    return [dict(row) for row in rows]


def press_once(db, token, mark, back, phase):
    with transaction(db, write=True):
        saved = db.execute("SELECT * FROM presses WHERE token = ?", (token,)).fetchone()
        if saved is not None:
            if (saved["mark"], saved["back"]) != (mark, back):
                raise Problem("device_token_conflict", 409)
            return 200, dict(saved)
        if phase == "before":
            raise ReplyLost
        written = db.execute("INSERT INTO presses (token, mark, back) VALUES (?, ?, ?)",
                             (token, mark, back))
        result = {"device_sequence": written.lastrowid, "token": token, "mark": mark, "back": back}
    if phase == "after":
        raise ReplyLost
    return 201, result


class DeviceHandler(JsonHandler):
    def dispatch_json(self, method):
        try:
            super().dispatch_json(method)
        except ReplyLost:
            self.close_connection = True

    def route(self, method, parts, body):
        if (method, parts) == ("GET", ("presses",)):
            with connect(self.server.device_path) as db:
                return 200, {"presses": read_presses(db)}
        if (method, parts) == ("POST", ("fault",)):
            fields(body, ("phase",))
            phase = body["phase"]
            if phase not in ("before", "after"):
                raise Problem("invalid_phase")
            with self.server.device_lock:
                self.server.phase = phase
            return 200, {"phase": phase}
        if (method, parts) == ("POST", ("presses",)):
            fields(body, ("token", "mark", "back"))
            token = text(body["token"], "token", 4096)
            mark = text(body["mark"], "mark")
            back = text(body["back"], "back")
            with self.server.device_lock, connect(self.server.device_path) as db:
                phase = self.server.phase
                self.server.phase = None
                return press_once(db, token, mark, back, phase)
        raise Problem("route_not_found", 404)


def serve_device(database_path, port=0):
    initialize(database_path, DEVICE_SCHEMA)
    return loopback_server(DeviceHandler, port, device_path=database_path,
                           device_lock=Lock(), phase=None)


def expect_lost(device, phase, body):
    device.require("POST", "/fault", {"phase": phase})
    try:
        device.call("POST", "/presses", body)
    except Problem as error:
        assert (error.status, error.code) == (503, "service_unavailable"), error
    else:
        raise AssertionError(f"expected lost reply for {phase}")


def check_device():
    body = {"token": "opaque-41", "mark": "indigo", "back": "Y"}
    expected = {"device_sequence": 1, **body}
    with TemporaryDirectory(prefix="proof-device-") as directory:
        path = Path(directory) / "device.sqlite3"
        with running(serve_device(path)) as device:
            expect_lost(device, "before", body)
            assert device.require("GET", "/presses") == {"presses": []}
            expect_lost(device, "after", body)
            assert device.require("GET", "/presses") == {"presses": [expected]}
        with running(serve_device(path)) as device:
            assert device.call("POST", "/presses", body) == (200, expected)
            status, _ = device.call("POST", "/presses", {**body, "back": "X"})
            assert status == 409, status
            actual = device.require("GET", "/presses")
            assert actual == {"presses": [expected]}, actual
            print(json.dumps(actual, ensure_ascii=False))


def main():
    parser = argparse.ArgumentParser(description="模拟独立背压机")
    commands = parser.add_subparsers(dest="command", required=True)
    serve = commands.add_parser("serve")
    serve.add_argument("database", type=Path)
    serve.add_argument("--port", type=int, default=0)
    commands.add_parser("check")
    options = parser.parse_args()
    if options.command == "check":
        check_device()
        return
    try:
        with running(serve_device(options.database, options.port)) as device:
            print(json.dumps({"device": device.base}), flush=True)
            Event().wait()
    except KeyboardInterrupt:
        return


if __name__ == "__main__":
    main()

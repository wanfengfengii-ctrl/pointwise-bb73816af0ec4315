import json
import re
import sqlite3
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener


class Problem(Exception):
    def __init__(self, code, status=400):
        super().__init__(code)
        self.code = code
        self.status = status


def fields(value, required, optional=()):
    if not isinstance(value, dict) or not set(required) <= value.keys():
        raise Problem('missing_fields')
    if value.keys() - set(required) - set(optional):
        raise Problem('unknown_fields')
    return value


def text(value, field, limit=160):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise Problem(f'invalid_{field}')
    return value


def token(value, field):
    if not isinstance(value, str) or re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}', value) is None:
        raise Problem(f'invalid_{field}')
    return value


def integer(value, field, minimum=0):
    if type(value) is not int or not minimum <= value <= 2**63 - 1:
        raise Problem(f'invalid_{field}')
    return value


def path_id(value):
    if re.fullmatch(r'[0-9]{1,19}', value) is None:
        raise Problem('invalid_id')
    return integer(int(value), 'id', 1)


def array(value, field):
    if not isinstance(value, list):
        raise Problem(f'invalid_{field}')
    return value


class JsonHandler(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        self.dispatch_json('GET')

    def do_POST(self):
        self.dispatch_json('POST')

    def read_body(self):
        length = self.headers.get('Content-Length', '')
        if re.fullmatch(r'[0-9]{1,7}', length) is None or not 0 < int(length) <= 65536:
            raise Problem('invalid_content_length')
        try:
            return json.loads(self.rfile.read(int(length)))
        except (ValueError, UnicodeError, RecursionError) as exc:
            raise Problem('invalid_json') from exc

    def dispatch_json(self, method):
        try:
            parts = tuple(urlsplit(self.path).path.strip('/').split('/'))
            body = self.read_body() if method == 'POST' else None
            status, result = self.route(method, parts, body)
        except Problem as exc:
            status, result = exc.status, {'error': exc.code}
        except sqlite3.OperationalError as exc:
            if getattr(exc, 'sqlite_errorname', '') in ('SQLITE_BUSY', 'SQLITE_LOCKED'):
                status, result = 503, {'error': 'station_busy'}
            else:
                raise
        data = json.dumps(result, ensure_ascii=True).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        try:
            self.wfile.write(data)
        except (BrokenPipeError, ConnectionResetError):
            return


class JsonClient:
    def __init__(self, base):
        self.base = base
        self.opener = build_opener(ProxyHandler({}))

    def call(self, method, path, body=None):
        data = None if body is None else json.dumps(body).encode('utf-8')
        request = Request(self.base + path, data, method=method)
        if data is not None:
            request.add_header('Content-Type', 'application/json')
        try:
            try:
                response = self.opener.open(request, timeout=15)
            except HTTPError as exc:
                response = exc
            with response:
                return response.code, json.load(response)
        except (URLError, OSError) as exc:
            raise Problem('service_unavailable', 503) from exc

    def require(self, method, path, body=None):
        status, result = self.call(method, path, body)
        if not 200 <= status < 300:
            raise Problem(result['error'], status)
        return result


def loopback_server(handler, port, **state):
    server = ThreadingHTTPServer(('127.0.0.1', port), handler)
    for name, value in state.items():
        setattr(server, name, value)
    return server


@contextmanager
def running(server):
    worker = Thread(target=server.serve_forever, kwargs={'poll_interval': 0.05}, daemon=True)
    worker.start()
    try:
        yield JsonClient(f'http://127.0.0.1:{server.server_port}')
    finally:
        server.shutdown()
        server.server_close()
        worker.join()

#!/usr/bin/env python3
"""KuroNeko Privacy Ops — Zero-dependency Web UI and CLI runner for f-ck_data_brokers."""

from __future__ import annotations

import argparse
import http.server
import json
import os
import socketserver
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
SRC = ROOT / 'src'
UI_FILE = ROOT / 'ui' / 'index.html'
MASCOT_FILE = ROOT / 'ui' / 'kuroneko-mascot.jpg'
CLI_SCRIPT = ROOT / 'fuck_data_brokers.py'

if str(SRC) not in sys.path:
    sys.path.insert(0, str(SRC))

from fuck_data_brokers import commands, errors, laws, mcp_server, person, persona, replies, roster, storage, tracker  # noqa: E402


def list_all_personas() -> list[dict]:
    """Collect shipped and user-created persona slugs and names."""
    items = []
    seen = set()
    for folder in (persona.SHIPPED, storage.home() / 'personas'):
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob('*.json')):
            slug = path.stem
            if slug in seen:
                continue
            seen.add(slug)
            try:
                data = json.loads(path.read_text(encoding='utf-8'))
                name = data.get('name') or slug
                about = data.get('about') or ''
            except Exception:
                name = slug
                about = ''
            items.append({'slug': slug, 'name': name, 'about': about})
    return items


def build_meta() -> dict:
    """Read current state, places, teach kinds, personas, and status summary."""
    with storage.one_at_a_time():
        state = storage.load()
        roster.keep_current(state)
        profile = dict(state.get('profile') or {})
        business_on = bool(state.get('business'))
        status_text = tracker.status(state)
        brokers_count = len(state.get('brokers') or {})
        requests_count = len(state.get('requests') or {})
    return {
        'version': commands.version_line(),
        'profile': profile,
        'business_on': business_on,
        'brokers_count': brokers_count,
        'requests_count': requests_count,
        'status_text': status_text,
        'places': [
            {'key': key, 'label': val[0], 'law': val[1]}
            for key, val in laws.PLACES.items()
        ],
        'teach_kinds': [k for k in replies.MEANING if k != 'unclear'],
        'personas': list_all_personas(),
    }


def save_profile_from_payload(payload: dict) -> dict:
    """Validate and save user profile non-interactively via person.set_profile."""
    with storage.one_at_a_time():
        state = storage.load()
        roster.keep_current(state)
        person.set_profile(
            state,
            payload.get('name', ''),
            payload.get('email', ''),
            payload.get('city', ''),
            payload.get('region', ''),
            payload.get('country', ''),
            payload.get('place', 'other'),
            payload.get('email2', ''),
            bool(payload.get('reply_only', False)),
            payload.get('alias_domain', ''),
        )
        rewritten = tracker.redraft(state)
        storage.save(state)
    return {
        'ok': True,
        'rewritten': len(rewritten),
        'profile': dict(state.get('profile') or {}),
    }


def run_cli_command(args: list[str], stdin_data: str | None = None, env_overrides: dict | None = None) -> dict:
    """Execute fuck_data_brokers.py with the given arguments and return output."""
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise ValueError('args must be a list of strings')
    cmd = [sys.executable, str(CLI_SCRIPT), *args]
    env = os.environ.copy()
    env['PYTHONUNBUFFERED'] = '1'
    allowed_env = {'FDB_SMTP_PASS', 'FDB_SMTP_HOST', 'FDB_SMTP_PORT', 'FDB_IMAP_HOST', 'FDB_IMAP_USER'}
    if isinstance(env_overrides, dict):
        for k, v in env_overrides.items():
            if k in allowed_env and isinstance(v, str) and v:
                env[k] = v

    proc = subprocess.run(
        cmd,
        cwd=str(ROOT),
        input=stdin_data,
        capture_output=True,
        text=True,
        env=env,
        timeout=300,
    )
    display_cmd = 'python3 fuck_data_brokers.py ' + ' '.join(
        sh_quote(a) for a in args
    )
    return {
        'ok': proc.returncode == 0,
        'returncode': proc.returncode,
        'command': display_cmd.strip(),
        'stdout': proc.stdout,
        'stderr': proc.stderr,
    }


def sh_quote(s: str) -> str:
    if not s or any(c in s for c in ' \t\n"\'\\$`!*?[](){}<>|;&'):
        return "'" + s.replace("'", "'\"'\"'") + "'"
    return s


class KuroNekoHandler(http.server.BaseHTTPRequestHandler):
    server_version = 'KuroNekoPrivacyOps/1.0'

    def log_message(self, format: str, *args) -> None:
        # Keep console output clean unless debugging
        pass

    def _send_json(self, status: int, data: dict) -> None:
        body = json.dumps(data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', 'application/json; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get('Content-Length') or 0)
        if length > 2 * 1024 * 1024:
            raise ValueError('Payload too large')
        raw = self.rfile.read(length) if length else b'{}'
        return json.loads(raw.decode('utf-8'))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path in ('/', '/index.html'):
            if not UI_FILE.is_file():
                self.send_error(404, 'UI file missing')
                return
            html = UI_FILE.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'text/html; charset=utf-8')
            self.send_header('Content-Length', str(len(html)))
            self.send_header('Cache-Control', 'no-store')
            self.end_headers()
            self.wfile.write(html)
            return
        if parsed.path == '/assets/kuroneko-mascot.jpg':
            if not MASCOT_FILE.is_file():
                self.send_error(404, 'Mascot image missing')
                return
            img = MASCOT_FILE.read_bytes()
            self.send_response(200)
            self.send_header('Content-Type', 'image/jpeg')
            self.send_header('Content-Length', str(len(img)))
            self.send_header('Cache-Control', 'public, max-age=3600')
            self.end_headers()
            self.wfile.write(img)
            return
        if parsed.path == '/api/meta':
            try:
                self._send_json(200, build_meta())
            except Exception as exc:
                self._send_json(500, {'ok': False, 'error': str(exc)})
            return
        self.send_error(404, 'Not found')

    def do_POST(self) -> None:
        parsed = urllib.parse.urlsplit(self.path)
        if parsed.path == '/mcp':
            try:
                length = int(self.headers.get('Content-Length') or 0)
                if length > 2 * 1024 * 1024:
                    self._send_json(413, {'error': 'Payload too large'})
                    return
                raw = self.rfile.read(length).decode('utf-8') if length else ''
                answer = mcp_server.mcp_line(raw)
                if answer is None:
                    self.send_response(202)
                    self.send_header('Content-Length', '0')
                    self.end_headers()
                    return
                body = json.dumps(answer).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(body)))
                self.send_header('Cache-Control', 'no-store')
                self.end_headers()
                self.wfile.write(body)
            except Exception as exc:
                self._send_json(500, {'error': str(exc)})
            return

        try:
            payload = self._read_json()
        except Exception as exc:
            self._send_json(400, {'ok': False, 'error': f'Invalid JSON: {exc}'})
            return

        if parsed.path == '/api/setup':
            try:
                res = save_profile_from_payload(payload)
                self._send_json(200, res)
            except errors.Oops as exc:
                self._send_json(400, {'ok': False, 'error': str(exc)})
            except Exception as exc:
                self._send_json(500, {'ok': False, 'error': str(exc)})
            return

        if parsed.path == '/api/run':
            try:
                args = payload.get('args') or []
                stdin_data = payload.get('stdin')
                env_overrides = payload.get('env')
                res = run_cli_command(args, stdin_data=stdin_data, env_overrides=env_overrides)
                self._send_json(200, res)
            except subprocess.TimeoutExpired:
                self._send_json(504, {'ok': False, 'error': 'Command timed out after 300s'})
            except Exception as exc:
                self._send_json(400, {'ok': False, 'error': str(exc)})
            return

        self.send_error(404, 'Not found')


class ReusableTCPServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    allow_reuse_address = True
    daemon_threads = True


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description='Launch the KuroNeko Privacy Ops Web UI for f-ck_data_brokers.')
    parser.add_argument('--host', default='127.0.0.1', help='Bind address (default 127.0.0.1)')
    parser.add_argument('--port', type=int, default=8742, help='Port to listen on (default 8742, 0 for random)')
    parser.add_argument('--no-browser', action='store_true', help='Do not automatically open the web browser')
    args = parser.parse_args(argv)

    try:
        server = ReusableTCPServer((args.host, args.port), KuroNekoHandler)
    except OSError:
        server = ReusableTCPServer((args.host, 0), KuroNekoHandler)

    port = server.server_address[1]
    url = f'http://{args.host}:{port}/'
    print(f'KuroNeko Privacy Ops UI running at {url}')
    print('Press Ctrl+C to stop.')

    if not args.no_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print('\nShutting down KuroNeko Privacy Ops UI.')
    finally:
        server.server_close()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

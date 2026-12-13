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
import time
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

from fuck_data_brokers import clock, commands, errors, laws, mcp_server, person, persona, records, replies, roster, storage, tracker  # noqa: E402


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


MAIL_LOCK = threading.Lock()
DEFAULT_MAIL = {
    'smtp_pass': '',
    'smtp_host': '',
    'smtp_port': '',
    'imap_host': '',
    'imap_user': '',
}


def mail_path() -> Path:
    return storage.home() / 'mail.json'


def load_mail(include_secret: bool = False) -> dict:
    with MAIL_LOCK:
        path = mail_path()
        data = dict(DEFAULT_MAIL)
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    for k in DEFAULT_MAIL:
                        if k in loaded and isinstance(loaded[k], str):
                            data[k] = loaded[k]
            except Exception:
                pass
        if include_secret:
            return data
        return {
            'smtp_host': data['smtp_host'],
            'smtp_port': data['smtp_port'],
            'imap_host': data['imap_host'],
            'imap_user': data['imap_user'],
            'smtp_pass_set': bool(data['smtp_pass'] or os.environ.get('FDB_SMTP_PASS')),
        }


def save_mail(payload: dict) -> dict:
    with MAIL_LOCK:
        current = dict(DEFAULT_MAIL)
        path = mail_path()
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    for k in DEFAULT_MAIL:
                        if k in loaded and isinstance(loaded[k], str):
                            current[k] = loaded[k]
            except Exception:
                pass

        if payload.get('clear_pass'):
            current['smtp_pass'] = ''
        elif isinstance(payload.get('smtp_pass'), str) and payload['smtp_pass']:
            current['smtp_pass'] = payload['smtp_pass']

        for k in ('smtp_host', 'smtp_port', 'imap_host', 'imap_user'):
            if k in payload and payload[k] is not None:
                current[k] = str(payload[k]).strip()

        path.write_text(json.dumps(current, indent=2) + '\n', encoding='utf-8')
        storage.only_you(path, 0o600)
    return load_mail(include_secret=False)


def apply_mail_env(env: dict | os._Environ) -> None:
    saved = load_mail(include_secret=True)
    mapping = {
        'FDB_SMTP_PASS': saved.get('smtp_pass', ''),
        'FDB_SMTP_HOST': saved.get('smtp_host', ''),
        'FDB_SMTP_PORT': saved.get('smtp_port', ''),
        'FDB_IMAP_HOST': saved.get('imap_host', ''),
        'FDB_IMAP_USER': saved.get('imap_user', ''),
    }
    for env_key, val in mapping.items():
        if val and not env.get(env_key):
            env[env_key] = val


def run_cli_command(args: list[str], stdin_data: str | None = None, env_overrides: dict | None = None) -> dict:
    """Execute fuck_data_brokers.py with the given arguments and return output."""
    if not isinstance(args, list) or not all(isinstance(a, str) for a in args):
        raise ValueError('args must be a list of strings')
    cmd = [sys.executable, str(CLI_SCRIPT), *args]
    env = os.environ.copy()
    env['PYTHONUNBUFFERED'] = '1'
    apply_mail_env(env)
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


SCHEDULE_LOCK = threading.Lock()
ACTIVE_PROC_LOCK = threading.Lock()
ACTIVE_PROC: subprocess.Popen | None = None
UNIT_SECONDS = {'hours': 3600, 'days': 86400, 'weeks': 604800}
DEFAULT_SCHEDULE = {
    'enabled': False,
    'every_value': 7,
    'every_unit': 'days',
    'limit': 20,
    'send': False,
    'inbox': False,
    'smtp_host': '',
    'smtp_port': '',
    'imap_host': '',
    'last_run_at': 0,
    'next_run_at': 0,
    'last_status': None,
    'last_output': '',
}


def schedule_path() -> Path:
    return storage.home() / 'schedule.json'


def compute_remaining_counts() -> dict:
    """Count queued unsent email drafts and remaining eligible un-asked email brokers."""
    try:
        with storage.one_at_a_time():
            state = storage.load()
            held_refs = tracker.held(state)
            unsent_drafts = len([i for i in records.unsent(state) if i['ref'] not in held_refs])
            profile = state.get('profile') or {}
            place = profile.get('place')
            asked = {
                r['broker'] for r in state.get('requests', {}).values()
                if r.get('state') not in ('done', 'no_record')
                or r.get('sent_at', 0) > clock.now() - tracker.AGAIN_DAYS * clock.DAY
            }
            asked |= {
                state['brokers'][k].get('same_as')
                for k in asked if k in state.get('brokers', {})
            } - {None}
            skipped = set(state.get('skip', []))
            unasked = 0
            for key, broker in state.get('brokers', {}).items():
                if (
                    key in asked or key in skipped or broker.get('same_as')
                    or key.startswith('app-')
                    or (place and place not in broker.get('only', laws.PLACES))
                    or not tracker.business_ok(state, broker, '')
                    or not broker.get('email')
                ):
                    continue
                unasked += 1
            return {
                'unsent_drafts': unsent_drafts,
                'unasked_brokers': unasked,
                'total_remaining': unsent_drafts + unasked,
            }
    except Exception:
        return {'unsent_drafts': 0, 'unasked_brokers': 0, 'total_remaining': 0}


def load_schedule() -> dict:
    with SCHEDULE_LOCK:
        path = schedule_path()
        data = dict(DEFAULT_SCHEDULE)
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    data.update({k: loaded[k] for k in DEFAULT_SCHEDULE if k in loaded})
            except Exception:
                pass
        data['smtp_pass_configured'] = bool(
            os.environ.get('FDB_SMTP_PASS') or load_mail(include_secret=True).get('smtp_pass')
        )
        with ACTIVE_PROC_LOCK:
            data['running'] = ACTIVE_PROC is not None and ACTIVE_PROC.poll() is None
        data['remaining'] = compute_remaining_counts()
        return data


def save_schedule(payload: dict) -> dict:
    with SCHEDULE_LOCK:
        current = dict(DEFAULT_SCHEDULE)
        path = schedule_path()
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    current.update({k: loaded[k] for k in DEFAULT_SCHEDULE if k in loaded})
            except Exception:
                pass

        enabled = bool(payload.get('enabled', current['enabled']))
        unit = str(payload.get('every_unit', current['every_unit'])).lower()
        if unit not in UNIT_SECONDS:
            raise ValueError('every_unit must be hours, days, or weeks')
        try:
            every_value = int(payload.get('every_value', current['every_value']))
            limit = int(payload.get('limit', current['limit']))
        except (TypeError, ValueError):
            raise ValueError('every_value and limit must be integers')
        if every_value < 1 or every_value > 365:
            raise ValueError('every_value must be between 1 and 365')
        if limit < 1 or limit > 200:
            raise ValueError('limit must be between 1 and 200')

        send = bool(payload.get('send', current['send']))
        inbox = bool(payload.get('inbox', current['inbox']))
        interval = every_value * UNIT_SECONDS[unit]
        # Realistic SMTP anti-spam guardrail: minimum 4 hours when auto-send is enabled
        if send and interval < 4 * 3600:
            raise ValueError('When --send is enabled, interval must be at least 4 hours to avoid SMTP spam flags.')

        current.update({
            'enabled': enabled,
            'every_value': every_value,
            'every_unit': unit,
            'limit': limit,
            'send': send,
            'inbox': inbox,
            'smtp_host': str(payload.get('smtp_host', current['smtp_host']) or '').strip(),
            'smtp_port': str(payload.get('smtp_port', current['smtp_port']) or '').strip(),
            'imap_host': str(payload.get('imap_host', current['imap_host']) or '').strip(),
        })
        now = int(time.time())
        if enabled:
            current['next_run_at'] = now + interval
        else:
            current['next_run_at'] = 0

        path.write_text(json.dumps(current, indent=2) + '\n', encoding='utf-8')
        storage.only_you(path, 0o600)
        current['smtp_pass_configured'] = bool(
            os.environ.get('FDB_SMTP_PASS') or load_mail(include_secret=True).get('smtp_pass')
        )
        return current


def execute_scheduled_auto(cfg: dict) -> dict:
    global ACTIVE_PROC
    args = ['auto', '--limit', str(cfg.get('limit') or 20)]
    if cfg.get('send'):
        args.append('--send')
    if cfg.get('inbox'):
        args.append('--inbox')
    env = os.environ.copy()
    env['PYTHONUNBUFFERED'] = '1'
    apply_mail_env(env)
    for k, env_k in (('smtp_host', 'FDB_SMTP_HOST'), ('smtp_port', 'FDB_SMTP_PORT'), ('imap_host', 'FDB_IMAP_HOST')):
        if cfg.get(k):
            env[env_k] = cfg[k]

    cmd = [sys.executable, str(CLI_SCRIPT), *args]
    with ACTIVE_PROC_LOCK:
        proc = subprocess.Popen(
            cmd,
            cwd=str(ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=env,
        )
        ACTIVE_PROC = proc

    stopped = False
    try:
        stdout, stderr = proc.communicate(timeout=300)
        rc = proc.returncode
    except subprocess.TimeoutExpired:
        proc.kill()
        stdout, stderr = proc.communicate()
        rc = -1
        stderr = (stderr or '') + '\nScheduled auto run timed out after 300s.'
    finally:
        with ACTIVE_PROC_LOCK:
            if ACTIVE_PROC is proc:
                ACTIVE_PROC = None

    if rc in (-15, -9):
        stopped = True
    res = {
        'ok': rc == 0,
        'returncode': rc,
        'command': 'python3 fuck_data_brokers.py ' + ' '.join(sh_quote(a) for a in args),
        'stdout': stdout or '',
        'stderr': stderr or '',
    }
    now = int(time.time())
    unit = cfg.get('every_unit', 'days')
    val = int(cfg.get('every_value') or 7)
    interval = max(1, val) * UNIT_SECONDS.get(unit, 86400)
    combined = (res.get('stdout') or '') + (('\n--- STDERR ---\n' + res['stderr']) if res.get('stderr') else '')

    with SCHEDULE_LOCK:
        path = schedule_path()
        data = dict(DEFAULT_SCHEDULE)
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    data.update({k: loaded[k] for k in DEFAULT_SCHEDULE if k in loaded})
            except Exception:
                pass
        data['last_run_at'] = now
        data['next_run_at'] = (now + interval) if data.get('enabled') else 0
        data['last_status'] = 'stopped' if stopped else ('ok' if res.get('ok') else 'error')
        data['last_output'] = combined[-4000:]
        path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
        storage.only_you(path, 0o600)
    return res


def stop_schedule() -> dict:
    """Disable Auto-Schedule and terminate any active scheduled subprocess immediately."""
    terminated = False
    with ACTIVE_PROC_LOCK:
        if ACTIVE_PROC is not None and ACTIVE_PROC.poll() is None:
            ACTIVE_PROC.terminate()
            terminated = True
    with SCHEDULE_LOCK:
        path = schedule_path()
        data = dict(DEFAULT_SCHEDULE)
        if path.is_file():
            try:
                loaded = json.loads(path.read_text(encoding='utf-8'))
                if isinstance(loaded, dict):
                    data.update({k: loaded[k] for k in DEFAULT_SCHEDULE if k in loaded})
            except Exception:
                pass
        data['enabled'] = False
        data['next_run_at'] = 0
        if terminated:
            data['last_status'] = 'stopped'
        path.write_text(json.dumps(data, indent=2) + '\n', encoding='utf-8')
        storage.only_you(path, 0o600)
    return {'ok': True, 'terminated': terminated, 'schedule': load_schedule()}


def scheduler_loop() -> None:
    while True:
        time.sleep(30)
        try:
            cfg = load_schedule()
            if not cfg.get('enabled'):
                continue
            now = int(time.time())
            due = int(cfg.get('next_run_at') or 0)
            if due and now >= due:
                execute_scheduled_auto(cfg)
        except Exception as exc:
            sys.stderr.write(f'Scheduler error: {exc}\n')
            sys.stderr.flush()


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
        if parsed.path == '/api/schedule':
            try:
                self._send_json(200, {'ok': True, 'schedule': load_schedule()})
            except Exception as exc:
                self._send_json(500, {'ok': False, 'error': str(exc)})
            return
        if parsed.path == '/api/mail':
            try:
                self._send_json(200, {'ok': True, 'mail': load_mail(include_secret=False)})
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
                apply_mail_env(os.environ)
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

        if parsed.path == '/api/schedule':
            try:
                saved = save_schedule(payload)
                self._send_json(200, {'ok': True, 'schedule': saved})
            except ValueError as exc:
                self._send_json(400, {'ok': False, 'error': str(exc)})
            except Exception as exc:
                self._send_json(500, {'ok': False, 'error': str(exc)})
            return

        if parsed.path == '/api/schedule/run-now':
            try:
                cfg = load_schedule()
                res = execute_scheduled_auto(cfg)
                self._send_json(200, {**res, 'schedule': load_schedule()})
            except Exception as exc:
                self._send_json(500, {'ok': False, 'error': str(exc)})
            return

        if parsed.path == '/api/schedule/stop':
            try:
                self._send_json(200, stop_schedule())
            except Exception as exc:
                self._send_json(500, {'ok': False, 'error': str(exc)})
            return

        if parsed.path == '/api/mail':
            try:
                saved = save_mail(payload)
                self._send_json(200, {'ok': True, 'mail': saved})
            except Exception as exc:
                self._send_json(500, {'ok': False, 'error': str(exc)})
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

    threading.Thread(target=scheduler_loop, daemon=True).start()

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

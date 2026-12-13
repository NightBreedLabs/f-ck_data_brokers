#!/usr/bin/env python3
"""Stdio-to-HTTP MCP bridge for KuroNeko Privacy Ops running on ZimaOS."""

from __future__ import annotations

import os
import sys
import urllib.error
import urllib.request

DEFAULT_URL = 'http://192.168.8.180:8742/mcp'


def main() -> int:
    url = os.environ.get('FDB_MCP_URL', DEFAULT_URL)
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    for raw_line in sys.stdin:
        line = raw_line.strip()
        if not line:
            continue
        req = urllib.request.Request(
            url,
            data=line.encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        try:
            with opener.open(req, timeout=120) as resp:
                body = resp.read().decode('utf-8').strip()
                if resp.status != 202 and body:
                    print(body, flush=True)
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode('utf-8', errors='replace')
            sys.stderr.write(f'MCP HTTP {exc.code}: {err_body}\n')
            sys.stderr.flush()
        except Exception as exc:
            sys.stderr.write(f'MCP bridge error: {exc}\n')
            sys.stderr.flush()
    return 0


if __name__ == '__main__':
    raise SystemExit(main())

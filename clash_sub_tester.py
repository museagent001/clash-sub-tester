#!/usr/bin/env python3
"""clash-sub-tester: fetch, merge and really test Clash subscription nodes.

Stdlib only. Parses `proxies:` from Clash/Mihomo YAML, performs real
HTTP/SOCKS5 handshakes through each node, measures latency, and can
write back a cleaned subscription containing only working nodes.
"""
import argparse
import concurrent.futures
import re
import socket
import struct
import sys
import time
import urllib.request

TEST_URL = "http://www.gstatic.com/generate_204"


def _target() -> tuple[str, int, str]:
    rest = TEST_URL.split("://", 1)[1]
    hostport, _, path = rest.partition("/")
    host, _, port = hostport.partition(":")
    return host, int(port or 80), "/" + path


def fetch(source: str) -> str:
    if source.startswith(("http://", "https://")):
        req = urllib.request.Request(source, headers={"User-Agent": "clash-sub-tester"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return r.read().decode("utf-8", "replace")
    with open(source, encoding="utf-8") as f:
        return f.read()


def parse_proxies(text: str) -> list[dict]:
    """Minimal parser for the proxies: section of Clash YAML."""
    proxies, cur, in_sec = [], None, False
    for raw in text.splitlines():
        if re.match(r"^proxies\s*:", raw):
            in_sec = True
            continue
        if in_sec and re.match(r"^[A-Za-z][\w-]*\s*:", raw):
            break
        if not in_sec:
            continue
        line = raw.strip()
        if line.startswith("- "):
            if cur:
                proxies.append(cur)
            cur = {}
            line = line[2:].strip()
            if line.startswith("{"):  # flow style: {name: x, type: socks5, ...}
                for kv in line.strip("{}").split(","):
                    if ":" in kv:
                        k, v = kv.split(":", 1)
                        cur[k.strip()] = v.strip().strip("\"'")
                continue
        if cur is not None and ":" in line and not line.startswith("#"):
            k, v = line.split(":", 1)
            cur[k.strip()] = v.strip().strip("\"'")
    if cur:
        proxies.append(cur)
    out = []
    for p in proxies:
        try:
            p["port"] = int(p["port"])
        except (KeyError, ValueError):
            continue
        if p.get("server") and p.get("type"):
            out.append(p)
    return out


def _recv_exact(sock: socket.socket, n: int) -> bytes:
    data = b""
    while len(data) < n:
        chunk = sock.recv(n - len(data))
        if not chunk:
            raise ConnectionError("connection closed")
        data += chunk
    return data


def test_http(p: dict, timeout: float) -> float:
    t0 = time.time()
    with socket.create_connection((p["server"], p["port"]), timeout=timeout) as s:
        s.settimeout(timeout)
        host, _, _ = _target()
        req = f"GET {TEST_URL} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n"
        s.sendall(req.encode())
        resp = s.recv(64)
        if not resp.startswith(b"HTTP/"):
            raise ConnectionError("bad HTTP proxy response")
    return (time.time() - t0) * 1000


def test_socks5(p: dict, timeout: float) -> float:
    t0 = time.time()
    host, tport, path = _target()
    with socket.create_connection((p["server"], p["port"]), timeout=timeout) as s:
        s.settimeout(timeout)
        user, pw = p.get("username"), p.get("password")
        methods = b"\x00\x02" if user else b"\x00"
        s.sendall(b"\x05" + bytes([len(methods)]) + methods)
        ver, method = _recv_exact(s, 2)
        if ver != 5 or method == 0xFF:
            raise ConnectionError("SOCKS5 method rejected")
        if method == 2:
            u, w = (user or "").encode(), (pw or "").encode()
            s.sendall(b"\x01" + bytes([len(u)]) + u + bytes([len(w)]) + w)
            if _recv_exact(s, 2)[1] != 0:
                raise ConnectionError("SOCKS5 auth failed")
        hb = host.encode()
        s.sendall(b"\x05\x01\x00\x03" + bytes([len(hb)]) + hb + struct.pack(">H", tport))
        head = _recv_exact(s, 4)
        if head[1] != 0:
            raise ConnectionError(f"SOCKS5 connect failed: {head[1]}")
        atyp = head[3]
        if atyp == 1:
            _recv_exact(s, 4)
        elif atyp == 3:
            _recv_exact(s, _recv_exact(s, 1)[0])
        elif atyp == 4:
            _recv_exact(s, 16)
        _recv_exact(s, 2)
        s.sendall(f"GET {path} HTTP/1.1\r\nHost: {host}\r\nConnection: close\r\n\r\n".encode())
        if not s.recv(64).startswith(b"HTTP/"):
            raise ConnectionError("bad HTTP response via SOCKS5")
    return (time.time() - t0) * 1000


def test_one(p: dict, timeout: float) -> tuple[dict, float | None, str]:
    fn = {"http": test_http, "socks5": test_socks5}.get(p["type"].lower())
    if fn is None:
        return p, None, f"unsupported type: {p['type']}"
    try:
        return p, fn(p, timeout), ""
    except Exception as e:  # noqa: BLE001 - report any failure per node
        return p, None, str(e)[:60]


def dump_clash(nodes: list[dict]) -> str:
    lines = ["mixed-port: 7890", "allow-lan: false", "mode: rule", "log-level: info", "", "proxies:"]
    for p in nodes:
        lines.append(f'  - name: "{p.get("name", p["server"])}"')
        for k in ("type", "server", "port", "username", "password"):
            if p.get(k) not in (None, ""):
                v = p[k] if k == "port" else f'"{p[k]}"'
                lines.append(f"    {k}: {v}")
    lines += ["", "proxy-groups:", '  - name: "PROXY"', "    type: select", "    proxies:"]
    lines += [f'      - "{p.get("name", p["server"])}"' for p in nodes]
    lines += ["", "rules:", "  - MATCH,PROXY", ""]
    return "\n".join(lines)


def main() -> int:
    ap = argparse.ArgumentParser(description="Really test Clash subscription nodes (HTTP/SOCKS5).")
    ap.add_argument("sources", nargs="+", help="subscription URLs or local clash.yaml files")
    ap.add_argument("-o", "--output", help="write cleaned clash.yaml with only working nodes")
    ap.add_argument("-t", "--timeout", type=float, default=8.0, help="per-node timeout seconds (default 8)")
    ap.add_argument("-w", "--workers", type=int, default=20, help="parallel workers (default 20)")
    ap.add_argument("--test-url", default=TEST_URL, help="URL fetched through each node (default %(default)s)")
    args = ap.parse_args()
    globals()["TEST_URL"] = args.test_url

    nodes, seen = [], set()
    for src in args.sources:
        for p in parse_proxies(fetch(src)):
            key = (p["type"].lower(), p["server"], p["port"])
            if key not in seen:
                seen.add(key)
                nodes.append(p)
    print(f"Loaded {len(nodes)} unique nodes from {len(args.sources)} source(s). Testing...")
    with concurrent.futures.ThreadPoolExecutor(max_workers=args.workers) as ex:
        results = list(ex.map(lambda p: test_one(p, args.timeout), nodes))
    ok = sorted((r for r in results if r[1] is not None), key=lambda r: r[1])
    for p, ms, err in results:
        status = f"{ms:7.0f} ms" if ms is not None else f"  FAIL  {err}"
        print(f"{status}  {p.get('name', '?'):<24} {p['type']:<7} {p['server']}:{p['port']}")
    print(f"\n{len(ok)}/{len(nodes)} nodes passed a real handshake + HTTP request.")
    if args.output and ok:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(dump_clash([p for p, _, _ in ok]))
        print(f"Wrote {len(ok)} working nodes to {args.output}")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())

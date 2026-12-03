# clash-sub-tester

Really test Clash / Mihomo subscription nodes — not just "does the file download", but an actual HTTP/SOCKS5 handshake plus a real HTTP request through every node, with latency ranking and a cleaned subscription output.

真实测试 Clash / Mihomo 订阅节点：不只是看订阅文件能不能下载，而是对每个节点做真实的 HTTP/SOCKS5 握手并通过代理发出真实 HTTP 请求，按延迟排序，并可输出只含可用节点的干净订阅。

## Features / 功能

- **Real connectivity test** — TCP connect + proxy handshake + HTTP request through the node. A node that passes actually carries traffic.
- **Merge & dedupe** — combine multiple subscription URLs/files, deduplicate by `type + server + port`.
- **Latency ranking** — results sorted by measured round-trip time.
- **Cleaned output** — `-o cleaned.yaml` writes a ready-to-import Clash config with only the nodes that passed.
- **Zero dependencies** — pure Python 3.10+ standard library, single file.

## Usage / 用法

```bash
# Test one subscription
python3 clash_sub_tester.py "https://example.com/clash.yaml"

# Merge several subscriptions, write cleaned config with working nodes only
python3 clash_sub_tester.py "https://a.example/clash.yaml" "https://b.example/clash.yaml" -o cleaned.yaml

# Local file, custom timeout / parallelism
python3 clash_sub_tester.py ./clash.yaml -t 5 -w 30
```

Exit code is `0` when at least one node passes, `1` otherwise — handy for scripts and cron health checks.

## Supported node types / 支持的节点类型

Currently `http` and `socks5` (with optional username/password auth). Other types (ss, vmess, vless, trojan...) are reported as unsupported rather than silently skipped.

目前支持 `http` 和 `socks5`（含账号密码认证）；其他类型会明确报告为不支持，不会静默跳过。

## Why / 为什么做这个

Free/public subscriptions rot fast: the file updates every few hours, but half the nodes are already dead. Downloading the file proves nothing. This tool answers the only question that matters — *which nodes actually work right now, from here?*

免费订阅烂得快：文件几小时更新一版，但一半节点已经死了。能下载不代表能用。这个工具只回答一个问题：**此刻从我这里出发，哪些节点真的能用？**

## License

MIT

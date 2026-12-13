# free-tier-keepalive

A tiny, zero-dependency health checker for free-tier services.

Free hosting plans, free cloud machines, and similar services often
reclaim accounts that look inactive, or quietly suspend sites that stop
responding. If you run a handful of these, you need a simple way to
notice when one goes down — and a regular visit also counts as activity
for many providers.

`free-tier-keepalive` reads a small JSON config listing the URLs you
care about, checks each one (reachability, expected HTTP status, and
optionally a keyword in the response body), and prints a clear report.
It uses only the Python standard library, so there is nothing to
install.

> 中文说明：免费主机、免费云电脑这类服务，长时间没动静容易被回收，
> 站点挂了也不一定会通知你。这个小工具定期访问你配置的网址，
> 检查是否能打开、状态码对不对、页面里有没有指定关键词，
> 有问题时以非 0 退出码报警，适合挂在 cron 里跑。

## Requirements

- Python 3.9 or newer
- No third-party packages

## Usage

1. Copy the example config and edit it with your own URLs:

   ```bash
   cp config.example.json config.json
   ```

2. Run a check:

   ```bash
   python3 keepalive.py --config config.json
   ```

Example output:

```text
free-tier-keepalive check at 2026-12-13T23:30:00+08:00
checking 2 target(s)
[OK  ] example-site (https://example.com/) status=200 time=0.42s
[FAIL] my-free-site (https://example.org/) status=503 time=1.05s -- expected HTTP 200, got 503
summary: 1/2 OK
```

### Options

| Option | Meaning |
| --- | --- |
| `--config PATH` | JSON config file (default: `config.json`) |
| `--timeout SECONDS` | Default per-request timeout (default: `10`); a target's own `timeout` overrides it |
| `--quiet` | Only print failures and the summary — handy for cron, so you only get mail when something is wrong |

## Configuration

The config is a JSON object with a `targets` list. Each target supports:

| Field | Required | Meaning |
| --- | --- | --- |
| `url` | yes | `http://` or `https://` URL to check |
| `name` | no | Label shown in the report (defaults to the URL) |
| `expect_status` | no | HTTP status code that counts as healthy (default: `200`) |
| `keyword` | no | Text that must appear in the response body |
| `timeout` | no | Per-target timeout in seconds |

```json
{
  "targets": [
    {
      "name": "example-site",
      "url": "https://example.com/",
      "expect_status": 200,
      "keyword": "Example Domain"
    },
    {
      "name": "example-redirect-check",
      "url": "https://example.org/",
      "expect_status": 200,
      "timeout": 15
    }
  ]
}
```

Note: `config.json` is listed in `.gitignore`, so your real list of
URLs stays out of version control.

## Running on a schedule

With cron, check every 6 hours and only get output on failure:

```cron
0 */6 * * * cd /path/to/free-tier-keepalive && python3 keepalive.py --config config.json --quiet
```

Or check every 30 minutes and append to a log file:

```cron
*/30 * * * * cd /path/to/free-tier-keepalive && python3 keepalive.py --config config.json >> keepalive.log 2>&1
```

## Exit codes

| Code | Meaning |
| --- | --- |
| `0` | Every target passed |
| `1` | At least one target failed (unreachable, wrong status, or keyword missing) |
| `2` | Config or usage error (missing file, invalid JSON, bad option) |

## Tests

```bash
python3 -m unittest discover -s tests -v
```

## License

[MIT](LICENSE)

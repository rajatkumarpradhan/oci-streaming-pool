# oci-streaming-pool

Audit an OCI Streaming pool and its streams before they carry real events. The
audit reads a pool inventory as JSON and reports the settings the service would
reject, the settings that quietly lose data, and the settings that only cost
money.

```
checkout-events-pool: 3 streams, 7 findings high=5 medium=1 low=1
  [high] STREAM001 checkout-failed: 8 partitions is outside the 1..5 the service accepts
  [high] STREAM002 checkout-failed: 12h retention is outside 24..168h
  [high] STREAM003 checkout-started: a consumer 26h behind loses data, because retention is 24h
  [high] STREAM004 checkout-events-pool: the stream pool endpoint is public, so producer traffic leaves the VCN
  [high] STREAM005 checkout-audit: stream state is FAILED, not ACTIVE
  [medium] STREAM006 checkout-started: 4.5 MB/s per partition is over the 1 MB/s a partition carries
  [low] STREAM009 checkout-audit: a week of retention on a stream under 1 MB/s is storage nobody reads
```

The clean sample, `samples/pool-clean.json`, reports no findings and exits 0.
The broken one above reports seven findings and exits 2 with `--fail-on high`.

## The rules

| code | severity | what it catches |
| --- | --- | --- |
| STREAM001 | high | partitions outside 1..5, the range the service accepts |
| STREAM002 | high | retention outside 24..168 hours |
| STREAM003 | high | consumer lag at or past the retention window, so a restart loses events |
| STREAM004 | high | a public stream pool endpoint, so producer traffic leaves the VCN |
| STREAM005 | high | a stream that is not ACTIVE |
| STREAM006 | medium | more than 1 MB/s offered to a single partition |
| STREAM008 | medium | a pool with no streams |
| STREAM009 | low | a week of retention on a stream under 1 MB/s, which is storage nobody reads |
| STREAM010 | medium | recorded consumer lag with no measured throughput to explain it |

The partition ceiling is the one that hides best: a stream with two partitions
carrying 3 MB/s looks healthy in the console and falls behind under load,
because a partition carries about 1 MB/s. STREAM006 names the rate per
partition so the fix is a partition count, not a guess.

## Quick start

```bash
git clone https://github.com/rajatkumarpradhan/oci-streaming-pool
cd oci-streaming-pool

python3 -m streamaudit.cli samples/pool-clean.json
python3 -m streamaudit.cli samples/pool-broken.json --fail-on high --json
```

Exit codes: `0` audited, `1` the inventory could not be read, `2` findings at
the chosen severity or worse.

## Inventory format

```json
{
  "name": "orders-events-pool",
  "is_private": true,
  "streams": [
    {"name": "orders-created", "partitions": 3, "retention_in_hours": 48,
      "expected_mb_per_second": 1.8, "consumer_lag_hours": 2, "state": "ACTIVE"}
  ]
}
```

`expected_mb_per_second`, `consumer_lag_hours` and `state` are optional;
throughput and lag default to 0 and the state defaults to ACTIVE. The loader
rejects a missing pool name, a stream without partitions or retention, a
fractional partition count, a duplicate stream name and a negative number,
with a message naming the stream.

## Terraform

`terraform/` creates the pool and one stream per entry, with the pool id taken
from the resource above so a stream cannot land in another pool by accident.
The variables reject more than five partitions, a retention outside 24..168
hours, duplicate stream names and an empty stream list.

```bash
cd terraform
terraform init -backend=false
terraform validate
terraform test     # four mocked runs, three of them expected validation failures
```

The pool's endpoint privacy is set by the private endpoint configuration,
which this provider version computes rather than accepts, so the Terraform
here does not set it. The audit still checks `is_private` from the inventory,
which is where the review happens.

## Tests

```
python3 -m unittest discover -s tests -t . -v    # 33 tests
terraform test                                   # 4 runs, 4 assertions, 3 expected failures
```

The tests cover the loader rejections, every rule including the partition
ceiling and the retention cost case, the worst first ordering, the CLI exit
codes and the JSON output.

## Deployment status

**Not deployed.** No stream pool, stream or tenancy is involved: the tests and
CI run offline, the Terraform tests plan against a mocked provider, and the two
sample inventories are written examples rather than exports. The throughput and
lag numbers in an inventory come from whatever you put in the file; the audit
does not read OCI Monitoring, and it does not know your consumer groups,
connect harnesses or whether a stream is consumed by a service in another
region.

## Limits

- One pool per file; there is no multi-pool or multi-region view.
- Partitions are checked against the service range and a 1 MB/s ceiling, not
  against a measured producer rate.
- Kafka compatibility settings are not modelled.

MIT licensed.

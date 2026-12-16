# Proxy Health

Replay a home proxy outage from structured snapshots. The Python CLI separates missing evidence, controller authentication errors, local failures, DNS failures and upstream outages. It recommends a narrow recovery action and compares available paths when local checks are clear.

家庭代理故障回放与线路评分。输入结构化观测，输出故障原因、采样缺口、恢复建议和候选线路。全部在本地计算。程序没有设备凭据，不连接路由器，也不会重启服务或改动网络。

## Try it

Python 3.10+ and the standard library are enough.

```sh
python3 health.py < demo.jsonl
python3 -m unittest -v
```

At second 0 the demo records a DNS failure. Three failed local probes trigger a recovery suggestion at second 30. A missing route at second 40 gets its own repair suggestion. With local health restored, path B wins on three distinct samples at second 70.

## Input contract

Supply one JSON object per line, oldest first. Use consistent seconds for all timestamps. The synthetic example uses relative time.

| Field | Meaning |
| --- | --- |
| time | Strictly increasing observation time, nominally every 10 seconds |
| vm | running, stopped or unknown |
| probe | Whether a local observation succeeded |
| status | Optional controller HTTP status. 401 and 403 indicate an authentication problem |
| process, wrapper, api, tunnel | Booleans for local components. Missing or null values break the failure streak |
| route, helper | Independent routing and auxiliary service checks |
| dns, upstream | Optional reachability checks. False reports a failure |
| current, paths | Optional path aliases and their rolling samples |

Each path needs an alive flag, latency pairs [time, milliseconds] and application access pairs [time, boolean]. A nonpositive latency means failure. Cost is an optional positive relative weight. Use a single observation per timestamp per series. Avoid addresses, names, credentials, raw logs and subscription URLs.

## Policy

- Three consecutive unhealthy core observations qualify for a service recovery suggestion. Gaps over 20 seconds reset that streak. Each action has its own 60-second cooldown.
- An explicit stopped VM, a missing route and a missing helper have separate remedies. DNS, upstream and access errors alone cannot trigger a core recovery.
- Review local issues first. The selector uses a rolling 30-minute window and weights availability, access, median latency, jitter and cost at 40/25/20/10/5. It waits for fresh data and five latency samples plus two access checks.
- A challenger must lead by six points on three distinct samples. Observed switches start a 30-minute hold. Repeated failure on a fresh current path allows an earlier recommendation.

This is an advisory policy engine. Feed it boolean checks from your own monitoring system. Inspect the evidence before taking action. A recommendation does not confirm a repair.

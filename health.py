"""Replay local proxy observations. All actions are recommendations only."""

import json
import math
import statistics
import sys

WINDOW = 1800
COOLDOWN = 60


def evaluate(row, now):
    """Score one path using latency and independent application checks."""
    basic = sorted((t, ms) for t, ms in row["latency"] if 0 <= now - t < WINDOW)
    checks = sorted((t, ok) for t, ok in row["access"] if 0 <= now - t < WINDOW)
    delays = sorted(ms for _, ms in basic if ms > 0)
    median = statistics.median(delays) if delays else 5000
    jitter = delays[math.ceil(.9 * len(delays)) - 1] - median if delays else 5000
    availability = len(delays) / max(1, len(basic))
    access = sum(ok is True for _, ok in checks) / max(1, len(checks))
    cost = row.get("cost", 1.5)
    score = (40 * availability + 25 * access + 20 * 400 / (400 + median)
             + 10 * 200 / (200 + jitter) + 5 * min(1, .7 / max(.1, cost)))
    fresh = bool(basic and checks and now - basic[-1][0] <= 135
                 and now - checks[-1][0] <= 420)
    eligible = (fresh and row["alive"] is True and len(basic) >= 5 and availability >= .8
                and basic[-1][1] > 0 and len(checks) >= 2 and access >= .8
                and all(ok is True for _, ok in checks[-2:]))
    bad = fresh and ((len(checks) >= 2 and all(ok is False for _, ok in checks[-2:]))
                     or (len(basic) >= 2 and all(ms <= 0 for _, ms in basic[-2:])))
    return dict(score=round(score, 2), eligible=eligible, bad=bad, fresh=fresh,
                tick=basic[-1][0] if basic else None)


class Selector:
    def __init__(self):
        self.lead = None
        self.current = None
        self.switched = None

    def choose(self, current, paths, now):
        if self.current != current:
            if self.current is not None:
                self.switched = now
            self.current = current
            self.lead = None
        rows = {name: evaluate(row, now) for name, row in paths.items()}
        previous, self.lead = self.lead, None
        candidates = [name for name, row in rows.items() if row["eligible"]]
        if current not in rows or not rows[current]["fresh"] or not candidates:
            return None, "sampling"
        best = max(candidates, key=lambda n: (rows[n]["score"], n == current))
        if rows[current]["bad"]:
            return best, "unhealthy"
        if self.switched is not None and now - self.switched < WINDOW:
            return None, "cooldown"
        if rows[best]["score"] < rows[current]["score"] + 6:
            return None, "hold"
        tick = rows[best]["tick"]
        count = 1
        if previous and previous[0] == best and 0 <= tick - previous[1] <= 135:
            count = previous[2] + int(tick > previous[1])
        self.lead = best, tick, count
        return (best, "better") if count >= 3 else (None, "confirming")


class Guardian:
    def __init__(self):
        self.failures = 0
        self.last = {}
        self.time = None

    def observe(self, sample):
        now = sample["time"]
        if self.time is not None and now <= self.time:
            raise ValueError("timestamps must increase")
        gap = self.time is not None and now - self.time > 20
        self.time = now
        if gap:
            self.failures = 0
        issues, suggestions = [], []

        def suggest(action):
            if action not in self.last or now - self.last[action] >= COOLDOWN:
                self.last[action] = now
                suggestions.append(action)

        if sample.get("vm") == "stopped":
            self.failures = 0
            issues.append("vm_stopped")
            suggest("start_vm")
        elif sample.get("vm") != "running" or sample.get("probe") is not True:
            self.failures = 0
            issues.append("observation_unavailable")
        elif sample.get("status") in (401, 403):
            self.failures = 0
            issues.append("controller_auth")
        else:
            core = [sample.get(k) for k in ("process", "wrapper", "api", "tunnel")]
            if not all(type(v) is bool for v in core):
                self.failures = 0
                issues.append("incomplete_core_probe")
            elif not all(core):
                issues.append("core_unhealthy")
                self.failures += 1
                if self.failures >= 3:
                    suggest("recover_service")
                    self.failures = 0
            else:
                self.failures = 0
                if sample.get("route") is False:
                    issues.append("route_missing")
                    suggest("repair_route")
            if sample.get("helper") is False:
                issues.append("helper_down")
                suggest("start_helper")
            for key in ("route", "helper"):
                if type(sample.get(key)) is not bool:
                    issues.append(key + "_unknown")
        # DNS and upstream failures never count as local core failures.
        for key in ("dns", "upstream"):
            if sample.get(key) is False:
                issues.append(key + "_failed")
        return {"time": now, "gap": gap, "issues": issues, "suggestions": suggestions}


def replay(lines):
    guardian, selector = Guardian(), Selector()
    for line in lines:
        if not line.strip():
            continue
        sample = json.loads(line)
        result = guardian.observe(sample)
        if result["gap"] or result["issues"]:
            selector.lead = None
        if result["issues"] and "paths" in sample:
            result.update(candidate=None, reason="diagnose_first")
        elif "paths" in sample:
            target, reason = selector.choose(sample["current"], sample["paths"], sample["time"])
            result.update(candidate=target, reason=reason)
        yield result


if __name__ == "__main__":
    for report in replay(sys.stdin):
        print(json.dumps(report))

import unittest
from health import Guardian, Selector, evaluate


def sample(t, **changes):
    return dict(dict(time=t, vm="running", probe=True, process=True, wrapper=True,
                     api=True, tunnel=True, helper=True, route=True), **changes)


def path(t, delay):
    return dict(alive=True, latency=[[t-i, delay] for i in range(5)],
                access=[[t-1, True], [t, True]])


class Diagnostics(unittest.TestCase):
    def test_external_failure_never_restarts(self):
        g = Guardian()
        for t in range(0, 60, 10):
            r = g.observe(sample(t, dns=False, upstream=False))
            self.assertEqual(r["suggestions"], [])
            self.assertIn("dns_failed", r["issues"])

    def test_auth_gap_and_unknown_break_streak(self):
        for changes in (dict(status=401), dict(status=403), dict(api=None), dict(probe=False)):
            g = Guardian()
            for t in (0, 10):
                g.observe(sample(t, process=False))
            g.observe(sample(20, **changes))
            for t in (30, 40, 100):
                self.assertFalse(g.observe(sample(t, process=False))["suggestions"])

    def test_threshold_and_cooldown(self):
        g = Guardian()
        times = [t for t in range(0, 90, 10)
                 if g.observe(sample(t, tunnel=False))["suggestions"]]
        self.assertEqual(times, [20, 80])

    def test_scoped_repair(self):
        g = Guardian()
        self.assertEqual(g.observe(sample(0, route=False))["suggestions"], ["repair_route"])
        self.assertEqual(g.observe(sample(1, helper=False))["suggestions"], ["start_helper"])
        self.assertEqual(g.observe(sample(2, vm="stopped"))["suggestions"], ["start_vm"])

    def test_no_replay_of_old_frames(self):
        g = Guardian()
        g.observe(sample(3))
        with self.assertRaises(ValueError):
            g.observe(sample(3))

    def test_select_only_on_new_evidence(self):
        s = Selector()
        for t in (0, 0, 1):
            self.assertEqual(s.choose("A", {"A": path(t, 900), "B": path(t, 10)}, t)[1],
                             "confirming")
        self.assertEqual(s.choose("A", {"A": path(2, 900), "B": path(2, 10)}, 2),
                         ("B", "better"))
        self.assertEqual(s.choose("B", {"A": path(3, 10), "B": path(3, 900)}, 3)[1],
                         "cooldown")

    def test_freshness_and_failure(self):
        self.assertFalse(evaluate(path(0, 20), 200)["fresh"])
        self.assertEqual(Selector().choose("A", {"A": path(0, 0), "B": path(0, 15)}, 0),
                         ("B", "unhealthy"))

    def test_local_fault_blocks_ranking(self):
        import json
        from health import replay
        frame = sample(10, route=False, current="A", paths={"A": path(10, 0), "B": path(10, 10)})
        self.assertEqual(next(replay([json.dumps(frame)]))["reason"], "diagnose_first")

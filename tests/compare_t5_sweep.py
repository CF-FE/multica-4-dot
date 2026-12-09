"""Run against one release at a time via PYTHONPATH. All endpoints are isolated."""
import json
from statistics import median
from tempfile import TemporaryDirectory
from time import monotonic, sleep

from test_t5_fast_sweep import Scenario
from t5_handoff.sweep import sweep


def run():
    samples = []
    for _ in range(5):
        with TemporaryDirectory() as temp:
            c = Scenario(temp)
            started = monotonic()
            timestamps = {}
            def slow(p):
                timestamps[p.key] = round((monotonic()-started)*1000, 1)
                if p is c.a:
                    sleep(0.35)
            c.on_send = slow
            def poll(now):
                return sweep(c.root, {k:p.policy for k,p in c.projects.items()},
                             c.projects.__getitem__, c, c.connect, c.directory, now=now)
            assert poll(100)["stages"] == {"delivered":2}
            samples.append(timestamps[c.b.key])
            c.sign(c.b)
            c.b.lose_mail_ack = True
            poll(401)
            c.sign(c.a)
            assert poll(702)["stages"] == {"matched":2}
            assert all(len(p.results)==len(p.native_requests)==len(p.mailbox_reports)==1
                       and p.results[0]["result"]["multica_run_id"]==p.history[0]["id"]
                       and p.results[0]["result"]["accepted_by"]==p.record["lead_id"]
                       and p.results[0]["result"]["dispatch_comment_id"]==p.dispatch_id for p in c.jobs.values())
    print(json.dumps(dict(lead_b_ms=samples,median_ms=median(samples),runs=len(samples))))


if __name__ == "__main__":
    run()

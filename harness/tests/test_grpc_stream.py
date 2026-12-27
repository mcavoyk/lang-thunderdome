"""Tests for the 04-grpc-stream driver: which results it rejects, and what it reports.

A stand-in server and a stand-in h2load replace the real programs, so each fault can be
produced on demand. Both are real processes, measured the same way as in a benchmark.
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HARNESS))

from launcher import Launcher, allowed_cpus  # noqa: E402
from workloads import grpc_stream  # noqa: E402

SERVER = """#!{python}
import json, os, signal, socket, sys
def stop(*_):
    print(json.dumps({{"calls": int(os.environ["FAKE_CALLS"]), "failed": int(os.environ["FAKE_FAILED"])}}), flush=True)
    os._exit(0)
signal.signal(signal.SIGTERM, stop)
listener = socket.create_server(("127.0.0.1", int(sys.argv[2])))
while True:
    listener.accept()[0].close()
"""

# 8 calls are always in flight and one ends every 10 µs, so each takes 80 µs. The last 10 calls
# are the exception: they run one at a time and take 1 µs.
H2LOAD = """#!{python}
import os, sys, time
if sys.argv[1:] == ["--version"]:
    print("h2load nghttp2/9.9.9")
    sys.exit()
n = int(sys.argv[sys.argv.index("-n") + 1])
size, status = int(os.environ["FAKE_REPLY_BYTES"]), int(os.environ["FAKE_HTTP_STATUS"])
missing, jump = int(os.environ["FAKE_MISSING"]), int(os.environ["FAKE_CLOCK_JUMP_US"])
end = time.monotonic() + 0.4
while os.environ["FAKE_BUSY"] == "1" and time.monotonic() < end:
    pass
if os.environ["FAKE_BUSY"] == "0":
    time.sleep(0.4)
with open(sys.argv[sys.argv.index("--log-file") + 1], "w") as log:
    for i in range(n - int(os.environ["FAKE_LOG_MISSING"])):
        clock = 1_000_000 + (jump if i > n // 2 else 0)
        if i < n - 10:
            log.write(f"{{clock + max(0, i - 7) * 10}}\\t{{status}}\\t{{80 if i > 7 else 80 - (7 - i) * 10}}\\n")
        else:
            log.write(f"{{clock + (n + i) * 10}}\\t{{status}}\\t1\\n")
print(f"finished in {{(2 * n - 1) / 100:.2f}}ms, 1.00 req/s, 1.00MB/s")
print(f"requests: {{n}} total, {{n}} started, {{n}} done, {{n - missing}} succeeded, {{missing}} failed, 0 errored")
print(f"traffic: 1.0MB (99) total, 1.0KB (77) headers (space savings 93.55%), 1.0MB ({{n * size}}) data")
"""

REPLY_BYTES = 118
WARMUP, REQUESTS, RUNS = 100, 1000, 3
LOAD = {
    "id": "simple", "label": "Simple", "rpc": "GetUser", "unit": "msg/s", "connections": 4,
    "calls_per_connection": 2, "window_bits": 30, "warmup_requests": WARMUP, "requests": REQUESTS,
}  # fmt: skip
WORKLOAD = {
    "server_cpus": 1, "client_cpus": 1, "client_threads": 4, "max_client_load": 0.8,
    "h2load_version": "9.9.9", "loads": [LOAD],
}  # fmt: skip


@unittest.skipIf(len(allowed_cpus()) < 2, "needs 2 CPUs")
class Measure(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for name, source in (("server", SERVER), ("h2load", H2LOAD)):
            path = self.dir / name
            path.write_text(source.format(python=sys.executable))
            path.chmod(0o755)
        (self.dir / "sizes.json").write_text(json.dumps({"simple": {"messages": 2, "reply_bytes": REPLY_BYTES}}))

    def measure(self, **changes: int) -> dict:
        fake = {
            "FAKE_CALLS": WARMUP + REQUESTS * RUNS,
            "FAKE_FAILED": 0,
            "FAKE_REPLY_BYTES": REPLY_BYTES,
            "FAKE_HTTP_STATUS": 200,
            "FAKE_BUSY": 0,
            "FAKE_MISSING": 0,
            "FAKE_LOG_MISSING": 0,
            "FAKE_CLOCK_JUMP_US": 0,
            **changes,
        }
        env = {**{k: str(v) for k, v in fake.items()}, "PATH": f"{self.dir}:{os.environ['PATH']}"}
        with mock.patch.dict(os.environ, env), Launcher() as launcher:
            return grpc_stream._measure(launcher, self.dir / "server", WORKLOAD, LOAD, self.dir, RUNS)

    def assertRejected(self, reason: str, **changes: int) -> None:
        with self.assertRaisesRegex(grpc_stream.Rejected, reason):
            self.measure(**changes)

    def test_good_result_is_reported(self) -> None:
        result = self.measure()
        self.assertEqual((result["p50_us"], result["p99_us"], result["p999_us"]), (80, 80, 80))
        # One call of 2 messages every 10 µs. The slower end of the run is left out.
        self.assertAlmostEqual(result["rate"], 200_000, delta=500)
        self.assertEqual(len(result["runs"]), RUNS)
        self.assertGreater(result["peak_rss_mb"], 1)

    def test_client_without_enough_cpu_is_rejected(self) -> None:
        self.assertRejected("h2load used", FAKE_BUSY=1)

    def test_missing_reply_data_is_rejected(self) -> None:
        self.assertRejected("reply bytes received", FAKE_REPLY_BYTES=REPLY_BYTES - 1)

    def test_failed_calls_are_rejected(self) -> None:
        self.assertRejected("the server failed 3 of", FAKE_FAILED=3)

    def test_wrong_call_count_is_rejected(self) -> None:
        self.assertRejected("were sent", FAKE_CALLS=REQUESTS)

    def test_unfinished_calls_are_rejected(self) -> None:
        self.assertRejected("HTTP 200", FAKE_MISSING=1)
        self.assertRejected("HTTP 200", FAKE_LOG_MISSING=1)

    def test_clock_change_during_a_run_is_rejected(self) -> None:
        self.assertRejected("did the clock change", FAKE_CLOCK_JUMP_US=1_000_000)

    def test_http_errors_are_rejected(self) -> None:
        self.assertRejected("HTTP 200", FAKE_HTTP_STATUS=503)


class FullLoad(unittest.TestCase):
    def test_ends_when_a_slot_stays_empty(self) -> None:
        # Two slots: calls 0-10, 0-12, 10-20, 12-30, then only one at a time.
        starts, ends = [0, 0, 10, 12, 30], [10, 12, 20, 30, 40]
        self.assertEqual(grpc_stream.full_load_end(starts, ends, 2), 12)
        self.assertIsNone(grpc_stream.full_load_end(starts, ends, 3))


class ChecksFirst(unittest.TestCase):
    def test_wrong_replies_stop_the_run_before_any_load(self) -> None:
        cfg = {"challenge": {"id": "04-grpc-stream"}, "workload": WORKLOAD}
        with (
            mock.patch.object(grpc_stream, "test_contender", side_effect=RuntimeError("Wrong replies")),
            mock.patch.object(grpc_stream, "_measure") as measure,
            self.assertRaisesRegex(RuntimeError, "Wrong replies"),
        ):
            grpc_stream.run_workload(cfg, {"go": {"app": Path("unused")}}, [{"id": "go", "name": "Go"}], 1)
        measure.assert_not_called()


class Inputs(unittest.TestCase):
    def test_changed_request_body_stops_the_run(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            (folder / "h2load").write_text(H2LOAD.format(python=sys.executable))
            (folder / "h2load").chmod(0o755)
            (folder / "generated").mkdir()
            (folder / "generated" / "simple.bin").write_bytes(b"changed")
            workload = {**WORKLOAD, "loads": [{**LOAD, "request_sha256": "0" * 64}]}
            with mock.patch.dict(os.environ, {"PATH": f"{folder}:{os.environ['PATH']}"}):
                with self.assertRaisesRegex(SystemExit, "does not match its SHA-256"):
                    grpc_stream.check_inputs({"workload": workload}, folder)
                with self.assertRaisesRegex(SystemExit, "h2load is version 9.9.9"):
                    grpc_stream.check_inputs({"workload": {**workload, "h2load_version": "1.0.0"}}, folder)

    def test_server_and_client_never_share_a_cpu(self) -> None:
        with mock.patch.object(grpc_stream, "allowed_cpus", return_value=list(range(8))):
            servers, clients = grpc_stream.split_cpus({"server_cpus": 2, "client_cpus": 6})
        self.assertEqual((servers, clients), ([0, 1], [2, 3, 4, 5, 6, 7]))


if __name__ == "__main__":
    unittest.main()

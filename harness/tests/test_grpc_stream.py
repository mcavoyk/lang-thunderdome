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

# Call i takes i+1 µs and starts at i µs, so the run lasts 2n-1 µs.
H2LOAD = """#!{python}
import os, sys, time
if sys.argv[1:] == ["--version"]:
    print("h2load nghttp2/9.9.9")
    sys.exit()
n = int(sys.argv[sys.argv.index("-n") + 1])
size, status = int(os.environ["FAKE_REPLY_BYTES"]), int(os.environ["FAKE_HTTP_STATUS"])
end = time.monotonic() + 0.4
while os.environ["FAKE_BUSY"] == "1" and time.monotonic() < end:
    pass
if os.environ["FAKE_BUSY"] == "0":
    time.sleep(0.4)
with open(sys.argv[sys.argv.index("--log-file") + 1], "w") as log:
    for i in range(n):
        log.write(f"{{1_000_000 + i}}\\t{{status}}\\t{{i + 1}}\\n")
print(f"requests: {{n}} total, {{n}} started, {{n}} done, {{n}} succeeded, 0 failed, 0 errored, 0 timeout")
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
        self.assertEqual((result["p50_us"], result["p99_us"], result["p999_us"]), (500, 990, 999))
        self.assertAlmostEqual(result["rate"], 2 * REQUESTS / 1999e-6, delta=1)  # 2 messages for each call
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

    def test_http_errors_are_rejected(self) -> None:
        self.assertRejected("HTTP 200", FAKE_HTTP_STATUS=503)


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

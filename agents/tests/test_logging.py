"""CallLogger thread-safety: agents run in parallel on one logger.

Regression: test_world_graph_action_log_records_real_engine_results
failed sometimes with a broken log line ("ll}") because two threads'
writes interleaved in the same file.
"""
import json
import threading

from agents.logging import CallLogger


def test_call_logger_concurrent_writes_never_interleave(tmp_path):
    path = tmp_path / "calls.jsonl"
    logger = CallLogger(path)
    n_threads, lines_per_thread = 24, 60
    barrier = threading.Barrier(n_threads)

    def write_many(thread_id: int) -> None:
        barrier.wait()  # all threads start together, maximum contention
        for i in range(lines_per_thread):
            # Long-ish payload so a write is big enough to interleave
            # if it were not one locked whole-line write.
            logger.log({
                "kind": "action", "day": 1, "agent": f"agent_{thread_id}",
                "tool": "buy",
                "arguments": {"thread": thread_id, "seq": i,
                              "padding": "x" * 200},
                "result": {"ok": True, "error_code": None, "message": "ok"},
            })

    threads = [threading.Thread(target=write_many, args=(t,))
               for t in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    lines = path.read_text(encoding="utf-8").splitlines()
    assert len(lines) == n_threads * lines_per_thread
    seen = set()
    for line in lines:
        record = json.loads(line)  # every line is whole, valid JSON
        seen.add((record["arguments"]["thread"], record["arguments"]["seq"]))
        assert record["arguments"]["padding"] == "x" * 200
    assert seen == {(t, i) for t in range(n_threads)
                    for i in range(lines_per_thread)}

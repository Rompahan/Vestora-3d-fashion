"""Queue persistence, bounded admission, serialized work and error contracts."""

import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

from fastapi import HTTPException

from backend.app.jobs import JobQueue


def await_status(queue, identifier, expected, timeout=5):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        status = queue.status(identifier)
        if status["status"] == expected:
            return status
        time.sleep(0.02)
    raise AssertionError(f"Expected {expected}, got {queue.status(identifier)['status']}")


class JobQueueTests(unittest.TestCase):
    def test_bounded_serial_execution_and_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            release = threading.Event()
            completed = []

            def handle(kind, payload):
                release.wait(5)
                completed.append(kind)
                if kind == "fit":
                    raise HTTPException(422, {"message": "Incompatible avatar"})
                return {"height": payload["height"]}

            queue = JobQueue(Path(directory) / "jobs.sqlite3", handle, capacity=2)
            queue.start()
            try:
                body = queue.submit("body", {"height": 175})["job_id"]
                await_status(queue, body, "running")
                fit = queue.submit("fit", {})["job_id"]
                self.assertEqual(queue.status(fit)["status"], "queued")
                with self.assertRaises(HTTPException) as error:
                    queue.submit("body", {})
                self.assertEqual(error.exception.status_code, 429)
                release.set()
                self.assertEqual(await_status(queue, body, "succeeded")["result"], {"height": 175})
                failure = await_status(queue, fit, "failed")
                self.assertEqual(failure["status_code"], 422)
                self.assertEqual(failure["error"], {"message": "Incompatible avatar"})
                self.assertEqual(completed, ["body", "fit"])
                with self.assertRaises(HTTPException) as error:
                    queue.status("not-found")
                self.assertEqual(error.exception.status_code, 404)
            finally:
                release.set()
                queue.stop()

    def test_restart_recovers_pending_and_records_interruption(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "jobs.sqlite3"
            first = JobQueue(path, lambda kind, data: data)
            first.start()
            done = first.submit("body", {"height": 170})["job_id"]
            await_status(first, done, "succeeded")
            first.stop()
            # Represent a process terminated while Blender was running, with
            # another request still waiting in its durable queue.
            timestamp = first.now()
            with first.connect() as db:
                for identifier, status in (("interrupted", "running"), ("pending", "queued")):
                    db.execute("INSERT INTO jobs (id,kind,payload,status,created_at,updated_at) VALUES (?,?,?,?,?,?)",
                               (identifier, "body", json.dumps({"height": 180}), status, timestamp, timestamp))
            second = JobQueue(path, lambda kind, data: data)
            second.start()
            try:
                self.assertEqual(second.status(done)["result"], {"height": 170})
                self.assertEqual(second.status("interrupted")["status_code"], 503)
                self.assertEqual(await_status(second, "pending", "succeeded")["result"], {"height": 180})
            finally:
                second.stop()


if __name__ == "__main__":
    unittest.main()

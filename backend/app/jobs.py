"""A bounded, persistent queue for CPU-heavy Blender operations.

One API process owns the worker. Pending jobs survive a restart; interrupted
jobs are marked failed so a retry cannot silently duplicate a completed run.
"""

import json
import logging
import sqlite3
import threading
import uuid
from contextlib import closing
from datetime import datetime, timezone

from fastapi import HTTPException

logger = logging.getLogger("uvicorn.error")


class JobQueue:
    def __init__(self, path, handler, capacity=16):
        if capacity < 1:
            raise ValueError("Job capacity must be positive")
        self.path = path
        self.handler = handler
        self.capacity = capacity
        self.admission = None
        self.stopping = threading.Event()
        self.wakeup = threading.Event()
        self.worker = None

    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def start(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with closing(self.connect()) as db, db:
            db.execute("PRAGMA journal_mode = WAL")
            db.execute("""CREATE TABLE IF NOT EXISTS jobs (
                id TEXT PRIMARY KEY, kind TEXT NOT NULL, payload TEXT NOT NULL,
                status TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
                result TEXT, error TEXT, status_code INTEGER
            )""")
            db.execute("CREATE INDEX IF NOT EXISTS jobs_pending ON jobs(status, created_at)")
            db.execute("""UPDATE jobs SET status='failed', error=?, status_code=503, updated_at=?
                          WHERE status='running'""", (json.dumps("Job interrupted by restart. Please retry."), self.now()))
        self.stopping.clear()
        self.worker = threading.Thread(target=self.run, name="vestora-blender-worker", daemon=True)
        self.worker.start()

    def stop(self):
        self.stopping.set()
        self.wakeup.set()
        if self.worker is not None:
            self.worker.join()

    @property
    def ready(self):
        return self.worker is not None and self.worker.is_alive() and not self.stopping.is_set()

    @staticmethod
    def now():
        return datetime.now(timezone.utc).isoformat()

    def submit(self, kind, payload):
        if not self.ready:
            raise HTTPException(503, "Job worker is unavailable")
        job_id = uuid.uuid4().hex
        timestamp = self.now()
        with closing(self.connect()) as db, db:
            # Serialize admission checks and inserts in the same transaction.
            db.execute("BEGIN IMMEDIATE")
            count = db.execute("SELECT COUNT(*) FROM jobs WHERE status IN ('queued', 'running')").fetchone()[0]
            if self.admission:
                cached = self.admission(db, kind, payload, count, job_id)
                if cached:
                    return {"job_id": cached, "status": "succeeded"}
            if count >= self.capacity:
                raise HTTPException(429, "The Blender queue is full. Please retry shortly.", headers={"Retry-After": "5"})
            db.execute("INSERT INTO jobs (id, kind, payload, status, created_at, updated_at) VALUES (?, ?, ?, 'queued', ?, ?)",
                       (job_id, kind, json.dumps(payload, allow_nan=False), timestamp, timestamp))
        self.wakeup.set()
        return {"job_id": job_id, "status": "queued"}

    def status(self, job_id):
        with closing(self.connect()) as db:
            job = db.execute("SELECT id, kind, status, created_at, updated_at, result, error, status_code FROM jobs WHERE id=?", (job_id,)).fetchone()
        if job is None:
            raise HTTPException(404, "Job not found")
        return {
            "job_id": job["id"], "kind": job["kind"], "status": job["status"],
            "created_at": job["created_at"], "updated_at": job["updated_at"],
            "result": json.loads(job["result"]) if job["result"] else None,
            "error": json.loads(job["error"]) if job["error"] else None,
            "status_code": job["status_code"],
        }

    def claim(self):
        with closing(self.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            job = db.execute("SELECT id, kind, payload FROM jobs WHERE status='queued' ORDER BY created_at, id LIMIT 1").fetchone()
            if job is not None:
                db.execute("UPDATE jobs SET status='running', updated_at=? WHERE id=?", (self.now(), job["id"]))
            return job

    def execute(self, job):
        result = error = status_code = None
        try:
            result = json.dumps(self.handler(job["kind"], json.loads(job["payload"])), allow_nan=False)
            status = "succeeded"
            status_code = 200
        except HTTPException as exc:
            status = "failed"
            error = json.dumps(exc.detail)
            status_code = exc.status_code
        except Exception:
            logger.exception("VESTORA: job failed | ID=%s", job["id"])
            status = "failed"
            error = json.dumps("Job failed")
            status_code = 500
        with closing(self.connect()) as db, db:
            # Result and terminal status become visible atomically.
            db.execute("UPDATE jobs SET status=?, result=?, error=?, status_code=?, updated_at=? WHERE id=?",
                       (status, result, error, status_code, self.now(), job["id"]))

    def run(self):
        while not self.stopping.is_set():
            try:
                job = self.claim()
                if job is not None:
                    self.execute(job)
                    continue
            except sqlite3.Error:
                logger.exception("VESTORA: queue database error")
                self.stopping.wait(1)
            self.wakeup.wait(0.5)
            self.wakeup.clear()

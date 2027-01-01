"""Opt-in cache preparation on an idle Spark preview. Never evicts saved fits."""
import argparse
import base64
import http.client
import json
import os
from pathlib import Path
import time

FIELDS = "height chest waist hips shoulders neck arm_length inseam".split()
SIZES = {"default": [175, 100, 85, 98, 46, 39, 62, 84],
         "small": [165, 82, 68, 86, 42, 36, 58, 76],
         "medium": [175, 90, 78, 92, 46, 39, 62, 84]}


def request(path, data=None):
    password = os.getenv("VESTORA_PASSWORD") or (Path.home() / ".vestora-password").read_text().strip()
    token = base64.b64encode(("preview:" + password).encode()).decode()
    conn = http.client.HTTPConnection("127.0.0.1", int(os.getenv("PORT", "8000")), timeout=20)
    try:
        conn.request("POST" if data else "GET", "/api/" + path, json.dumps(data) if data else None,
                     {"Authorization": "Basic " + token, "Content-Type": "application/json"})
        res = conn.getresponse()
        if res.status not in (200, 202):
            raise RuntimeError(f"{path} returned {res.status}")
        return json.load(res)
    finally:
        conn.close()


def job(kind, payload):
    storage = request("preview/storage")
    if storage["limit"] - storage["used"] < storage["reserve"] + 16_000_000:
        raise RuntimeError("Leaving space for interactive work. No files removed.")
    key = request("jobs/" + kind, payload)["job_id"]
    for _ in range(360):
        status = request("jobs/" + key)
        if status["status"] == "succeeded":
            return status["result"]
        if status["status"] == "failed":
            raise RuntimeError(f"{kind} failed")
        time.sleep(1)
    raise TimeoutError(kind)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("size", choices=SIZES)
    size = parser.parse_args().size
    body = job("body", dict(zip(FIELDS, SIZES[size])))
    for garment in ("shirt", "hoodie", "jacket"):
        fit = job("fit", dict(body_id=body["body_id"], garment_id=garment, simulate_cloth=True,
                              design=dict(fit="regular", length_delta_cm=0, sleeve_delta_cm=0,
                                          color=None, pattern="original")))
        metrics = fit["fit_metrics"]
        if not metrics["cloth_simulation"]["applied"] or any(metrics[k] for k in
                ("remaining_penetrations", "surface_intersections", "self_intersections")):
            raise RuntimeError(f"Inspect {garment} before use")
        print(size, garment, "ready", flush=True)

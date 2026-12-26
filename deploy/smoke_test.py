"""Synthetic end-to-end check of a running deployment; no Gemini key required."""

import argparse
import base64
import gzip
import io
import json
import os
import time
import urllib.error
import urllib.request
import zipfile


class Client:
    def __init__(self, url):
        self.url = url.rstrip("/")

    def call(self, path, payload=None, headers=None):
        request = urllib.request.Request(self.url + path, data=json.dumps(payload).encode() if payload is not None else None,
                                         headers={"Content-Type": "application/json", **(headers or {})})
        if os.environ.get("VESTORA_PASSWORD"):
            login = ("preview:" + os.environ["VESTORA_PASSWORD"]).encode()
            request.add_unredirected_header("Authorization", "Basic " + base64.b64encode(login).decode())
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                return response.read()
        except urllib.error.HTTPError as error:
            raise RuntimeError(f"{path}: HTTP {error.code} {error.read(500).decode(errors='replace')}") from error

    def json(self, path, payload=None):
        return json.loads(self.call(path, payload))

    def job(self, kind, payload):
        job = self.json(f"/api/jobs/{kind}", payload)
        started = time.monotonic()
        while time.monotonic() - started < 240:
            status = self.json(f"/api/jobs/{job['job_id']}")
            if status["status"] == "succeeded":
                return status["result"]
            if status["status"] == "failed":
                raise RuntimeError(f"{kind} job failed: {status['error']}")
            time.sleep(1)
        raise TimeoutError(f"{kind} job exceeded smoke test timeout")


def check_pack(client, fit):
    glb = client.call(fit["model_url"])
    assert glb[:4] == b"glTF", "Invalid fitted model"
    compressed = client.call(fit["model_url"], headers={"Accept-Encoding": "gzip"})
    assert gzip.decompress(compressed) == glb
    assert len(compressed) < len(glb)
    partial = client.call(fit["model_url"], headers={"Range": "bytes=0-3", "Accept-Encoding": "gzip"})
    assert partial == b"glTF"
    archive = client.call("/api/tech-pack/export", {"fit_id": fit["fit_id"], "format": "zip"})
    with zipfile.ZipFile(io.BytesIO(archive)) as package:
        assert package.testzip() is None
        assert package.read("garment.glb") == glb
        assert package.read("tech-pack.pdf").startswith(b"%PDF")
        spec = json.loads(package.read("specification.json"))
        assert spec["fit_id"] == fit["fit_id"]
        assert spec["body_measurements"]["actual_cm"]["height"] > 0
    print("PASS: persistent GLB and complete Tech Pack", flush=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--all-garments", action="store_true", help="Check shirt and hoodie in addition to jacket")
    parser.add_argument("--fit-record", help="Write fitting result to a local JSON file for a restart check")
    parser.add_argument("--verify-existing", help="Recheck the result after restarting the deployment")
    args = parser.parse_args()
    client = Client(args.url)
    assert client.json("/api/ready")["status"] == "ready"
    assert b'id="root"' in client.call("/app", headers={"Accept": "text/html"})
    if args.verify_existing:
        with open(args.verify_existing, encoding="utf-8") as file:
            check_pack(client, json.load(file))
        return
    body = client.job("body", {"height": 175, "chest": 90, "waist": 78, "hips": 92, "shoulders": 46,
                               "neck": 39, "arm_length": 62, "inseam": 84})
    assert client.call(body["model_url"])[:4] == b"glTF"
    print("PASS: parametric Body Engine through queued job", flush=True)
    design = client.json("/api/design/interpret", {"garment_id": "jacket", "prompt": "Make it oversized and blue and shorten sleeves by 4 cm"})
    assert design["changed"]
    fit = client.job("fit", {"body_id": body["body_id"], "garment_id": "jacket", "design": design["design"], "simulate_cloth": True})
    assert fit["fit_metrics"]["remaining_penetrations"] == 0
    assert fit["fit_metrics"]["surface_intersections"] == 0
    assert fit["fit_metrics"]["self_intersections"] == 0
    assert fit["fit_metrics"]["cloth_simulation"]["applied"]
    print("PASS: queued Garment Fitting, drape and AI Design", flush=True)
    check_pack(client, fit)
    if args.all_garments:
        for item in ("shirt", "hoodie"):
            other = client.job("fit", {"body_id": body["body_id"], "garment_id": item,
                                       "simulate_cloth": False})
            assert other["fit_metrics"]["remaining_penetrations"] == 0
            assert other["fit_metrics"]["surface_intersections"] == 0
            assert other["fit_metrics"]["self_intersections"] == 0
            print("PASS: queued fitting", item, flush=True)
            check_pack(client, other)
    if args.fit_record:
        with open(args.fit_record, "w", encoding="utf-8") as file:
            json.dump(fit, file)


if __name__ == "__main__":
    main()

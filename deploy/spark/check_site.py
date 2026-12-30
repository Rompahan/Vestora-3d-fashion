"""Read-only release probe, also usable from outside Spark."""
import base64
import http.client
import json
import os
import re
import ssl
from urllib.parse import urlsplit


def check_site(url, authorization):
    site = urlsplit(url)
    if site.scheme == "https":
        conn = http.client.HTTPSConnection(site.netloc, timeout=15, context=ssl.create_default_context())
    elif site.scheme == "http" and site.hostname in {"127.0.0.1", "localhost"}:
        conn = http.client.HTTPConnection(site.netloc, timeout=15)
    else:
        raise ValueError("Use HTTPS or local loopback")

    def get(path, public=False):
        conn.request("GET", path, headers={} if public else {"Authorization": authorization, "Accept": "text/html" if path in ("/app", "/app/") else "*/*"})
        res = conn.getresponse()
        data = res.read()
        if res.status != (401 if public else 200):
            raise RuntimeError(f"{path} returned HTTP {res.status}")
        return data

    try:
        # Spark's edge can redirect /app to an HTTP URL. Always request
        # the canonical path directly on the original secure connection.
        get("/app/", public=True)
        page = get("/app/").decode()
        scripts = re.findall(r'src="(/assets/[^"]+\.js)"', page)
        if not scripts:
            raise RuntimeError("Missing production script")
        for script in scripts:
            if re.search(rb'https?://(?:127\.0\.0\.1|localhost|\[::1\])[:/]', get(script)):
                raise RuntimeError("Frontend points to a local API")
        if json.loads(get("/api/ready"))["status"] != "ready":
            raise RuntimeError("Backend unavailable")
        json.loads(get("/api/design/status"))
        storage = json.loads(get("/api/preview/storage"))
        print("Spark release check passed", storage, flush=True)
    finally:
        conn.close()


if __name__ == "__main__":
    import sys
    token = base64.b64encode(("preview:" + os.environ["VESTORA_PASSWORD"]).encode())
    check_site(sys.argv[1], b"Basic " + token)

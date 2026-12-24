#!/bin/bash
set -euo pipefail
mkdir -p out
docker run --rm --user root -v "$PWD/deploy:/app/deploy:ro" -v "$PWD/out:/out" vestora-build bash /app/deploy/spark/pack.sh
mkdir out/app
tar -xzf out/vestora-spark.tar.gz -C out/app
mkdir out/data
export VESTORA_PASSWORD="$(openssl rand -hex 16)"
docker run -d --name spark --user "$(id -u):$(id -g)" -e HOME=/work -e VESTORA_PASSWORD \
  --memory=2000000000 --memory-swap=2000000000 --cpus=1 -p 127.0.0.1:8080:8000 \
  -v "$PWD/out:/work" -w /work/app debian:bookworm-slim ./startup-app.sh
trap 'docker logs --tail 60 spark; docker rm -f spark' EXIT
ready() {
  for i in {1..40}; do
    if curl -sf -u "preview:$VESTORA_PASSWORD" http://127.0.0.1:8080/api/ready; then return; fi
    sleep 1
  done
  return 1
}
ready
for url in app api/ready generated/example.glb; do
  test "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:8080/$url")" = 401
done
du -sB1 out/app out/vestora-spark.tar.gz
time python3 deploy/smoke_test.py --fit-record /tmp/spark-fit.json
docker exec spark cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events
du -sB1 out/app out/.vestora-data
docker restart spark
ready
python3 deploy/smoke_test.py --verify-existing /tmp/spark-fit.json
test "$(du -sB1 out/app | cut -f1)" -lt 1750000000

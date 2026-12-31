#!/bin/bash
set -euo pipefail
python3 -m unittest backend.tests.test_cleanup
mkdir -p out
docker run --rm --user root -v "$PWD/deploy:/app/deploy:ro" -v "$PWD/out:/out" vestora-build bash /app/deploy/spark/pack.sh
# Separate 2 GB filesystem for the deployed tree, temporary files and data.
# Stream the archive from outside the quota, just like an SSH install.
volume=$(mktemp -d)
disk=$(mktemp)
truncate -s 2000000000 "$disk"
mkfs.ext4 -q -m 0 "$disk"
sudo mount -o loop,nodev,nosuid "$disk" "$volume"
cleanup() {
  docker logs --tail 60 spark || true
  docker rm -f spark || true
  sudo umount "$volume"
}
trap cleanup EXIT
sudo chown "$(id -u):$(id -g)" "$volume"
mkdir "$volume/app" "$volume/tmp"
tar -xzf out/vestora-spark.tar.gz -C "$volume/app"
export VESTORA_PASSWORD="$(openssl rand -hex 16)"
docker run -d --name spark --user "$(id -u):$(id -g)" -e HOME=/work -e VESTORA_PASSWORD \
  --memory=2000000000 --memory-swap=2000000000 --cpus=1 -p 127.0.0.1:8080:8000 \
  --read-only --env TMPDIR=/work/tmp -v "$volume:/work" -w /work/app debian:bookworm-slim ./startup-app.sh
ready() {
  for i in {1..40}; do
    if curl -sf -u "preview:$VESTORA_PASSWORD" http://127.0.0.1:8080/api/ready; then return; fi
    sleep 1
  done
  return 1
}
ready
docker run --rm vestora-build python -m unittest backend.tests.test_preview_storage
# Catch partial frontend updates that would silently fall back to the plain body.
for asset in details.json skin.webp eyes.webp brows.webp lashes.webp hair.webp hair-normal.webp shoes.webp; do
  test -s "$volume/app/dist/studio/$asset"
  curl -fsS -u "preview:$VESTORA_PASSWORD" "http://127.0.0.1:8080/studio/$asset" |
    cmp - "$volume/app/dist/studio/$asset"
done
for url in app api/ready api/preview/storage studio/skin.webp generated/example.glb; do
  test "$(curl -s -o /dev/null -w '%{http_code}' "http://127.0.0.1:8080/$url")" = 401
done
du -sB1 "$volume/app" out/vestora-spark.tar.gz
docker exec spark cat /sys/fs/cgroup/cpu.max /sys/fs/cgroup/memory.max /sys/fs/cgroup/memory.swap.max
test "$(curl -s -u preview:wrong -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/app)" = 401
truncate -s 200000000 "$volume/.vestora-data/quota-test"
test "$(curl -s -u "preview:$VESTORA_PASSWORD" -H 'Content-Type: application/json' -d '{"height":175,"chest":100,"waist":85,"hips":98,"shoulders":46,"neck":39,"arm_length":62,"inseam":84}' -o /dev/null -w '%{http_code}' http://127.0.0.1:8080/api/jobs/body)" = 507
curl -fsS -u "preview:$VESTORA_PASSWORD" http://127.0.0.1:8080/api/preview/storage | grep -q '"full":true'
rm "$volume/.vestora-data/quota-test"
curl -fsS -u "preview:$VESTORA_PASSWORD" http://127.0.0.1:8080/api/preview/storage | grep -q '"full":false'
python3 deploy/spark/check_site.py http://127.0.0.1:8080
time python3 deploy/smoke_test.py --all-garments --fit-record /tmp/spark-fit.json
docker exec spark cat /sys/fs/cgroup/memory.peak /sys/fs/cgroup/memory.events
du -sB1 "$volume/app" "$volume/.vestora-data"
df -B1 "$volume"
docker restart spark
ready
python3 deploy/smoke_test.py --verify-existing /tmp/spark-fit.json
test "$(du -sB1 "$volume/app" | cut -f1)" -lt 1750000000

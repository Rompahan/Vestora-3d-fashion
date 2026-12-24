#!/bin/bash
# Run only inside a disposable Vestora build container as root.
set -euo pipefail
dst=/bundle
mkdir "$dst"
cd "$dst"
cp -a /app/backend /app/dist /opt/blender .
ln -s dist public
cp /app/deploy/spark/{startup-app.sh,preview.py,blender-run} .
mkdir -p python/lib python/bin libs
cp -a /usr/local/lib/python3.11 python/lib/
cp -L /usr/local/bin/python3.11 python/bin/python
cp -L /usr/local/lib/libpython3.11.so.1.0 python/lib/
cp -a /home/vestora/.config/blender/4.5 profile
# Headless mesh processing uses neither Cycles GPU kernels nor bundled asset libraries.
rm -rf blender/4.5/{cycles,datafiles/assets,datafiles/studiolights,datafiles/locale} \
  blender/{blender-launcher,blender-softwaregl,blender-thumbnailer} \
  python/lib/python3.11/site-packages/{pip,pip-*,setuptools,setuptools-*,wheel,wheel-*}
find . -name __pycache__ -type d -prune -exec rm -rf {} +
# Include Debian runtime libraries absent from a minimal FastAPI stack.
# Use the target host's own glibc and ELF loader.
find blender python -type f \( -name '*.so' -o -name '*.so.*' -o -name blender -o -name python \) -print0 |
  { xargs -0 -n 50 ldd 2>/dev/null || true; } | awk '$3 ~ /^\/lib\/|^\/usr\/lib\// {print $3}' | sort -u > /tmp/libs
while read -r lib; do
  case "${lib##*/}" in
    libc.so.*|libm.so.*|libpthread.so.*|libdl.so.*|librt.so.*|libresolv.so.*|libutil.so.*|libmvec.so.*|libanl.so.*) continue;;
  esac
  cp -L "$lib" libs/
done < /tmp/libs
du -sm * blender/4.5/* | sort -rn | head -30
du -sm blender/lib/* | sort -rn | head -20
tar czf /out/vestora-spark.tar.gz .

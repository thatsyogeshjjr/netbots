#!/usr/bin/env bash
# Runs inside netbots-viz: start Lichtblick (:8080) and the data server (:8081), then run capture.py once per
# argument ("serve" keeps the servers up until Ctrl+C instead).
set -euo pipefail
IN=/work/in
PY=/opt/venv/bin/python
# WSLg exports these; Chromium then picks Wayland and ANGLE/SwiftShader fails, leaving no WebGL.
unset WAYLAND_DISPLAY DISPLAY
rm -rf /work/out && mkdir -p /work/out

# Lichtblick reads its default layout from index.html (see the upstream Dockerfile entrypoint).
$PY - <<'EOF'
src = open("/opt/lichtblick/index.orig.html").read()
layout = open("/work/in/layout.json").read()
open("/opt/lichtblick/index.html", "w").write(src.replace("/*LICHTBLICK_SUITE_DEFAULT_LAYOUT_PLACEHOLDER*/", layout))
EOF

$PY $IN/serve.py /opt/lichtblick 8080 & pids=($!)
$PY $IN/serve.py /work/data 8081 & pids+=($!)
trap 'kill ${pids[*]} 2>/dev/null || true' EXIT
sleep 1

for cmd in "$@"; do
  if [ "$cmd" = serve ]; then
    echo "serving: open http://localhost:8080/?ds=remote-file&ds.url=http://localhost:8081/<name>.mcap  (Ctrl+C to stop)"
    ls /work/data/*.mcap
    wait
  fi
  # shellcheck disable=SC2086
  $PY $IN/capture.py $cmd
done

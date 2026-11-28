#!/usr/bin/env bash
# Runs inside the netbots-viz distro as root. Re-runnable: each step is skipped when already done.
set -euo pipefail
LICHTBLICK=v1.31.0
export DEBIAN_FRONTEND=noninteractive
# WSL often has no IPv6 route although DNS returns AAAA records; apt and pip then hang. Prefer IPv4.
echo 'Acquire::ForceIPv4 "true";' > /etc/apt/apt.conf.d/99ipv4
grep -q '^precedence ::ffff:0:0/96' /etc/gai.conf 2>/dev/null || echo 'precedence ::ffff:0:0/96  100' >> /etc/gai.conf

if [ ! -f /usr/lib/x86_64-linux-gnu/libatomic.so.1 ]; then   # libatomic: needed by playwright's bundled node
  apt-get update -q
  apt-get install -y -q --no-install-recommends python3 python3-venv curl ca-certificates libatomic1
fi

[ -x /opt/venv/bin/python ] || python3 -m venv /opt/venv
/opt/venv/bin/pip install -q --no-cache-dir playwright==1.65.2 pillow==13.0.0
/opt/venv/bin/playwright install --with-deps --only-shell chromium >/dev/null   # headless shell only: ~half the size

if [ ! -f /opt/lichtblick/index.orig.html ]; then
  mkdir -p /opt/lichtblick
  curl -fsSL "https://github.com/lichtblick-suite/lichtblick/releases/download/$LICHTBLICK/lichtblick-web.tar.gz" \
    | tar xz -C /opt/lichtblick
  # the tarball may wrap the files in one directory
  [ -f /opt/lichtblick/index.html ] || { d=$(dirname "$(find /opt/lichtblick -name index.html | head -1)"); mv "$d"/* /opt/lichtblick/; }
  find /opt/lichtblick -name '*.map' -delete     # source maps: ~half of the bundle, unused
  cp /opt/lichtblick/index.html /opt/lichtblick/index.orig.html
fi

apt-get clean
mkdir -p /work
echo "netbots-viz ready: playwright 1.65.2, lichtblick $LICHTBLICK"

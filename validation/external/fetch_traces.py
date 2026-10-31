"""Download the Mahimahi cellular traces listed in sources.json into validation/external_data/.

Usage (from the netbots repo root):
    python3 validation/external/fetch_traces.py [--networks Verizon-LTE-short ...] [--force]

Files are cached; a provenance record (URL, bytes, SHA-256, download time) is written to
validation/output/external/provenance.json so every external result can be traced to its input.
"""
import argparse
import datetime
import hashlib
import json
import os
import sys
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from common import EXTERNAL_DATA, out, write_json  # noqa: E402

SRC = json.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "sources.json")))["mahimahi_cellular_traces"]


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def fetch(networks, force=False):
    d = os.path.join(EXTERNAL_DATA, "mahimahi")
    os.makedirs(d, exist_ok=True)
    prov_path = out("external", "provenance.json")
    prov = json.load(open(prov_path)) if os.path.exists(prov_path) else {}
    for net in networks:
        for suf in SRC["suffixes"]:
            name = net + suf
            path = os.path.join(d, name)
            url = SRC["base_url"] + name
            if force or not os.path.exists(path):
                print(f"  downloading {name}", flush=True)
                tmp = path + ".part"
                urllib.request.urlretrieve(url, tmp)
                os.replace(tmp, path)
                prov[name] = {"url": url, "downloaded_utc": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
            prov.setdefault(name, {"url": url})
            prov[name].update(bytes=os.path.getsize(path), sha256=sha256(path))
    write_json(prov_path, prov)
    return d


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--networks", nargs="+", default=SRC["networks"])
    ap.add_argument("--force", action="store_true")
    a = ap.parse_args()
    d = fetch(a.networks, a.force)
    print(f"traces in {d}")

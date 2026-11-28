"""Screenshots and recordings of Lichtblick, driven by headless Chromium. Runs inside netbots-viz.

    capture.py <name> --at 5 30 [--gif 10:25] [--speed 2] [--fps 8]   reads http://localhost:8081/<name>.mcap
Outputs go to /work/out: <name>_tNN.png per --at time, <name>.gif for --gif.
Servers (Lichtblick :8080, data :8081) are started by sandbox_run.sh.
"""
import argparse
import os
import time

from PIL import Image, ImageStat
from playwright.sync_api import sync_playwright

OUT = "/work/out"
VIEW = {"width": 1280, "height": 800}
ARGS = ["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader", "--ignore-gpu-blocklist"]


def assert_not_blank(path, min_std=6.0):
    """Fail on a uniform image (WebGL failed, panel empty)."""
    std = max(ImageStat.Stat(Image.open(path).convert("RGB")).stddev)
    if std < min_std:
        raise SystemExit(f"{path}: looks blank (pixel std {std:.1f})")


def rfc3339(t):
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(int(t))) + f".{round((t % 1) * 1e9):09d}Z"


def lichtblick_url(name, t=None):
    u = f"http://localhost:8080/?ds=remote-file&ds.url=http://localhost:8081/{name}.mcap"
    return u + (f"&time={rfc3339(t)}" if t is not None else "")


def open_lichtblick(browser, url, **ctx):
    page = browser.new_context(viewport=VIEW, **ctx).new_page()
    page.on("console", lambda m: print("  lichtblick:", m.text[:300]) if m.type == "error" else None)
    page.goto(url)
    page.wait_for_selector("canvas", timeout=120_000)
    page.wait_for_function("() => !document.body.innerText.includes('Loading')", timeout=120_000)
    page.keyboard.press("[")      # hide the left sidebar
    page.wait_for_timeout(20000)  # let the plots preload the run and the 3D camera settle
    return page


TIME_INPUT = "input[value^='1970-01-01']"   # the playback bar's editable time, e.g. '1970-01-01 12:00:21.936 AM GMT'


def seek(page, t):
    """Seek by typing into the playback time input, then wait until it shows t and the panels redraw."""
    label = time.strftime("1970-01-01 %I:%M:%S", time.gmtime(int(t))) + f".{round((t % 1) * 1000):03d} AM GMT"
    box = page.locator(TIME_INPUT)
    box.fill(label)
    box.press("Enter")
    page.wait_for_function(f"() => [...document.querySelectorAll('input')].some(i => i.value === '{label}')",
                           timeout=30_000)
    box.blur()                    # no focus highlight in the frame
    page.wait_for_timeout(1500)


def gif(page, path, t0, t1, speed, fps, width=800):
    """Frames at exact sim times t0, t0 + speed/fps, ... t1, shown at fps: plays at `speed` x real time.
    Seeking frame by frame (instead of recording playback) keeps it deterministic; software rendering
    cannot play in real time."""
    frames, n = [], round((t1 - t0) * fps / speed) + 1
    for k in range(n):
        seek(page, t0 + k * speed / fps)
        page.screenshot(path="/tmp/_frame.png")
        img = Image.open("/tmp/_frame.png").convert("RGB")
        frames.append(img.resize((width, round(img.height * width / img.width)), Image.LANCZOS))
    pal = [f.quantize(colors=128, method=Image.Quantize.MEDIANCUT, dither=Image.Dither.NONE) for f in frames]
    pal[0].save(path, save_all=True, append_images=pal[1:], duration=round(1000 / fps), loop=0, optimize=True)
    return n


def main(a):
    os.makedirs(OUT, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch(args=ARGS)
        for t in a.at:
            page = open_lichtblick(b, lichtblick_url(a.name, t))
            path = f"{OUT}/{a.name}_t{t:02.0f}.png"
            page.screenshot(path=path)
            assert_not_blank(path)
            print(path)
            page.context.close()
        if a.gif:
            t0, t1 = (float(x) for x in a.gif.split(":"))
            page = open_lichtblick(b, lichtblick_url(a.name, t0))
            path = f"{OUT}/{a.name}.gif"
            n = gif(page, path, t0, t1, a.speed, a.fps)
            print(path, n, "frames", os.path.getsize(path) // 1024, "KiB")
            page.context.close()
        b.close()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("name")
    ap.add_argument("--at", type=float, nargs="*", default=[], help="sim times [s] for still screenshots")
    ap.add_argument("--gif", help="t0:t1 sim seconds to record")
    ap.add_argument("--speed", type=float, default=1, help="playback speed the GIF shows")
    ap.add_argument("--fps", type=float, default=8)
    main(ap.parse_args())

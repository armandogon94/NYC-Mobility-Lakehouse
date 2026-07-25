#!/usr/bin/env python
"""Drive the Streamlit dashboard with Playwright and save PNGs to ``docs/images/``.

Committed so the screenshots are **regenerable** rather than hand-captured one-offs:
if a tab changes, re-running this is one command, and a reviewer can confirm the
image matches the code.

**Seeded public data only.** The capture runs against marts built from NYC TLC open
public data — public by definition — and never against a lake containing anything
else. There is no personal data anywhere in this repository to leak.

Starts the dashboard itself on this repo's assigned port (3260, never Streamlit's
default 8501), waits for the health endpoint, captures, and always shuts down.

Usage
-----
::

    uv run playwright install chromium      # once
    uv run python scripts/capture_screenshots.py
"""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

REPO_ROOT = Path(__file__).resolve().parent.parent
IMAGES = REPO_ROOT / "docs" / "images"
DEFAULT_PORT = int(os.getenv("DASHBOARD_PORT", "3260"))

#: (filename, tab label, alt text for the README). The alt text lives here so the
#: image and its description are regenerated together.
SHOTS: tuple[tuple[str, str, str], ...] = (
    (
        "dashboard-congestion.png",
        "CBD congestion charge",
        "The congestion-pricing tab, showing June-only observed metrics and its visible "
        "no-pre-period, selection-bias caveat banner above it",
    ),
    (
        "dashboard-service-mix.png",
        "Service mix",
        "The service-mix tab, showing yellow/green/fhvhv trip and revenue share by month",
    ),
    (
        "dashboard-driver-economics.png",
        "Driver economics",
        "The driver-economics tab, showing the measured share of an fhvhv passenger fare "
        "that reaches the driver, with the note that yellow and green are excluded rather "
        "than counted as zero",
    ),
)


def wait_for_health(port: int, timeout: float = 90.0) -> bool:
    """Poll Streamlit's health endpoint until it answers.

    Parameters
    ----------
    port
        Port the dashboard is bound to.
    timeout
        Seconds to wait before giving up. Bounded: an unbounded wait is
        indistinguishable from a hang.

    Returns
    -------
    bool
        True if the dashboard became healthy.
    """
    deadline = time.monotonic() + timeout
    url = f"http://127.0.0.1:{port}/_stcore/health"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=3) as response:
                if response.status == 200:
                    return True
        except (urllib.error.URLError, TimeoutError, OSError):
            time.sleep(1.0)
    return False


def main() -> int:
    """Start the dashboard, capture each tab, and shut down.

    Returns
    -------
    int
        0 on success, 1 if the dashboard never became healthy or Playwright is absent.
    """
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--width", type=int, default=1500)
    parser.add_argument("--height", type=int, default=1000)
    args = parser.parse_args()

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print(
            "playwright is not installed. `uv sync --frozen --all-extras`, then "
            "`uv run playwright install chromium`."
        )
        return 1

    IMAGES.mkdir(parents=True, exist_ok=True)
    server = subprocess.Popen(  # noqa: S603
        [
            "uv",
            "run",
            "streamlit",
            "run",
            "dashboard/app.py",
            f"--server.port={args.port}",
            "--server.address=127.0.0.1",
            "--server.headless=true",
            "--browser.gatherUsageStats=false",
        ],
        cwd=REPO_ROOT,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    try:
        print(f"waiting for the dashboard on 127.0.0.1:{args.port} ...")
        if not wait_for_health(args.port):
            print("FAIL: dashboard never became healthy")
            return 1
        print("healthy; capturing")

        with sync_playwright() as playwright:
            browser = playwright.chromium.launch()
            page = browser.new_page(viewport={"width": args.width, "height": args.height})
            page.goto(f"http://127.0.0.1:{args.port}", wait_until="networkidle")
            page.wait_for_timeout(4000)

            for filename, tab_label, _alt in SHOTS:
                try:
                    page.get_by_role("tab", name=tab_label).click()
                    page.wait_for_timeout(3500)
                except Exception as exc:
                    print(f"  WARN could not select tab {tab_label!r}: {exc}")
                destination = IMAGES / filename
                page.screenshot(path=str(destination), full_page=True)
                print(f"  wrote docs/images/{filename} ({destination.stat().st_size // 1024} KB)")
            browser.close()
    finally:
        server.terminate()
        try:
            server.wait(timeout=15)
        except subprocess.TimeoutExpired:
            server.kill()
        print("dashboard stopped")

    print("\nEmbed with descriptive alt text, for example:")
    for filename, _tab, alt in SHOTS:
        print(f'  <img src="docs/images/{filename}" width="800" alt="{alt}">')
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

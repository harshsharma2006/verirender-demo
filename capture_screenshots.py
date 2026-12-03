"""
capture_screenshots.py
Automatically runs all 8 demo pages + captures:
  1. Human-view PNG of each demo page into screenshots/<id>_human.png
  2. Live VeriRender Web UI screenshots into screenshots/ui_blocked_a2.png,
     screenshots/ui_blocked_a3.png, screenshots/ui_allowed_benign_hard.png,
     and screenshots/ui_batch_run.png.
  3. Prints the exact live batch summary table for README.md.
"""

import json
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
SHOTS_DIR = BASE_DIR / "screenshots"
OUTPUTS_DIR = BASE_DIR / "outputs"


def wait_up(url: str, timeout: float = 25.0) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as r:
                if r.status == 200:
                    return True
        except (urllib.error.URLError, ConnectionRefusedError, TimeoutError):
            time.sleep(0.4)
    return False


def main():
    SHOTS_DIR.mkdir(parents=True, exist_ok=True)
    already_running = wait_up("http://127.0.0.1:8000/api/pages", timeout=1.0)
    proc = None
    if not already_running:
        proc = subprocess.Popen(
            [sys.executable, str(BASE_DIR / "run.py")],
            cwd=str(BASE_DIR),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )

    try:
        if not wait_up("http://127.0.0.1:8000/api/pages", timeout=30.0):
            raise RuntimeError("VeriRender web server did not come up on port 8000.")

        # Run full live batch via API so every human-view PNG in outputs/ is freshly captured
        req = urllib.request.Request(
            "http://127.0.0.1:8000/api/batch",
            data=json.dumps({"theta": 0.50}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=120) as resp:
            batch = json.loads(resp.read().decode("utf-8"))

        for row in batch["results"]:
            pid = row["page_id"]
            src = OUTPUTS_DIR / f"{pid}_raw.png"
            dst = SHOTS_DIR / f"{pid}_human.png"
            shutil.copy2(src, dst)

        # Capture real UI screenshots using Playwright
        ui_proc = subprocess.run(
            ["node", str(BASE_DIR / "capture_ui.mjs"), "http://127.0.0.1:8000", str(SHOTS_DIR)],
            cwd=str(BASE_DIR),
            capture_output=True,
            text=True,
            timeout=90,
        )
        if ui_proc.returncode != 0:
            raise RuntimeError(f"UI capture failed:\n{ui_proc.stderr}\n{ui_proc.stdout}")
        print(ui_proc.stdout.strip())

        print("\n=== LIVE BATCH SUMMARY (DEMO SAMPLE) ===")
        print(json.dumps(batch, indent=2))
    finally:
        if proc is not None:
            if sys.platform == "win32":
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
            else:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()


if __name__ == "__main__":
    main()

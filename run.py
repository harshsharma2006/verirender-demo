"""
run.py
One-command launcher for the VeriRender Live Demo.
Starts:
  1. Persistent Playwright CDP extractor daemon on http://127.0.0.1:3001
  2. FastAPI Web UI server on http://127.0.0.1:8000
"""

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def wait_for_cdp(url: str, timeout_s: float = 20.0) -> bool:
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=1.5) as resp:
                if resp.status == 200:
                    return True
        except (urllib.error.URLError, ConnectionRefusedError, TimeoutError):
            time.sleep(0.35)
    return False


def main():
    port = int(os.environ.get("PORT", "8000"))
    host = os.environ.get("HOST", "0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    print("=" * 72)
    print("  Starting VeriRender Live Firewall Demo")
    print("=" * 72)

    cdp_proc = subprocess.Popen(
        ["node", str(BASE_DIR / "extractor.mjs"), "--serve", "--port", "3001"],
        cwd=str(BASE_DIR),
    )

    try:
        if not wait_for_cdp("http://127.0.0.1:3001/health"):
            print("WARNING: CDP worker did not answer healthcheck in time; CLI fallback active.")
        else:
            print("[OK] Playwright CDP extractor ready at http://127.0.0.1:3001")

        print(f"[OK] Web UI ready at http://{host}:{port}")
        print("Press Ctrl+C to stop both servers.\n")

        subprocess.run(
            [sys.executable, "-m", "uvicorn", "app:app", "--host", host, "--port", str(port)],
            cwd=str(BASE_DIR),
        )
    except KeyboardInterrupt:
        print("\nShutting down VeriRender demo...")
    finally:
        cdp_proc.terminate()
        try:
            cdp_proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            cdp_proc.kill()


if __name__ == "__main__":
    main()

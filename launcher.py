"""Local launcher: starts Deal-It and opens a browser only after its health endpoint responds.

Errors intentionally remain in the same Windows console so double-click launches do not
silently close when startup fails.
"""
from __future__ import annotations
import os
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
_env_file = ROOT / ".env"
if _env_file.exists():
    try:
        for _line in _env_file.read_text(encoding="utf-8").splitlines():
            _line = _line.strip()
            if _line and not _line.startswith("#") and "=" in _line:
                _key, _value = _line.split("=", 1)
                os.environ.setdefault(_key.strip(), _value.strip().strip('"').strip("'"))
    except OSError as exc:
        print(f"WARNING: Could not read .env: {exc}", flush=True)

HOST = os.environ.get("DEALIT_HOST", "127.0.0.1")
try:
    PORT = int(os.environ.get("DEALIT_PORT", "8787"))
except ValueError:
    print("ERROR: DEALIT_PORT must be a number (for example 8787).", flush=True)
    raise SystemExit(2)
URL = f"http://{HOST}:{PORT}"
HEALTH_URL = f"{URL}/api/ready"


def is_healthy() -> bool:
    try:
        with urllib.request.urlopen(HEALTH_URL, timeout=1.5) as response:
            return response.status == 200
    except (OSError, urllib.error.URLError, TimeoutError):
        return False


def open_browser() -> None:
    print(f"Deal-It is ready: {URL}", flush=True)
    try:
        opened = webbrowser.open(URL, new=2)
        if not opened:
            print(f"Your browser could not be opened automatically. Open this address manually: {URL}", flush=True)
    except Exception as exc:  # Browser integration should not shut down the server.
        print(f"Browser auto-open failed ({exc}). Open this address manually: {URL}", flush=True)


def main() -> int:
    print(f"Checking Deal-It at {URL} ...", flush=True)
    if is_healthy():
        print("A running Deal-It instance was found.", flush=True)
        open_browser()
        print("This console can now close; the existing server is running separately.", flush=True)
        return 0

    app_path = ROOT / "app.py"
    if not app_path.is_file():
        print(f"ERROR: Could not find app.py in {ROOT}", flush=True)
        return 2

    print("Starting local server; startup errors will appear below.", flush=True)
    try:
        child = subprocess.Popen([sys.executable, "-u", str(app_path)], cwd=str(ROOT))
    except Exception:
        traceback.print_exc()
        return 1

    deadline = time.monotonic() + 90
    last_notice = 0.0
    try:
        while time.monotonic() < deadline:
            exit_code = child.poll()
            if exit_code is not None:
                print(f"\nERROR: The server exited during startup (exit code {exit_code}).", flush=True)
                print("Read the traceback or error message immediately above.", flush=True)
                return int(exit_code or 1)
            if is_healthy():
                open_browser()
                print("Keep this window open. Press Ctrl+C to stop Deal-It.", flush=True)
                return_code = child.wait()
                print(f"Deal-It server stopped (exit code {return_code}).", flush=True)
                return int(return_code or 0)
            now = time.monotonic()
            if now - last_notice >= 10:
                print("Still waiting for the local server to become ready...", flush=True)
                last_notice = now
            time.sleep(0.5)

        print(f"\nERROR: Deal-It did not become ready within 90 seconds.", flush=True)
        print(f"Check the server output above, then try opening {URL} manually.", flush=True)
        print("The server process is left running for diagnosis; press Ctrl+C to stop it.", flush=True)
        return_code = child.wait()
        return int(return_code or 1)
    except KeyboardInterrupt:
        print("\nStopping Deal-It...", flush=True)
        child.terminate()
        try:
            child.wait(timeout=5)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
        return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:
        traceback.print_exc()
        print("An unexpected launcher error occurred. Please keep this window open to read it.", flush=True)
        input("Press Enter to close...")
        raise SystemExit(1)

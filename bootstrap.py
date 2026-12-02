"""Dependency/bootstrap runner for Deal-It. Uses only the Python standard library."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
import traceback
from pathlib import Path
from typing import TextIO

ROOT = Path(__file__).resolve().parent
LOG_PATH = ROOT / "dealit-startup.log"


def say(message: str, log: TextIO) -> None:
    print(message, flush=True)
    log.write(message + "\n")
    log.flush()


def run_and_tee(command: list[str], log: TextIO, *, cwd: Path = ROOT) -> int:
    """Stream subprocess output to both the console and a durable log file."""
    say("$ " + subprocess.list2cmdline(command), log)
    process = subprocess.Popen(
        command,
        cwd=str(cwd),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        encoding="utf-8",
        errors="replace",
        bufsize=1,
    )
    assert process.stdout is not None
    try:
        for line in process.stdout:
            print(line, end="", flush=True)
            log.write(line)
            log.flush()
        return process.wait()
    except KeyboardInterrupt:
        say("Interrupt received; stopping the child process...", log)
        try:
            process.terminate()
            process.wait(timeout=5)
        except (OSError, subprocess.TimeoutExpired):
            process.kill()
            process.wait()
        return 130


def main() -> int:
    try:
        with LOG_PATH.open("w", encoding="utf-8", errors="replace") as log:
            say("Deal-It bootstrap started at " + time.strftime("%Y-%m-%d %H:%M:%S"), log)
            say("Install folder: " + str(ROOT), log)
            say("System Python: " + sys.executable, log)
            say("Python version: " + sys.version.replace("\n", " "), log)

            if sys.version_info < (3, 10):
                say("ERROR: Deal-It requires Python 3.10 or newer.", log)
                return 2

            required = [ROOT / "app.py", ROOT / "requirements.txt", ROOT / "launcher.py"]
            missing = [str(path.name) for path in required if not path.is_file()]
            if missing:
                say("ERROR: Required files are missing: " + ", ".join(missing), log)
                say("Extract the complete ZIP into a new folder; do not run a file from inside the ZIP viewer.", log)
                return 2

            if os.name == "nt":
                venv_python = ROOT / ".venv" / "Scripts" / "python.exe"
            else:
                venv_python = ROOT / ".venv" / "bin" / "python"

            if not venv_python.is_file():
                say("[1/4] Creating a virtual environment...", log)
                code = run_and_tee([sys.executable, "-m", "venv", str(ROOT / ".venv")], log)
                if code != 0:
                    say("ERROR: Python could not create the virtual environment.", log)
                    say("On Windows, repair/reinstall Python and enable the pip/venv components.", log)
                    return code or 1
            else:
                say("[1/4] Existing virtual environment found.", log)

            say("[2/4] Installing/checking required packages (internet is needed on first run)...", log)
            code = run_and_tee(
                [str(venv_python), "-m", "pip", "--disable-pip-version-check", "install", "-r", str(ROOT / "requirements.txt")],
                log,
            )
            if code != 0:
                say("ERROR: Package installation failed. Deal-It has not started.", log)
                say("Check internet access, proxy/firewall settings, then run run.bat again.", log)
                return code or 1

            env_file = ROOT / ".env"
            if not env_file.exists():
                say("[3/4] Creating local .env (API keys are optional)...", log)
                example = ROOT / ".env.example"
                if example.is_file():
                    shutil.copyfile(example, env_file)
                else:
                    say("WARNING: .env.example is missing; built-in defaults will be used.", log)
            else:
                say("[3/4] Existing .env retained.", log)

            say("[4/4] Starting Deal-It server and waiting for browser readiness...", log)
            say("Expected address: http://127.0.0.1:8787", log)
            return run_and_tee([str(venv_python), "-u", str(ROOT / "launcher.py")], log)
    except KeyboardInterrupt:
        print("Startup interrupted by user.", flush=True)
        return 130
    except Exception:
        details = traceback.format_exc()
        print(details, flush=True)
        try:
            with LOG_PATH.open("a", encoding="utf-8", errors="replace") as log:
                log.write("\nUNHANDLED BOOTSTRAP ERROR\n" + details + "\n")
        except OSError:
            pass
        return 1


if __name__ == "__main__":
    raise SystemExit(main())

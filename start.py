"""Start backend, frontend and read-only maintenance checks together."""

import os
import subprocess
import sys
import time

from dotenv import load_dotenv

load_dotenv()


def main() -> None:
    env = os.environ.copy()
    commands = [
        [sys.executable, "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000"],
        [sys.executable, "-m", "streamlit", "run", "frontend/app.py"],
        [sys.executable, "-m", "maintenance.cli", "watch"],
    ]
    processes = [subprocess.Popen(command, env=env) for command in commands]
    try:
        while all(process.poll() is None for process in processes):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
        print("All components stopped")


if __name__ == "__main__":
    main()

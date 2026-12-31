"""Session leader for a worker. Only ever signal our own private group."""
import os
import signal
import subprocess
import sys


def guarded(command):
    return [sys.executable, "-I", "-S", os.path.abspath(__file__), str(os.getpid()), *command]


if __name__ == "__main__":
    owner = int(sys.argv[1])
    if os.getpgrp() != os.getpid() or os.getppid() != owner:
        sys.exit(1)
    child = subprocess.Popen(sys.argv[2:])
    # Normal shutdown signals the whole group. Keep the leader alive while
    # a stubborn child is still running, so the owner can escalate safely.
    signal.signal(signal.SIGTERM, lambda *_: None)
    while True:
        if os.getppid() != owner:
            os.killpg(os.getpid(), signal.SIGKILL)
        try:
            status = child.wait(timeout=0.1)
        except subprocess.TimeoutExpired:
            continue
        if status < 0:
            if -status == signal.SIGTERM:
                signal.signal(signal.SIGTERM, signal.SIG_DFL)
            os.kill(os.getpid(), -status)
        sys.exit(status)

"""Activate the embedded service for this login. Never mutate installed venvs."""
import fcntl
import json
import os
from pathlib import Path
import plistlib
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import zipfile

HOME = Path.home() / "Library/Application Support/GPU Pipeline"
AGENT = Path.home() / "Library/LaunchAgents/com.gpupipeline.service.plist"
DOMAIN = f"gui/{os.getuid()}"
LABEL = DOMAIN + "/com.gpupipeline.service"


def request(op):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(10)
        sock.connect(str(HOME / "pipeline.sock"))
        sock.sendall(json.dumps({"op": op}).encode() + b"\n")
        with sock.makefile("rb") as stream:
            data = json.loads(stream.readline(32 << 20))
            if "error" in data:
                raise RuntimeError(data["error"])
            return data


def atomic(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def reload_agent(data):
    ctl = "/bin/launchctl"
    if subprocess.run([ctl, "print", LABEL], stdout=subprocess.DEVNULL).returncode == 0:
        subprocess.run([ctl, "bootout", LABEL], check=True, timeout=30)
    atomic(AGENT, data)
    # bootout can return before launchd has released the old label.
    for attempt in range(5):
        try:
            subprocess.run([ctl, "bootstrap", DOMAIN, str(AGENT)], check=True, timeout=10)
            return
        except subprocess.CalledProcessError as error:
            if error.returncode != 5 or attempt == 4:
                raise
            time.sleep(1)


def prepare(payload, version, current):
    agent = plistlib.loads(current)
    args = agent["ProgramArguments"]
    if agent["Label"] != "com.gpupipeline.service" or args[-3:] != ["serve", "--config", str(HOME / "config.json")]:
        raise RuntimeError("Custom LaunchAgent requires manual migration")
    root = HOME / "releases"
    root.mkdir(mode=0o700, exist_ok=True)
    wheel = payload / f"gpu_pipeline-{version}-py3-none-any.whl"
    with zipfile.ZipFile(wheel) as archive:
        if shutil.disk_usage(root).free < sum(i.file_size for i in archive.infolist()) + (128 << 20):
            raise RuntimeError("Insufficient space to stage update")
        stage = Path(tempfile.mkdtemp(prefix=version + "-", dir=root))
        archive.extractall(stage)
    env = agent.setdefault("EnvironmentVariables", {})
    env.update(PYTHONPATH=str(stage), PYTHONSAFEPATH="1", GPU_PIPELINE_RELEASE=version)
    python = HOME / "service-venv/bin/python"
    agent["ProgramArguments"] = [str(python), "-m", "gpu_pipeline", *args[-3:]]
    workers = {v for k, v in env.items() if k.endswith("_PYTHON")}
    for interpreter in [python, *sorted(workers)]:
        subprocess.run([str(interpreter), "-c",
            "import gpu_pipeline,sys,importlib.metadata as m; from pathlib import Path; "
            "assert Path(gpu_pipeline.__file__).parent.parent == Path(sys.argv[1]); "
            "assert m.version('gpu-pipeline') == sys.argv[2]", str(stage), version],
            cwd=stage, env=env, timeout=30, check=True)
    subprocess.run([str(python), "-c",
        "import sys; from gpu_pipeline.runtimes import load_runtime_config; load_runtime_config(sys.argv[1])",
        str(HOME / "config.json")], cwd=stage, env=env, timeout=30, check=True)
    return plistlib.dumps(agent)


def healthy(version, names):
    return wait_for_service(version, names)


def wait_for_service(version, names):
    for _ in range(30):
        try:
            status = request("status")
            actual = status.get("service_version")
            legacy = not status.get("handoff_supported") and version in (None, "0.8.1")
            if actual == version or (actual is None and legacy):
                found = {m["name"] for m in request("models")["models"]}
                if names is None or names == found:
                    return True
        except (OSError, ValueError, RuntimeError):
            pass
        time.sleep(1)
    return False


def restore(backup, names=None):
    data = backup.read_bytes()
    previous = plistlib.loads(data).get("EnvironmentVariables", {}).get("GPU_PIPELINE_RELEASE")
    reload_agent(data)
    if not wait_for_service(previous, names):
        raise RuntimeError("Rollback failed health check. LaunchAgent backup retained.")
    backup.unlink()


def activate(payload):
    backup = HOME / "pending-update.plist"
    if backup.exists():
        restore(backup)
        return
    version = (payload / "VERSION").read_text().strip()
    current = AGENT.read_bytes()
    env = plistlib.loads(current).get("EnvironmentVariables", {})
    old = env.get("GPU_PIPELINE_RELEASE")
    if not old:
        from importlib.metadata import version as installed
        old = installed("gpu-pipeline")
    if tuple(map(int, old.split("."))) >= tuple(map(int, version.split("."))):
        return
    new = prepare(payload, version, current)
    names = {m["name"] for m in request("models")["models"]}
    for _ in range(360):
        status = request("status")
        if status.get("handoff_supported"):
            if request("prepare_update")["ready"]:
                break
        elif old == "0.8.1" and not any(status[k] for k in ("queued", "active_model", "loading_model")):
            # Legacy service commits acceptance to SQLite before replying.
            break
        time.sleep(5)
    else:
        raise TimeoutError("Queue remained busy. Relaunch to retry.")
    if current != AGENT.read_bytes():
        raise RuntimeError("LaunchAgent changed while waiting")
    atomic(backup, current)
    try:
        reload_agent(new)
        if not healthy(version, names):
            raise RuntimeError("Service failed postflight")
    except Exception:
        restore(backup, names)
        raise
    backup.unlink()


if __name__ == "__main__":
    os.umask(0o077)
    with (HOME / "activation.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        activate(Path(__file__).resolve().parent)

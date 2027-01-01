"""Local menu operations. Only the installed user's agent and catalog are addressed."""
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import plistlib
import socket
import subprocess
import sys
import time

from .discovery import _scan, save_additions
from .runtimes import RuntimeModel
from .sd_checkpoints import PROFILES, identify

HOME = Path.home() / "Library/Application Support/GPU Pipeline"
AGENT = Path.home() / "Library/LaunchAgents/com.gpupipeline.service.plist"
DOMAIN = f"gui/{os.getuid()}"
LABEL = DOMAIN + "/com.gpupipeline.service"


def request(op, **fields):
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(120 if op == "loras" else 2)
        sock.connect(str(HOME / "pipeline.sock"))
        sock.sendall(json.dumps(dict(op=op, **fields)).encode() + b"\n")
        with sock.makefile("rb") as stream:
            reply = json.loads(stream.readline(32 << 20))
        if "error" in reply:
            raise ValueError(reply["error"])
        return reply


def control(*args):
    return subprocess.run(["/bin/launchctl", *args], capture_output=True, text=True, timeout=8)


def registered():
    result = control("print", LABEL)
    if result.returncode == 0:
        if f"path = {AGENT}\n" not in result.stdout:
            raise ValueError("Unexpected service registration. Check the installation.")
        return True
    if "Could not find service" not in result.stderr:
        raise ValueError(result.stderr or "Cannot inspect launchd")
    return False


def state():
    if not registered():
        try:
            request("ping")
        except (ConnectionRefusedError, FileNotFoundError):
            return "Stopped"
        return "Unreachable"
    ping = request("ping")
    if ping.get("service") != "gpu-pipeline" or ping.get("ok") is not True:
        raise ValueError("Unexpected service response")
    status = request("status")
    return "Busy" if status["queued"] or status["active_model"] or status["loading_model"] else "Ready"


def wait_state(expected):
    for _ in range(30):
        try:
            current = state()
            if current in expected:
                return current
        except (OSError, ValueError, KeyError):
            pass
        time.sleep(.3)
    raise ValueError("Service transition timed out. Refresh the menu and check service.log.")


def transition(action):
    if AGENT.is_symlink() or AGENT.stat().st_uid != os.getuid():
        raise ValueError("Invalid LaunchAgent ownership")
    original = AGENT.read_bytes()
    agent = plistlib.loads(original)
    binary = HOME / "service-venv/bin"
    suffix = ["serve", "--config", str(HOME / "config.json")]
    if agent["Label"] != LABEL.split("/")[-1] or agent["ProgramArguments"] not in (
            [str(binary / "gpu-pipeline"), *suffix],
            [str(binary / "python"), "-m", "gpu_pipeline", *suffix]):
        raise ValueError("Custom LaunchAgent. Use the installed GPU Pipeline service.")
    current = state()
    if action in ("stop", "restart"):
        if current != "Ready" or request("prepare_update").get("ready") is not True:
            raise ValueError("Service busy or updating. Wait for work to finish and retry.")
        if not registered() or AGENT.read_bytes() != original:
            raise ValueError("Service changed. Retry in one minute.")
        control("bootout", LABEL).check_returncode()
        current = wait_state({"Stopped"})
        if action == "stop":
            return current
    if current != "Stopped" or AGENT.read_bytes() != original:
        raise ValueError("Cannot start while the agent is active or changed.")
    for _ in range(5):
        result = control("bootstrap", DOMAIN, str(AGENT))
        if not result.returncode or registered():
            break
        time.sleep(.5)
    else:
        raise ValueError("Launch failed. Choose Start Service to retry.")
    return wait_state({"Ready", "Busy"})


def checkpoints(config, roots, selection=None):
    if config.is_symlink():
        raise ValueError("Use the original configuration file.")
    original = config.read_bytes()
    catalog = json.loads(original)
    rows, identities = _scan([Path(r) for r in roots], catalog["models"])
    candidates = []
    for row in rows:
        if row["status"] != "add" or not row.get("sd_architecture"):
            continue
        path = Path(row["path"])
        token = hashlib.sha256(original + repr((row, identities[path])).encode()).hexdigest()
        if selection is None:
            candidates.append(dict(id=token, name=row["name"], kind="checkpoint",
                                   families=PROFILES[row["sd_architecture"]], path=str(path)))
        elif selection["id"] == token:
            if selection["family"] not in PROFILES[row["sd_architecture"]]:
                raise ValueError("Choose a compatible training family.")
            del row["status"]
            row["sd_family"] = selection["family"]
            RuntimeModel(**row)
            with contextlib.redirect_stdout(sys.stderr):
                save_additions(config, original, catalog, [row])
            return "Checkpoint saved. Restart to activate."
    if selection is not None:
        raise ValueError("Checkpoint or configuration changed. Rescan before saving.")
    return candidates


def adapters(roots, selection=None):
    if selection is not None:
        request("loras", roots=roots, revision=selection["revision"],
                changes=[{"id": selection["id"]}])
        return "LoRA saved to the live catalog."
    known = {item["id"] for item in request("loras")["adapters"]}
    result = request("loras", roots=roots)
    candidates = []
    warnings = list(result["warnings"])
    for item in result["adapters"]:
        if item["id"] in known:
            continue
        try:
            if not item["family"] or item["missing"]:
                raise ValueError("missing file or unknown family")
            identify(item["path"], tensor_names=True)
        except (OSError, ValueError) as exc:
            warnings.append(f"{item['name']}: {exc}")
            continue
        candidates.append(dict(kind="adapter", name=item["name"], id=item["id"],
                               path=item["path"], families=[item["family"]], revision=result["revision"]))
    return candidates, warnings


def run(data):
    action = data["action"]
    if action == "status":
        return dict(state=state())
    with (HOME / "activation.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if action in ("start", "restart", "stop"):
            return dict(state=transition(action))
        config = HOME / "config.json"
        if action == "check_update":
            current = state()
            if current not in ("Ready", "Busy"):
                raise ValueError("Start GPU Pipeline before checking for updates.")
            saved = {m["name"] for m in json.loads(config.read_bytes()).get("models", [])}
            active = {m["name"] for m in request("models")["models"]}
            if saved != active:
                raise ValueError("Restart the service to activate model changes before updating.")
            return dict(state=current)
        roots = data["roots"]
        if action == "preview":
            items = checkpoints(config, roots)
            try:
                extra, warnings = adapters(roots)
                items.extend(extra)
            except (ValueError, OSError) as exc:
                warnings = [f"LoRA scan needs a running service. {exc}"]
            return dict(items=items, message="\n".join(warnings[:5]))
        if action == "save":
            selection = data["selection"]
            if selection["kind"] == "checkpoint":
                return dict(message=checkpoints(config, roots, selection))
            return dict(message=adapters(roots, selection))
        raise ValueError("Unknown menu operation")


if __name__ == "__main__":
    try:
        print(json.dumps(run(json.load(sys.stdin))))
    except Exception as error:
        print(json.dumps(dict(error=str(error) or "Operation failed. Refresh and retry.")))

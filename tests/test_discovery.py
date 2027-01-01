import io
import json
import shutil
import struct
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from gpu_pipeline.discovery import discover_cli
from gpu_pipeline.runtimes import load_runtime_config


def gguf(path, architecture="llama", kind="model"):
    def string(value):
        return struct.pack("<Q", len(value)) + value.encode()

    data = struct.pack("<4sIQQ", b"GGUF", 3, 1, 2)
    for key, value in [("general.architecture", architecture), ("general.type", kind)]:
        data += string(key) + struct.pack("<I", 8) + string(value)
    path.write_bytes(data)
    return path


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.config = self.root / "catalog.json"
        self.config.write_text('{"memory_budget_bytes":9999999, "models":[]}')
        self.original = self.config.read_bytes()

    def scan(self, *roots, confirm=None):
        output = io.StringIO()
        with patch("builtins.input", return_value=confirm, side_effect=confirm if callable(confirm) else None) as prompt:
            with redirect_stdout(output):
                discover_cli(self.config, list(roots or [self.root]), confirm is not None)
            if confirm is None:
                prompt.assert_not_called()
        return json.JSONDecoder().raw_decode(output.getvalue())[0]

    def test_preview_confirmation_rescan_and_restore(self):
        gguf(self.root / "example.gguf")
        mlx = self.root / "Local MLX"
        mlx.mkdir()
        (mlx / "config.json").write_text('{"model_type":"llama","architectures":["LlamaForCausalLM"]}')
        (mlx / "model.safetensors").write_bytes(b"test")
        (mlx / "tokenizer.json").write_text("{}")
        bundle = self.root / "Depth.mlpackage"
        (bundle / "Data").mkdir(parents=True)
        (bundle / "Data" / "m.mlmodel").write_bytes(b"test")
        (bundle / "Manifest.json").write_text(
            '{"rootModelIdentifier":"m","itemInfoEntries":{"m":{"path":"m.mlmodel"}}}')
        rows = self.scan(self.root, mlx)
        self.assertEqual(len(rows), 3)
        self.assertEqual({r["runtime"] for r in rows}, {"mlx", "llama.cpp", "coreml"})
        self.assertTrue(all(r["status"] == "add" and r["memory_bytes"] > 0 for r in rows))
        self.scan(confirm="no")
        self.assertEqual(self.original, self.config.read_bytes())
        self.assertEqual(list(self.root.glob("*.bak-*")), [])
        self.scan(confirm="yes")
        models, budget = load_runtime_config(self.config)
        self.assertEqual({m.task for m in models}, {"chat", "depth-estimation"})
        self.assertEqual(budget, 9999999)
        self.assertEqual([r["status"] for r in self.scan(confirm="yes")], ["existing"] * 3)
        backup, = self.root.glob("*.bak-*")
        for path in (self.config, backup):
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        shutil.copyfile(backup, self.config)
        self.assertEqual(self.config.read_bytes(), self.original)

    def test_incomplete_and_uncertain_are_reported_only(self):
        gguf(self.root / "foo.gguf", kind="adapter")
        gguf(self.root / "bar.gguf", architecture="clip")
        gguf(self.root / "unsupported.gguf", architecture="something-else")
        (self.root / "empty.gguf").touch()
        (self.root / "bad.gguf").write_bytes(b"GGUF")
        (self.root / "Incomplete.mlpackage").mkdir()
        (self.root / "unknown.mlmodel").write_bytes(b"test")
        (self.root / "model.safetensors").write_bytes(b"test")
        rows = self.scan(confirm="yes")
        self.assertEqual(len(rows), 8)
        self.assertTrue(all(r["status"] == "review" and r["reason"] for r in rows))
        self.assertEqual(self.config.read_bytes(), self.original)

    def test_shards_missing(self):
        (self.root / "config.json").write_text("{}")
        (self.root / "model.safetensors").write_bytes(b"test")
        (self.root / "model.safetensors.index.json").write_text('{"weight_map":{"a":"missing.safetensors"}}')
        self.assertIn("shard", self.scan()[0]["reason"])

    def test_moves_duplicates_conflicts_and_manual_overrides(self):
        old = self.root / "old"
        old.mkdir()
        moved = gguf(old / "moved.gguf")
        manual = gguf(old / "manual.gguf")
        self.scan(confirm="yes")
        config = json.loads(self.config.read_bytes())
        config["models"][0].update(name="custom", gpu_layers=3)
        self.config.write_text(json.dumps(config))
        moved.rename(self.root / moved.name)
        gguf(self.root / "CUSTOM.gguf")
        gguf(self.root / "repeated.gguf")
        gguf(old / "repeated.gguf")
        gguf(self.root / "new.gguf")
        rows = self.scan(self.root, old, confirm="yes")
        self.assertEqual(sum(r.get("reason") == "alias conflict" for r in rows), 3)
        self.assertTrue(any("possible move" in r.get("reason", "") for r in rows))
        self.assertEqual(next(r["name"] for r in rows if r["path"] == str(manual)), "custom")
        result = json.loads(self.config.read_bytes())["models"]
        self.assertEqual(result[:2], config["models"])
        self.assertEqual(len(result), 3)

    def test_stale_catalog_and_files(self):
        path = gguf(self.root / "stale.gguf")
        def replace_file(_):
            path.write_bytes(b"bad")
            return "yes"
        with self.assertRaisesRegex(ValueError, "model files changed"):
            self.scan(confirm=replace_file)
        self.assertEqual(self.original, self.config.read_bytes())
        gguf(path)
        def replace_catalog(_):
            self.config.write_text("{}")
            return "yes"
        with self.assertRaisesRegex(ValueError, "catalog changed"):
            self.scan(confirm=replace_catalog)
        self.assertEqual(self.config.read_text(), "{}")

    def test_skip_links_and_report_inaccessible_root(self):
        (self.root / "loop").symlink_to(self.root)
        (self.root / "bad.gguf").symlink_to(self.config)
        self.assertEqual(self.scan(), [])
        rows = self.scan(self.root / "loop", self.root / "missing")
        self.assertEqual([r["status"] for r in rows], ["review", "review"])

    def test_new_catalog_only_created_on_confirmation(self):
        self.config.unlink()
        gguf(self.root / "example.gguf")
        self.scan()
        self.assertFalse(self.config.exists())
        self.scan(confirm="yes")
        self.assertEqual(json.loads(self.config.read_text())["models"][0]["name"], "example")


class AdapterDiscoveryTests(unittest.TestCase):
    def test_metadata_only(self):
        from gpu_pipeline.discovery import inspect_adapter
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp, "pencil.safetensors")
            path.write_bytes(struct.pack("<Q", 1 << 30))
            with self.assertRaises(ValueError):
                inspect_adapter(path)
            for keys in [["base.weight"], ["test.lora_A.weight", "test.lora_B.weight"]]:
                raw = json.dumps({key: {} for key in keys}).encode()
                path.write_bytes(struct.pack("<Q", len(raw)) + raw)
                if len(keys) == 1:
                    self.assertIsNone(inspect_adapter(path))
                else:
                    self.assertEqual(inspect_adapter(path)["category"], "Pencil & sketch")


class MenuTests(unittest.TestCase):
    def setUp(self):
        from gpu_pipeline import menu_scan as menu
        import plistlib
        self.menu = menu
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name).resolve()
        self.config = root / "config.json"
        self.config.write_text('{"models": [], "custom": 5}')
        self.folder = root / "models"
        self.folder.mkdir()
        self.roots = [str(self.folder)]
        agent = root / "agent.plist"
        agent.write_bytes(plistlib.dumps(dict(Label="com.gpupipeline.service",
            ProgramArguments=[str(root / "service-venv/bin/gpu-pipeline"), "serve", "--config", str(self.config)])))
        for key, value in (("HOME", root), ("AGENT", agent)):
            change = patch.object(menu, key, value)
            change.start()
            self.addCleanup(change.stop)

    def checkpoint(self):
        path = self.folder / "demo.safetensors"
        data = {k: dict(shape=[1, 768], data_offsets=[0, 1]) for k in (
            "model.diffusion_model.attn2.to_k.weight", "first_stage_model.test", "cond_stage_model.test")}
        header = json.dumps(data).encode()
        path.write_bytes(struct.pack("<Q", len(header)) + header + b"x")
        return path

    def test_preview_stale_and_backup(self):
        path = self.checkpoint()
        original = self.config.read_bytes()
        scan = self.menu.checkpoints
        item, = scan(self.config, self.roots)
        self.assertEqual(original, self.config.read_bytes())
        with self.assertRaises(ValueError):
            scan(self.config, self.roots, dict(item, family="sdxl"))
        selection = dict(item, family="sd15")
        self.config.write_bytes(original + b" ")
        with self.assertRaises(ValueError):
            scan(self.config, self.roots, selection)
        self.config.write_bytes(original)
        path.write_bytes(path.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            scan(self.config, self.roots, selection)
        self.assertFalse(scan(self.config, self.roots))
        self.checkpoint()
        item, = scan(self.config, self.roots)
        scan(self.config, self.roots, dict(item, family="sd15"))
        self.assertFalse(scan(self.config, self.roots))
        self.assertEqual(json.loads(self.config.read_text())["custom"], 5)
        self.assertTrue(any(p.read_bytes() == original for p in self.config.parent.iterdir() if p.is_file()))

    def test_offline_and_stale_lora(self):
        self.checkpoint()
        with patch.object(self.menu, "request", side_effect=ConnectionRefusedError):
            result = self.menu.run(dict(action="preview", roots=self.roots))
            self.assertIn("running service", result["message"])
            self.assertEqual(len(result["items"]), 1)
        with patch.object(self.menu, "request", side_effect=ValueError("Catalog changed")) as request:
            with self.assertRaisesRegex(ValueError, "changed"):
                self.menu.adapters(self.roots, dict(id="abc", revision="old"))
            request.assert_called_once_with("loras", roots=self.roots, revision="old", changes=[{"id": "abc"}])

    def test_busy_or_late_work_blocks_stop(self):
        for state in ("Busy", "Unreachable", "Ready"):
            with patch.object(self.menu, "state", return_value=state), \
                    patch.object(self.menu, "request", return_value={"ready": False}), \
                    patch.object(self.menu, "control") as ctl:
                with self.assertRaises(ValueError):
                    self.menu.transition("stop")
                ctl.assert_not_called()

    def test_restart_order_and_probe(self):
        with patch.object(self.menu, "state", side_effect=["Ready", "Stopped", "Ready"]), \
                patch.object(self.menu, "registered", return_value=True), \
                patch.object(self.menu, "request", return_value={"ready": True}), \
                patch.object(self.menu, "control") as ctl:
            ctl.return_value.returncode = 0
            self.assertEqual(self.menu.transition("restart"), "Ready")
            self.assertEqual([call.args[0] for call in ctl.call_args_list], ["bootout", "bootstrap"])
        with patch.object(self.menu, "registered", return_value=True), \
                patch.object(self.menu, "request", return_value={"ok": False}), \
                patch.object(self.menu.time, "sleep"):
            with self.assertRaisesRegex(ValueError, "timed out"):
                self.menu.wait_state({"Ready"})

    def test_update_lock_blocks_duplicate_actions(self):
        import fcntl
        with (self.menu.HOME / "activation.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            with self.assertRaises(BlockingIOError):
                self.menu.run(dict(action="stop"))

    def test_adapter_preview_confirmation_and_partial_download(self):
        from gpu_pipeline.loras import Catalog
        catalog = Catalog([], self.config.parent / "loras.json")
        data = {"__metadata__": {"ss_base_model_version": "sdxl"},
                "layer.lora_down.weight": {"data_offsets": [0, 1]},
                "layer.lora_up.weight": {"data_offsets": [1, 2]}}
        header = json.dumps(data).encode()
        path = self.folder / "texture.safetensors"
        path.write_bytes(struct.pack("<Q", len(header)) + header + b"xy")
        def local(op, **fields):
            self.assertEqual(op, "loras")
            return catalog.query(**fields)
        with patch.object(self.menu, "request", side_effect=local):
            items, _ = self.menu.adapters(self.roots)
            self.assertEqual(len(items), 1)
            self.assertFalse(catalog.path.exists())
            original = path.read_bytes()
            path.write_bytes(original[:-1])
            self.assertFalse(self.menu.adapters(self.roots)[0])
            with self.assertRaises(ValueError):
                self.menu.adapters(self.roots, items[0])
            path.write_bytes(original)
            self.menu.adapters(self.roots, items[0])
            self.assertFalse(self.menu.adapters(self.roots)[0])
            self.assertEqual(len(json.loads(catalog.path.read_text())), 1)

    def test_update_deferred_while_stopped_or_pending_restart(self):
        check = {"action": "check_update"}
        with patch.object(self.menu, "state", return_value="Stopped"), patch.object(self.menu, "request") as query:
            with self.assertRaisesRegex(ValueError, "Start"):
                self.menu.run(check)
            query.assert_not_called()
        with patch.object(self.menu, "state", return_value="Ready"), \
                patch.object(self.menu, "request", return_value={"models": []}) as query:
            self.assertEqual(self.menu.run(check)["state"], "Ready")
            self.checkpoint()
            item, = self.menu.checkpoints(self.config, self.roots)
            self.menu.checkpoints(self.config, self.roots, dict(item, family="sd15"))
            with self.assertRaisesRegex(ValueError, "Restart"):
                self.menu.run(check)
            query.return_value = {"models": [{"name": item["name"]}]}
            self.assertEqual(self.menu.run(check)["state"], "Ready")

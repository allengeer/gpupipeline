import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from gpu_pipeline import image_jobs
from gpu_pipeline.loras import Catalog
from gpu_pipeline.runtimes import RuntimeModel


class AdapterTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.model = self.root / "flux-2-klein-9b.gguf"
        self.model.touch()
        source = str(self.model)
        self.cfg = RuntimeModel("model", "stable-diffusion.cpp", source, 1, task="image-generation",
                                sdcpp_vae_path=source, sdcpp_llm_path=source)
        self.path = self.root / "loras.json"
        self.catalog = Catalog([self.cfg], self.path)
        for i in (1, 2):
            header = json.dumps({"lora_A.weight": {}, "lora_B.weight": {},
                                 "__metadata__": {"trigger_words": str(i)}}).encode()
            (self.root / f"pencil{i}.safetensors").write_bytes(len(header).to_bytes(8, "little") + header)
        preview = self.catalog.query([self.root])
        self.assertFalse(self.path.exists())
        self.assertTrue(all(not row["family"] for row in preview["adapters"]))
        self.ids = [row["id"] for row in preview["adapters"]]
        changes = [dict(id=k, family="klein-9b", category="Paper", strength=0.6) for k in self.ids]
        self.catalog.query([self.root], changes, preview["revision"])

    def test_rescan_and_backup(self):
        before = self.catalog.query()
        (self.root / "pencil1.safetensors").rename(self.root / "moved.safetensors")
        with self.assertRaises(ValueError):
            self.catalog.query([self.root], [], before["revision"])
        preview = self.catalog.query([self.root, self.root])
        self.assertEqual(len(preview["adapters"]), 2)
        self.assertIn("Moved", preview["warnings"][0])
        self.catalog.query([self.root], [{"id": k} for k in self.ids], preview["revision"])
        self.assertEqual(len(list(self.root.glob("loras.json.bak-*"))), 1)
        for row in Catalog([self.cfg], self.path).query()["adapters"]:
            self.assertEqual((row["category"], row["strength"], row["missing"]), ("Paper", 0.6, False))

    def test_validation(self):
        item = dict(id=self.ids[0])
        for fields in (dict(strength=-1), dict(strength=float("nan")), dict(strength=3),
                       dict(id="unknown"), dict(path="other")):
            with self.assertRaises(ValueError):
                self.catalog.resolve(self.cfg, dict(loras=[item | fields]))
        base = RuntimeModel("base", "stable-diffusion.cpp", "klein-base-9b.gguf", 1, task="image-generation")
        with self.assertRaises(ValueError):
            self.catalog.resolve(base, dict(loras=[item]))
        self.assertFalse(self.catalog.resolve(self.cfg, dict(loras=[item | dict(enabled=False)])))

    def test_blend_and_bypass(self):
        refs = [str(self.root / name) for name in ("a.png", "b.png")]
        for ref in refs:
            Path(ref).write_bytes(b"original")
        layers = [dict(id=k, strength=v) for k, v in zip(self.ids, (0.25, 0.75))]

        def runner(cmd, cwd):
            self.assertEqual([cmd[i+1] for i, arg in enumerate(cmd) if arg == "-r"], refs)
            directory = Path(cmd[cmd.index("--lora-model-dir")+1])
            paths = sorted(directory.glob("*.safetensors"))
            self.assertEqual(len(paths), len(layers))
            parsed = {}
            lines = []
            for i, path in enumerate(paths):
                strength = str(layers[i]["strength"])
                self.assertIn(f"<lora:{path.stem}:{strength}>", cmd[cmd.index("-p")+1])
                parsed[str(path)] = strength
                lines.append(f"(4 / 4) LoRA tensors have been applied, lora_file_path = {path}")
            Path(cmd[cmd.index("-o")+1]).write_bytes(b"result")
            log = 'loras: "' + json.dumps(parsed) + '"\n' + "\n".join(lines)
            return SimpleNamespace(returncode=0, stdout=log.encode(), stderr=b"")

        with patch.object(image_jobs, "HOME", self.root), patch.object(image_jobs, "executable", return_value="cli"):
            for n in (2, 0):
                if not n:
                    layers.clear()
                result = image_jobs.run(self.cfg, dict(prompt="draw", image_paths=refs, loras=layers),
                                        catalog=self.catalog, runner=runner)
                self.assertEqual(len(result["applied"]), n)
                self.assertEqual(result["recipe"]["image_paths"], refs)
                self.assertTrue(all(Path(ref).read_bytes() == b"original" for ref in refs))

    def test_move_then_replace_original_path(self):
        source = self.root / "pencil1.safetensors"
        moved = source.rename(self.root / "z-moved.safetensors")
        source.write_bytes((self.root / "pencil2.safetensors").read_bytes())
        original = self.ids[0]
        self.assertTrue(next(row for row in self.catalog.query()["adapters"]
                             if row["id"] == original)["missing"])
        preview = self.catalog.query([self.root])
        self.catalog.query([self.root], [{"id": original}], preview["revision"])
        saved = self.catalog.resolve(self.cfg, {"loras": [{"id": original}]})[0]
        self.assertEqual(saved["path"], str(moved))
        self.assertEqual(saved["strength"], 0.6)

    def test_conflicting_families_need_confirmation(self):
        path = self.root / "conflict.safetensors"
        header = json.dumps({"lora_A.weight": {}, "lora_B.weight": {},
                             "__metadata__": {"ss_base_model_version": "klein-4b",
                                              "base_model": "klein-base-9b"}}).encode()
        path.write_bytes(len(header).to_bytes(8, "little") + header)
        row = next(r for r in self.catalog.query([self.root])["adapters"] if r["path"] == str(path))
        self.assertEqual(row["family"], "")

    def test_alias_presets_are_independent_of_shared_catalog_strength(self):
        from dataclasses import replace
        models = [replace(self.cfg, name=name, lora_scale=value,
                          lora_path=str(self.root / "pencil1.safetensors"))
                  for name, value in [("soft", 0.2), ("bold", 1.3)]]
        catalog = Catalog(models, self.path)
        aliases = catalog.query()["models"]
        self.assertEqual([m["default_id"] for m in aliases], [self.ids[0]] * 2)
        self.assertEqual([m["default_strength"] for m in aliases], [0.2, 1.3])
        self.assertEqual([catalog.resolve(m, {})[0]["strength"] for m in models], [0.2, 1.3])

class CardTests(unittest.TestCase):
    def test_cards(self):
        from gpu_pipeline.loras import card, _SAMPLE
        rows = [dict(name="9b", family="klein-9b"), dict(name="base", family="klein-base-9b")]
        row = dict(id=_SAMPLE, name="pixelart", family="klein-9b", category="Uncategorized",
                   strength=0.7, negative=False, path="/missing")
        self.assertIsNone(card(row, rows)["preview"])
        self.assertEqual(card(row, rows)["compatible_models"], [])
        with patch("gpu_pipeline.loras.matches_file", side_effect=[True, True]):
            data = card(row, rows)
        self.assertEqual(data["compatible_models"], ["9b"])
        self.assertEqual(data["suggested_category"], "Pixel art")
        self.assertEqual(data["inputs"]["loras"]["strength"]["min"], 0)
        self.assertEqual(data["result"]["mime_type"], "image/png")
        from gpu_pipeline.loras import digest, _PNG_HASH
        self.assertEqual(digest(Path(data["preview"]["path"])), _PNG_HASH)
        with patch("gpu_pipeline.loras.matches_file", return_value=True):
            other = card(dict(row, category="My label", family="", negative=True), rows)
        self.assertIsNone(other["suggested_category"])
        self.assertEqual(other["compatible_models"], [])
        self.assertIsNone(other["preview"])
        self.assertEqual(other["inputs"]["loras"]["strength"]["min"], -2)

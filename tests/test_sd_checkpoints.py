from dataclasses import replace
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace
from gpu_pipeline.sd_checkpoints import identify, adapter_family, bundle
from gpu_pipeline.discovery import _scan
from gpu_pipeline.runtimes import RuntimeModel
from gpu_pipeline.loras import Catalog
from gpu_pipeline.inputs import resolve_inputs
from gpu_pipeline import image_jobs


def checkpoint(file, width):
    prefixes = ["cond_stage_model.x"] if width == 768 else ["conditioner.embedders.0.x","conditioner.embedders.1.x"]
    keys = prefixes + ["first_stage_model.x", "model.diffusion_model.a.attn2.to_k.weight"]
    header = json.dumps({k:dict(shape=[1,width], data_offsets=[i,i+1]) for i,k in enumerate(keys)}).encode()
    file.write_bytes(len(header).to_bytes(8,"little") + header + bytes(len(keys)))


class SDTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.path = self.root/"checkpoint.safetensors"
        checkpoint(self.path, 2048)
        self.cfg = RuntimeModel("sd", "sd-cli", str(self.path), 1, task="image-generation",
                                sd_architecture="sdxl", sd_family="pony")

    def test_unstyled_checkpoint_does_not_wait_for_catalog_scan(self):
        catalog = Catalog([self.cfg], self.root / "loras.json")
        with patch.object(catalog, "snapshot", side_effect=AssertionError("scan lock")):
            self.assertEqual(catalog.resolve(self.cfg, {}), [])
            self.assertEqual(catalog.resolve(self.cfg, {"loras": []}), [])

    def test_discovery(self):
        self.assertEqual(identify(self.path), "sdxl")
        folder = self.root / "sub"
        folder.mkdir()
        checkpoint(folder/"second.safetensors", 768)
        checkpoint(folder/"bad.safetensors", 1280)
        rows,_ = _scan([self.root],[dict(name="control", path=str(self.path), task="controlled-generation")])
        self.assertEqual({r["sd_architecture"] for r in rows if r["status"]=="add"}, {"sdxl","sd15"})
        self.path.write_bytes(self.path.read_bytes()[:-1])
        with self.assertRaises(ValueError):
            identify(self.path)

    def test_bundle(self):
        (self.root/"model_index.json").write_text('{"_class_name":"StableDiffusionPipeline"}')
        for k in ["unet","text_encoder","vae","tokenizer"]:
            d = self.root/k
            d.mkdir()
            (d/"config.json").write_text('{"cross_attention_dim":768}')
            checkpoint(d/"model.safetensors",768)
        (d/"tokenizer.json").write_text("{}")
        self.assertEqual(bundle(self.root),"sd15")
        (self.root/"unet/model.safetensors.index.json").write_text('{"weight_map":{"w":"missing.safetensors"}}')
        with self.assertRaises(ValueError):
            bundle(self.root)

    def test_compatibility(self):
        self.assertEqual(adapter_family("sdxl_base_v1-0 stable-diffusion-v1/lora"), "")
        self.assertEqual(adapter_family("sdxl_base_v0-9"), "")
        self.assertEqual(adapter_family("illustrious-xl"), "illustrious")
        c = Catalog([self.cfg], self.root/"loras.json")
        c.rows = {"a":dict(family="sd15", strength=1, negative=False,name="test")}
        with self.assertRaisesRegex(ValueError, "compatibility"):
            c.resolve(self.cfg, dict(loras=[dict(id="a")],allow_cross_lineage=True))
        with self.assertRaises(ValueError):
            resolve_inputs(self.cfg,dict(prompt="x",image_paths=[str(self.path)]*2))

    def test_sd_edit(self):
        image = next(Path("gpu_pipeline/previews").glob("*.png")).resolve()
        catalog = Catalog([self.cfg], self.root/"loras.json")
        def runner(cmd,cwd):
            self.assertIn("--mask",cmd)
            self.assertIn("-m",cmd)
            self.assertNotIn("--llm",cmd)
            (cwd/"result.png").write_bytes(image.read_bytes())
            return SimpleNamespace(returncode=0,stdout=b"",stderr=b"")
        with patch.object(image_jobs,"HOME",self.root), patch.object(image_jobs,"executable",return_value="sd-cli"):
            result = image_jobs.run(self.cfg,dict(prompt="x", image_paths=[str(image)],mask_path=str(image)),
                                    runner=runner,catalog=catalog)
            self.assertEqual(result["reference_count"],1)

    def test_unknown_and_cross_lineage(self):
        row = _scan([self.root], [])[0][0]
        self.assertEqual(row["sd_architecture"], "sdxl")
        self.assertIsNone(row["sd_family"])
        catalog = Catalog([self.cfg], self.root/"loras.json")
        catalog.rows = {"a":dict(family="illustrious", strength=1, negative=False,name="different")}
        with self.assertRaisesRegex(ValueError, "compatibility"):
            catalog.resolve(self.cfg, dict(loras=[dict(id="a")],allow_cross_lineage=True))

    def test_empty_or_wrong_shard(self):
        self.path.write_bytes((2).to_bytes(8,"little")+b"{}")
        with self.assertRaises(ValueError):
            identify(self.path)
        (self.root/"model_index.json").write_text('{"_class_name":"StableDiffusionPipeline"}')
        folder = self.root / "unet"
        folder.mkdir()
        (folder/"config.json").write_text('{"cross_attention_dim":768}')
        (folder/"model.safetensors.index.json").write_text('{"weight_map":{"absent":"part.safetensors"}}')
        checkpoint(folder/"part.safetensors",768)
        with self.assertRaisesRegex(ValueError, "index mismatch"):
            bundle(self.root)

    def test_inpaint_role_from_header(self):
        from gpu_pipeline.inputs import resolve_inputs
        raw = self.path.read_bytes()
        n = int.from_bytes(raw[:8], 'little')
        meta = json.loads(raw[8:8+n])
        for channels in (9, 5):
            meta["model.diffusion_model.input_blocks.0.0.weight"] = dict(
                shape=[320, channels, 3, 3], data_offsets=[0, 1])
            header = json.dumps(meta).encode()
            self.path.write_bytes(len(header).to_bytes(8, 'little') + header + raw[8+n:])
            row = _scan([self.root], [])[0][0]
            if channels == 5:
                self.assertEqual(row["status"], "review")
                continue
            self.assertEqual(row["sd_role"], "inpainting")
            self.cfg = replace(self.cfg, sd_role=row["sd_role"])
            with self.assertRaisesRegex(ValueError, "mask_path"):
                resolve_inputs(self.cfg, {"prompt":"paint", "image_paths":[str(self.path)]})

    def test_single_file_registration(self):
        from gpu_pipeline.discovery import discover_cli
        checkpoint(self.root/"other.safetensors", 2048)
        config = self.root/"config.json"
        with patch("builtins.input", return_value="yes"), patch("builtins.print"):
            discover_cli(config, [self.path], True, "sdxl", "lightning")
        models = json.loads(config.read_text())["models"]
        self.assertEqual(len(models), 1)
        self.assertEqual(models[0]["sd_profile"], "lightning")

    def test_lightning(self):
        from gpu_pipeline.sd_checkpoints import defaults
        self.assertEqual(defaults(self.cfg)["steps"], 24)
        self.cfg = replace(self.cfg, sd_profile="lightning")
        self.assertEqual(defaults(self.cfg)["steps"], 6)
        with self.assertRaises(ValueError):
            replace(self.cfg, sd_role="inpainting")

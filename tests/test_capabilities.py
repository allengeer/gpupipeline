import tempfile
import unittest
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from gpu_pipeline.capabilities import Evidence, descriptor, modalities, snapshot, validated
from gpu_pipeline.runtimes import RuntimeModel


class CapabilitiesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.weights = Path(tmp.name) / "model"
        self.weights.write_bytes(b"fixture")
        self.cfg = RuntimeModel("demo", "mlx", str(self.weights), 1)
        self.evidence = Evidence()

    def test_only_matching_valid_run(self):
        cfg = self.cfg
        evidence = self.evidence
        before = snapshot(cfg)[0]
        self.assertIsNotNone(before)
        evidence.observe(cfg, before, "")
        self.assertEqual(evidence.describe(cfg)["state"], "unverified")
        evidence.observe(cfg, before, "hello")
        self.assertEqual(evidence.describe(cfg)["state"], "verified")
        self.assertEqual(Evidence().describe(cfg)["state"], "unverified")
        self.weights.write_bytes(b"other revision")
        evidence.observe(cfg, before, "old worker")
        self.assertEqual(evidence.describe(cfg)["state"], "unverified")
        self.weights.unlink()
        self.assertEqual(evidence.describe(cfg)["reason"], "missing_weights")

    def test_components_and_runtime(self):
        cfg = replace(self.cfg, mmproj_path=str(self.weights.parent / "absent"))
        self.assertEqual(self.evidence.describe(cfg)["reason"], "missing_mmproj_path")
        with patch("gpu_pipeline.capabilities._runtime", return_value=None):
            self.assertEqual(self.evidence.describe(self.cfg)["reason"], "missing_runtime")

    def test_output_contracts(self):
        for task in ("frame-interpolation", "depth-estimation", "image-upscale", "3d-reconstruction"):
            cfg = replace(self.cfg, task=task)
            self.assertIn("image-input", modalities(cfg))
            self.assertNotIn("text", modalities(cfg))
        for task in ("frame-interpolation", "depth-estimation", "music-generation", "ltx-encoder"):
            cfg = replace(self.cfg, task=task)
            self.assertEqual(descriptor(cfg)["kind"], "summary")
            self.assertFalse(validated(cfg, {}))
        self.assertEqual(descriptor(replace(self.cfg, task="tts"))["kind"], "file")
        self.assertEqual(descriptor(replace(self.cfg, task="vision", path="SAM3"))["kind"], "summary")

    def test_png_and_adapter_evidence(self):
        cfg = replace(self.cfg, task="image-generation", lora_path=str(self.weights))
        path = next(Path("gpu_pipeline/previews").glob("*.png"))
        output = dict(path=str(path), width=512, height=512, applied=[])
        self.assertTrue(validated(cfg, output))
        self.assertFalse(validated(cfg, dict(output, width=256)))
        before = snapshot(cfg)[0]
        self.evidence.observe(cfg, before, output)
        self.assertEqual(self.evidence.describe(cfg)["state"], "unverified")
        from gpu_pipeline.loras import digest
        output["applied"] = [dict(id=digest(self.weights))]
        self.evidence.observe(cfg, before, output)
        self.assertEqual(self.evidence.describe(cfg)["state"], "verified")

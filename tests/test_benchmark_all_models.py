import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from benchmarks.benchmark_all_models import _png_fixture, discover_catalog


class AllModelBenchmarkTests(unittest.TestCase):
    def test_catalog_discovers_multimodal_gguf_and_keeps_asset_pack_visible(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            qwen = root / "Qwen4-Test"
            qwen.mkdir()
            (qwen / "Qwen4-Test-Q4_K_M-00001-of-00002.gguf").write_bytes(b"part1")
            (qwen / "Qwen4-Test-Q4_K_M-00002-of-00002.gguf").write_bytes(b"part2-longer")
            (qwen / "mmproj-Qwen4-Test-Q8_0.gguf").write_bytes(b"projector")
            assets = root / "image-models"
            assets.mkdir()
            (assets / "controlnet.safetensors").write_bytes(b"weights")
            catalog = discover_catalog(root)
            model = next(item for item in catalog if item["name"] == "Qwen4-Test")
            asset = next(item for item in catalog if item["name"] == "image-models")
            self.assertEqual(model["task"], "multimodal-chat")
            self.assertEqual(model["path"], str(qwen / "Qwen4-Test-Q4_K_M-00001-of-00002.gguf"))
            self.assertEqual(model["mmproj_path"], str(qwen / "mmproj-Qwen4-Test-Q8_0.gguf"))
            self.assertEqual(asset["support"], "unsupported")

    def test_png_fixture_is_a_valid_png_signature(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "fixture.png"
            _png_fixture(image)
            self.assertEqual(image.read_bytes()[:8], b"\x89PNG\r\n\x1a\n")


if __name__ == "__main__":
    unittest.main()

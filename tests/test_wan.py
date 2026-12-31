import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from gpu_pipeline import wan
from gpu_pipeline.runtimes import RuntimeModel
from gpu_pipeline.inputs import resolve_inputs
from gpu_pipeline.capabilities import descriptor, Evidence


class WanTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = self.root / "weights"
        self.source.touch()
        self.cfg = RuntimeModel("wan", "sd-cli", str(self.source), 1, task="video-generation",
                                sdcpp_llm_path=str(self.source), sdcpp_vae_path=str(self.source))
        for mock in (patch.object(wan, "tool", side_effect=lambda s: s), patch.object(wan, "HOME", self.root),
                     patch.object(wan, "executable", return_value="sd-cli")):
            mock.start()
            self.addCleanup(mock.stop)

    def test_limits(self):
        self.assertEqual(descriptor(self.cfg)["mime_type"], "video/mp4")
        for options in [dict(frames=6), dict(width=300), dict(fps=0), dict(steps=True),
                        dict(width=1280, height=1280, frames=81), dict(prompt="<lora:fake>")]:
            with self.assertRaises(ValueError):
                wan.settings({"prompt":"scene"} | options)
        with self.assertRaises(ValueError):
            resolve_inputs(self.cfg, dict(prompt="scene", image_paths=[str(self.source)] * 2))

    def test_both_modes_and_cleanup(self):
        commands = []
        def run(cmd, cwd):
            commands.append(cmd)
            if cmd[0] == "sd-cli":
                (cwd/"render.avi").touch()
            if cmd[0] == "ffmpeg":
                (cwd/"clip.mp4").write_bytes(b"0000ftyp")
            return SimpleNamespace(returncode=0, stdout=json.dumps({"streams":[dict(width=640,height=384,
                                  nb_read_frames="17",avg_frame_rate="16/1")]}))
        for inputs in ([], [str(self.source)]):
            commands.clear()
            result = wan.render(self.cfg, dict(prompt="scene", image_paths=inputs), run)
            self.assertEqual("-i" in commands[0], bool(inputs))
            self.assertIn("vid_gen", commands[0])
            self.assertTrue(Path(result["path"]).is_file())
        with self.assertRaises(RuntimeError):
            wan.render(self.cfg, dict(prompt="scene", frames=5), run)
        with self.assertRaises(InterruptedError):
            wan.render(self.cfg, dict(prompt="scene"), lambda *a, **k: self.cancel())
        self.assertEqual(len(list((self.root/"generated-videos").iterdir())), 2)

    def cancel(self):
        raise InterruptedError()

    def test_components_stay_under_root(self):
        from gpu_pipeline.discovery import _scan
        folder = self.root / "diffusion_models"
        folder.mkdir()
        (folder/"Wan2.2-TI2V-5B-Q4_K_M.gguf").write_bytes(b"GGUF")
        self.assertIn("bundle root", _scan([folder], [])[0][0]["reason"])

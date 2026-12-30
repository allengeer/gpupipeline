import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

from gpu_pipeline import image_jobs


class ImageJobs(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.source = self.home / 'source.png'
        self.source.touch()
        self.model = self.home / 'diffusion_models/qwen_image_edit_2509_int8_convrot.safetensors'
        self.model.parent.mkdir()
        self.model.touch()
        self.cfg = SimpleNamespace(path=str(self.model), task='material-maps', control_path=str(self.source))
        for mock in (patch.object(image_jobs, 'HOME', self.home),
                     patch.object(image_jobs, 'executable', return_value='sd-cli')):
            mock.start()
            self.addCleanup(mock.stop)

    def test_tatami(self):
        def render(cmd, cwd, **kwargs):
            self.assertEqual((cwd / 'input/texture.png').resolve(), self.source)
            for name in image_jobs.MAPS:
                (cwd / 'output' / f'comfy-tatami-{name}_00000.png').write_bytes(b'PNG')
            (cwd / 'output/height.npy').write_bytes(b'array')
            return SimpleNamespace(returncode=0)
        with patch('subprocess.run', render):
            result = image_jobs.run(self.cfg, {'image': str(self.source)})
        self.assertEqual(set(result['maps']), set(image_jobs.MAPS))
        self.assertFalse(list(self.home.glob('generated-images/*/models')))

    def test_control(self):
        self.cfg.task = 'controlled-generation'
        context = dict(image=str(self.source), prompt='blue sky', control_type='tile')
        for fields in [dict(strength=2), dict(steps=0), dict(control_type='other'), dict(prompt='')]:
            with self.assertRaises(ValueError):
                image_jobs.run(self.cfg, context | fields)
        with patch('subprocess.run', return_value=SimpleNamespace(returncode=0)):
            with self.assertRaisesRegex(RuntimeError, 'Missing'):
                image_jobs.run(self.cfg, context)

    def test_require_each_weight_and_scale(self):
        expected = {"a": {"id": "pencil", "strength": 0.5}}
        good = 'loras: "{"a": "0.5"}"\n(2 / 2) LoRA tensors have been applied, lora_file_path = a'
        image_jobs.verify_application(good, expected)
        for bad in ("", good.replace("2 /", "1 /"), good.replace("0.5", "0.7"),
                    good.replace("path = a", "path = b")):
            with self.assertRaises(RuntimeError):
                image_jobs.verify_application(bad, expected)

    def test_resolved_loader_path_and_execution_weight(self):
        link = self.home / "adapter000.safetensors"
        link.symlink_to(self.source)
        expected = {str(link): {"id": "a", "strength": 0.4}}
        evidence = (f'loras: "{{"{link}": "0.4"}}"\n'
                    f'lora_0 = load_lora("{link}")\n'
                    'model_0 = apply_lora(base_model, lora_0, weight = 0.40000000596, mode = "forward")\n'
                    f'(224 / 224) LoRA tensors have been applied, lora_file_path = {self.source} --- lora.hpp:1168')
        image_jobs.verify_application(evidence, expected)
        for mismatch in (evidence.replace("weight = 0.4", "weight = 0.7"),
                         evidence.replace(str(self.source), str(self.model))):
            with self.assertRaises(RuntimeError):
                image_jobs.verify_application(mismatch, expected)

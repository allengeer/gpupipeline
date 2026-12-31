import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from gpu_pipeline import samples
from gpu_pipeline.loras import Catalog, digest
from gpu_pipeline.runtimes import RuntimeModel
from gpu_pipeline.service import PipelineService


class SampleTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.weight = root / 'adapter.safetensors'
        self.weight.write_bytes(b'fixture')
        self.key = digest(self.weight)
        self.row = dict(id=self.key, family='sdxl', path=str(self.weight), category='art',
                        negative=False, strength=1, name='sample', hint='SDXL', trigger='')
        self.folder = root / 'lora-samples'
        self.folder.mkdir()
        self.file = self.folder / (self.key + '.png')
        self.file.write_bytes(next(Path('gpu_pipeline/previews').glob('*.png')).read_bytes())
        self.source = 'https://civitai.com/images/1'
        entry = dict(source=self.source, width=512, height=512, format='png',
                     weight=samples.fingerprint(self.weight), image=samples.fingerprint(self.file))
        self.index = self.folder / 'index.json'
        self.index.write_text(json.dumps({self.key: entry}))
        models = [RuntimeModel(f, 'sd-cli', str(self.weight), 1, task='image-generation',
                               sd_architecture='sdxl', sd_family=f) for f in ['sdxl','pony']]
        registry = root / 'loras.json'
        registry.write_text(json.dumps({self.key: self.row}))
        self.catalog = Catalog(models, registry)
        backend = SimpleNamespace(loras=self.catalog, models=self.catalog.models)
        self.service = PipelineService(SimpleNamespace(backend=backend), root / 'socket')

    def test_both_queries_filter_and_skip_hashing(self):
        with patch('gpu_pipeline.loras.digest', side_effect=AssertionError('unnecessary hash')):
            row = self.catalog.query()['adapters'][0]
            base, pony = self.service._models()
        self.assertIsNone(row['preview'])
        self.assertEqual(row['sample']['path'], str(self.file))
        self.assertEqual(row['sample']['source'], self.source)
        self.assertEqual(base['lora_samples'], {self.key: row['sample']})
        self.assertEqual(pony['lora_samples'], {})

    def test_changed_or_missing_image(self):
        self.file.write_bytes(b'corrupt')
        self.assertFalse(self.catalog.model_samples())
        self.file.unlink()
        self.assertIsNone(self.catalog.query()['adapters'][0]['sample'])

    def test_replaced_weight(self):
        self.weight.write_bytes(b'other')
        self.assertFalse(self.catalog.model_samples())
        row = self.catalog.query()['adapters'][0]
        self.assertIsNone(row['sample'])
        self.assertTrue(row['missing'])

    def test_bad_source_and_corrupt_index(self):
        self.index.write_text(self.index.read_text().replace(self.source,'https://civitai.com.invalid/x'))
        self.assertFalse(self.catalog.model_samples())
        self.index.write_text('{')
        self.assertIsNone(self.catalog.query()['adapters'][0]['sample'])

    def test_unresolvable_home_does_not_break_model_listing(self):
        with patch.object(Path, "expanduser", side_effect=RuntimeError("unknown user")):
            self.assertEqual(self.service._models()[0]["lora_samples"], {})

    def test_device_number_can_change_on_remount(self):
        old = self.weight.stat()
        remounted = SimpleNamespace(st_dev=old.st_dev+1, st_ino=old.st_ino, st_size=old.st_size,
                                    st_mtime_ns=old.st_mtime_ns, st_ctime_ns=old.st_ctime_ns)
        stamp = samples.fingerprint(self.weight)
        with patch.object(Path, "stat", return_value=remounted):
            self.assertEqual(samples.fingerprint(self.weight), stamp)

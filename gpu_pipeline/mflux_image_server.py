"""Persistent loopback worker for MFlux text-to-image models."""

from __future__ import annotations

import argparse
import json
import secrets
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any


def _generate(model, supports_edit, paths, **options):
    if paths:
        if not supports_edit:
            raise ValueError("This MFlux installation lacks Flux2KleinEdit. Use flux2-klein-gguf or update MFlux.")
        options["image_paths"] = paths
    return model.generate_image(**options)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--variant", required=True)
    parser.add_argument("--quantize", type=int, default=4)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()

    from mflux.models.common.config import ModelConfig
    from mflux.models.flux2 import Flux2Klein

    variant_configs = {
        "flux2-klein-base-4b": ModelConfig.flux2_klein_base_4b,
        "flux2-klein-4b": ModelConfig.flux2_klein_4b,
    }
    try:
        config_factory = variant_configs[args.variant]
    except KeyError as exc:
        raise ValueError(f"Unsupported MFlux FLUX.2 Klein variant {args.variant!r}") from exc
    # The edit variant shares the initializer and also accepts prompt-only jobs.
    try:
        from mflux.models.flux2.variants.edit.flux2_klein_edit import Flux2KleinEdit
    except ImportError:
        Flux2KleinEdit = None
    model = (Flux2KleinEdit or Flux2Klein)(model_config=config_factory(), model_path=args.model_dir, quantize=args.quantize)
    output_dir = Path.home() / "Library" / "Application Support" / "GPU Pipeline" / "generated-images"
    output_dir.mkdir(parents=True, exist_ok=True)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *_args: Any) -> None:
            return

        def reply(self, status: int, value: dict[str, Any]) -> None:
            data = json.dumps(value, ensure_ascii=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/v1/models":
                self.reply(200, {"data": [{"id": args.variant}]})
            else:
                self.reply(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/v1/infer":
                self.reply(404, {"error": "not found"})
                return
            started = time.monotonic()
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if size > 1024 * 1024:
                    raise ValueError("image-generation request metadata is too large")
                body = json.loads(self.rfile.read(size))
                prompt = str(body.get("prompt", body.get("text", ""))).strip()
                if not prompt:
                    raise ValueError("prompt is required")
                width = int(body.get("width", 512))
                height = int(body.get("height", 512))
                steps = int(body.get("steps", body.get("num_inference_steps", 20)))
                seed = int(body.get("seed", secrets.randbelow(2**31)))
                guidance = float(body.get("guidance", 1.5))
                if not 256 <= width <= 1024 or not 256 <= height <= 1024:
                    raise ValueError("width and height must be between 256 and 1024")
                if width % 16 or height % 16:
                    raise ValueError("width and height must be multiples of 16")
                if width * height > 1024 * 1024:
                    raise ValueError("image dimensions exceed the 1-megapixel service limit")
                if not 1 <= steps <= 50:
                    raise ValueError("steps must be between 1 and 50")
                if not 1.0 <= guidance <= 10.0:
                    raise ValueError("guidance must be between 1.0 and 10.0")

                paths = body.get("image_paths", [])
                generated = _generate(
                    model, Flux2KleinEdit is not None, paths,
                    seed=seed,
                    prompt=prompt,
                    num_inference_steps=steps,
                    width=width,
                    height=height,
                    guidance=guidance,
                )
                destination = output_dir / f"flux2-klein-{seed}-{time.time_ns()}.png"
                generated.save(destination)
                elapsed = time.monotonic() - started
                self.reply(200, {"output": {
                    "type": "image",
                    "path": str(destination),
                    "mime_type": "image/png",
                    "width": width,
                    "height": height,
                    "seed": seed,
                    "reference_count": len(paths),
                    "steps": steps,
                    "generation_seconds": elapsed,
                }})
            except Exception as exc:
                self.reply(400, {"error": f"{type(exc).__name__}: {exc}"})

    HTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

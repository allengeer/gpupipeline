"""MLX image-to-image adapter for local upscaling and frame interpolation."""

from __future__ import annotations

import argparse
import uuid
import json
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model-dir", required=True)
    parser.add_argument("--task", choices=("image-upscale", "frame-interpolation"), required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()

    if args.task == "image-upscale":
        from realesrgan_mlx.pipeline_mlx import make_upsampler
        variant = "RealESRGAN_x4plus_anime_6B" if "anime" in args.model_dir.lower() else "RealESRGAN_x4plus"
        model = make_upsampler(variant, tile=256, weights_dir=args.model_dir)
    else:
        from rife_mlx.utils.weights import build_model
        model = build_model("4.25", weights_dir=args.model_dir)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *_args: Any) -> None:
            return

        def reply(self, status: int, value: dict[str, Any]) -> None:
            data = json.dumps(value, ensure_ascii=False, default=str).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/v1/models":
                self.reply(200, {"data": [{"id": Path(args.model_dir).name}]})
            else:
                self.reply(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/v1/infer":
                self.reply(404, {"error": "not found"})
                return
            try:
                import numpy as np
                from PIL import Image
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                first = body.get("image") or body.get("frame1")
                first_path = first.get("path") if isinstance(first, dict) else first
                if not first_path:
                    raise ValueError("image input requires image or frame1 path")
                image = np.asarray(Image.open(Path(first_path).expanduser()).convert("RGB"))
                if args.task == "image-upscale":
                    output = model.enhance(image, outscale=4)[0]
                else:
                    second = body.get("frame2")
                    second_path = second.get("path") if isinstance(second, dict) else second
                    if not second_path:
                        raise ValueError("frame interpolation requires frame1 and frame2 paths")
                    image2 = np.asarray(Image.open(Path(second_path).expanduser()).convert("RGB"))
                    from rife_mlx.pipeline_mlx import interpolate_pair
                    output = interpolate_pair(model, image, image2, float(body.get("timestep", 0.5)))
                details = {"type": args.task, "shape": list(output.shape),
                           "dtype": str(output.dtype), "minimum": float(np.min(output)),
                           "maximum": float(np.max(output))}
                if args.task == "image-upscale":
                    folder = Path.home() / "Library/Application Support/GPU Pipeline/generated-images"
                    folder.mkdir(parents=True, exist_ok=True)
                    destination = folder / f"upscale-{uuid.uuid4().hex}.png"
                    rendered = Image.fromarray(output)
                    rendered.save(destination)
                    details.update(path=str(destination), mime_type="image/png",
                                   width=rendered.width, height=rendered.height)
                self.reply(200, {"output": details})
            except Exception as exc:
                self.reply(400, {"error": f"{type(exc).__name__}: {exc}"})

    HTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

"""Small Core ML image-inference adapter for local .mlpackage models."""

from __future__ import annotations

import argparse
import atexit
import base64
import json
import tempfile
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()

    if Path(args.model).name == "sharp.mlpackage":
        from gpu_pipeline.sharp_server import serve
        serve(args.model, args.host, args.port)
        return

    import coremltools as ct
    import numpy as np
    from PIL import Image

    model = ct.models.MLModel(args.model, compute_units=ct.ComputeUnit.ALL)
    image_input = next((item for item in model.get_spec().description.input
                        if item.type.WhichOneof("Type") == "imageType"), None)
    if image_input is None:
        raise ValueError("Core ML model has no image input feature")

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
                self.reply(200, {"data": [{"id": Path(args.model).name}]})
            else:
                self.reply(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/v1/infer":
                self.reply(404, {"error": "not found"})
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                value = body.get("image")
                if isinstance(value, str):
                    image = Image.open(Path(value).expanduser())
                elif isinstance(value, dict) and value.get("path"):
                    image = Image.open(Path(value["path"]).expanduser())
                elif isinstance(value, dict) and value.get("data"):
                    raw = str(value["data"])
                    encoded = raw.split(",", 1)[-1] if raw.startswith("data:") else raw
                    image = Image.open(__import__("io").BytesIO(base64.b64decode(encoded)))
                else:
                    raise ValueError("depth model requires an image path or base64 data")
                image = image.convert("RGB").resize((image_input.type.imageType.width,
                                                      image_input.type.imageType.height))
                outputs = model.predict({image_input.name: image})
                name, output = next(iter(outputs.items()))
                array = np.asarray(output)
                stats = {"type": "depth-map", "output_name": name,
                         "shape": list(array.shape), "minimum": float(np.nanmin(array)),
                         "maximum": float(np.nanmax(array)), "mean": float(np.nanmean(array))}
                self.reply(200, {"output": stats})
            except Exception as exc:
                self.reply(400, {"error": f"{type(exc).__name__}: {exc}"})

    HTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

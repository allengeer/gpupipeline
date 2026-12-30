"""Loopback adapter around mlx-vlm's local image and video model APIs."""

from __future__ import annotations

import argparse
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

    from mlx_vlm import generate, load

    model, processor = load(args.model)
    is_sam3 = "sam3" in Path(args.model).name.lower()
    if is_sam3:
        from mlx_vlm.models.sam3.generate import Sam3Predictor
        predictor = Sam3Predictor(model, processor)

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
                prompt = str(body.get("text", body.get("prompt", "Describe the input.")))
                image_values = body.get("images", [])
                if body.get("image") is not None:
                    image_values = [body["image"], *image_values]
                images = []
                for value in image_values:
                    item = value if isinstance(value, dict) else {"path": value}
                    if item.get("path"):
                        images.append(str(Path(item["path"]).expanduser()))
                    elif item.get("data"):
                        raw = str(item["data"])
                        encoded = raw.split(",", 1)[-1] if raw.startswith("data:") else raw
                        image_path = Path(tempfile.gettempdir()) / f"gpu-pipeline-image-{uuid.uuid4().hex}.png"
                        image_path.write_bytes(base64.b64decode(encoded))
                        images.append(str(image_path))
                    else:
                        raise ValueError("image requires a local path")
                if body.get("video_frames"):
                    for frame_index, frame in enumerate(body["video_frames"]):
                        item = frame if isinstance(frame, dict) else {"path": frame}
                        if item.get("path"):
                            images.append(str(Path(item["path"]).expanduser()))
                        elif item.get("data"):
                            raw = str(item["data"])
                            encoded = raw.split(",", 1)[-1] if raw.startswith("data:") else raw
                            frame_path = Path(tempfile.gettempdir()) / f"gpu-pipeline-frame-{frame_index}-{uuid.uuid4().hex}.png"
                            frame_path.write_bytes(base64.b64decode(encoded))
                            images.append(str(frame_path))
                        else:
                            raise ValueError("video frame requires a local path or base64 data")
                if not images:
                    raise ValueError("vision inference requires image or video_frames input")
                options = body.get("options") or {}
                if is_sam3:
                    from PIL import Image
                    result = predictor.predict(Image.open(images[0]).convert("RGB"), text_prompt=prompt)
                    output = {"type": "segmentation", "count": len(result.scores),
                              "boxes_xyxy": result.boxes.tolist(), "scores": result.scores.tolist(),
                              "mask_shapes": list(result.masks.shape)}
                else:
                    response = generate(model, processor, prompt, images,
                                        max_tokens=int(options.get("max_tokens", 64)),
                                        temperature=float(options.get("temperature", 0)), verbose=False)
                    output = getattr(response, "text", response)
                self.reply(200, {"output": output})
            except Exception as exc:
                self.reply(400, {"error": f"{type(exc).__name__}: {exc}"})

    HTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

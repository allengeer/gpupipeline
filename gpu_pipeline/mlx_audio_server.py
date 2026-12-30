"""Loopback adapter for MLX-Audio text-to-speech and music generation."""

from __future__ import annotations

import argparse
import json
import tempfile
import uuid
import wave
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--task", choices=("tts", "music-generation"), required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()

    if args.task == "tts":
        from mlx_audio.tts.utils import load_model
        model = load_model(Path(args.model))
    else:
        from mlx_audio.music import load
        model = load(args.model)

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
                text = str(body.get("text", body.get("prompt", ""))).strip()
                if not text:
                    raise ValueError("text input is required")
                if args.task == "tts":
                    from mlx_audio.tts.generate import generate_audio
                    out = Path(tempfile.gettempdir()) / "gpu-pipeline-audio-output"
                    out.mkdir(parents=True, exist_ok=True)
                    prefix = f"tts-{uuid.uuid4().hex}"
                    success = generate_audio(text, model=model, output_path=str(out), file_prefix=prefix,
                                             max_tokens=int(body.get("max_tokens", 256)),
                                             voice=body.get("voice"), instruct=body.get("instruct"),
                                             verbose=False, play=False, save=True)
                    candidates = sorted(out.glob(prefix + "*"))
                    if not success or not candidates:
                        raise RuntimeError("TTS model returned no audio file")
                    audio_file = candidates[-1]
                    details: dict[str, Any] = {"type": "audio", "path": str(audio_file),
                                               "bytes": audio_file.stat().st_size}
                    if audio_file.suffix == ".wav":
                        with wave.open(str(audio_file), "rb") as wav:
                            details.update(sample_rate=wav.getframerate(), channels=wav.getnchannels(),
                                           duration_seconds=wav.getnframes() / wav.getframerate())
                else:
                    generated = model.generate(text=text, duration=float(body.get("duration_seconds", 2)),
                                               steps=int(body.get("steps", 4)), seed=int(body.get("seed", 1)))
                    item = next(iter(generated)) if not hasattr(generated, "audio") else generated
                    audio = item.audio
                    import mlx.core as mx
                    mx.eval(audio)
                    shape = list(audio.shape)
                    sample_rate = int(getattr(item, "sample_rate", 48000))
                    details = {"type": "audio", "shape": shape, "sample_rate": sample_rate,
                               "duration_seconds": shape[0] / sample_rate if shape else None}
                self.reply(200, {"output": details})
            except Exception as exc:
                self.reply(400, {"error": f"{type(exc).__name__}: {exc}"})

    HTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

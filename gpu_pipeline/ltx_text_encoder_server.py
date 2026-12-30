"""Small loopback service for the LTX-2-MLX Gemma-4 text encoder.

This runs in a dedicated MLX Python environment because the regular GPU
pipeline service does not depend on the LTX model stack.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from http.server import BaseHTTPRequestHandler, HTTPServer
from typing import Any


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", required=True, type=int)
    args = parser.parse_args()

    import mlx.core as mx
    from ltx_core_mlx.text_encoders.gemma.encoders.gemma4_encoder import Gemma4TextEncoder
    from ltx_core_mlx.text_encoders.gemma.gemma4 import Gemma4TextModel
    from ltx_core_mlx.text_encoders.gemma.gemma4_config import Gemma4TextConfig
    from ltx_core_mlx.utils.weights import apply_quantization
    from transformers import AutoTokenizer

    model_dir = Path(args.model)
    if (model_dir / "text_encoder_config.json").is_file():
        encoder = Gemma4TextEncoder()
        encoder.load(model_dir)
    else:
        # Hugging Face MLX exports use config.json and model-*.safetensors.
        # The LTX-2.5 tower implementation expects the same tensor names after
        # removing the HF `model.` root and applies quantization from metadata.
        with (model_dir / "config.json").open() as config_file:
            config_data = json.load(config_file)
        tower = Gemma4TextModel(Gemma4TextConfig.from_text_encoder_config(config_data))
        weight_files = sorted(model_dir.glob("model-*.safetensors"))
        if not weight_files:
            raise FileNotFoundError(f"No model-*.safetensors files in {model_dir}")
        raw_weights: dict[str, Any] = {}
        for weight_file in weight_files:
            raw_weights.update(mx.load(str(weight_file)))
        weights = {key.removeprefix("model."): value for key, value in raw_weights.items()
                   if key.startswith("model.")}
        if not weights:
            raise ValueError("No model.* weights found in MLX Gemma checkpoint")
        quant = config_data.get("quantization", {})
        if "embed_tokens.scales" in weights:
            tower.embed_tokens = tower.embed_tokens.to_quantized(
                group_size=int(quant.get("group_size", 64)),
                bits=int(quant.get("bits", 4)), mode="affine")
        apply_quantization(tower, weights, group_size=int(quant.get("group_size", 64)),
                           bits=quant.get("bits"))
        tower.load_weights(list(weights.items()))
        encoder = Gemma4TextEncoder(tower=tower, tokenizer=AutoTokenizer.from_pretrained(str(model_dir)))
    if encoder.tower is None or encoder.tokenizer is None:
        raise RuntimeError("LTX Gemma4 encoder failed to load")

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, _format: str, *_args: Any) -> None:
            return

        def send_json(self, status: int, value: dict[str, Any]) -> None:
            data = json.dumps(value).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self) -> None:
            if self.path == "/v1/models":
                self.send_json(200, {"data": [{"id": "ltx-gemma4-text-encoder"}]})
            else:
                self.send_json(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/v1/encode":
                self.send_json(404, {"error": "not found"})
                return
            try:
                size = int(self.headers.get("Content-Length", "0"))
                payload = json.loads(self.rfile.read(size))
                text = payload.get("input")
                max_length = int(payload.get("max_length", 1024))
                if not isinstance(text, str) or not text.strip():
                    raise ValueError("input must be non-empty text")
                if not 1 <= max_length <= 1024:
                    raise ValueError("max_length must be between 1 and 1024")
                states, attention_mask = encoder.encode_all_layers(text, max_length=max_length)
                mx.eval(*states, attention_mask)
                valid_tokens = int(mx.sum(attention_mask).item())
                self.send_json(200, {"summary": {
                    "sequence_length": int(states[-1].shape[1]),
                    "hidden_size": int(states[-1].shape[-1]),
                    "layer_count": len(states),
                    "encoded_tokens": valid_tokens,
                }, "usage": {"input_tokens": valid_tokens, "total_tokens": valid_tokens}})
            except Exception as exc:
                self.send_json(400, {"error": str(exc)})

    # The pipeline has one inference worker. A single-threaded server also
    # keeps MLX evaluation on the thread that loaded the model and initialized
    # its GPU stream.
    HTTPServer((args.host, args.port), Handler).serve_forever()


if __name__ == "__main__":
    main()

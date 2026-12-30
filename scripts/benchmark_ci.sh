#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p build/reports
model=https://huggingface.co/ggml-org/models-moved/resolve/499bc8821c6b12b4e53c5bffcb21ec206f212d81/tinyllamas/stories15M-q4_0.gguf
check_model() {
  echo '66967fbece6dbe97886593fdbb73589584927e29119ec31f08090732d1861739  build/ci.gguf' | shasum -a 256 -c -
}
if ! check_model 2>/dev/null; then
  curl -fsSL --retry 3 "$model" -o build/ci.gguf
  check_model
fi
export TMPDIR=/tmp
python3 benchmarks/benchmark_suite.py --config benchmarks/configs/ci.json --models all \
  --prompt-chars 128 512 --max-tokens 8 32 --concurrency 1 2 4 \
  --output-dir build/reports/inference > build/reports/inference.json
python3 - <<'PY'
import json
with open("build/reports/inference.json") as stream:
    suite = json.load(stream)
if not suite["iterations"] or any(m["status"] != "completed" for m in suite["model_results"]):
    raise SystemExit("Inference benchmark skipped or failed")
PY
python3 benchmarks/benchmark_residency_sets.py \
  --config benchmarks/configs/scheduler-six-models.example.json \
  --pair-models qwen3-reranker-0.6b qwen3-embedding-0.6b --solo-model qwen3-8b \
  --memory-budget-bytes 11811160064 --time-scale .01 \
  --output-dir build/reports/residency > build/reports/residency.json

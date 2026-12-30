"""Persistent JSON-line bridge to the local SHARP Swift/Core ML runner."""

from __future__ import annotations

import atexit
import json
import os
import shutil
import subprocess
import tempfile
import uuid
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Any


def serve(model_path: str, host: str, port: int) -> None:
    swiftc = shutil.which("swiftc")
    if not swiftc:
        raise FileNotFoundError("swiftc is required for the SHARP Core ML adapter")
    source_path = Path(model_path).parent / "sharp.swift"
    source = source_path.read_text()
    marker = "// MARK:  - Main Entry Point"
    if marker not in source:
        raise RuntimeError(f"SHARP Swift runner format changed: {source_path}")
    source = source.split(marker, 1)[0] + r'''
func jsonLine(_ value: [String: Any]) {
    if let data = try? JSONSerialization.data(withJSONObject: value),
       let text = String(data: data, encoding: .utf8) { print(text); fflush(stdout) }
}

func serverMain() {
    guard CommandLine.arguments.count >= 2 else { fatalError("model path argument is required") }
    do {
        let modelURL = URL(fileURLWithPath: CommandLine.arguments[1])
        let runner = try SHARPModelRunner(modelPath: modelURL)
        jsonLine(["ready": true])
        while let line = readLine() {
            do {
                guard let data = line.data(using: .utf8),
                      let input = try JSONSerialization.jsonObject(with: data) as? [String: Any],
                      let imagePath = input["image"] as? String else {
                    throw NSError(domain: "SHARP", code: 1, userInfo: [NSLocalizedDescriptionKey: "image path required"])
                }
                let imageURL = URL(fileURLWithPath: imagePath)
                let outputURL = URL(fileURLWithPath: input["output"] as? String ?? NSTemporaryDirectory() + "sharp-\(UUID().uuidString).ply")
                let image = try runner.preprocessImage(at: imageURL)
                let start = CFAbsoluteTimeGetCurrent()
                let gaussians = try runner.predict(image: image, focalLengthPx: Float(input["focal_length"] as? Double ?? 1536))
                let inferenceSeconds = CFAbsoluteTimeGetCurrent() - start
                try runner.savePLY(gaussians: gaussians, focalLengthPx: 1536,
                                   imageShape: (height: 1536, width: 1536), to: outputURL,
                                   decimation: Float(input["decimation"] as? Double ?? 0.5))
                let size = (try? FileManager.default.attributesOfItem(atPath: outputURL.path)[.size] as? NSNumber)?.intValue ?? 0
                jsonLine(["output": ["type": "3d-gaussian-splat", "path": outputURL.path,
                                      "gaussian_count": gaussians.count, "bytes": size,
                                      "inference_seconds": inferenceSeconds]])
            } catch {
                jsonLine(["error": error.localizedDescription])
            }
        }
    } catch {
        jsonLine(["error": error.localizedDescription])
        exit(1)
    }
}

serverMain()
'''

    work = tempfile.TemporaryDirectory(prefix="gpu-pipeline-sharp-")
    atexit.register(work.cleanup)
    root = Path(work.name)
    swift_source = root / "sharp_server.swift"
    binary = root / "sharp_server"
    swift_source.write_text(source)
    compiled = subprocess.run([swiftc, "-O", "-o", str(binary), str(swift_source),
                               "-framework", "CoreML", "-framework", "CoreImage", "-framework", "AppKit"],
                              capture_output=True, text=True, timeout=300)
    if compiled.returncode:
        raise RuntimeError(f"SHARP Swift compilation failed: {compiled.stderr[-4000:]}")
    process = subprocess.Popen([str(binary), model_path], stdin=subprocess.PIPE,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, bufsize=1)
    atexit.register(lambda: process.terminate() if process.poll() is None else None)
    ready = False
    if process.stdout is None:
        raise RuntimeError("SHARP runner did not provide stdout")
    while True:
        line = process.stdout.readline()
        if not line:
            raise RuntimeError(f"SHARP runner exited before loading the model ({process.poll()})")
        try:
            message = json.loads(line)
        except json.JSONDecodeError:
            continue
        if message.get("error"):
            raise RuntimeError(f"SHARP model load failed: {message['error']}")
        if message.get("ready"):
            ready = True
            break
    if not ready:
        raise RuntimeError("SHARP model did not become ready")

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
                self.reply(200, {"data": [{"id": "SHARP-CoreML"}]})
            else:
                self.reply(404, {"error": "not found"})

        def do_POST(self) -> None:
            if self.path != "/v1/infer":
                self.reply(404, {"error": "not found"})
                return
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                value = body.get("image")
                image_path = value.get("path") if isinstance(value, dict) else value
                if not isinstance(image_path, str) or not Path(image_path).expanduser().is_file():
                    raise ValueError("SHARP requires an existing local image path")
                output_path = str(Path(tempfile.gettempdir()) / f"gpu-pipeline-sharp-{uuid.uuid4().hex}.ply")
                request = {"image": str(Path(image_path).expanduser()), "output": output_path,
                           "decimation": float(body.get("decimation", 0.5))}
                if process.stdin is None or process.stdout is None or process.poll() is not None:
                    raise RuntimeError("SHARP model process is not running")
                process.stdin.write(json.dumps(request) + "\n")
                process.stdin.flush()
                while True:
                    line = process.stdout.readline()
                    if not line:
                        raise RuntimeError("SHARP model process closed its output")
                    try:
                        response = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    break
                if response.get("error"):
                    raise RuntimeError(response["error"])
                self.reply(200, response)
            except Exception as exc:
                self.reply(400, {"error": f"{type(exc).__name__}: {exc}"})

    HTTPServer((host, port), Handler).serve_forever()

"""Persistence and static HTML rendering for benchmark runs."""

from __future__ import annotations

import html
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

HISTORY_SCHEMA_VERSION = 1


def load_history(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    value = json.loads(path.read_text(encoding="utf-8"))
    if value.get("schema_version") != HISTORY_SCHEMA_VERSION:
        raise ValueError(f"Unsupported benchmark history schema in {path}")
    runs = value.get("runs")
    if not isinstance(runs, list):
        raise ValueError(f"Invalid benchmark history file {path}")
    return runs


def append_run(path: Path, result: dict[str, Any]) -> dict[str, Any]:
    path.parent.mkdir(parents=True, exist_ok=True)
    runs = load_history(path)
    run = {
        **result,
        "run_version": f"{len(runs) + 1:06d}",
        "recorded_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    runs.append(run)
    document = {"schema_version": HISTORY_SCHEMA_VERSION, "runs": runs}
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(document, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    temporary.replace(path)
    return run


def render_html(runs: list[dict[str, Any]], destination: Path) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    rows = []
    for run in reversed(runs):
        if run.get("mode") in ("real-runtime", "real-runtime-suite", "scheduler-locality"):
            wall = run["steady_state_wall_latency"]
            queued = run["queue_latency"]
            execution = run["execution_latency"]
            if run.get("mode") == "real-runtime-suite":
                cold_values = [item["cold_first_request"]["wall_ms"] for item in run.get("model_results", [])
                               if item.get("status") == "completed"]
                cold_ms = min(cold_values) if cold_values else "—"
                mode_model = f"suite / {len(cold_values)} model(s)"
                tokens_s = run.get("output_tokens_per_second")
                input_tokens_s = run.get("input_tokens_per_second")
            elif run.get("mode") == "scheduler-locality":
                cold_ms = "—"
                mode_model = f"scheduler locality / {len(run.get('models', []))} models"
                tokens_s = run.get("output_tokens_per_second")
                input_tokens_s = run.get("input_tokens_per_second")
            else:
                cold_ms = run["cold_first_request"]["wall_ms"]
                mode_model = f"{run['mode']} / {run.get('model', '')}"
                tokens_s = run.get("output_token_rate")
                input_tokens_s = run.get("input_token_rate")
            req_s = run.get("completed_requests_per_second", 0)
            chars_s = run.get("output_characters_per_second", 0)
        elif run.get("mode") == "all-local-models":
            wall = run["steady_state_wall_latency"]
            load = run["model_load_latency"]
            execution = run["inference_latency"]
            queued = {"mean_ms": 0, "p95_ms": 0}
            cold_ms = f"{load['mean_ms']:.1f}" if isinstance(load.get("mean_ms"), (float, int)) else "—"
            mode_model = (f"all local models / {run.get('completed_count', 0)} completed, "
                          f"{run.get('failed_count', 0)} failed, {run.get('unsupported_count', 0)} unsupported")
            req_s = 1000 / wall["mean_ms"] if wall.get("mean_ms") else 0
            chars_s = tokens_s = input_tokens_s = "—"
        elif run.get("mode") == "simulated-residency-set":
            trial_values = [trial for scenario in run.get("scenarios", []) for trial in scenario.get("trials", [])]
            wall = {"mean_ms": (sum(t["wall_seconds"] for t in trial_values) / len(trial_values) * 1000) if trial_values else 0,
                    "p95_ms": 0}
            queued = {"mean_ms": 0, "p95_ms": 0}
            execution = {"mean_ms": 0}
            cold_ms = "—"
            req_s = 0
            chars_s = tokens_s = input_tokens_s = "—"
            pair_names = ", ".join(item["name"] for item in run.get("pair_models", []))
            mode_model = f"simulated residency / {pair_names} + {run.get('solo_model', {}).get('name', '')}"
        else:
            wall = run["unix_socket_client_round_trip"]
            queued = {"mean_ms": 0, "p95_ms": 0}
            execution = run["pipeline_submit"]
            cold_ms = "—"
            req_s = 1000 / wall["mean_ms"] if wall["mean_ms"] else 0
            chars_s = "—"
            tokens_s = "—"
            input_tokens_s = "—"
            mode_model = f"{run.get('mode', 'synthetic')} / synthetic"
        format_ms = lambda value: f"{value:.3f}" if isinstance(value, (float, int)) else "—"
        rows.append("<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in (
            f"v{run['run_version']}", run.get("recorded_at", ""), mode_model,
            f"{cold_ms:.1f}" if isinstance(cold_ms, (float, int)) else cold_ms,
            format_ms(wall.get("mean_ms")), format_ms(wall.get("p95_ms")),
            format_ms(queued.get("p95_ms")), format_ms(execution.get("mean_ms")),
            f"{req_s:.2f}" if isinstance(req_s, (float, int)) else req_s,
        )) + "</tr>")
        if run.get("mode") == "real-runtime-suite":
            detail_rows = []
            for model_result in run.get("model_results", []):
                if model_result.get("status") != "completed":
                    detail_rows.append("<tr><td colspan=\"10\">" + html.escape(
                        f"{model_result.get('model', '?')} {model_result.get('status')}: {model_result.get('error', '')}"
                    ) + "</td></tr>")
                    continue
                for case in model_result.get("scenarios", []):
                    token_rate = case.get("output_token_rate")
                    detail_rows.append("<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in (
                        model_result["model"], case["prompt_characters"], case["max_tokens"], case["concurrency"],
                        case["requests"], f"{case['wall_latency']['mean_ms']:.2f}", f"{case['wall_latency']['p95_ms']:.2f}",
                        f"{case['queue_latency']['p95_ms']:.2f}", f"{case['inference_latency']['mean_ms']:.2f}",
                        f"{token_rate:.1f}" if isinstance(token_rate, (float, int)) else "—",
                    )) + "</tr>")
            if detail_rows:
                headers = ("Model", "Prompt chars", "Output budget", "Concurrency", "Requests", "Wall mean ms",
                           "Wall p95 ms", "Queue p95 ms", "Inference mean ms", "Output tokens/sec")
                detail_header = "<tr>" + "".join(f"<th>{html.escape(name)}</th>" for name in headers) + "</tr>"
                rows.append(f'<tr><td colspan="9"><details><summary>View {len(detail_rows)} workload result row(s)</summary>'
                            f'<div class="table-wrap"><table><thead>{detail_header}</thead><tbody>{"".join(detail_rows)}</tbody></table></div></details></td></tr>')
        elif run.get("mode") == "scheduler-locality":
            detail_rows = []
            for trial in run.get("policy_results", []):
                detail_rows.append("<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in (
                    trial["repetition"], trial["policy"], " → ".join(trial["submitted_order"]),
                    " → ".join(trial["dispatch_order"]), trial["resident_model"],
                    trial["resident_request_dispatch_position"], trial["switch_load_count"],
                    f"{trial['switch_load_seconds']:.2f}", f"{trial['queue_latency']['mean_ms']:.1f}",
                    f"{trial['queue_latency']['p95_ms']:.1f}",
                    f"{trial['input_token_rate']:.1f}" if trial.get("input_token_rate") is not None else "—",
                    f"{trial['output_token_rate']:.1f}" if trial.get("output_token_rate") is not None else "—",
                )) + "</tr>")
            if detail_rows:
                headers = ("Pair", "Policy", "Submitted order", "Dispatch order", "Resident model",
                           "Resident position", "Model loads", "Load seconds", "Queue mean ms",
                           "Queue p95 ms", "Input tokens/sec", "Output tokens/sec")
                detail_header = "<tr>" + "".join(f"<th>{html.escape(name)}</th>" for name in headers) + "</tr>"
                rows.append(f'<tr><td colspan="9"><details><summary>View {len(detail_rows)} scheduler trial(s)</summary>'
                            f'<div class="table-wrap"><table><thead>{detail_header}</thead><tbody>{"".join(detail_rows)}</tbody></table></div></details></td></tr>')
        elif run.get("mode") == "simulated-residency-set":
            detail_rows = []
            for scenario in run.get("scenarios", []):
                for trial in scenario.get("trials", []):
                    values = (scenario["scenario"], trial["repetition"], trial["slots"],
                              trial.get("policy", "—"),
                              " → ".join(trial["requested_order"]), " → ".join(trial["dispatch_order"]),
                              trial["model_load_count"], f"{trial['estimated_unscaled_wall_seconds']:.3f}",
                              f"{trial['queue_latency']['mean_seconds']:.3f}",
                              f"{trial['request_total_latency']['p95_seconds']:.3f}")
                    detail_rows.append("<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in values) + "</tr>")
            if detail_rows:
                headers = ("Scenario", "Trial", "Resident slots", "Policy", "Submitted order", "Dispatch order",
                           "Model loads", "Estimated wall seconds", "Mean queue seconds", "Request p95 seconds")
                detail_header = "<tr>" + "".join(f"<th>{html.escape(name)}</th>" for name in headers) + "</tr>"
                rows.append(f'<tr><td colspan="9"><details><summary>View {len(detail_rows)} simulated residency result row(s)</summary>'
                            f'<p>This is scaled synthetic timing, not measured Metal throughput.</p>'
                            f'<div class="table-wrap"><table><thead>{detail_header}</thead><tbody>{"".join(detail_rows)}</tbody></table></div></details></td></tr>')
        elif run.get("mode") == "all-local-models":
            detail_rows = []
            for item in run.get("model_results", []):
                detail_rows.append("<tr>" + "".join(f"<td>{html.escape(str(value))}</td>" for value in (
                    item.get("name", ""), item.get("status", ""), ", ".join(item.get("modalities", [])),
                    item.get("task", "—"), item.get("runtime", "—"), item.get("context_type", "—"),
                    f"{item['model_load_ms']:.1f}" if item.get("model_load_ms") is not None else "—",
                    f"{item['inference_ms']:.1f}" if item.get("inference_ms") is not None else "—",
                    f"{item['wall_ms']:.1f}" if item.get("wall_ms") is not None else "—",
                    item.get("input_tokens", "—"), item.get("output_tokens", "—"),
                    item.get("output_preview", item.get("reason", item.get("error", "")))[:500],
                )) + "</tr>")
            if detail_rows:
                headers = ("Model", "Status", "Modalities", "Task", "Runtime", "Input used", "Load ms",
                           "Inference ms", "Wall ms", "Input tokens", "Output tokens", "Output or reason")
                detail_header = "<tr>" + "".join(f"<th>{html.escape(name)}</th>" for name in headers) + "</tr>"
                rows.append(f'<tr><td colspan="9"><details><summary>View {len(detail_rows)} discovered model bundle(s)</summary>'
                            f'<div class="table-wrap"><table><thead>{detail_header}</thead><tbody>{"".join(detail_rows)}</tbody></table></div></details></td></tr>')
    body = "\n".join(rows) or '<tr><td colspan="9">No benchmark runs recorded yet.</td></tr>'
    latest_all_models = next((run for run in reversed(runs) if run.get("mode") == "all-local-models"), None)
    timing_visual = ""
    if latest_all_models:
        completed = [item for item in latest_all_models.get("model_results", [])
                     if item.get("status") == "completed" and isinstance(item.get("wall_ms"), (int, float))]
        max_wall = max((float(item["wall_ms"]) for item in completed), default=1.0) or 1.0
        chart_rows = []
        for item in completed:
            load_ms = max(0.0, float(item.get("model_load_ms") or 0))
            inference_ms = max(0.0, float(item.get("inference_ms") or 0))
            wall_ms = max(0.0, float(item["wall_ms"]))
            overhead_ms = max(0.0, wall_ms - load_ms - inference_ms)
            load_pct = min(100.0, load_ms / max_wall * 100)
            infer_pct = min(max(0.0, 100.0 - load_pct), inference_ms / max_wall * 100)
            overhead_pct = min(max(0.0, 100.0 - load_pct - infer_pct), overhead_ms / max_wall * 100)
            name = html.escape(str(item.get("name", "unnamed")))
            chart_rows.append(
                f'<div class="latency-row" title="{name}: load {load_ms:.1f} ms, inference '
                f'{inference_ms:.1f} ms, wall {wall_ms:.1f} ms">'
                f'<div class="latency-name">{name}</div><div class="latency-track" role="img" '
                f'aria-label="{name}: load {load_ms:.1f} milliseconds, inference {inference_ms:.1f} milliseconds, '
                f'wall {wall_ms:.1f} milliseconds">'
                f'<span class="bar load" style="width:{load_pct:.4f}%"></span>'
                f'<span class="bar infer" style="width:{infer_pct:.4f}%"></span>'
                f'<span class="bar overhead" style="width:{overhead_pct:.4f}%"></span></div>'
                f'<div class="latency-values">{wall_ms:.0f} ms</div></div>')
        chart = "".join(chart_rows) or '<p>No completed model timings in this run.</p>'
        timing_visual = f'''<section class="explain panel">
<h2>Timing breakdown and request flow</h2>
<p>This view uses the latest all-local-model run, <strong>v{html.escape(str(latest_all_models.get("run_version", "—")))}</strong>. Each completed model gets one request in a fresh benchmark service, so its request includes a cold model load. Bars share one scale, with the longest wall time spanning the full track.</p>
<div class="legend"><span><i class="swatch load"></i>Model load</span><span><i class="swatch infer"></i>Inference</span><span><i class="swatch overhead"></i>Other round-trip time</span></div>
<div class="latency-chart">{chart}</div>
<div class="request-flow" aria-label="Benchmark request and response timing diagram">
  <div class="flow-node"><strong>Client request</strong><small>Typed prompt, image, audio, or frames</small></div>
  <div class="flow-arrow">→</div>
  <div class="flow-node overhead-node"><strong>Service / dispatch</strong><small>Accept, queue, route to adapter</small></div>
  <div class="flow-arrow">→</div>
  <div class="flow-node load-node"><strong>Model load</strong><small><code>model_load_ms</code></small></div>
  <div class="flow-arrow">→</div>
  <div class="flow-node infer-node"><strong>Inference</strong><small><code>inference_ms</code></small></div>
  <div class="flow-arrow">→</div>
  <div class="flow-node overhead-node"><strong>Response</strong><small>Serialize and return output/artifact</small></div>
</div>
<p class="measure-note"><strong>Wall time</strong> is measured around the entire client <code>infer()</code> call, from immediately before submission until the result arrives. It includes service/dispatch overhead, model load, inference, and response handling. <strong>Model load</strong> and <strong>inference</strong> are measured inside the service. The chart's “other round-trip time” is wall time minus those two reported components, clamped at zero. It is an estimate of combined overhead, not a separately instrumented queue or network metric.</p>
</section>'''
    page = f'''<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GPU Pipeline Benchmark History</title><style>
:root{{color-scheme:light dark;font:15px/1.5 system-ui,sans-serif}}*{{box-sizing:border-box}}html{{overflow-x:hidden}}body{{width:calc(100% - 2rem);max-width:960px;margin:2rem auto;padding:0;background:#111827;color:#e5e7eb;overflow-x:hidden}}
h1{{margin-bottom:.25rem}}p{{color:#aab4c4}}.table-wrap{{width:100%;max-width:100%;overflow-x:auto;margin-top:1rem;overscroll-behavior-x:contain}}table{{width:100%;border-collapse:collapse;white-space:nowrap;background:#1f2937}}
th,td{{padding:.55rem .65rem;text-align:left;border-bottom:1px solid #374151}}th{{position:sticky;top:0;background:#273449;color:#cbd5e1}}.history-table{{display:block;background:transparent;white-space:normal}}.history-table thead{{display:none}}.history-table tbody{{display:grid;grid-template-columns:minmax(0,1fr);gap:.75rem}}.history-table tbody tr{{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:.55rem;padding:.85rem;background:#1f2937;border:1px solid #374151;border-radius:12px;min-width:0}}.history-table tbody tr:hover{{background:#273449}}.history-table td{{min-width:0;padding:.25rem .35rem;border:0;overflow-wrap:anywhere}}.history-table td::before{{display:block;margin-bottom:.15rem;color:#94a3b8;font-size:.72rem;font-weight:650;letter-spacing:.04em;text-transform:uppercase}}.history-table td:nth-child(1)::before{{content:"Version"}}.history-table td:nth-child(2)::before{{content:"Recorded at (UTC)"}}.history-table td:nth-child(3)::before{{content:"Mode / model"}}.history-table td:nth-child(4)::before{{content:"Cold load"}}.history-table td:nth-child(5)::before{{content:"Wall average"}}.history-table td:nth-child(6)::before{{content:"Wall p95"}}.history-table td:nth-child(7)::before{{content:"Queue p95"}}.history-table td:nth-child(8)::before{{content:"Execution avg"}}.history-table td:nth-child(9)::before{{content:"Requests / sec"}}.history-table td[colspan]{{grid-column:1/-1;padding:.25rem .35rem}}details{{max-width:100%}}details summary{{cursor:pointer;color:#93c5fd}}details .table-wrap{{max-height:65vh;overflow:auto}}details table{{min-width:760px}}
tbody tr:hover{{background:#273449}}code{{color:#93c5fd}}footer{{margin-top:1rem;font-size:.9rem;color:#9ca3af}}
.panel{{margin:2rem 0;padding:1.25rem 1.4rem;background:#1f2937;border:1px solid #374151;border-radius:14px}}.panel h2{{margin:.1rem 0 .3rem;font-size:1.3rem}}.panel p{{max-width:1000px}}.legend{{display:flex;gap:1.2rem;flex-wrap:wrap;color:#cbd5e1;margin:1rem 0}}.legend span{{display:inline-flex;align-items:center;gap:.4rem}}.swatch{{display:inline-block;width:13px;height:13px;border-radius:3px}}.load{{background:#60a5fa}}.infer{{background:#34d399}}.overhead{{background:#a78bfa}}.latency-chart{{display:grid;gap:.45rem;margin:1rem 0 1.5rem}}.latency-row{{display:grid;grid-template-columns:minmax(180px,280px) minmax(160px,1fr) 70px;align-items:center;gap:.65rem}}.latency-name{{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;color:#e5e7eb;font-size:.88rem}}.latency-track{{height:15px;display:flex;background:#111827;border-radius:5px;overflow:hidden}}.bar{{height:100%;display:block}}.latency-values{{text-align:right;color:#cbd5e1;font-variant-numeric:tabular-nums;font-size:.85rem}}.request-flow{{display:flex;align-items:stretch;gap:.5rem;overflow-x:auto;padding:.75rem 0}}.flow-node{{flex:1 0 130px;min-height:68px;padding:.7rem;background:#111827;border:1px solid #475569;border-radius:10px;display:flex;flex-direction:column;justify-content:center;gap:.25rem}}.flow-node small{{color:#aab4c4;line-height:1.3}}.flow-arrow{{align-self:center;color:#94a3b8;font-size:1.3rem}}.load-node{{border-color:#60a5fa}}.infer-node{{border-color:#34d399}}.overhead-node{{border-color:#a78bfa}}.measure-note{{font-size:.92rem}}@media(max-width:650px){{.latency-row{{grid-template-columns:minmax(110px,1fr) minmax(100px,2fr) 58px;gap:.4rem}}.latency-name{{font-size:.77rem}}}}
@media(max-width:600px){{body{{width:calc(100% - 1.25rem);margin:1rem auto}}.history-table tbody tr{{grid-template-columns:repeat(2,minmax(0,1fr));gap:.45rem}}.history-table td:nth-child(3){{grid-column:1/-1}}.panel{{padding:1rem}}.request-flow{{margin-right:-.25rem}}}}
</style></head><body><h1>GPU Pipeline Benchmark History</h1>
<p>Append-only run history. Lower latency is better. Expand suite entries for workload-by-workload results.</p>
{timing_visual}
<div class="table-wrap"><table class="history-table" aria-label="Benchmark run history"><thead><tr><th>Version</th><th>Recorded at (UTC)</th><th>Mode / model</th><th>Cold ms</th><th>Wall avg ms</th><th>Wall p95 ms</th><th>Queue p95 ms</th><th>Exec avg ms</th><th>Req/sec</th></tr></thead>
<tbody>{body}</tbody></table></div><footer>{len(runs)} run(s). Full history is stored alongside this page in <code>history.json</code>.</footer></body></html>'''
    destination.write_text(page, encoding="utf-8")

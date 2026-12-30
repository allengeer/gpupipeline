# Plan
Round 1 against build/plan-round1.md. Used sdlc-reviewer fallback because codex-plan-review was unavailable. Independent verifier confirmed all three findings. Zero rejected or suppressed.

plan.md:5 — Important — Installed app lacks monitor editor access — Embed a signed monitor helper and launch from the desktop menu.
plan.md:14 — Important — Automatic tag publication precedes upgrade and runtime checks — Build and test a signed candidate before publishing the same artifact.
plan.md:20 — Minor — UI proof lacks specific checks — Assert catalog controls, recipe replay and original integrity.

Round 2 compared build/plan-round1.md with build/plan-round2.md. Revised lines only. All three findings resolved. No new findings, zero rejected or suppressed.

## Stage 4 verification · 93eeab5

Included the merged main-branch client contract checks from #24. The default shell initially selected Python 3.9.6, below the project's 3.11 minimum. Reran on Python 3.12.12. Fixed an overly broad sd-cli capability declaration and cancellation fixtures whose interpreter paths contained spaces. Live verification exposed a difference between staged adapter links and resolved paths in CLI evidence. Commit 76cf362 verifies both forms and checks the execution graph's multiplier when present.

- Compiled InferenceControlTests.swift against the client. With GPU_PIPELINE_SWIFT_TEST set, python3 -m unittest discover -s tests -v exited 0. “Ran 87 tests in 10.251s” and “OK”. No skips. Includes routing order, missing and ambiguous targets, scans, adapter settings, cancellation and chain handoff.
- python3 tests/client_regressions.py exited 0. World Builder, LLM Studio and zshart each reported “passed” with isolated fixtures. Swift ReleaseCheckTests printed “Release checks passed”.
- swift build --package-path SwiftClient -c release exited 0. “Build complete! (0.34 sec)”. Local desktop and widget xcodebuild printed “** BUILD SUCCEEDED **”. scripts/benchmark_ci.sh exited 0, 84 measured inferences and three repetitions per residency scenario.
- Isolated live service on this Mac using real configured models. V3 → Qwen3 8B MLX → V3 returned “ls” three times with the resolved path checked after every call. Two-reference 9B blend at 0.4 and 0.7 verified both 224/224 tensor counts. Single-reference 0.4 and 0.9 outputs differed. Reversing stages produced distinct images and both runs verified the prior output path. Bypass and the plain follow-up matched. “Originals unchanged”.
- Development packaging with Metal runtime and scripts/test_macos_package.sh exited 0. Separate temporary-home upgrade from staged 0.4.0 printed “0.4.0 -> 0.5.0 staged upgrade preserved config, helper, widget, engine and service”. Deep ad-hoc signature, engine startup, service and bridge checks passed. Installed menu opened the monitor and Image Editor. The desktop emitted a sandbox extension warning on temporary app launch but opened the expected helper.
- Exercised SwiftUI editor with isolated socket and fixture URLs for file dialogs. Checked category filtering, compatibility warning, trigger preview and confirmation, strength reset, stage movement and two previews. “Recipe round trip identical” and “Reference order reversed”. Native file dialog interaction was not verified end to end.
- No reviewer, skill, hook or review policy changes relative to main. Configuration evals do not apply.
- Release verification remains separate per plan step 6. After human review and passing CI, verify LSO signatures, notarization, stapling and upgrade on the final candidate before publishing. The development package is not that candidate.

## Stage 5 · round 1 · cc7530899dee5678466ceee8d09f7fad752b9092

Standard sdlc-reviewer review of the full origin/main...cc75308 diff under REVIEW.md. Three Bugs findings confirmed by the independent verifier, zero suppressed, zero rejected. No additional Security findings or applicable Compliance requirement.

- Important · gpu_pipeline/loras.py:87–91,136 · Replacing the old path after moving weights prevents rediscovery of the original content. Compare the original digest before retaining a path.
- Important · gpu_pipeline/loras.py:17–22,92–95 · Conflicting metadata silently chooses the first family. Require manual confirmation when matches disagree.
- Minor · SwiftClient/Sources/GPUPipelineMonitor/ImageEditor.swift:142 and gpu_pipeline/loras.py:65–66 · Aliases sharing weights inherit one strength. Expose and use each alias's own preset value.

## Recurring

No repeated finding class identified across the prior release changes.

## Stage 4 rerun · 17f74a7

After correcting the three review findings and the hosted cancellation failure, Python 3.12 with Swift integration reported “Ran 92 tests in 8.206s” and “OK”. The three client fixtures, update checks, Swift release build, desktop and widget builds, CI benchmarks, clean development install and isolated v0.4.0 upgrade exited 0. Live 9B blending with two references verified 224/224 tensors for each of two adapters, at 0.4 and 0.7. No protected review configuration changed. Verification is green for local implementation checks. Release-candidate signing and notarization remain gated on review, merge and CI.

## Stage 5 · round 2 · 17f74a788fc50d4cfa60d56577e289f625520446

Standard sdlc-reviewer, cc75308..17f74a7 only. Bugs and Security found no new issues. Compliance found no additional applicable requirement. A fresh verifier confirmed all three prior resolutions. Zero new findings, zero suppressed, zero rejected. No additional recurring classes.

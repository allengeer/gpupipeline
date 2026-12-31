# LoRA cards review

Round 1 covers the 0.5.2 increment at 1f70670 and discovery at 71354df. The sdlc-reviewer fallback performed the Plan pass because codex-plan-review was unavailable. The file inventory and explicit proof mapping were added after implementation. No additional security or compliance issue was reported. Discovery findings are tracked on the 0.6.0 branch.

0.5.2 local evidence includes 93 passing tests with Swift integration, a Swift release build, real stories15M CI benchmark and residency simulation, package smoke checks and a live 512×512 two-reference Pixel Art render in 40.36 seconds. No public tag or human release approval is implied.

## 0.6.0

In round 1 the reviewer and a fresh verification pass confirmed two findings against 71354df. Explicit empty layers could credit a CLI result to a server alias. Header-only PNGs could pass verification without pixels. Commit a217abd separates those routes and requires an image decode, including for map bundles. Regression tests cover both cases. Round 2 reviewed the fixes and reported no new material findings.

Local checks passed for 99 tests with Swift integration, the Swift release build, update selection, stories15M (84 measured calls), residency simulation and development installer smoke checks. The final Pixel Art request returned a 512×512 PNG from two references in 45.88 seconds. Discovery reported verified for the configured route. The isolated installer upgrade and rollback sequence was 0.5.1 → 0.5.2 → 0.6.0 → 0.5.1. Configuration and fixture catalog remained intact. These checks do not represent all-model inference or public release approval.

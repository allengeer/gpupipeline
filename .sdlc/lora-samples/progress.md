# LoRA previews · release preparation

The local daemon serves cached images. The public 0.8.0 installer predates this change.

| Check | Result |
| --- | --- |
| Local weight inventory | 245 adapters matched by file hash |
| AppKit image check | 237 stills opened successfully |
| Live catalog | 104 of 107 registered adapters with samples across 16 model aliases |
| Live socket verification | Swift and Python returned matching paths. Five model queries measured 15.54 ms median |
| Recovery | Six saved results retrieved after the local upgrade |
| Python and Swift | 119 tests passed with Swift socket checks enabled. Swift release build passed |
| World Studio | 5 tests passed in the external app checkout |
| CI benchmark script | 84 measured Stories15M CPU requests, 9.07 ms median, 40.65 ms p95 |
| Simulated queue | One-slot locality scheduling reduced loads from eight to two for the small pair and eight to four for the mixed queue |

Eight files lacked an eligible publisher still. The timings are local observations. The residency experiment uses simulated load costs. Run the full installed-model benchmark separately when requested.

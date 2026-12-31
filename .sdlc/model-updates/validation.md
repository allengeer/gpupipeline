# 0.9.0 build 12 validation

Tested commit b628b9c in an isolated scheduler with the installed Metal worker. The live socket was idle with no resident model at dispatch checks. Each job used seed 42 and 512 × 512 pixels. Timings are one observed wall time per job including worker startup. They do not estimate steady-state throughput.

| Checkpoint | Input | Seconds |
|---|---|---:|
| DreamShaper XL Lightning SFW | Text | 10.82 |
| DreamShaper XL Lightning | Text | 12.28 |
| Illustrious XL v2 | Text | 17.82 |
| Juggernaut XI | Text | 18.00 |
| Lustify inpainting | First image and center mask | 18.28 |
| DreamShaper XL Lightning SFW | Same text with TileMapStyle v1 at 0.65 | 11.13 |

All six decoded as nonuniform RGB PNGs. The LoRA passed the worker's tensor application check. The fixed-seed LoRA comparison differed by 49.8 intensity levels per channel on average. Inpainting differed by 49.6 inside the mask and 9.2 outside. Do not promise exact background preservation. No evidence of cross-lineage compatibility is implied.

The validation app passed strict Developer ID verification for team Z4XV8FPRJF. Apple accepted notarization request b03fe784-8c0d-43bb-9d2d-4a8c7669cdae. Gatekeeper assessed it as Notarized Developer ID. This binary has no Sparkle public key. Its updater and service activation are disabled. Any subsequent key-bearing binary requires a new signature and ticket.

Stapling and ticket validation passed. The extracted validation ZIP passed deep signature verification and Gatekeeper assessment.

## Service transition test

The extracted archive passed strict deep signature checks before and after the service test. Ran its embedded activation code with temporary home, plist and Unix socket paths. Replaced launchctl with direct process management. The installed 0.8.1 interpreter created a completed SQLite fixture. The 0.8.1 process, staged 0.9.0 process and restored 0.8.1 process each returned the same result for the original request ID. The five-entry fixture config retained identical bytes. Forcing the postflight check to fail restored the old plist and daemon. This exercises service recovery and does not cover the Sparkle desktop transition, real launchd or login recovery.

## Cogforce candidate (supersedes the keyless validation archive)

Merged Cogforce main 3053121 and updated the Sparkle feed and release enclosure. The release-selection Swift checks passed. The rebuilt desktop embeds the Keychain account's public key. Apple accepted 72a157c0-cdd4-4c56-873f-ee696d8c7939. Stapling, Gatekeeper, strict deep verification, Sparkle signature verification, and the extracted payload's migration, rollback and lookup tests passed.

The Sparkle 2.11.2 command-line driver ran as a nested helper in a disposable, separately identified host. It fetched the local appcast and signed ZIP, installed build 12 over build 11, and exited successfully. The installed executable matched the target and the signature verified. This fixture omitted the widget and activation helper to avoid changing production. The production feed, live launchd transition, widget relaunch and public distribution were not exercised. The production appcast and ZIP remain local.

## Build 13 handoff regression

The signed build 12 service activation failed to bootstrap after bootout in three of three isolated launchd trials. Exit 5 also interrupted two rollbacks. Build 13 retries that specific error up to five attempts, one second apart. A failed rollback health check retains the previous LaunchAgent backup.

Three isolated real launchd trials and a fourth using the extracted signed ZIP passed activation from 0.8.1, forced postflight rollback and lookup of a previously completed request. Each test used a unique label, temporary plist and separate socket. No production daemon was restarted. All 130 automated tests, Swift release build, release selection checks, Developer ID validation, notarization, Gatekeeper and Sparkle signature checks passed. Notary request f60804c0-da23-44e1-ba30-929ea06a4bb5. ZIP SHA-256 b25b2c14f5db6bd64652e0625cbe0d47f272e93cd2c19cc7fb6b9c2c29a9dd6d.

### Storage investigation

The earlier 16 KiB QA SQLite file and a separate 2,805-byte render log both contain fragments of comma-separated quoted hexadecimal identifiers. The original failure log had been readable during the first QA pass. No matching kernel I/O error was found in the captured window. No writer or underlying hardware cause was confirmed. Eighty short integrity probes previously passed. The six renders on internal scratch storage persisted successfully. Keep the queue on the default internal Application Support path and preserve the affected files for further diagnosis. No database repair or automatic reset was performed.

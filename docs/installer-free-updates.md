# GPU Pipeline 0.9.0 candidate

[0.9.0 release candidate](release-0.9.0.md) · Migration checklist and validation results

## Desktop
Use the PKG for a new installation. For an existing 0.8.1 installation, quit the desktop app and replace it with the **signed and notarized** GPUPipelineDesktop.app from the release ZIP in the same Applications folder. Open it once per user. The build replaces the desktop and widget together. The Monitor and Python wheel travel inside the desktop app. Existing Python installations, native engines, model folders and user preferences stay in place.

Future signed builds use Sparkle from **Check for Updates** or the automatic check every six hours. Automatic checks still require user confirmation for installation. Development builds without a verification key disable downloads. The desktop can relaunch before the service has switched.

## Service handoff
The activation helper stages the wheel under the signed-in user's Application Support/GPU Pipeline/releases directory. It checks versioned imports for the service and configured Python workers and reads the configuration before attempting cutover. It waits up to 30 minutes. Relaunch the desktop to retry a timed-out update.

On 0.9.0 and newer the local prepare_update operation reserves an idle service for 60 seconds. New submissions and LoRA changes during that interval receive a retryable error. Reconnect after a socket disconnect and look up previously accepted request IDs before retrying. The initial 0.8.1 transition only has status polling and SQLite recovery. Pause submitting clients during this one transition to avoid a race.

The helper backs up the LaunchAgent before switching. If the version or catalog check fails, it restores the old LaunchAgent. An interrupted transaction is rolled back at the next desktop launch. This does not revert the desktop bundle, replace external runtimes or restore older database contents. Keep migrations backward compatible. An existing widget bridge and native runtime must remain compatible. Run doctor and verify the widget after activation.

## Release engineering
Increase the app and widget build number for every release. Keep the helper build numbers in sync. Set the SPARKLE_PUBLIC_KEY repository variable and matching SPARKLE_SIGNING_SEED secret (base64 raw Ed25519 public key and 32-byte private seed respectively) before a release. Never put the seed in the checkout. Signing runs only on the existing trusted tag workflow. Check the app archive, appcast and checksums in a staging release before promoting it. Keep the latest stable release URL serving appcast.xml. See [Sparkle sandbox configuration](https://sparkle-project.org/documentation/sandboxing/).

Only publish after a signed two-version upgrade, signature rejection, rollback and login recovery have been demonstrated on a test Mac. The local candidate does not prove those release checks.

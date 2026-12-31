# Durable queue review

Independent sdlc-reviewer passes covered bugs, security and compliance. The first macOS crash run exposed SQLite lock contention. A separate exclusive lease fixed startup. The review found that completed input revalidation blocked chain recovery, staged Studio inputs could disappear on socket loss, and expired IDs remained reserved until the hourly sweep. Recovery now skips consumed inputs, preserves step records, and frees expired IDs during admission. Studio reconnects by request ID. No additional security findings were reported.

The forced-death fixture uses disposable processes and a temporary Unix socket. It verifies accepted work, terminal lookup after a second process death, consumed and missing inputs, durable cancellation, expiry, duplicate rejection and orphan shutdown. It does not certify launchd deployment or model quality.

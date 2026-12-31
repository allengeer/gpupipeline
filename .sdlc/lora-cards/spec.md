# Catalog and model contract
Status: accepted by user in chat (implementation plan approved)

Extend loras rows with optional suggested_category, compatible_models, preview, inputs and result. Preserve category and other existing fields. Match family exactly. Label inferred categories. Use only service-owned PNG samples tied to a successful run with the same adapter digest. No automatic export of private edits. Show an empty state without a sample.
Expose optional result and verification in models. Report a missing component as blocked and untested as unverified. Record verified only after validating the operation output for matching runtime and weights. Do not load weights during discovery.
Acceptance requires a prompt with two ordered references, correct adapter application, a readable PNG, rejection of family mismatch and compatible older clients.

## Verification strategy

Exercise legacy and extended payloads through Python and Swift fixtures. Keep weight-dependent smoke checks separate from routine tests. Verify the shipped thumbnail against its recorded digest and compare the applied adapter ID with the selected catalog row. Test that stale or malformed output cannot create positive evidence.

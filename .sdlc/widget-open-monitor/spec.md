# Spec: GPU Pipeline widget (from intent.md 2026-12-30)
Status: accepted

## Source intent
[Clarify model memory and open Monitor](intent.md)

## Requirements
1. Show estimated model memory as the largest reading, with the configured budget and percentage. Label GPU utilisation and system pressure separately.
2. Keep the robot, activity, queue count, sample age and warnings legible in colour and monochrome. Keep queue details on large widgets.
3. Clicking any widget size opens, restores or focuses Monitor without duplicating windows or interrupting Image Editor.

## Non-goals
No changes to scheduling, refresh frequency, macOS appearance, About or update checks.

## Design
Use a compact robot header, high-contrast digits and a thin segmented cyan gauge beneath the memory figure. Pair colour with text for each state. On small widgets, omit secondary detail before shrinking core readings. Provide VoiceOver labels.

## Data and interfaces
Reuse existing status fields. Show “No limit” without a gauge for unlimited budgets and “Unavailable” for missing readings. Cap gauge fill at 100% while showing the actual percentage. Route gpupipeline://monitor through the menu bar app and preserve gpupipeline://about.

## Flagged concerns
- macOS can dim colours and delay refreshes: retain visible sample age and contrast, non-blocking.
- Image Editor can be frontmost: explicitly target the main Monitor window, non-blocking.

## Verification strategy
Inspect all sizes in colour and monochrome. Check idle, loading, active, paused, offline, stale, unlimited and over-budget states. Test clicks with Monitor closed, minimised and behind Image Editor. Run Python tests and Swift release builds.

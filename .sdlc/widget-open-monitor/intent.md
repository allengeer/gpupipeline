# Intent: Clarify model memory and open GPU Pipeline Monitor
Author: allengeer. Status: accepted.

## Problem
“Model est.” and the ring around the robot leave users guessing whether the numbers describe model memory, GPU utilisation or total Mac memory. Clicking the widget opens About instead of the working window.

## Proposed outcome
Give the widget a modern, futuristic instrument-panel look with the robot as a compact identity mark. Make estimated model memory the largest figure, with a clearly labelled budget and a slim segmented gauge directly below. Show the estimated memory of loaded and loading models alongside the configured GPU Pipeline budget. Make the share of that budget clear at a glance, even in monochrome. Distinguish system memory pressure and GPU utilisation from the model estimate. Preserve the robot, activity, queue, freshness and warnings. Clicking the widget opens Monitor or restores and focuses its existing window.

## Affected users and systems
Mac users of all GPU Pipeline widget sizes, the menu bar app and Monitor.

## Constraints
Use legible type, high contrast and restrained colour. Drop secondary detail before shrinking core readings on small widgets. Never imply the budget is physical RAM or the estimate is measured usage. Handle unlimited budgets and unavailable data without misleading percentages. Preserve service memory management, macOS appearance settings and menu bar access to About and updates.

## Open questions
None. The user approved the segmented gauge and Monitor behaviour.

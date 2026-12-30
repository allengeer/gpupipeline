# GPU Pipeline

The GPU butler is the mascot. The silver cloche, glowing eyes and aqua bow tie carry the identity from the app icon into the widget. Use the full wordmark on pale backgrounds and the single-color silhouette in the macOS menu bar.

| Asset | Use |
| --- | --- |
| [mark.svg](mark.svg) | Full-color butler on transparent backgrounds |
| [wordmark.svg](wordmark.svg) | Horizontal logo with Lone Star Observatories credit |
| [menu.svg](menu.svg) | Template icon rendered at 18 points |
| [gpupipeline-icon.svg](gpupipeline-icon.svg) | macOS icon with a navy background |
| [gpupipeline-brand-sheet.png](gpupipeline-brand-sheet.png) | Sample SwiftUI layouts with illustrative data |

The ring measures estimated memory against the configured budget. Aqua indicates active work, amber indicates loading, and blue marks a resident allocation. Idle eyes smile. Offline eyes flatten and the portrait loses saturation. Always pair the face with a text status.

Edit the vector sources in this directory. Run `scripts/render_brand.sh` with librsvg installed to regenerate the icon catalog, expression variants, monitor art and wordmark. The app build uses the committed exports.

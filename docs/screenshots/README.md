# Screenshots

Six captures of the running product, taken by `make screenshots` (`scripts/screenshots.py`).
Nothing here is drawn by hand: the script builds a throwaway database, runs the migrations,
seeds the demo leads, holds a few real conversations through the API, starts the API and the
Streamlit console, and then drives Chromium through the actual UI — typing into the composer and
waiting for the streamed reply and the trace panel. The reply text in every image came back from
the agent over HTTP; the trace panel on the right of each console shot is that turn's real
routing, tool calls and guardrail verdict.

| File | What it shows |
|---|---|
| `hero.gif` | Eight seconds of the console: a test-ride request answered, then a discount refused — a DevTools screencast with its real timings |
| `console-product-qa.png` | A price-and-range question answered from the catalogue, with the turn trace (`served_by: mock (offline)` — no provider key here) |
| `console-booking.png` | The primary conversion: asked for Saturday, told plainly that Saturday is not free, offered the nearest real slots |
| `console-discount-refusal.png` | A discount it cannot approve: escalation to a human, no invented percentage |
| `console-dnd-block.png` | A customer who opted out gets no second message; the turn is blocked and logged |
| `simulated-inbox.png` | Delivery proof: every outbound message recorded in a simulated outbox, not sent |
| `dashboard.png` | The operations console: funnel, volume, objections, opt-outs, from the same database |

The animation is captured as frames through the Chrome DevTools Protocol (`Page.startScreencast`),
not by a screen recorder, and assembled with each frame's measured duration, so typing looks fast
and thinking looks slow. Duplicate repaints are dropped and the palette is reduced to 96 colours to
keep the file near 2 MB.

Chromium comes from the `@sparticuz/chromium` npm package (no CDN download), driven by
`puppeteer-core`; Playwright's own browser CDN is unreachable from the build environment.

```bash
npm install --prefix /tmp/browser puppeteer-core @sparticuz/chromium
pip install -e '.[shots]'
make screenshots NODE_MODULES=/tmp/browser/node_modules
```

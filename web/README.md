# ModelROI: web studio

The Svelte 5 front end for ModelROI. It is served by the FastAPI app in the repository root, and every
figure on screen comes from that API.

![Prompt lab](../docs/images/web_prompt_lab.png)

## Stack

| Concern | Choice |
|---|---|
| Framework | Svelte 5 (runes) built with Vite |
| Language | TypeScript |
| Styling | Tailwind CSS v4 with design tokens; dark and light themes |
| Icons | lucide |
| Motion | Svelte transitions and CSS animation, disabled under `prefers-reduced-motion` |
| Charts | SVG and CSS, no chart library |
| Fonts | Geist and Geist Mono, self-hosted variable fonts |
| Command palette | Built in (`⌘K` / `Ctrl K`): jump between views, open any chat, switch mode or theme |

## Views

- **Prompt lab**: answers appear side by side as each model finishes; **Metrics** shows tokens,
  decode speed and the judge's per-dimension grades.
- **Benchmark** and **Results**: workload and threshold setup, ranking, per-case inspector, workflow
  replay matrix, agent recovery results and routing simulator.
- **History**: saved runs grouped by day, with pooled trends.

The progress bar shows the stage the server reports (prepare, generate, grade, save). Each model
keeps one colour throughout. The layout works down to 320 px, and controls are keyboard reachable
and labelled. The bundle makes no third-party requests.

## Run

The studio is served by the API, so the normal way to use it is the launcher in the repository
root:

```bash
python3 scripts/start_local.py
```

To work on the studio itself, rebuild the bundle after each change and reload the page:

```bash
npm ci
```

```bash
npm run build
```

Commit the rebuilt `dist/` with your change. CI rebuilds the bundle and fails if it differs from
the committed one.

## Checks

Both scripts need the API running on port 8598 (`make api-local` from the repository root) and
Python Playwright (`pip install playwright && python -m playwright install chromium`).

```bash
python web/check_browser.py
```

Drives the studio at 1280, 390 and 320 px against mocked endpoints and checks each view, the
regression cases and that nothing overflows horizontally.

```bash
python web/capture_screens.py
```

Regenerates the README screenshots in `docs/images` from sample data.

## Structure

```
src/
  main.ts                 entry point
  App.svelte              shell: sidebar, mobile bars, page switch
  app.css                 design tokens, base styles and component classes
  lib/
    studio.svelte.ts      all state, derived values and API calls
    format.ts             number, time and date formatting
    motion.ts             transition presets that respect reduced motion
  components/
    PromptLab.svelte      chat feed, answer cards, model picker, composer
    Benchmark.svelte      workload, thresholds and model selection
    Results.svelte        summary, ranking, metrics and case inspector
    History.svelte        trends table and searchable run list
    ChatList.svelte       sidebar conversations with rename, pin and delete
    CommandPalette.svelte keyboard command menu
    AddModelDialog.svelte upload, download or customize your own model
    ReplayResults.svelte  workflow replay: completion, turn matrix and failed-turn detail
    RecoveryResults.svelte agent recovery: recovery rate, repeats, task matrix and step trace
    RoutingSimulator.svelte risk tiers, volumes and prices; routing versus one model, with reasons
    RunProgress.svelte    live stage indicator
    ScoreRing.svelte, Rubric.svelte, SplitRating.svelte, ModeSwitch.svelte, RoutingNote.svelte
check_browser.py          responsive behaviour checks
capture_screens.py        README screenshot generator
```

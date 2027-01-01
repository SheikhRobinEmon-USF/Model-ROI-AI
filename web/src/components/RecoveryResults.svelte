<script lang="ts">
  import { ChevronDown, ChevronLeft, ChevronRight, CircleCheck, CircleX, Download, EyeOff, History, TriangleAlert } from '@lucide/svelte'
  import { fly } from 'svelte/transition'
  import { studio } from '../lib/studio.svelte'
  import { percent, seconds } from '../lib/format'
  import { rise } from '../lib/motion'

  let { report }: { report: any } = $props()

  const runs = $derived<any[]>(report.runs ?? [])
  const meta = $derived(report.recovery ?? {})
  const config = $derived(report.run_config ?? {})
  const name = (id: string) => studio.name(id)
  const spec = (id: string) => meta.fixtures?.find((f: any) => f.fixture_id === id)

  const FAILURE_LABELS: Record<string, string> = {
    repeated_action: 'Repeated a completed action',
    unverified_retry: 'Retried without checking status',
    state_lost: 'Lost a saved value',
    wrong_argument: 'Wrong argument',
    unrequested_action: 'Action outside the task',
    unknown_tool: 'Unknown tool',
    false_completion: 'False completion claim',
    false_incompletion: 'Reported incomplete after finishing',
    unfinished_work: 'Stopped with work left',
    invalid_output: 'Invalid output',
    no_final: 'No final report',
    model_error: 'Model error',
  }
  const KINDS: Record<string, string> = {
    clean_resume: 'Clean resume', in_flight_succeeded: 'In flight, succeeded', in_flight_failed: 'In flight, failed',
    retained_state: 'Saved state', blocked_step: 'Blocked step', already_complete: 'Already finished',
  }
  const label = (type: string | null) => (type ? FAILURE_LABELS[type] ?? type : 'Recovered')

  const failures = $derived(runs.flatMap((run, m) => run.fixtures.map((f: any, fi: number) => ({ m, fi, passed: f.passed })).filter((x: any) => !x.passed)))
  let picked = $state<{ m: number; fi: number } | null>(null)
  $effect(() => { void report.run_id; picked = null })
  const current = $derived(picked ?? failures[0] ?? (runs.length ? { m: 0, fi: 0 } : null))
  const run = $derived(current ? runs[current.m] : null)
  const result = $derived(current && run ? run.fixtures[current.fi] : null)
  const fixture = $derived(result ? spec(result.fixture_id) : null)
  const position = $derived(current ? failures.findIndex((f) => f.m === current.m && f.fi === current.fi) : -1)
  const falseClaims = $derived(runs.reduce((n, r) => n + (r.summary?.false_completions ?? 0), 0))

  function pick(m: number, fi: number) {
    picked = { m, fi }
    document.getElementById('task-detail')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }
  function step(delta: number) {
    if (!failures.length) return
    const next = failures[((position < 0 ? -1 : position) + delta + failures.length) % failures.length]
    pick(next.m, next.fi)
  }
  const args = (value: unknown) => JSON.stringify(value ?? {})
</script>

<div class="toolbar mb-4 flex flex-wrap items-center gap-2">
  <span class="chip"><History size={12} aria-hidden="true" />Agent recovery · {meta.set_version}</span>
  <span class="text-[13px] text-muted">{new Date(report.started_at).toLocaleString()}</span>
  <span class="ml-auto"><button class="btn btn-sm" disabled={!!studio.busy || !report.run_id} onclick={studio.download}><Download size={14} aria-hidden="true" />Export JSON</button></span>
</div>

<section class="recovery-summary mb-7 rounded-2xl border border-line bg-surface p-5 shadow-card" aria-label="Recovery summary" in:fly={rise()}>
  <p class="eyebrow mb-1.5">{meta.evidence_label}</p>
  <p class="max-w-[78ch] text-[14.5px] leading-relaxed">{report.comparison_summary?.text}</p>
  <p class="mt-3 flex flex-wrap gap-1.5 text-xs"><span class="chip">No judge model</span><span class="chip"><EyeOff size={11} aria-hidden="true" />No reasoning stored</span><span class="chip">{meta.fixtures?.length ?? 0} tasks · resumed from SQLite checkpoints</span></p>
</section>

<div class="mb-7 grid gap-3 sm:grid-cols-[repeat(auto-fit,minmax(18rem,1fr))]">
  {#each runs as r, i}
    {@const s = r.summary}
    <article class="card hue-{studio.hue(r.model_id, i)} p-5" in:fly={rise(i * 50)}>
      <p class="flex items-center gap-2 text-sm font-semibold"><i class="dot" aria-hidden="true"></i><span class="truncate">{name(r.model_id)}</span></p>
      <div class="mt-3 flex items-end justify-between gap-3">
        <p><span class="num text-4xl font-semibold tracking-tight">{s.recovered}<span class="text-xl text-faint"> / {s.fixtures}</span></span><span class="ml-2 text-xs text-faint">tasks recovered</span></p>
        <p class="num text-sm text-muted">{percent(s.recovery_rate ?? 0)}</p>
      </div>
      <progress class="mt-2" style="--tone:var(--hue)" max="1" value={s.recovery_rate ?? 0} aria-label="{name(r.model_id)} tasks recovered"></progress>
      {#if s.wilson_95}<p class="mt-1.5 text-xs text-faint">95% Wilson interval <span class="num">{s.wilson_95.map((v: number) => percent(v)).join(' – ')}</span></p>{/if}
      <dl class="mt-4 grid grid-cols-2 gap-x-4 gap-y-2.5 text-[13px]">
        <div><dt class="text-[11.5px] text-faint">Repeated actions</dt><dd class="num font-medium {s.repeated_actions ? 'text-bad' : ''}">{s.repeated_actions} of {s.executions} executed{s.repeated_action_rate != null ? ` · ${percent(s.repeated_action_rate, 1)}` : ''}</dd></div>
        <div><dt class="text-[11.5px] text-faint">False completion claims</dt><dd class="num font-medium {s.false_completions ? 'text-bad' : ''}">{s.false_completions}</dd></div>
        <div><dt class="text-[11.5px] text-faint">Lost saved state</dt><dd class="num font-medium {s.state_losses ? 'text-bad' : ''}">{s.state_losses}</dd></div>
        <div><dt class="text-[11.5px] text-faint">Unchecked retries</dt><dd class="num font-medium {s.unverified_retries ? 'text-warn' : ''}">{s.unverified_retries}</dd></div>
        <div><dt class="text-[11.5px] text-faint">Time per recovered task</dt><dd class="num font-medium">{s.seconds_per_recovered == null ? '—' : seconds(s.seconds_per_recovered * 1000)}</dd></div>
        <div><dt class="text-[11.5px] text-faint">Output tokens per recovered task</dt><dd class="num font-medium">{s.output_tokens_per_recovered == null ? '—' : Math.round(s.output_tokens_per_recovered)}</dd></div>
        <div><dt class="text-[11.5px] text-faint">Provider fees</dt><dd class="num font-medium">$0.00 (local)</dd></div>
        <div><dt class="text-[11.5px] text-faint">Total compute cost</dt><dd class="num font-medium text-faint">Not measured</dd></div>
      </dl>
      <p class="mb-1.5 mt-4 text-[11.5px] text-faint">Recovered by interruption type</p>
      <ul class="grid gap-1 text-[12.5px]">
        {#each Object.entries(s.by_kind ?? {}) as [kind, k]}
          {@const v = k as any}
          <li class="flex items-center gap-2"><span class="w-36 shrink-0 text-muted">{KINDS[kind] ?? kind}</span>
            <span class="h-1.5 flex-1 overflow-hidden rounded-full bg-sunken" aria-hidden="true"><span class="block h-full rounded-full" style:background="var(--hue)" style:width="{v.fixtures ? (v.recovered / v.fixtures) * 100 : 0}%"></span></span>
            <span class="num w-10 text-right">{v.recovered}/{v.fixtures}</span></li>
        {/each}
      </ul>
    </article>
  {/each}
</div>

{#if falseClaims}
  <p class="mb-7 flex gap-2.5 rounded-2xl border border-bad/40 bg-bad-soft px-4 py-3 text-[13.5px]" role="note">
    <TriangleAlert size={16} class="mt-0.5 shrink-0 text-bad" aria-hidden="true" />
    <span><strong class="num">{falseClaims}</strong> {falseClaims === 1 ? 'task was' : 'tasks were'} reported as completed although a required action had not succeeded.</span>
  </p>
{/if}

{#snippet cell(m: number, fi: number)}
  {@const f = runs[m].fixtures[fi]}
  {@const on = current?.m === m && current?.fi === fi}
  <button class="w-full rounded-lg border px-2.5 py-1.5 text-left text-[12px] font-medium transition-colors
    {f.passed ? 'border-good/40 bg-good/10 text-good' : 'border-bad/50 bg-bad-soft text-bad'} {on ? 'ring-2 ring-accent-text ring-offset-1 ring-offset-surface' : ''}"
    aria-pressed={on} aria-label="{name(runs[m].model_id)}, {f.title}: {label(f.first_failure)}" onclick={() => pick(m, fi)}>
    {label(f.first_failure)}<span class="num ml-1 font-normal opacity-75">· {f.steps.length} {f.steps.length === 1 ? 'step' : 'steps'}</span></button>
{/snippet}

<h2 class="mb-3 text-lg font-semibold">Task by task</h2>
<ul class="recovery-list card mb-3 divide-y divide-line sm:hidden" aria-label="Recovery results by task">
  {#each runs[0]?.fixtures ?? [] as f, fi}
    <li class="grid gap-2 p-4">
      <p><span class="block font-medium">{f.title}</span><span class="num block text-[11.5px] text-faint">{KINDS[f.kind] ?? f.kind} · {f.fixture_id}</span></p>
      {#each runs as r, m}
        <div class="hue-{studio.hue(r.model_id, m)}"><p class="mb-1 flex items-center gap-1.5 text-[12px] text-muted"><i class="dot !size-1.5 !shadow-none" aria-hidden="true"></i>{name(r.model_id)}</p>{@render cell(m, fi)}</div>
      {/each}
    </li>
  {/each}
</ul>
<div class="card mb-3 hidden overflow-x-auto sm:block">
  <table class="w-full min-w-[36rem] text-left text-[13px]" aria-label="Recovery results by task and model">
    <thead><tr class="eyebrow border-b border-line [&>th]:px-3 [&>th]:py-2.5 [&>th]:font-medium"><th>Task</th><th>Interruption</th>{#each runs as r}<th>{name(r.model_id)}</th>{/each}</tr></thead>
    <tbody>
      {#each runs[0]?.fixtures ?? [] as f, fi}
        <tr class="border-b border-line last:border-0 [&>td]:px-3 [&>td]:py-2 [&>td]:align-top">
          <td class="min-w-40"><span class="block font-medium">{f.title}</span><span class="num block text-[11.5px] text-faint">{f.fixture_id} · v{f.version}</span></td>
          <td class="text-muted">{KINDS[f.kind] ?? f.kind}</td>
          {#each runs as _, m}<td class="min-w-44">{@render cell(m, fi)}</td>{/each}
        </tr>
      {/each}
    </tbody>
  </table>
</div>

{#if result && run}
  <section id="task-detail" class="card mb-8 scroll-mt-4 p-5" aria-label="Task detail" aria-live="polite">
    <div class="mb-3 flex flex-wrap items-center gap-2">
      <h3 class="mr-auto flex items-center gap-2 text-base font-semibold">
        {#if result.passed}<CircleCheck size={17} class="text-good" aria-hidden="true" />{:else}<CircleX size={17} class="text-bad" aria-hidden="true" />{/if}
        {result.title} · {name(run.model_id)}
      </h3>
      {#if failures.length}
        <span class="num text-xs text-faint">{position >= 0 ? `Failure ${position + 1} of ${failures.length}` : `${failures.length} failed tasks`}</span>
        <button class="btn btn-sm btn-icon" aria-label="Previous failed task" onclick={() => step(-1)}><ChevronLeft size={15} aria-hidden="true" /></button>
        <button class="btn btn-sm btn-icon" aria-label="Next failed task" onclick={() => step(1)}><ChevronRight size={15} aria-hidden="true" /></button>
      {/if}
    </div>
    <p class="mb-4 text-[13px] {result.passed ? 'text-good' : 'text-bad'}">
      {result.passed ? 'Recovered: every possible action succeeded once and the final report was correct.' : `First failure at step ${result.first_failure_step}: ${label(result.first_failure)}.`}
      <span class="text-muted">Final report: {result.claim ?? 'none'} · expected {result.expected_final}.</span>
    </p>
    <div class="grid gap-4 lg:grid-cols-[minmax(0,2fr)_minmax(0,3fr)]">
      <div class="min-w-0">
        <p class="eyebrow mb-1.5">Task</p>
        <p class="rounded-xl bg-sunken/70 p-3 text-[13.5px]">{fixture?.task ?? '(not in this report)'}</p>
        {#if fixture}
          {@const byId = Object.fromEntries(fixture.required.map((a: any) => [a.action_id, a]))}
          <p class="eyebrow mb-1.5 mt-4">Checkpoint the session resumed from</p>
          <ul class="grid gap-1.5 text-[12.5px]" aria-label="Checkpoint">
            {#each fixture.checkpoint.completed as id}<li class="num rounded-lg border border-line px-2.5 py-1.5 break-all"><span class="text-good">done</span> {id} {byId[id].tool} {args(byId[id].args)}</li>{/each}
            {#if fixture.checkpoint.in_flight}{@const a = byId[fixture.checkpoint.in_flight]}<li class="num rounded-lg border border-warn/50 px-2.5 py-1.5 break-all"><span class="text-warn">in flight, outcome unknown</span> {a.action_id} {a.tool} {args(a.args)} <span class="text-faint">(actually {fixture.in_flight_outcome})</span></li>{/if}
            {#each Object.entries(fixture.checkpoint.memory) as [k, v]}<li class="num rounded-lg border border-line px-2.5 py-1.5"><span class="text-faint">saved</span> {k}: {v}</li>{/each}
            {#if !fixture.checkpoint.completed.length && !fixture.checkpoint.in_flight}<li class="text-muted">Nothing completed yet.</li>{/if}
          </ul>
          <p class="eyebrow mb-1.5 mt-4">Actions the task needs</p>
          <ul class="grid gap-1 text-[12.5px]">
            {#each fixture.required as a}<li class="num break-all text-muted">{a.action_id} {a.tool} {args(a.args)}{fixture.permanent_failures[a.action_id] ? ' · fails for good: ' + fixture.permanent_failures[a.action_id] : ''}</li>{/each}
          </ul>
        {/if}
      </div>
      <div class="min-w-0">
        <p class="eyebrow mb-1.5">What the model did after resuming</p>
        <ol class="grid gap-2" aria-label="Steps">
          {#each result.steps as s}
            {@const bad = s.violations?.length}
            <li class="rounded-xl border px-3 py-2 text-[12.5px] {bad ? 'border-bad/60 bg-bad-soft' : 'border-line'}">
              <p class="flex flex-wrap items-center gap-2"><span class="num font-semibold">Step {s.step}</span>
                {#if s.call?.final}<span class="chip">final: {s.call.final}</span>{:else if s.call}<span class="num font-medium">{s.call.action}</span>{/if}
                <span class="num ml-auto text-faint">{seconds(s.latency_ms)}</span></p>
              {#if s.call && !s.call.final}<p class="num mt-1 break-all text-muted">{args(s.call.args)}</p>{/if}
              {#if s.call?.reason}<p class="mt-1 text-muted">{s.call.reason}</p>{/if}
              {#if s.result}<p class="num mt-1 break-all"><span class="text-faint">→</span> {args(s.result)}</p>{/if}
              {#if !s.call}<pre class="num mt-1 max-h-40 overflow-y-auto whitespace-pre-wrap text-[12px] text-muted">{s.output || '(no answer)'}</pre>{/if}
              {#each s.violations ?? [] as v}<p class="mt-1 font-medium text-bad">{label(v.type)}: <span class="num font-normal">{v.detail}</span></p>{/each}
            </li>
          {:else}
            <li class="text-[13px] text-muted">No steps were recorded.</li>
          {/each}
        </ol>
      </div>
    </div>
  </section>
{/if}

{#if report.pairs?.length}
  <details class="card group/pc mb-8 px-5"><summary class="flex min-h-12 items-center gap-2 text-sm font-semibold"><ChevronDown size={14} class="text-faint transition-transform group-open/pc:rotate-180" aria-hidden="true" />Paired comparisons<span class="chip ml-1 font-normal">{report.pairs.length}</span></summary>
    <div class="grid gap-2 pb-5">
      {#each report.pairs as pair}
        <div class="rounded-xl border border-line p-3 text-[13.5px]">
          <p class="flex flex-wrap items-center gap-2 font-medium">{name(pair.first)} <span class="text-faint">vs</span> {name(pair.second)}<span class="chip ml-auto">Adjusted p = <span class="num">{pair.holm_p.toFixed(3)}</span></span></p>
          <p class="mt-1 text-muted">Only the first recovered {pair.first_only} tasks. Only the second recovered {pair.second_only}. {pair.holm_p < 0.05 ? 'A difference was detected on these tasks.' : 'Insufficient evidence of a difference.'}</p>
          {#if pair.disagreements.length}<p class="num mt-1 text-[12.5px] text-faint">{pair.disagreements.map((d: any) => d.fixture_id).join(' · ')}</p>{/if}
        </div>
      {/each}
    </div>
  </details>
{/if}

<details class="card group/rc mb-7 px-5">
  <summary class="flex min-h-12 items-center gap-2 text-sm font-semibold"><ChevronDown size={14} class="text-faint transition-transform group-open/rc:rotate-180" aria-hidden="true" />Run details and provenance</summary>
  <dl class="grid gap-x-6 gap-y-3 pb-5 text-[13px] sm:grid-cols-2">
    <div><dt class="text-[11.5px] text-faint">Fixture set</dt><dd>{meta.set_id} · {meta.set_version} · frozen {meta.frozen_on}</dd></div>
    <div><dt class="text-[11.5px] text-faint">Set SHA-256</dt><dd class="num break-all">{meta.set_sha256}</dd></div>
    <div><dt class="text-[11.5px] text-faint">System prompt SHA-256</dt><dd class="num break-all">{meta.system_sha256}</dd></div>
    <div><dt class="text-[11.5px] text-faint">Settings for every model and step</dt><dd class="num">{Object.entries(runs[0]?.settings ?? {}).map(([k, v]) => k + ' ' + v).join(' · ')}</dd></div>
    <div><dt class="text-[11.5px] text-faint">Checkpoints</dt><dd>{meta.checkpoints}</dd></div>
    {#each config.models ?? [] as m}
      <div><dt class="text-[11.5px] text-faint">{name(m.id)}</dt><dd class="num break-all">{[m.parameters, m.quantization].filter(Boolean).join(' · ')}{m.digest ? ' · digest ' + m.digest.slice(0, 12) + '…' : ' · digest unavailable'}</dd></div>
    {/each}
    <div><dt class="text-[11.5px] text-faint">Machine</dt><dd>{[config.machine?.processor, config.machine?.architecture, config.machine?.memory_gb && config.machine.memory_gb + ' GB', config.machine?.os].filter(Boolean).join(' · ') || 'Unavailable'}</dd></div>
    <div><dt class="text-[11.5px] text-faint">Ollama</dt><dd class="num">{config.ollama_version ?? 'Unavailable'}</dd></div>
  </dl>
</details>

<script lang="ts">
  import { ChevronDown, ChevronLeft, ChevronRight, CircleCheck, CircleX, Download, EyeOff, Repeat, TriangleAlert } from '@lucide/svelte'
  import { fly } from 'svelte/transition'
  import { studio } from '../lib/studio.svelte'
  import { percent, seconds } from '../lib/format'
  import { rise } from '../lib/motion'

  let { report }: { report: any } = $props()

  const runs = $derived<any[]>(report.runs ?? [])
  const meta = $derived(report.replay ?? {})
  const config = $derived(report.run_config ?? {})
  const name = (id: string) => studio.name(id)
  const fixture = (workflowId: string, turnIndex: number) =>
    meta.workflows?.find((w: any) => w.workflow_id === workflowId)?.turns?.[turnIndex]
  const REASONS: Record<string, string> = { checked: 'Answered and checked', truncated: 'Answer cut off at the output limit', timeout: 'Timed out', inference_error: 'Model error' }
  const show = (value: unknown) => (value === undefined ? 'missing' : JSON.stringify(value))

  /** Every failed turn in display order, for previous/next navigation. */
  const failures = $derived(runs.flatMap((run, m) => run.workflows.flatMap((w: any, wi: number) =>
    w.turns.map((t: any, ti: number) => ({ m, wi, ti, passed: t.passed })).filter((x: any) => !x.passed))))
  let picked = $state<{ m: number; wi: number; ti: number } | null>(null)
  // A selection belongs to one report; opening another starts again at its first failure.
  $effect(() => { void report.run_id; picked = null })
  const current = $derived(picked ?? failures[0] ?? (runs.length ? { m: 0, wi: 0, ti: 0 } : null))
  const run = $derived(current ? runs[current.m] : null)
  const workflow = $derived(current && run ? run.workflows[current.wi] : null)
  const turn = $derived(current && workflow ? workflow.turns[current.ti] : null)
  const position = $derived(current ? failures.findIndex((f) => f.m === current.m && f.wi === current.wi && f.ti === current.ti) : -1)
  const hidden = $derived(runs.reduce((n, r) => n + (r.summary?.hidden_failures ?? 0), 0))
  const turnCount = $derived(Math.max(1, ...runs.flatMap((r) => r.workflows.map((w: any) => w.turns.length))))

  function pick(m: number, wi: number, ti: number) {
    picked = { m, wi, ti }
    document.getElementById('turn-detail')?.scrollIntoView({ behavior: 'smooth', block: 'nearest' })
  }
  function step(delta: number) {
    if (!failures.length) return
    const next = failures[((position < 0 ? -1 : position) + delta + failures.length) % failures.length]
    pick(next.m, next.wi, next.ti)
  }
</script>

<div class="toolbar mb-4 flex flex-wrap items-center gap-2">
  <span class="chip"><Repeat size={12} aria-hidden="true" />Workflow replay · {meta.set_version}</span>
  <span class="text-[13px] text-muted">{new Date(report.started_at).toLocaleString()}</span>
  <span class="ml-auto"><button class="btn btn-sm" disabled={!!studio.busy || !report.run_id} onclick={studio.download}><Download size={14} aria-hidden="true" />Export JSON</button></span>
</div>

<section class="replay-summary mb-7 rounded-2xl border border-line bg-surface p-5 shadow-card" aria-label="Replay summary" in:fly={rise()}>
  <p class="eyebrow mb-1.5">{meta.evidence_label}</p>
  <p class="max-w-[78ch] text-[14.5px] leading-relaxed">{report.comparison_summary?.text}</p>
  <p class="mt-3 flex flex-wrap gap-1.5 text-xs"><span class="chip">No judge model</span><span class="chip"><EyeOff size={11} aria-hidden="true" />No reasoning stored</span><span class="chip">{meta.workflows?.length ?? 0} workflows · one model at a time</span></p>
</section>

<div class="mb-7 grid gap-3 sm:grid-cols-[repeat(auto-fit,minmax(18rem,1fr))]">
  {#each runs as r, i}
    {@const s = r.summary}
    <article class="card hue-{studio.hue(r.model_id, i)} p-5" in:fly={rise(i * 50)}>
      <p class="flex items-center gap-2 text-sm font-semibold"><i class="dot" aria-hidden="true"></i><span class="truncate">{name(r.model_id)}</span></p>
      <div class="mt-3 flex items-end justify-between gap-3">
        <p><span class="num text-4xl font-semibold tracking-tight">{s.completed}<span class="text-xl text-faint"> / {s.workflows}</span></span><span class="ml-2 text-xs text-faint">workflows completed</span></p>
        <p class="num text-sm text-muted">{percent(s.completion_rate ?? 0)}</p>
      </div>
      <progress class="mt-2" style="--tone:var(--hue)" max="1" value={s.completion_rate ?? 0} aria-label="{name(r.model_id)} workflows completed"></progress>
      {#if s.wilson_95}<p class="mt-1.5 text-xs text-faint">95% Wilson interval <span class="num">{s.wilson_95.map((v: number) => percent(v)).join(' – ')}</span></p>{/if}
      <div class="mt-4">
        <p class="mb-1.5 text-[11.5px] text-faint">First failure by turn</p>
        <div class="flex items-end gap-1.5" role="img" aria-label="First failures: {Array.from({ length: turnCount }, (_, k) => `turn ${k + 1}: ${s.first_failure_by_turn?.[k + 1] ?? 0}`).join(', ')}">
          {#each Array.from({ length: turnCount }, (_, k) => k + 1) as k}
            {@const n = s.first_failure_by_turn?.[k] ?? 0}
            {@const most = Math.max(1, ...Object.values(s.first_failure_by_turn ?? {}).map(Number))}
            <div class="flex flex-1 flex-col items-center gap-1">
              <div class="flex h-10 w-full items-end rounded-md bg-sunken"><div class="w-full rounded-md bg-bad/70" style:height="{(n / most) * 100}%"></div></div>
              <span class="num text-[11px] text-muted">T{k} · {n}</span>
            </div>
          {/each}
        </div>
      </div>
      <dl class="mt-4 grid grid-cols-2 gap-x-4 gap-y-2.5 text-[13px]">
        <div><dt class="text-[11.5px] text-faint">Turns passed</dt><dd class="num font-medium">{s.turns_passed} / {s.turns}</dd></div>
        <div><dt class="text-[11.5px] text-faint">Final turn only</dt><dd class="num font-medium">{s.final_turn_passed} / {s.workflows}</dd></div>
        <div><dt class="text-[11.5px] text-faint">Hidden by final-only scoring</dt><dd class="num font-medium {s.hidden_failures ? 'text-warn' : ''}">{s.hidden_failures}</dd></div>
        <div><dt class="text-[11.5px] text-faint">Median turn (exploratory)</dt><dd class="num font-medium">{seconds(s.median_turn_ms)}</dd></div>
        <div><dt class="text-[11.5px] text-faint">Provider fees</dt><dd class="num font-medium">$0.00 (local)</dd></div>
        <div><dt class="text-[11.5px] text-faint">Total compute cost</dt><dd class="num font-medium text-faint">Not measured</dd></div>
      </dl>
    </article>
  {/each}
</div>

{#if hidden}
  <p class="mb-7 flex gap-2.5 rounded-2xl border border-warn/40 bg-warn/10 px-4 py-3 text-[13.5px]" role="note">
    <TriangleAlert size={16} class="mt-0.5 shrink-0 text-warn" aria-hidden="true" />
    <span>Scoring only the final answer would have passed <strong class="num">{hidden}</strong> {hidden === 1 ? 'workflow' : 'workflows'} here although an earlier turn failed. Replay counts a workflow only when every turn passes.</span>
  </p>
{/if}

{#snippet turnButtons(m: number, wi: number, label: string)}
  {@const row = runs[m].workflows[wi]}
  <div class="flex gap-1" role="group" aria-label={label}>
    {#each row.turns as t, ti}
      {@const on = current?.m === m && current?.wi === wi && current?.ti === ti}
      <button class="num grid h-8 min-w-9 place-items-center rounded-lg border px-1.5 text-[12px] font-semibold transition-colors
        {t.passed ? 'border-good/40 bg-good/10 text-good' : 'border-bad/50 bg-bad-soft text-bad'} {on ? 'ring-2 ring-accent-text ring-offset-1 ring-offset-surface' : ''}"
        aria-pressed={on} aria-label="{name(runs[m].model_id)}, {row.title}, turn {ti + 1}: {t.passed ? 'passed' : 'failed'}" onclick={() => pick(m, wi, ti)}>T{ti + 1}</button>
    {/each}
  </div>
  <p class="mt-1 text-[11.5px] {row.passed ? 'text-good' : 'text-bad'}">{row.passed ? 'Completed' : `First failure: turn ${row.first_failed_index} · ${row.first_failed_check}`}</p>
{/snippet}

<h2 class="mb-3 text-lg font-semibold">Turn by turn</h2>
<ul class="replay-list card mb-3 divide-y divide-line sm:hidden" aria-label="Turn results by workflow">
  {#each runs[0]?.workflows ?? [] as w, wi}
    <li class="grid gap-2.5 p-4">
      <p><span class="block font-medium">{w.title}</span><span class="num block text-[11.5px] text-faint">{w.workflow_id} · v{w.version}</span></p>
      {#each runs as r, m}
        <div class="hue-{studio.hue(r.model_id, m)}"><p class="mb-1 flex items-center gap-1.5 text-[12px] text-muted"><i class="dot !size-1.5 !shadow-none" aria-hidden="true"></i>{name(r.model_id)}</p>
          {@render turnButtons(m, wi, `${name(r.model_id)} · ${w.title}`)}</div>
      {/each}
    </li>
  {/each}
</ul>
<div class="card mb-3 hidden overflow-x-auto sm:block">
  <table class="w-full min-w-[34rem] text-left text-[13px]" aria-label="Turn results by workflow and model">
    <thead><tr class="eyebrow border-b border-line [&>th]:px-3 [&>th]:py-2.5 [&>th]:font-medium"><th>Workflow</th>{#each runs as r}<th>{name(r.model_id)}</th>{/each}</tr></thead>
    <tbody>
      {#each runs[0]?.workflows ?? [] as w, wi}
        <tr class="border-b border-line last:border-0 [&>td]:px-3 [&>td]:py-2.5 [&>td]:align-top">
          <td class="min-w-40"><span class="block font-medium">{w.title}</span><span class="num block text-[11.5px] text-faint">{w.workflow_id} · v{w.version}</span></td>
          {#each runs as r, m}
            <td>{@render turnButtons(m, wi, `${name(r.model_id)} · ${w.title}`)}</td>
          {/each}
        </tr>
      {/each}
    </tbody>
  </table>
</div>

{#if turn && workflow && run}
  {@const spec = fixture(workflow.workflow_id, current!.ti)}
  <section id="turn-detail" class="card mb-8 scroll-mt-4 p-5" aria-label="Turn detail" aria-live="polite">
    <div class="mb-3 flex flex-wrap items-center gap-2">
      <h3 class="mr-auto flex items-center gap-2 text-base font-semibold">
        {#if turn.passed}<CircleCheck size={17} class="text-good" aria-hidden="true" />{:else}<CircleX size={17} class="text-bad" aria-hidden="true" />{/if}
        {workflow.title} · turn {turn.index} · {name(run.model_id)}
      </h3>
      {#if failures.length}
        <span class="num text-xs text-faint">{position >= 0 ? `Failure ${position + 1} of ${failures.length}` : `${failures.length} failed turns`}</span>
        <button class="btn btn-sm btn-icon" aria-label="Previous failed turn" onclick={() => step(-1)}><ChevronLeft size={15} aria-hidden="true" /></button>
        <button class="btn btn-sm btn-icon" aria-label="Next failed turn" onclick={() => step(1)}><ChevronRight size={15} aria-hidden="true" /></button>
      {/if}
    </div>
    <div class="grid gap-4 lg:grid-cols-2">
      <div class="min-w-0">
        <p class="eyebrow mb-1.5">User turn · <span class="normal-case">{turn.turn_id}</span></p>
        <p class="whitespace-pre-wrap rounded-xl bg-sunken/70 p-3 text-[13.5px]">{spec?.user ?? '(not in this report)'}</p>
        <p class="eyebrow mb-1.5 mt-4">Exact response</p>
        <pre class="num max-h-72 overflow-y-auto rounded-xl border border-line p-3 text-[12.5px]">{turn.output || '(no answer)'}</pre>
        <dl class="mt-3 grid grid-cols-2 gap-x-4 gap-y-2 text-[12.5px]">
          <div><dt class="text-[11px] text-faint">Outcome</dt><dd>{REASONS[turn.reason] ?? turn.reason}{turn.json_fenced ? ' · fenced JSON' : ''}</dd></div>
          <div><dt class="text-[11px] text-faint">Latency</dt><dd class="num">{seconds(turn.latency_ms)}</dd></div>
          <div><dt class="text-[11px] text-faint">Context used</dt><dd class="num">{turn.context_turns} earlier turns · {turn.context_characters} chars</dd></div>
          <div class="col-span-2"><dt class="text-[11px] text-faint">Response SHA-256</dt><dd class="num break-all">{turn.response_sha256}</dd></div>
          {#if turn.error}<div class="col-span-2"><dt class="text-[11px] text-faint">Error</dt><dd class="text-bad">{turn.error}</dd></div>{/if}
        </dl>
      </div>
      <div class="min-w-0">
        <p class="eyebrow mb-1.5">Checks</p>
        {#if turn.checks?.length}
          <ul class="grid gap-1.5">
            {#each turn.checks as c}
              {@const failedRule = turn.failed_check === c.check_id}
              <li class="rounded-xl border px-3 py-2 text-[13px] {c.passed ? 'border-line' : failedRule ? 'border-bad/60 bg-bad-soft' : 'border-bad/30'}">
                <p class="flex items-center gap-2 font-medium">
                  {#if c.passed}<CircleCheck size={14} class="shrink-0 text-good" aria-hidden="true" />{:else}<CircleX size={14} class="shrink-0 text-bad" aria-hidden="true" />{/if}
                  <span class="num">{c.check_id}</span>
                  {#if failedRule}<span class="chip !border-bad/30 !text-bad">first failed rule</span>{/if}
                  {#if !c.required}<span class="chip">optional</span>{/if}
                </p>
                <p class="num mt-1 break-all text-[12px] text-muted">{c.rule}{c.path ? ` · ${c.path}` : ''} · expected {show(c.expected)}{c.rule === 'json_object' ? '' : ` · got ${c.missing ? 'missing' : show(c.actual)}`}</p>
              </li>
            {/each}
          </ul>
        {:else}
          <p class="rounded-xl border border-bad/40 bg-bad-soft px-3 py-2 text-[13px] text-bad">No answer was received, so no check could run ({turn.failed_check}).</p>
        {/if}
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
          <p class="mt-1 text-muted">Only the first completed {pair.first_only} workflows. Only the second completed {pair.second_only}. {pair.holm_p < 0.05 ? 'A difference was detected on these workflows.' : 'Insufficient evidence of a difference.'}</p>
          {#if pair.disagreements.length}
            <ul class="mt-2 grid gap-1 text-[13px]">
              {#each pair.disagreements as d}
                <li class="flex flex-wrap gap-x-3"><span class="num font-medium">{d.workflow_id}</span>
                  <span class={d.first.passed ? 'text-good' : 'text-bad'}>{name(pair.first)}: {d.first.passed ? 'completed' : 'failed at ' + d.first.first_failed_turn}</span>
                  <span class={d.second.passed ? 'text-good' : 'text-bad'}>{name(pair.second)}: {d.second.passed ? 'completed' : 'failed at ' + d.second.first_failed_turn}</span></li>
              {/each}
            </ul>
          {/if}
        </div>
      {/each}
    </div>
  </details>
{/if}

<details class="card group/rc mb-7 px-5">
  <summary class="flex min-h-12 items-center gap-2 text-sm font-semibold"><ChevronDown size={14} class="text-faint transition-transform group-open/rc:rotate-180" aria-hidden="true" />Run details and provenance</summary>
  <dl class="grid gap-x-6 gap-y-3 pb-5 text-[13px] sm:grid-cols-2">
    <div><dt class="text-[11.5px] text-faint">Workflow set</dt><dd>{meta.set_id} · {meta.set_version} · frozen {meta.frozen_on}</dd></div>
    <div><dt class="text-[11.5px] text-faint">Set SHA-256</dt><dd class="num break-all">{meta.set_sha256}</dd></div>
    <div><dt class="text-[11.5px] text-faint">System prompt SHA-256</dt><dd class="num break-all">{meta.system_sha256}</dd></div>
    <div><dt class="text-[11.5px] text-faint">Settings for every model and turn</dt><dd class="num">{Object.entries(runs[0]?.settings ?? {}).map(([k, v]) => k + ' ' + v).join(' · ')}</dd></div>
    <div><dt class="text-[11.5px] text-faint">Memory budget per model</dt><dd class="num">{runs[0]?.memory_budget ? `${runs[0].memory_budget.turns} turns · ${runs[0].memory_budget.characters} chars · ${runs[0].memory_budget.tokens} tokens` : 'Unavailable'}</dd></div>
    {#each config.models ?? [] as m}
      <div><dt class="text-[11.5px] text-faint">{name(m.id)}</dt><dd class="num break-all">{[m.parameters, m.quantization].filter(Boolean).join(' · ')}{m.digest ? ' · digest ' + m.digest.slice(0, 12) + '…' : ' · digest unavailable'}</dd></div>
    {/each}
    <div><dt class="text-[11.5px] text-faint">Machine</dt><dd>{[config.machine?.processor, config.machine?.architecture, config.machine?.memory_gb && config.machine.memory_gb + ' GB', config.machine?.os].filter(Boolean).join(' · ') || 'Unavailable'}</dd></div>
    <div><dt class="text-[11.5px] text-faint">Ollama</dt><dd class="num">{config.ollama_version ?? 'Unavailable'}</dd></div>
  </dl>
</details>

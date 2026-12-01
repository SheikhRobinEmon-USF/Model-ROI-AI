<script lang="ts">
  import { ArrowRight, CircleAlert, ExternalLink, Gauge, Layers, Lock, RefreshCw, ShieldCheck, SlidersHorizontal } from '@lucide/svelte'
  import { fly } from 'svelte/transition'
  import { FROZEN, MAX_MODELS, studio, type Suite } from '../lib/studio.svelte'
  import { words } from '../lib/format'
  import { rise } from '../lib/motion'
  import ModeSwitch from './ModeSwitch.svelte'
  import RoutingNote from './RoutingNote.svelte'

  const categories = $derived(studio.suite === 'analytical' ? ['math', 'coding', 'case_study'] : ['structured_extraction', 'hospital_finance_qa', 'instruction_following_classification'])
  const total = $derived(studio.countValid ? studio.count * studio.selected.length : 0)
  const info = $derived(studio.frozenInfo)
  const limit = $derived(studio.frozen ? 2 : MAX_MODELS)
  $effect(() => { if (studio.frozen && !studio.frozenInfo) void studio.loadFrozenInfo() })
</script>

<div class="grid items-start gap-5 lg:grid-cols-[minmax(0,1.5fr)_minmax(19rem,1fr)]">
  <fieldset class="grid min-w-0 gap-5" disabled={!!studio.busy}>
    <section class="card p-5 sm:p-6" in:fly={rise()}>
      <h2 class="mb-4 flex items-center gap-2 text-lg font-semibold"><Layers size={17} class="text-accent-text" aria-hidden="true" />Workload</h2>
      <div class="grid gap-4 sm:grid-cols-2">
        <div><label class="label" for="suite">Evaluation set</label>
          <select id="suite" class="field" value={studio.suite} onchange={(e) => studio.chooseSuite(e.currentTarget.value as Suite)}>
            <option value="analytical">Analytical challenges</option><option value="standard">Built-in graded cases</option>
            <option value={FROZEN}>Hospital Ops (frozen, 30 cases)</option></select></div>
        <div><label class="label" for="category">Task category</label>
          {#if studio.frozen}
            <select id="category" class="field" disabled aria-describedby="locked-note"><option>All three task slices (locked)</option></select>
          {:else}
            <select id="category" class="field" bind:value={studio.category}>
              <option value="all">All categories</option>{#each categories as c}<option value={c}>{words(c).replace(/^./, (l) => l.toUpperCase())}</option>{/each}</select>
          {/if}</div>
        {#if studio.frozen}
          <div class="sm:col-span-2"><label class="label" for="cases">Cases per model</label>
            <input id="cases" class="field num" value="30 (locked)" disabled aria-describedby="locked-note" /></div>
        {:else}
        <div class="sm:col-span-2">
          <div class="flex items-baseline justify-between"><label class="label" for="cases">Cases per model</label><span class="text-xs text-faint">1 – {studio.maxCases}</span></div>
          <div class="flex items-center gap-3">
            <input class="h-1.5 min-w-0 flex-1 accent-(--accent-text)" type="range" min="1" max={studio.maxCases} bind:value={studio.count} aria-label="Cases per model slider" />
            <input id="cases" class="field num !w-20 text-center" type="number" min="1" max={studio.maxCases} bind:value={studio.count} aria-invalid={!studio.countValid} />
          </div>
        </div>
        {/if}
      </div>
      {#if studio.frozen}
        <p id="locked-note" class="mt-4 flex gap-2 text-[13px] text-muted"><Lock size={15} class="mt-0.5 shrink-0 text-faint" aria-hidden="true" />This suite is frozen: every run uses the same 30 cases in the same order, so results stay comparable. Category and count cannot change it.</p>
      {:else}
        <p class="mt-4 flex gap-2 text-[13px] text-muted"><Gauge size={15} class="mt-0.5 shrink-0 text-faint" aria-hidden="true" />Each model receives identical cases. Outputs are checked against the same expected answers.</p>
      {/if}
    </section>

    {#if studio.frozen}
      <section class="frozen-suite card p-5 sm:p-6" aria-label="Frozen suite" in:fly={rise(60)}>
        <h2 class="flex items-center gap-2 text-lg font-semibold"><ShieldCheck size={17} class="text-accent-text" aria-hidden="true" />Frozen suite</h2>
        {#if !info}
          <p class="mt-2 flex items-center gap-2 text-sm text-muted" role="status"><i class="spinner" aria-hidden="true"></i>Checking the frozen suite…</p>
        {:else if !info.ok}
          <p class="mt-3 flex gap-2 rounded-xl bg-bad-soft px-3 py-2.5 text-[13px] text-bad" role="alert"><CircleAlert size={15} class="mt-0.5 shrink-0" aria-hidden="true" />{info.error}</p>
        {:else}
          <p class="mt-1 text-[13px] text-muted">{info.evidence_label}. Integrity verified: the cases match their frozen hash.</p>
          <dl class="mt-4 grid gap-x-5 gap-y-3 text-[13px] sm:grid-cols-2">
            <div><dt class="text-[11.5px] text-faint">Cases</dt><dd>{#each Object.entries(info.task_slices) as [label, n], i}{i ? ' · ' : ''}<span class="num">{n}</span> {label.toLowerCase()}{/each}</dd></div>
            <div><dt class="text-[11.5px] text-faint">Grading</dt><dd>Exact match ({info.grader.version}) · no judge model</dd></div>
            <div><dt class="text-[11.5px] text-faint">Dataset SHA-256</dt><dd class="num truncate" title={info.dataset_sha256}>{info.dataset_sha256.slice(0, 16)}…</dd></div>
            <div><dt class="text-[11.5px] text-faint">Hospital Ops source</dt><dd><a class="num inline-flex items-center gap-1 underline decoration-line-strong underline-offset-2 hover:text-accent-text" href={info.source_repository + '/tree/' + info.source_commit} target="_blank" rel="noreferrer">{info.source_commit.slice(0, 12)}<ExternalLink size={11} aria-hidden="true" /></a> · frozen {info.frozen_on}</dd></div>
            <div><dt class="text-[11.5px] text-faint">Model settings (both models)</dt><dd class="num">temperature {info.options.temperature} · seed {info.options.seed} · JSON schema output</dd></div>
            <div><dt class="text-[11.5px] text-faint">Release holdout</dt><dd>Separate gate, still <strong>{info.holdout_status}</strong></dd></div>
          </dl>
          <details class="group/l mt-4 rounded-xl border border-line px-3">
            <summary class="flex min-h-10 items-center text-[13px] font-medium text-muted hover:text-text">What this suite can and cannot show</summary>
            <ul class="grid list-disc gap-1.5 pb-3 pl-5 text-[13px] text-muted">{#each info.limits as item}<li>{item}</li>{/each}</ul>
          </details>
        {/if}
      </section>
    {:else}
    <section class="card p-5 sm:p-6" in:fly={rise(60)}>
      <h2 class="flex items-center gap-2 text-lg font-semibold"><SlidersHorizontal size={17} class="text-accent-text" aria-hidden="true" />Ranking thresholds</h2>
      <p class="mb-4 mt-1 text-[13px] text-muted">A model must clear every threshold before it is ranked.</p>
      <div class="grid items-end gap-4 sm:grid-cols-3">
        <label><span class="label">Minimum task success (%)</span><input class="field num" type="number" min="0" max="100" step="1" bind:value={studio.minSuccess} aria-invalid={studio.gateProblem.startsWith("Minimum task")} /></label>
        <label><span class="label">Minimum schema compliance (%)</span><input class="field num" type="number" min="0" max="100" step="1" bind:value={studio.minSchema} aria-invalid={studio.gateProblem.startsWith("Minimum schema")} /></label>
        <label><span class="label">Maximum p95 time (s, optional)</span><input class="field num" type="number" min="0.01" step="any" placeholder="No limit" bind:value={studio.maxLatency} aria-invalid={studio.gateProblem.startsWith("Maximum")} /></label>
      </div>
      {#if studio.gateProblem}<p class="mt-3 text-[13px] text-bad" role="alert">{studio.gateProblem}</p>{/if}
    </section>
    {/if}
  </fieldset>

  <aside class="card p-5 sm:p-6 lg:sticky lg:top-0" in:fly={rise(120)}>
    <div class="mb-3 flex items-baseline justify-between"><h2 class="text-lg font-semibold">Models</h2><span class="num text-xs text-faint">{studio.selected.length}/{limit}</span></div>
    <div class="mb-3 flex flex-wrap items-center gap-2"><ModeSwitch localOnly={studio.frozen} /></div>
    {#if studio.frozen}<p class="mb-2 text-[12.5px] text-muted">Compare exactly two installed local models. Suggested: Qwen3 4B and Gemma 4 E4B.</p>{/if}
    <RoutingNote />
    <div class="mt-3 grid gap-2">
      {#each studio.visibleModels as m (m.id)}
        {@const on = studio.selected.includes(m.id)}
        <label class="model hue-{studio.hue(m.id)} flex items-center gap-3 rounded-xl border px-3 py-2.5 transition-colors has-disabled:opacity-55 {on ? 'border-(--hue) bg-accent-soft' : 'border-line hover:border-line-strong'}">
          <i class="dot" aria-hidden="true"></i>
          <span class="min-w-0 flex-1"><span class="block truncate text-sm font-medium">{m.label ?? m.name}</span>
            <code class="num block truncate text-[11.5px] text-faint">{m.installed ? m.id.replace(/^ollama\//, '') : m.provider ? 'Configure ' + m.provider + ' credentials' : 'ollama pull ' + m.id}</code></span>
          <input class="check" type="checkbox" value={m.id} bind:group={studio.selected} disabled={!!studio.busy || !m.installed || (studio.selected.length >= limit && !on)} />
        </label>
      {:else}
        <p class="rounded-xl border border-dashed border-line-strong px-3 py-4 text-[13px] text-muted">{studio.loaded ? (studio.mode === 'local' ? 'No local models found. Open Ollama, then refresh.' : 'No hosted providers are configured.') : 'Checking models…'}</p>
      {/each}
    </div>
    <button class="btn btn-ghost btn-sm mt-2" disabled={!!studio.busy} onclick={studio.refresh}><RefreshCw size={13} aria-hidden="true" />Refresh model status</button>
    <div class="mt-4 border-t border-line pt-4">
      <button class="btn btn-primary h-12 w-full text-[15px]" disabled={!!studio.busy || !studio.selected.length || !studio.countValid || (studio.frozen ? !!studio.frozenProblem : !!studio.gateProblem)} onclick={studio.execute}>Run benchmark<ArrowRight size={16} aria-hidden="true" /></button>
      {#if studio.frozen && studio.frozenProblem}<p class="mt-2.5 text-center text-xs text-warn" role="status">{studio.frozenProblem}</p>{/if}
      <p class="mt-2.5 text-center text-xs text-faint">{#if total}<span class="num">{studio.count} × {studio.selected.length} = {total}</span> generations · {/if}Runs sequentially · {studio.mode === 'local' ? 'Ollama' : 'provider APIs'}</p>
    </div>
  </aside>
</div>

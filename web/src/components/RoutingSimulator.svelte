<script lang="ts">
  import { ChevronDown, CircleAlert, Download, Route, ShieldAlert } from '@lucide/svelte'
  import { api, post, studio } from '../lib/studio.svelte'
  import { percent, seconds } from '../lib/format'

  let { report }: { report: any } = $props()

  const SLICES: Record<string, string> = { hospital_ops_value_unit: 'Value and unit checks', hospital_ops_peer_trend: 'Peer and trend interpretation',
    hospital_ops_missing_scope: 'Missing data and scope' }
  const label = (key: string) => SLICES[key] ?? key.replaceAll('_', ' ').replace(/^./, (c) => c.toUpperCase())
  const STATUS: Record<string, string> = { qualified: 'Qualified', provisional: 'Provisional', below_requirement: 'Below requirement',
    insufficient_evidence: 'Not certified', insufficient_cases: 'Too few cases', no_evidence: 'No results', cost_unknown: 'Price unknown',
    latency_above_limit: 'Too slow' }
  const usd = (v: number | null | undefined, digits = 2) => (v == null ? '—' : '$' + v.toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits }))
  const perTask = (v: number | null | undefined) => (v == null ? '—' : v === 0 ? '$0' : v < 0.01 ? '$' + v.toPrecision(2) : usd(v, 4))

  let setup = $state<any>(null), problem = $state(''), result = $state<any>(null), working = $state(false)
  let categories = $state<Record<string, { tier: 'high' | 'standard'; monthly_requests: number }>>({})
  let tiers = $state<Record<string, any>>({})
  // Per 1,000 requests in the form; the API takes per request. Empty means unknown.
  let prices = $state<Record<string, number | null>>({})
  let open = $state('')
  let timer: ReturnType<typeof setTimeout> | undefined
  let loadedFor = ''
  // Only the newest request may update the screen, even if an older one answers later.
  let latest = 0

  $effect(() => {
    const id = report?.run_id
    if (!id || id === loadedFor) return
    loadedFor = id
    setup = null; result = null; problem = ''
    api('routing/' + id).then((value) => {
      setup = value
      categories = Object.fromEntries(value.categories.map((c: string) => [c, { tier: 'standard', monthly_requests: 1000 }]))
      tiers = JSON.parse(JSON.stringify(value.default_tiers))
      prices = Object.fromEntries(value.models.map((m: string) => [m, value.default_prices[m] == null ? null : value.default_prices[m] * 1000]))
    }).catch((e) => { problem = e instanceof Error ? e.message : String(e) })
  })

  const payload = $derived(setup ? {
    run_id: setup.run_id,
    // A cleared volume means no requests rather than an error.
    categories: Object.fromEntries(Object.entries(categories).map(([k, c]) => [k, { ...c, monthly_requests: Number.isFinite(c.monthly_requests) ? Math.max(0, Math.round(c.monthly_requests)) : 0 }])),
    tiers: Object.fromEntries(Object.entries(tiers).map(([k, t]: [string, any]) => [k, { ...t, max_p95_ms: t.max_p95_ms || null }])),
    prices: Object.fromEntries(Object.entries(prices).map(([m, v]) => [m, typeof v === 'number' && Number.isFinite(v) ? v / 1000 : null])),
  } : null)

  $effect(() => {
    const body = payload
    if (!body) return
    const text = JSON.stringify(body)
    clearTimeout(timer)
    timer = setTimeout(async () => {
      const ticket = ++latest
      working = true
      try {
        const value = await api('routing/simulate', post(JSON.parse(text)))
        if (ticket === latest) { result = value; problem = '' }
      } catch (e) { if (ticket === latest) problem = e instanceof Error ? e.message : String(e) }
      finally { if (ticket === latest) working = false }
    }, 250)
  })

  function exportJson() {
    const url = URL.createObjectURL(new Blob([JSON.stringify(result, null, 2)], { type: 'application/json' }))
    const link = document.createElement('a')
    link.href = url; link.download = 'modelroi-routing-' + report.run_id + '.json'; link.click()
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
  const name = (id: string) => studio.name(id)
  const single = $derived(result?.single_model)
  const best = $derived(single?.model ? single.options.find((o: any) => o.model === single.model) : null)
</script>

<section class="routing card mb-8 p-5 sm:p-6" aria-label="Routing simulator">
  <div class="mb-1 flex flex-wrap items-center gap-2">
    <h2 class="mr-auto flex items-center gap-2 text-lg font-semibold"><Route size={17} class="text-accent-text" aria-hidden="true" />Routing simulator</h2>
    {#if working}<i class="spinner" aria-hidden="true"></i>{/if}
    <button class="btn btn-sm" disabled={!result} onclick={exportJson}><Download size={14} aria-hidden="true" />Export routing JSON</button>
  </div>
  <p class="mb-4 max-w-[78ch] text-[13.5px] text-muted">Send each task category to the cheapest model that meets its requirement on this run's measured cases, instead of one model for everything. A model below the bar is never chosen because it is cheaper.</p>

  {#if problem && !setup}
    <p class="flex gap-2 rounded-xl bg-bad-soft px-3 py-2.5 text-[13px] text-bad" role="alert"><CircleAlert size={15} class="mt-0.5 shrink-0" aria-hidden="true" />{problem}</p>
  {:else if !setup}
    <p class="flex items-center gap-2 text-sm text-muted" role="status"><i class="spinner" aria-hidden="true"></i>Loading this run's categories…</p>
  {:else}
    <div class="grid gap-5 lg:grid-cols-[minmax(0,1.25fr)_minmax(0,1fr)]">
      <fieldset class="min-w-0">
        <legend class="eyebrow mb-2">Workload</legend>
        <div class="grid gap-2">
          {#each setup.categories as c}
            <div class="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 rounded-xl border border-line px-3 py-2.5 sm:grid-cols-[minmax(0,1fr)_auto_7.5rem]">
              <p class="min-w-0"><span class="block truncate text-[13.5px] font-medium">{label(c)}</span><span class="num block text-[11.5px] text-faint">{setup.cases[c]} cases per model</span></p>
              <div class="inline-flex rounded-lg border border-line bg-sunken p-0.5" role="group" aria-label="Risk tier for {label(c)}">
                {#each ['standard', 'high'] as const as t}
                  <button type="button" class="h-7 rounded-md px-2.5 text-[12px] font-medium text-muted aria-pressed:bg-raised aria-pressed:text-text aria-pressed:shadow-card" aria-pressed={categories[c].tier === t} onclick={() => (categories[c].tier = t)}>{t === 'high' ? 'High risk' : 'Standard'}</button>
                {/each}
              </div>
              <label class="col-span-2 flex items-center gap-2 text-[12px] text-muted sm:col-span-1"><span class="sm:sr-only">Monthly requests</span>
                <input class="field num !min-h-8 !py-1 text-right text-[13px]" type="number" min="0" step="100" aria-label="Monthly requests for {label(c)}" bind:value={categories[c].monthly_requests} /></label>
            </div>
          {/each}
        </div>
      </fieldset>
      <div class="grid min-w-0 gap-4">
        <fieldset>
          <legend class="eyebrow mb-2">Requirements</legend>
          <div class="grid gap-2 sm:grid-cols-2 lg:grid-cols-1 xl:grid-cols-2">
            {#each ['high', 'standard'] as const as t}
              <div class="rounded-xl border border-line p-3">
                <p class="mb-2 text-[13px] font-semibold">{t === 'high' ? 'High risk' : 'Standard'}</p>
                <div class="grid grid-cols-2 gap-2 text-[12px]">
                  <label><span class="label !text-[11.5px]">Min success (%)</span><input class="field num !min-h-8 !py-1 text-[13px]" type="number" min="0" max="100" step="1" aria-label="{t} minimum success"
                    value={Math.round(tiers[t].min_success * 100)} oninput={(e) => (tiers[t].min_success = Math.min(100, Math.max(0, Number(e.currentTarget.value) || 0)) / 100)} /></label>
                  <label><span class="label !text-[11.5px]">Min cases</span><input class="field num !min-h-8 !py-1 text-[13px]" type="number" min="1" step="1" aria-label="{t} minimum cases" bind:value={tiers[t].min_cases} /></label>
                  <label class="col-span-2"><span class="label !text-[11.5px]">Evidence</span>
                    <select class="field !min-h-8 !py-1 text-[13px]" aria-label="{t} evidence basis" bind:value={tiers[t].basis}>
                      <option value="certified">Certified (Wilson bound)</option><option value="exploratory">Exploratory (observed)</option></select></label>
                  <label class="col-span-2"><span class="label !text-[11.5px]">Max p95 (seconds, optional)</span><input class="field num !min-h-8 !py-1 text-[13px]" type="number" min="0" step="0.1" placeholder="No limit" aria-label="{t} maximum p95 seconds"
                    value={tiers[t].max_p95_ms ? tiers[t].max_p95_ms / 1000 : ''} oninput={(e) => { const v = Number(e.currentTarget.value); tiers[t].max_p95_ms = v > 0 ? v * 1000 : null }} /></label>
                </div>
              </div>
            {/each}
          </div>
        </fieldset>
        <fieldset>
          <legend class="eyebrow mb-2">Price per 1,000 requests (USD, hypothetical)</legend>
          <div class="grid gap-2">
            {#each setup.models as m, i}
              <label class="hue-{studio.hue(m, i)} flex items-center gap-2 rounded-xl border border-line px-3 py-2 text-[13px]"><i class="dot" aria-hidden="true"></i><span class="min-w-0 flex-1 truncate">{name(m)}</span>
                <input class="field num !min-h-8 !w-24 !py-1 text-right text-[13px]" type="number" min="0" step="0.01" placeholder="Unknown" aria-label="Price per 1,000 requests for {name(m)}" bind:value={prices[m]} /></label>
            {/each}
          </div>
          <p class="mt-1.5 text-[11.5px] text-faint">Local models start at $0 in provider fees; hardware and electricity are not included. Leave a price empty if unknown: that model cannot be routed to.</p>
        </fieldset>
      </div>
    </div>

    {#if problem}<p class="mt-4 flex gap-2 rounded-xl bg-bad-soft px-3 py-2.5 text-[13px] text-bad" role="alert"><CircleAlert size={15} class="mt-0.5 shrink-0" aria-hidden="true" />{problem}</p>{/if}

    {#if result}
      {@const r = result.routing}
      <div class="mt-6 grid gap-3 sm:grid-cols-2" aria-label="Strategy comparison">
        {#each [{ title: 'One model for everything', data: best, missing: single?.reason, model: single?.model }, { title: 'Risk-based routing', data: r, missing: null, model: null }] as s}
          <article class="rounded-2xl border p-4 {s.model === null && s.title === 'Risk-based routing' ? 'border-accent-text/40 bg-accent-soft' : 'border-line bg-sunken/40'}">
            <p class="text-[13px] font-semibold">{s.title}{#if s.model} · {name(s.model)}{/if}</p>
            {#if s.data}
              <p class="num mt-2 text-3xl font-semibold tracking-tight">{usd(s.data.monthly_cost)}<span class="text-sm font-normal text-faint"> / month</span></p>
              <dl class="mt-3 grid grid-cols-2 gap-x-3 gap-y-2 text-[12.5px]">
                <div><dt class="text-[11px] text-faint">Cost per successful task</dt><dd class="num font-medium">{perTask(s.data.cost_per_successful_task)}</dd></div>
                <div><dt class="text-[11px] text-faint">Expected successful tasks</dt><dd class="num font-medium">{Math.round(s.data.expected_successes).toLocaleString()}</dd></div>
                <div><dt class="text-[11px] text-faint">High-risk success</dt><dd class="num font-medium">{s.data.high_risk_success_rate == null ? 'No high-risk work' : percent(s.data.high_risk_success_rate, 1)}</dd></div>
                <div><dt class="text-[11px] text-faint">Requests with no qualifying model</dt><dd class="num font-medium {s.data.unrouted_requests ? 'text-bad' : ''}">{s.data.unrouted_requests.toLocaleString()}</dd></div>
              </dl>
            {:else}
              <p class="mt-2 flex gap-2 text-[13px] text-muted"><ShieldAlert size={15} class="mt-0.5 shrink-0 text-warn" aria-hidden="true" />{s.missing}</p>
            {/if}
          </article>
        {/each}
      </div>
      {#if r.unrouted_requests}
        <p class="mt-3 flex gap-2 rounded-xl border border-bad/40 bg-bad-soft px-3 py-2.5 text-[13px]" role="note"><ShieldAlert size={15} class="mt-0.5 shrink-0 text-bad" aria-hidden="true" />
          <span><strong class="num">{r.unrouted_requests.toLocaleString()}</strong> monthly requests have no qualifying model. They need human handling or more evidence; they are never sent to a cheaper model that missed the bar.</span></p>
      {/if}

      {#snippet why(c: any)}
        <button class="flex items-center gap-1.5 text-[12px] text-muted hover:text-text" aria-expanded={open === c.category} onclick={() => (open = open === c.category ? '' : c.category)}>
          <ChevronDown size={13} class="transition-transform {open === c.category ? 'rotate-180' : ''}" aria-hidden="true" />Why each model was or was not chosen</button>
        {#if open === c.category}
          <ul class="mt-2 grid gap-1.5" aria-label="Candidates for {label(c.category)}">
            {#each c.candidates as m}
              <li class="rounded-lg border px-3 py-2 text-[12.5px] {m.model === c.route ? 'border-accent-text/50' : 'border-line'}">
                <p class="flex flex-wrap items-center gap-2"><span class="font-medium">{name(m.model)}</span><span class="chip {m.eligible ? 'chip-accent' : '!text-bad'}">{STATUS[m.status] ?? m.status}</span>
                  {#if m.attempted}<span class="num text-faint">{m.passed}/{m.attempted} · Wilson low {percent(m.wilson_95[0], 1)} · {perTask(m.cost_per_success)} per success</span>{/if}</p>
                {#each [...m.reasons, ...m.notes] as reason}<p class="mt-1 text-muted">{reason}</p>{/each}
              </li>
            {/each}
          </ul>
        {/if}
      {/snippet}
      <ul class="routes-list mt-5 grid gap-2 sm:hidden" aria-label="Routes by category">
        {#each result.categories as c}
          {@const chosen = c.candidates.find((x: any) => x.model === c.route)}
          <li class="rounded-xl border border-line p-3 text-[13px]">
            <p class="font-medium">{label(c.category)}</p>
            <p class="text-[11.5px] {c.tier === 'high' ? 'text-warn' : 'text-faint'}">{c.tier === 'high' ? 'High risk' : 'Standard'} · {c.monthly_requests.toLocaleString()}/month</p>
            <p class="mt-2">{#if c.route}<span class="font-medium">{name(c.route)}</span> <span class="chip ml-1 {c.route_status === 'qualified' ? 'chip-accent' : '!text-warn'}">{STATUS[c.route_status]}</span>
              {:else}<span class="font-medium text-bad">No qualifying model</span>{/if}</p>
            {#if chosen}<p class="num mt-1 text-[12px] text-muted">{chosen.passed}/{chosen.attempted} · {percent(chosen.success_rate, 1)} · {perTask(chosen.cost_per_success)} per success · {usd(c.monthly_cost)}/month</p>{/if}
            <div class="mt-2">{@render why(c)}</div>
          </li>
        {/each}
      </ul>
      <div class="mt-5 hidden overflow-x-auto sm:block">
        <table class="w-full min-w-[40rem] text-left text-[13px]" aria-label="Routes by category">
          <thead><tr class="eyebrow border-b border-line [&>th]:px-2 [&>th]:pb-2 [&>th]:font-medium"><th>Category</th><th>Route</th><th>Measured success</th><th>Cost per success</th><th class="text-right">Monthly cost</th></tr></thead>
          <tbody>
            {#each result.categories as c}
              {@const chosen = c.candidates.find((x: any) => x.model === c.route)}
              <tr class="border-b border-line [&>td]:px-2 [&>td]:py-2.5 [&>td]:align-top">
                <td><span class="block font-medium">{label(c.category)}</span><span class="text-[11.5px] {c.tier === 'high' ? 'text-warn' : 'text-faint'}">{c.tier === 'high' ? 'High risk' : 'Standard'} · {c.monthly_requests.toLocaleString()}/month</span></td>
                <td>{#if c.route}<span class="font-medium">{name(c.route)}</span> <span class="chip ml-1 {c.route_status === 'qualified' ? 'chip-accent' : '!text-warn'}">{STATUS[c.route_status]}</span>
                  {:else}<span class="font-medium text-bad">No qualifying model</span>{/if}</td>
                <td class="num">{#if chosen}{chosen.passed}/{chosen.attempted} · {percent(chosen.success_rate, 1)}<span class="block text-[11.5px] text-faint">Wilson low {percent(chosen.wilson_95[0], 1)} · p50 {seconds(chosen.p50_ms)}</span>{:else}—{/if}</td>
                <td class="num">{chosen ? perTask(chosen.cost_per_success) : '—'}</td>
                <td class="num text-right">{usd(c.monthly_cost)}</td>
              </tr>
              <tr class="border-b border-line last:border-0"><td colspan="5" class="px-2 pb-2">{@render why(c)}</td></tr>
            {/each}
          </tbody>
        </table>
      </div>
      <p class="mt-3 text-[12px] text-faint">{result.statement} Expected successes assume this run's cases represent your traffic.</p>
    {/if}
  {/if}
</section>

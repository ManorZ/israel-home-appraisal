export const meta = {name: 'price-backtest', description: 'Leave-future-out valuation backtest: one fresh skill agent per target sale', phases: [{title: 'Value'}]}

// args = workflow_args.json written by `python3 -m backtest prepare`:
//   {parallel, runs: [{slug, config, rep, run_dir, output_path, prompt}]}
// Each agent writes its own estimate.json. Batches stay at <= args.parallel (default 3)
// because the GovMap Playwright venv is shared.
const runs = args.runs
const width = args.parallel || 3
const out = []
for (let i = 0; i < runs.length; i += width) {
  const batch = runs.slice(i, i + width)
  const texts = await parallel(batch.map(r => () =>
    agent(r.prompt, {label: r.slug + ':' + r.config + ':' + r.rep, phase: 'Value'})))
  batch.forEach((r, j) => {
    const t = texts[j]
    let last = null
    if (typeof t === 'string') {
      const lines = t.split('\n').map(s => s.trim()).filter(s => s.length > 0)
      last = lines.length ? lines[lines.length - 1] : null
    }
    out.push({run_dir: r.run_dir, final_line: last})
  })
}
return out

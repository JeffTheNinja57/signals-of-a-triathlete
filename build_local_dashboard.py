"""Builds garmin-web/: the dashboard as a static site (served by the nginx container in compose.yml, or any web server).

web/dashboard.html is the page body. This script wraps it with theme tokens, d3 and a small data loader, and copies
the datasets it reads into garmin-web/data/.

Usage: python3 -I build_local_dashboard.py [--data DIR]
DIR holds the datasets (out/*.json, coach_notes.json, garmin_connect/{days,sessions}/*.json). It defaults to
training_data/, which is git-ignored. The made-up athlete lives in sample/data/: see sample/make_sample_data.py.
"""
import argparse, json, os, shutil

HERE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(HERE, "garmin-web")
PAGE = os.path.join(HERE, "web", "dashboard.html")
DATASETS = [
    "sessions", "zones", "zone_limits", "gear",                                                   # training log
    "garmin_daily", "g_days", "g_read", "g_trends", "g_weekday",                                  # recovery and trends
    "g_sessions", "g_review", "g_trace", "g_week", "garmin_coach", "coach_notes",                 # sessions, the week, notes
    "targets", "goal", "course", "race", "race_phases", "race_calc", "race_summary",              # the goal race
    "g_live", "g_live_inputs", "g_live_bricks", "g_live_rides", "g_live_hist",                   # "if raced today"
    "perf_runs", "perf_rides", "perf_meta", "g_vo2", "g_race", "g_scores", "g_thr", "g_weight", "g_lt", "g_endu", "g_curve",
    "strength", "strength_sessions", "pbs", "pb_timeline", "pb_years", "pr_sessions",             # strength and records
]

THEME = r"""
:root {
  --font-anthropic-sans: -apple-system, BlinkMacSystemFont, "Inter", "Segoe UI", Roboto, sans-serif;
  --font-anthropic-serif: "Iowan Old Style", "Charter", Georgia, serif;
  --color-bg: #f7f7f5; --color-panel: #ffffff; --color-fg: #1f1f1d; --color-fg-muted: #6b6a66; --color-border-line: #e4e2dc;
  --color-ok: #2f7d4f; --color-warn: #a86a12; --color-bad: #b3261e;
  --cds-chart-1: #2f6fdf; --cds-chart-2: #d9822b; --cds-chart-3: #2e9e73; --cds-chart-4: #c2416b;
  --cds-chart-5: #7a5cd6; --cds-chart-6: #8a7a2e; --cds-chart-7: #2a9bb0; --cds-chart-8: #6b6a66;
  --cds-chart-muted: #b9b6ae; --cds-chart-grid: #ecebe6; --cds-chart-axis: #c9c6be; --cds-chart-reference: #8f8b82;
  --cds-surface-popover: #ffffff; --cds-border: #dedbd3; --cds-shadow-popover: 0 6px 24px rgba(0,0,0,.12); --cds-text-secondary: #6b6a66;
  --cds-radius: 10px; --cds-pad-xs: 4px; --cds-pad-sm: 8px; --cds-pad-md: 12px; --cds-pad-lg: 16px; --cds-pad-xl: 24px;
  --cds-gap-xs: 4px; --cds-gap-sm: 8px; --cds-gap-md: 14px; --cds-gap-lg: 22px; --cds-gap-xl: 32px;
  --cds-font-size-caption: 12px; --cds-font-size-body: 14px; --cds-font-size-heading: 16px; --cds-font-size-title: 28px;
  --cds-font-weight-medium: 600; --cds-dur-slow: 300ms; --cds-ease-out: cubic-bezier(.2,.8,.2,1);
  color-scheme: light;
}
html, body { margin: 0; background: var(--color-bg); color: var(--color-fg); font-family: var(--font-anthropic-sans); }
#dash-root { padding: 0; }
.dash-skeleton { background: linear-gradient(90deg, var(--color-border-line), transparent); border-radius: 6px; min-height: 1em; }
"""

SHIM = r"""
// The page's small data layer (`dash`): datasets come from ./data/*.json.
(() => {
  const state = {}, calcs = {}, loaders = {}, subs = [];
  const colors = Array.from({ length: 8 }, (_, i) => `var(--cds-chart-${i + 1})`);
  const ok = (data) => ({ status: 'ok', data, columns: Array.isArray(data) && data[0] ? Object.keys(data[0]) : [], meta: [], refreshing: false });
  const get = (id) => {
    if (state[id]) return state[id];
    if (calcs[id]) {
      const ins = calcs[id].inputs.map(get);
      if (!ins.every((d) => d.status === 'ok')) return { status: 'loading', data: [] };
      try { state[id] = ok(calcs[id].fn(...ins.map((d) => d.data))); } catch (e) { console.error(id, e); state[id] = { status: 'error', data: [], message: String(e) }; }
      return state[id];
    }
    return { status: 'loading', data: [] };
  };
  let raf = 0;
  const notify = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => subs.forEach((fn) => { try { fn(); } catch (e) { console.error(e); } })); };
  window.dash = {
    colors,
    data: get,
    onData: (fn) => { subs.push(fn); try { fn(); } catch (e) { console.error(e); } },
    calc: (id, spec) => { calcs[id] = spec; },
    loader: (id, spec) => { loaders[id] = spec; },
    refresh: () => {}, params: () => ({}), setParams: () => {}, resetParams: () => {},
    setLink: (name) => { try { history.replaceState(null, '', '#' + name); } catch (e) {} },
  };
  window.addEventListener('resize', notify);
  window.__loadDatasets = async (ids) => {
    await Promise.all(ids.map(async (id) => {
      try {
        const r = await fetch(`data/${id}.json?v=${Date.now()}`);
        if (!r.ok) throw new Error(r.status);
        let d = await r.json();
        if (loaders[id]) d = await loaders[id].fn({ answer: d, args: {}, call: async () => { throw new Error('offline'); }, read: {} });
        state[id] = ok(Array.isArray(d) ? d : d.rows || d.data || d);
      } catch (e) { state[id] = { status: 'missing', data: [], message: String(e) }; }
    }));
    Object.keys(calcs).forEach((k) => delete state[k]);
    notify();
  };
})();
"""


def main():
    parser = argparse.ArgumentParser(description="Build the dashboard into garmin-web/.")
    parser.add_argument("--data", default=os.path.join(HERE, "training_data"), help="folder holding the datasets")
    data = os.path.abspath(parser.parse_args().data)
    if not os.path.isdir(data):
        raise SystemExit(f"No data folder at {data}. For the made-up athlete: python3 -I sample/make_sample_data.py")
    shutil.rmtree(os.path.join(WEB, "data"), ignore_errors=True)   # a build never mixes two data folders
    os.makedirs(os.path.join(WEB, "data"))
    copied = []
    for name in DATASETS:
        source = os.path.join(data, "out", name + ".json")
        if not os.path.exists(source):                        # hand-written datasets (coach_notes) sit beside out/, not in it
            source = os.path.join(data, name + ".json")
        if os.path.exists(source):
            shutil.copy(source, os.path.join(WEB, "data", name + ".json"))
            copied.append(name)
    for sub in ("days", "sessions"):                          # per-day curves and per-session traces, loaded one file at a time
        source = os.path.join(data, "garmin_connect", sub)
        if os.path.isdir(source):
            shutil.copytree(source, os.path.join(WEB, "data", sub))
    status = os.path.join(data, "garmin_status.json")
    built = ""
    if os.path.exists(status):
        with open(status, encoding="utf-8") as handle:
            built = json.load(handle).get("checked_at", "")
    checked = built[:16].replace("T", " ") + " UTC" if built else ""
    with open(PAGE, encoding="utf-8") as handle:
        body = handle.read()
    page = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Signals of a Triathlete</title>
<style>{THEME}</style>
<script src="https://cdnjs.cloudflare.com/ajax/libs/d3/7.9.0/d3.min.js" integrity="sha384-CjloA8y00+1SDAUkjs099PVfnY2KmDC2BZnws9kh8D/lX1s46w6EPhpXdqMfjK6i" crossorigin="anonymous"></script>
<script>{SHIM}</script>
<script>window.SG_LOCAL = {{ checked: {json.dumps(checked)} }};</script>
</head><body><div id="dash-root">
{body}
</div>
<script>window.__loadDatasets({json.dumps(DATASETS)});</script>
</body></html>"""
    with open(os.path.join(WEB, "index.html"), "w", encoding="utf-8") as handle:
        handle.write(page)
    missing = [name for name in DATASETS if name not in copied]
    print(json.dumps({"state": "ok", "path": os.path.join(WEB, "index.html"), "datasets": len(copied), "missing": missing}))


if __name__ == "__main__":
    main()

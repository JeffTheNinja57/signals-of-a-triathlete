# Signals of a Triathlete

A training dashboard that puts my Garmin data on one site, built while training for a half-distance triathlon. I built it with Claude Code. I wanted all the graphs in one place, and the apps I tried were not enough for me.

This public copy runs on a made-up athlete. Every number you see in it is generated.

![The overview page, showing the made-up athlete](docs/overview.png)

## What is in it

Seven pages (Overview, Training, Fitness, Recovery, Race, Coach notes, Records) and a page for each recorded session.

- **The page** is one file, `web/dashboard.html`: React 18, MUI 5 and htm with d3 charts, with no build step for the JavaScript.
- **`build_local_dashboard.py`** wraps the page with its theme and a small data loader, and copies the datasets into `garmin-web/` as a static site.
- **`sample/make_sample_data.py`** generates the made-up athlete: about fourteen months of sessions, daily recovery numbers, per-second traces and race estimates. The same seed and end date give the same files.
- **Garmin import scripts** download your own data into the git-ignored `training_data/` folder.
- **`analysis_trends.py`** computes each metric's usual range and weekly rate of change (a Theil-Sen slope with a block-bootstrap interval).
- **Coach notes** are written by Claude from a short digest of recent training and recovery, with a check on what it changed.

## What is not in it

The code that turns the raw Garmin files into most of the dashboard's datasets is not in this copy, and that includes the race-time estimate. Here those datasets come from the sample generator, so the race numbers show how the page presents an estimate, not how one is calculated. The trend datasets are the exception: `analysis_trends.py` computes them from the generated daily values.

## Run it

You need Python 3.9 or newer. The scripts that build the sample site use only the standard library. The page loads its JavaScript libraries from public CDNs, so the browser needs an internet connection.

```bash
python3 -I sample/make_sample_data.py
```

```bash
python3 -I build_local_dashboard.py --data sample/data
```

```bash
docker compose up -d
```

Then open http://localhost:8092. The container only accepts connections from your own computer.

Without Docker, serve the built folder instead:

```bash
python3 -m http.server 8092 --bind 127.0.0.1 --directory garmin-web
```

`--end YYYY-MM-DD` and `--seed N` on the generator give you a different "today" or a different athlete.

## Tests

```bash
python3 -I test_sample_data.py
```

```bash
python3 -I test_coach_notes.py
```

```bash
python3 -I test_analysis_trends.py
```

## Garmin import

These read your own account and write only to `training_data/`. Login tokens are kept outside the repository, in your home folder. Each script explains its options at the top of the file.

| Script | What it downloads | How it signs in |
| --- | --- | --- |
| `garmin_ingest.py` | activities and daily health data | your own Garmin Personal API key, from `GARMIN_API_KEY` or the macOS Keychain |
| `garmin_coach_week.py` | the next seven days of Garmin Coach workouts | your Garmin account, through `garminconnect` |
| `garmin_days.py` | per-session traces and intraday curves | the saved `garminconnect` login |
| `garmin_metrics.py` | VO2 max, thresholds, race predictions and scores | the saved `garminconnect` login |

The last three use the unofficial [`garminconnect`](https://pypi.org/project/garminconnect/) library, which needs a newer Python than the rest (see its page):

```bash
pip install garminconnect curl_cffi
```

Run `garmin_coach_week.py` first, because it is the one that signs you in.

## Coach notes

`sh coach_notes_run.sh` runs [Claude Code](https://claude.com/claude-code) without a chat window, on your own login. It needs your own datasets in `training_data/` and a dashboard built from them.

- It sends Claude a digest of your recent training and recovery data, so that data leaves your computer.
- The only file Claude is allowed to change is `training_data/coach_notes.json`.
- Afterwards, `coach_notes.py check` puts the previous notes back if a finished week or block changed, or if the file can no longer be read. The check also runs when Claude stops with an error.

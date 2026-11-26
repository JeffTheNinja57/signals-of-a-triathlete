#!/bin/sh
# Claude (headless, on your own Claude login) updates the coach notes from a compact digest of your data.
# The only file it is allowed to change is training_data/coach_notes.json. Afterwards coach_notes.py check puts the
# previous notes back if a finished week or block changed, or if the file can no longer be read.
# Usage, after a build from training_data/:  sh coach_notes_run.sh
cd "$(dirname "$0")" || exit 1
log=training_data/coach_notes_last_run.txt

python3 -I coach_notes.py snapshot || exit 1      # also creates training_data/ and an empty notes file on a first run
digest=$(python3 -I coach_notes.py digest) || exit 1

status=0
claude -p "$(cat coach_notes_prompt.md)
$digest" \
  --model sonnet --setting-sources project,local --strict-mcp-config --no-session-persistence \
  --allowedTools "Read(./training_data/coach_notes.json)" "Edit(./training_data/coach_notes.json)" \
  --disallowedTools Bash Write WebFetch WebSearch Skill Agent \
  --output-format text < /dev/null > "$log" 2>&1 || status=$?

# The check runs even when the run failed: a run can stop halfway through an edit.
python3 -I coach_notes.py check || exit 1
if [ "$status" -ne 0 ]; then
  echo "Claude did not finish (exit $status); see $log" >&2
  exit "$status"
fi
python3 -I build_local_dashboard.py > /dev/null && echo "Coach notes updated and dashboard rebuilt."

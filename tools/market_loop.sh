#!/usr/bin/env bash
# One run of "Markets": GitHub drops and delays cron runs, so a run that is here stays. While an exchange is open it fetches every LOOP_STEP
# seconds (300) until LOOP_TAIL seconds (25 minutes) after the close, for the closing auction's price (Tadawul's is there at 15:20); when the next session opens within LOOP_WAIT seconds (2 hours) it waits
# for it, with a fetch every LOOP_IDLE seconds (1800, the off-hours rhythm: the 24-hour assets move on). At any other time it fetches once.
# It is over at most LOOP_MAX seconds (5 h 40) after its start: a job may live 6 hours. A run that waits in the workflow's group goes on.
# A fetch that fails or hangs never ends the loop: it is tried again at the next step. Red only when no fetch of the run was good.
# The script keeps what it has for a symbol that fails; tools/publish.py replaces markets/ on the data branch when a price changed.
# tests/market_loop_test.py runs this with a clock of its own.
set -u
STEP="${LOOP_STEP:-300}"; IDLE="${LOOP_IDLE:-1800}"; WAIT="${LOOP_WAIT:-7200}"; MAX="${LOOP_MAX:-20400}"
TAIL="${LOOP_TAIL:-1500}"        # market_prices.py's SETTLE_MIN: a stock is asked once more when this is over
FETCH_MAX="${LOOP_FETCH_MAX:-900}"   # one fetch, in seconds: a source that hangs on every symbol would hold it for hours

# Sessions in UTC, days as `date +%w` (0 = Sunday): Tadawul 07:00-12:00 Sun-Thu, the US 13:00-21:00 Mon-Fri, wide enough for summer and winter
# time (market_prices.py itself decides what is open inside them). first day, last day, opening hour, closing hour
SESSIONS="0 4 7 12
1 5 13 21"

in_hours() {   # $1: seconds since 1970; the opening second is in, and the TAIL after the close
  local d s a b o c
  d=$(( ($1 / 86400 + 4) % 7 )); s=$(( $1 % 86400 ))
  while read -r a b o c; do
    [ "$d" -ge "$a" ] && [ "$d" -le "$b" ] && [ "$s" -ge $(( o * 3600 )) ] && [ "$s" -lt $(( c * 3600 + TAIL )) ] && return 0
  done <<< "$SESSIONS"
  return 1
}

next_open() {   # the first opening after $1, today or tomorrow (0: none)
  local best=0 day at a b o c n
  for n in 0 1; do
    day=$(( $1 / 86400 + n ))
    while read -r a b o c; do
      [ $(( (day + 4) % 7 )) -ge "$a" ] && [ $(( (day + 4) % 7 )) -le "$b" ] || continue
      at=$(( day * 86400 + o * 3600 ))
      if [ "$at" -gt "$1" ] && { [ "$best" = 0 ] || [ "$at" -lt "$best" ]; }; then best=$at; fi
    done <<< "$SESSIONS"
  done
  echo "$best"
}

left() {   # the seconds of the run that are left, less $1; at least 30
  local n=$(( started + MAX - $(date +%s) - $1 ))
  echo $(( n > 30 ? n : 30 ))
}

fetch() {   # one fetch and its publish, within the run's own time; false when either failed
  local out rc=0 cap
  # the last file, kept for a symbol that is not asked or fails this time. When it cannot be read this round is left out: an older one must not go out again
  rm -rf prev && PREV_STRICT=1 timeout 120 tools/prev.sh markets data-markets markets prev/markets || { echo "market_loop: the published file cannot be read now"; return 1; }
  cap=$(left 60)
  [ "$cap" -gt "$FETCH_MAX" ] && cap=$FETCH_MAX
  out="$(mktemp)"
  if ! GITHUB_OUTPUT="$out" MARKETS_PREV=prev/markets timeout "$cap" python3 -u .github/tools/market_prices.py; then
    echo "market_loop: this fetch failed"; rc=1
  elif grep -q '^changed=true$' "$out"; then
    timeout "$(left 0)" python3 tools/publish.py --put markets:markets -m "Market prices" || { echo "market_loop: this publish failed"; rc=1; }
  fi
  rm -f "$out"
  return "$rc"
}

started=$(date +%s)
good=0
while true; do
  t=$(date +%s)
  fetch && good=1
  now=$(date +%s)
  if in_hours "$now"; then
    next=$(( t + STEP ))
  elif in_hours "$t"; then
    next=$now   # that time passed during this fetch: once more, for the closing prices
  else
    open=$(next_open "$now")
    [ "$open" -gt 0 ] && [ $(( open - now )) -le "$WAIT" ] && [ $(( open + STEP )) -le $(( started + MAX )) ] || break
    next=$(( t + IDLE < open ? t + IDLE : open ))
  fi
  [ "$next" -lt $(( now + 30 )) ] && next=$(( now + 30 ))
  # the last fetch gets a step's time of its own, so the run is over before MAX and the next starter (every 20 minutes) finds the group free
  [ $(( next + STEP )) -gt $(( started + MAX )) ] && { echo "market_loop: the time of one run is over"; break; }
  sleep $(( next - now ))
done
[ "$good" = 1 ]

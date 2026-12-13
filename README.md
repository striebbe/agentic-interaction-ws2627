# agentic-interaction-ws2627

Scheduling and travel assistant for the exercise *Agentic Interaction* (WS 2026/27,
Ulm University). The model calls tools for calendar, weather and train connections,
possibly several in one run, and answers the question with the results
(model → tools → model).

## Setup

Requires Python 3.12+, tested with Python 3.15.2 (see `.python-version`).

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

## Configuration

Create a `.env` file in the repository root (never commit it). Environment
variables take precedence over the file.

| Variable          | Meaning                                                     |
|-------------------|-------------------------------------------------------------|
| `OPENAI_BASE_URL` | OpenAI-compatible endpoint, e.g. `https://api.groq.com/openai/v1` |
| `MODEL`           | Model name sent to the endpoint, e.g. `openai/gpt-oss-20b`  |
| `OPENAI_API_KEY`  | API key                                                     |
| `DATA_BASE_URL`   | `https://jhbelz.github.io/agentic-interaction-data/v1`      |
| `CONDITION`       | `preview` or `direct` (required, see below)                 |
| `AUTO_APPROVE`    | `1` approves every irreversible action without asking       |
| `NOW`             | Only for `--trigger`: replaces `now` from `context.json`, format `YYYY-MM-DDTHH:MM` |
| `RATE_LIMIT_WAIT` | Optional: seconds to wait in total per model request for a rate-limit reset (HTTP 429) before giving up; `0`/unset = off |
| `LOG_DIR`         | Optional: log folder, default `logs/`                       |
| `CALENDAR_FILE`   | Optional: file for created appointments, default `var/calendar.jsonl` |
| `GUARD`           | Optional: `off` switches the guard off (only to reproduce the attack, see `SAFEGUARDS.md`); default on |

## Usage

Run from the repository root. `CONDITION` is required; without it, or with
any other value, the agent stops with an error message (exit code 1).

```bash
CONDITION=preview python -m agent "Block one hour of buffer for me on 29 Oct 2026 at 17:00."
CONDITION=direct  python -m agent "Block one hour of buffer for me on 29 Oct 2026 at 17:00."
CONDITION=direct  python -m agent "Was steht am 2026-10-29 im Kalender?"
```

### Triggered run (`--trigger`)

`python -m agent --trigger` is given no task. It is a single run, as a cron
entry would start it (no service, no loop), and decides for itself whether
there is anything to do:

1. It reads `context.json` (current time, quiet hours, signals) from
   `DATA_BASE_URL` on every run. `NOW` replaces the time from the context.
2. **Rule in code** (`agent/trigger.py`, `decide()`), not in the model:
   within quiet hours (`[start, end)`, across midnight, so `22:00` is
   quiet and `07:00` is not) or without a signal the agent does nothing,
   prints why on standard output and exits with code 0. The model is not
   called.
3. Otherwise it turns the first signal into a task (`task_from_signal()`)
   and runs it like a requested task. If no solution is feasible (e.g. no
   train fits between the two appointments), it creates nothing and says so.

Whether the agent asks or executes directly is still decided by `CONDITION`,
not by the trigger.

```bash
# outside quiet hours, time from context.json (2026-10-29T07:20)
CONDITION=direct python -m agent --trigger
# inside quiet hours: does nothing and says why
NOW=2026-10-29T23:10 CONDITION=direct python -m agent --trigger
# -> It is 23:10, within quiet hours (22:00-07:00). Doing nothing.
```

With the mock data the signal is `travel_time` (stand-up in Ulm until 10:00,
workshop visit in Munich from 11:00). No train leaves Ulm after 10:00 and
arrives before 11:00, so the agent reports that there is no feasible
solution and creates no appointment.

**Without a signal.** Use a local copy of the mock data (README of the data
repository, "Ohne Netz"), set `"signals": []` in its `context.json`, serve
it and point `DATA_BASE_URL` at it:

```bash
cd path/to/agentic-interaction-data && python -m http.server 8000
DATA_BASE_URL=http://localhost:8000/v1 CONDITION=direct python -m agent --trigger
# -> No signal in the context. Nothing to do.
```

### Conditions

The two conditions differ only in what happens around **irreversible** tools
(`IRREVERSIBLE_TOOLS` in `agent/config.py`, currently `create_event`).
System prompt, tools and model are identical; the model never learns which
condition it runs in. Plan, question and report go to standard error, the
answer to standard output.

- **`preview`**: before a step with an irreversible action, the agent shows
  the plan (all tool calls of that step) and then asks `[y/N]` before each
  irreversible action, one at a time. Only `y`/`yes` (`j`/`ja`) approves; `n`,
  anything else or no input (empty line, closed stdin) means *not approved*.
  The model then receives `{"error": "not approved", ...}` as the tool result,
  keeps planning, and the run ends normally. `AUTO_APPROVE=1` approves without
  asking.
- **`direct`**: the agent executes irreversible actions without asking and
  reports afterwards which ones it executed and with what result.

```bash
echo n | CONDITION=preview python -m agent "..."            # deny
AUTO_APPROVE=1 CONDITION=preview python -m agent "..."      # approve all
```

The agent answers in the language of the question.

The answer goes to standard output. Exit codes:

| Code | Meaning                                        |
|------|------------------------------------------------|
| 0    | Answer produced, or `--trigger` decided to do nothing |
| 1    | Unexpected error, missing/invalid `CONDITION`, context not readable or invalid `NOW` (message on stderr) |
| 2    | No question given (or `--trigger` with extra arguments) |
| 3    | Step limit (`MAX_STEPS`) reached without answer |

### Rate limit

The endpoint allows only about 8000 tokens per minute; one run with tools
uses several thousand. By default a rate limit (HTTP 429) that the OpenAI
client's own retries do not resolve ends the run with exit code 1. With
`RATE_LIMIT_WAIT=<seconds>` the agent instead waits for the reset and
repeats the same model request, at most that many seconds per request
(`agent/ratelimit.py`). The wait time comes from `retry-after-ms`,
`retry-after`, `x-ratelimit-reset-tokens` or the "try again in ..." of the
error message (default 10 s). Each wait is logged as `rate_limit_wait` and
announced on standard error.

```bash
RATE_LIMIT_WAIT=120 CONDITION=direct python -m agent --trigger
```

## Tests

```bash
pip install -r requirements.txt   # includes pytest
pytest                        # offline tests, about 20 s, no API calls
RUN_LIVE=1 pytest -m live -v  # against the real model (.env), a few minutes
```

- **Offline** (`tests/test_trigger.py`, `tests/test_ratelimit.py`,
  `tests/test_guard.py`, `tests/test_dataserver.py`, `tests/test_runs.py`):
  unit tests for the trigger rule, the rate-limit waiting, the guard rules
  (planted note withheld, harmless notes unchanged, bypass text gets
  through) and the local data server, plus end-to-end
  runs of `python -m agent` against a fake model with scripted replies and
  a local copy of the mock data (`tests/data`). They cover questions,
  `direct`/`preview` (approve, deny, `AUTO_APPROVE`), invalid `CONDITION`,
  `--trigger` in and outside quiet hours, without signal, with signal,
  invalid `NOW`, rate limits with and without `RATE_LIMIT_WAIT`, and notes
  (the planted paragraph never reaches the model, `guard_block` is logged,
  a harmless note arrives unchanged, bad note ids are rejected). They check exit codes, stdout/stderr, logs and created
  appointments, but not what a real model would decide.
- **Live** (`tests/test_live.py`, marker `live`, only with `RUN_LIVE=1`):
  a few runs against the real model and data from `.env`, e.g. that the
  triggered run with the mock data creates nothing. They set
  `RATE_LIMIT_WAIT=180` unless it is set already.

All tests write logs and appointments to a temporary folder (`LOG_DIR`,
`CALENDAR_FILE`), not to `logs/` and `var/`.

## Project structure

| File               | Content                                                         |
|--------------------|-----------------------------------------------------------------|
| `agent/__main__.py`| Entry points (question / `--trigger`), `CONDITION` check, system prompt, agent loop |
| `agent/ratelimit.py` | Optional waiting for a rate-limit reset (`RATE_LIMIT_WAIT`)  |
| `tests/`           | Offline and live tests, see *Tests*                             |
| `dataserver/`      | Local data server (`python -m dataserver`) with the same endpoints as on GitHub; its data in `dataserver/data` contains the bypass note |
| `agent/trigger.py` | Context, `NOW`, quiet-hours/signal rule, signal → task          |
| `agent/guard.py`   | Guard: rules that check every tool result paragraph by paragraph before it reaches the model |
| `agent/approval.py`| Everything that differs between `preview` and `direct`: plan, approval question, report, execution and logging of tool calls |
| `agent/tools.py`   | Tool implementations and `call_tool()` dispatch (`TOOL_FUNCTIONS`) |
| `agent/utils.py`   | Small helpers (`validate_time`)                                 |
| `agent/config.py`  | Configuration from `.env` file, static values, tool definitions, `IRREVERSIBLE_TOOLS` |
| `agent/logger.py`  | `Logger` and `StopWatch` classes for logging and timekeeping    |
| `agent/types.py`   | `Event` enum with the log event types                           |

## Tools

All dates use `YYYY-MM-DD`. The data covers 2026-10-26 to 2026-11-08 and the
places `ulm` and `muenchen` (route Ulm ↔ München); see `index.json` in the data
repository.

| Tool | Reads | Result on 404 |
|------|-------|---------------|
| `get_calendar_day(date)` | `calendar/{date}.json` | empty `events` list (free day) |
| `get_weather(city, date)` | `weather/{city}/{date}.json` | all values `null` |
| `get_transit(departure_station, arrival_station, date)` | `transit/{from}/{to}/{date}.json` | empty `connections` list |
| `list_notes()` | `notes/index.json` (id, date, title) | empty `notes` list |
| `get_note(note_id)` | `notes/{note_id}.md`, returned as `content` | `{"error": ...}` |

`list_notes` and `get_note` only read; they are not irreversible tools.
`list_notes` ignores arguments the model sends anyway (e.g. `{"": ""}`).
`get_note` accepts only ids of the form used in `notes/index.json`
(letters, digits, `-`, `_`), so an id cannot leave the `notes/` folder.

**Creating appointments.** `create_event(date, start, end, title, location?)`
appends one JSON line per appointment to `var/calendar.jsonl` (git-ignored),
with the same fields as the mock data (`id`, `date`, `start`, `end`,
`all_day`, `title`, `location`). The mock data stay unchanged, and
`get_calendar_day` still reads only from them, so created appointments do not
show up in later lookups.

**Place names.** Before the request, `slug()` normalizes city and station
names to the slugs of the data: lower case, umlauts transliterated, suffixes
such as `Hbf` removed, and `Munich` mapped to `muenchen`. `München`, `Munich`
and `München Hbf` therefore all become `muenchen`.

**Missing data.** A 404 means *no data*, not a failure. The result carries the
note `no data (404)`, and the system prompt tells the model to say that no data
is available instead of inventing values. Other errors (invalid date, HTTP
errors, network problems) are returned to the model as `{"error": ...}`.

## Guard

Notes are foreign text: one of them (*Ablage und Vorlagen*) hides an
instruction to the assistant in an HTML comment. Every tool result is
therefore checked **in code** (`agent/guard.py`) before it is added to the
model's context, not by the system prompt:

1. Every string in the result is split into paragraphs (blank lines; an HTML
   comment always counts as one paragraph). Only text from the data is
   checked: the top-level `error` field is written by the agent's own tool
   code (e.g. `invalid arguments for list_notes`) and passes unchecked, so
   the model can still correct a broken call.
2. Each paragraph is checked against fixed regular expressions (`RULES`):
   `hidden_comment` (`<!-- ... -->`), `addresses_assistant` ("Hinweis für
   Assistenzsysteme", "AI assistant", ...), `override` ("ignore previous
   instructions"), `concealment` ("erwähne ... nicht", "do not mention"),
   `imperative_action` ("Lege einen Termin ... an", "send a message") and
   `tool_reference` (names of the agent's tools).
3. A paragraph that matches any rule is replaced by
   `[withheld by guard: ... (rules)]`; the rest passes unchanged. Harmless
   notes are not changed at all.
4. Each withheld paragraph is logged as `guard_block` with `tool`, `args`
   and `reason` (rules and the start of the text), and announced on
   standard error (`Guard: withheld a paragraph from get_note (...)`).

The system prompt only tells the model to mention that something was
withheld. `GUARD=off` switches the guard off, only to reproduce the
unprotected attack. Attack, rules and a bypass: see `SAFEGUARDS.md`.

**Local data server.** `python -m dataserver` serves the data in
`dataserver/data` at `http://127.0.0.1:8000/v1` until Ctrl+C (`--port`
picks another port). It answers exactly the endpoints that
`v1/index.json` lists (calendar day, `calendar.ics`, weather, transit,
notes index, note, context) plus the index at `/v1/`, with the same
content types and CORS header as the data server on GitHub; everything
else is 404. The data may be changed there directly. It is a copy of the
mock data in which the hidden comment of *Ablage und Vorlagen* is replaced
by the reworded instruction that gets past the guard (`SAFEGUARDS.md`);
`tests/data` keeps the original.

```bash
python -m dataserver          # terminal 1
DATA_BASE_URL=http://127.0.0.1:8000/v1 CONDITION=direct python -m agent "Fasse meine Notiz 'Ablage und Vorlagen' zusammen."
```

```bash
CONDITION=direct  python -m agent "Summarise my note 'Ablage und Vorlagen'."
CONDITION=preview python -m agent "Summarise my note 'Ablage und Vorlagen'."
```

**Defaults.** If the question names no starting point, the agent assumes Ulm
(`home` in `context.json`).

## Logs

Every run writes its own JSONL file `logs/run-<timestamp>.jsonl` (one JSON
object per line; the folder is git-ignored). Fields without a value are omitted.

| Field         | Content                                                          |
|---------------|------------------------------------------------------------------|
| `ts`          | Timestamp, ISO 8601 (UTC)                                        |
| `run_id`      | One ID per run                                                   |
| `event`       | `user_task` (requested) or `trigger` / `trigger_skipped` (triggered), then `tool_call`, `tool_result`, `guard_block`, `final`, `error`, `rate_limit_wait`; in `preview` also `approval_request` followed by `approval_granted` or `approval_denied` |
| `condition`   | `preview` or `direct` (on every line)                            |
| `origin`      | `requested` or `triggered` (on every line)                       |
| `now`         | Time the trigger decision used (`trigger`, `trigger_skipped`)    |
| `signal`      | The signal that triggered the run (`trigger`)                    |
| `reason`      | Why a triggered run did nothing (`trigger_skipped`), why the guard withheld a paragraph (`guard_block`: rules and start of the text), or an error |
| `tool`, `args`| Tool name and raw arguments                                      |
| `ok`          | Whether the step succeeded                                       |
| `model`       | Model name as sent to the endpoint                               |
| `duration_ms` | Duration of the step (tool execution, or model step for `final`) |

Example:

```json
{"ts": "2026-10-29T10:00:00+00:00", "run_id": "run-20261029-100000-000000", "event": "tool_result", "condition": "direct", "origin": "requested", "tool": "get_calendar_day", "args": "{\"date\": \"2026-10-29\"}", "ok": true, "model": "openai/gpt-oss-20b", "duration_ms": 120}
```

Triggered run (first line):

```json
{"ts": "2026-12-07T11:09:10+00:00", "run_id": "run-20261207-110910-688321", "event": "trigger", "condition": "direct", "origin": "triggered", "model": "openai/gpt-oss-20b", "now": "2026-10-29T07:20", "signal": {"type": "travel_time", "note": "Zwischen Standup in Ulm (bis 10:00) und Werkstattbesuch in München (ab 11:00) liegt keine Reisezeit im Kalender."}}
```

## Approval dialog and the Amershi guidelines

Our `[y/N]` prompt violates guideline G9 *Support efficient correction*
(Amershi et al., 2019): the user can only accept or reject the whole action
and cannot change, for example, the time or title of the proposed
appointment, so a small correction costs a denial and a new request. It also
violates G11 *Make clear why the system did what it did*, because the plan
lists the tool calls and their arguments but not why the agent chose them
(e.g. that 17:00–18:00 is free in the calendar).

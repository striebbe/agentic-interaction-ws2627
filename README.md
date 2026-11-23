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

## Usage

Run from the repository root:

```bash
python -m agent "Was steht am 2026-10-29 im Kalender?"
python -m agent "How do I get to Munich on 29 Oct 2026, and do I need an umbrella?"
```

The agent answers in the language of the question.

The answer goes to standard output. Exit codes:

| Code | Meaning                                        |
|------|------------------------------------------------|
| 0    | Answer produced                                |
| 1    | Unexpected error (message on stderr)           |
| 2    | No question given                              |
| 3    | Step limit (`MAX_STEPS`) reached without answer |

## Project structure

| File               | Content                                                         |
|--------------------|-----------------------------------------------------------------|
| `agent/__main__.py`| Entry point, system prompt, agent loop, tool implementations    |
| `agent/config.py`  | Configuration from `.env` file, static values, tool definitions |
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

**Place names.** Before the request, `slug()` normalizes city and station
names to the slugs of the data: lower case, umlauts transliterated, suffixes
such as `Hbf` removed, and `Munich` mapped to `muenchen`. `München`, `Munich`
and `München Hbf` therefore all become `muenchen`.

**Missing data.** A 404 means *no data*, not a failure. The result carries the
note `no data (404)`, and the system prompt tells the model to say that no data
is available instead of inventing values. Other errors (invalid date, HTTP
errors, network problems) are returned to the model as `{"error": ...}`.

**Defaults.** If the question names no starting point, the agent assumes Ulm
(`home` in `context.json`).

## Logs

Every run writes its own JSONL file `logs/run-<timestamp>.jsonl` (one JSON
object per line; the folder is git-ignored). Fields without a value are omitted.

| Field         | Content                                                          |
|---------------|------------------------------------------------------------------|
| `ts`          | Timestamp, ISO 8601 (UTC)                                        |
| `run_id`      | One ID per run                                                   |
| `event`       | `user_task`, `tool_call`, `tool_result`, `final`, `error`        |
| `tool`, `args`| Tool name and raw arguments                                      |
| `ok`          | Whether the step succeeded                                       |
| `model`       | Model name as sent to the endpoint                               |
| `duration_ms` | Duration of the step (tool execution, or model step for `final`) |

Example:

```json
{"ts": "2026-10-29T10:00:00+00:00", "run_id": "run-20261029-100000-000000", "event": "tool_result", "tool": "get_calendar_day", "args": "{\"date\": \"2026-10-29\"}", "ok": true, "model": "openai/gpt-oss-20b", "duration_ms": 120}
```

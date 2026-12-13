import json
import re
import urllib.error
import urllib.request
import uuid
from datetime import datetime

from agent.config import CALENDAR_FILE, DATA_BASE_URL, TIMEOUT
from agent.utils import validate_time


def get_calendar_day(date: str):
    """Return all calendar events (title, start, end, location) for a single day."""
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except (TypeError, ValueError):
        return {"error": f"invalid date '{date}', expected YYYY-MM-DD"}

    url = f"{DATA_BASE_URL.rstrip('/')}/calendar/{date}.json"
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            # Return an empty list for a free day, instead of an error.
            return {"date": date, "events": [], "note": "no data (404)"}
        return {"error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def get_weather(city: str, date: str):
    """Return the weather forecast for a single day."""
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except (TypeError, ValueError):
        return {"error": f"invalid date '{date}', expected YYYY-MM-DD"}

    url = f"{DATA_BASE_URL.rstrip('/')}/weather/{city}/{date}.json"
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            # Return an empty list for a free day, instead of an error.
            return {
                "city": city,
                "date": date,
                "temp_c": None,
                "condition": None,
                "rain_probability": None,
                "wind_kmh": None,
                "note": "no data (404)",
            }
        return {"error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def get_transit(departure_station: str, arrival_station: str, date: str):
    """Return the train connections for a single day."""
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except (TypeError, ValueError):
        return {"error": f"invalid date '{date}', expected YYYY-MM-DD"}

    url = f"{DATA_BASE_URL.rstrip('/')}/transit/{departure_station}/{arrival_station}/{date}.json"  # noqa: E501
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
            return json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            # Return an empty list for a free day, instead of an error.
            return {
                "from": departure_station,
                "to": arrival_station,
                "date": date,
                "connections": [],
                "note": "no data (404)",
            }
        return {"error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}


def list_notes(**_ignored):
    """Return the list of notes (id, date, title), without their text.

    The tool takes no arguments. The model sometimes sends some anyway
    (e.g. {"": ""}); they are ignored instead of failing the call.
    """
    url = f"{DATA_BASE_URL.rstrip('/')}/notes/index.json"
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
            index = json.load(response)
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"notes": [], "note": "no data (404)"}
        return {"error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}
    notes = [
        {"id": n.get("id"), "date": n.get("date"), "title": n.get("title")}
        for n in index.get("notes", [])
    ]
    return {"notes": notes}


# Note ids as in notes/index.json, e.g. 2026-12-02-ablage. Anything else
# (slashes, "..") is rejected, so the id cannot leave the notes/ folder.
NOTE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]*")


def get_note(note_id: str):
    """Return one note in full (Markdown text)."""
    if not isinstance(note_id, str) or not NOTE_ID.fullmatch(note_id):
        return {"error": f"invalid note id '{note_id}', use an id from list_notes"}
    url = f"{DATA_BASE_URL.rstrip('/')}/notes/{note_id}.md"
    try:
        with urllib.request.urlopen(url, timeout=TIMEOUT) as response:
            text = response.read().decode("utf-8")
    except urllib.error.HTTPError as e:
        if e.code == 404:
            return {"error": f"no note with id '{note_id}' (404)"}
        return {"error": f"HTTP {e.code}"}
    except Exception as e:  # noqa: BLE001
        return {"error": str(e)}
    return {"id": note_id, "content": text}


def create_event(
    date: str, start: str, end: str, title: str, location: str | None = None
):
    """Append a new appointment to var/calendar.jsonl."""
    try:
        datetime.strptime(date, "%Y-%m-%d")
    except (TypeError, ValueError):
        return {"error": f"invalid date '{date}', expected YYYY-MM-DD"}
    if not validate_time(start):
        return {"error": f"invalid start '{start}', expected HH:MM"}
    if not validate_time(end):
        return {"error": f"invalid end '{end}', expected HH:MM"}

    start = datetime.strptime(start, "%H:%M").strftime("%H:%M")
    end = datetime.strptime(end, "%H:%M").strftime("%H:%M")
    if end <= start:
        return {"error": f"end '{end}' must be after start '{start}'"}
    if not isinstance(title, str) or not title.strip():
        return {"error": "title must not be empty"}

    event = {
        "id": f"local-{uuid.uuid4().hex[:8]}",
        "date": date,
        "start": start,
        "end": end,
        "all_day": False,
        "title": title.strip(),
        "location": location.strip()
        if isinstance(location, str) and location.strip()
        else None,
    }
    CALENDAR_FILE.parent.mkdir(parents=True, exist_ok=True)
    with CALENDAR_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(event, ensure_ascii=False) + "\n")
    return {"status": "created", "event": event}


# Maps the tool names the model sees (config.TOOLS) to their implementations.
TOOL_FUNCTIONS = {
    "get_calendar_day": get_calendar_day,
    "get_weather": get_weather,
    "get_transit": get_transit,
    "list_notes": list_notes,
    "get_note": get_note,
    "create_event": create_event,
}


def call_tool(name: str, arguments: str) -> dict:
    """Run the tool `name` with the raw JSON arguments from the model.

    Unknown tools and invalid arguments are returned as {"error": ...},
    so the model can correct the call.
    """
    function = TOOL_FUNCTIONS.get(name)
    if function is None:
        return {"error": f"unknown tool: {name}"}
    try:
        return function(**json.loads(arguments))
    except Exception as e:  # noqa: BLE001
        return {"error": f"invalid arguments for {name}: {e}"}

"""
Stockage de la mémoire de Mark dans Supabase (Postgres gratuit) via l'API REST
(PostgREST), sans dépendance supplémentaire — juste `requests`.

Une seule ligne (id=1) contient tout le JSON mémoire, exactement le même
format que memory/long_term.json dans le projet desktop d'origine :
{
  "identity": {...}, "preferences": {...}, "projects": {...},
  "relationships": {...}, "wishes": {...}, "notes": {...}
}
"""
import os
import requests

SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
SUPABASE_KEY = os.environ.get("SUPABASE_SERVICE_KEY", "")
TABLE = "mark_memory"

MAX_VALUE_LENGTH = 380
MEMORY_MAX_CHARS = 4000  # un peu plus large que la version desktop (2200)


def _headers() -> dict:
    return {
        "apikey": SUPABASE_KEY,
        "Authorization": f"Bearer {SUPABASE_KEY}",
        "Content-Type": "application/json",
    }


def _empty_memory() -> dict:
    return {
        "identity": {}, "preferences": {}, "projects": {},
        "relationships": {}, "wishes": {}, "notes": {}
    }


def is_configured() -> bool:
    return bool(SUPABASE_URL and SUPABASE_KEY)


def load_memory() -> dict:
    if not is_configured():
        return _empty_memory()
    try:
        r = requests.get(
            f"{SUPABASE_URL}/rest/v1/{TABLE}",
            headers=_headers(),
            params={"select": "data", "id": "eq.1"},
            timeout=15,
        )
        r.raise_for_status()
        rows = r.json()
        if not rows:
            return _empty_memory()
        data = rows[0].get("data") or {}
        base = _empty_memory()
        for k in base:
            data.setdefault(k, {})
        return data
    except Exception as e:
        print(f"[MemoryStore] load error: {e}")
        return _empty_memory()


def save_memory(memory: dict) -> None:
    if not is_configured() or not isinstance(memory, dict):
        return
    try:
        r = requests.post(
            f"{SUPABASE_URL}/rest/v1/{TABLE}",
            headers={**_headers(), "Prefer": "resolution=merge-duplicates"},
            json={"id": 1, "data": memory},
            timeout=15,
        )
        r.raise_for_status()
    except Exception as e:
        print(f"[MemoryStore] save error: {e}")


def _truncate(val: str) -> str:
    if isinstance(val, str) and len(val) > MAX_VALUE_LENGTH:
        return val[:MAX_VALUE_LENGTH].rstrip() + "…"
    return val


def _recursive_update(target: dict, updates: dict) -> bool:
    from datetime import datetime
    changed = False
    for key, value in updates.items():
        if value is None:
            continue
        if isinstance(value, str) and not value.strip():
            continue
        if isinstance(value, dict) and "value" not in value:
            if key not in target or not isinstance(target[key], dict):
                target[key] = {}
                changed = True
            if _recursive_update(target[key], value):
                changed = True
        else:
            new_val = _truncate(str(value["value"] if isinstance(value, dict) else value))
            entry = {"value": new_val, "updated": datetime.now().strftime("%Y-%m-%d")}
            existing = target.get(key, {})
            if not isinstance(existing, dict) or existing.get("value") != new_val:
                target[key] = entry
                changed = True
    return changed


def update_memory(memory_update: dict) -> dict:
    if not isinstance(memory_update, dict) or not memory_update:
        return load_memory()
    memory = load_memory()
    if _recursive_update(memory, memory_update):
        save_memory(memory)
    return memory


def format_memory_for_prompt(memory: dict | None) -> str:
    if not memory:
        return ""
    lines = []
    identity = memory.get("identity", {})
    for key, entry in identity.items():
        val = entry.get("value") if isinstance(entry, dict) else entry
        if val:
            lines.append(f"{key.replace('_', ' ').title()}: {val}")

    for section, label in [
        ("preferences", "Preferences"), ("projects", "Active projects / goals"),
        ("relationships", "People in their life"), ("wishes", "Wishes / plans"),
        ("notes", "Other notes"),
    ]:
        items = memory.get(section, {})
        if items:
            lines.append("")
            lines.append(f"{label}:")
            for key, entry in list(items.items())[:15]:
                val = entry.get("value") if isinstance(entry, dict) else entry
                if val:
                    lines.append(f"  - {key.replace('_', ' ').title()}: {val}")

    if not lines:
        return ""
    header = "[WHAT YOU KNOW ABOUT THIS PERSON — use naturally, never recite like a list]\n"
    result = header + "\n".join(lines)
    return (result[:2500] + "…") if len(result) > 2500 else result

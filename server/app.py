"""
Mark — backend web (FastAPI)
Chat via OpenRouter (modèles gratuits, avec repli automatique) + mémoire
partagée stockée dans Supabase.

Variables d'environnement nécessaires (à définir sur Render) :
  OPENROUTER_API_KEY   -> ta clé OpenRouter (la même que le desktop)
  SUPABASE_URL          -> ex: https://xxxx.supabase.co
  SUPABASE_SERVICE_KEY  -> clé "service_role" du projet Supabase
  APP_SECRET             -> un mot de passe que toi seul connais (protège l'API)
"""
import os
import time
import requests
from fastapi import FastAPI, HTTPException, Header
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

import memory_store as mem

APP_SECRET = os.environ.get("APP_SECRET", "")
OPENROUTER_API_KEY = os.environ.get("OPENROUTER_API_KEY", "")
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

TEXT_MODELS = [
    "nvidia/nemotron-3-super-120b-a12b:free",
    "nousresearch/hermes-3-llama-3.1-405b:free",
    "minimax/minimax-m2.5:free",
    "meta-llama/llama-3.3-70b-instruct:free",
    "qwen/qwen3-next-80b-a3b-instruct:free",
    "google/gemma-4-31b-it:free",
    "z-ai/glm-4.5-air:free",
    "google/gemma-3-27b-it:free",
]

SYSTEM_PROMPT = (
    "You are JARVIS (Mark), a sharp, warm, and efficient personal AI assistant, "
    "reachable here from the user's iPhone as a lightweight chat companion. "
    "You share memory with the user's desktop assistant. "
    "You do NOT have any tool access here (no file/browser/desktop control) — "
    "if asked to do something that requires the desktop app, say so briefly and "
    "suggest they use the desktop version for that. "
    "Be concise, direct, and speak in the same language the user writes in. "
    "Use what you know about the user naturally, never recite it like a list."
)

app = FastAPI(title="Mark Web Backend")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


def _check_auth(x_app_secret: str | None):
    if APP_SECRET and x_app_secret != APP_SECRET:
        raise HTTPException(status_code=401, detail="Unauthorized")


class ChatRequest(BaseModel):
    message: str
    history: list[dict] = []  # [{"role": "user"/"assistant", "content": "..."}]


class ChatResponse(BaseModel):
    reply: str


def _call_openrouter(messages: list[dict]) -> str:
    if not OPENROUTER_API_KEY:
        raise HTTPException(status_code=500, detail="OPENROUTER_API_KEY not configured on server")

    headers = {
        "Authorization": f"Bearer {OPENROUTER_API_KEY}",
        "Content-Type": "application/json",
        "HTTP-Referer": "https://github.com/mark-web",
        "X-Title": "MARK WEB",
    }
    last_error = None
    for model in TEXT_MODELS:
        try:
            r = requests.post(
                OPENROUTER_URL,
                headers=headers,
                json={
                    "model": model,
                    "messages": messages,
                    "max_tokens": 800,
                    "temperature": 0.7,
                },
                timeout=45,
            )
            if r.status_code == 429:
                last_error = f"{model} rate-limited"
                continue
            r.raise_for_status()
            data = r.json()
            content = data["choices"][0]["message"]["content"]
            if content and content.strip():
                return content.strip()
        except Exception as e:
            last_error = str(e)
            continue
    raise HTTPException(status_code=502, detail=f"All models failed. Last error: {last_error}")


def _extract_memory_async(user_text: str, reply_text: str) -> None:
    """Best-effort: ask a small model if there's anything worth remembering."""
    if not OPENROUTER_API_KEY or len(user_text.strip()) < 5:
        return
    try:
        prompt = (
            "Extract memorable personal facts (identity, preferences, projects, "
            "relationships, wishes, notes) from this exchange. Return ONLY valid "
            "JSON in this shape (omit empty categories), or {} if nothing worth "
            "saving:\n"
            '{"identity":{"name":{"value":"..."}},'
            '"preferences":{"favorite_color":{"value":"..."}},'
            '"projects":{"key":{"value":"..."}},'
            '"relationships":{"key":{"value":"..."}},'
            '"wishes":{"key":{"value":"..."}},'
            '"notes":{"key":{"value":"..."}}}\n\n'
            f"User: {user_text[:500]}\nAssistant: {reply_text[:300]}\n\nJSON:"
        )
        headers = {
            "Authorization": f"Bearer {OPENROUTER_API_KEY}",
            "Content-Type": "application/json",
        }
        r = requests.post(
            OPENROUTER_URL,
            headers=headers,
            json={
                "model": TEXT_MODELS[-1],
                "messages": [
                    {"role": "system", "content": "Return ONLY valid JSON, no markdown."},
                    {"role": "user", "content": prompt},
                ],
                "max_tokens": 400,
                "temperature": 0.1,
            },
            timeout=20,
        )
        if r.status_code != 200:
            return
        raw = r.json()["choices"][0]["message"]["content"].strip()
        raw = raw.replace("```json", "").replace("```", "").strip()
        if not raw or raw == "{}":
            return
        import json
        data = json.loads(raw)
        if data:
            mem.update_memory(data)
    except Exception as e:
        print(f"[Memory] extract skipped: {e}")


@app.get("/health")
def health():
    return {"ok": True, "memory_configured": mem.is_configured()}


@app.get("/memory")
def get_memory(x_app_secret: str | None = Header(default=None)):
    _check_auth(x_app_secret)
    return mem.load_memory()


class MemoryPayload(BaseModel):
    identity: dict = {}
    preferences: dict = {}
    projects: dict = {}
    relationships: dict = {}
    wishes: dict = {}
    notes: dict = {}


@app.put("/memory")
def put_memory(payload: MemoryPayload, x_app_secret: str | None = Header(default=None)):
    """Remplace toute la mémoire cloud (utilisé par l'app desktop pour
    pousser la version fusionnée après synchronisation)."""
    _check_auth(x_app_secret)
    mem.save_memory(payload.model_dump())
    return {"ok": True}


@app.post("/chat", response_model=ChatResponse)
def chat(req: ChatRequest, x_app_secret: str | None = Header(default=None)):
    _check_auth(x_app_secret)

    memory = mem.load_memory()
    memory_block = mem.format_memory_for_prompt(memory)

    messages = [{"role": "system", "content": SYSTEM_PROMPT + "\n\n" + memory_block}]
    messages += req.history[-20:]
    messages.append({"role": "user", "content": req.message})

    reply = _call_openrouter(messages)

    _extract_memory_async(req.message, reply)

    return ChatResponse(reply=reply)

"""RelayOps admin panel reporting and heartbeat client.

Reads RELAYOPS_BOT_KEY from environment variables only (never exposed to clients).
All network calls are non-blocking and fail-safe so the chatbot keeps working
even if the admin panel is unreachable or unconfigured.
"""

import asyncio
import os
import threading
import time
import httpx
from dotenv import load_dotenv
from client_config import CLINIC_ID
from leads_db import get_events, get_leads

load_dotenv()

RELAYOPS_REPORT_URL = (
    os.getenv("RELAYOPS_REPORT_URL")
    or "https://ranfie-chat-assistant-admin-panel.vercel.app/api/reports"
).strip()

HEARTBEAT_INTERVAL_SECONDS = 180  # Check in every 3 minutes even when idle
ACTIVE_CHAT_TTL_SECONDS = 300     # Consider a chat session active for 5 minutes

_lock = threading.Lock()
_active_sessions: dict[str, float] = {}
_in_flight_keys: set[str] = set()
_messages_answered: int = 0
_leads_collected: int = 0
_unanswered_questions: list[str] = []
_error_counts: dict[str, int] = {}


def _get_bot_key() -> str:
    return (os.getenv("RELAYOPS_BOT_KEY") or "").strip()


def _prune_active_sessions_locked(now: float) -> None:
    cutoff = now - ACTIVE_CHAT_TTL_SECONDS
    expired = [k for k, ts in _active_sessions.items() if ts < cutoff]
    for k in expired:
        del _active_sessions[k]


def init_metrics() -> None:
    """Seed counters from existing database records (no sample data)."""
    global _messages_answered, _leads_collected, _unanswered_questions
    try:
        leads = get_leads(CLINIC_ID)
        events, gap_events = get_events(CLINIC_ID, limit=5000)

        seen_q: set[str] = set()
        unanswered: list[str] = []
        for g in gap_events:
            q = (g.get("query") or "").strip()
            if q and q not in seen_q:
                seen_q.add(q)
                unanswered.append(q)

        with _lock:
            _leads_collected = max(_leads_collected, len(leads))
            _messages_answered = max(_messages_answered, len(events))
            for q in reversed(unanswered[-50:]):
                if q not in _unanswered_questions:
                    _unanswered_questions.append(q)
            if len(_unanswered_questions) > 50:
                _unanswered_questions = _unanswered_questions[-50:]
    except Exception as e:
        print(f"⚠️ RelayOps init_metrics note: {e}")


def chat_started(session_key: str) -> None:
    """Mark a chat session as currently active."""
    now = time.monotonic()
    key = session_key or "anonymous"
    with _lock:
        _active_sessions[key] = now
        _in_flight_keys.add(key)


def chat_finished(
    session_key: str,
    answered: bool = True,
    unanswered_question: str | None = None,
) -> None:
    """Mark a chat turn as finished and update answered/unanswered metrics."""
    global _messages_answered
    now = time.monotonic()
    key = session_key or "anonymous"
    with _lock:
        _in_flight_keys.discard(key)
        _active_sessions[key] = now
        if answered:
            _messages_answered += 1
        if unanswered_question:
            q = unanswered_question.strip()
            if q and q not in _unanswered_questions:
                _unanswered_questions.append(q)
                if len(_unanswered_questions) > 50:
                    _unanswered_questions.pop(0)


def lead_collected() -> None:
    """Increment the collected leads counter."""
    global _leads_collected
    with _lock:
        _leads_collected += 1


def record_error(message: str) -> None:
    """Record an error occurrence for reporting."""
    clean = (str(message) or "Unknown error").strip().replace("\n", " ")[:200]
    if not clean:
        clean = "Unknown error"
    with _lock:
        _error_counts[clean] = _error_counts.get(clean, 0) + 1
        if len(_error_counts) > 50:
            oldest = next(iter(_error_counts))
            del _error_counts[oldest]


def build_report_payload() -> dict:
    """Build the JSON payload expected by /api/reports."""
    now = time.monotonic()
    with _lock:
        _prune_active_sessions_locked(now)
        active_chats = len(set(_active_sessions.keys()) | _in_flight_keys)
        return {
            "activeChats": active_chats,
            "messagesAnswered": _messages_answered,
            "leadsCollected": _leads_collected,
            "unansweredQuestions": list(_unanswered_questions[-50:]),
            "errors": [
                {"message": msg, "count": cnt}
                for msg, cnt in list(_error_counts.items())[-50:]
            ],
        }


async def send_report_async() -> bool:
    """Send a single report to RelayOps asynchronously. Never raises."""
    bot_key = _get_bot_key()
    if not bot_key:
        return False

    payload = build_report_payload()
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            resp = await client.post(
                RELAYOPS_REPORT_URL,
                json=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Bot-Key": bot_key,
                },
            )
            if resp.status_code >= 400:
                print(f"⚠️ RelayOps report returned HTTP {resp.status_code}")
                return False
            return True
    except Exception as e:
        print(f"⚠️ RelayOps report skipped: {e}")
        return False


def send_report_sync() -> bool:
    """Send a single report synchronously (for background threads). Never raises."""
    bot_key = _get_bot_key()
    if not bot_key:
        return False

    payload = build_report_payload()
    try:
        resp = httpx.post(
            RELAYOPS_REPORT_URL,
            json=payload,
            headers={
                "Content-Type": "application/json",
                "X-Bot-Key": bot_key,
            },
            timeout=5.0,
        )
        if resp.status_code >= 400:
            print(f"⚠️ RelayOps report returned HTTP {resp.status_code}")
            return False
        return True
    except Exception as e:
        print(f"⚠️ RelayOps report skipped: {e}")
        return False


def trigger_report_background() -> None:
    """Fire-and-forget report dispatch without blocking the caller."""
    if not _get_bot_key():
        return
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(send_report_async())
    except RuntimeError:
        t = threading.Thread(target=send_report_sync, daemon=True)
        t.start()


async def heartbeat_loop() -> None:
    """Check in with RelayOps at startup and every few minutes even when idle."""
    await send_report_async()
    while True:
        await asyncio.sleep(HEARTBEAT_INTERVAL_SECONDS)
        await send_report_async()

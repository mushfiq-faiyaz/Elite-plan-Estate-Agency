"""
Comprehensive test script for New Max Tier:
- Lite RAG answering speed & accuracy
- Streaming & suggestions
- Meta detection (emergency, booking intent)
- Lead capture (multi-step in-chat booking format + standard format)
- Max dashboard API (login, leads, questions asked, content gaps, status update, CSV export)
"""
import json
import os
import time
from dotenv import load_dotenv
from fastapi.testclient import TestClient
from api import app

load_dotenv()
ADMIN_PASSWORD = (os.getenv("ADMIN_PASSWORD") or "").strip()
AUTH_TOKEN = (os.getenv("AUTH_TOKEN") or "").strip()

client = TestClient(app)

def test_health():
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"status": "ok"}
    print("✅ /health passed")

def test_config():
    res = client.get("/config", headers={"Origin": "http://127.0.0.1:8000"})
    assert res.status_code == 200
    data = res.json()
    assert data["client_name"] == "Maple Key Estates"
    assert "Our Fees" in data["quick_actions"]
    assert "Free Valuation" in data["quick_actions"]
    assert "Free Sales Valuation" in data["lead_form_treatments"]
    assert "Property Viewing" in data["lead_form_treatments"]
    assert "Help with Letting" in data["lead_form_treatments"]
    assert "branding" in data
    assert "locations" in data
    print("✅ /config passed")

def test_chat_non_stream():
    headers = {"Origin": "http://127.0.0.1:8000", "X-Auth-Token": os.getenv("WIDGET_PUBLIC_TOKEN", "")}
    # 1. Greeting
    t0 = time.time()
    res = client.post("/chat", json={"message": "Hello"}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert "Hello" in data["answer"]
    assert "suggestions" in data
    print(f"✅ /chat (greeting) passed in {(time.time()-t0)*1000:.1f}ms")

    # 2. Content / Fees Question
    t0 = time.time()
    res = client.post("/chat", json={"message": "What are your sales fees?"}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert len(data["answer"]) > 10
    assert "1.2%" in data["answer"] or "2,400" in data["answer"]
    assert "suggestions" in data
    assert isinstance(data["suggestions"], list)
    assert len(data["suggestions"]) <= 2
    print(f"✅ /chat (fees) passed in {(time.time()-t0)*1000:.1f}ms - Suggestions: {data['suggestions']}")

    # 3. Emergency Question (Gas smell)
    t0 = time.time()
    res = client.post("/chat", json={"message": "I can smell gas in my rented flat"}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["meta"]["emergency"] is True
    assert "0800 111 999" in data["answer"]
    print(f"✅ /chat (gas emergency) passed in {(time.time()-t0)*1000:.1f}ms")

    # 4. Emergency Question (Fire / danger to life)
    t0 = time.time()
    res = client.post("/chat", json={"message": "There is a fire in the building"}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["meta"]["emergency"] is True
    assert "999" in data["answer"]
    print(f"✅ /chat (fire emergency) passed in {(time.time()-t0)*1000:.1f}ms")

    # 5. Multi-part question (email and phone)
    t0 = time.time()
    res = client.post("/chat", json={"message": "What is your email and phone number?"}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    ans = data["answer"].replace(" ", "").replace("\u202f", "")
    assert "02079460321" in ans
    assert "hello@maplekey.example.co.uk" in data["answer"]
    print(f"✅ /chat (multi-part email & phone) passed: {data['answer']}")

    # 6. No legal, mortgage or tax advice
    t0 = time.time()
    res = client.post("/chat", json={"message": "Can you give me mortgage or stamp duty advice?"}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    ans_lower = data["answer"].lower()
    assert any(w in ans_lower for w in ["not", "qualified professional", "adviser", "solicitor"])
    print(f"✅ /chat (no legal/mortgage/tax advice) passed in {(time.time()-t0)*1000:.1f}ms: {data['answer']}")

    # 7. Do not promise availability or confirmed viewing
    t0 = time.time()
    res = client.post("/chat", json={"message": "Is 10 High Street still available right now?"}, headers=headers)
    assert res.status_code == 200
    data = res.json()
    ans_lower = data["answer"].lower()
    assert any(w in ans_lower for w in ["availability", "check", "contact", "confirm"])
    print(f"✅ /chat (availability boundary) passed in {(time.time()-t0)*1000:.1f}ms: {data['answer']}")

def test_chat_stream():
    headers = {"Origin": "http://127.0.0.1:8000", "X-Auth-Token": os.getenv("WIDGET_PUBLIC_TOKEN", "")}
    t0 = time.time()
    res = client.post("/chat/stream", json={"message": "What are your opening hours?"}, headers=headers)
    assert res.status_code == 200
    lines = res.text.split("\n\n")
    events = []
    tokens = []
    suggestions = []
    meta = None
    for line in lines:
        if line.startswith("data: "):
            ev = json.loads(line[6:])
            events.append(ev["type"])
            if ev["type"] == "meta":
                meta = ev["data"]
            elif ev["type"] == "token":
                tokens.append(ev["data"])
            elif ev["type"] == "suggestions":
                suggestions = ev["data"]

    assert "meta" in events
    assert "token" in events
    assert "suggestions" in events
    full_text = "".join(tokens)
    assert len(full_text) > 10
    print(f"✅ /chat/stream passed in {(time.time()-t0)*1000:.1f}ms - Streamed {len(tokens)} tokens, Suggestions: {suggestions}")

def test_lead_capture_and_dashboard():
    headers = {"Origin": "http://127.0.0.1:8000", "X-Auth-Token": os.getenv("WIDGET_PUBLIC_TOKEN", "")}
    # 1. Lead capture using Max chat widget payload
    lead_payload = {
        "name": "Test Visitor",
        "phone": "07123456789",
        "email": "visitor@example.com",
        "treatment": "Free Sales Valuation",
        "preferred_time": "Wed (19/11) | Morning",
        "patient_type": "WhatsApp | This week | Direct",
        "note": "3-bed house in Elmford",
        "consent_given": True
    }
    res = client.post("/lead", json=lead_payload, headers=headers)
    assert res.status_code == 200
    lead_res = res.json()
    assert lead_res["status"] == "success"
    lead_id = lead_res["lead_id"]
    print(f"✅ /lead (enquiry flow) captured lead_id={lead_id}")

    # 2. Max Dashboard - Unauthorized check
    bad_res = client.get("/api/dashboard", headers={"X-Auth-Token": "wrong_password"})
    assert bad_res.status_code == 401
    print("✅ /api/dashboard 401 on bad password passed")

    # 3. Max Dashboard - Authorized check
    dash_res = client.get("/api/dashboard", headers={"X-Auth-Token": ADMIN_PASSWORD})
    assert dash_res.status_code == 200
    dash_data = dash_res.json()
    assert "leads" in dash_data
    assert "events" in dash_data
    assert "gap_events" in dash_data
    assert len(dash_data["leads"]) > 0

    found = [l for l in dash_data["leads"] if l["id"] == str(lead_id) or l["name"] == "Test Visitor"]
    assert len(found) > 0
    the_lead = found[0]
    assert the_lead["treatment"] == "Free Sales Valuation"
    assert the_lead["phone"] == "07123456789"
    assert "This week" in the_lead["patient"]
    print("✅ /api/dashboard returned leads, events, and gap_events")

    # 4. Update status
    up_res = client.post(f"/api/leads/{the_lead['id']}/status", json={"status": "contacted"}, headers={"X-Auth-Token": ADMIN_PASSWORD})
    assert up_res.status_code == 200
    print("✅ /api/leads/{id}/status passed")

    # 5. Export CSV
    csv_res = client.get("/api/leads/export", headers={"X-Auth-Token": ADMIN_PASSWORD})
    assert csv_res.status_code == 200
    assert "Name,Phone,Email,Enquiry Type,Time,Contact / Timeframe,Note,Consent Given,Consent Time,Consent Version,Status,Date" in csv_res.text
    assert "Test Visitor" in csv_res.text
    print("✅ /api/leads/export passed")

    # 6. Clean up test lead & test chat history so no sample data remains
    del_res = client.delete(f"/api/leads/{the_lead['id']}", headers={"X-Auth-Token": ADMIN_PASSWORD})
    assert del_res.status_code == 200
    clr_res = client.delete("/api/chat-history", headers={"X-Auth-Token": ADMIN_PASSWORD})
    assert clr_res.status_code == 200
    print("✅ Cleaned up test lead and chat history")

def test_static_files():
    res_widget = client.get("/widget.js")
    assert res_widget.status_code == 200
    assert "lr-chat-btn" in res_widget.text
    print("✅ /widget.js served correctly")

    res_dash = client.get("/dashboard")
    assert res_dash.status_code == 200
    assert "Leads Portal" in res_dash.text
    print("✅ /dashboard served correctly")

if __name__ == "__main__":
    test_health()
    test_config()
    test_chat_non_stream()
    test_chat_stream()
    test_lead_capture_and_dashboard()
    test_static_files()
    print("\n🎉 ALL TESTS PASSED SUCCESSFULLY!")

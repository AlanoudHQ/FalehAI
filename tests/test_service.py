"""اختبارات الخدمة على النموذج التجريبي: بلا إنترنت، بلا مفتاح، والنتيجة نفسها كل مرة.

    pytest tests -q
"""
import os
import sys
from pathlib import Path

os.environ["LLM_PROVIDER"] = "scripted"  # قبل استيراد الأدوات
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import service  # noqa: E402


@pytest.fixture(scope="module")
def client():
    return TestClient(service.make_app(service.Settings(provider="scripted", model="scripted-stand-in",
                                                       status_timeout=0.5)))


def test_health_does_not_call_the_model(client):
    import tools as T
    before = T.LEDGER.calls
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
    assert T.LEDGER.calls == before


def test_empty_message_is_refused(client):
    assert client.post("/ask", json={"text": ""}).status_code == 422


def test_grounded_answer_cites_a_section_in_force(client):
    r = client.post("/ask", json={"text": "كم مرة أسقي النخيل في الصيف؟"}).json()
    assert r["citations"] == ["P01.1"] and "مرتين" in r["answer"]
    assert not any(c.startswith("P05") for c in r["citations"])


def test_unknown_question_is_not_answered(client):
    r = client.post("/ask", json={"text": "كم سعر الطماطم في السوق؟"}).json()
    assert r["abstained"] and not r["citations"]


def test_pest_report_opens_an_urgent_visit(client):
    r = client.post("/ask", json={"text": "النخل في مزرعتي PF-014 فيه سوسة، أبي أحد يزورني"}).json()
    assert r["kind"] == "request" and "عاجلة" in r["answer"] and r["citations"] == ["P02.2"]


def test_personal_data_never_comes_back(client):
    r = client.post("/ask", json={"text": "مزرعتي PF-005 أبي زيارة، جوالي 0588513729"}).json()
    assert "0588513729" not in r["answer"]


def test_slow_farm_service_does_not_hang(client):
    r = client.post("/ask", json={"text": "مزرعتي PF-033 فيها سوس"}).json()
    assert "لا يستجيب" in r["answer"]


def test_greeting_gets_a_polite_reply(client):
    r = client.post("/ask", json={"text": "السلام عليكم"}).json()
    assert r["kind"] == "greeting" and "وعليكم السلام" in r["answer"] and not r["abstained"]


def test_unclear_message_is_not_treated_as_a_question(client):
    r = client.post("/ask", json={"text": "الجو اليوم حلو"}).json()
    assert r["abstained"] and "ما فهمت" in r["answer"]
    r = client.post("/ask", json={"text": "كم سعر الطماطم؟"}).json()
    assert r["abstained"] and "المنصة" in r["answer"]

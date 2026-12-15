import io
import pytest
from PIL import Image
from google.genai import types

import agent_gemini as ag
import db
import evaluate
from errors import AgentError, classify
from pdf_report import build_pdf
from pricing import estimate_cost


# ---------- أدوات مساعدة للاختبار ----------
def jpeg_bytes():
    b = io.BytesIO()
    Image.new("RGB", (400, 300), (170, 90, 60)).save(b, "JPEG")
    return b.getvalue()


class FakeCall:
    def __init__(self, name, args):
        self.name, self.args = name, args


class FakeResp:
    def __init__(self, calls=None, text=""):
        self.function_calls = calls or []
        self.text = text
        self.candidates = [type("C", (), {"content": types.Content(role="model", parts=[types.Part(text=text or "call")])})()]


class FakeModels:
    def __init__(self, script):
        self.script, self.calls = list(script), 0

    def generate_content(self, model, contents, config):
        self.calls += 1
        item = self.script.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


class FakeClient:
    def __init__(self, script):
        self.models = FakeModels(script)


class HttpErr(Exception):
    def __init__(self, code, msg=""):
        super().__init__(msg or str(code))
        self.code = code


@pytest.fixture(autouse=True)
def isolate(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(ag, "BACKOFF_SECONDS", 0)


ISSUE = {"image_index": 1, "type": "تشققات", "location": "جدار", "severity": "medium",
         "description": "d", "repair": "r", "work_type": "crack_repair", "quantity": 3,
         "quantity_basis": "3م", "confidence": 0.8}


# ---------- التسعير ----------
def test_cost_normal_and_minimum():
    assert estimate_cost("crack_repair", 5)["total_jod"] == 40
    r = estimate_cost("crack_repair", 1)
    assert r["total_jod"] == 20 and r["minimum_charge_applied"]


@pytest.mark.parametrize("wt,q", [("nope", 1), ("repaint", 0), ("repaint", "abc"), ("repaint", -2)])
def test_cost_invalid(wt, q):
    assert estimate_cost(wt, q)["ok"] is False


# ---------- حلقة الـ agent ----------
def test_full_tool_loop(monkeypatch):
    db.save_report("بيت1", {"issues": [{"type": "رطوبة", "location": "سقف", "severity": "high"}]})
    script = [
        FakeResp([FakeCall("get_previous_reports", {}), FakeCall("estimate_cost", {"work_type": "crack_repair", "quantity": 3})]),
        FakeResp([FakeCall("request_better_photo", {"location": "السقف", "suggestion": "صورة قريبة"})]),
        FakeResp([FakeCall("submit_report", {"overall_condition": "جيد", "needs_engineer": False, "issues": [ISSUE]})]),
    ]
    monkeypatch.setattr(ag, "_client", FakeClient(script))
    rep = ag.run_inspection([("غرفة", jpeg_bytes())], "ملاحظة", "بيت1")
    assert rep["issues"][0]["estimated_cost_jod"] == 24
    assert any("صورة قريبة" in m for m in rep["missing_info"])
    assert rep["decision"]["code"] == "more_photos"
    assert [t["tool"] for t in rep["trace"]] == ["get_previous_reports", "estimate_cost", "request_better_photo", "submit_report"]
    assert "رطوبة" in rep["trace"][0]["result"]
    build_pdf(rep, "بيت1", "2026-01-01", [("غرفة", jpeg_bytes())])  # لا يرمي خطأ
    rid = db.save_report("بيت1", rep)
    assert db.get_report(rid)["report"]["decision"]["code"] == "more_photos"


def test_urgent_forces_engineer(monkeypatch):
    bad = dict(ISSUE, severity="urgent")
    monkeypatch.setattr(ag, "_client", FakeClient([FakeResp([FakeCall("submit_report", {
        "overall_condition": "x", "needs_engineer": False, "issues": [bad]})])]))
    rep = ag.run_inspection([("a", jpeg_bytes())])
    assert rep["needs_engineer"] and rep["decision"]["code"] == "engineer"


def test_invalid_values_are_sanitized(monkeypatch):
    weird = dict(ISSUE, severity="???", work_type="unknown", confidence=7)
    monkeypatch.setattr(ag, "_client", FakeClient([FakeResp([FakeCall("submit_report", {
        "overall_condition": "x", "needs_engineer": False, "issues": [weird]})])]))
    it = ag.run_inspection([("a", jpeg_bytes())])["issues"][0]
    assert it["severity"] == "medium" and it["estimated_cost_jod"] == 0 and it["confidence"] == 1.0


def test_text_reply_is_nudged_then_recovers(monkeypatch):
    script = [FakeResp(text="كلام عادي"),
              FakeResp([FakeCall("submit_report", {"overall_condition": "x", "needs_engineer": False, "issues": []})])]
    monkeypatch.setattr(ag, "_client", FakeClient(script))
    rep = ag.run_inspection([("a", jpeg_bytes())])
    assert rep["decision"]["code"] == "none"


def test_text_json_fallback(monkeypatch):
    script = [FakeResp(text="x"), FakeResp(text='```json\n{"overall_condition":"ok","needs_engineer":false,"issues":[]}\n```')]
    monkeypatch.setattr(ag, "_client", FakeClient(script))
    assert ag.run_inspection([("a", jpeg_bytes())])["overall_condition"] == "ok"


def test_bad_output_raises(monkeypatch):
    monkeypatch.setattr(ag, "_client", FakeClient([FakeResp(text="x"), FakeResp(text="مش JSON")]))
    with pytest.raises(AgentError) as e:
        ag.run_inspection([("a", jpeg_bytes())])
    assert e.value.code == "bad_output"


def test_retry_on_busy_then_success(monkeypatch):
    ok = FakeResp([FakeCall("submit_report", {"overall_condition": "x", "needs_engineer": False, "issues": []})])
    client = FakeClient([HttpErr(503, "UNAVAILABLE"), HttpErr(429, "RESOURCE_EXHAUSTED"), ok])
    monkeypatch.setattr(ag, "_client", client)
    ag.run_inspection([("a", jpeg_bytes())])
    assert client.models.calls == 3


def test_fallback_model_on_not_found(monkeypatch):
    monkeypatch.setattr(ag, "FALLBACK_MODEL", "other-model")
    ok = FakeResp([FakeCall("submit_report", {"overall_condition": "x", "needs_engineer": False, "issues": []})])
    client = FakeClient([HttpErr(404, "NOT_FOUND no longer available"), ok])
    monkeypatch.setattr(ag, "_client", client)
    ag.run_inspection([("a", jpeg_bytes())])
    assert client.models.calls == 2


def test_auth_error_is_friendly(monkeypatch):
    monkeypatch.setattr(ag, "_client", FakeClient([HttpErr(400, "API key not valid")]))
    with pytest.raises(AgentError) as e:
        ag.run_inspection([("a", jpeg_bytes())])
    assert e.value.code == "auth" and "GEMINI_API_KEY" in e.value.user_message


def test_bad_images_are_skipped_with_warning(monkeypatch):
    monkeypatch.setattr(ag, "_client", FakeClient([FakeResp([FakeCall("submit_report", {
        "overall_condition": "x", "needs_engineer": False, "issues": []})])]))
    rep = ag.run_inspection([("تالفة", b"not an image"), ("سليمة", jpeg_bytes())])
    assert rep["photos"] == ["سليمة"] and rep["warnings"]
    with pytest.raises(AgentError) as e:
        ag.run_inspection([("تالفة", b"junk")])
    assert e.value.code == "no_images"


def test_max_turns(monkeypatch):
    loop = [FakeResp([FakeCall("estimate_cost", {"work_type": "repaint", "quantity": 1})]) for _ in range(ag.MAX_TURNS)]
    monkeypatch.setattr(ag, "_client", FakeClient(loop))
    with pytest.raises(AgentError):
        ag.run_inspection([("a", jpeg_bytes())])


# ---------- تصنيف الأخطاء ----------
@pytest.mark.parametrize("code,msg,expected", [
    (401, "x", "auth"), (400, "API key not valid", "auth"), (404, "NOT_FOUND", "not_found"),
    (429, "x", "quota"), (503, "x", "busy"), (None, "blocked by safety", "safety"), (None, "???", "unknown")])
def test_classify(code, msg, expected):
    e = HttpErr(code, msg)
    e.code = code
    assert classify(e) == expected


# ---------- قاعدة البيانات ----------
def test_db_roundtrip():
    rep = {"issues": [{"estimated_cost_jod": 30}], "needs_engineer": True}
    rid = db.save_report("  شقة ", rep)
    assert db.list_properties() == ["شقة"]
    assert db.list_reports("شقة")[0]["total_cost"] == 30
    assert db.get_report(rid)["report"]["needs_engineer"] is True
    db.delete_report(rid)
    assert db.list_reports() == []


# ---------- التقييم ----------
def test_eval_mapping_and_score():
    rep = {"issues": [{"work_type": "crack_repair"}, {"work_type": "x", "type": "عفن أسود"}]}
    assert evaluate.predicted_categories(rep) == {"crack", "mold"}
    assert evaluate.is_correct("normal", set()) and not evaluate.is_correct("normal", {"crack"})
    rows = [
        {"expected": "crack", "correct": True, "error": ""},
        {"expected": "crack", "correct": False, "error": ""},
        {"expected": "normal", "correct": False, "error": ""},
        {"expected": "normal", "correct": True, "error": ""},
        {"expected": "mold", "correct": False, "error": "boom"},
    ]
    m = evaluate.score(rows)
    assert m["accuracy"] == 0.5 and m["images_failed"] == 1
    assert m["per_class_recall"]["crack"] == 0.5 and m["false_positive_rate_on_normal"] == 0.5


def test_no_fake_comparison_without_previous(monkeypatch):
    it = dict(ISSUE, compared_to_previous="جديدة")
    monkeypatch.setattr(ag, "_client", FakeClient([FakeResp([
        FakeCall("get_previous_reports", {})]),
        FakeResp([FakeCall("submit_report", {"overall_condition": "x", "needs_engineer": False, "issues": [it]})])]))
    rep = ag.run_inspection([("a", jpeg_bytes())], property_name="عقار جديد")
    assert "compared_to_previous" not in rep["issues"][0]


def test_minimum_charge_flag(monkeypatch):
    it = dict(ISSUE, quantity=1)
    monkeypatch.setattr(ag, "_client", FakeClient([FakeResp([FakeCall("submit_report", {
        "overall_condition": "x", "needs_engineer": False, "issues": [it]})])]))
    r = ag.run_inspection([("a", jpeg_bytes())])["issues"][0]
    assert r["estimated_cost_jod"] == 20 and r["minimum_charge_applied"] is True

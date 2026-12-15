"""
وكيل فحص المباني (Gemini) — حلقة أدوات حقيقية (tool calling):

  الصور ──► الموديل يحلل ──► يستدعي أدوات ──► نتيجة الأداة ترجع له ──► ... ──► submit_report

الأدوات:
  - get_previous_reports : يقرأ فحوصات سابقة لنفس المبنى من قاعدة البيانات
  - estimate_cost        : يحسب تكلفة الإصلاح من جدول الأسعار
  - request_better_photo : يسجّل طلب صورة أوضح بدل التخمين
  - submit_report        : يسلّم التقرير النهائي (ينهي الحلقة)
"""
import io
import json
import os
import re
import time

from dotenv import load_dotenv

load_dotenv()

from google import genai  # noqa: E402
from google.genai import types  # noqa: E402
from PIL import Image  # noqa: E402

import db  # noqa: E402
from errors import AgentError, is_retryable, classify, to_agent_error  # noqa: E402
from pricing import PRICES, estimate_cost  # noqa: E402

MODEL = os.environ.get("GEMINI_MODEL", "gemini-3.5-flash-lite")
FALLBACK_MODEL = os.environ.get("GEMINI_FALLBACK_MODEL", "")  # اختياري
MAX_TURNS = 8
MAX_IMAGES = 10
MAX_IMAGE_BYTES = 10 * 1024 * 1024
BACKOFF_SECONDS = 5
SEVERITIES = ("low", "medium", "high", "urgent")

_client = None


def get_client():
    global _client
    if _client is None:
        try:
            _client = genai.Client()  # يقرأ GEMINI_API_KEY
        except Exception as e:
            raise to_agent_error(e)
    return _client


SYSTEM = """أنت مفتش عقارات خبير بخبرة طويلة في المباني السكنية بالأردن والمنطقة.
ستستلم صوراً لمبنى، كل صورة معها اسم مكانها. حلل ما يظهر فيها فعلاً فقط.

# خطوات العمل (التزم بالترتيب)
1. افحص كل صورة: تشققات، رطوبة وتقشر دهان، عفن، تسريبات، كهرباء وسباكة، بلاط، نوافذ وأبواب، عزل السطح.
2. إذا ذُكر اسم عقار، استدعِ get_previous_reports لتعرف إن كانت المشاكل قديمة أو جديدة أو تفاقمت.
3. استدعِ estimate_cost لكل مشكلة، وكل الاستدعاءات في نفس الدور (بالتوازي). إذا رجعت النتيجة بخطأ أو بتكلفة غير منطقية، صحّح الكمية أو نوع العمل.
4. إذا منطقة غير واضحة أو بعيدة أو ضعيفة الإضاءة، استدعِ request_better_photo بدل التخمين.
5. في النهاية فقط استدعِ submit_report مرة واحدة بالتقرير الكامل. لا ترجع نصاً عادياً.

# قواعد
- لا تخترع مشاكل. إذا ما شفت مشكلة بوضوح لا تذكرها.
- إذا نفس المشكلة ظهرت في أكثر من صورة اذكرها مرة واحدة.
- لا تملأ compared_to_previous إلا إذا رجعت get_previous_reports بفحوصات سابقة فعلاً.
- إذا الصور كلها لمبنى سليم، أرسل issues فارغة مع وصف عام.

# تقدير الكميات
- استخدم مراجع معروفة: ارتفاع الباب 2 م وعرضه 0.9 م، ارتفاع الغرفة 2.8 إلى 3 م، مفتاح الكهرباء حوالي 8 سم.
- إذا ما في مرجع واضح كن متحفظاً واكتب ذلك في quantity_basis.
- الوحدات: crack_repair بالمتر الطولي، الأسطح بالمتر المربع، الأعمال الواحدة (سباكة، كهرباء، نوافذ) الكمية = 1.

# درجة الخطورة
- urgent: خطر على السلامة: تشققات إنشائية (أعرض من 5 ملم، مائلة 45 درجة، في الأعمدة أو الجسور)، ميلان أو هبوط، تسريب مع كهرباء، أسلاك مكشوفة.
- high: ضرر نشط يتفاقم: تسريب مستمر، رطوبة وعفن منتشر، تلف عزل السطح.
- medium: تشققات شعرية نشطة، رطوبة محدودة، تلف بلاط أو نوافذ.
- low: تجميلي: دهان متقشر بدون رطوبة، خدوش، تآكل بسيط.
- needs_engineer = true عند أي مشكلة urgent أو اشتباه بمشكلة إنشائية.

# الثقة (confidence)
0.8 إلى 1.0 واضحة جداً، 0.5 إلى 0.8 محتملة. أقل من 0.5 لا تذكرها كمشكلة، واطلب صورة أوضح.

اكتب كل النصوص بالعربية. التقرير مبدئي ولا يغني عن فحص ميداني."""

_ISSUE_SCHEMA = {
    "type": "object",
    "properties": {
        "image_index": {"type": "integer", "description": "رقم الصورة الأوضح (يبدأ من 1)"},
        "type": {"type": "string", "description": "نوع المشكلة بالعربية"},
        "location": {"type": "string", "description": "مكانها بدقة"},
        "severity": {"type": "string", "enum": list(SEVERITIES)},
        "description": {"type": "string"},
        "repair": {"type": "string"},
        "work_type": {"type": "string", "enum": list(PRICES)},
        "quantity": {"type": "number"},
        "quantity_basis": {"type": "string", "description": "كيف قدّرت الكمية"},
        "confidence": {"type": "number", "description": "من 0 إلى 1"},
        "compared_to_previous": {"type": "string", "description": "جديدة / مستمرة / تفاقمت (إذا في فحص سابق)"},
    },
    "required": ["type", "location", "severity", "description", "repair", "work_type", "quantity", "confidence"],
}

TOOL_DECLARATIONS = [
    {
        "name": "get_previous_reports",
        "description": "يرجع ملخص آخر فحوصات سابقة لنفس العقار من قاعدة البيانات للمقارنة. لا يحتاج معاملات.",
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "estimate_cost",
        "description": "يحسب تكلفة إصلاح واحد بالدينار الأردني من جدول الأسعار.",
        "parameters": {
            "type": "object",
            "properties": {
                "work_type": {"type": "string", "enum": list(PRICES)},
                "quantity": {"type": "number", "description": "الكمية بوحدة العمل"},
            },
            "required": ["work_type", "quantity"],
        },
    },
    {
        "name": "request_better_photo",
        "description": "يسجّل طلب صورة أوضح أو من زاوية أخرى عندما لا تكفي الصورة الحالية للحكم.",
        "parameters": {
            "type": "object",
            "properties": {
                "location": {"type": "string"},
                "reason": {"type": "string"},
                "suggestion": {"type": "string", "description": "ماذا يصوّر المستخدم بالضبط"},
            },
            "required": ["location", "suggestion"],
        },
    },
    {
        "name": "submit_report",
        "description": "يسلّم التقرير النهائي. استدعه مرة واحدة فقط في النهاية.",
        "parameters": {
            "type": "object",
            "properties": {
                "overall_condition": {"type": "string"},
                "needs_engineer": {"type": "boolean"},
                "issues": {"type": "array", "items": _ISSUE_SCHEMA},
                "missing_info": {"type": "array", "items": {"type": "string"}},
            },
            "required": ["overall_condition", "needs_engineer", "issues"],
        },
    },
]


# ---------------------------------------------------------------- مساعدات
def _plain(obj):
    """يحوّل أي كائنات غريبة لأنواع JSON عادية."""
    return json.loads(json.dumps(obj, ensure_ascii=False, default=str))


def _brief(obj, n=160):
    s = json.dumps(obj, ensure_ascii=False, default=str)
    return s if len(s) <= n else s[: n - 1] + "…"


def _prepare_images(images):
    """يتحقق من الصور ويصغّرها. يرجع (parts, labels, warnings)."""
    parts, labels, warnings = [], [], []
    if len(images) > MAX_IMAGES:
        warnings.append(f"تم تحليل أول {MAX_IMAGES} صور فقط من أصل {len(images)}.")
        images = images[:MAX_IMAGES]
    for label, raw in images:
        if len(raw) > MAX_IMAGE_BYTES:
            warnings.append(f"تم تجاهل «{label}»: الحجم أكبر من 10MB.")
            continue
        try:
            img = Image.open(io.BytesIO(raw)).convert("RGB")
        except Exception:
            warnings.append(f"تم تجاهل «{label}»: الملف ليس صورة صالحة.")
            continue
        img.thumbnail((1568, 1568))
        buf = io.BytesIO()
        img.save(buf, "JPEG", quality=85)
        idx = len(labels) + 1
        labels.append(label)
        parts.append(types.Part(text=f"صورة {idx}: {label}"))
        parts.append(types.Part.from_bytes(data=buf.getvalue(), mime_type="image/jpeg"))
    return parts, labels, warnings


def _generate(contents, config):
    """استدعاء الموديل مع إعادة محاولة وموديل بديل اختياري."""
    models = [MODEL] + ([FALLBACK_MODEL] if FALLBACK_MODEL and FALLBACK_MODEL != MODEL else [])
    last = None
    for m in models:
        for attempt in range(3):
            try:
                return get_client().models.generate_content(model=m, contents=contents, config=config)
            except AgentError:
                raise
            except Exception as e:
                last = e
                if is_retryable(e) and attempt < 2:
                    time.sleep(BACKOFF_SECONDS * (attempt + 1))
                    continue
                break
        if classify(last) not in ("not_found", "quota", "busy"):
            break
    raise to_agent_error(last)


def _previous_reports_summary(property_name):
    if not property_name or not property_name.strip():
        return {"found": False, "note": "لم يُذكر اسم عقار، لا توجد مقارنة."}
    rows = db.list_reports(property_name.strip())[:3]
    if not rows:
        return {"found": False, "note": "لا توجد فحوصات سابقة لهذا العقار (هذا أول فحص)."}
    out = []
    for r in rows:
        rec = db.get_report(r["id"])
        issues = rec["report"].get("issues", [])
        out.append({
            "date": r["created_at"],
            "total_cost_jod": r["total_cost"],
            "issues": [
                {"type": i.get("type"), "location": i.get("location"), "severity": i.get("severity")}
                for i in issues
            ],
        })
    return {"found": True, "reports": out}


def _run_tool(name, args, state):
    if name == "estimate_cost":
        return estimate_cost(args.get("work_type"), args.get("quantity"))
    if name == "get_previous_reports":
        res = _previous_reports_summary(state["property_name"])
        state["has_previous"] = bool(res.get("found"))
        return res
    if name == "request_better_photo":
        state["photo_requests"].append(
            f"{args.get('location', '')}: {args.get('suggestion', '')}".strip(": ")
        )
        return {"status": "recorded"}
    return {"ok": False, "error": f"أداة غير معروفة: {name}"}


def decide(report: dict) -> dict:
    """قرار الـ agent: ما الخطوة التالية المقترحة للمستخدم."""
    issues = report.get("issues", [])
    low_conf = any(i.get("confidence", 1) < 0.6 for i in issues)
    if report.get("needs_engineer"):
        return {"code": "engineer", "text": "استشر مهندساً إنشائياً قبل البدء بأي أعمال، وعالج المشاكل الأعلى خطورة أولاً."}
    if report.get("missing_info") or low_conf:
        return {"code": "more_photos", "text": "أرسل الصور الإضافية المطلوبة لتأكيد التشخيص قبل طلب عروض الأسعار."}
    if issues:
        return {"code": "repair", "text": "ابدأ بالإصلاحات حسب الأولوية من الأعلى خطورة، واطلب عروض أسعار من مقاولين."}
    return {"code": "none", "text": "لم تُرصد مشاكل واضحة. استمر بالصيانة الدورية."}


def finalize(report: dict, state: dict, labels, warnings) -> dict:
    """تنظيف التقرير وحساب التكاليف محلياً (المصدر الموثوق للأسعار هو الكود)."""
    report = _plain(report)
    clean = []
    for it in report.get("issues") or []:
        if not isinstance(it, dict):
            continue
        if it.get("severity") not in SEVERITIES:
            it["severity"] = "medium"
        res = estimate_cost(it.get("work_type"), it.get("quantity"))
        it["estimated_cost_jod"] = res["total_jod"] if res["ok"] else 0
        it["minimum_charge_applied"] = bool(res.get("minimum_charge_applied")) if res["ok"] else False
        if not state.get("has_previous"):
            it.pop("compared_to_previous", None)  # لا مقارنة بدون فحص سابق فعلي
        try:
            it["confidence"] = min(max(float(it.get("confidence", 0.5)), 0.0), 1.0)
        except (TypeError, ValueError):
            it["confidence"] = 0.5
        if "image_index" in it:
            try:
                it["image_index"] = int(it["image_index"])
            except (TypeError, ValueError):
                it.pop("image_index")
        clean.append(it)
    report["issues"] = clean
    report["overall_condition"] = report.get("overall_condition", "")
    missing = list(report.get("missing_info") or [])
    for p in state["photo_requests"]:
        if p not in missing:
            missing.append(p)
    report["missing_info"] = missing
    if any(i["severity"] == "urgent" for i in clean):
        report["needs_engineer"] = True
    report["needs_engineer"] = bool(report.get("needs_engineer", False))
    report["decision"] = decide(report)
    report["photos"] = labels
    report["warnings"] = warnings
    report["trace"] = state["trace"]
    report["model"] = MODEL
    return report


def _parse_json(text: str) -> dict:
    text = (text or "").strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    return json.loads(text)


# ---------------------------------------------------------------- الحلقة الرئيسية
def run_inspection(images, notes="", property_name=""):
    """images: قائمة (اسم المكان، bytes). يرجع dict التقرير أو يرمي AgentError."""
    parts, labels, warnings = _prepare_images(images)
    if not parts:
        raise AgentError(
            "ما في صور صالحة للتحليل. " + " ".join(warnings), "no_images"
        )
    parts.append(types.Part(text=(
        f"اسم العقار: {property_name or 'غير محدد'}\n"
        f"ملاحظات المستخدم: {notes or 'لا يوجد'}\n"
        "ابدأ الفحص."
    )))

    config = types.GenerateContentConfig(
        system_instruction=SYSTEM,
        tools=[types.Tool(function_declarations=TOOL_DECLARATIONS)],
        automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        temperature=0.2,
    )
    contents = [types.Content(role="user", parts=parts)]
    state = {"property_name": property_name, "trace": [], "photo_requests": [], "has_previous": False}
    nudged = False

    for turn in range(1, MAX_TURNS + 1):
        resp = _generate(contents, config)
        if not getattr(resp, "candidates", None):
            raise AgentError("الموديل ما رجّع رداً (ربما فلتر الأمان). جرب صورة ثانية.", "safety")
        calls = list(resp.function_calls or [])
        contents.append(resp.candidates[0].content)

        if not calls:
            # الموديل ردّ بنص بدل الأداة: نذكّره مرة، ثم نحاول قراءة JSON كخطة بديلة
            if not nudged:
                nudged = True
                state["trace"].append({"turn": turn, "tool": "(reminder)", "args": "", "result": "طُلب من الموديل استدعاء submit_report"})
                contents.append(types.Content(role="user", parts=[types.Part(text="استدعِ الأداة submit_report الآن بالتقرير النهائي.")]))
                continue
            try:
                return finalize(_parse_json(resp.text), state, labels, warnings)
            except Exception:
                raise AgentError(
                    "الموديل ما رجّع تقريراً بصيغة صالحة بعد عدة محاولات. جرب مرة ثانية أو بصور أوضح.",
                    "bad_output",
                )

        responses = []
        for call in calls:
            args = _plain(dict(call.args or {}))
            if call.name == "submit_report":
                state["trace"].append({"turn": turn, "tool": "submit_report", "args": f"{len(args.get('issues', []))} issues", "result": "تم تسليم التقرير"})
                return finalize(args, state, labels, warnings)
            result = _run_tool(call.name, args, state)
            state["trace"].append({"turn": turn, "tool": call.name, "args": _brief(args), "result": _brief(result)})
            responses.append(types.Part.from_function_response(name=call.name, response={"result": result}))
        contents.append(types.Content(role="user", parts=responses))

    raise AgentError(
        "الـ agent تجاوز الحد الأقصى للخطوات بدون تقرير نهائي. جرب مرة ثانية.", "bad_output"
    )

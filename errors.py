"""تصنيف أخطاء Gemini وتحويلها لرسائل مفهومة للمستخدم."""


class AgentError(Exception):
    def __init__(self, user_message, code="unknown", original=None):
        super().__init__(user_message)
        self.user_message = user_message
        self.code = code
        self.original = original


MESSAGES = {
    "auth": "مفتاح GEMINI_API_KEY غير موجود أو غير صالح. تأكد منه (ملف .env أو متغير البيئة) ثم أعد تشغيل التطبيق.",
    "not_found": "الموديل غير متاح. غيّر GEMINI_MODEL إلى موديل آخر من صفحة All models في AI Studio.",
    "quota": "وصلت حد الاستخدام المجاني (Rate limit). انتظر دقيقة وجرب مرة ثانية، أو قلل عدد الصور.",
    "busy": "خدمة Gemini مشغولة حالياً. جرب بعد قليل.",
    "safety": "الموديل رفض تحليل الصورة (فلتر الأمان). جرب صورة ثانية.",
    "bad_request": "الطلب غير صالح (ممكن صورة كبيرة أو تالفة). جرب صوراً أصغر.",
    "bad_output": "الموديل ما رجّع تقريراً بصيغة صالحة بعد عدة محاولات. جرب مرة ثانية أو بصور أوضح.",
    "no_images": "ما في صور صالحة للتحليل.",
    "unknown": "صار خطأ غير متوقع.",
}


def classify(e: Exception) -> str:
    low = str(e).lower()
    code = getattr(e, "code", None)
    if code in (401, 403) or any(k in low for k in ("api key", "api_key", "permission_denied", "unauthenticated")):
        return "auth"
    if code == 404 or "not_found" in low or "no longer available" in low:
        return "not_found"
    if code == 429 or "resource_exhausted" in low or "quota" in low:
        return "quota"
    if code in (500, 502, 503, 504) or any(k in low for k in ("unavailable", "overloaded", "deadline")):
        return "busy"
    if "safety" in low or "blocked" in low:
        return "safety"
    if code == 400:
        return "bad_request"
    return "unknown"


def is_retryable(e: Exception) -> bool:
    return classify(e) in ("quota", "busy")


def to_agent_error(e: Exception) -> AgentError:
    if isinstance(e, AgentError):
        return e
    code = classify(e)
    return AgentError(MESSAGES[code], code, e)

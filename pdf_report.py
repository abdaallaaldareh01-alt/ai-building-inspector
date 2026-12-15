"""توليد تقرير PDF بالعربية (reportlab + arabic-reshaper + python-bidi)."""
import io
from datetime import datetime
from pathlib import Path

import arabic_reshaper
from bidi.algorithm import get_display
from PIL import Image
from reportlab.lib.colors import HexColor, white
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import ImageReader
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

HERE = Path(__file__).parent
FONT_REG = [HERE / "fonts" / "DejaVuSans.ttf", Path("C:/Windows/Fonts/arial.ttf"),
            Path("C:/Windows/Fonts/tahoma.ttf"), Path("/Library/Fonts/Arial Unicode.ttf"),
            Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")]
FONT_BOLD = [HERE / "fonts" / "DejaVuSans-Bold.ttf", Path("C:/Windows/Fonts/arialbd.ttf"),
             Path("C:/Windows/Fonts/tahomabd.ttf")]

SEV = {  # لون، اسم عربي
    "urgent": ("#C62828", "عاجل"),
    "high": ("#EF6C00", "عالية"),
    "medium": ("#F9A825", "متوسطة"),
    "low": ("#2E7D32", "منخفضة"),
}
ORDER = {"urgent": 0, "high": 1, "medium": 2, "low": 3}


def _register_fonts():
    reg = next((p for p in FONT_REG if p.exists()), None)
    if not reg:
        raise RuntimeError("ما لقيت خط يدعم العربية. تأكد من وجود مجلد fonts مع DejaVuSans.ttf")
    bold = next((p for p in FONT_BOLD if p.exists()), reg)
    pdfmetrics.registerFont(TTFont("AR", str(reg)))
    pdfmetrics.registerFont(TTFont("AR-B", str(bold)))


def shape(text) -> str:
    return get_display(arabic_reshaper.reshape(str(text)), base_dir="R")


def wrap(text, font, size, max_w):
    lines = []
    for para in str(text).split("\n"):
        cur = ""
        for w in para.split():
            t = (cur + " " + w).strip()
            if pdfmetrics.stringWidth(shape(t), font, size) <= max_w:
                cur = t
            else:
                if cur:
                    lines.append(cur)
                cur = w
        lines.append(cur)
    return lines


class _Doc:
    def __init__(self, title):
        _register_fonts()
        self.buf = io.BytesIO()
        self.c = canvas.Canvas(self.buf, pagesize=A4)
        self.c.setTitle(title)
        self.W, self.H = A4
        self.M = 40
        self.page = 1
        self.y = self.H - self.M

    @property
    def right(self):
        return self.W - self.M

    @property
    def width(self):
        return self.W - 2 * self.M

    def new_page(self):
        self._footer()
        self.c.showPage()
        self.page += 1
        self.y = self.H - self.M

    def _footer(self):
        self.c.setFont("AR", 8)
        self.c.setFillColor(HexColor("#888888"))
        self.c.drawCentredString(self.W / 2, 22, shape(f"صفحة {self.page}"))

    def space(self, h):
        if self.y - h < self.M + 15:
            self.new_page()

    def text(self, txt, size=11, bold=False, color="#222222", indent=0, gap=4, lead=1.5):
        font = "AR-B" if bold else "AR"
        self.c.setFont(font, size)
        self.c.setFillColor(HexColor(color))
        for line in wrap(txt, font, size, self.width - indent):
            self.space(size * lead)
            self.y -= size * lead
            self.c.drawRightString(self.right - indent, self.y, shape(line))
        self.y -= gap

    def rule(self):
        self.y -= 4
        self.c.setStrokeColor(HexColor("#DDDDDD"))
        self.c.line(self.M, self.y, self.right, self.y)
        self.y -= 8

    def finish(self):
        self._footer()
        self.c.save()
        return self.buf.getvalue()


def build_pdf(report: dict, property_name: str = "", created_at: str = "", images=None) -> bytes:
    """images: قائمة (اسم، bytes) اختيارية لإرفاق الصور بالتقرير."""
    d = _Doc("تقرير فحص مبنى")
    c = d.c
    issues = sorted(report.get("issues", []), key=lambda i: ORDER.get(i.get("severity"), 9))
    total = sum((i.get("estimated_cost_jod") or 0) for i in issues)

    # الترويسة
    c.setFillColor(HexColor("#1F3A5F"))
    c.rect(0, d.H - 90, d.W, 90, stroke=0, fill=1)
    c.setFillColor(white)
    c.setFont("AR-B", 22)
    c.drawRightString(d.right, d.H - 45, shape("تقرير فحص مبنى"))
    c.setFont("AR", 11)
    meta = f"{property_name or 'مبنى بدون اسم'}  |  {created_at or datetime.now().strftime('%Y-%m-%d')}"
    c.drawRightString(d.right, d.H - 68, shape(meta))
    d.y = d.H - 110

    # الملخص
    d.text("الملخص", 14, True, "#1F3A5F")
    d.text(f"عدد المشاكل: {len(issues)}", 11)
    d.text(f"التكلفة التقريبية الإجمالية: {total:,.0f} دينار أردني", 11, True)
    eng = "نعم، يُنصح بفحص مهندس مختص" if report.get("needs_engineer") else "لا"
    d.text(f"هل يحتاج مهندس؟ {eng}", 11, True, "#C62828" if report.get("needs_engineer") else "#222222")
    d.text(report.get("overall_condition", ""), 11, gap=6)
    dec = report.get("decision")
    if dec:
        d.text(f"القرار المقترح: {dec.get('text', '')}", 11, True, "#1F3A5F", gap=6)
    d.rule()

    # المشاكل
    d.text("تفاصيل المشاكل", 14, True, "#1F3A5F")
    for n, it in enumerate(issues, 1):
        color, sev_name = SEV.get(it.get("severity"), ("#555555", "؟"))
        d.space(90)
        d.c.setFillColor(HexColor(color))
        d.c.circle(d.right - 5, d.y - 9, 5, stroke=0, fill=1)
        d.text(f"{n}. {it.get('type', '')} — {it.get('location', '')} ({sev_name})", 12, True, color, indent=16, gap=2)
        d.text(f"المشكلة: {it.get('description', '')}", 10, indent=16, gap=2)
        d.text(f"الإصلاح: {it.get('repair', '')}", 10, indent=16, gap=2)
        if it.get("compared_to_previous"):
            d.text(f"مقارنة بالفحص السابق: {it['compared_to_previous']}", 10, indent=16, gap=2)
        cost = it.get("estimated_cost_jod") or 0
        basis = f" ({it['quantity_basis']})" if it.get("quantity_basis") else ""
        if it.get("minimum_charge_applied"):
            basis += " — حد أدنى للأجرة"
        d.text(f"التكلفة التقريبية: {cost:,.0f} د.أ{basis} | الثقة: {float(it.get('confidence', 0)):.0%}", 9, color="#555555", indent=16, gap=8)

    # معلومات ناقصة
    if report.get("missing_info"):
        d.rule()
        d.text("معلومات أو صور ناقصة", 13, True, "#EF6C00")
        for m in report["missing_info"]:
            d.text(f"• {m}", 10, indent=8, gap=2)

    # الصور: شبكة من عمودين، بدون صفحة مستقلة
    if images:
        d.rule()
        d.text("الصور المرفقة", 14, True, "#1F3A5F", gap=8)
        gap, cols = 12, 3
        cell_w = (d.width - gap * (cols - 1)) / cols
        max_h = 150
        prepared = []
        for label, raw in images:
            img = Image.open(io.BytesIO(raw)).convert("RGB")
            img.thumbnail((700, 700))
            w, h = img.size
            sc = min(cell_w / w, max_h / h, 1.0)
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=80)
            prepared.append((label, buf.getvalue(), w * sc, h * sc))
        for r in range(0, len(prepared), cols):
            row = prepared[r:r + cols]
            row_h = max(p[3] for p in row) + 34
            d.space(row_h)
            top = d.y
            for ci, (label, data, dw, dh) in enumerate(row):
                x_right = d.right - ci * (cell_w + gap)
                d.c.drawImage(ImageReader(io.BytesIO(data)), x_right - dw, top - dh, dw, dh)
                d.c.setFont("AR", 9)
                d.c.setFillColor(HexColor("#555555"))
                d.c.drawRightString(x_right, top - dh - 12, shape(wrap(label, "AR", 9, cell_w)[0]))
            d.y = top - row_h + 8

    d.rule()
    d.text("هذا تقرير مبدئي مبني على الصور فقط، والكميات والتكاليف تقديرية، ولا يغني عن فحص ميداني من مهندس مختص.",
           9, color="#777777")
    return d.finish()

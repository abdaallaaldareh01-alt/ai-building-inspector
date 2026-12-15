import os

import pandas as pd
import streamlit as st

import db
from agent_gemini import MODEL, run_inspection
from errors import AgentError
from pdf_report import build_pdf

st.set_page_config(page_title="مفتش المباني", page_icon="🏠", layout="wide")
st.markdown("<style>html,body,[class*='css']{direction:rtl;text-align:right}</style>", unsafe_allow_html=True)

SEV = {"urgent": ("🔴", "عاجل"), "high": ("🟠", "عالية"), "medium": ("🟡", "متوسطة"), "low": ("🟢", "منخفضة")}
ORDER = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
TOOL_NAMES = {
    "get_previous_reports": "📚 قراءة الفحوصات السابقة",
    "estimate_cost": "💰 حساب التكلفة",
    "request_better_photo": "📷 طلب صورة أوضح",
    "submit_report": "📝 تسليم التقرير",
    "(reminder)": "🔁 تذكير الموديل",
}

with st.sidebar:
    st.header("⚙️ الإعدادات")
    st.write(f"الموديل: `{MODEL}`")
    if os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY"):
        st.success("مفتاح Gemini موجود")
    else:
        st.error("مفتاح GEMINI_API_KEY غير موجود. ضعه في ملف .env")
    st.caption("التقارير تنحفظ في inspections.db")


def show_report(report, key, property_name="", created_at="", images=None):
    issues = report.get("issues", [])
    c1, c2, c3 = st.columns(3)
    c1.metric("عدد المشاكل", len(issues))
    c2.metric("التكلفة التقريبية", f"{db.total_cost(report):,.0f} د.أ")
    c3.metric("يحتاج مهندس؟", "نعم ⚠️" if report.get("needs_engineer") else "لا")

    for w in report.get("warnings", []):
        st.warning(w)

    dec = report.get("decision")
    if dec:
        box = {"engineer": st.error, "more_photos": st.warning, "repair": st.info, "none": st.success}.get(dec["code"], st.info)
        box(f"**القرار المقترح:** {dec['text']}")

    st.subheader("الحالة العامة")
    st.write(report.get("overall_condition", ""))

    for it in sorted(issues, key=lambda x: ORDER.get(x.get("severity"), 9)):
        icon, name = SEV.get(it.get("severity"), ("⚪", "؟"))
        with st.expander(f"{icon} {it.get('type')} — {it.get('location')} ({name})", expanded=it.get("severity") == "urgent"):
            st.write(f"**المشكلة:** {it.get('description')}")
            st.write(f"**الإصلاح:** {it.get('repair')}")
            if it.get("compared_to_previous"):
                st.write(f"**مقارنة بالفحص السابق:** {it['compared_to_previous']}")
            basis = f" ({it['quantity_basis']})" if it.get("quantity_basis") else ""
            if it.get("minimum_charge_applied"):
                basis += " — حد أدنى للأجرة"
            st.write(f"**التكلفة التقريبية:** {(it.get('estimated_cost_jod') or 0):,.0f} د.أ{basis}")
            st.progress(float(it.get("confidence", 0)), text=f"الثقة: {float(it.get('confidence', 0)):.0%}")

    if report.get("missing_info"):
        st.warning("معلومات / صور ناقصة:\n\n" + "\n".join(f"- {m}" for m in report["missing_info"]))

    if report.get("trace"):
        with st.expander("🛠️ سجل عمل الـ agent (الأدوات التي استدعاها)"):
            st.dataframe(pd.DataFrame([{
                "الخطوة": t["turn"], "الأداة": TOOL_NAMES.get(t["tool"], t["tool"]),
                "المدخلات": t["args"], "النتيجة": t["result"]} for t in report["trace"]]),
                hide_index=True, width="stretch")

    st.info("هذا تقرير مبدئي مبني على الصور فقط، ولا يغني عن فحص مهندس مختص.")
    try:
        st.download_button("📄 حمّل التقرير PDF", build_pdf(report, property_name, created_at, images),
                           file_name="inspection_report.pdf", mime="application/pdf", key=f"pdf_{key}")
    except Exception as e:
        st.error(f"تعذر إنشاء PDF: {e}")


def issue_keys(report):
    return {(i.get("type", "").strip(), i.get("location", "").strip()) for i in report.get("issues", [])}


st.title("🏠 مفتش المباني بالذكاء الاصطناعي")
tab_new, tab_hist = st.tabs(["🔍 فحص جديد", "🗂️ السجل والمقارنة"])

# ---------------- فحص جديد ----------------
with tab_new:
    prop = st.text_input("اسم المبنى أو العقار", placeholder="مثال: شقة عمان - الدوار السابع",
                         help="نفس الاسم في كل فحص يخلي الـ agent يقارن مع فحوصاتك السابقة.")
    files = st.file_uploader("صور المبنى (حتى 10 صور)", type=["jpg", "jpeg", "png", "webp"], accept_multiple_files=True)
    labels = []
    if files:
        cols = st.columns(min(len(files), 4))
        for i, f in enumerate(files):
            with cols[i % len(cols)]:
                st.image(f, width="stretch")
                labels.append(st.text_input("المكان", key=f"l{i}", placeholder="مثال: حمام / سقف المطبخ"))
    notes = st.text_area("ملاحظات (اختياري)", placeholder="عمر المبنى، شكاوى معينة، هل المشكلة تكبر مع الوقت؟")

    if st.button("🔍 افحص", type="primary", disabled=not files):
        imgs = [(labels[i] or f.name, f.getvalue()) for i, f in enumerate(files)]
        with st.spinner("الـ agent يحلل الصور ويستدعي الأدوات... (قد ياخذ حتى دقيقة)"):
            try:
                rep = run_inspection(imgs, notes, prop)
                rid = db.save_report(prop, rep)
                st.session_state["last"] = {"report": rep, "images": imgs, "prop": prop, "id": rid}
            except AgentError as e:
                st.session_state.pop("last", None)
                st.error(e.user_message)
                if e.original:
                    with st.expander("تفاصيل تقنية"):
                        st.code(str(e.original))
            except Exception as e:  # حماية أخيرة: التطبيق ما ينهار
                st.session_state.pop("last", None)
                st.error("صار خطأ غير متوقع. جرب مرة ثانية.")
                with st.expander("تفاصيل تقنية"):
                    st.code(repr(e))

    last = st.session_state.get("last")
    if last:
        st.divider()
        st.success(f"انحفظ التقرير في السجل (رقم {last['id']}).")
        show_report(last["report"], "last", last["prop"], images=last["images"])

# ---------------- السجل ----------------
with tab_hist:
    props = db.list_properties()
    if not props:
        st.info("ما في تقارير محفوظة بعد. سوّ فحص جديد وبينحفظ هنا تلقائياً.")
    else:
        sel = st.selectbox("العقار", ["الكل"] + props)
        rows = db.list_reports(None if sel == "الكل" else sel)
        df = pd.DataFrame(rows).rename(columns={
            "id": "الرقم", "property_name": "العقار", "created_at": "التاريخ",
            "issues_count": "المشاكل", "total_cost": "التكلفة (د.أ)", "needs_engineer": "مهندس؟"})
        df["مهندس؟"] = df["مهندس؟"].map({1: "نعم", 0: "لا"})
        st.dataframe(df, hide_index=True, width="stretch")

        if sel != "الكل" and len(rows) >= 2:
            st.subheader("تطور الحالة مع الزمن")
            hist = pd.DataFrame(rows[::-1])
            st.line_chart(hist.set_index("created_at")[["total_cost", "issues_count"]].rename(
                columns={"total_cost": "التكلفة (د.أ)", "issues_count": "عدد المشاكل"}))

            st.subheader("مقارنة فحصين")
            ids = [r["id"] for r in rows]
            fmt = {r["id"]: f"#{r['id']} — {r['created_at']}" for r in rows}
            a, b = st.columns(2)
            old_id = a.selectbox("الأقدم", ids, index=len(ids) - 1, format_func=fmt.get, key="cmp_old")
            new_id = b.selectbox("الأحدث", ids, index=0, format_func=fmt.get, key="cmp_new")
            if old_id != new_id:
                ko = issue_keys(db.get_report(old_id)["report"])
                kn = issue_keys(db.get_report(new_id)["report"])
                fmt_set = lambda s: " ، ".join(f"{t} — {l}" for t, l in s) or "لا يوجد"
                st.write(f"**🆕 مشاكل جديدة ({len(kn - ko)}):** {fmt_set(kn - ko)}")
                st.write(f"**✅ مشاكل ما عادت ظاهرة ({len(ko - kn)}):** {fmt_set(ko - kn)}")
                st.write(f"**⏳ مشاكل مستمرة ({len(ko & kn)}):** {fmt_set(ko & kn)}")
                st.caption("المقارنة تعتمد على تطابق نوع المشكلة ومكانها نصياً، فقد تختلف الصياغة بين فحصين لنفس المشكلة.")

        st.divider()
        st.subheader("عرض تقرير")
        label_of = {r["id"]: f"#{r['id']} — {r['property_name']} — {r['created_at']}" for r in rows}
        pick = st.selectbox("اختر تقرير", list(label_of), format_func=label_of.get, key="pick")
        rec = db.get_report(pick)
        if rec:
            show_report(rec["report"], f"h{pick}", rec["property_name"], rec["created_at"])
            if st.button("🗑️ احذف هذا التقرير", key=f"del{pick}"):
                db.delete_report(pick)
                st.rerun()

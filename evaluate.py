"""
تقييم الـ agent على مجلد صور مصنّفة.

بنية المجلد (أسماء المجلدات = التصنيف الصحيح):
    dataset/
        crack/   *.jpg
        mold/    *.jpg
        damp/    *.jpg      (أو seepage)
        peel/    *.jpg      (أو peeling)
        normal/  *.jpg      (صور سليمة بدون عيوب)

التشغيل:
    python evaluate.py dataset --limit 5 --delay 10
ينتج: results.csv و metrics.json
"""
import argparse
import csv
import json
import time
from collections import defaultdict
from pathlib import Path

ALIASES = {
    "crack": "crack", "cracks": "crack",
    "mold": "mold", "mould": "mold",
    "damp": "damp", "dampness": "damp", "seepage": "damp", "water_seepage": "damp", "leak": "damp",
    "peel": "peel", "peeling": "peel", "peeling_paint": "peel", "blister": "peel",
    "normal": "normal", "healthy": "normal", "no_defect": "normal",
}
WORK_TYPE_TO_CAT = {
    "crack_repair": "crack", "mold_treatment": "mold",
    "damp_treatment": "damp", "roof_waterproofing": "damp", "plumbing_repair": "damp",
    "repaint": "peel", "plaster_repair": "peel",
}
KEYWORDS = {
    "crack": ("تشقق", "crack", "شق"),
    "mold": ("عفن", "mold", "mould", "فطر"),
    "damp": ("رطوب", "تسرب", "damp", "seep", "leak"),
    "peel": ("تقشر", "دهان", "peel", "paint", "blister"),
}
IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def predicted_categories(report: dict) -> set:
    cats = set()
    for it in report.get("issues", []):
        cat = WORK_TYPE_TO_CAT.get(it.get("work_type"))
        if not cat:
            text = f"{it.get('type', '')} {it.get('description', '')}".lower()
            for c, kws in KEYWORDS.items():
                if any(k in text for k in kws):
                    cat = c
                    break
        if cat:
            cats.add(cat)
    return cats


def is_correct(expected: str, predicted: set) -> bool:
    if expected == "normal":
        return len(predicted) == 0
    return expected in predicted


def score(rows: list[dict]) -> dict:
    ok_rows = [r for r in rows if not r.get("error")]
    per = defaultdict(lambda: [0, 0])
    for r in ok_rows:
        per[r["expected"]][1] += 1
        per[r["expected"]][0] += int(r["correct"])
    normal = per.get("normal", [0, 0])
    return {
        "images_total": len(rows),
        "images_failed": len(rows) - len(ok_rows),
        "accuracy": round(sum(v[0] for v in per.values()) / max(sum(v[1] for v in per.values()), 1), 3),
        "per_class_recall": {k: round(v[0] / v[1], 3) for k, v in per.items() if v[1]},
        "false_positive_rate_on_normal": round(1 - normal[0] / normal[1], 3) if normal[1] else None,
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("root")
    ap.add_argument("--limit", type=int, default=5, help="أقصى عدد صور لكل فئة")
    ap.add_argument("--delay", type=float, default=10, help="ثواني انتظار بين الصور (حد الاستخدام المجاني)")
    args = ap.parse_args()

    from agent_gemini import run_inspection
    from errors import AgentError

    rows = []
    for folder in sorted(Path(args.root).iterdir()):
        expected = ALIASES.get(folder.name.lower())
        if not folder.is_dir() or not expected:
            continue
        files = [p for p in sorted(folder.iterdir()) if p.suffix.lower() in IMG_EXT][: args.limit]
        for p in files:
            row = {"file": str(p), "expected": expected, "predicted": "", "correct": False,
                   "max_severity": "", "cost_jod": 0, "seconds": 0, "error": ""}
            t0 = time.time()
            try:
                rep = run_inspection([(folder.name, p.read_bytes())])
                pred = predicted_categories(rep)
                row.update(predicted="|".join(sorted(pred)), correct=is_correct(expected, pred),
                           cost_jod=sum(i.get("estimated_cost_jod", 0) for i in rep["issues"]))
                sev = [i["severity"] for i in rep["issues"]]
                row["max_severity"] = next((s for s in ("urgent", "high", "medium", "low") if s in sev), "")
            except AgentError as e:
                row["error"] = e.user_message
            except Exception as e:
                row["error"] = str(e)
            row["seconds"] = round(time.time() - t0, 1)
            rows.append(row)
            print(f"{p.name}: expected={expected} predicted={row['predicted'] or '-'} "
                  f"{'OK' if row['correct'] else 'X'} {row['error']}")
            time.sleep(args.delay)

    if not rows:
        print("ما لقيت صور. تأكد من بنية المجلد (انظر أعلى الملف).")
        return
    with open("results.csv", "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    m = score(rows)
    Path("metrics.json").write_text(json.dumps(m, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(m, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

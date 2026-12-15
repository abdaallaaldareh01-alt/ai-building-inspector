# AI Building Inspector Agent (MVP)

An AI agent that analyzes photos of a building, detects defects (cracks, dampness, mold, leaks, peeling paint…),
estimates repair costs, decides the next step, and produces a PDF report. Every inspection is saved so the
building's condition can be tracked and compared over time.

Built for **AI Studio – Phase 4: Development and MVP Implementation**.

## What the agent does

1. **Perceives** – reads building photos (Gemini multimodal model).
2. **Reasons & acts** – runs a tool-calling loop (up to 8 steps):

| Tool | Purpose |
|---|---|
| `get_previous_reports` | Reads earlier inspections of the same property from SQLite to tell new vs. recurring vs. worsening issues |
| `estimate_cost` | Computes repair cost (JOD) from a price table; the model corrects its own quantities if the result looks wrong |
| `request_better_photo` | Asks for a clearer photo instead of guessing |
| `submit_report` | Delivers the structured final report |

3. **Decides** – severity per issue, whether an engineer is needed, and a next-step decision
   (`engineer` / `more_photos` / `repair` / `none`).
4. **Acts** – saves the report to the database and generates a downloadable Arabic PDF.

```mermaid
flowchart LR
    U[User: photos + property name] --> UI[Streamlit UI]
    UI --> A[Agent loop - Gemini]
    A <-->|function calls| T{Tools}
    T --> DB[(SQLite history)]
    T --> P[Price table]
    A --> R[Report + decision]
    R --> DB
    R --> PDF[PDF report]
    R --> UI
```

Prices are always **recomputed in code** after the model answers, so the final numbers never depend on the model's arithmetic.

## Quick start

```bash
pip install -r requirements.txt
copy .env.example .env      # Windows   (Mac/Linux: cp .env.example .env)
# edit .env and put your Gemini API key (free key: https://aistudio.google.com/apikey)
streamlit run app.py
```

Open http://localhost:8501, enter a property name, upload photos, label each photo (e.g. "bathroom"), and press **افحص**.

## Error handling & recovery

- Retries with back-off on rate limits (429) and server overload (503); optional `GEMINI_FALLBACK_MODEL`.
- Friendly Arabic messages for: invalid key, unavailable model, quota, safety block, bad output.
- Corrupt / oversized / extra images are skipped with a visible warning instead of crashing.
- If the model answers in plain text, it is reminded once to call `submit_report`, then a JSON fallback parser is tried.
- Model output is sanitized (unknown severity, invalid work type, out-of-range confidence).
- The UI never crashes: any unexpected error is caught and shown with technical details in a collapsible section.

## Tests & evaluation

```bash
pip install -r requirements-dev.txt
python -m pytest -q tests          # 27 tests, no API key needed (uses a fake Gemini client)
```

Accuracy evaluation on labeled images (needs an API key):

```
dataset/
  crack/  mold/  damp/  peel/  normal/     <- folder name = correct label
```
```bash
python evaluate.py dataset --limit 5 --delay 10
```
Produces `results.csv` and `metrics.json` (accuracy, per-class recall, false-positive rate on healthy images).
Suggested public datasets: Kaggle wall-defect sets (mold/peel/crack/seepage/blister), BD3 (GitHub), Roboflow Universe building-defect sets. Check each license.

## Project structure

```
app.py            Streamlit UI (new inspection + history/comparison)
agent_gemini.py   Agent loop, tools, system prompt, decision logic
pricing.py        Price table and cost calculation
errors.py         Error classification and user-friendly messages
db.py             SQLite history
pdf_report.py     Arabic PDF generation (bundled DejaVu font in fonts/)
evaluate.py       Accuracy evaluation script
tests/            Unit and integration tests
LIMITATIONS.md    Known limitations and remaining work
DEMO_SCRIPT.md    Script for the demo video
```

## Publishing to GitHub (safely)

```bash
git init
git add .
git status            # make sure .env and inspections.db are NOT listed
git commit -m "AI Building Inspector MVP"
git branch -M main
git remote add origin https://github.com/<your-user>/<repo>.git
git push -u origin main
```
`.env` is in `.gitignore`. If you ever commit a key by mistake, delete the key in AI Studio and create a new one.

## Disclaimer

Reports are preliminary and based on photos only. They do not replace an on-site inspection by a qualified engineer.

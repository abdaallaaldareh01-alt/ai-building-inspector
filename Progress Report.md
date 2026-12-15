# Development Progress Report: AI Building Inspector Agent (MVP)

AI Studio, Phase 4: Development and MVP Implementation

## 1. Summary

The MVP is a working AI agent that takes photos of a building, detects visible defects, estimates repair costs, decides the next step, and produces an Arabic PDF report. Every inspection is saved so the condition of the same property can be compared over time.

Stack: Python, Streamlit (UI), Google Gemini (multimodal model with function calling), SQLite (history), ReportLab (PDF).

## 2. Requirements coverage

| Phase 4 requirement | Status | Where |
|---|---|---|
| Main components of the agent | Done | `agent_gemini.py`, `app.py`, `db.py`, `pricing.py`, `pdf_report.py` |
| Integrate models, tools, APIs, data | Done | Gemini API, 4 tools, SQLite history, price table |
| Reasoning, decisions, action execution | Done | Tool-calling loop (max 8 turns); severity per issue; decision: engineer / more_photos / repair / none; saves report and generates PDF |
| One complete real-world workflow | Done | Upload photos, label rooms, inspect, view report, download PDF, re-inspect same property, compare |
| Error handling and recovery | Done | See section 4 |
| Limitations and remaining tasks | Done | `LIMITATIONS.md` |

## 3. Agent design

1. Perceive: the model reads all photos with their room labels.
2. Reason and act through tools:
   - `get_previous_reports`: reads earlier inspections to mark issues as new, recurring, or worsening.
   - `estimate_cost`: computes the cost from a price table; the model corrects quantities when a result looks wrong.
   - `request_better_photo`: asks for a clearer photo instead of guessing.
   - `submit_report`: delivers the structured final report and ends the loop.
3. Decide: severity (low, medium, high, urgent), whether an engineer is needed, and the next step.
4. Act: save to SQLite and generate the PDF.

Design choice: final prices are recomputed in code, so they never depend on the model's arithmetic.

## 4. Error handling and recovery

- Retries with back-off on 429 and 503, plus an optional fallback model.
- Clear Arabic messages for invalid key, unavailable model, quota, safety block, and bad output.
- Corrupt, oversized, or extra images are skipped with a warning.
- If the model replies in plain text, it is reminded once to call `submit_report`; a JSON fallback parser follows.
- Model output is sanitized (unknown severity, invalid work type, confidence out of range).
- The UI catches unexpected errors and shows details in a collapsible section.

## 5. Testing and evaluation

- 27 automated tests pass without an API key (fake Gemini client).
- Accuracy run on 12 labeled images (crack, peel, normal): 91.7% accuracy (11/12), crack recall 100%, normal recall 100%, peel recall 66.7% (one peel image was labeled damp), false-positive rate on normal images 0%.
- Caveat: 12 images and 3 classes is a smoke test, not a reliable accuracy estimate. Mold and damp classes were not evaluated.

## 6. Current limitations

- Diagnosis comes from a general vision model, not one trained on building defects.
- Quantities (m, m2) are estimated from photos, so costs are rough.
- The price table is a placeholder in JOD, not market data.
- The agent flags suspected structural problems but cannot assess them; an engineer must inspect.
- Free-tier rate limits appear quickly because photos are re-sent at every agent step.
- History comparison matches issues by text, so it is approximate.
- Photos are not stored, history is a local SQLite file, and the UI is Arabic only.

## 7. Remaining tasks

1. Evaluate on at least 100 labeled images covering all classes, then tune the prompt from the errors.
2. Replace placeholder prices with real local contractor prices.
3. Store photos with each report.
4. Annotate defects on photos.
5. Use structured issue IDs for history comparison.
6. Add user accounts and cloud storage.
7. Add English UI and reports.

## 8. Deliverables

- Functional prototype: `streamlit run app.py`
  - Source code: https://github.com/abdaallaaldareh01-alt/ai-building-inspector
- Demo video: 3 to 4 minutes, following `DEMO_SCRIPT.md`
- This report

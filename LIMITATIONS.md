# Current Limitations and Remaining Work

## Known limitations

| Area | Limitation | Impact |
|---|---|---|
| Accuracy | Diagnosis comes from a general-purpose vision model, not a model trained on building defects. Not yet validated on a large labeled set. | May miss subtle defects or over-report; always verify |
| Quantities | Sizes (m, m²) are estimated from photos using reference objects (doors, ceiling height). | Costs are rough (can be off by a wide margin) |
| Prices | Price table is a placeholder in JOD, not real market data; minimum job charge is a fixed assumption. | Costs are indicative only |
| Structural safety | The agent flags suspected structural problems but cannot assess them. | An engineer must inspect anything marked urgent |
| Image quality | Blurry, dark, or distant photos reduce reliability. The agent asks for better photos but cannot verify the user's retake. | Needs good photos |
| Free API tier | Each inspection makes several model calls (one per agent step) and re-sends the photos each time. | Rate limits (429) appear quickly with many images |
| Privacy | On the free Gemini tier, inputs may be used by Google to improve its products. | Avoid sensitive photos |
| History comparison | New vs. resolved issues are matched by text (type + location), so wording differences can cause false matches. | Comparison is approximate |
| Storage | History is a local SQLite file; photos are not stored in the database (PDFs from history have no photos). | Single user, single machine |
| Language | UI, prompts and reports are Arabic only. | — |
| Model names | Gemini model names change; an unavailable model needs `GEMINI_MODEL` to be updated. | Config change only |

## Remaining development tasks

1. Run `evaluate.py` on a larger labeled set (≥ 100 images) and report accuracy / false-positive rate; tune the prompt from the errors.
2. Replace the price table with real local contractor prices (or let users edit prices in the UI).
3. Store photos with each report so PDFs from history include them.
4. Annotate photos (bounding boxes around detected defects).
5. Use structured matching (issue IDs / embeddings) for history comparison.
6. Add user accounts and cloud storage for multi-user deployment.
7. Add English UI/reports and Arabic/English toggle.
8. Compare with a fine-tuned defect-detection model as a second opinion.

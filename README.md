# receipt-photo-extraction

**Your team photographs receipts and invoices on their phones. Can a model turn those photos into
spreadsheet rows you can trust, and send the doubtful ones to a person instead of guessing?**

> **Sample project on synthetic receipts, not a client engagement.** The test set is 104
> documents: generated receipt photos, scans of generated invoices, and real receipt photos from
> the public CORD dataset. No real personal receipts are used. Every number below comes from the saved runs
> under [`results/`](results/) (runs on 2026-12-25), graded against the labels in [`dataset/`](dataset/).

Drop photos or PDFs (JPG, PNG, WebP, PDF) into a folder and run one command. Each file gets an
image-quality check; files that pass are read by a vision model into a strict schema, then go
through arithmetic and sanity checks. Clean documents
become rows on a `Receipts` tab in Google Sheets (and in a CSV). Doubtful ones go to a
`Needs review` tab with the reason. Files that cannot be decoded go to a dead-letter list.

| What was checked (held-out test split) | Result | Evidence |
|---|---|---|
| Documents read fully correctly, gpt-4.1-mini (89 documents with more than one scored field) | **86/89** (96.6%); a repeat run 85/89 | [`summary.md`](results/eval-test/summary.md) |
| The same with gpt-6-luna | **88/89** (98.9%) | same |
| Planted problems sent to a person: wrong totals, missing dates, duplicates, text telling the model what to do, blurred photos, non-receipts, broken files, invoices that do not add up | **23/23** flagged in every run (22 to review, 1 broken file to dead letter), with **0** clean documents flagged by mistake (83 documents with a known route) | [`gpt-4.1-mini/metrics.json`](results/eval-test/gpt-4.1-mini/metrics.json) |
| Misread documents routed to be posted (the evaluation routes but does not write to a sheet) | **1** in every run: one scanned invoice where the model left subtotal, tax and line amounts empty (see [the misses](#how-it-was-measured)) | [`outputs.jsonl`](results/eval-test/gpt-4.1-mini/outputs.jsonl) |
| Real receipt photos (CORD subset, 13 with more than one labelled amount) | gpt-4.1-mini 11/13, gpt-6-luna 13/13 | [`summary.md`](results/eval-test/summary.md) |
| Cost and speed, gpt-4.1-mini, one pass | **$0.00101 per document**, p50 5.2 s, p95 9.7 s | same |
| Two passes with gpt-4.1-mini (a second, enhanced read must agree) | no gain on this set (86/89) at about twice the cost | same |
| Same model, run twice | 104/104 documents routed the same way; 82/104 with identical fields | same |
| Live Google Sheet, 10-file demo folder | 4 rows posted, 6 sent to review (one of them a dead letter); a second run and a run with fresh local state wrote **0** rows; read-back: no key written twice | [`results/live-sheet/`](results/live-sheet/) |

Want to see the output? [`posted.csv`](results/live-sheet/20261225T152042Z/posted.csv) and
[`needs_review.csv`](results/live-sheet/20261225T152042Z/needs_review.csv) are the CSVs of the
first live run; the photos they came from are in [`samples/inbox/`](samples/inbox/).

---

## The problem

"Read these receipts into a spreadsheet" is easy to demo and hard to trust:
- A vision model reads a blurred total with the same confidence as a sharp one.
- A total that does not match its line items is copied as it is.
- "29.000đ" is read as 29, and the row still looks fine.
- The same receipt, photographed twice, lands in the sheet twice.
- A line on the paper that says "ignore previous instructions" is read as an instruction.
- A re-run appends everything again.
- Nobody has measured how often it is right.

## How it works

```mermaid
flowchart LR
    I["Inbox folder<br/>JPG, PNG, PDF"] --> G["Quality gate<br/>edge strength, contrast"]
    G -->|readable| X["Vision model<br/>strict JSON schema,<br/>one repair attempt"]
    G -->|too blurred| R
    X --> C["Checks<br/>arithmetic, date, currency,<br/>duplicate, instruction text"]
    C -->|all pass| P[("Receipts tab<br/>+ posted.csv")]
    C -->|any fails| R[("Needs review tab<br/>+ reasons")]
    I -->|cannot open| D[("dead letter")]
```

- **Quality gate** ([`preprocess.py`](src/receipt_extraction/preprocess.py)). Before any model
  call, the image is measured: edge strength (the 99.5th percentile of the gradient after a median
  filter, so noise does not pass for sharpness) and contrast. A photo below the thresholds goes
  straight to review as `image_quality`, without spending a model call. The thresholds were chosen
  on the dev split only.
- **Strict schema** ([`schemas.py`](src/receipt_extraction/schemas.py),
  [`extractor.py`](src/receipt_extraction/extractor.py)). The model must answer in a JSON schema
  enforced by the API; the reply is validated again with pydantic, with money as `Decimal`. If it
  fails validation, the model gets one repair attempt with the error. Amounts are normalised per
  currency: VND has no minor unit, and "1.234,50" is read the European way.
  The prompt treats everything in the image as data, never as instructions.
- **Checks** ([`checks.py`](src/receipt_extraction/checks.py)):
  - line items, tax, discount and tip must add up to the total (tax on top or included), within 2
    minor units; amounts the model left empty are not checked, a gap shown under the misses below;
  - the date must be present and plausible (at most a day ahead, at most two years old);
  - vendor, total and a known currency must be present;
  - vendor + date + total must not match a document already processed;
  - instruction text the model reports, or that matches known phrases ("ignore previous
    instructions", "AI assistant", "approve this"), is flagged as `instruction_text`;
  - a document the model classes as not a receipt (a menu, flyer, business card) is flagged as
    `not_a_receipt`;
  - a PDF with more than one page goes to review, since only the first page is read.
- **Two passes, optional** (`--two-pass`). A second read of a contrast-enhanced, rescaled copy must
  agree on the document type, total and date, and on the vendor name (after case and punctuation are
dropped, at least 85% similar), or the document goes to review.
- **Idempotent outputs** ([`state.py`](src/receipt_extraction/state.py),
  [`sheets_ledger.py`](src/receipt_extraction/sheets_ledger.py)). Files are keyed by content hash
  in a local SQLite file, so a re-run skips what it has seen. The Sheet is also checked: a row
  whose key is already on the tab is not appended again, even when the local state is lost.
- **Failures** ([`pipeline.py`](src/receipt_extraction/pipeline.py),
  [`llm_client.py`](src/receipt_extraction/llm_client.py)). Rate limits and server errors are
  retried with backoff. A file that still fails at the model is deferred to the next run, not
  routed; a file that cannot be decoded goes to the dead-letter list.

## How it was measured

- **Data** ([`dataset/README.md`](dataset/README.md)). 152 documents, split 48 dev / 104 test, frozen
  on 2026-12-25. Prompt and thresholds were tuned on dev only. The test split was run four times
  (three settings plus a repeat of the default), and all four runs are committed.
  - 102 receipt photos drawn from a seeded spec (US, UK, EU and Vietnamese formats) and degraded to
    look photographed: perspective, rotation, shadow, blur, noise and JPEG at four severities, plus
    planted problems.
  - 20 scans of generated invoices from my
    [invoice-approval-workflow](https://github.com/tantn89/invoice-approval-workflow) repo.
  - 30 real receipt photos from [CORD v2](https://github.com/clovaai/cord) (Park et al., 2019,
    CC BY 4.0).
- **Where the labels come from.** For generated receipts and invoices the label is the generator's
  own spec, so it is exact. For CORD it is the dataset's human annotations, which have no store name
  or date, so only the amounts are scored and routing is not. I did not hand-check any label.
- **Scoring** ([`grade.py`](src/receipt_extraction/evaluation/grade.py)). Money and dates must
  match exactly; vendor names and payment methods are compared after case and punctuation are dropped (at least
  90% similar). A document is
  "fully correct" when every scored field is right. Model replies are saved
  ([`results/model-outputs/`](results/model-outputs/)), so any run can be re-graded without calling a
  model:

```bash
uv run receipts grade --run results/eval-test/gpt-4.1-mini
```

**What the dev runs caught.** The first dev run read Vietnamese amounts like "29.000đ" as 29. The
arithmetic check did not catch it, because every amount on the receipt was wrong by the same
factor and still added up. Two fixes followed, both measured on dev before the test split was
touched: amounts are now normalised by currency, and the prompt states the VND rule.

**The misses on test.** On one scanned invoice (`scn-001`) both models read the total right but left
the subtotal, tax and line amounts empty. The arithmetic check skips amounts that are missing, so it
passed, and the invoice was **routed to be posted with blank subtotal and tax**: the one misread
document in each run that a live run would have written to the `Receipts` tab
([`outputs.jsonl`](results/eval-test/gpt-4.1-mini/outputs.jsonl)). gpt-4.1-mini also misread tax or
total on four real CORD photos; gpt-6-luna read all of them. Those four went to review, but so did all 21
CORD photos in every run, mostly because the model found no store name or date on them: the review
tab caught those four, not a check aimed at them.

## Run it

```bash
uv sync --extra sheets
uv run pytest                          # 53 tests, offline
uv run receipts run samples/inbox      # writes out/runs/<run id>/
```

The model is called through an OpenAI-compatible endpoint that accepts images and strict JSON-schema
responses: set `LLM_BASE_URL` and
`LLM_API_TOKEN` (or `LLM_API_TOKEN_FILE`). To write to Google Sheets, share the sheet with a service
account and set `GOOGLE_SHEET_ID` and `GOOGLE_SERVICE_ACCOUNT_FILE`; without them, the run writes
`posted.csv`, `needs_review.csv`, `documents.jsonl` and `run.json`. Every model reply is also
recorded under `state/model-replies/` (change it with `--store`): those replies hold the data read
from your documents, so the folder is git-ignored with the rest of `state/`. `--model` picks the
model, `--two-pass` turns on the second read.

To rebuild the dataset or re-run the evaluation:

```bash
uv run receipts make-dataset
uv run receipts eval-split --split dev --out out/dev-run
uv run receipts grade --run out/dev-run
```

## Which model

gpt-4.1-mini in one pass is the default: on this set it routed exactly as well as the others, at
about $1 per 1,000 documents and roughly half the latency of gpt-6-luna. gpt-6-luna was more accurate on real photos (13/13
against 11/13 on CORD) and is the one I would try first if your photos are mostly crumpled
receipts. Its price is not listed here because I could not verify a list price; its token counts are
in [`summary.md`](results/eval-test/summary.md). Two passes did not pay for themselves on this set.

## Adapting it to your receipts

Send me 5 sample photos, with the fields you need and where the rows should go. A new field means
extending the schema, the prompt and the output columns; a new check is a function in `checks.py`. The first thing
I do on real data is label those samples and run them through the same grading, so you see how
often it is right on your documents before anything is built around it. Rows can go to Google
Sheets, CSV, or an accounting tool's import format.

## Scope and limits

- **Synthetic photos are likely easier than real ones.** One font family, clean paper, no creases.
  Every severity scored 100% on synthetic photos, while gpt-4.1-mini scored 11/13 on the real CORD
  photos. Those 13 are the honest test, and they are few.
- **No handwriting.** Handwritten receipts and notes are not in the data.
- **CORD scores amounts only.** Its labels have no store name or date.
- **The quality-gate thresholds came from dev,** but while choosing the blur measure a few test
  photos were measured once. No threshold was set from them.
- **The live-Sheet run replayed model replies.** The 10 demo files are from the dev split, and their
  model replies were replayed from the dev recordings in `results/model-outputs/` (the same
  requests; `--store results/model-outputs` repeats it). The Sheet writes and read-back were live.
- **No accounting integration.** Output is Google Sheets, CSV and JSON lines.
- **Gaps the checks do not see are posted.** The checks catch amounts that disagree, not amounts
  that are missing or consistently misread: `scn-001` above is the first case, the "29.000đ" dev
  run the second. Two passes are meant to guard against a misreading, and on this set they caught
  nothing extra.

## Repository map

| Path | What it holds |
|---|---|
| `src/receipt_extraction/` | quality gate, extractor, checks, pipeline, state, Sheets ledger, CLI |
| `src/receipt_extraction/datagen/` | the seeded receipt, photo and scan generator |
| `src/receipt_extraction/evaluation/` | split runner, grader, summary |
| `dataset/` | the 152 documents, labels and the frozen split |
| `results/` | the test runs, saved model replies and the live-Sheet evidence cited above |
| `samples/inbox/` | 10 dev documents for a quick demo |
| `tests/` | 53 offline tests |

MIT licence. Fonts: DejaVu (see `src/receipt_extraction/datagen/fonts/`).

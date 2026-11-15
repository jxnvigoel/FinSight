# FinSight

Upload a company's annual report (PDF, Excel or CSV) and get its figures read, checked against each other, and linked back to where they are printed. Then see the ratios, trends and what changed since last year, a health card, red flags (with the Beneish and Altman scores) and a summary in plain words, each traced back to the figures behind it. **Look into it** on a red flag tests what could be behind it and shows where the money went, step by step. The **Claims** tab holds what management says in its letters against the accounts. Press **Ask** on any company screen to ask about a figure, a ratio, why something changed or what a part of the report says, and keep asking; "What is ROCE?" explains the term with the company's own numbers.

**What if** reworks the latest year after a change: move a slider, or ask "what if revenue falls 15%, or costs rise 5 points?", and see profit, cash, debt and red flags before and after. **Compare** sets two companies side by side and says who is ahead on what. **Download** gives the whole analysis as an investor summary (PDF) and the figures as Excel.

Upload two or more years of the same company for trends: the reports are merged into one history.

Everything runs on this laptop. Reports, the database and all figures stay in `data/`.

## Start

```
./start.sh
```
Then open http://localhost:3000. Ctrl+C stops it.

The first time, install what it needs:
```
cd backend && uv sync
cd ../frontend && npm install
```

## AI (optional)

The app reads, checks and analyses reports without any AI: ratios, health, red flags, investigations, the claims check, compare, what-if and the PDF are all fixed rules. AI adds four things: a second reading of the statement pages, matching unusual line names, "what the company does" in plain words, and answers that read the report's text. To switch it on, put your keys in `.env`:
```
GEMINI_API_KEY=...
GROQ_API_KEY=...
```
and restart. The top bar, beside the theme button, shows how many AI calls were made today to Gemini and to Groq; hover over it to see whether a key is missing, was turned away or has used up its day. Set `AI_ENABLED=false` to switch all AI off.

Google's free Gemini tier may use what you send to improve its products. That is fine for published annual reports; for confidential files use a paid key or keep AI off.

The free tiers are small. In December 2026 Gemini's free tier gave 20 requests a day for the default model (failed ones count) and was often overloaded; Groq's gives 8,000 tokens a minute. The app stays inside both, lets Groq answer text questions when Gemini cannot, and says in plain words when a limit is hit and when it frees up. If your limits differ, set `GEMINI_RPD`, `GEMINI_RPM`, `GROQ_RPD`, `GROQ_RPM` and `GROQ_TPM` in `.env`.

## Tests

```
cd backend && uv run pytest
```
590 tests, under a minute, no network and no AI. The `test_golden*.py` files need the six public reports in `data/golden/` and are skipped without them.

## Where things are

- [PLAN.md](PLAN.md): what was built and in what order
- [docs/DESIGN.md](docs/DESIGN.md): how each part works, every formula and check
- `backend/app/`: the reader (`ingest/`), the accounting rules (`accounting/`), ratios, trends, health, red flags, looking into a flag, the check of management's statements, compare and what-if (`analysis/`), the plain-words summary and the Ask panel (`agents/`), the PDF and Excel export (`report/`) and the API
- `frontend/src/`: the screens

Not supported yet: scanned PDFs and quarterly reports. Banks and finance companies (NBFCs) are read and their figures shown, but with a short view only: no health rating, no ratio-based red flags, no bank measures (NIM, NPA).

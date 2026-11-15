# FinSight AI: Build Plan

Full design (every formula, rule and check): [docs/DESIGN.md](docs/DESIGN.md). How to run it: [README.md](README.md).

**Status (18 Dec 2026):** All phases (0 to 6) are built and tested, and the AI parts have been run with real keys. See section 9 and section 10.

Everything runs locally on this laptop. Nothing is pushed to git remotes, cloud storage or any hosted service. The only outside calls are to the Gemini API (main) and Groq (fallback) for the AI parts.

---

## 1. What we are building (this version)

**Foundation**
1. Financial report upload (PDF, Excel, CSV)
2. Multi-document analysis (several years, several companies)
3. Financial data extraction (balance sheet, P&L, cash flow, with page numbers)
4. Evidence and citation tracking (click any number to see its source page)

**Analysis**
5. Financial statement analysis
6. Profitability analysis
7. Liquidity analysis
8. Debt and solvency analysis
9. Cash flow analysis
10. Financial ratio analysis
11. Historical trend analysis
12. Interactive financial dashboard

**Smart features**
13. One-page health report (green/yellow/red scorecard)
14. "Explain like I'm new" mode
15. Year-over-year changes with reasons
16. Red flag scanner (with page numbers)
17. "Lies vs. numbers" check (management talk vs. actual numbers)
18. Auto-investigation (digs into anything odd)
19. Ask anything about any result, and keep asking follow-up questions (answers with page citations)
20. Learn mode (ask "what does ROCE mean?" and it teaches using this company's real numbers)
21. Compare two companies (side by side, with a verdict)
22. "What if" simulator: sliders, or typed in plain words ("what if revenue drops 15%, or costs rise 5 points, or they borrow 500 crore more?")
23. Investor-style summary PDF (3–5 pages)

Works for **Indian** (Ind AS, ₹ crore/lakh, March year-end) and **US** (US GAAP, $ million/thousand, any year-end) reports.

---

## 2. Tech stack

| Part | Choice | Why |
|---|---|---|
| Backend | Python 3.12 + FastAPI | Already installed; best ecosystem for PDFs and finance math |
| Frontend | Next.js 16 + Tailwind 4 + TanStack Query. Charts are drawn by hand in SVG, no chart library | Good dashboards and charts, nothing extra to install |
| Database | SQLite (one file in `data/`) | Zero setup, fully local; can switch to Postgres later |
| Search | SQLite FTS5 (keyword) | Finds the right pages without a separate vector database |
| PDF reading | PyMuPDF: every word with its position, read by our own table reader | Exact figures and their place on the page, with no AI involved |
| Excel/CSV | openpyxl + csv | Standard |
| AI | Gemini free API, Groq fallback | Your choice |
| Charts in PDF | matplotlib | Works offline |
| PDF report | ReportLab | Works offline |
| Background work | FastAPI background tasks | Enough for local use; no Redis/Celery needed |

All files (uploads, database, reports) stay in `data/` inside this folder.

---

## 3. The golden rule: AI reads, Python calculates

- **Python does:** finds the statements, reads every figure from the PDF's own text, checks the arithmetic, and calculates every ratio, growth rate, flag and scenario. Same input means the same output every time.
- **The AI does four things only:** a second, independent reading of the statement pages to catch misreads; matching unusual line names; saying what the company does in plain words; and putting into words what the report's pages say when a question needs them. It never supplies a figure, and every sentence it writes is checked against the page it cites. Investigations, the claims check, compare, what-if (also when typed in words) and the PDF report use no AI at all.
- Every number in the database carries: company, year, period, currency, unit, statement type, consolidated or standalone, document, **page number and position on the page**, and a confidence score.
- Every output labels each statement as one of: **Reported** (from the document), **Calculated** (Python), **AI interpretation**, or **Assumption** (user or what-if).

---

## 4. Folder structure

```
fianance/
  PLAN.md  README.md  start.sh
  docs/DESIGN.md
  .env                      # GEMINI_API_KEY, GROQ_API_KEY (never shared)
  data/                     # uploads/, finsight.db, golden/ (public test reports)
  backend/
    app/
      main.py               # FastAPI app, refuses requests from other websites
      config.py             # settings from .env
      db/                   # tables and sessions (SQLAlchemy + SQLite)
      llm/                  # client.py (Gemini, Groq fallback, limits, privacy log), tasks.py, prompts/
      ingest/               # numbers, layout (table reader), finder, detect, sheets, pipeline
      accounting/           # items (standard items), bridge (EBIT, EBITDA, FCF…), checks, rebuild
      api/                  # REST endpoints
      analysis/             # ratios, trends, health, red_flags (with Beneish and Altman), investigate, claims, compare, whatif, study
      agents/               # explainer, ask, glossary, evidence, scenarios (a what-if question read by rule)
      report/               # gather (everything in words), pdf, excel
    tests/                  # 590 tests, incl. six real reports checked by hand
  frontend/                 # Next.js app
```

---

## 5. How extraction works (the hardest part)

1. **Read every page** with PyMuPDF: every word with its position. The text is saved for search and citations.
2. **Find the statement pages** by scoring titles, key lines and the amount of figures on each page. Statements that run over several pages, two-page spreads, and consolidated and standalone versions are all handled.
3. **Detect the basics:** company name, country, currency, unit ("₹ in crore", "in millions"), consolidated vs. standalone, and whether it is a bank or finance company. The name is the one the report itself states ("To the Members of X Limited", "X Limited ('the Company')"), never simply the name printed most often: a parent or promoter can be named more often than the company.
4. **Read the tables with a position-based reader, not the AI.** Figures are grouped into columns by where they sit on the page, each column gets its year from the header, and each line keeps the exact box of every figure. The previous-year column gives a second year from every report.
5. **Match labels to standard items** with written rules that know the section ("Borrowings" under current liabilities is short-term debt). No fuzzy matching: an unknown label stays unmatched until the AI (given labels only, no figures) or you map it.
6. **Check the arithmetic.** Assets = equity + liabilities; each section's lines add to its total; revenue + other income = total income; income − expenses = profit before tax; the cash flow adds up and ties to opening and closing cash; and every column is summed line by line down to its printed total. On the five test reports 78–88% of all figures are proven this way.
7. **Second reading by the AI (optional):** the page pictures go to Gemini and its reading is compared figure by figure. A disagreement flags the figure; the AI's figure is never used.
8. **Working paper:** every line as printed, beside the page. Figures that need a look are marked. You can correct, confirm or remap, and it is remembered.
9. **Excel/CSV:** read directly; each figure keeps its sheet and cell.

**Test set:** Apple, Coca-Cola, SRF, Atul and Kaynes annual reports. 196 figures were read off the printed pages by eye and all 196 match; every arithmetic check agrees.

Later option for US companies: SEC EDGAR offers free structured XBRL data. SEC asks callers to identify themselves with contact details, so I'll check with you before using it.

---

## 6. Analysis engine (pure Python)

**Ratios** (built: 26 of them; each comes with its formula and the figures used, so it can be explained and traced):

| Group | Metrics |
|---|---|
| Profitability | Gross, operating, EBITDA and net margin; ROE, ROA, ROCE |
| Liquidity | Current ratio, quick ratio, cash ratio, working capital |
| Debt and solvency | Debt/equity, debt/assets, interest coverage, net debt/EBITDA |
| Cash flow | Operating, investing, financing cash flow; free cash flow; cash conversion (OCF ÷ net profit) |
| Efficiency | Asset turnover; inventory, receivables and payables days; cash conversion cycle |
| Growth | YoY and CAGR for revenue, EBITDA, profit, debt, OCF |

**Health scorecard (built):** five areas (revenue, profit, debt, cash, margins), each rated green/yellow/red by fixed thresholds in `analysis/health.py`. No AI chooses a colour; the sentence beside each colour is written by the rule from the numbers.

**Red flags (rule-based, with severity):**
- Profit rising but operating cash flow flat or falling (OCF/PAT < 0.7 for 2+ years)
- Receivables growing much faster than revenue (DSO up > 15 days)
- Inventory piling up (inventory days rising faster than sales)
- Debt growing faster than revenue; interest coverage < 2×
- Current ratio < 1
- Negative free cash flow for 3+ years while reporting profits
- Beneish M-Score (earnings manipulation risk) and Altman Z-Score (distress risk)
- Text-based: auditor qualification or "emphasis of matter", large contingent liabilities, big related-party transactions, accounting policy changes (found by searching notes and the auditor's report, always with page numbers)

**Banks and NBFCs:** detected from banking words or from the finance-company balance sheet ("Financial assets / Non-financial assets"). Their statements are read (loans, investments, borrowings, equity) and the arithmetic is checked, but the view is short: revenue, net profit, net margin and return on equity; the health card says "Not rated"; only the wording-based red flags run. Bank-specific metrics (NIM, NPA, CASA) come later.

---

## 7. AI features

**LLM client:** one function, `ask(prompt, schema)`. It tries Gemini first, retries once, then falls back to Groq on rate limits or errors. Answers that should be JSON are checked against a schema; if invalid, it asks again once. Model names live in `config.py` so they're easy to change.

**Ask anything, with follow-ups:** every result (a figure, ratio, red flag, health card, investigation, scenario) has an "Ask about this" box, and each company has a conversation that remembers what was said. The app searches the stored pages (FTS5), sends the top pages plus the relevant figures to the AI, and requires a citation `[page N]` for every fact. Any sum the answer needs is done by Python. A citation pointing to a page that wasn't sent is removed and flagged.

**Learn mode:** "What is ROCE?" gives the definition, the formula, this company's actual numbers plugged in (from Python), what's good or bad for its industry, and a follow-up suggestion.

**Explain-like-I'm-new:** a fixed-structure summary: what the company does, how it makes money, is it growing, is it profitable, is it safe (debt and cash), and three things to watch.

**Looking into a flag (built):** every flag on the figures has a "Look into it" button. A fixed list of explanations is tested in Python: for "profit is not turning into cash", a bridge from profit to cash shows where it went (customers, stock, suppliers, advances), step by step and adding up. The result has three parts: **what the figures point to**, **what only the notes can settle** (with the pages to read), and **what was ruled out**. The first plan had the AI choose the tests; fixed rules turned out to cover them, give the same answer every time, and need no keys.

**What management says, against the numbers (built):** the letters and the management discussion are read by rule for sentences that state a number about the year ("revenue grew 60%", "EBITDA margin stood at 14.1%", "debt-free"). Each is held against the accounts and shown as Matches / Close, not exact / Does not match / Could not be checked, with the sentence, its page and the figures. Sentences about one business, forecasts and vague praise are left out. No AI is used.

**Compare two companies (built):** the latest year both have, the same ratio set, and who is ahead on each measure and in each of five areas (within 5% is even). The verdict is written by rule from the table. Amounts are shown each in its own money and set against each other only when you type an exchange rate. What makes the comparison unfair (different years, rules, sizes, a bank) is said first. No AI.

**What if (built):** sliders for revenue, costs, debt, interest rate, tax, capital spending and working-capital days, three presets (recession, cost spike, rate hike), **or a question typed in plain words with several alternatives** ("what if this happens, or this, or this"). The words are turned into changes by rule, Python reworks the year, and the cases are shown side by side with the red flags each would raise or clear. Follow-ups build on the last case. "How far can revenue fall before interest cover drops below 2?" is solved too. Up to four cases can be kept and compared. It is a first-order model of one year and says so. No AI.

**Investor summary PDF (built):** "Download" on any company screen. Cover ("Analysis, not investment advice"), health card and takeaways, charts and five-year figures, every ratio with its sum, red flags with what the investigation found, the claims check, the what-if cases (yours included), and a sources page listing every file and cited page. 8 to 12 pages, made on the laptop in under a second. The same figures also come as an Excel workbook. No AI.

---

## 8. Dashboard (frontend pages)

1. **Companies:** list and create workspaces
2. **Upload:** drag and drop, processing status, detected year/currency/unit
3. **Review:** extracted statements, with yellow for low confidence; click a number to open the PDF page
4. **Overview:** health scorecard plus explain-like-I'm-new
5. **Financials:** statements, ratios by group, a year selector, trend charts (3–5 years)
6. **Red flags:** list with severity, and a "Look into it" button on each, which opens the findings and the trail in place
7. **Claims:** what management says, next to what the accounts give
8. **Chat:** with citations and learn mode
9. **Compare:** pick two companies
10. **What if:** sliders, presets, cases kept side by side, the tipping point
11. **Download** (in the company header): the investor summary as PDF, the figures as Excel
12. **AI calls today** (top bar, beside the theme button): how many calls went to Gemini and to Groq. The separate "AI and privacy" screen was removed

Dark and light theme, Bloomberg-like, focused on data.

---

## 9. Build order (each phase ends with something working)

| Phase | What | State |
|---|---|---|
| 0 | Project setup, AI client with fallback, limits and privacy log, database | **Built and tested**, and run with real keys |
| 1 | Upload, table reader, statement finder, standard items, EBIT/EBITDA/FCF definitions, arithmetic checks, working paper with click-to-source, corrections, spreadsheets, tests | **Built and tested** on five real reports |
| 2 | Ratio engine, trends, year-on-year, dashboard charts | **Built and tested**, incl. two Apple reports merged into five years |
| 3 | Health scorecard, explain-like-I'm-new, red flag scanner | **Built and tested.** 16 rules incl. Beneish (8 parts) and Altman; the AI-written "what the company does" was also run with real keys |
| 4 | Ask anything with follow-ups, learn mode | **Built and tested** (answers from rules; AI explanations also run with real keys) |
| 5 | Looking into a flag, what management says against the numbers | **Built and tested.** Both work by fixed rules, with no AI: each flag has its own list of explanations to test, and management's numbers are held against the accounts. 19 flag rules now |
| 6 | Compare, what-if (sliders, plain words, tipping point), investor PDF and Excel | **Built and tested.** All by fixed rules, with no AI |

All 23 features in section 1 are built. 590 automatic tests pass, and every screen was checked in a real browser in light, dark and at phone width.

---

## 10. Things to know

- **Gemini free tier:** Google's free API tier may use what you send to improve its products, and people may review it. Public annual reports are fine. For confidential documents, use a paid key or keep AI off.
- **The free tiers are tight (found when run with real keys, 18 Dec 2026):** Gemini's free tier gave only **20 requests a day** for this model, counted failed ones, and was often overloaded. One report uses about four. Groq's free tier allows 8,000 tokens a minute, about two or three questions. The app stays inside both, stops asking a provider that has said no, lets Groq take the text questions, and tells you in plain words when to come back. For regular use, a paid Gemini key is the fix.
- **All four AI steps gave real answers in the test.** The second reading of the statement page pictures was confirmed last, on the made-up five-page report: Gemini read all three statement pages and agreed with the local reader on every figure. It was not tried on a real 200-page report (the free allowance is too small). When it cannot run, a report is read by the local reader and checked by the arithmetic checks, and says so.
- **Groq models have smaller context windows** than Gemini, so the app always sends selected pages, never the whole PDF.
- **Scanned PDFs** (images, no text) need OCR. It's not in v1; the app detects them and tells you.
- **Quarterly reports** are detected and warned about, but not supported. **Banks and NBFCs** are read, with a short view only (see section 6).
- **Not investment advice:** outputs are labelled as analysis, not recommendations.
- **API keys** go in `.env` in this folder and are never printed or logged.

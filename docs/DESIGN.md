# FinSight AI: Detailed Design

Short version: [PLAN.md](../PLAN.md). How to run it: [README.md](../README.md).

**Status (18 Dec 2026):** All seven phases (0 to 6) are built and tested. Every section describes the code as it is. The AI parts have now been run with real keys: what that showed is in section 3 and section 9.

Everything runs on this laptop. The only data that can leave it is what is sent to the Gemini or Groq API, and the top bar counts today's calls to each. Every request is also written to the local `llm_calls` table (`GET /api/ai/log`).

---

## 0. Ground rules

1. **AI reads, Python calculates.** No figure shown anywhere is produced by a language model. Figures come from the PDF's own text; every ratio, check and scenario is plain Python.
2. **Every figure is traceable.** A printed figure links to its page and its exact position on it. A calculated figure lists the lines that went into it, with signs.
3. **N/A with a reason beats a rough number.** If a formula's input is missing, the result is N/A and says what is missing. A substitute input is never used silently.
4. **Figures must prove themselves.** After reading, the arithmetic of the statements is checked. Figures that sit in a sum that does not add up are flagged for a human.
5. **Human corrections win** and survive re-reading the file.
6. **The app works with AI switched off.** AI adds a second reading and, later, explanations. It is never the only source of a figure.
7. **Local only.** The backend listens on 127.0.0.1, refuses requests from other websites, and stores everything under `data/`.

---

## 1. Architecture

```
frontend/  Next.js 16 (App Router, React 19, Tailwind 4, TanStack Query)   http://localhost:3000
backend/   Python 3.12, FastAPI, SQLAlchemy 2, SQLite (WAL, FTS5)          http://127.0.0.1:8000
data/      uploads/, finsight.db, golden/ (public test reports)            never leaves the laptop
.env       API keys and limits (file mode 600, never sent to the browser)
start.sh   starts both
```

```
backend/app/
  main.py            app, origin guard, CORS for localhost:3000 only, trusted hosts
  config.py          settings from .env
  db/                models.py (tables), session.py (engine, FTS table, sessions)
  ingest/            numbers.py  layout.py  finder.py  detect.py  sheets.py  pipeline.py
  accounting/        items.py (standard items and label rules)  bridge.py (derived figures)
                     checks.py (arithmetic checks)  rebuild.py (figures per company, column sums)
  analysis/          ratios.py  trends.py  health.py  red_flags.py  study.py (all of it for one company)
                     investigate.py (what is behind a flag)  claims.py (what management says, against the figures)  costs.py
                     compare.py (two companies)  whatif.py (the latest year after a change)  words.py (amounts in words)
  agents/            evidence.py (page search, the number check)  explainer.py  ask.py  glossary.py
                     scenarios.py (a what-if question read into levers, by rule)
  report/            gather.py (everything the summary shows, in words)  pdf.py  excel.py
  llm/               client.py (Gemini, Groq fallback, limits, log)  tasks.py  prompts/
  api/               routes.py  schemas.py
backend/tests/       590 tests; sample.py builds a small synthetic report as PDF, xlsx and CSV
frontend/src/        app/ (pages)  components/  lib/ (api.ts, format.ts)
```

**Guard against other websites.** A page open in the browser can send requests to localhost. The backend rejects any request whose `Origin` is not the app, any cross-site request whose `Referer` is not the app (this covers `<img>` page pictures, which carry no `Origin`), and any `Host` other than localhost.

---

## 2. Database

| Table | What it holds |
|---|---|
| `companies` | name, country, currency, `is_financial` (bank or NBFC), `is_placeholder` (named from the file until the report is read) |
| `documents` | file name, sha256 (duplicates are refused), type, fiscal year, currency, unit, `unit_override` (set by the user), status, progress, error, warnings |
| `pages` + `pages_fts` | text of every page, full-text indexed (FTS5, porter stemming) |
| `raw_rows` | every line of every statement **as printed**: statement (BS/PL/CF), scope (consolidated/standalone), page, label, section, note reference, indent, is_total, kind (money/per_share/count), mapped item code, how it was mapped (rule/ai/user) |
| `raw_cells` | one figure: fiscal year, period end, printed text, value in base units, position on the page (fractions of width and height), spreadsheet cell reference, the user's correction, confirmed, the AI's second reading and whether it agrees |
| `line_items` | rebuilt figures per company, year, scope and standard item, with the cells they came from, a confidence score, `is_active` (the newest report wins) and `restates` |
| `checks` | every arithmetic check per year and scope: pass, fail, warn or skip, with both sides of the comparison |
| `label_map` | remembered label-to-item choices (by the AI or the user), reused on every later upload |
| `llm_cache` | answers by request hash, so the same question is never sent twice |
| `llm_calls` | the privacy log: when, provider, model, task, document, a plain-English description of what was sent, result |

Values are stored in base units (rupees, dollars). `line_items` and `checks` are derived: they are deleted and rebuilt from `raw_rows` whenever anything changes.

| `chat_threads`, `chat_messages` | the conversation about a company (6.3): each question, and each answer with its blocks, what it was about, what to ask next, who wrote it and what was sent. Removed with the company |

Ratios, the health card, red flags, investigations and the claims check have no tables: they are worked out on request (sections 5 and 6), which takes well under a second for a 280-page report. Compare, what-if and the PDF report have no tables either: a kept what-if case lives in the page's address, not in the database.

---

## 3. AI layer (`llm/`)

One function: `ask(task, prompt, out=PydanticModel, *, sent="plain description", images=None, document_id=None, fresh=False, patience=None)`.

- **Order:** Gemini, one retry, then Groq. Groq is used only for text-only prompts under `GROQ_MAX_INPUT_TOKENS`, so page pictures never go to Groq.
- **Structured output:** both providers are given the JSON schema of `out`; the answer is validated and anything invalid counts as a failure.
- **Limits:** per-minute (in memory) and per-day (counted from `llm_calls`, failed calls included, as the providers count them) for each provider, set in `.env`. Defaults: Gemini 5 a minute and **20 a day** (what Google's free tier gave this model in December 2026); Groq 10 a minute, 100 a day and **8,000 tokens a minute** (`GROQ_TPM`). The token allowance is kept by estimating each call's size, then replacing the guess with the provider's own count.
- **Waiting:** `patience` is how many seconds a reader at the screen will wait for a limit to free up (20 for a question, 45 for the summary). A background job (reading a report) waits it out. When a provider says "try again in 16 s" and that is within the patience, the call waits once and tries again.
- **Timeouts:** 60 seconds for a text answer, 120 for a step that sends page pictures.
- **A provider that cannot help is left alone**, so the reader's text is not sent out for nothing:
  - *Refused* (401, 403, invalid key, "free tier is not available for this project"): not asked again until a connection test passes or the backend restarts. Settings shows "Key set, but turned down" with the provider's own sentence.
  - *Used up for the day* (a 429 that names a per-day quota): not asked again until the time the provider names. Settings shows "used up for today" and when it is back.
  - *Overloaded* (503) or *too slow* (504, timeout): no second try in the same call when another provider can answer, and it rests for 2 or 5 minutes, during which the other provider is asked first.
- **Failures in plain words:** "Gemini is overloaded right now.", "Groq's limit per minute is used up; it is free again in about 17 seconds.", "Gemini's free allowance for today is used up; it is free again in about 61 minutes." The same sentence is shown in the answer, in a report's warnings and in the AI log.
- **Cache:** by hash of provider-independent input. The same question is never sent twice.
- **Log:** every attempt writes a row to `llm_calls` with the `sent` description. Keys, account and project ids are stripped from error messages; the part that says which limit was hit is kept.
- **Off switch:** `AI_ENABLED=false`, or no keys, means no call is ever made.

Models (`.env`): `GEMINI_MODEL=gemini-4-hydrogen` (free tier, reads images), `GROQ_MODEL=openai/gpt-oss-120b`.

**Four things use it, and nothing else does:**
1. **Second reading** (`second_read`, while a report is read): the statement page pictures go to Gemini, which returns the table it sees. Each figure is compared with what the layout reader read. Agreement adds a second tick; disagreement flags the figure for review. The AI's figure is never stored as the value.
2. **Label matching** (`map_labels`, while a report is read): labels the rules do not recognise are sent **without their figures** with the list of standard items. Answers are saved in `label_map`.
3. **The company in plain words** (6.2): a few pages about the business, on request.
4. **A question about the text** (6.3): the question, the figures behind the answer and part of up to three pages, when the reader's tick box allows it.

Everything else (ratios, health, flags, investigations, claims, compare, what-if, the PDF report) is rules and arithmetic.

**Run with real keys on 18 December 2026** (free Gemini and free Groq, on the five real reports and one made-up one):
- Summaries for five companies: sensible, each sentence on the page it names, every number found there. One report (Atul) has no page that reads like a description of the business, and the app says so instead of sending anything.
- Twelve questions: "why" answers add management's reasons from the right pages (SRF's fall in revenue: the 15% fall in chemicals, page 6; Coca-Cola: pricing up, currency down 4%, page 48). A sentence whose number is not on the page it cites is shown as unchecked (one case: a headcount of 131 cited to the wrong page).
- Label matching through Gemini answered. The same summary asked twice came from the cache with nothing sent.
- **Gemini's free tier was the weak point:** it answered "overloaded" (503) or ran out the clock on most calls, and its allowance is 20 requests a day for this model, failed ones included. It ran out during the test; the report was then read by the local reader alone, with a warning, and its figures did not change. Once the allowance was back, **the second reading of page pictures was confirmed with real answers**: on the made-up five-page report Gemini read 15, 20 and 17 lines from the pictures of the three statement pages (about 10 to 55 seconds a page) and agreed with the local reader on all 92 figures; a second run took the first page's answer from the cache and sent nothing for it. A request that was open when the laptop went to sleep ended as "did not answer in time" and the step was skipped with a warning. Groq carried nearly all text answers (2 to 5 seconds each), limited by 8,000 tokens a minute: two or three questions a minute.
- The test led to these changes: the handling of refused, used-up, overloaded and slow providers above; the token allowance; the rule that every AI sentence names its page (a sentence that names none is placed by its words or shown as unchecked); and "what are the contingent liabilities?" now looks in the report instead of giving the meaning of the words.

---

## 4. Reading a report (`ingest/`, `accounting/`)

### 4.1 Upload
PDF, .xlsx, .xlsm or .csv up to 150 MB. Refused at the door: other types, a `.pdf` that is not a PDF, and a file already uploaded (same sha256). The file is saved under `data/uploads/` and read in the background, one report at a time.

### 4.2 Pages and layout (`layout.py`)
PyMuPDF gives every word with its coordinates. From these:
- text on its side (page-edge labels) is dropped; rotated pages are handled;
- a two-page spread is split at its empty gutter into two regions;
- broken fonts are repaired (ligatures, and the byte-swapped "fi" some Indian reports have).

Failures with a plain message: password protected, damaged, or a scan (pages are pictures with no text). OCR is not supported yet.

### 4.3 Finding the statements (`finder.py`)
Every region is scored: a title ("Consolidated Balance Sheet", "Statements of Operations"), key lines ("Total assets", "Profit before tax"), enough figures, and the statement's last line. Consecutive regions are grouped so statements that run over two or three pages are read whole. The best group per statement and scope is kept. All five test reports were found correctly, including two-page spreads and both scopes. A balance sheet that seems to end at "Total liabilities" still takes the next untitled region when that brings "Total equity" or the grand total: finance companies print the equity block on the following page.

### 4.4 Company, country, currency (`detect.py`)
**Name.** US: the registrant line. India: every "… Limited / Ltd" in the report is a candidate (capitalised words on one line; only "Limited" may wrap to the next line; "&", "and", "of India" may join words). Then:
- One vote for each page a name is on, one more on the first 12 pages, four more on a statement page. Pages, not mentions: a parent named ten times on one page gets one vote.
- A name **the report states outright** wins over any count: "To the Members of X Limited" (the audit report) or "X Limited ('the Company')". A parent, promoter or large shareholder can be on more pages than the company; it is never the one the report is addressed to.
- Exchanges, depositories, registrars, trustees and rating agencies count for a twentieth, unless the report is addressed to their own members (so BSE's, CDSL's and CARE's own reports are still named right).
- Heading words stuck to a name ("Annual Report Kaynes Technology India Limited") are folded into the shorter name. The file name is a hint worth three votes.
- Shown as printed in mixed case, "Ltd" written out. A name printed only in capitals takes its casing from the report's ordinary lines.

No name is dropped for the words in it. An earlier rule dropped every "… Services Limited", "… Bank", "… Insurance" as probable noise, and so Example Finance Services' report was named after Big Promoter Industries; `test_detect.py` holds that case and 16 other names as printed.

**Country** from "Form 10-K" or "Companies Act / CIN / Ind AS". **Bank or finance company** from repeated banking terms, or from a statement page with "Non-financial assets / liabilities" (the layout NBFCs must use, Schedule III Division III). A report for a company that already exists joins it.

### 4.5 Reading a table (`layout.py: read_table`)
1. Words that are figures are found: `1,23,456.70`, `(1,234)`, `-` (printed nil), with currency signs and footnote marks stripped.
2. Their right edges are clustered into columns. A narrow band of small numbers before the figures is the note-reference column and is not read as a figure.
3. Year headers above the columns give each column its fiscal year and period end. The day and month are taken from the date printed above that same column.
4. Each line becomes a row: label (wrapped labels are joined), note reference, indent, and one cell per year with its exact box on the page.
5. Reading stops at signature blocks and notes.
6. The unit ("₹ in Crores", "In millions") is read from the page. A unit the user sets on the report overrides it.

`parse_number` never guesses: anything that is not cleanly a number is `None`. Comma groups must end in three digits, so `17, 41` (two note numbers) is not 1,741.

### 4.6 Spreadsheets (`sheets.py`)
Each sheet is scanned for a row of periods (`2024`, `FY24`, `Mar-24`, dates) and a column of labels. Several statements stacked on one sheet are separated by their titles. Each figure keeps its sheet and cell (`P&L!B4`) in place of a page.

### 4.7 Standard items (`accounting/items.py`)
About 95 standard items across the three statements. Each has regular expressions over a cleaned label, and may be limited to a section (`Borrowings` under non-current liabilities is `borrowings_nc`, under current liabilities `borrowings_c`) or to a parent heading. A section tracker follows the headings; for cash flow statements any heading naming "operating / investing / financing activities" counts. A finance company's balance sheet has four other sections (financial and non-financial assets, financial and non-financial liabilities); the tracker switches to them only at the top level, so the ordinary "Financial assets" sub-heading is unaffected. There, loans, investments and other financial assets, debt securities, borrowings and subordinated liabilities are matched to the long-term items, since the layout gives no current / non-current split.

There is **no fuzzy matching**. A label that no rule matches stays unmatched ("not used") until the AI or the user maps it. A wrong match is worse than no match.

### 4.8 Derived figures (`accounting/bridge.py`)
Built in Phase 1 because later ratios depend on them. Each returns its formula, its parts with signs, notes, or N/A with a reason.

| Figure | Definition | Why this way |
|---|---|---|
| **EBIT (operating)** | 1. Operating income as printed (US). 2. Otherwise Revenue − (Total expenses − Finance costs). 3. Otherwise PBT + Finance costs − Other income − Exceptional items − Share of associates | `PBT + finance cost` is wrong whenever PBT contains other income, one-off items or associates' profit. Routes 2 and 3 are cross-checked; a difference adds a note |
| **EBITDA (operating)** | EBIT (operating) + Depreciation and amortisation | So EBITDA − D&A is exactly EBIT. Other income is excluded from both. D&A comes from the P&L, or from the cash flow statement with a note |
| **EBIT including other income** | PBT + Finance costs − Exceptional items − Share of associates | Profit available to pay interest. Used for interest cover and ROCE |
| **Exceptional items, associates** | `below_the_line()` tries both signs of the exceptional line and associates inside or outside PBT, and keeps the combination that makes the printed totals add up | Reports print an exceptional loss as `(40)` or as `40`, and put associates before or after PBT |
| **Gross profit** | Revenue − Cost of sales if printed. Otherwise Revenue − (Materials + Purchases + Change in inventories), with a note that this is material margin and not comparable with a US gross margin. Otherwise N/A | Indian P&Ls group costs by nature, so there is no true cost of goods sold |
| **Total debt** | Borrowings (long and short term) + Lease liabilities | |
| **Net debt** | Total debt − Cash − Other bank balances − Current investments | |
| **Working capital** | Total current assets − Total current liabilities | |
| **Capital employed** | Total equity + Total debt | |
| **Free cash flow** | Cash from operations − \|Capital expenditure\| | Reports print capex as `(503.88)` or as `503.88`. The magnitude is used. Sale proceeds are not netted off |

### 4.9 Arithmetic checks (`accounting/checks.py`, `rebuild.py`)

| Code | What must hold | If not |
|---|---|---|
| `BS_BALANCE` | Total assets = Total equity and liabilities | fail |
| `BS_PARTS` | Equity + liabilities = Total assets | fail |
| `BS_ASSETS` | Current + non-current assets = Total assets | fail |
| `BS_EQUITY` | Share capital + Other equity (+ minority) = Total equity | fail if a minority line is printed, otherwise a note |
| `FOOT_*` | The lines of a section add up to its printed total (current and non-current assets and liabilities, expenses) | fail |
| `PL_INCOME` | Revenue + Other income = Total income | fail |
| `PL_PBT` | Income − Expenses (± exceptional, associates) = PBT | fail |
| `PL_GROSS` | Revenue − Cost of sales = Gross profit (when printed) | fail |
| `PL_TAX` | Current + Deferred tax = Tax expense | note (earlier-year tax is often separate) |
| `PL_PAT` | PBT − Tax (± associates printed after tax) = Net profit | fail |
| `PL_SPLIT` | Owners' + minority share = Net profit | fail |
| `CF_NET` | Operating + Investing + Financing (± FX effect) = Change in cash | fail |
| `CF_CASH` | Opening cash + Change (± FX effect) = Closing cash | fail |
| `CROSS_CASH` | Cash flow closing cash = Balance sheet cash | note (restricted cash and overdrafts differ legitimately) |
| `CROSS_YEAR` | A year's figure in an older report matches the newer report | note: restated, the newer one is used |
| `SUM_CFO`, `SUM_CFI`, `SUM_CFF`, `SUM_ASSETS`, `SUM_EQUITY_LIAB` | **Column sums.** Every printed line down to the total is added, skipping subtotals (recognised by name, or by equalling the sum so far), and must land on the printed total | passes or stays silent, never fails |

The column sums are what vouch for lines no formula covers, such as capital expenditure, dividends paid or tax paid. On the five test reports every column sum landed, and 78–88% of all figures are vouched for by at least one passing check. The remainder are mostly P&L detail lines (other comprehensive income, per-share figures).

**How a figure is marked** in the working paper: ✓ sits in a passing check; ✓✓ and the AI's second reading agrees; `!` needs a look (unreadable, the AI read something else, or it sits only in failing checks); ● confirmed by the user; ✎ corrected by the user (shown red if the correction breaks a sum); `·` read but no check covers it.

### 4.10 Several reports, corrections, units
- The newest report wins for any year it covers; older reports fill in earlier years. A PDF is preferred to a spreadsheet for the same year.
- A correction is typed the way the figure is printed (`1,234.50`). Typing the printed figure back counts as a confirmation. Undo restores the reading.
- Remapping a line applies to every line with the same wording and is remembered in `label_map`.
- Changing a report's unit re-reads it and rescales every figure.
- After any change the company's figures and checks are rebuilt.

---

## 5. Analysis engine (`analysis/`, pure Python)

**Built:** ratios, trends and year-on-year changes (Phase 2, sections 5.1 to 5.5); health scorecard and red flags with the Beneish and Altman scores (Phase 3, sections 5.6 and 5.7).

### 5.1 Data access
A ratio is a small function that reads figures through one object for this year (`c.cur`) and one for last year (`c.prev`):
```python
def interest_cover(c):
    cost = c.cur.item("finance_cost")        # a printed figure
    e = c.cur.derived("ebit_total")          # a figure from section 4.8
    ...
    return e / cost
```
Everything read this way is recorded, so each result carries the exact figures that went into it (code, name, year, value, printed or calculated) and the notes of any derived figure it used. A missing figure stops the ratio with the reason: "no balance sheet for FY2022 in the uploaded reports", or "trade receivables is not printed for FY2024".

Nothing is stored. Ratios, trends and changes are worked out on request from the current figures (`GET /companies/{id}/analysis`), so a correction in the working paper shows everywhere at once and there is no second copy to go stale. For a company's handful of years this takes a few milliseconds.

### 5.2 Ratio registry (`ratios.py`)
Each of the 26 ratios is defined once:
```python
Ratio("current_ratio", "Current ratio", "liquidity", "x", "Current assets ÷ Current liabilities", "higher", current_ratio,
      "Whether what will turn into cash within a year covers what must be paid within a year.")
```
that is: code, name, group, unit (`pct`, `x`, `days`, `money`), the formula in words, which direction is better (`higher`, `lower`, or none), the function, and one plain sentence on what it tells you.

A result is one of three things: a **number**; a **label** when the outcome is a state and not a number ("Net cash", "Loss year", "No interest cost", "Operating loss", "Negative net worth", "Not applicable"), with the reason; or **N/A** with the reason. A result can also carry a **basis** ("on material cost", "material margin", "payables include accrued expenses") that is shown beside it wherever it appears.

**Averages rule:** return ratios (ROE, ROA, ROCE) and turnover or days ratios use the **average of opening and closing** balances when the previous year exists. Otherwise the closing balance is used and the result says so. Applied the same way everywhere.

### 5.3 All formulas
EBIT, EBITDA, gross profit, debt, capital employed and free cash flow are exactly the definitions in section 4.8.

| Group | Ratio | Formula | When it is N/A or relabelled |
|---|---|---|---|
| Profitability | Gross margin | gross_profit / revenue | N/A with no cost line. Called "material margin" when built from materials (Indian P&L) |
| | EBITDA margin | ebitda / revenue | |
| | Operating (EBIT) margin | ebit / revenue | |
| | Net margin | pat / revenue | |
| | ROE | pat_owners / avg(total_equity − minority) | Falls back to pat / avg(total_equity) when no owner split is printed. N/A when average equity ≤ 0 ("negative net worth") |
| | ROA | pat / avg(total_assets) | |
| | ROCE | ebit_total / avg(capital_employed) | N/A when capital employed ≤ 0. Uses operating EBIT, with a note, when the report has no separate interest line |
| Liquidity | Current ratio | total_c_assets / total_c_liab | |
| | Quick ratio | (total_c_assets − inventories) / total_c_liab | |
| | Cash ratio | (cash + bank_other + investments_c) / total_c_liab | |
| | Working capital | total_c_assets − total_c_liab | |
| Debt | Debt/equity | total_debt / total_equity | N/A when equity ≤ 0 |
| | Net debt/equity | net_debt / total_equity | "Net cash" when net debt ≤ 0 |
| | Debt/assets | total_debt / total_assets | |
| | Interest cover | ebit_total / finance_cost | "No interest cost" when finance cost is 0. "No interest line" when the report prints none (many US reports). "Operating loss" in place of a multiple when ebit_total ≤ 0 |
| | Net debt/EBITDA | net_debt / ebitda | "Net cash" when net debt ≤ 0. N/A when EBITDA ≤ 0 |
| Cash flow | Free cash flow | cfo − \|capex\| | |
| | Cash conversion | cfo / pat | **Only when pat > 0.** In a loss year the ratio has no meaning: show CFO and PAT side by side with "loss-making year" |
| | Cash conversion (pre-tax) | cfo / ebitda | Only when EBITDA > 0 |
| | FCF margin | fcf / revenue | |
| | Capex intensity | \|capex\| / revenue | |
| Efficiency | Asset turnover | revenue / avg(total_assets) | |
| | Receivable days (DSO) | avg(receivables) / revenue × days | |
| | Inventory days (DIO) | avg(inventories) / cost_base × days | See cost base below. "Not applicable" when the company holds no inventories |
| | Payable days (DPO) | avg(payables) / cost_base × days | Same cost base as DIO. Marked "payables include accrued expenses" when the report does not print trade payables alone |
| | Cash conversion cycle | DSO + DIO − DPO | Only when all three exist on the same cost base. DSO − DPO for companies with no inventories, labelled |
| Growth | YoY % | (x_t − x_t−1) / \|x_t−1\| | Words in place of a % when a % would mislead: "from nil", "turned positive", "turned negative", "less negative", "more negative" |
| | CAGR | (x_end / x_start)^(1/years) − 1 | N/A if either end is ≤ 0 |

**Cost base for DIO and DPO.** Revenue is never used as a stand-in for cost.
1. `cogs_reported` when the report prints cost of sales (US): plain "Inventory days".
2. Otherwise materials + purchases + change in inventories: labelled "Inventory days (on material cost)", with a note that it is not comparable with companies that print cost of sales.
3. Otherwise N/A: "no cost of goods sold or material cost in this report".

**Days.** `days` is the length of the period from the two period-end dates (365 or 366 for a full year), so a 15-month or 9-month year is not distorted. Each column keeps the closing date printed above it, so a 52-53 week year is counted exactly (Apple's FY2023 is 371 days).

**Other edge cases for DSO, DIO and DPO.** Denominator ≤ 0 gives N/A. With no opening balance the closing balance is used and the result says "closing balance used". A result that is negative or above 730 days is shown with "looks unusual: check the inputs" and is not fed into flags.

**General.** A denominator of 0 gives N/A ("division by zero"). A missing input gives N/A naming the missing item. Amounts printed as outflows in either sign (capex, dividends paid, interest paid, tax paid) are always used as magnitudes.

### 5.4 Trends (`trends.py`)
Fourteen series over every year on file: revenue, EBITDA, EBIT, net profit, cash from operations, free cash flow, total debt, net debt, the four margins, ROE and ROCE. For each:
- the move in each year: growth in % for amounts, change in percentage points for margins and returns, or words when a % would mislead
- CAGR from the first to the last year, when they are at least two years apart and both positive
- direction: **stable** (every step under 3%, or under 0.5 points for a margin), **rising** (no step down), **falling** (no step up), otherwise **mixed**. One down year, however small, means it is not called rising
- how many of the steps went up (`up_years` of `steps`)
- for margins, the change in percentage points from the first to the last year

**Insights** are plain sentences produced by fixed rules, each with a tone (good, bad, neutral). No AI writes them:
- revenue up or down over the period, with the yearly rate
- EBITDA margin wider or narrower by at least half a point
- sales grew but the margin fell by more than 2 points: "costs grew faster than revenue"
- net profit up or down; or in words when a loss is involved ("the net loss narrowed")
- cash from operations against net profit in the latest year: under 70% is flagged, 100% or more is noted
- free cash flow negative in a profitable year
- net debt growing more than 20 points faster than revenue; a move from net debt to net cash or back

For a bank or finance company only the revenue and net profit lines are kept, followed by a note that margins, cash flow and debt do not mean the same for a lender.

### 5.5 Year-over-year (in `trends.py`)
- Every line present in both of the last two years, and the calculated figures: before, after, change, change in % (or words), and whether it is **material**: it moved by more than 10% **and** by more than 1% of revenue (1% of total assets for balance sheet lines).
- On the Changes screen, clicking a line searches the reports for the pages that talk about it (keyword search, on this laptop).
- **Built in Phase 4, as a question and not a stored sentence:** every line has a "Why?" button that asks the Ask panel (6.3). The answer shows what moved behind the line and the pages where the report explains it; with AI on, it adds an explanation written only from those figures and pages, each sentence checked.

### 5.6 Health scorecard (`health.py`)
Five areas, each green, amber or red by a fixed rule. The window is the latest year and up to three years before it with no gap. The thresholds are constants at the top of the file. No AI chooses a colour, and every area returns its rule in words and the numbers behind it (each linked to its ratio or figure).

| Area | Green | Amber | Red |
|---|---|---|---|
| Revenue | grew at the strong rate or more (a year, compounded) and no year fell | slower growth, or a year that fell | lower than at the start of the window |
| Profit | profit grew at the strong rate or more and the net margin lost under 1 point | slower growth, or a margin 1 to 3 points lower | a loss, profit falling more than 20% a year, or a margin more than 3 points lower |
| Debt | more cash than debt, or net debt under 1.5 years of EBITDA; and interest covered more than 5 times | net debt 1.5 to 3 years of EBITDA, or cover of 2 to 5 times | net debt above 3 years (or negative EBITDA), cover under 2 times, or an operating loss |
| Cash | cash from operations at least 90% of net profit (average of up to three years) and free cash flow never negative | 60% to 90%, or free cash flow negative in one year | under 60%, or free cash flow negative in two or more years |
| Margins | EBITDA margin lost under 1 point over the window | 1 to 3 points lower | more than 3 points lower, or negative |

- **The strong growth rate** is 10% a year for companies reporting in rupees and 6% elsewhere, because prices rise faster in India.
- **Debt** uses the worse of leverage and interest cover. Without EBITDA it falls back to debt to equity (under 0.5 green, above 1.5 red).
- **Margins** judges direction only. The level is not judged, because typical margins differ by industry and no sector data is bundled.
- **Cash in a loss year** gives no conversion figure: amber if operations still brought in cash, red if they used it or free cash flow was negative twice.
- **Overall:** red ("Under pressure") with two red areas, or with a red in Debt or Cash plus any amber. Green ("Sound") with no red and at most one amber. Otherwise amber ("Mixed"). With fewer than three areas rated (one year on file, say) the card says "Not rated" and why. Banks and finance companies are not rated.
- The headline sentence of each area is written from the numbers by the rule itself ("Sales grew 2.2% a year from FY2021 to FY2024, but fell in 1 of the 3 years.").

### 5.7 Red flags (`red_flags.py`)
Every rule is reported whether it fired or not, so the reader sees what was looked at: **flagged** (with a severity), **clear**, or **skipped** (with the reason it could not be run). Each carries a title, one sentence with the numbers, the numbers themselves linked to their ratio or figure, why it matters, and what to check next. Year-on-year comparisons of days use closing balances for both years, so like is compared with like.

| Code | Rule | Severity |
|---|---|---|
| `PROFIT_NOT_CASH` | cfo/pat < 0.7 in 2 or more of the last 3 profitable years; or in the latest year alone | High (Critical if the latest is under 0.3); latest year alone: Medium (High if under 0.3) |
| `RECEIVABLES_SURGE` | receivables in days of sales up more than 15 days, or receivables growth more than 15 points above revenue growth | Medium (High if both) |
| `INVENTORY_BUILDUP` | inventory in days of cost up more than 20 days (same cost basis in both years), or inventory growth more than 20 points above revenue growth | Medium |
| `DEBT_OUTPACING` | total debt growth more than 20 points above revenue growth, or debt taken on for the first time. Not raised when there is more cash than debt or debt is under 0.1 times equity | Medium (High if D/E > 1.5) |
| `LOW_COVERAGE` | interest cover under 2 times | High (Critical under 1 time or with an operating loss) |
| `LIQUIDITY_TIGHT` | current ratio under 1 | Medium (High if under 0.8 and falling) |
| `NEG_FCF_PROFITABLE` | free cash flow negative in every one of the last 2 or 3 years on file while profit was positive | Medium |
| `MARGIN_SQUEEZE` | EBITDA margin down more than 3 points against two years ago (one year ago if that is all there is) | Medium |
| `OTHER_INCOME_HEAVY` | other income above 25% of profit before tax | Low (Medium above 40%) |
| `EXCEPTIONAL_REPEAT` | exceptional items in 2 or more of the last 3 years | Low |
| `BENEISH` | M-score above −1.78 (8-variable model, below) | High (Low in the grey zone) |
| `ALTMAN` | Z″ under 1.1 distress, 1.1 to 2.6 grey | High / Low |
| `AUDITOR_QUAL` | the latest report says "basis for qualified/adverse/disclaimer of opinion", "qualified opinion", "adverse opinion" or "disclaimer of opinion" | Critical |
| `GOING_CONCERN` | "material uncertainty related to going concern", or "substantial doubt about … ability to continue as a going concern" | Critical |
| `AUDITOR_EOM` | "emphasis of matter" | High |
| `POLICY_CHANGE` | "changed its accounting policy", "change in accounting policy", "change in method of depreciation/valuation/inventory" | Low |
| `AUDITOR_CHANGE` | "resignation of the statutory auditor", "casual vacancy caused by the resignation", "dismissal/removal of the auditor". Not the routine "appointment of auditors" at the end of a term | High |
| `CONTINGENT_LARGE` | a note to read, never raised by itself: the contingent liabilities note is found and its page given, with the yardstick "20% of net worth" worked out in money | To read |
| `RPT_LARGE` | a note to read: the related party note is found and its page given, with the yardstick "10% of revenue" | To read |

**Text rules** read the page text of the latest year's reports with strict phrases, and give the page and a snippet for each hit (one hit a page, five pages at most). A hit is dropped when the 90 characters before it deny it or only ask the question: no, not, any, whether, if, unless, without. So "an unqualified opinion", "does not contain any qualified opinion", the standard paragraph on the auditor's duty to "conclude whether a material uncertainty exists" and "prepared on a going concern basis" raise nothing. Run over the six real reports, the rules raise nothing, which is right: all six have clean audit reports. A spreadsheet has no pages, so the text rules are skipped for it.

A hit is also dropped when it is followed by "Nil", "None" or "Not applicable" ("Resignation of auditors: Nil"), or sits after "in case of" or "in the event of" (a policy, not an event).

**Notes to read (`note_flags`).** The amounts in the contingent liabilities and related party notes sit in tables that differ from report to report, and no AI call could be tested to read them. So these two are not judged. The note's page is found (a page that names the note and carries enough figures, or its heading with a table under it), and the reader gets the page, the passage, and what to hold its total against: 20% of net worth, or 10% of revenue, in the company's own money. They show under "Notes to read yourself", apart from the flags. On the real reports the contingent note is found for all five companies and the related party note for the three Indian ones.

**Beneish M-score (8 variables).** `t` is this year, `p` the previous year, both from the same scope.

| Variable | Formula | Inputs (item codes) |
|---|---|---|
| DSRI, days' sales in receivables | (Receivables_t / Sales_t) ÷ (Receivables_p / Sales_p) | receivables, revenue |
| GMI, gross margin index | GrossMargin_p ÷ GrossMargin_t, where GrossMargin = (Sales − Cost base) / Sales | revenue, cost base as in 5.3 (same basis both years) |
| AQI, asset quality | [1 − (CurrentAssets_t + PPE_t) / TotalAssets_t] ÷ [1 − (CurrentAssets_p + PPE_p) / TotalAssets_p] | total_c_assets, ppe + cwip + rou, total_assets |
| SGI, sales growth | Sales_t ÷ Sales_p | revenue |
| DEPI, depreciation index | DepRate_p ÷ DepRate_t, where DepRate = Depreciation / (Depreciation + PPE) | depreciation (or cf_depreciation), ppe + cwip + rou |
| SGAI, SG&A index | (SGA_t / Sales_t) ÷ (SGA_p / Sales_p) | sga (US). Indian reports have no SG&A line: employee_cost + other_expenses, stated as a proxy |
| LVGI, leverage index | Leverage_t ÷ Leverage_p, where Leverage = (Current liabilities + Long-term debt) / Total assets | total_c_liab, borrowings_nc + lease_nc, total_assets |
| TATA, accruals to assets | (Net profit_t − Cash from operations_t) ÷ TotalAssets_t | pat, cfo, total_assets |

M = −4.84 + 0.920·DSRI + 0.528·GMI + 0.404·AQI + 0.892·SGI + 0.115·DEPI − 0.172·SGAI + 4.679·TATA − 0.327·LVGI

- M > −1.78: flag (High). −2.22 to −1.78: grey zone (Low). Below −2.22: no flag.
- **N/A, listing what is missing,** if any of the eight cannot be computed: a missing input, either year absent, a denominator ≤ 0, or a gross margin ≤ 0 in either year. No variable is quietly set to a neutral 1.
- The result always shows all eight values, the ones that could not be worked out with the reason, and which one pushes the score up most. The push of each part is measured against a year with no change (every index 1, accruals 0), which scores −2.48.
- Stand-ins are named on the part itself: gross margin built from material cost when no cost of sales is printed; employee cost plus other expenses when there is no selling and admin line.
- Shown as a screen, not a verdict: the model was fitted on US companies of the 1980s–90s. Not computed for banks and NBFCs.

**Altman Z″** (the version that needs no share price and suits non-manufacturers and emerging markets):
Z″ = 6.56·(working capital / total assets) + 3.26·(retained earnings / total assets) + 6.72·(EBIT / total assets) + 1.05·(book equity / total liabilities).
EBIT is `ebit_total` (operating EBIT, with a note, when the report has no interest line). Retained earnings is `retained_earnings` when printed; Indian balance sheets print only "Other equity", which is then used and stated as a wider figure. Total liabilities is the printed figure, else the two printed totals, else total assets less total equity (stated). N/A, naming the part, when one of the four cannot be worked out.

Financial companies (`is_financial`) skip ratio-based flags and get only the text-based ones.

---

## 6. Explaining, asking, digging (`agents/`, `analysis/`, `report/`) — all built

### 6.1 Shared: evidence and the number check (`evidence.py`) — built
- **The rule.** A sentence written by the AI stands only if every number in it is found in what it cites: a page passage that was sent, or a figure that was given. Commas and trailing zeros are ignored (1,000.0 is 1000). Let through without a source: a lone digit with no % sign (usually a count the source spells out), and a plain year such as "in 2024". A sentence that fails is shown greyed with the reason; it is never silently dropped.
- **Page search (`find_pages`).** SQLite full-text search (BM25, porter stemming) over the company's pages, limited to the latest year's reports. With `near`, a page counts only where the phrase sits within 12 words of a word such as "increased", "due", "driven", "mainly": that is how a sentence that explains a change is told from one that only prints the figure. Pages with "(Increase)/Decrease in …" are left out of that search, because those are lines of the cash flow statement.
- **Passage (`passage`).** What is sent to the AI from a page is 2,500 characters around the first place the phrase is found with such a word close by.

### 6.2 Explain like I'm new (`explainer.py`) — built
Two parts, so that the summary never depends on the AI being available.

**Written by rules, always there (`plain`).** Five sections from the figures: Is it growing? · Is it making money? · Does the profit turn into cash? · Is it safe? · What to watch. The sentences put ratios in everyday terms: "Out of every ₹100 of sales, ₹11.20 was left as profit after all costs, interest and tax", "For every ₹100 of profit it reported, ₹38 of cash came in from the business", "For every ₹100 of bills due within a year, it has ₹178 of cash and other assets that turn into cash within a year". Each section carries a one-line meaning of its term, the colour of the matching health area, and a link from every sentence to the ratio or figure behind it. Amounts are worded by `analysis/words.py` (₹1,805 crore, $391.0 billion). A return on equity above 60% is explained (a small owners' stake, from buybacks or debt), because the bare number misleads a newcomer.

**Written by the AI, on request (`business`).** "What the company does" and "How it makes money", from a few passages of the latest report (12,000 characters at most, so the Groq fallback can take it):
- A US annual report: the business section ("Item 1") from its heading, and the two pages after it. Nothing else.
- Otherwise: the sentence in the notes that states what the company "is engaged in" or its "principal activities" (the group's own statement in preference to the standalone one); a page that opens with a heading such as "Company overview"; and the note that names the business segments (the textbook definition of a segment is skipped).
- If no passage qualifies (a spreadsheet, or a file with only the statements), nothing is sent and the screen says so.

The prompt asks for short plain sentences, only facts from the pages, numbers copied exactly, and a page for each sentence; the pages are marked as data, not instructions. **Checking (`check`):** a sentence stands only if the page it cites was one that was sent and every number in it is printed in that passage (commas ignored; a lone digit without a % sign is treated as a count). Otherwise it is shown greyed with the reason. Looking at the summary never calls the AI: an earlier answer is found by the request hash (`llm.cached`), and a new one is asked for only by the button, which says exactly which pages will be sent.

### 6.3 Ask anything, with follow-ups (`ask.py`) — built

A panel on every company screen (the **Ask** button in the header), and an "Ask about this" button beside a ratio's working, a figure's source and each red flag, plus "Why?" on every line of the Changes tab. The conversation is kept per company in `chat_threads` and `chat_messages`, on this laptop.

**Rules first, AI only where rules cannot go.** Figures, ratios, meanings, trends, comparisons, the health card and the flags are answered by fixed rules, with AI off or on. The AI is asked only for an explanation from the report's own pages ("why" questions and questions about the text), only when it is set up, and only if the reader leaves the tick box on. The box says what would be sent.

**1. Understanding the question (`understand`), by rules.**
- *What it is about:* the names in the glossary (6.4), longest first, so "net profit margin" is not read as "profit". Parts of the report have their own names (`TOPICS`: auditor, contingent liabilities, related parties, segments, risks, outlook, legal cases, dividends, employees, subsidiaries, customers).
- *Which year:* "2023", "FY23", "last year", "the year before" (counted from the year of the last answer).
- *What is wanted:* `value` · `learn` · `working` (how is it calculated) · `why` · `trend` · `compare` · `where` (which page) · `lookup` (what the text says) · `flags` · `health` · `flag` · `claims` (does what management says hold, 6.6) · `what_if` · `unknown`.
- *Follow-ups:* a question that names nothing of its own ("why?", "and in 2023?", "how is it calculated?", "is that good?") is about what the reader was looking at when they asked, or else what the last answer was about. A question that names something new starts afresh.
- *Special cases:* "should I buy this stock?" gives the health card and says FinSight does not give advice ("stock" there is not inventory); "is it manipulating earnings?" explains the Beneish score; "could it go bankrupt?" the Altman score.

**2. The answer is a list of blocks** the screen knows how to draw: text, a definition, the working (formula, the figures used with links, the result), facts, a trend chart, a table, pages with the matching words marked, flags, the five health lines, a link into a tab, a note, and the AI's sentences. Amounts are worded by `analysis/words.py`. Three questions to ask next come from rules.

| Asked | Answer, from rules |
|---|---|
| a figure or ratio | its value, last year's, how it moved (in %, percentage points, days or times as suits it), and the sum behind it |
| how is it calculated | the formula with this company's figures in it; for a printed figure, a link to its page |
| trend | first to last year, growth a year for money, in how many years it rose, and a chart |
| compare | two years of one thing, or two things in one year |
| why did a margin or profit move | each cost line as a share of sales in both years, biggest move first, counting only the costs that sit above that profit (materials, purchases and the change in stock are taken together as "materials used"); for a profit in money, how sales moved and how the share of sales kept moved |
| why did a ratio move | each figure behind it, before and after |
| why did a balance move | its move beside the move in revenue |
| any "why" | also: a flag that touches the figure, and the pages where the report explains it (6.1) |
| a part of the report | the pages that cover it; for the auditor, first what FinSight's own wording checks found (5.7) |
| anything else | a word search of the latest report, or "I could not find that" with a hint of what can be asked |

When a year is not on file, or a ratio has no number, the answer says so and gives the reason; it never fills the gap.

**3. The AI's part (`written`).** One call with the question, the last few turns, the figures used (numbered E1, E2 …, each already worked out in Python, including the change itself so that no arithmetic is needed) and up to three passages. The prompt (`ask.v1.txt`) asks for 2 to 5 short sentences, each listing what it rests on (`E3`, `p.41`), "Interpretation:" in front of anything the evidence does not state, and no advice; the passages are marked as data. Every sentence is checked (6.1): what it cites must have been given, and its numbers must be there. The answer records the provider and, in plain words, what was sent; the same line goes in the privacy log. If the AI fails, the rule-written answer stands and a note says why. Nothing is written to the database until the answer is ready, because the AI client logs each call on its own connection and SQLite takes one writer at a time.

**What-if questions** ("what if revenue falls 15%?", "how far can revenue fall before…") are read by rule and worked out by the what-if model: see 6.8.

### 6.4 Learn mode (`glossary.py`) — built
About 90 terms written by hand, so a definition is always right and never depends on the AI: all 26 ratios, 33 figures, the two scores, and 17 ideas (consolidated and standalone, the auditor's opinion, emphasis of matter, going concern, contingent liabilities, related parties, CAGR, percentage point, profit and cash, the financial year, minority interest, deferred tax, other comprehensive income, lease liabilities, restated figures, provisions). Each has the names a question may use for it; a test checks that no name means two things and that every ratio is covered.

"What is ROCE?" gives the meaning, a rule of thumb where one is honest (shown as such), **this company's number**, the sum behind it with links, and its history. An idea with no number gives the meaning alone. The glossary is also what the question engine uses to recognise what a question is about.

### 6.5 Looking into a flag (`analysis/investigate.py`) — built

**Rules, not an AI loop.** The first design had the AI choose what to test next. No AI call could be tested (no keys), and the tests for each flag are known ahead of time, so every flag has a fixed **playbook** in Python. It runs in a few milliseconds, gives the same answer every time, and sends nothing anywhere.

**A playbook** takes the flag's own figures and tests each explanation a reader would think of. Each explanation comes back as a **finding**:

| Status | Meaning | Shown under |
|---|---|---|
| `supported` | the figures show it, with its size | "What the figures point to" |
| `open` | the figures cannot settle it: the answer is in a note. Says what to read and gives the pages found | "Only the notes can settle" |
| `ruled_out` | the figures show it is not the reason, and why | "Ruled out by the figures" (folded) |

A finding carries its title, one sentence with the numbers, how it was tested, the numbers (linked to Ratios and Figures), an amount and its share where a share is honest, and pages from the report.

| Flag | What is tested |
|---|---|
| `PROFIT_NOT_CASH` | a **bridge from profit to cash** (below); then customers paying later, stock, suppliers paid down, advances and other assets, income with no cash behind it, tax paid, and whatever is left over |
| `RECEIVABLES_SURGE` | days at the year end against last year (the same days the flag uses), growth against sales growth, how much cash it tied up, a bought business |
| `INVENTORY_BUILDUP` | the same for stock, on one cost basis for both years |
| `DEBT_OUTPACING` | a **funding bridge**: cash from operations, less plant bought, less dividends, gives what was short or left over; then capex, payouts, working capital, borrowed money left unspent, a bought business, losses |
| `LOW_COVERAGE` | profit fell, interest rose, more debt, or a dearer rate (interest ÷ average debt in both years) |
| `LIQUIDITY_TIGHT` | short-term debt, payables above receivables and stock ("by design": customers pay first, as at Apple), cash against what falls due |
| `NEG_FCF_PROFITABLE` | capex above depreciation (building), weak cash from operations, working capital |
| `MARGIN_SQUEEZE` | each cost line as a share of sales against the flag's own base year (`costs.py`, shared with Ask) |
| `OTHER_INCOME_HEAVY`, `EXCEPTIONAL_REPEAT` | its size against profit, and year by year |
| `BENEISH`, `ALTMAN` | each part's push on the score, with a title that says which way it moved ("In this model a fall here pushes the score up") |

Wording flags (the auditor's opinion, going concern and the like) have no playbook: the passage and its page are the evidence. The API says so with a 409.

**The bridge.** Net profit, plus depreciation, gives "the cash you would expect". Then one step each for customers, stock, suppliers, advances and everything else, down to cash from operations as printed. It is a single chain, so the steps add up exactly (Kaynes FY2024: 183.29 + 25.14 = 208.43, down to 70.14). Shares are "of the cash absorbed", never of a total that overlapping causes would push past 100%. When 25% or more of the absorbed cash is in no named line, that is its own finding; at 40% or more the verdict says so ("But 79% is not explained by them").

**Pages.** Searches for a bought business, fair-value gains and the like use the page search of 6.1, with words that must sit near the phrase. FTS5's own `snippet()` fails on some overlapping phrases with a misleading "database disk image is malformed"; `find_pages` then cuts the snippet in Python. The database was checked and is sound.

**The verdict** is written from the findings: the supported ones in order of size, how many were ruled out, and what the notes must settle. **The trail** ("How this was worked out") lists every test with its result.

**In Ask.** A question about a raised flag ends with "Looking into it:", the verdict, the top three findings, and a link that opens the flag with its investigation showing.

### 6.6 What management says, against the figures (`analysis/claims.py`) — built

**Rules, not AI.** The first design had the AI pull claims out of the text. The reader here is a set of rules, strict on purpose: a statement is taken only when the rules are sure what it is about. A missed sentence costs little; a wrong "does not match" would cost the reader's trust. On the real reports there is no false alarm.

1. **Which pages.** Only the latest report's pages **before the accounts**: before the auditor's report or the first page a statement was read from, whichever comes first. So notes and the statements themselves are never read as "management speaking". Only pages of prose count (a page that is mostly figures is a table).
2. **Which sentences.** Left out: forecasts and targets ("expect", "aim", "guidance"), the market or the industry, a sentence that names both sets of accounts or the one not on screen, a sentence about another year.
3. **What is stated (`read`).** A metric the rules know (revenue, EBITDA, operating profit, profit before tax, net profit, cash from operations, the margins, ROCE, ROE, debt to equity, net debt to equity, interest cover, current ratio; with the spellings reports use, such as "EBIDTA" and "PAT") and a number tied to it:
   - an **amount** ("revenue of ₹18,046 Mn"), for this year or the one before ("from ₹2,162 crore in FY23")
   - **growth** ("a 60% growth", "decreased by 38%")
   - a **change** in money ("an increase of $2,750 million")
   - a **margin** or a **ratio** at a level ("EBITDA margin stood at 14.1%", "ROCE of 22.0%")
4. **What is left alone.** A metric of one part of the company (a business, a region, a product: any proper noun before the metric, or "from the Chemicals Business" after it); a share of something ("38% of net sales"); the number of a cause ("driven by volume growth of 2%"); "Revenue expenditure" (a cost); "include $7.7 billion of…" (a part of the total); a change in a margin (only its level is checked).
5. **Holding it against the accounts (`Checker`).** Reports differ on what a word means, so each metric has more than one reading: revenue or total income; EBITDA with or without other income; net profit or the owners' share; profit before tax before or after exceptional items. The reading that fits best is used and named. Then:
   - **Matches:** within rounding of the digits stated ("₹2,744 crore" is good to the crore, "about ₹900 crore" to the hundred; growth to half its last digit plus 0.2 points).
   - **Close, not exact:** further off than rounding, yet within 5% for an amount, 3 points for growth, 1.5 points for a margin. Usually the report measures the item its own way.
   - **Does not match:** anything further. For ROCE, ROE and the like the note adds that companies work these out in different ways.
   - **Could not be checked:** the figure needed is not on file, with the reason.
   - A number that does not fit the accounts on screen is tried against the **other set of accounts** (standalone when consolidated is on screen) before it is called a mismatch, whatever it is: an amount, a change, a growth rate, a margin or a ratio. The board's report often speaks of the standalone accounts without saying so. A fit there reads "This is the standalone change for FY2025. The standalone accounts are not the ones on screen.", and the working shows that set's figures, labelled as such and not linked (the Figures tab shows the other set).
   - A change is stated by its size ("increased by ₹132 crore"), so sizes are compared; the note says which way the accounts moved ("a rise of", "a fall of").
6. **Statements without a number** are held to a rule: "debt-free" (no borrowings; "close" if cash is larger than debt), "net cash", "record/highest-ever revenue or profit" (highest of the years on file; "ever" cannot be checked and the note says so), "strong cash flows" (cash from operations at least 80% of profit).
7. **The list.** Each statement once (the pages that repeat it are listed), the ones that do not match first. Each shows the sentence with the number marked, its page, "the report says" beside "the accounts give", a note, and the figures used.

| Report | Read | Result |
|---|---|---|
| Kaynes FY2024 | 14 | 10 match; 2 close (standalone profit, a few lakh off); 1 does not match (ROCE 22.0% against 14.5%: a difference of method); 1 could not be checked |
| SRF FY2024 | 15 | 12 match; 3 close (EBITDA ₹2,744 crore against ₹2,667 crore with other income) |
| Coca-Cola FY2023 | 9 | 9 match |
| Apple FY2024, Atul FY2024 | 0 | Apple's discussion speaks of products and regions; Atul's file is a results filing with no letters |

**In Ask.** "Does what management says match the accounts?" gives the count, the ones to look at, and a link to the Claims tab.

### 6.7 Compare two companies (`analysis/compare.py`) — built

By rule: no AI. `/compare?a=&b=` on the screen, `GET /api/compare` behind it.

- **Year:** the latest year both companies have; if they share none, each one's latest, and the screen says so. Each side can be consolidated or standalone.
- **Ratios and growth are compared as they are** (no currency involved). 26 ratios plus revenue, EBITDA and profit growth and a multi-year growth rate, in five areas: Growth, Profitability, Balance sheet, Cash flow, Efficiency.
- **Who is ahead:** for each measure the better one wins, using the ratio's own "higher is better" or "lower is better". Within 5% of each other is even. Words in place of a number are judged too: "Net cash" beats any debt ratio, "Operating loss" loses to any margin. An area goes to whoever wins more of its measures.
- **Amounts** (revenue, profit, debt and so on) are shown each in its own money. They are set against each other **only when the reader types an exchange rate**: no rate is assumed or fetched.
- **Verdict:** written from the table alone: who is ahead in how many areas, on what, and the widest gap in each of the three areas where they differ most.
- **What makes it unfair is said first:** a bank on either side, different years or year-ends, consolidated against standalone, different accounting rules (Ind AS, US GAAP), a large difference in size.
- The screen also shows both health cards side by side, six charts of both companies over the years, and each side's raised flags.

### 6.8 What-if: sliders, questions in words, tipping point (`analysis/whatif.py`, `agents/scenarios.py`, `agents/ask.py`) — built

By rule: no AI anywhere in it. The question in words is read by rules too.

**Base:** the latest year's own figures. **Result:** before and after for 15 measures (revenue, EBITDA and its margin, net profit and its margin, interest cover, cash from operations, free cash flow, total and net debt, debt to equity, net debt to EBITDA, ROCE, current ratio, cash conversion), and which red flags would be raised or would clear.

**How it works.** A scenario is the year's figures with a few of them moved. Every ratio and every flag is then worked out from the moved figures **by the same code** that works them out from the real ones. So with nothing moved, "after" is exactly "before", and the balance sheet still balances after every change (tested).

**Levers** (16; a company gets only those its statements allow, and the screen says why another is missing):

| Lever | Meaning |
|---|---|
| `revenue_pct` | revenue up or down, %. Cost of goods, stock, receivables and payables move with it |
| `cost_pct`, `cost_ratio_pp` | cost of goods for each unit of sales, in % or in points of sales |
| `employee_pct`, `other_expenses_pct`, `sga_pct`, `rnd_pct` | that cost line, % |
| `debt_pct`, `debt_abs`, `debt_rate` | borrow or repay (in % or as an amount), and the rate on new debt |
| `interest_rate_pp` | the rate on all debt, in points. Used only when the year's interest gives a believable rate (above 0, at most 20%) |
| `tax_rate` | the tax rate; rests at the year's own |
| `capex_pct` | capital spending |
| `dso_days`, `dio_days`, `dpo_days` | days customers take to pay, stock is held, suppliers are paid |

**What it assumes** (shown on the screen, in the answer and in the PDF): only cost of goods moves with sales; other income and one-offs stay; working capital moves in step with sales; tax at the year's rate, with none coming back on a loss; new debt at today's rate unless one is given, and repaid debt takes its share of the interest with it; borrowed money stays in cash, and money that goes out is taken from cash, then bank balances, then liquid investments, with any gap covered by short-term borrowing (and said); it is a first-order model of one year, not a forecast.

**Presets:** Recession (sales −15%), Cost spike (cost of goods +10%), Rate hike (interest +2 points).

**The What if tab:** sliders with a typed box each, the presets, a sentence that says the result, the table of before and after with "better" or "worse", the flags that would switch, "Keep to compare" (up to four, kept in the page's address so a bookmark brings them back; nothing is saved in the database), and "Find the tipping point". On a phone the two figures that matter stay in sight while a slider moves.

**In words, through Ask:**

> what if revenue drops 15%, or raw material costs go up 5 points, or they borrow another 500 crore at 9%?

- `scenarios.read()` turns the words into levers and amounts by rule: families of words for each lever, the direction ("drops", "doubles", "halves"), the unit (%, points, days, an amount with crore, lakh, million or billion), and alternatives split on "or" or a list of sizes ("falls 10%, 20% or 30%"). Up to four cases are set side by side.
- **What it cannot model is said:** "power costs" or "a new competitor" come back as "Not worked out", with the list of what can be moved. A lever this company lacks is refused with its reason.
- **Follow-ups build on the last case:** "and if costs also rise 5%?" adds to it, "what about 30%?" changes its size, "why?" explains it and lists what the model assumes, "start again" clears it.
- **How far can it go:** "how far can revenue fall before interest cover drops below 2?" is solved by bisection on that one lever (`whatif.solve`), and the answer comes with the full before and after: "Interest cover reaches 2.00× with revenue 37.5% lower. Any further and it is below that line."
- Each answer links to the What if tab with the same case on the sliders.

### 6.9 Investor summary: PDF and workbook (`report/gather.py`, `report/pdf.py`, `report/excel.py`) — built

By rule: no AI, and nothing leaves the laptop. "Download" in the company header gives both.

`gather()` collects everything once, already in words, from the same code the screens use. `pdf.build()` and `excel.build()` only lay it out, so the report and the screens cannot disagree.

**The PDF** (ReportLab platypus; A4; 8 to 12 pages; about 70 KB; under a second):
1. **Cover:** company, year, which accounts, year end, four headline figures with the change on the year before, the overall rating, "Analysis, not investment advice" with what that means, and what is inside.
2. **Summary:** the health card (five areas, each with its rating as a word, what the figures show and the numbers), the key takeaways, and the plain-words sections.
3. **Financial performance:** revenue, EBITDA and net profit as bars; margins and returns as lines; the figures for up to five years.
4. **Balance sheet and cash:** cash from operations, free cash flow, total debt, net debt; the figures; "Can it pay?".
5. **Ratios:** every ratio by group, with the sum behind it.
6. **Red flags:** each raised flag with its severity, numbers, why it matters, the passage it rests on (with file and page), **what the investigation found** (each explanation with "the figures support this", "ruled out" or "cannot be told from the figures"), where that leaves it and what to check next; the two published scores; the checks that raised nothing; the checks that could not be run and why.
7. **What management says:** each statement with its number in bold, its page, and what the accounts give; mismatches first.
8. **What if:** the reader's own kept cases first (when downloaded from the What if tab), then the presets: one sentence each and one table of all cases side by side, with the flags each would raise or clear, and what the model assumes.
9. **Sources:** each file, the pages its statements were read from, the pages cited in the report, and how the report was made.

- **Charts** are drawn as vectors with ReportLab's own shapes (no matplotlib, no pictures): one measure a chart, one axis, the figure on every bar, every line named at its end with its latest value, a gap where a year is missing. Amounts on charts use the unit that keeps the labels short (₹ crore, ₹ lakh crore, $ million, $ billion); where five years stand close the years are written FY20 … FY24.
- **Status is never colour alone:** every rating, severity and result is a word on a tint.
- **Fonts:** the first system font that has ₹ and a true minus sign is embedded (Helvetica on a Mac, DejaVu or Noto on Linux, Segoe UI or Arial on Windows). If none has them the built-in font is used and ₹ is written "Rs ". A character the font lacks is left out, never drawn as an empty box.
- The foot of every page carries the company, the year and "Analysis, not investment advice". It is drawn after the content, so the page reads top to bottom when copied or read aloud.

**The workbook** (openpyxl): Summary, Key figures (as numbers, in ₹ crore or $ million), Ratios (numbers with their formats and the sum behind each; words where there is no figure), Red flags (every check with its result), Claims, What if, Sources.

---

## 7. API (FastAPI, prefix `/api`)

**Built:**

| Method and path | Purpose |
|---|---|
| `GET /ai/status`, `POST /ai/test/{provider}`, `GET /ai/log` | provider status, connection test, the privacy log |
| `GET, POST /companies` · `GET, PATCH, DELETE /companies/{id}` | list (with revenue and profit by year, failed checks), create, rename, delete |
| `POST /documents` | upload (multipart `file`, optional `company_id`) |
| `GET, PATCH /documents/{id}` · `POST /documents/{id}/retry` · `DELETE /documents/{id}` | status and progress, set the unit, re-read, delete |
| `GET /documents/{id}/pages/{n}.png` | a page picture |
| `GET /documents/{id}/statements` | the working paper: every line as printed, each figure's marks, and the checks |
| `GET /items` | the standard items |
| `PATCH /cells/{id}` | `{value}` correct, `{confirm}` or `{reset}` |
| `PATCH /rows/{id}` | `{item_code}` remap a line |
| `GET /companies/{id}/figures?scope=` | figures by year with sources, derived figures with their parts, checks |
| `GET /companies/{id}/analysis?scope=` | every ratio by year with its inputs, basis, notes and reason; trend series and insights; the health card; every red-flag rule with its status; the Beneish and Altman scores part by part; changes since last year |
| `GET /companies/{id}/summary?scope=` | the plain-words summary: the rule-written sections, the AI-written part if it was asked for before, and whether the AI can run and what it would send |
| `POST /companies/{id}/summary/business?fresh=` | ask the AI what the company does (the only part of the summary that leaves the laptop); 409 with the reason when it cannot run |
| `GET /companies/{id}/chat?scope=&kind=&code=&year=` | the conversation so far, questions to start with (shaped by what the reader is looking at), and whether the AI can run and what it would send |
| `POST /companies/{id}/chat` | `{question, scope, focus, use_ai}`: answer one question and keep both sides |
| `DELETE /companies/{id}/chat` | clear the conversation |
| `GET /companies/{id}/search?q=` | full-text search across the company's reports |
| `GET /companies/{id}/flags/{code}/investigation?scope=` | what is behind a raised flag (6.5): the question, the verdict, every finding, the bridge and the trail. 404 for an unknown flag, 409 when the flag is not raised or is a wording flag |
| `GET /companies/{id}/claims?scope=` | what management says against the figures (6.6): the headline, the count by result, and each statement with its page |
| `GET /compare?a=&b=&scope_a=&scope_b=&rate=&rate_from=` | two companies side by side (6.7): each side, the areas with every measure and who is ahead, the amounts, six charts, both health cards, the verdict and the caveats. 400 for the same company twice or a rate for the wrong currency |
| `GET /companies/{id}/whatif?scope=` | what a scenario starts from (6.8): the levers this company allows with today's values, the 15 rows, the presets, what the model assumes; or `ready: false` with the reason |
| `POST /companies/{id}/whatif` | `{scope, scenarios: [{name, changes}]}` (up to five): each case worked out, with its rows, the flags that switch, notes and a sentence. 409 with the reason when there is nothing to build on |
| `POST /companies/{id}/whatif/solve` | `{lever, row, target, below, side}`: how far one lever can move before a measure crosses a line |
| `GET /companies/{id}/report.pdf?scope=&s=` · `GET /companies/{id}/report.xlsx?scope=&s=` | the investor summary as a PDF and as a workbook (6.9). `s` carries the reader's kept what-if cases. 409 with the reason when the company has no figures |

Sessions commit **before** the response is sent, so a screen that refetches the moment it hears "ok" never sees stale figures.

---

## 8. Frontend

**Look.** An auditor's working paper: pale ledger background, dark green for proven, amber for "look", red for "does not add up", a yellow highlighter over the figure on the original page. Libre Franklin (bundled, not fetched) with tabular numerals. Negatives in brackets. Indian companies in ₹ crore, others in millions. Light and dark themes.

**Built:**

| Screen | What it does |
|---|---|
| Companies `/` | upload box; each company with revenue, net profit, a small revenue-by-year bar and whether all checks agree |
| Company header (all tabs) | name, rename, consolidated or standalone (kept in the address as `?scope=`), whether the arithmetic checks agree, reading progress, **Download** (the investor summary as PDF, the figures as Excel), Ask |
| Compare `/compare` | pick two companies (and which accounts of each); the verdict and what makes the comparison unfair; who is ahead in each of five areas, measure by measure; amounts each in its own money, with a box for an exchange rate; six charts of both over the years; both health cards and raised flags |
| Overview `/c/[id]` | (a bank or finance company gets four figures: revenue, net profit, net margin, return on equity; three charts; "Not rated" on the health card) six key figures for the latest year with the change since last year and a small trend line; the health card (five lines, each opens to its numbers and its rule); the flags that were raised; "in plain words" (four questions answered from the figures, plus what the company does when the AI is asked); "what the numbers say"; six charts: revenue and profit, margins, profit into cash, debt, returns, working capital days |
| Red flags `/c/[id]/flags` | each raised flag with its severity, the numbers (linked to Ratios and Figures), why it matters and what to check; **"Look into it"** opens what is behind the flag (6.5): the verdict, the bridge as a waterfall, what the figures point to, what only the notes can settle, what was ruled out, and how it was worked out; for wording flags the passage and the page itself; "Notes to read yourself"; the Beneish and Altman scores on a scale and part by part; the rules that were clear and those that could not be run |
| Claims `/c/[id]/claims` | what management says against the accounts (6.6): the headline and the count by result; each statement with the number marked in its sentence, the page (opens beside), "the report says" next to "the accounts give", a note and the figures used; mismatches first, a long list of matches folded |
| Figures `/c/[id]/figures` | figures by year (printed and calculated); click a figure to see its page with the number highlighted, or the sum behind it; checks |
| Ratios `/c/[id]/ratios` | all 26 ratios by year in five groups; click one for its formula, the figures used (each links to Figures), notes, what it tells you, and its history |
| Changes `/c/[id]/changes` | what moved since last year, material lines first; click a line to find where the report talks about it; "Why?" asks the Ask panel what moved behind it |
| What if `/c/[id]/whatif` | the latest year reworked after a change (6.8): four groups of sliders with a typed box each, three presets, the result as a sentence and as a table of before and after, the flags that would switch, keep up to four cases side by side (in the address), find the tipping point, ask a what-if in words, what the model assumes |
| Ask panel (every company tab) | questions and answers beside the page: starters, the working, charts, tables and report pages inside the answers, three next questions, links into the tabs, a tick box for the AI that says what it sends (an AI-written answer carries no label of its own; only sentences that could not be confirmed are greyed and counted), and "Clear" that asks first. Opens from the header, from a ratio's working, a figure's source, a flag, the Claims tab, or "Why?" on a change. On a phone it fills the screen; on a very wide screen the page moves over for it |
| Reports `/c/[id]/reports` | the uploaded reports with unit setting, re-read and delete; add another year; search in the reports; delete the company |
| Working paper `/c/[id]/review/[doc]` | every line as printed beside the page; marks on each figure; "only lines that need a look"; correct, confirm, undo; remap a line; arrow keys |
| Top bar (every screen) | Companies, Compare; at the right, "AI calls today · Gemini N · Groq N" beside the theme button (from `/ai/status`, refreshed every 30 seconds). Hovering shows any trouble: no key, key turned away, the day's allowance used up. On a phone the two counts sit one above the other; under 375 px only the dot is left. "AI off" or "Backend not running" replace it when that is the case. The former "AI and privacy" screen (`/settings`) was removed |

Page pictures are rendered by the backend (PNG), so no PDF viewer runs in the browser.

**Charts** (`components/charts.tsx`) are drawn by hand in SVG, with no chart library. Each has one y-axis, thin columns from a zero baseline or 2px lines, a legend, a readout on hover and on keyboard focus that lists every series for that year, and a "Table" button that shows the same numbers as a table. The three series colours are fixed in order (blue, orange, teal), were checked for colour-blind separation on both the light and the dark panel colour, and are never used to mean good or bad. Net profit and net margin are always teal.

Ratings and severities always carry an icon and a word (Fine, Watch, Weak; Critical, High, Medium, Low), never colour alone.

---

## 9. Testing

`cd backend && uv run pytest` runs 590 tests in under a minute, with AI off, no keys and a throwaway data folder, so a test can never send anything or touch real data.

| File | What it covers |
|---|---|
| `test_numbers.py` | reading printed figures, never guessing, unit words |
| `test_items.py` | label cleaning, known lines matched, look-alikes left alone |
| `test_detect.py` | the company name: the Example Finance Services report that was named after its promoter; 16 names as printed (TCS, HDFC Bank, ICICI Lombard, L&T, M&M, ONGC, Dr. Reddy's …); exchanges and registrars never win; a subsidiary's report bound in; capitals-only names; a heading stuck to the name; the file-name hint; the finance-company layout |
| `test_bridge.py` | every definition in 4.8 including exceptional items printed with either sign, associates inside or after PBT, capex sign, N/A reasons; the checks |
| `test_reports.py` | a synthetic report through the real upload endpoint as PDF, xlsx and CSV: figures, sources, working-paper marks, a planted misprint is caught, a wrong correction is caught and undone, remap is remembered, unit change, search, duplicates, password-protected, scanned, damaged and statement-less files, second report joins the same company, other websites are refused, AI off sends nothing |
| `test_ratios.py` | all 26 ratios against hand-worked values; averages and the closing-balance fallback; cost base never revenue; labels in place of misleading numbers (loss year, net cash, no interest cost, operating loss, negative net worth); the reason when a statement is missing; days from the real year length; growth in words; CAGR; trend direction; insights; material changes |
| `test_health.py` | every health rule on both sides of its line: growth bar in rupees and elsewhere, a year that fell, profit slump, loss and turnaround wording, leverage and interest cover, the debt-to-equity fallback, cash conversion and free cash flow, margin direction, the overall rating, one year, a bank |
| `test_flags.py` | every red-flag rule flagged, clear and skipped; an auditor's resignation on real wording and the routine wording that must not trip it; the two notes to read, found with their yardstick; all eight Beneish parts and the score by hand, its three zones, never filled with a neutral 1, same cost basis in both years; Altman by hand with its stand-ins named; the text rules on real wording and on the boilerplate and denials that must not trip them; ordering; a bank gets only the text rules |
| `test_explainer.py` | the plain-words sentences by hand; money in words; which pages are picked for a US and an Indian report; every number in an AI sentence must be on the cited page; the summary endpoints with AI off; and, with a stand-in provider (no network), the AI part checked, cached, logged and its failure reported without leaking the key |
| `test_ask.py` | how 33 questions and 10 follow-ups are understood; each kind of answer with numbers worked by hand (value, working, trend, compare, why for a profit, a margin, a ratio and a balance); a missing year or figure is said, not guessed; learn mode; no name in the glossary means two things; the chat endpoints (kept, cleared, removed with the company, bad requests); page search; and, with a stand-in provider, the AI's sentences checked against what they cite, the tick box keeping a question on the laptop, the log, and a failure that leaves the rule-written answer |
| `test_investigate.py` | every numeric flag has a playbook; the profit-to-cash bridge worked by hand and adding up; shares of the cash absorbed; year-end days as the flag uses them; debt, interest cover, liquidity "by design", free cash flow, margins, other income, exceptional items and the score parts; page pointers; the wording of the verdict; the endpoint (404, 409); the Ask answer with its findings and link |
| `test_claims.py` | which pages and sentences are read; 13 real sentences from the Kaynes, SRF and Coca-Cola reports read into amounts, growth, changes, margins and ratios; 12 sentences about a part, a share or a cause that must give nothing; rounding by the digits stated; both readings of EBITDA and of revenue; the other set of accounts; statements without a number; each statement listed once, mismatches first; the rupee sign that PDFs print as a backtick; the endpoint and the Ask answer; a change, a growth rate and a margin that fit only the other set of accounts; a fall said as a fall |
| `test_compare.py` | who is ahead on each kind of measure, words that beat or lose to numbers, ties within 5%, the year both have, an exchange rate only when given, every caveat, the verdict's sentences, and the endpoint with its refusals |
| `test_whatif.py` | each lever worked by hand on the sample; nothing moved gives the year back exactly; the balance sheet balances after every change; where money that goes out is taken from; a loss brings no tax back; flags that switch on and off; the tipping point; 40 questions in words read into levers, sizes and alternatives; what cannot be modelled is handed back; follow-ups; the endpoints and their refusals |
| `test_llm.py` | the one door for AI calls, with stand-in providers (no network): a refused key is asked once and then left alone; a day's allowance that is used up is not asked for again until it is back; an overloaded or slow provider is not waited on twice and rests; a wait runs out on the wall clock, so also while the laptop sleeps; the tokens-a-minute allowance on a made-up clock; a short wait named by the provider is made once; every failure in plain words; no key or project id is kept |
| `test_report.py` | everything gathered for the summary, in words; the PDF opened and read back: every section in order, the same figures, the passage a flag rests on, "Analysis, not investment advice" on every page; the reader's own cases first; five years with gaps, a loss and a very long name; the workbook's figures as numbers; a chart with no figures says so; text a font cannot print |
| `test_golden_merge.py` | two real Apple reports (FY2024 and FY2022) in one company: five years, 67 more figures read off the pages by eye, the right report used for each year, nothing wrongly marked restated, each year's own closing date, and five-year trends and ratios against hand-worked values |
| `test_golden.py` | five real annual reports (Apple FY2024, Coca-Cola FY2023, SRF, Atul and Kaynes FY2024) against `golden.json`: **196 of 196** figures that were read off the printed pages by eye match, every arithmetic check agrees, and EBITDA − D&A = EBIT. Skipped when the PDFs are not in `data/golden/` |

The frontend passes `tsc`, `eslint` and `next build`, and every screen was exercised in headless Chrome in light, dark and at phone width, with no console errors: upload, trace, correct and undo, remap, search, delete, overview charts with hover, keyboard and table view, ratio trace, changes, consolidated and standalone, the health card, red flags and "Look into it", claims, the Ask panel, compare, what-if (sliders by mouse and keyboard, typed values, presets, keep and load, the tipping point, links from an answer), and the Download menu (both files downloaded through the browser, by mouse and by keyboard). The PDF was built for all six test companies and every page was looked at.

**Run with real AI** (section 3): summaries, questions, label matching, the cache, and every failure path that the free tiers produced.

**Not tested yet:** the second reading on a real, long annual report with a real key (it was confirmed on the made-up five-page report only; the free allowance is too small for more); a real report with a qualified audit opinion or an auditor's resignation (the wording rules were tested on written examples, shown to stay silent on real clean reports, and shown working on a made-up report); banks, and finance companies beyond one (the Example Finance Services FY2025 report was checked by hand: every figure read, in both sets of accounts, matched the pages, and all arithmetic checks pass); quarterly reports; the PDF on Windows or Linux fonts (the fallback is tested, the look is not).

---

## 10. Build order

| Phase | What | State |
|---|---|---|
| 0 | Project, database, AI client with fallback, limits and privacy log | **Built and tested**, and run with real keys |
| 1 | Upload, layout reader, statement finder, standard items, derived figures, checks and column sums, working paper with click-to-source, corrections, spreadsheets, tests | **Built and tested** |
| 2 | Ratio registry (5.2–5.3), trends, year-on-year, dashboard charts | **Built and tested** |
| 3 | Health card, plain-English summary, red flags incl. Beneish and Altman | **Built and tested.** The AI-written part of the summary was also run with real keys |
| 4 | Ask anything with follow-ups (6.3), learn mode (6.4), text-section finder | **Built and tested.** Answers come from rules; the AI's explanations were also run with real keys |
| 5 | Looking into a flag (6.5), what management says against the figures (6.6), three more flags (5.7) | **Built and tested.** By rules alone: no AI is used, so nothing here waits for keys |
| 6 | Compare (6.7), what-if with sliders, questions in words and the tipping point (6.8), investor summary as PDF and workbook (6.9) | **Built and tested.** By rules alone |

---

## 11. Limits and risks

| Limit or risk | What is done about it |
|---|---|
| Questions are understood by rules, not by a language model | It knows about 90 terms and a dozen parts of the report. Anything else falls back to a word search of the report, and the answer says so. A typo in a term is not corrected |
| "Why" from the figures shows what moved, not management's reasons | The answer says exactly that, and lists the pages where the report explains it. Only the AI part (when on) puts the reasons in words, and each sentence is checked against what it cites |
| A report laid out in a way the reader has not seen | Checks and column sums fail or stay silent, so its figures are not marked proven; the working paper shows what was read beside the page |
| A label no rule knows | Left unmatched, never guessed. The AI (labels only) or the user maps it once and it is remembered |
| Scanned PDFs | Detected and refused with a plain message. OCR is not built |
| Quarterly reports | Detected and warned about. Only full-year columns are handled |
| Banks and NBFCs | Detected (banking words or the finance-company balance sheet). The statements are read and checked, but the view is short: four key figures, "Not rated", wording-based flags only. Loans and borrowings sit under the long-term items because the layout gives no split. Bank metrics (NIM, NPA, CASA) are not built |
| US-style P&L detail (segment sales, operating expense lines) | Read and shown, but no check vouches for them yet |
| Gemini free tier may use what is sent to improve Google's products | Fine for published reports. For confidential files use a paid key or switch AI off. Stated in the README |
| Free-tier limits are tight | Gemini's free tier gave 20 requests a day for this model (failed ones count) and was often overloaded; a report uses about four. Groq allows 8,000 tokens a minute: two or three questions. The app keeps inside both, never asks a provider that has said no, falls back to Groq for text, and says in plain words when to come back. For regular use a paid Gemini key (or another model with a larger allowance, set in `GEMINI_MODEL`) is the fix |
| The second reading of page pictures was confirmed on one small report only | It worked and agreed on every figure of the made-up report. The free allowance did not stretch to a real 200-page report. When it cannot run, a report is read by the local reader alone and says so; the arithmetic checks still vouch for the figures |
| A provider's wait ("free again in 50 minutes") is counted on the wall clock | So it also runs out while the laptop sleeps. The per-minute limits use the steady clock, which stops in sleep: after waking, the app may hold back for up to a minute more than needed |
| What-if is a first-order model of one year | It says so on the screen, in every answer and in the PDF, and lists what it holds still. It shows direction and rough size, not a forecast |
| A what-if question is read by rules | It knows the levers and the usual ways to say a change. What it cannot model is handed back by name, never guessed |
| Comparing two companies is only as fair as they are alike | Different years, year-ends, accounting rules, sizes or a bank on one side are each said before the score. Amounts are never converted unless the reader gives the rate |
| The PDF needs a font with ₹ | The first system font that has it is embedded. Where none does, the built-in font is used and ₹ is written "Rs " |
| Beneish and Altman were fitted on other companies and times | Shown as screens with that caveat, part by part, and never worded as a verdict. Fast honest growth can trip Beneish (it does for Kaynes FY2024) |
| Wording rules can miss an unusual phrase, or fire on a quotation | Strict phrases with a denial check, always shown with the passage and the page so the reader can judge |
| An investigation tests the explanations it knows | Each flag has a fixed list. What the figures cannot settle is said to be open, with the pages to read; cash that no named line explains is shown as its own finding, never spread over the others |
| The claims check reads only what it is sure of | Sentences about one business, vague praise and unusual wording are skipped, so a clean result means "nothing checked was wrong", not "everything was checked". The count of statements read is always shown |
| "Does not match" can be a difference of method | ROCE, ROE and EBITDA are worked out differently from company to company. The note says so, and both readings of EBITDA and revenue are tried before anything is called a mismatch |
| Contingent liabilities and related party amounts are not read | The note is found and shown with a yardstick; the reader compares, or asks "what are the contingent liabilities?" and, with AI on, gets the pages read out in words |
| SQLite's `snippet()` fails on some overlapping phrases | Caught in `find_pages`, which then cuts the snippet in Python. The error text ("disk image is malformed") is misleading: the database checks out as sound |
| Not investment advice | Outputs are analysis. The health card says so, and the PDF says so on its cover and at the foot of every page |

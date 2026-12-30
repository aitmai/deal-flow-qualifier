# Deal Flow Qualifier

AI-powered VC deal screening tool. Add startup data to Google Sheets → Claude scores each deal on 7 weighted criteria → outputs a color-coded scorecard with PASS / WATCH / NO verdicts.

## Stack
- Python + Flask (server + SSE streaming)
- Anthropic Claude API (claude-sonnet-4-6)
- Google Sheets via gspread (input + output)
- Dark dashboard UI with live progress log

## Scoring Criteria (weighted, out of 100)
| Criterion          | Weight | Max Pts | What it measures                        |
|--------------------|--------|---------|-----------------------------------------|
| Market Size        | ×2.0   | 20      | TAM size, growth rate, market timing    |
| Team               | ×2.0   | 20      | Founder background, domain expertise    |
| Traction           | ×2.0   | 20      | Revenue, users, growth signals          |
| Moat               | ×1.5   | 15      | IP, network effects, switching costs    |
| Business Model     | ×1.5   | 15      | Revenue clarity, unit economics         |
| Capital Efficiency | ×0.5   | 5       | Burn vs. revenue ratio                  |
| Risk               | ×0.5   | 5       | Overall risk (10 = lowest risk)         |

**Total: 100 points max**
- ≥ 80 → **PASS**
- 60–79 → **WATCH**
- < 60 → **NO**

---

## Setup

### Step 1 — Create the project folder and subfolders
```bash
mkdir C:\projects\python\deal-flow-qualifier
cd /c/projects/python/deal-flow-qualifier
mkdir agents sheets templates
```

### Step 2 — Place files into the correct subfolders
After downloading all files, move them into place:
```bash
mv qualifier.py agents/
mv sheets_reader.py sheets/
mv sheets_writer.py sheets/
mv dashboard.html templates/
```

Create required `__init__.py` files:
```bash
touch agents/__init__.py
touch sheets/__init__.py
```

Verify structure:
```bash
find . -type f -name "*.py" | sort
```

Should show:
```
./agents/__init__.py
./agents/qualifier.py
./app.py
./seed_deals.py
./sheets/__init__.py
./sheets/sheets_reader.py
./sheets/sheets_writer.py
```

### Step 3 — Copy credentials from competitor-mapper
```bash
cp ../competitor-mapper/credentials.json .
```

### Step 4 — Configure environment
```bash
cp .env.example .env
# Open .env and paste your ANTHROPIC_API_KEY
```

### Step 5 — Create Google Sheet
- Go to Google Drive and create a new sheet named exactly: `Deal-Flow-Qualifier`
- Add a tab named: `Deal-Submissions`
- Add these column headers in row 1 (exact spelling and case):
```
Company Name | Stage | Sector | Founded Year | Team Size | Monthly Revenue | Monthly Burn | Cash on Hand | TAM (billions) | Prior Funding | Notable Investors | Website | Pitch Deck Path | Description | YC Batch
```
- Share the sheet with your service account email from `credentials.json` (Editor access)
- The `Deal-Flow-Tracker` output tab is created automatically on first run

### Step 6 — Install dependencies
```bash
pip install -r requirements.txt
```

### Step 7 — Seed the sheet with sample data (optional)
Populates 10 real startups across PASS / WATCH / NO range to test the tool:
```bash
python seed_deals.py
```

### Step 8 — Run the app
```bash
python app.py
```

Open `http://localhost:5050` → click **▶ Run Analysis**

---

## Google Sheet — Deal-Submissions Column Guide
| Column             | Required | Example                                      |
|--------------------|----------|----------------------------------------------|
| Company Name       | Yes      | Acme AI                                      |
| Stage              | Yes      | Seed / Series A / Series B / Pre-Seed        |
| Sector             | Yes      | B2B SaaS / Fintech / Healthcare              |
| Founded Year       | No       | 2022                                         |
| Team Size          | No       | 12                                           |
| Monthly Revenue    | No       | $25K                                         |
| Monthly Burn       | No       | $40K                                         |
| Cash on Hand       | No       | $1.2M                                        |
| TAM (billions)     | No       | 50                                           |
| Prior Funding      | No       | $2M                                          |
| Notable Investors  | No       | Y Combinator, Sequoia                        |
| Website            | No       | acmeai.com                                   |
| Pitch Deck Path    | No       | (leave blank or local file path)             |
| Description        | Yes      | What the company does, traction, team background, why now |
| YC Batch           | No       | W24 / S23 (leave blank if not YC)            |

**Tips for the Description column:**
- Pack in as much signal as possible — Claude reads this field most heavily
- Include: what problem they solve, who the customer is, revenue/user numbers, team background, competitive angle
- Example: *"Acme AI automates invoice processing for SMBs using LLMs. $12K MRR, 3 months, 40 customers. Founder ex-Stripe engineer. Competing with Bill.com on price, 10x faster setup."*

---

## Project Structure
```
deal-flow-qualifier/
├── app.py                    ← Flask server + SSE streaming
├── seed_deals.py             ← populates Google Sheet with 10 sample deals
├── agents/
│   ├── __init__.py
│   └── qualifier.py          ← Claude scoring agent (weighted 100-pt scale)
├── sheets/
│   ├── __init__.py
│   ├── sheets_reader.py      ← reads Deal-Submissions tab
│   └── sheets_writer.py      ← writes Deal-Flow-Tracker tab (color-coded)
├── templates/
│   └── dashboard.html        ← dark analyst dashboard
├── credentials.json          ← Google service account (not committed)
├── .env                      ← API key (not committed)
├── .env.example              ← template
└── requirements.txt
```

## Score validation and recovery

All seven required scores must be numbers from 1 through 10, inclusive.
Fractional scores are supported; booleans, strings, nulls, missing values,
out-of-range values, and non-finite numbers are invalid.

A valid response needs one model call. An invalid response gets exactly one
application-level repair attempt targeting the unresolved criteria, with the
original startup data and validation diagnostics. Already valid scores remain
unchanged, even if the repair tries to replace them. The repaired values are
validated before they are used; no values are clamped or guessed.

If criteria remain unresolved, the result has `verdict: "NEEDS_REVIEW"`, a
`review_reason`, the usable scores and analysis, and `total_score: null`. The
pipeline continues. The dashboard shows **Needs review** with a **Pending** total
and a separate count; Google Sheets retains valid criterion values and a blank
total. These results do not count as rejected startups.

An initial provider failure still produces `ERROR`, with no total. A failure
during repair preserves the partial scorecard as `NEEDS_REVIEW`. SDK automatic
retries are disabled so an invalid response causes at most two requests, including
a failed repair. The trade-off is losing automatic retries for transient provider
errors in exchange for a clear request budget. A repair adds latency and cost.

Only known criterion scores and supported narrative fields are returned. This is
not a guarantee that the model's qualitative judgments are factually correct.
Existing weights, rounding, and verdict thresholds are preserved.

## Tests

After installing `requirements.txt`, run from the repository root:

```bash
python -m unittest discover -s tests -v
node --test tests/test_dashboard.cjs
```

The Python suite includes boundary and recovery cases, a pipeline test through
Sheets row conversion, `/status`, and `/stream`, and real SDK request-count tests
against a local HTTP server. No API keys, Google credentials, or external service
access are required. The JavaScript tests require Node.js 18+ and execute the
actual dashboard script with a minimal DOM harness to check rendering, counts,
and safe text display. They are not full browser layout tests.

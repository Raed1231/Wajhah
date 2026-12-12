# Wajhah (وجهة) — Smart Complaint Routing Platform

Wajhah helps people in Saudi Arabia find the right government body for a complaint and then guides them through that body's own complaint form. The user describes the problem in Arabic or English and can attach evidence. Wajhah finds the documented service that handles it, explains what the service needs, drafts the complaint, and then a browser extension guides the user field by field on the official portal.

Wajhah gives guidance only. It never submits a complaint, never signs in for the user, and does not track a complaint's status on a government portal.

**Live site:** [wajhah-app.vercel.app](https://wajhah-app.vercel.app/)

SWE-444, King Saud University. Team: Rayan Aloraydi (Scrum Master), Mohammed Alarifi (Product Owner), Khaled Alrumayzan, Raed Alaqeeli.

## Status: Sprint 4 complete

| Sprint | Dates | User stories | What was delivered |
| --- | --- | --- | --- |
| 1 | 6 – 24 Oct 2026 | US-10 – US-14, US-16, US-17, US-19, US-21 | Complaint flow: Arabic/English interface, complaint text and attachments with checks, AI analysis of text and evidence, follow-up questions, matching against the knowledge base, official channels. |
| 2 | 25 Oct – 7 Nov 2026 | US-08, US-15, US-20, US-22 – US-24 | Guest use, stored service information, unclear and unsupported cases, submission steps, required information and documents, editable complaint draft. Deployed on Vercel. |
| 3 | 8 – 21 Nov 2026 | US-01 – US-07 | User accounts: registration and validation, no duplicate accounts, email verification code, sign-in and sign-out, profile, account deletion. |
| 4 | 22 Nov – 5 Dec 2026 | US-09, US-25 – US-35 | Browser extension that guides the user on the official portal, and account-only features. |

### Sprint 4 user stories

| ID | Story | What is implemented |
| --- | --- | --- |
| US-09 | Protect account features | Sending a complaint to the extension and keeping a complaint history need a signed-in account. |
| US-25 | Transfer the complaint to the extension | «افتح مع مساعد الإضافة» (Open with the extension assistant) sends the complaint and the matched service to the extension and opens the official page. |
| US-26 | Restrict page reading | The extension reads only covered portals, only after the user's consent, and never sign-in pages (Nafath, IAM, login, OTP). |
| US-27 | Classify page types | Each page is classified: the target complaint form, another form, a navigation page, or a sign-in step. |
| US-28 | Guide service navigation | The side panel names the next element to press and outlines it on the page. |
| US-29 | Form field guidance | For each field: suggested text, choose an option, attach, enter it yourself, or leave empty. |
| US-30 | Control field filling | Nothing is written until the user presses fill; undo removes only what Wajhah wrote; the user's own text is never overwritten. |
| US-31 | Prevent request submission | No pointer to the submit button while required fields are empty; the user always submits. |
| US-32 | Check complaint and form match | A warning when the open form does not belong to the routed service. |
| US-33 | Follow navigation across pages and tabs | Auto-follow analyses a new page or tab without another press, and ignores small page changes. |
| US-34 | Answer questions about the page | The «اسأل» (Ask) tab answers from the open page. |
| US-35 | Protect sensitive page data | E-mails, IBANs and numbers of 8 or more digits are masked before anything leaves the browser. |

### Added after Sprint 4 (6–12 Dec 2026)

- FR-39, FR-40: reset a forgotten password with a 6-digit e-mail code; change the password while signed in.
- FR-41 – FR-45: save a matched complaint to the account, list and open saved complaints, record the submission date, reference and status by hand, show a verified tracking link where one exists, and delete a record. Saved text is encrypted at rest (AES-256-GCM).

### Also in the repository

- Authority form maps (`backend/authority_maps/`) for the five covered bodies, including every HRSD sector, service and complaint type, used to tell the user which complaint type to pick on the official form.
- Referrals for complaints outside coverage, naming the body that handles them (`backend/referrals.json`).
- Per-client rate limits, a production settings check that refuses unsafe start-up, and a second AI provider (any OpenAI-compatible API) beside Gemini.
- A knowledge base of form structures that extension users chose to share («ساعد غيرك»), shown as "observed form" on the service guidance page.

## Covered authorities

| Authority | Official portal |
| --- | --- |
| Ministry of Education | tawasul.moe.gov.sa |
| Ministry of Health | 937.moh.gov.sa |
| Ministry of Human Resources and Social Development (HRSD) | selfservice.hrsd.gov.sa |
| Ministry of Investment | misa.gov.sa, investsaudi.sa |
| General Authority for Media Regulation | e.gmedia.gov.sa |

Only the services in `backend/wajhah_routing_kb.json` are routed. `NOT_SUPPORTED` means the knowledge base does not cover the case; it does not mean the user is not eligible.

## How it works

1. **Site** (`frontend/`, React 19 + Vite): the user writes the complaint and may attach one image or PDF.
2. **Backend** (`backend/`, FastAPI): the AI (Gemini by default) reads the complaint and evidence and returns `MATCHED`, `NEEDS_CLARIFICATION` or `NOT_SUPPORTED`. Service IDs, names and official links always come from the local knowledge base, never from the model's text; a route the knowledge base cannot support is rejected.
3. **Result:** service guidance (steps, required documents, channels, with sources), a follow-up chat, and an editable complaint draft.
4. **Extension** (`extension/`, Chrome/Edge, Manifest V3): with the user's consent, it reads the structure of the official page (never typed values), sends it with masked text to `/page-guide`, and shows in a side panel where to go and what to write. The user signs in and submits by themselves.

## Project structure

```text
Wajhah/
├── README.md, START_HERE.md          # This file; macOS quick start
├── vercel.json, api/index.py         # Vercel deployment: built site + backend under /api
├── docs/                             # HANDOFF.md (project state), PRIVACY_POLICY.md
├── backend/
│   ├── main.py                       # FastAPI app: /health, /route, /route-with-attachment
│   ├── ai_gateway.py                 # Gemini / OpenAI-compatible calls, retries
│   ├── kb_routing.py, contracts.py   # Knowledge-base guard and response contracts
│   ├── conversation.py               # Follow-up chat and reassessment
│   ├── attachments.py, attachment_analysis.py
│   ├── service_guidance.py, complaint_drafts.py, referrals.py, type_picker.py
│   ├── page_guide.py                 # Extension guidance endpoint and its safety checks
│   ├── observations.py               # Shared form-structure knowledge base (SQLite)
│   ├── accounts.py, password_management.py, saved_complaints.py
│   ├── rate_limit.py, production.py, observability.py, request_deadline.py
│   ├── wajhah_routing_kb.json, service_information.json, authority_maps/
│   ├── requirements.txt, requirements.lock, requirements-dev.txt, .env.example
│   └── tests/
├── frontend/
│   ├── src/                          # App, accounts, draft, guidance, saved complaints, i18n
│   └── tests/
└── extension/
    ├── manifest.json, background.js, content.js, sidepanel.*
    ├── redact.js                     # Masking before anything is sent
    ├── wajhah-bridge.js              # Hand-off from the Wajhah site
    └── dev/                          # Stub AI server, mock portal pages, end-to-end tests
```

## Run locally

Requirements: Python 3.12, Node.js 24 with npm, and MongoDB (local or Atlas) for accounts and saved complaints. Complaint routing works without MongoDB. A Gemini API key is needed for live AI answers.

### Backend

macOS / Linux:

```sh
cd backend
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.lock
cp .env.example .env        # then put your key after GEMINI_API_KEY=
.venv/bin/python -m uvicorn main:app --host 127.0.0.1 --port 8000
```

Windows (PowerShell):

```powershell
cd backend
py -3.12 -m venv .venv
.venv\Scripts\python.exe -m pip install -r requirements.lock
Copy-Item .env.example .env
.venv\Scripts\python.exe -m uvicorn main:app --host 127.0.0.1 --port 8000
```

`backend/.env.example` lists every setting: the AI key and model, MongoDB, SMTP for verification e-mails (without SMTP the code is written to the backend log), the saved-complaints encryption key, rate limits and production settings. Keep keys in `backend/.env` only, never in the frontend or Git.

### Frontend

```sh
cd frontend
npm ci --include=dev --include=optional
npm run dev
```

Open <http://127.0.0.1:5173/>. Vite forwards `/api/*` to the backend on port 8000. API documentation is at <http://127.0.0.1:8000/docs>.

### Extension

1. In Chrome, open `chrome://extensions`, turn on **Developer mode**, press **Load unpacked** and choose the `extension/` folder.
2. In the side panel's settings, set the server address to `http://localhost:8000` for local use (the default is the live site's API).
3. Without a Gemini key, `python extension/dev/stub_server.py` serves the same API with a scripted AI and mock portal pages.

More detail: [extension/README.md](extension/README.md) (Arabic).

## API

| Endpoint | Purpose |
| --- | --- |
| `GET /health` | Liveness, without an AI call. |
| `POST /route` | Route a complaint (text, with history for clarification). |
| `POST /route-with-attachment` | Route a complaint with one attachment. |
| `POST /attachments`, `POST /analyze-attachment` | Check an attachment; analyse it. |
| `POST /follow-up` | Follow-up chat, fact updates and reassessment. |
| `GET /services/{service_id}/guidance` | Steps, documents, eligibility and channels for a service. |
| `POST /complaint-draft` | Editable complaint draft. |
| `POST /page-guide` | Extension: guidance for the open portal page. |
| `POST /auth/register`, `/auth/verify`, `/auth/resend-code`, `/auth/login`, `/auth/logout` | Accounts. |
| `POST /auth/password-reset/request`, `/auth/password-reset/confirm`, `/auth/change-password` | Passwords. |
| `GET`, `PATCH`, `DELETE /profile` | Profile (signed in). |
| `POST`, `GET /complaints`; `GET`, `PATCH`, `DELETE /complaints/{id}` | Saved complaints (signed in). |

On Vercel the same routes are served under `/api`.

## Tests

Backend, from `backend/` (no API key or server needed; the AI is mocked):

```sh
.venv/bin/python -m unittest discover -s tests -v
```

Set `WAJHAH_RUN_SLOW_BUDGET_TESTS=1` to include the slow 25- and 60-second deadline tests.

Frontend, from `frontend/`:

```sh
npm test
npm run lint
npm run build
```

Extension:

```sh
node --test extension/dev/redact.test.js
python extension/dev/e2e_test.py
```

The routing benchmarks (`backend/tests/routing_benchmark.py`, `page_guide_benchmark.py`, `live_benchmark.py`) call a live AI provider and use quota; they are not part of the normal test run.

## Privacy and limitations

- Live use sends the complaint, attachments and masked page structure to the AI provider. Use fictional data in demonstrations. See [docs/PRIVACY_POLICY.md](docs/PRIVACY_POLICY.md).
- The extension never reads typed values, sign-in pages or sites it does not cover, and asks for consent first. Names shown on a page cannot be masked; the consent screen says so.
- Passwords are hashed with scrypt; saved complaints are encrypted (AES-256-GCM) with `WAJHAH_RECORDS_KEY`; attachments are never saved. A lost key makes saved complaints unreadable.
- AI answers can be slow, unavailable or wrong. The knowledge base covers a limited set of services, and official portals change; the official service is the reference for current requirements.
- The extension is tested on desktop Chrome; it is not yet published in the Chrome Web Store.

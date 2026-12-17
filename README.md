# AI Placement Readiness Assistant

Prepare for a placement or internship interview from a company name, a target role and your résumé. Add a job description if you have one.

- Research the company and open the sources behind its claims.
- Get résumé edits based on the experience and skills already in your document.
- Practise role-specific topics and ask follow-up questions.
- Download the report as Markdown.

## Setup

1. Install Python 3.10+, Node.js 20.19+ or 22.12+, and Ollama.
2. Clone the project and install the dependencies. These commands use Windows PowerShell.

   ```powershell
   git clone https://github.com/AmanGupta321/AI-Placement-Readiness-Assistant.git
   Set-Location AI-Placement-Readiness-Assistant
   python -m pip install -r requirements.txt
   npm.cmd ci
   Copy-Item .env.example .env
   ```

3. Start Ollama and run `ollama list`. Download any models you are missing.

   ```powershell
   ollama pull qwen3:8b
   ollama pull embeddinggemma
   ```

4. Open `.env` next to `app.py`. Add any optional settings and keep this file private.

   | Setting | What it does |
   | --- | --- |
   | `TAVILY_API_KEY` | Enables public company search and page extraction. You can enter the official website manually when search is unavailable. |
   | `NVIDIA_API_KEY` | Enables summaries of public company sources and general role-only practice topics. |
   | `NVIDIA_MODEL` | Overrides the default NVIDIA model if needed. |
   | `OLLAMA_MODEL` | Sets the exact installed tag from `ollama list`. Leave blank to auto-detect a single installed Qwen3 8B model. |

## Run and use

1. Start the backend in one terminal from the project folder.

   ```powershell
   python -m uvicorn app:app --host 127.0.0.1 --port 8000 --no-access-log
   ```

2. Start the frontend in a second terminal from the same folder.

   ```powershell
   npm.cmd run dev
   ```

3. Open [the local app](http://127.0.0.1:5173), enter the company and role, and confirm the company's official website.
4. Paste your résumé or upload a text-based PDF, DOCX or UTF-8 TXT. Provide the job description or select role-only mode.
5. Generate the report, ask a follow-up such as “What should I practise first?” and download the report if you want to keep it.

## How it works

1. React sends the form and files to the local FastAPI backend.
2. The backend extracts document text and uses Tavily to research public company pages when configured.
3. The app breaks documents into passages. Ollama runs EmbeddingGemma to turn those passages into vectors. Cosine similarity ranks them for each section and for open-ended follow-ups.
4. Local Qwen analyses the résumé and job description. NVIDIA can summarise public evidence and suggest general practice topics from the public role and task types. The app checks citations and shows the report in React.

| File | Purpose |
| --- | --- |
| `app.py` | API routes, input validation and sessions |
| `placement.py`, `mentor.py` | Research, skill matching, résumé edits and practice topics |
| `providers.py`, `rag.py` | Model and search calls, chunking and retrieval |
| `main.jsx`, `report.js`, `style.css` | Interface and Markdown export |

Private documents and follow-up text stay local. Tavily and NVIDIA use public information. Role-only reports label inferred requirements. Scanned PDFs need OCR before upload, and local inference can take several minutes.

## Run the tests

```powershell
python -B evaluate.py
npm.cmd test
npm.cmd run build
```

The automated tests use fixtures for search and model responses. They check both input modes, invalid files, source validation, retrieval, session isolation and Markdown export.

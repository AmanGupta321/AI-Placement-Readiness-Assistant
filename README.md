# AI Placement Readiness Assistant

An AI web app that helps students compare their resume with a job and prepare for placements.

## Features

- Reviews resume skills against a job description or role.
- Highlights strengths, skill gaps, and preparation priorities.
- Creates an interview preparation report with follow-up questions.

## Setup

- Install Python 3.10+, Node.js, and [Ollama](https://ollama.com/).
- Install dependencies:

  ```powershell
  python -m pip install -r requirements.txt
  npm install
  ```

- Download the local models:

  ```powershell
  ollama pull qwen3:8b
  ollama pull embeddinggemma
  ```

- Create your local configuration and add optional Tavily or NVIDIA API keys:

  ```powershell
  Copy-Item .env.example .env
  ```

  Keep `.env` private and never commit it.

## Run

- Start Ollama.
- In one terminal, run the backend:

  ```powershell
  python -m uvicorn app:app --host 127.0.0.1 --port 8000
  ```

- In another terminal, run the web app:

  ```powershell
  npm run dev
  ```

- Open `http://127.0.0.1:5173`.

## Use

- Enter a company and role, then confirm the company website.
- Paste or upload your resume.
- Add a job description or choose role-only preparation.
- Review and download your personalized preparation report.

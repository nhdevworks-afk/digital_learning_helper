# Digital Learning Helper

An AI study assistant for one PDF at a time, built with Flask and the Gemini API.

- **Upload and Summary:** get a short summary and five key points.
- **Ask the Helper:** ask questions about the document, including follow-ups.
- **Quiz Me:** take a five-question multiple-choice quiz and reveal each answer.

Gemini is told to use only your PDF, and to say so when the answer isn't in it.

## Setup (Windows)

You need Python 3.10 or newer and a free [Gemini API key](https://aistudio.google.com/apikey).

Open PowerShell in the project folder and run:

```powershell
python -m venv venv
venv\Scripts\python -m pip install -r requirements.txt
copy .env.example .env
notepad .env
```

In Notepad, replace `paste-your-key-here` with your key and save.

On Mac or Linux, use `python3 -m venv venv`, then `venv/bin/python` in place of `venv\Scripts\python`, and `cp` in place of `copy`. Edit `.env` in any text editor.

## Run

```powershell
venv\Scripts\python app.py
```

Open http://localhost:5000. Press Ctrl+C in PowerShell to stop the app.

## Files

| File | What it does |
|---|---|
| `app.py` | Runs the app and talks to Gemini |
| `prompts.py` | Instructions for the summary, Helper, and quiz |
| `templates/`, `static/` | The web page, its styling, and its JavaScript |
| `uploads/` | PDFs you upload (kept off GitHub) |

## Status codes

| Status | Meaning |
|---|---|
| 200, 201 | It worked (201 for a new document) |
| 400 | Bad input, such as a file that isn't a PDF or an empty question |
| 404, 405 | Unknown address or wrong method |
| 409 | No PDF has been uploaded yet |
| 413 | The file is too large |
| 429, 503 | Gemini's limit was reached, or it is busy |
| 500, 502 | Something failed in the app or at Gemini |

## Good to know

- Use PDFs of about 20 pages or fewer to stay within Gemini's free limits. The maximum file size is 20 MB.
- It handles one user and one document at a time. Restarting the app clears the summary, chat, and quiz.
- AI can make mistakes, so check the cited page for anything important.
- Never upload `.env` to GitHub. It holds your API key, and `.gitignore` already excludes it.

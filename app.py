"""
Digital Learning Helper: an AI study assistant for one PDF at a time.

A small JSON API that the web page calls with fetch:
    GET  /api/study          current document, summary, chat, and quiz
    POST /api/study/upload   upload a PDF and get its summary
    POST /api/study/ask      ask the Helper a question
    POST /api/study/quiz     get a new quiz
"""

import os
import random
import time
import traceback
from datetime import datetime
from typing import Literal

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request
from google import genai
from google.genai import errors, types
from markdown_it import MarkdownIt
from pydantic import BaseModel, Field, model_validator
from werkzeug.exceptions import HTTPException
from werkzeug.utils import secure_filename

from prompts import HELPER_PROMPT, QUIZ_PROMPT, SUMMARY_PROMPT

load_dotenv()
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
if not GOOGLE_API_KEY:
    raise SystemExit("GOOGLE_API_KEY is missing. Copy .env.example to .env and add your key.")

MODEL = "gemini-3.5-flash-lite"
THINKING = {"thinking_level": "medium"}
MAX_MB = 20
UPLOAD_FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "uploads")
os.makedirs(UPLOAD_FOLDER, exist_ok=True)

client = genai.Client(api_key=GOOGLE_API_KEY, http_options=types.HttpOptions(timeout=120_000))

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = MAX_MB * 1024 * 1024

# One user and one document at a time, so everything lives in this global,
# like game_state in the Rock-Paper-Scissors app.
# It resets when the app restarts.
study_state = {
    "filename": None,
    "pdf_part": None,   # the PDF in the form Gemini accepts
    "summary": None,
    "chat": None,       # Gemini chat object, which remembers earlier turns
    "messages": [],     # what the page shows: {"role": ..., "text": ...}
    "quiz": None,
}

class StudyError(Exception):
    """A problem whose message is written for the student, with its HTTP status."""

    def __init__(self, message, status=502):
        super().__init__(message)
        self.status = status

# Helper Functions

def call_with_retry(fn, *args, max_retries=2, **kwargs):
    """Call fn, waiting and retrying when Gemini is rate limited or busy."""
    for attempt in range(max_retries + 1):
        try:
            return fn(*args, **kwargs)
        except errors.APIError as e:
            if e.code in (429, 503) and attempt < max_retries:
                wait = 20 * (attempt + 1)
                print(f"Waiting {wait}s (HTTP {e.code}), then retrying...")
                time.sleep(wait)
            else:
                raise

def generate(contents, **config_kwargs):
    """Send a list of parts and return the full response."""
    config = types.GenerateContentConfig(**config_kwargs) if config_kwargs else None
    return call_with_retry(client.models.generate_content, model=MODEL, contents=contents, config=config)


def ask(*parts, **config_kwargs):
    """Shortcut that returns only the answer text."""
    return text_of(generate(list(parts), **config_kwargs))


def text_of(response):
    if not response.text:
        raise StudyError("Gemini returned an empty answer. Please try again.")
    return response.text

# Upload and Summary

def summarize(pdf_part):
    summary = ask(
        pdf_part,
        "Summarize the attached PDF and give its five key points, following your instructions.",
        system_instruction=SUMMARY_PROMPT,
        thinking_config=THINKING,
    ).strip()
    if summary.startswith("ERROR:"):
        raise StudyError(summary.removeprefix("ERROR:").strip(), 400)
    return summary

# Ask The Helper

def new_chat():
    return client.chats.create(
        model=MODEL,
        config=types.GenerateContentConfig(system_instruction=HELPER_PROMPT, thinking_config=THINKING),
    )

def ask_helper(question):
    if study_state["messages"]:
        message = question
    else:
        # The first question carries the PDF and summary, chat remembers them.
        message = [
            study_state["pdf_part"],
            f"<summary>\n{study_state['summary']}\n</summary>\n\n<question>\n{question}\n</question>",
        ]
    return text_of(call_with_retry(study_state["chat"].send_message, message))

# Quiz Me

class QuizQuestion(BaseModel):
    supporting_text: str = Field(description="Short exact quote from the PDF, 25 words or fewer, that proves the correct answer.")
    page: int = Field(ge=1, description="PDF page position of the supporting text. The first page is 1.")
    question: str = Field(description="One clear question that makes sense without seeing the options.")
    correct_answer: str = Field(description="The only correct answer.")
    wrong_answers: list[str] = Field(min_length=3, max_length=3, description="Three plausible but clearly wrong answers.")
    explanation: str = Field(description="One or two sentences, based on the PDF, on why the correct answer is right.")

    @model_validator(mode="after")
    def options_are_distinct(self):
        options = [self.correct_answer, *self.wrong_answers]
        if len({o.strip().lower() for o in options}) != 4:
            raise ValueError("Answer options must all be different.")
        return self

class Quiz(BaseModel):
    status: Literal["ok", "limited_content", "unreadable"]
    questions: list[QuizQuestion] = Field(max_length=5)

    @model_validator(mode="after")
    def count_matches_status(self):
        n = len(self.questions)
        valid = {"ok": n == 5, "limited_content": n < 5, "unreadable": n == 0}
        if not valid[self.status]:
            raise ValueError(f"Status '{self.status}' does not fit {n} questions.")
        return self

def make_quiz(pdf_part, previous_questions=(), attempts=2):
    """Return a list of questions with shuffled options, ready for the page."""
    task = "Create the quiz from the attached PDF, following your instructions."
    if previous_questions:
        task += " Where the PDF allows, do not repeat these earlier questions:\n- " + "\n- ".join(previous_questions)

    for _ in range(attempts):
        response = generate(
            [pdf_part, task],
            system_instruction=QUIZ_PROMPT,
            thinking_config=THINKING,
            response_mime_type="application/json",
            response_schema=Quiz,
        )
        try:
            quiz = Quiz.model_validate_json(response.text or "")
            break
        except ValueError as e:  # includes Pydantic's ValidationError
            print(f"Quiz did not match the schema: {e}")
    else:
        raise StudyError("Gemini returned a quiz that could not be used. Please try again.")

    if not quiz.questions:
        raise StudyError("This document does not have enough content for a quiz.", 400)

    questions = []
    for q in quiz.questions:
        options = [q.correct_answer, *q.wrong_answers]
        random.shuffle(options)
        questions.append({
            "question": q.question,
            "options": options,
            "letter": "ABCD"[options.index(q.correct_answer)],
            "answer": q.correct_answer,
            "explanation": q.explanation,
            "page": q.page,
        })
    return questions

# API Helpers

# Keep Raw HTML and images off, because this text comes from a model reading an unknown PDF.
markdown = MarkdownIt("js-default").disable("image")

def public_state():
    """The parts of study_state the page needs, in a form JSON can hold."""
    return {
        "filename": study_state["filename"],
        "summary_html": markdown.render(study_state["summary"]) if study_state["summary"] else None,
        "messages": [
            # Only the Helper's text is Markdown. The student's is shown as typed.
            {**m, "html": markdown.render(m["text"])} if m["role"] == "helper" else m
            for m in study_state["messages"]
        ],
        "quiz": study_state["quiz"],
    }

def success(status=200):
    return jsonify({
        "success": True,
        "data": public_state(),
        "timestamp": datetime.now().isoformat(),
    }), status

def failure(message, status):
    return jsonify({"success": False, "error": message, "status": status}), status

def require_document():
    if not study_state["summary"]:
        raise StudyError("Upload a PDF first.", 409)

# Routes

@app.get("/")
def index():
    return render_template("index.html", max_mb=MAX_MB)

@app.get("/api/study")
def get_study():
    return success()

@app.post("/api/study/upload")
def upload():
    file = request.files.get("pdf")
    if not file or not file.filename:
        raise StudyError("Choose a PDF first.", 400)

    pdf_bytes = file.read()
    if not file.filename.lower().endswith(".pdf") or b"%PDF-" not in pdf_bytes[:1024]:
        raise StudyError("That file is not a PDF. Please upload a PDF document.", 400)

    saved_name = secure_filename(file.filename)
    if not saved_name.lower().endswith(".pdf"):  # the name had no usable characters
        saved_name = "document.pdf"
    with open(os.path.join(UPLOAD_FOLDER, saved_name), "wb") as f:
        f.write(pdf_bytes)

    pdf_part = types.Part.from_bytes(data=pdf_bytes, mime_type="application/pdf")
    summary = summarize(pdf_part)

    # Only replace the current document once the new one has worked.
    study_state.update(
        filename=file.filename, pdf_part=pdf_part, summary=summary,
        chat=new_chat(), messages=[], quiz=None,
    )
    return success(201)

@app.post("/api/study/ask")
def ask_route():
    require_document()
    data = request.get_json(silent=True)
    question = data.get("question") if isinstance(data, dict) else None
    if not isinstance(question, str) or not question.strip():
        raise StudyError("Type a question first.", 400)
    question = question.strip()

    answer = ask_helper(question)
    study_state["messages"] += [{"role": "student", "text": question}, {"role": "helper", "text": answer}]
    return success()

@app.post("/api/study/quiz")
def quiz_route():
    require_document()
    previous = [q["question"] for q in study_state["quiz"] or []]
    study_state["quiz"] = make_quiz(study_state["pdf_part"], previous)
    return success()

# Errors

@app.errorhandler(StudyError)
def study_error(e):
    return failure(str(e), e.status)

@app.errorhandler(errors.APIError)
def gemini_error(e):
    traceback.print_exception(e)  # full details go to the terminal
    if e.code == 429:
        return failure("The free Gemini limit was reached. Wait a minute and try again. If it keeps happening, the daily limit may be used up.", 429)
    if e.code == 503:
        return failure("Gemini is busy right now. Please try again in a minute.", 503)
    return failure(f"Gemini could not complete the request (HTTP {e.code}). The terminal has the details.", 502)

@app.errorhandler(HTTPException)
def http_error(e):
    if e.code == 413:
        return failure(f"That file is too large. The limit is {MAX_MB} MB.", 413)
    return failure(e.description, e.code)

@app.errorhandler(Exception)
def unexpected_error(e):
    traceback.print_exception(e)
    return failure("Something went wrong. Check your internet connection and try again. The terminal has the details.", 500)

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=int(os.getenv("PORT", "5000")))

// Calls the Flask API and updates the page.

const $ = (selector) => document.querySelector(selector);

async function callApi(path, options) {
  let response, result;
  try {
    response = await fetch(path, options);
    result = await response.json();
  } catch {
    throw new Error("Could not reach the app. Check that app.py is still running.");
  }
  if (!result.success) throw new Error(result.error);
  return result.data;
}

// Make an element. Text is set with textContent, so it can never run as HTML.
function make(tag, text = "", className = "") {
  const element = document.createElement(tag);
  element.textContent = text;
  element.className = className;
  return element;
}

// ---------- Drawing the page ----------

function showStudy(study) {
  const ready = Boolean(study.summary_html);
  document.querySelectorAll(".needs-document").forEach((el) => (el.hidden = !ready));
  $("#intro").hidden = ready;
  if (!ready) return;

  $("#filename").textContent = study.filename;
  $("#summary").innerHTML = study.summary_html; // app.py turns off raw HTML
  $("#messages").replaceChildren(...study.messages.map(makeMessage));
  showQuiz(study.quiz);
}

function makeMessage(message) {
  const box = make("div", "", `message ${message.role}`);
  box.append(make("p", message.role === "student" ? "You" : "Helper", "who"));
  if (message.role === "student") {
    box.append(make("p", message.text));
  } else {
    const answer = make("div", "", "prose");
    answer.innerHTML = message.html; // app.py turns off raw HTML
    box.append(answer);
  }
  return box;
}

function showQuiz(quiz) {
  $("#quiz-intro").textContent = quiz
    ? "Choose your answer to each question, then reveal the correct one."
    : "Five multiple-choice questions from your document.";
  $("#quiz-form button").textContent = quiz ? "New quiz" : "Quiz me";
  $("#questions").replaceChildren(...(quiz || []).map(makeQuestion));
}

function makeQuestion(q, index) {
  const options = make("ol");
  options.type = "A";
  options.append(...q.options.map((option) => make("li", option)));

  const answer = make("p");
  answer.append(make("strong", `${q.letter}. ${q.answer}`));

  const reveal = make("details");
  reveal.append(make("summary", "Reveal answer"), answer, make("p", `${q.explanation} (p. ${q.page})`));

  const article = make("article");
  article.append(make("h3", `${index + 1}. ${q.question}`), options, reveal);
  return article;
}

// ---------- Buttons ----------

// Gemini can take a while, so show progress and block double clicks.
function onSubmit(formSelector, busyText, action) {
  const form = $(formSelector);
  const button = form.querySelector("button");
  const error = form.querySelector(".error");

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const buttons = document.querySelectorAll("button");
    const label = button.textContent;
    error.hidden = true;
    buttons.forEach((b) => (b.disabled = true));
    button.textContent = busyText;
    try {
      const study = await action(form);
      button.textContent = label;
      showStudy(study);
      form.reset();
    } catch (problem) {
      button.textContent = label;
      error.textContent = problem.message;
      error.hidden = false;
    } finally {
      buttons.forEach((b) => (b.disabled = false));
    }
  });
}

onSubmit("#upload-form", "Reading the PDF...", (form) => {
  const maxMb = Number(form.dataset.maxMb);
  if ($("#pdf").files[0].size > maxMb * 1024 * 1024) {
    throw new Error(`That file is too large. The limit is ${maxMb} MB.`);
  }
  return callApi("/api/study/upload", { method: "POST", body: new FormData(form) });
});

onSubmit("#ask-form", "Checking the document...", () =>
  callApi("/api/study/ask", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ question: $("#question").value }),
  })
);

onSubmit("#quiz-form", "Writing your quiz...", () => callApi("/api/study/quiz", { method: "POST" }));

// ---------- Start ----------

// Bring back the current document after a page refresh.
callApi("/api/study").then(showStudy).catch((problem) => {
  const error = $("#upload-form .error");
  error.textContent = problem.message;
  error.hidden = false;
});

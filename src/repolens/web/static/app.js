// RepoLens front end: plain JavaScript, no build step.
//
// Safety rule: model output is only ever inserted with textContent while streaming. The one
// exception is the `html` field of the final `done` event, which the server rendered from
// markdown with raw HTML disabled.
"use strict";

const STAGES = {
  retrieving: "Searching the code…",
  generating: "Writing the answer…",
  exploring: "Exploring the repository…",
};
const INDEX_STAGES = {
  cloning: "Cloning the repository",
  scanning: "Reading files",
  chunking: "Splitting code into functions and classes",
  embedding: "Embedding chunks",
  storing: "Saving the index",
  done: "Finishing up",
};

function $(id) {
  return document.getElementById(id);
}

function errorText(detail, fallback) {
  if (typeof detail === "string") return detail;
  if (Array.isArray(detail) && detail.length) return detail.map((d) => d.msg).join("; ");
  return fallback;
}

async function responseError(response) {
  try {
    const body = await response.json();
    return errorText(body.detail, `Request failed (${response.status})`);
  } catch {
    return `Request failed (${response.status})`;
  }
}

// Read a text/event-stream response body, calling onEvent(name, data) per message.
async function readSSE(response, onEvent) {
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const dispatch = (raw) => {
    let event = "message";
    const data = [];
    for (const line of raw.split("\n")) {
      if (line.startsWith(":")) continue; // keep-alive comment
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
    }
    if (data.length) onEvent(event, JSON.parse(data.join("\n")));
  };
  for (;;) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    let split;
    while ((split = buffer.indexOf("\n\n")) >= 0) {
      dispatch(buffer.slice(0, split));
      buffer = buffer.slice(split + 2);
    }
  }
  if (buffer.trim()) dispatch(buffer);
}

// --- Home page: submit a repository URL ---------------------------------------------------

function initRepoForm() {
  const form = $("repo-form");
  if (!form) return;
  const input = $("repo-url");
  const error = $("repo-error");
  const button = form.querySelector("button");

  async function submit(url) {
    error.hidden = true;
    button.disabled = true;
    button.textContent = "Checking…";
    try {
      const response = await fetch("/api/repos", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url }),
      });
      if (!response.ok) throw new Error(await responseError(response));
      const data = await response.json();
      window.location.href = `/repos/${data.repo_id}`;
    } catch (err) {
      error.textContent = err.message;
      error.hidden = false;
      button.disabled = false;
      button.textContent = "Open";
    }
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    submit(input.value.trim());
  });
  for (const chip of document.querySelectorAll("[data-example-url]")) {
    chip.addEventListener("click", () => {
      input.value = chip.dataset.exampleUrl;
      submit(input.value);
    });
  }
}

// --- Repository page: indexing progress -----------------------------------------------------

function initIndexing(repo) {
  const status = repo.dataset.status;
  if (status === "ready" || status === "failed") return;
  const stage = $("index-stage");
  const bar = $("index-progress");
  const error = $("index-error");
  const source = new EventSource(`/api/repos/${repo.dataset.repoId}/events`);

  source.addEventListener("progress", (e) => {
    const data = JSON.parse(e.data);
    const p = data.progress || {};
    if (data.status === "queued" && !p.stage) {
      stage.textContent = "Queued, waiting for a worker…";
    } else if (p.stage) {
      const label = INDEX_STAGES[p.stage] || p.stage;
      stage.textContent = p.total ? `${label} (${p.done} of ${p.total})` : `${label}…`;
      if (p.total) bar.value = p.done / p.total;
      else bar.removeAttribute("value");
    }
  });
  source.addEventListener("ready", () => {
    source.close();
    window.location.reload();
  });
  source.addEventListener("failed", (e) => {
    source.close();
    const data = JSON.parse(e.data);
    stage.textContent = "Indexing failed.";
    error.textContent = data.error || "Unknown error";
    error.hidden = false;
  });
  source.addEventListener("timeout", () => source.close());
}

// --- Repository page: asking questions -------------------------------------------------------

function initChat(repo) {
  const form = $("ask-form");
  if (!form) return;
  const question = $("question");
  const button = $("ask-button");
  const status = $("ask-status");
  const steps = $("steps");
  const answer = $("answer");
  const meta = $("answer-meta");
  const sources = $("sources");
  const sourcesList = $("sources-list");
  const { slug, sha } = repo.dataset;

  for (const chip of document.querySelectorAll("[data-example-question]")) {
    chip.addEventListener("click", () => {
      question.value = chip.dataset.exampleQuestion;
      question.focus();
    });
  }

  function reset() {
    steps.replaceChildren();
    steps.hidden = true;
    sourcesList.replaceChildren();
    sources.hidden = true;
    meta.hidden = true;
    const pre = document.createElement("pre");
    pre.id = "answer-stream";
    answer.replaceChildren(pre);
    answer.hidden = true;
  }

  function addSource(chunk) {
    const li = document.createElement("li");
    const link = document.createElement("a");
    link.href = `https://github.com/${slug}/blob/${sha}/${chunk.path}#L${chunk.start_line}-L${chunk.end_line}`;
    link.target = "_blank";
    link.rel = "noopener";
    link.textContent = `${chunk.path}:${chunk.start_line}-${chunk.end_line}`;
    li.append(link);
    const info = document.createElement("span");
    info.className = "muted small";
    info.textContent = ` ${chunk.symbol || ""} · score ${chunk.score}`;
    li.append(info);
    sourcesList.append(li);
  }

  function addStep(call) {
    const li = document.createElement("li");
    li.textContent = `${call.summary}  (${call.ms} ms)`;
    if (call.is_error) li.classList.add("step-error");
    steps.append(li);
    steps.hidden = false;
  }

  function finish(data) {
    // Server-rendered, sanitised HTML (markdown with raw HTML disabled).
    answer.innerHTML = data.html;
    answer.hidden = false;
    const cites = data.citations.length;
    const parts = [
      `${data.valid_citations}/${cites} citations verified`,
      `$${data.cost_usd.toFixed(4)}`,
      `${(data.total_ms / 1000).toFixed(1)}s`,
    ];
    if (data.status === "budget_reached") parts.push("stopped at the step limit");
    meta.textContent = parts.join(" · ");
    meta.hidden = false;
  }

  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const text = question.value.trim();
    if (!text) return;
    const mode = form.querySelector("input[name=mode]:checked").value;
    const body = { question: text, mode };
    if (mode === "rag") body.strategy = $("strategy").value;

    reset();
    button.disabled = true;
    status.textContent = "Sending…";
    try {
      const response = await fetch(`/api/repos/${repo.dataset.repoId}/ask`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) throw new Error(await responseError(response));
      let streamed = false;
      await readSSE(response, (event, data) => {
        if (event === "stage") {
          status.textContent = STAGES[data.stage] || data.stage;
        } else if (event === "sources") {
          data.chunks.forEach(addSource);
          sources.hidden = data.chunks.length === 0;
        } else if (event === "tool") {
          addStep(data);
        } else if (event === "token") {
          if (!streamed) {
            answer.hidden = false;
            streamed = true;
          }
          $("answer-stream").textContent += data.text;
        } else if (event === "done") {
          status.textContent = "";
          finish(data);
        } else if (event === "error") {
          throw new Error(data.message);
        }
      });
    } catch (err) {
      status.textContent = "";
      const p = document.createElement("p");
      p.className = "error";
      p.textContent = err.message;
      answer.replaceChildren(p);
      answer.hidden = false;
    } finally {
      button.disabled = false;
    }
  });
}

document.addEventListener("DOMContentLoaded", () => {
  initRepoForm();
  const repo = $("repo");
  if (repo) {
    initIndexing(repo);
    initChat(repo);
  }
});

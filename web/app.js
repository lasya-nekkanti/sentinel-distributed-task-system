const $ = (id) => document.getElementById(id);

const examples = {
  text_analysis: { type: "text_analysis", payload: { text: "Sentinel makes background work understandable." }, priority: 5 },
  prime_numbers: { type: "prime_numbers", payload: { start: 2, end: 50 }, priority: 5 },
  sha256: { type: "sha256", payload: { text: "hello sentinel" }, priority: 5 },
  simulate: { type: "simulate", payload: { duration_seconds: 1, message: "Demo workload", failures_before_success: 0 }, priority: 5 },
  success: { type: "simulate", payload: { duration_seconds: 1, message: "Successful demo", failures_before_success: 0 }, priority: 5 },
  retry: { type: "simulate", payload: { duration_seconds: 1, message: "Succeeded after one retry", failures_before_success: 1 }, priority: 5 },
  failure: { type: "simulate", payload: { duration_seconds: 0, message: "This will not be reached", failures_before_success: 4 }, priority: 5 },
  priority: { type: "sha256", payload: { text: "High priority task" }, priority: 10 },
};

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[character]));
}

function loadExample(example) {
  $("task-type").value = example.type;
  $("payload").value = JSON.stringify(example.payload, null, 2);
  $("priority").value = example.priority;
}

async function requestJson(url, options) {
  const response = await fetch(url, options);
  const body = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(body.detail || "Request failed");
  return body;
}

function taskSummary(task) {
  if (task.error) return task.error;
  if (task.result) return JSON.stringify(task.result);
  return task.status === "RETRYING" ? "Waiting for retry delay" : "Waiting for a worker";
}

function formatTime(timestamp) {
  return timestamp ? new Date(timestamp * 1000).toLocaleTimeString() : "—";
}

function renderTasks(tasks) {
  if (!tasks.length) {
    $("tasks").innerHTML = '<tr><td colspan="7" class="empty">No tasks submitted yet.</td></tr>';
    return;
  }
  $("tasks").innerHTML = tasks.map((task) => `
    <tr>
      <td>${escapeHtml(task.task_type)}</td>
      <td class="status ${task.status}">${task.status}</td>
      <td>${task.priority}</td>
      <td>${task.retries} / ${task.attempts}</td>
      <td>${formatTime(task.created_at)}</td>
      <td title="${escapeHtml(taskSummary(task))}">${escapeHtml(taskSummary(task)).slice(0, 70)}</td>
      <td><button class="small" data-id="${task.id}">View</button></td>
    </tr>`).join("");
}

async function refresh() {
  try {
    const [stats, tasks] = await Promise.all([requestJson("/stats"), requestJson("/tasks/recent?limit=20")]);
    ["queued", "running", "retrying", "completed", "failed"].forEach((key) => $(key).textContent = stats[key]);
    $("total").textContent = stats.total_submitted;
    $("connection").textContent = "Live";
    $("connection").className = "pill ok";
    renderTasks(tasks);
  } catch (error) {
    $("connection").textContent = "API unavailable";
    $("connection").className = "pill";
  }
}

$("task-type").addEventListener("change", (event) => loadExample(examples[event.target.value]));
document.querySelectorAll("[data-preset]").forEach((button) => button.addEventListener("click", () => loadExample(examples[button.dataset.preset])));

$("task-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const message = $("form-message");
  try {
    const task = await requestJson("/submit-task", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ task_type: $("task-type").value, payload: JSON.parse($("payload").value), priority: Number($("priority").value) }),
    });
    message.className = "message";
    message.textContent = `Queued ${task.task_id.slice(0, 8)}…`;
    refresh();
  } catch (error) {
    message.className = "message error";
    message.textContent = error.message;
  }
});

$("tasks").addEventListener("click", async (event) => {
  if (!event.target.dataset.id) return;
  try {
    const task = await requestJson(`/tasks/${event.target.dataset.id}`);
    $("selected-hint").textContent = `${task.id} · ${task.status} · submitted ${formatTime(task.created_at)}`;
    $("task-detail").textContent = JSON.stringify(task, null, 2);
  } catch (error) {
    $("task-detail").textContent = error.message;
  }
});

loadExample(examples.text_analysis);
refresh();
setInterval(refresh, 3000);

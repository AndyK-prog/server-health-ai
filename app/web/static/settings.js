const $ = (id) => document.getElementById(id);
let loadedSettings = null;

async function fetchJson(url, options = {}) {
  const response = await fetch(url, options);
  let data = null;
  try { data = await response.json(); } catch { data = null; }
  if (!response.ok) {
    const detail = data?.detail;
    if (Array.isArray(detail)) throw new Error(detail.map((item) => item.msg).join("; "));
    throw new Error(typeof detail === "string" ? detail : `Ошибка HTTP ${response.status}`);
  }
  return data;
}

function jsonOptions(method, body) {
  return { method, headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
}

function showMessage(text, isError = false) {
  const box = $("settings-message");
  box.className = isError ? "alert alert--error" : "alert";
  box.textContent = text;
  box.hidden = false;
}

function toLocalInput(value) {
  if (!value) return "";
  const date = new Date(value);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}

function fillSettings(settings) {
  const form = $("settings-form");
  Object.entries(settings).forEach(([name, value]) => {
    if (name === "levels") return;
    const field = form.elements.namedItem(name);
    if (!field) return;
    if (name === "custom_start" || name === "custom_end") field.value = toLocalInput(value);
    else field.value = value ?? "";
  });
  form.querySelectorAll('input[name="levels"]').forEach((box) => {
    box.checked = settings.levels.includes(Number(box.value));
  });
}

function updateKeyState(configured) {
  $("api-key-state").textContent = configured ? "Ключ сохранён в Windows Credential Manager. Его значение не отображается." : "Ключ не сохранён. Для локальной Ollama это нормально.";
}

async function loadSettings() {
  try {
    const data = await fetchJson("/api/settings");
    loadedSettings = data.settings;
    fillSettings(loadedSettings);
    updateKeyState(data.api_key_configured);
  } catch (error) { showMessage(error.message, true); }
}

$("settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const form = event.currentTarget;
  const payload = { ...loadedSettings };
  ["ollama_host", "ollama_model", "period_preset", "log_level"].forEach((name) => {
    payload[name] = form.elements.namedItem(name).value;
  });
  ["max_events", "max_groups", "max_message_chars", "max_analysis_chars", "report_retention_days"].forEach((name) => {
    payload[name] = Number(form.elements.namedItem(name).value);
  });
  payload.ollama_timeout = Number(form.elements.namedItem("ollama_timeout").value);
  payload.levels = Array.from(form.querySelectorAll('input[name="levels"]:checked')).map((box) => Number(box.value));
  ["custom_start", "custom_end"].forEach((name) => {
    const value = form.elements.namedItem(name).value;
    payload[name] = value ? new Date(value).toISOString() : null;
  });
  try {
    await fetchJson("/api/settings", jsonOptions("PUT", payload));
    loadedSettings = payload;
    showMessage("Настройки сохранены.");
  } catch (error) { showMessage(error.message, true); }
});

$("test-ollama").addEventListener("click", async () => {
  const button = $("test-ollama");
  button.disabled = true;
  showMessage("Проверяем сохранённое подключение…");
  try {
    const result = await fetchJson("/api/ollama/test", { method: "POST" });
    showMessage(result.message);
  } catch (error) { showMessage(error.message, true); }
  finally { button.disabled = false; }
});

$("api-key-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const input = $("api-key");
  try {
    await fetchJson("/api/settings/api-key", jsonOptions("PUT", { api_key: input.value }));
    input.value = "";
    updateKeyState(true);
    showMessage("API-ключ сохранён в Windows Credential Manager.");
  } catch (error) { showMessage(error.message, true); }
});

$("delete-api-key").addEventListener("click", async () => {
  if (!window.confirm("Удалить API-ключ Ollama из Windows Credential Manager?")) return;
  try {
    await fetchJson("/api/settings/api-key", { method: "DELETE" });
    updateKeyState(false);
    showMessage("API-ключ удалён.");
  } catch (error) { showMessage(error.message, true); }
});

loadSettings();

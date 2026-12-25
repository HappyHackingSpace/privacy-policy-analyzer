import { DEFAULT_API, normalizeApiBase, resultStore } from "./lib.js";
import { DEFAULT_DIRECT, normalizeLlmBase } from "./direct.js";

const ext = globalThis.browser ?? globalThis.chrome;
const $ = (id) => document.getElementById(id);
const status = $("status");
const mode = () => document.querySelector("input[name=mode]:checked")?.value || "server";

function showFields() {
  $("server-fields").hidden = mode() !== "server";
  $("direct-fields").hidden = mode() !== "direct";
}

async function load() {
  const { apiBase } = await ext.storage.sync.get({ apiBase: DEFAULT_API });
  // The API key is kept in local storage only: sync storage would copy it to every signed-in browser.
  const { direct } = await ext.storage.local.get({ direct: DEFAULT_DIRECT });
  const settings = { ...DEFAULT_DIRECT, ...direct };
  $("api").value = apiBase;
  $("llm-base").value = settings.llmBase;
  $("model").value = settings.model;
  $("api-key").value = settings.apiKey;
  $("flows").checked = Boolean(settings.flows);
  document.querySelector(`input[name=mode][value=${settings.mode}]`).checked = true;
  showFields();
}

function save() {
  let base;
  let llmBase;
  try {
    base = normalizeApiBase($("api").value);
    llmBase = normalizeLlmBase($("llm-base").value || DEFAULT_DIRECT.llmBase);
  } catch (err) {
    status.textContent = err.message;
    return;
  }
  const settings = {
    mode: mode(),
    llmBase,
    model: $("model").value.trim() || DEFAULT_DIRECT.model,
    apiKey: $("api-key").value.trim(),
    flows: $("flows").checked,
  };
  const origin = settings.mode === "direct" ? new URL(llmBase).origin : base;
  // Called straight from the click: browsers only show permission prompts for user gestures.
  ext.permissions.request({ origins: [`${origin}/*`] }).then(async (granted) => {
    if (!granted) {
      status.textContent = "Permission to contact that URL was not granted.";
      return;
    }
    await ext.storage.sync.set({ apiBase: base });
    await ext.storage.local.set({ direct: settings });
    $("api").value = base;
    $("llm-base").value = llmBase;
    status.textContent = "Saved.";
  });
}

for (const radio of document.querySelectorAll("input[name=mode]")) radio.addEventListener("change", showFields);
$("save").addEventListener("click", save);
$("forget").addEventListener("click", async () => {
  await resultStore(ext.storage.local).clear();
  status.textContent = "Stored results forgotten.";
});
load();

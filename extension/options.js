import { DEFAULT_API, normalizeApiBase } from "./lib.js";

const ext = globalThis.browser ?? globalThis.chrome;
const input = document.getElementById("api");
const status = document.getElementById("status");

async function load() {
  const { apiBase } = await ext.storage.sync.get({ apiBase: DEFAULT_API });
  input.value = apiBase;
}

async function save() {
  let base;
  try {
    base = normalizeApiBase(input.value);
  } catch (err) {
    status.textContent = err.message;
    return;
  }
  // Only the default local API is granted at install; ask for any other origin.
  const granted = await ext.permissions.request({ origins: [`${base}/*`] });
  if (!granted) {
    status.textContent = "Permission to contact that API was not granted.";
    return;
  }
  await ext.storage.sync.set({ apiBase: base });
  input.value = base;
  status.textContent = "Saved.";
}

document.getElementById("save").addEventListener("click", save);
load();

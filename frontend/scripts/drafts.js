const DRAFT_PREFIX = "lechon_draft_v1";
const DRAFT_MAX_AGE_MS = 24 * 60 * 60 * 1000;

const openForms = new Map();

function isSensitiveField(field) {
  const type = String(field.type || "").toLowerCase();
  const name = String(field.name || "").toLowerCase();
  const autocomplete = String(field.autocomplete || "").toLowerCase();
  return (
    type === "password" ||
    name === "password" ||
    autocomplete.includes("password")
  );
}

function draftStorageKey(userId, key) {
  return `${DRAFT_PREFIX}:${encodeURIComponent(String(userId))}:${encodeURIComponent(key)}`;
}

function removeExpiredDrafts() {
  try {
    const now = Date.now();
    for (let index = localStorage.length - 1; index >= 0; index -= 1) {
      const key = localStorage.key(index);
      if (!key || !key.startsWith(`${DRAFT_PREFIX}:`)) continue;
      try {
        const draft = JSON.parse(localStorage.getItem(key));
        if (!draft || now - Number(draft.savedAt) > DRAFT_MAX_AGE_MS) {
          localStorage.removeItem(key);
        }
      } catch {
        localStorage.removeItem(key);
      }
    }
  } catch {
    // Draft storage is best-effort when browser storage is unavailable.
  }
}

export function saveDraft(userId, key, data) {
  if (userId == null || !key) return;
  try {
    removeExpiredDrafts();
    localStorage.setItem(
      draftStorageKey(userId, key),
      JSON.stringify({ savedAt: Date.now(), data }),
    );
  } catch {
    // Draft storage is best-effort when browser storage is unavailable.
  }
}

export function loadDraft(userId, key) {
  if (userId == null || !key) return null;
  try {
    removeExpiredDrafts();
    const storageKey = draftStorageKey(userId, key);
    const raw = localStorage.getItem(storageKey);
    if (!raw) return null;
    const draft = JSON.parse(raw);
    if (
      !draft ||
      !Number.isFinite(Number(draft.savedAt)) ||
      Date.now() - Number(draft.savedAt) > DRAFT_MAX_AGE_MS
    ) {
      localStorage.removeItem(storageKey);
      return null;
    }
    return draft.data ?? null;
  } catch {
    return null;
  }
}

export function clearDraft(userId, key) {
  if (userId == null || !key) return;
  try {
    localStorage.removeItem(draftStorageKey(userId, key));
  } catch {
    // Draft storage is best-effort when browser storage is unavailable.
  }
}

function formValues(form) {
  const values = {};
  for (const field of form.querySelectorAll("[name]")) {
    const type = String(field.type || "").toLowerCase();
    if (
      !field.name ||
      isSensitiveField(field) ||
      ["file", "hidden", "button", "submit", "reset"].includes(type)
    ) {
      continue;
    }
    if (type === "radio") {
      if (field.checked) values[field.name] = { type, value: field.value };
    } else if (type === "checkbox") {
      values[field.name] = { type, checked: field.checked };
    } else {
      values[field.name] = { type, value: field.value };
    }
  }
  return values;
}

function restoreFormValues(form, values) {
  for (const field of form.querySelectorAll("[name]")) {
    const saved = values[field.name];
    if (!saved) continue;
    const type = String(field.type || "").toLowerCase();
    if (
      isSensitiveField(field) ||
      ["file", "hidden"].includes(type)
    ) {
      continue;
    }
    if (type === "radio") {
      field.checked = saved.type === "radio" && field.value === saved.value;
    } else if (type === "checkbox") {
      field.checked = saved.type === "checkbox" && saved.checked === true;
    } else if (!field.disabled) {
      field.value = saved.value ?? "";
    }
  }
}

export function registerDraftForm(form, userId, key) {
  const saved = loadDraft(userId, key);
  if (saved && typeof saved === "object") restoreFormValues(form, saved);

  const save = () => saveDraft(userId, key, formValues(form));
  form.addEventListener("input", save);
  form.addEventListener("change", save);
  openForms.set(form, save);

  return {
    clear: () => clearDraft(userId, key),
    save,
    dispose: () => {
      openForms.delete(form);
      form.removeEventListener("input", save);
      form.removeEventListener("change", save);
    },
  };
}

export function saveOpenDrafts() {
  for (const [form, save] of openForms) {
    if (!form.isConnected) {
      openForms.delete(form);
      continue;
    }
    save();
  }
}

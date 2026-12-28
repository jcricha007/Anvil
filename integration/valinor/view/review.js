"use strict";

const element = id => document.getElementById(id);
const record = element("note");
const counts = ["nodes", "elements", "bodies", "cases", "supports", "loads"];
const formatted = new Intl.NumberFormat("en-US");
let source = null;
let initial = null;

function clearReview() {
  source = initial = null;
  element("review").hidden = true;
  for (const field of [...counts, "kind", "size", "digest"]) element(field).textContent = "";
  record.readOnly = true;
  record.value = "";
  element("status").hidden = false;
  element("status").textContent = "The review record is invalid. Reopen the model in ANVIL.";
}

function valid(data) {
  return data && data.schema === "anvil-review/1" && Object.keys(data).length === 10
    && typeof data.kind === "string" && /^[a-z][a-z0-9_]{0,63}$/.test(data.kind)
    && typeof data.sha256 === "string" && /^[a-f0-9]{64}$/.test(data.sha256)
    && Number.isInteger(data.bytes) && data.bytes > 0 && data.bytes <= 134217728
    && counts.every(key => Number.isInteger(data[key]) && data[key] >= 0 && data[key] <= 2147483647);
}

function restore(draft) {
  clearReview();
  if (!draft || typeof draft.Text !== "string" || draft.Text.length > 4096
      || !Number.isInteger(draft.Start) || !Number.isInteger(draft.End)
      || draft.Start < 0 || draft.End < draft.Start || draft.End > draft.Text.length
      || !Number.isFinite(draft.Scroll) || draft.Scroll < 0) return null;
  let data;
  try { data = JSON.parse(draft.Text); } catch { return null; }
  if (!valid(data)) return null;
  source = draft.Text;
  const title = data.kind.replaceAll("_", " ");
  element("kind").textContent = title[0].toUpperCase() + title.slice(1);
  element("size").textContent = formatted.format(data.bytes) + " bytes";
  for (const key of counts) element(key).textContent = formatted.format(data[key]);
  element("digest").textContent = data.sha256;
  element("status").hidden = true;
  element("review").hidden = false;
  record.value = source;
  // Textarea uses LF offsets. Keep the original JSON, including Windows line endings.
  const displayIndex = n => source.slice(0, n).replaceAll("\r\n", "\n").length;
  record.setSelectionRange(displayIndex(draft.Start), displayIndex(draft.End));
  initial = { start: record.selectionStart, end: record.selectionEnd, draft };
  record.scrollTop = draft.Scroll;
  return snapshot();
}

function sourceIndex(position) {
  let index = 0;
  for (let i = 0; i < position; i++, index++) {
    if (source[index] === "\r" && source[index + 1] === "\n") index++;
  }
  return index;
}

function snapshot() {
  if (source === null || record.value !== source.replace(/\r\n?/g, "\n")) return null;
  const unchanged = record.selectionStart === initial.start && record.selectionEnd === initial.end;
  return {
    Text: source,
    Start: unchanged ? initial.draft.Start : sourceIndex(record.selectionStart),
    End: unchanged ? initial.draft.End : sourceIndex(record.selectionEnd),
    Scroll: Math.max(0, record.scrollTop)
  };
}

function freeze() {
  record.readOnly = true;
  return snapshot();
}

// A generic host resume can remove the readOnly flag. Never accept a text edit.
record.addEventListener("beforeinput", event => event.preventDefault());
record.addEventListener("input", () => { record.value = source || ""; });

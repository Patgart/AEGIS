// Only comfort: copy buttons, filtering while typing and selecting several. Every page works without this file.
"use strict";
const all = (what, where = document) => [...where.querySelectorAll(what)];
document.documentElement.classList.add("js");

function said(button, text) {
  const before = button.dataset.label ??= button.textContent;
  button.textContent = text;
  clearTimeout(button.back);
  button.back = setTimeout(() => { button.textContent = before; }, 2000);
}

async function copy(button) {
  const text = button.dataset.copy;
  try {
    await navigator.clipboard.writeText(text);
  } catch {
    // Browsers offer the clipboard only over HTTPS. This is the older way.
    const field = document.createElement("textarea");
    field.value = text;
    field.className = "vh";
    document.body.append(field);
    field.select();
    const done = document.execCommand("copy");
    field.remove();
    button.focus();
    if (!done) return said(button, "Not copied");
  }
  said(button, "Copied");
}

for (const button of all("[data-copy]")) button.addEventListener("click", () => copy(button));

// Older browsers do not open the line that a link leads to.
function reveal() {
  const place = location.hash.length > 1 && document.getElementById(location.hash.slice(1));
  const line = place && place.closest("details");
  if (line) line.open = true;
}
addEventListener("hashchange", reveal);
reveal();
// On small screens the open line pushes the others away, so start with all closed.
if (!matchMedia("(min-width: 84rem)").matches)
  for (const line of all(".list details[data-first][open]")) if (location.hash.length < 2) line.open = false;

for (const field of all("[data-filter]")) {
  const rows = all(field.dataset.filter);
  const none = document.getElementById(field.id + "-none");
  const apply = () => {
    const words = field.value.toLowerCase().split(/\s+/).filter(Boolean);
    let shown = 0;
    for (const row of rows) {
      const text = row.dataset.text.toLowerCase();
      row.hidden = !words.every(word => text.includes(word));
      if (row.hidden) for (const box of all("input:checked", row)) { box.checked = false; box.dispatchEvent(new Event("change", { bubbles: true })); }
      shown += !row.hidden;
    }
    for (const fold of all("details.more")) if (words.length && fold.querySelector("li:not([hidden])")) fold.open = true;
    if (none) none.hidden = shown > 0;
  };
  field.addEventListener("input", apply);
  if (field.value) apply();
}

const bulk = document.getElementById("bulk");
if (bulk) {
  const boxes = all('input[form="bulk"]');
  const every = bulk.querySelector("[data-all]"), count = bulk.querySelector("[data-count]"), hint = count.textContent;
  const open = () => boxes.filter(box => !box.closest("li").hidden);
  const show = () => {
    const n = boxes.filter(box => box.checked).length;
    count.textContent = n ? `${n} selected` : hint;
    for (const button of all("button", bulk)) button.disabled = !n;
    every.checked = n > 0 && n === open().length;
    every.indeterminate = n > 0 && !every.checked;
  };
  every.addEventListener("change", () => { for (const box of open()) box.checked = every.checked; show(); });
  document.addEventListener("change", event => { if (boxes.includes(event.target)) show(); });
  show();
}

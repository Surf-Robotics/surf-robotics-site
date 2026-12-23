(() => {
  "use strict";

  for (const addButton of document.querySelectorAll("[data-add-row]")) {
    const container = document.getElementById(addButton.dataset.addRow);
    const template = document.getElementById(addButton.dataset.rowTemplate);
    if (!container || !template) continue;

    const indices = Array.from(container.querySelectorAll("[data-entry-index]"))
      .map((row) => Number(row.dataset.entryIndex))
      .filter(Number.isFinite);
    let nextIndex = indices.length ? Math.max(...indices) + 1 : 0;

    addButton.addEventListener("click", () => {
      container.insertAdjacentHTML(
        "beforeend",
        template.innerHTML.replaceAll("__INDEX__", String(nextIndex++))
      );
      container.lastElementChild?.querySelector("input, textarea, select")?.focus();
    });

    container.addEventListener("click", (event) => {
      const removeButton = event.target.closest("[data-remove-entry]");
      if (!removeButton) return;
      removeButton.closest("[data-entry-index]")?.remove();
    });
  }
})();

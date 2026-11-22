(() => {
  "use strict";

  function setupRows(containerId, templateId, buttonId) {
    const container = document.getElementById(containerId);
    const template = document.getElementById(templateId);
    const addButton = document.getElementById(buttonId);
    if (!container || !template || !addButton) return;

    const indices = Array.from(container.querySelectorAll("[data-entry-index]"))
      .map((row) => Number(row.dataset.entryIndex))
      .filter(Number.isFinite);
    let nextIndex = indices.length ? Math.max(...indices) + 1 : 0;

    addButton.addEventListener("click", () => {
      const row = template.innerHTML.replaceAll("__INDEX__", String(nextIndex++));
      container.insertAdjacentHTML("beforeend", row);
      container.lastElementChild?.querySelector("input")?.focus();
    });

    container.addEventListener("click", (event) => {
      const removeButton = event.target.closest("[data-remove-entry]");
      if (!removeButton) return;
      removeButton.closest("[data-entry-index]")?.remove();
    });
  }

  setupRows("process-entries", "process-entry-template", "add-process-entry");
  setupRows("competition-entries", "competition-entry-template", "add-competition-entry");
})();

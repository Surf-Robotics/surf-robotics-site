// Search and filter the published posts on the members-only blog editor.
(() => {
  "use strict";

  const form = document.getElementById("editor-filters");
  const list = document.getElementById("editor-posts");
  if (!form || !list) return;

  const search = document.getElementById("editor-search");
  const topic = document.getElementById("editor-topic");
  const dateMode = document.getElementById("editor-date-mode");
  const day = document.getElementById("editor-day");
  const from = document.getElementById("editor-from");
  const to = document.getElementById("editor-to");
  const dayFields = document.getElementById("editor-day-fields");
  const rangeFields = document.getElementById("editor-range-fields");
  const results = document.getElementById("editor-results");
  const empty = document.getElementById("editor-empty");
  const normalize = (value) => value.replace(/\s+/g, " ").trim().toLocaleLowerCase();

  const posts = Array.from(list.querySelectorAll(".editor-post")).map((row) => ({
    row,
    text: normalize(row.dataset.search || ""),
    topic: normalize(row.dataset.topic || ""),
    date: row.dataset.date || ""
  }));

  function applyFilters() {
    const query = normalize(search.value);
    const selectedTopic = normalize(topic.value);
    const mode = dateMode.value;
    const invalidRange = mode === "range" && from.value && to.value && from.value > to.value;
    let visible = 0;

    for (const post of posts) {
      const matchesText = !query || post.text.includes(query);
      const matchesTopic = selectedTopic === "all" || post.topic === selectedTopic;
      const matchesDate = mode === "all" ||
        (mode === "day" && (!day.value || post.date === day.value)) ||
        (mode === "range" && ((!from.value && !to.value) ||
          (!!post.date && (!from.value || post.date >= from.value) &&
            (!to.value || post.date <= to.value))));
      const show = !invalidRange && matchesText && matchesTopic && matchesDate;
      post.row.hidden = !show;
      if (show) visible++;
    }

    results.textContent = `${visible} ${visible === 1 ? "post" : "posts"} found`;
    empty.hidden = visible !== 0;
    empty.textContent = invalidRange
      ? "The end date must be on or after the start date."
      : "No posts match these filters. Try another search, date, or topic.";
  }

  function updateDateFields() {
    dayFields.hidden = dateMode.value !== "day";
    rangeFields.hidden = dateMode.value !== "range";
    day.disabled = dateMode.value !== "day";
    from.disabled = dateMode.value !== "range";
    to.disabled = dateMode.value !== "range";
    applyFilters();
  }

  form.addEventListener("submit", (event) => event.preventDefault());
  form.addEventListener("input", applyFilters);
  topic.addEventListener("change", applyFilters);
  dateMode.addEventListener("change", updateDateFields);
  form.addEventListener("reset", (event) => {
    event.preventDefault();
    search.value = "";
    topic.value = "all";
    dateMode.value = "all";
    day.value = "";
    from.value = "";
    to.value = "";
    updateDateFields();
  });

  updateDateFields();
})();

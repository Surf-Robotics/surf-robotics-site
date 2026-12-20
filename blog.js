// Filters the blog cards already present in blog.html, including collapsed "Read more" text.
(() => {
  "use strict";

  const form = document.getElementById("blog-filters");
  const grid = document.querySelector(".blog-grid");
  if (!form || !grid) return;

  const search = document.getElementById("blog-search");
  const topic = document.getElementById("blog-topic");
  const dateMode = document.getElementById("blog-date-mode");
  const day = document.getElementById("blog-day");
  const from = document.getElementById("blog-from");
  const to = document.getElementById("blog-to");
  const dayFields = document.getElementById("blog-day-fields");
  const rangeFields = document.getElementById("blog-range-fields");
  const count = document.getElementById("blog-results");
  const empty = document.getElementById("blog-empty");

  const normalize = (value) => value.replace(/\s+/g, " ").trim().toLocaleLowerCase();
  const posts = Array.from(grid.querySelectorAll(".blog-card")).map((card) => ({
    card,
    title: normalize(card.querySelector("h3")?.textContent || ""),
    body: normalize(Array.from(card.querySelectorAll(":scope > p, .blog-details p"))
      .map((paragraph) => paragraph.textContent).join(" ")),
    topic: normalize(card.querySelector(".blog-category")?.textContent || ""),
    date: card.querySelector("time[datetime]")?.getAttribute("datetime") || ""
  }));

  function applyFilters() {
    const query = normalize(search.value);
    const selectedTopic = normalize(topic.value);
    const mode = dateMode.value;
    const invalidRange = mode === "range" && from.value && to.value && from.value > to.value;
    let visible = 0;

    for (const post of posts) {
      const matchesText = !query || post.title.includes(query) || post.body.includes(query);
      const matchesTopic = selectedTopic === "all" || post.topic === selectedTopic;
      const matchesDate = mode === "all" ||
        (mode === "day" && (!day.value || post.date === day.value)) ||
        (mode === "range" && ((!from.value && !to.value) ||
          (!!post.date && (!from.value || post.date >= from.value) &&
            (!to.value || post.date <= to.value))));
      const show = !invalidRange && matchesText && matchesTopic && matchesDate;
      post.card.hidden = !show;
      if (show) visible++;
    }

    count.textContent = visible + (visible === 1 ? " post" : " posts") + " found";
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

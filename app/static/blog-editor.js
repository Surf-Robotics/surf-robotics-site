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

// Build a safe, in-page preview of the post without saving uploads or publishing.
(() => {
  "use strict";

  const form = document.querySelector(".editor-form");
  const openButton = document.getElementById("preview-post-button");
  const closeButton = document.getElementById("close-post-preview");
  const preview = document.getElementById("blog-post-preview");
  const previewCard = document.getElementById("blog-preview-card");
  if (!form || !openButton || !closeButton || !preview || !previewCard) return;

  const fileInput = form.querySelector('input[name="media"]');
  const objectUrls = [];
  const fieldValue = (name) => form.elements.namedItem(name)?.value.trim() || "";

  function clearObjectUrls() {
    while (objectUrls.length) URL.revokeObjectURL(objectUrls.pop());
  }

  function appendLineBreaks(element, text) {
    const lines = text.split("\n");
    lines.forEach((line, index) => {
      if (index) element.append(document.createElement("br"));
      element.append(document.createTextNode(line));
    });
  }

  function makeBody(text, container) {
    for (const block of text.split(/\n\s*\n/).map((part) => part.trim()).filter(Boolean)) {
      const paragraph = document.createElement("p");
      appendLineBreaks(paragraph, block);
      container.append(paragraph);
    }
  }

  function makeMediaItem({ url, type, name }) {
    if (!url || (!type.startsWith("image/") && !type.startsWith("video/"))) return null;
    if (url.startsWith("/") && !url.startsWith("//")) {
      try {
        if (new URL(url, window.location.origin).origin !== window.location.origin) return null;
      } catch {
        return null;
      }
    } else if (!url.startsWith("blob:")) {
      return null;
    }

    if (type.startsWith("video/")) {
      const video = document.createElement("video");
      video.className = "blog-media";
      video.controls = true;
      video.preload = "metadata";
      const source = document.createElement("source");
      source.src = url;
      source.type = type;
      video.append(source, document.createTextNode(name));
      return video;
    }

    const image = document.createElement("img");
    image.className = "blog-media";
    image.src = url;
    image.alt = name;
    image.loading = "lazy";
    return image;
  }

  function addMedia(card) {
    const mediaItems = [];
    for (const label of form.querySelectorAll(".editor-media label[data-preview-url]")) {
      if (label.querySelector('input[name="remove_media"]')?.checked) continue;
      const item = makeMediaItem({
        url: label.dataset.previewUrl || "",
        type: label.dataset.previewType || "",
        name: label.dataset.previewName || "Uploaded media"
      });
      if (item) mediaItems.push(item);
    }

    for (const file of fileInput?.files || []) {
      if (!file.type.startsWith("image/") && !file.type.startsWith("video/")) continue;
      const url = URL.createObjectURL(file);
      objectUrls.push(url);
      const item = makeMediaItem({ url, type: file.type, name: file.name });
      if (item) mediaItems.push(item);
    }

    if (mediaItems.length) {
      const grid = document.createElement("div");
      grid.className = "blog-media-grid";
      grid.append(...mediaItems);
      card.append(grid);
    }
  }

  function renderPreview() {
    clearObjectUrls();
    previewCard.replaceChildren();

    const category = fieldValue("category") || "Team News";
    const theme = fieldValue("theme") === "card-teal" ? "card-teal" : "card-sand";
    const article = document.createElement("article");
    article.className = `card ${theme} blog-card editor-preview-card`;

    const meta = document.createElement("div");
    meta.className = "blog-meta";
    const categoryBadge = document.createElement("span");
    categoryBadge.className = "blog-category";
    categoryBadge.dataset.category = category.toLocaleLowerCase();
    categoryBadge.textContent = category;
    meta.append(categoryBadge);
    const dateValue = fieldValue("date");
    if (dateValue) {
      const parts = dateValue.split("-").map(Number);
      const date = new Date(parts[0], parts[1] - 1, parts[2]);
      if (!Number.isNaN(date.getTime())) {
        const time = document.createElement("time");
        time.dateTime = dateValue;
        time.textContent = new Intl.DateTimeFormat("en-US", {
          weekday: "long", month: "long", day: "numeric", year: "numeric"
        }).format(date);
        meta.append(time);
      }
    }
    article.append(meta);

    const title = document.createElement("h3");
    title.textContent = fieldValue("title") || "Untitled post";
    article.append(title);

    const excerpt = document.createElement("p");
    appendLineBreaks(excerpt, fieldValue("excerpt"));
    article.append(excerpt);

    addMedia(article);

    const body = fieldValue("body");
    if (body) {
      const details = document.createElement("details");
      details.className = "blog-details";
      const summary = document.createElement("summary");
      const openLabel = document.createElement("span");
      openLabel.className = "label-open";
      openLabel.textContent = "Read more";
      const closeLabel = document.createElement("span");
      closeLabel.className = "label-close";
      closeLabel.textContent = "Read less";
      summary.append(openLabel, closeLabel);
      details.append(summary);
      makeBody(body, details);
      article.append(details);
    }

    const actions = document.createElement("div");
    actions.className = "blog-actions";
    for (const [labelField, urlField] of [["link_label", "link_url"], ["link_label_2", "link_url_2"]]) {
      const linkUrl = fieldValue(urlField);
      if (!linkUrl) continue;
      try {
        const parsedUrl = new URL(linkUrl);
        if (parsedUrl.protocol !== "https:") continue;
        const link = document.createElement("a");
        link.href = parsedUrl.href;
        link.target = "_blank";
        link.rel = "noopener noreferrer";
        link.textContent = fieldValue(labelField) || linkUrl;
        actions.append(link);
      } catch {
        // An invalid or non-HTTPS URL will be rejected by the publish handler.
      }
    }
    if (actions.childElementCount) article.append(actions);

    previewCard.append(article);
  }

  openButton.addEventListener("click", () => {
    preview.hidden = false;
    openButton.setAttribute("aria-expanded", "true");
    renderPreview();
  });
  closeButton.addEventListener("click", () => {
    preview.hidden = true;
    openButton.setAttribute("aria-expanded", "false");
    clearObjectUrls();
    openButton.focus();
  });
  form.addEventListener("input", () => {
    if (!preview.hidden) renderPreview();
  });
  form.addEventListener("change", () => {
    if (!preview.hidden) renderPreview();
  });
  window.addEventListener("beforeunload", clearObjectUrls, { once: true });
})();

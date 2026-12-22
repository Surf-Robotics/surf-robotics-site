document.addEventListener('change', event => {
  const selector = event.target.closest('[data-media-target]');
  if (!selector || !selector.value) return;
  const field = document.getElementById(selector.dataset.mediaTarget);
  if (field) field.value = selector.value;
});

(() => {
  document.querySelectorAll('[data-scout-confirm]').forEach(form => {
    form.addEventListener('submit', event => {
      if (!window.confirm(form.dataset.scoutConfirm)) event.preventDefault();
    });
  });
  document.querySelectorAll('[data-scout-today]').forEach(input => {
    const today = new Date();
    input.value = `${today.getFullYear()}-${String(today.getMonth() + 1).padStart(2, '0')}-${String(today.getDate()).padStart(2, '0')}`;
  });
})();

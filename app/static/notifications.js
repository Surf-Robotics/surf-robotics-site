(() => {
// Set this to the deployed Apps Script /exec URL. Keep the mailbox fallback until activation.
const mailingEndpoint = '';
if (document.querySelector('dialog.notify') || !window.HTMLDialogElement) return;
const notificationDialog = document.createElement('dialog');
notificationDialog.className = 'notify';
notificationDialog.setAttribute('aria-labelledby', 'notify-title');
notificationDialog.innerHTML = `
  <button type="button" class="notify-close" aria-label="Close notification form">×</button>
  <div class="notify-team">SURF ROBOTICS · FTC 37182</div>
  <h2 id="notify-title">Explore. Build. Innovate.</h2>
  <h3>Free STEM Workshops &amp; Live Robotics</h3>
  <p>Be the first to hear about our free community STEM workshops, FTC livestreams, and upcoming robotics events.</p>
  <form>
    <label for="notify-email">Parent / Guardian Email</label>
    <input id="notify-email" name="email" type="email" autocomplete="email" placeholder="Your email address" required>
    <small>Parents and guardians only. Please leave student names and personal details out of your email.</small>
    <fieldset>
      <legend>I'm interested in:</legend>
      <label><input type="checkbox" value="Free STEM workshops" checked> Free STEM workshops</label>
      <label><input type="checkbox" value="FTC livestreams &amp; team updates"> FTC livestreams &amp; team updates</label>
    </fieldset>
    <button type="submit">Keep Me Updated!</button>
    <small class="notify-help">Send the draft in your email app to request updates. This does not reserve a workshop spot.</small>
    <small>Free to join. <a href="mailto:ftcsurf@gmail.com?subject=Unsubscribe">Unsubscribe by email</a> anytime.</small>
    <div role="status"></div>
  </form>`;
document.body.append(notificationDialog);

const notifyForm = notificationDialog.querySelector('form');
const interests = [...notifyForm.querySelectorAll('input[type="checkbox"]')];
const notifyStatus = notifyForm.querySelector('[role="status"]');
const notifyEmail = notifyForm.querySelector('input[type="email"]');

const dismissalKey = 'surf-notify-dismissed-until';
const sevenDays = 7 * 24 * 60 * 60 * 1000;
let popupTimer;

function openNotifications() {
  clearTimeout(popupTimer);
  if (!notificationDialog.open) notificationDialog.showModal();
}

document.querySelectorAll('[data-notify]').forEach(link => {
  link.addEventListener('click', event => {
    event.preventDefault();
    const live = link.dataset.notify === "live" || Boolean(link.closest("#streams"));
    interests[0].checked = !live;
    interests[1].checked = live || link.dataset.notify === "both";
    openNotifications();
  });
});
notificationDialog.querySelector('.notify-close').addEventListener('click', () => notificationDialog.close());
notificationDialog.addEventListener('close', () => {
  try {
    localStorage.setItem(dismissalKey, String(Date.now() + sevenDays));
  } catch {
    // Manual signup remains available when browser storage is blocked.
  }
  notifyForm.reset();
  interests[0].setCustomValidity('');
  notifyStatus.textContent = '';
});

notifyForm.addEventListener('input', () => {
  interests[0].setCustomValidity(interests.some(box => box.checked) ? '' : 'Select at least one interest.');
  notifyStatus.textContent = '';
});
if (mailingEndpoint) {
  notifyForm.method = 'post';
  notifyForm.action = mailingEndpoint;
  notifyForm.querySelector('.notify-help').textContent =
    'Check your email to confirm your preferences. This does not reserve a workshop spot.';
  const actionField = document.createElement('input');
  actionField.type = 'hidden';
  actionField.name = 'action';
  actionField.value = 'subscribe';
  notifyForm.append(actionField);
  interests.forEach((box, i) => {
    box.name = ['workshops', 'live'][i];
    box.value = 'yes';
  });
  notifyForm.addEventListener('submit', () => notificationDialog.close());
} else notifyForm.addEventListener('submit', event => {
  event.preventDefault();
  const topics = interests.filter(box => box.checked).map(box => box.value).join(', ');
  const message = 'Please send updates about ' + topics + ' to ' + notifyEmail.value + '.';
  notifyStatus.textContent = 'Send the draft to finish. If no app opened, email ftcsurf@gmail.com with your selected interests.';
  window.location.href = 'mailto:ftcsurf@gmail.com?subject=Surf%20Robotics%20updates&body=' + encodeURIComponent(message);
});

// Only the dismissal deadline is stored. Check it at display time in case
// the visitor dismissed the popup in a different tab during the delay.
if (document.body.classList.contains('page-home')) {
  popupTimer = setTimeout(() => {
    try {
      if (document.querySelector('dialog[open]')) return;
      if (Number(localStorage.getItem(dismissalKey)) > Date.now()) return;
    } catch {
      return;
    }
    openNotifications();
  }, 5000);
}
})();

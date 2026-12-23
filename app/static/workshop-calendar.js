(() => {
  const root = document.getElementById('workshop-calendar-data');
  const days = document.getElementById('signup-cal-days');
  const label = document.getElementById('signup-cal-month');
  const select = document.getElementById('workshop-event');
  if (!root || !days || !label) return;
  const events = JSON.parse(root.textContent);
  const initial = events.find(e => e.id === select?.value) || events[0];
  const now = new Date();
  let [year, month] = initial ? initial.date.split('-').map(Number) : [now.getFullYear(), now.getMonth()+1];
  let selected = initial && select?.value ? initial.date : '';
  const pad = n => String(n).padStart(2, '0');
  function render() {
    label.textContent = new Intl.DateTimeFormat('en-US', {month:'long',year:'numeric'}).format(new Date(year, month-1, 1));
    days.replaceChildren();
    for (let i=0; i<new Date(year,month-1,1).getDay(); i++) {
      const empty=document.createElement('span'); empty.className='cal-day is-empty'; days.append(empty);
    }
    for (let day=1; day<=new Date(year,month,0).getDate(); day++) {
      const date=`${year}-${pad(month)}-${pad(day)}`;
      const matching=events.filter(e=>e.date===date);
      const button=document.createElement('button'); button.type='button'; button.className='cal-day'; button.textContent=day;
      button.disabled=!matching.length;
      if (matching.length) {
        button.classList.add('has-event');
        button.setAttribute('aria-label', `${date}: ${matching.length} workshop${matching.length===1?'':'s'}`);
        button.setAttribute('aria-pressed', String(date===selected));
        if (date===selected) button.classList.add('is-selected');
        button.addEventListener('click', () => {
          selected=date;
          if (select) {
            select.value=matching.length===1 ? matching[0].id : '';
          }
          const selection = document.getElementById('signup-cal-selection');
          if (selection) selection.textContent = matching.length===1 ? `Selected ${matching[0].title} on ${date}.` : `Choose one of the ${matching.length} workshops on ${date}.`;
          render();
          days.querySelector('.is-selected')?.focus();
        });
      }
      days.append(button);
    }
  }
  select?.addEventListener('change', () => {
    const event=events.find(e=>e.id===select.value);
    if (event) {
      selected=event.date;
      [year,month]=selected.split('-').map(Number);
      const selection = document.getElementById('signup-cal-selection');
      if (selection) selection.textContent = `Selected ${event.title} on ${event.date}.`;
      render();
    }
  });
  document.getElementById('signup-cal-prev').addEventListener('click',()=>{ if (--month<1) {month=12;year--;} render(); });
  document.getElementById('signup-cal-next').addEventListener('click',()=>{ if (++month>12) {month=1;year++;} render(); });
  render();
})();

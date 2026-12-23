(() => {
  const form = document.querySelector('#scout-editor');
  if (!form) return;
  const holder = document.querySelector('#scout-question-editor');
  const types = JSON.parse(document.querySelector('#scout-question-types').textContent);
  let questions = JSON.parse(document.querySelector('#scout-initial-questions').textContent);
  const identity = new Set(['team_number', 'team_name']);
  const choiceTypes = new Set(['radio', 'checkbox', 'select']);
  const typeLabels = {text: 'Short text', textarea: 'Long text / comments', number: 'Whole number',
    radio: 'Single choice', checkbox: 'Multiple choice', select: 'Dropdown', rating: 'Rating (1–5)', section: 'Section heading / comment'};

  function field(card, title, control, key, value) {
    const label = document.createElement('label');
    label.textContent = title;
    control.setAttribute('aria-label', title.trim());
    control.dataset.key = key;
    if (control.type === 'checkbox') control.checked = Boolean(value);
    else control.value = value || '';
    label.append(control);
    card.append(label);
    return label;
  }

  function read() {
    return [...holder.children].map(card => {
      const value = key => card.querySelector(`[data-key="${key}"]`).value;
      return {id: card.dataset.id, label: value('label'), type: value('type'), help: value('help'),
        required: card.querySelector('[data-key="required"]').checked,
        options: value('options').split('\n').map(v => v.trim()).filter(Boolean)};
    });
  }

  function render() {
    holder.replaceChildren();
    questions.forEach((q, index) => {
      const card = document.createElement('section');
      card.className = 'cms-panel scout-question';
      card.dataset.id = q.id;
      const heading = document.createElement('h3');
      heading.textContent = `Question ${index + 1}${identity.has(q.id) ? ' · Team identity' : ''}`;
      card.append(heading);
      const labelInput = document.createElement('input');
      labelInput.required = true;
      labelInput.maxLength = 300;
      field(card, 'Question / heading', labelInput, 'label', q.label);
      const select = document.createElement('select');
      types.forEach(type => {
        const option = document.createElement('option');
        option.value = type;
        option.textContent = typeLabels[type];
        select.append(option);
      });
      select.disabled = identity.has(q.id);
      field(card, 'Question type', select, 'type', q.type);
      const help = document.createElement('textarea');
      help.maxLength = 2000;
      field(card, 'Help text / comments', help, 'help', q.help);
      const options = document.createElement('textarea');
      const optionsLabel = field(card, 'Choice options (one per line)', options, 'options', (q.options || []).join('\n'));
      const required = document.createElement('input');
      required.type = 'checkbox';
      required.disabled = identity.has(q.id);
      const requiredLabel = field(card, 'Required answer ', required, 'required', q.required);
      function updateType() {
        optionsLabel.hidden = !choiceTypes.has(select.value);
        options.required = choiceTypes.has(select.value);
        options.disabled = !choiceTypes.has(select.value);
        requiredLabel.hidden = select.value === 'section';
      }
      select.addEventListener('change', updateType);
      updateType();
      const actions = document.createElement('div');
      actions.className = 'cms-actions';
      function action(text, disabled, callback) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = text;
        button.disabled = disabled;
        button.addEventListener('click', () => { questions = read(); callback(); render(); });
        actions.append(button);
      }
      action('Move up', index === 0, () => {
        [questions[index - 1], questions[index]] = [questions[index], questions[index - 1]];
      });
      action('Move down', index === questions.length - 1, () => {
        [questions[index], questions[index + 1]] = [questions[index + 1], questions[index]];
      });
      action('Delete question', identity.has(q.id), () => { questions.splice(index, 1); });
      card.append(actions);
      holder.append(card);
    });
  }

  document.querySelector('#scout-add-question').addEventListener('click', () => {
    questions = read();
    if (questions.length >= 60) {
      document.querySelector('#scout-editor-status').textContent = 'A form can have up to 60 questions.';
      return;
    }
    const bytes = crypto.getRandomValues(new Uint8Array(16));
    const id = 'q_' + Array.from(bytes, b => b.toString(16).padStart(2, '0')).join('');
    questions.push({id, label: 'New question', type: 'text', required: false, help: ''});
    render();
    holder.lastElementChild.querySelector('input').focus();
  });
  form.addEventListener('submit', () => {
    document.querySelector('#scout-question-data').value = JSON.stringify(read());
  });
  render();
})();

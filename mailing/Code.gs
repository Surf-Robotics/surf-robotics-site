// Bound to a private, dedicated Google Sheet. Run setup once as its owner.
function setup() {
  const db = SpreadsheetApp.getActiveSpreadsheet();
  PropertiesService.getScriptProperties().setProperty('db', db.getId());
  const headers = {
    Subscribers: ['Email','Workshops','Livestreams','Unsubscribe key','Confirmed'],
    Pending: ['Email','Workshops','Livestreams','Confirmation key','Requested'],
    Announcements: ['Topic','Subject','Message','Send after','Status','Audience','Sent','ID'],
    Queue: ['ID','Subscriber key','Status'],
    Statistics: ['Metric','Count']
  };
  for (const [name, row] of Object.entries(headers)) {
    if (!db.getSheetByName(name)) db.insertSheet(name).appendRow(row);
  }
  db.getSheetByName('Statistics').getRange('A2:B6').setValues([
    ['Mailing List Subscribers','=COUNTA(Subscribers!A2:A)'],
    ['Free STEM workshops','=COUNTIF(Subscribers!B2:B,TRUE)'],
    ['Livestreams and team updates','=COUNTIF(Subscribers!C2:C,TRUE)'],
    ['Awaiting confirmation','=COUNTA(Pending!A2:A)'],
    ['Announcement emails sent','=COUNTIF(Queue!C2:C,"Sent")']
  ]);
  if (!ScriptApp.getProjectTriggers().some(t => t.getHandlerFunction() === 'dispatch')) {
    ScriptApp.newTrigger('dispatch').timeBased().everyMinutes(5).create();
  }
}

const day = 86400000;
const sheet = name => SpreadsheetApp.openById(PropertiesService.getScriptProperties().getProperty('db')).getSheetByName(name);
const rows = table => table.getDataRange().getValues().slice(1);
const key = () => Utilities.getUuid();
const endpoint = () => ScriptApp.getService().getUrl();

function locked(action) {
  const lock = LockService.getScriptLock();
  lock.waitLock(25000);
  try { return action(); }
  finally { try { SpreadsheetApp.flush(); } finally { lock.releaseLock(); } }
}

function page(message, form = '') {
  return HtmlService.createHtmlOutput('<main style="max-width:32rem;margin:10vh auto;font:18px/1.5 sans-serif;color:#102c42"><h1>Surf Robotics</h1><p>' +
    message + '</p>' + form + '<p><a target="_top" href="https://www.surfbots.org/">Return to Surf Robotics</a></p></main>')
    .addMetaTag('viewport','width=device-width, initial-scale=1');
}

// Email scanners can visit links without changing any subscription.
function doGet(e) {
  const {action, token} = e.parameter;
  if (!['confirm','unsubscribe'].includes(action) || !/^[a-f0-9-]{36}$/i.test(token)) return page('Invalid link.');
  const label = action === 'confirm' ? 'Confirm email preferences' : 'Unsubscribe from all updates';
  return page(label, '<form target="_top" method="post" action="' + endpoint() +
    '"><input type="hidden" name="action" value="' + action +
    '"><input type="hidden" name="token" value="' + token +
    '"><button style="font:inherit;padding:12px">' + label + '</button></form>');
}

function doPost(e) {
  return page(locked(() => {
    const p = e.parameter;
    if (p.action === 'subscribe') return requestSignup(p);
    if (!/^[a-f0-9-]{36}$/i.test(p.token)) return 'Invalid link.';
    const active = sheet('Subscribers'), pending = sheet('Pending');
    if (p.action === 'unsubscribe') {
      const i = rows(active).findIndex(r => r[3] === p.token);
      if (i >= 0) {
        const email = rows(active)[i][0];
        const j = rows(pending).findIndex(r => r[0] === email);
        if (j >= 0) pending.deleteRow(j+2);
        active.deleteRow(i+2);
      }
      return 'This subscription is no longer active.';
    }
    if (p.action !== 'confirm') return 'Invalid request.';
    const requests = rows(pending);
    const i = requests.findIndex(r => r[3] === p.token);
    if (i < 0 || Date.now() - requests[i][4] >= day) return 'Link expired or already used. Request a new link on the Outreach page.';
    const [email,w,l] = requests[i];
    const subscribers = rows(active);
    const j = subscribers.findIndex(r => r[0] === email);
    if (j < 0) active.appendRow([email,w,l,key(),new Date()]);
    else active.getRange(j+2,2,1,2).setValues([[w,l]]);
    pending.deleteRow(i+2);
    return 'Your Surf Robotics email preferences are confirmed.';
  }));
}

function requestSignup(p) {
  const email = String(p.email || '').trim().toLowerCase();
  const w = p.workshops === 'yes', l = p.live === 'yes';
  if (!/^[a-z0-9][a-z0-9._%+'-]*@[a-z0-9.-]+\.[a-z]{2,}$/i.test(email) ||
      email.length > 254 || !(w || l)) return 'Enter a valid parent email and choose at least one topic.';
  const pending = sheet('Pending');
  const requests = rows(pending);
  const i = requests.findIndex(r => r[0] === email);
  const reply = 'Check your inbox for a confirmation link. It expires in 24 hours.';
  if (i >= 0 && Date.now() - requests[i][4] < 600000) return reply;
  if (requests.filter(r => Date.now() - r[4] < 3600000).length >= 30 ||
      MailApp.getRemainingDailyQuota() < 1) return 'Email is temporarily busy. Please try again later.';
  const token = key();
  const topics = [w && 'Free STEM workshops', l && 'FTC livestreams and team updates'].filter(Boolean);
  MailApp.sendEmail(email, 'Confirm your Surf Robotics updates',
    'Confirm these preferences within 24 hours: ' + topics.join(', ') +
    '\n' + endpoint() + '?action=confirm&token=' + token +
    '\nThis replaces previous preferences. If you did not request this, ignore this email.');
  const record = [email,w,l,token,new Date()];
  if (i < 0) pending.appendRow(record);
  else pending.getRange(i+2,1,1,5).setValues([record]);
  return reply;
}

function eligible(person, topic) {
  return topic === 'workshops' ? person[1] === true : topic === 'live' && person[2] === true;
}

function dispatch() {
  locked(() => {
    const pending = sheet('Pending');
    rows(pending).map((r,i) => [r[4],i+2]).reverse().forEach(([date,i]) => {
      if (Date.now() - date >= day) pending.deleteRow(i);
    });
    const campaigns = sheet('Announcements'), queue = sheet('Queue');
    const people = rows(sheet('Subscribers'));
    let budget = Math.min(10, MailApp.getRemainingDailyQuota());
    for (const [i, campaign] of rows(campaigns).entries()) {
      let [topic,subject,body,date,status,total,sent,id] = campaign;
      if (!['Ready','Sending'].includes(status) || !(date instanceof Date) || date > new Date() ||
          !['workshops','live'].includes(topic) || !subject || !body) continue;
      if (status === 'Ready' && !id) {
        id = key();
        const audience = people.filter(p => eligible(p,topic)).map(p => [id,p[3],'Waiting']);
        if (audience.length) queue.getRange(queue.getLastRow()+1,1,audience.length,3).setValues(audience);
        campaigns.getRange(i+2,5,1,4).setValues([['Sending',audience.length,0,id]]);
        SpreadsheetApp.flush();
      } else if (!id || status !== 'Sending') continue;
      const jobs = rows(queue);
      for (const [j,job] of jobs.entries()) {
        if (job[0] !== id || job[2] !== 'Waiting' || budget <= 0) continue;
        const person = people.find(p => p[3] === job[1]);
        const cell = queue.getRange(j+2,3);
        if (!person || !eligible(person,topic)) {
          cell.setValue(job[2] = 'Skipped');
          continue;
        }
        // Leave uncertain deliveries for review instead of sending duplicates.
        cell.setValue(job[2] = 'Review');
        SpreadsheetApp.flush();
        budget--;
        MailApp.sendEmail(person[0],String(subject),String(body) +
          '\n\nSurf Robotics · Unsubscribe: ' + endpoint() + '?action=unsubscribe&token=' + person[3]);
        cell.setValue(job[2] = 'Sent');
      }
      const batch = jobs.filter(job => job[0] === id);
      const state = batch.some(job => job[2] === 'Waiting') ? 'Sending' :
        batch.some(job => job[2] === 'Review') ? 'Review' : 'Complete';
      campaigns.getRange(i+2,5).setValue(state);
      campaigns.getRange(i+2,7).setValue(batch.filter(job => job[2] === 'Sent').length);
      if (!budget) break;
    }
  });
}

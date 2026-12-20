const test = require('node:test');
const assert = require('node:assert/strict');
const vm = require('node:vm');
const fs = require('node:fs');

test('confirmed subscribers, scheduled campaigns and opt-out', () => {
  const data = {}, mail = [];
  const db = {
    getSheetByName(name) {
      const table = data[name];
      if (!table) return;
      return {
        appendRow: r => table.push([...r]),
        deleteRow: n => table.splice(n-1,1),
        getLastRow: () => table.length,
        getDataRange: () => ({getValues: () => table.map(r => [...r])}),
        getRange(r,c) {
          if (r === 'A2:B6') [r,c] = [2,1];
          const setValues = values => values.forEach((row,i) =>
            row.forEach((v,j) => (table[r-1+i] ??= [])[c-1+j] = v));
          return {setValues, setValue: v => setValues([[v]])};
        }
      };
    },
    insertSheet(name) { data[name] = []; return this.getSheetByName(name); },
    getId: () => 'test'
  };
  let budget = 100;
  const app = {
    Date,
    Utilities: {getUuid: require('node:crypto').randomUUID},
    SpreadsheetApp: {getActiveSpreadsheet:()=>db, openById:()=>db, flush(){}},
    PropertiesService: {getScriptProperties:()=>({setProperty(){},getProperty(){}})},
    ScriptApp: {getProjectTriggers:()=>[{getHandlerFunction:()=> 'dispatch'}],
      getService:()=>({getUrl:()=> 'https://example.org/exec'})},
    MailApp: {sendEmail: (...args)=>mail.push(args),getRemainingDailyQuota:()=>budget},
    LockService: {getScriptLock:()=>({waitLock(){},releaseLock(){}})},
    HtmlService: {createHtmlOutput:html=>({addMetaTag:()=>html})}
  };
  vm.runInNewContext(fs.readFileSync(__dirname+'/Code.gs','utf8'),app);
  app.setup();
  const post = parameter => app.doPost({parameter});
  const signup = (email,topic) => post({email,action:'subscribe',[topic]:'yes'});
  const confirm = () => post({action:'confirm',token:data.Pending[1][3]});
  signup('=formula@example.org','live');
  signup('a@example.org','workshops');
  signup('A@example.org','workshops');
  assert.equal(mail.length,1);
  assert.equal(data.Subscribers.length,1);
  confirm();
  signup('a@example.org','live');
  confirm();
  assert.equal(data.Subscribers.length,2);
  signup('b@example.org','workshops');
  confirm();
  signup('c@example.org','workshops');
  data.Pending[1][4] = new Date(0);
  assert.match(confirm(),/expired/);
  const campaign = ['workshops','Registration','Details',new Date(Date.now()+86400000),'Ready'];
  data.Announcements.push(campaign);
  mail.length = 0;
  app.dispatch();
  assert.equal(mail.length,0);
  assert.equal(data.Pending.length,1);
  campaign[3] = new Date(0);
  budget = 0;
  app.dispatch();
  assert.equal(campaign[5],1);
  budget = 10;
  app.dispatch();
  app.dispatch();
  assert.equal(mail.length,1);
  assert.equal(mail[0][0],'b@example.org');
  assert.equal(campaign[6],1);
  assert.equal(campaign[4],'Complete');
  const parameter = {action:'unsubscribe',token:data.Subscribers[2][3]};
  app.doGet({parameter});
  assert.equal(data.Subscribers.length,3);
  post(parameter);
  assert.equal(data.Subscribers.length,2);
  // An opt-out after the audience snapshot must cancel the queued email.
  const live = ['live','Match','Details',new Date(0),'Ready'];
  data.Announcements.push(live);
  budget = 0;
  app.dispatch();
  assert.equal(live[5],1);
  signup('a@example.org','workshops');
  post({action:'unsubscribe', token:data.Subscribers[1][3]});
  assert.equal(data.Pending.length,1);
  budget = 10;
  app.dispatch();
  assert.equal(live[6],0);
  assert.equal(live[4],'Complete');
  assert.equal(data.Queue.at(-1)[2],'Skipped');
  assert.match(data.Statistics[1][1],/COUNTA/);
});

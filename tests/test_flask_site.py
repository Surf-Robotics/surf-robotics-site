import hashlib
import io
import json
import shutil
import tarfile
from pathlib import Path
import pytest
from bs4 import BeautifulSoup
from PIL import Image
from app import create_app, store
from app.db import get_db
from app.migration import import_legacy
from app.backup import create_backup, restore_backup

ROOT=Path(__file__).resolve().parents[1]
LEGACY_DIR=ROOT/'legacy'
PASSWORD='testing-member-password'
ADMIN='testing-administrator-password'


@pytest.fixture
def website(tmp_path):
    source=tmp_path/'source';source.mkdir()
    for name in ('blog_posts.json','robots.json','season_data.json','home_data.json','about_data.json','outreach.html','team.html','AI.html','blog.html','robot.html'):
        shutil.copy2(LEGACY_DIR/name,source/name)
    for name in ('SURF_Logo.png','FIRSTTech_iconHorz_RGB_reverse.png.webp'):
        if (LEGACY_DIR/name).exists(): shutil.copy2(LEGACY_DIR/name,source/name)
    private=source/'.private';private.mkdir()
    accounts=[{'email':email,'email_hash':hashlib.sha256(email.encode()).hexdigest(),'password_hash':hashlib.sha256(PASSWORD.encode()).hexdigest(),'session_version':0} for email in ('attygt520@gmail.com','second@example.com')]
    (private/'member_accounts.json').write_text(json.dumps(accounts))
    (private/'site_secrets.json').write_text(json.dumps({'admin_password_hash':hashlib.sha256(ADMIN.encode()).hexdigest()}))
    (private/'materials_spreadsheet.json').write_text(json.dumps({'rows':[]}))
    app=create_app({'TESTING':True,'DATA_DIR':tmp_path/'data'})
    with app.app_context(): report=import_legacy(source)
    return app,source,report


def csrf(client,path='/team'):
    response=client.get(path)
    soup=BeautifulSoup(response.data,'html.parser')
    return soup.select_one('meta[name="csrf-token"]')['content']


def login(client,email='attygt520@gmail.com'):
    response=client.post('/login',data={'email':email,'password':PASSWORD,'csrf_token':csrf(client)})
    assert response.status_code==302


def post(client,path,data=None,**kwargs):
    data=dict(data or {});data['csrf_token']=csrf(client)
    return client.post(path,data=data,**kwargs)


def png():
    stream=io.BytesIO();Image.new('RGB',(4,4),'blue').save(stream,format='PNG');stream.seek(0);return stream


def form_data(response,action):
    soup=BeautifulSoup(response.data,'html.parser')
    form=soup.find('form',action=action)
    assert form is not None
    values={}
    for item in form.select('input[name],textarea[name],select[name]'):
        if item.get('type') in ('file','submit'): continue
        if item.get('type')=='checkbox' and not item.has_attr('checked'): continue
        if item.name=='textarea': value=item.get_text()
        elif item.name=='select':
            option=item.find('option',selected=True) or item.find('option');value=option.get('value',option.get_text())
        else: value=item.get('value','')
        values[item['name']]=value
    return values


def test_import_idempotency_and_public_routes(website):
    app,source,report=website
    assert report['posts']==20 and report['robots']==5 and report['users']==2
    with app.app_context():
        again=import_legacy(source)
        assert again['already_imported'] and len(store.records('posts'))==20
        assert get_db().execute('PRAGMA foreign_key_check').fetchall()==[]
    client=app.test_client()
    for path in ('/','/about','/about.html','/blog','/blog.html','/robot','/season','/outreach','/AI','/outreach/reach-out','/outreach/join','/outreach/request-address'):
        response=client.get(path)
        assert response.status_code==200,path
        soup=BeautifulSoup(response.data,'html.parser')
        assert len(soup.select('nav.nav'))==1,path
        assert len(soup.select('footer.footer'))==1,path
    for path in ('/data/site.sqlite3','/.private/member_accounts.json','/localhost.py','/app/db.py','/data/secrets.json'):
        assert client.get(path).status_code==404
    assert b'GEMINI_API_KEY' not in client.get('/AI').data


def test_ai_link_is_hidden_from_existing_navigation(website):
    app,_,_=website
    with app.app_context():
        navigation=store.setting('navigation',[])
        navigation.append({'label':'AI','url':'/AI','visible':True})
        store.set_setting('navigation',navigation)
    soup=BeautifulSoup(app.test_client().get('/').data,'html.parser')
    assert not soup.select('.nav-links a[href="/AI"]')


def test_ai_requires_private_gemini_configuration(website,monkeypatch):
    app,_,_=website
    monkeypatch.delenv('GEMINI_API_KEY',raising=False)
    monkeypatch.delenv('GEMINI_MODEL',raising=False)
    client=app.test_client()
    login(client)
    response=client.post('/api/ai',json={'contents':[{'role':'user','parts':[{'text':'Hello'}]}]},
                         headers={'X-CSRF-Token':csrf(client)})
    assert response.status_code==503
    assert response.json=={'error':'Surf AI is not available yet.'}


def test_auth_csrf_and_password_upgrade(website):
    app,_,_=website;client=app.test_client()
    assert client.get('/materials').status_code==302
    assert client.post('/delete-post',data={'id':'anything'}).status_code==400
    login(client)
    for path in ('/team','/team/outreach','/team/outreach/scouting','/blog/edit','/home/edit','/about/edit','/robot/edit','/season/edit','/materials','/materials/request','/outreach-responses','/site-editor','/site-editor/settings','/site-editor/forms','/pages/outreach/edit','/pages/ai/edit','/media-library','/whiteboard'):
        response=client.get(path)
        assert response.status_code==200,path
        soup=BeautifulSoup(response.data,'html.parser')
        assert soup.select_one('nav.nav a.active')['href']=='/team',path
        for form in soup.select('form[method="post"]'):
            assert form.find('input',attrs={'name':'csrf_token'}),path
    with app.app_context():
        assert store.accounts()[0]['password_hash'].startswith('scrypt:')


def test_all_enabled_members_can_manage_blog_comments_and_view_activity(website):
    app,_,_=website
    member=app.test_client();login(member,'second@example.com')
    with app.app_context():
        post_id=get_db().execute("SELECT id FROM posts WHERE status='published' ORDER BY id LIMIT 1").fetchone()[0]
        post_ids=[row['id'] for row in get_db().execute("SELECT id FROM posts WHERE status='published' ORDER BY position,id")]
        post_offset=post_ids.index(post_id)
        get_db().execute(
            'INSERT INTO blog_comments(id,post_id,display_name,body,created_at,status) VALUES(?,?,?,?,?,?)',
            ('test-comment',post_id,'Visitor','A team reply would be helpful.','2026-11-27T20:00:00+00:00','approved'),
        )
    response=member.get('/blog/edit')
    assert response.status_code==200
    assert b'action="/publish"' in response.data
    assert b'name="media" type="file"' in response.data
    assert b'action="/manage-blog-comment"' in response.data
    assert b'/blog/comment/delete?id=test-comment' in response.data
    assert member.get('/member-activity').status_code==200
    assert post(member,'/manage-blog-comment',{'id':'test-comment','action':'reply','reply':'Thanks for reaching out!'}).status_code==302
    with app.app_context():
        reply_id=get_db().execute('SELECT id FROM blog_comment_replies WHERE comment_id=?',('test-comment',)).fetchone()[0]
    assert post(member,'/manage-blog-comment',{'id':'test-comment','reply_id':reply_id,'action':'edit_reply','reply':'Thanks for reaching out. We will follow up soon!'}).status_code==302
    assert member.get('/blog/comment/delete?id=test-comment').status_code==200
    visitor=app.test_client()
    denied=post(visitor,'/manage-blog-comment',{'id':'test-comment','action':'delete'})
    assert denied.status_code==302 and denied.location.endswith('/team')
    denied=visitor.get('/blog/comment/delete?id=test-comment')
    assert denied.status_code==302 and denied.location.endswith('/team')
    denied=visitor.get('/member-activity')
    assert denied.status_code==302 and denied.location.endswith('/team')
    with app.app_context():
        reply=get_db().execute('SELECT body,created_by,updated_at FROM blog_comment_replies WHERE comment_id=?',('test-comment',)).fetchone()
        assert reply['body']=='Thanks for reaching out. We will follow up soon!'
        assert reply['created_by']=='second@example.com'
        assert reply['updated_at']
        assert get_db().execute('SELECT 1 FROM blog_comments WHERE id=?',('test-comment',)).fetchone()
    public_reply=app.test_client().get(f'/api/blog/posts?offset={post_offset}')
    assert b'Edited ' in public_reply.data
    assert b'Thanks for reaching out. We will follow up soon!' in public_reply.data

    teammate=app.test_client();login(teammate)
    assert teammate.get('/member-activity').status_code==200
    assert b'second@example.com' in teammate.get('/member-activity').data
    assert b'Thanks for reaching out!' in teammate.get('/member-activity').data
    assert b'Edited reply to Visitor: Thanks for reaching out. We will follow up soon!' in teammate.get('/member-activity').data
    assert b'/blog/comment/delete?id=test-comment' in teammate.get('/blog/edit').data
    assert post(teammate,'/manage-blog-comment',{'id':'test-comment','reply_id':reply_id,'action':'edit_reply','reply':'Final team response.'}).status_code==302
    with app.app_context():
        reply=get_db().execute('SELECT body,created_by FROM blog_comment_replies WHERE id=?',(reply_id,)).fetchone()
        assert tuple(reply)==('Final team response.','second@example.com')
    assert post(member,'/manage-blog-comment',{'id':'test-comment','action':'delete'}).status_code==302
    with app.app_context():
        assert not get_db().execute('SELECT 1 FROM blog_comments WHERE id=?',('test-comment',)).fetchone()


def test_shared_team_todo_list_for_all_members(website):
    app,_,_=website
    assert app.test_client().get('/team-todo').status_code==302
    basic=app.test_client();login(basic,'second@example.com')
    editor=app.test_client();login(editor)
    for client in (basic,editor):
        response=client.get('/team')
        assert b'href="/team-todo"' in response.data
        assert client.get('/team-todo').status_code==200

    assert post(basic,'/team-todo/add',{'task':'Prepare the robot for inspection'}).status_code==302
    with app.app_context():
        task=get_db().execute('SELECT * FROM team_todos').fetchone()
        assert task['task']=='Prepare the robot for inspection'
        assert task['created_by']=='second@example.com'
        ident=task['id']
    assert b'Prepare the robot for inspection' in editor.get('/team-todo').data
    assert post(editor,'/team-todo/toggle',{'id':ident}).status_code==302
    with app.app_context():
        task=get_db().execute('SELECT completed,completed_by,completed_at FROM team_todos WHERE id=?',(ident,)).fetchone()
        assert task['completed']==1 and task['completed_by']=='attygt520@gmail.com' and task['completed_at']
    assert b'Completed by attygt520@gmail.com' in basic.get('/team-todo').data
    activity_page=editor.get('/member-activity').data
    assert b'Added a team to-do item' in activity_page
    assert b'Completed a team to-do item' in activity_page
    assert post(basic,'/team-todo/toggle',{'id':ident}).status_code==302
    with app.app_context():
        task=get_db().execute('SELECT completed,completed_by,completed_at FROM team_todos WHERE id=?',(ident,)).fetchone()
        assert task['completed']==0 and task['completed_by'] is None and task['completed_at'] is None


def test_post_draft_media_publication_and_range(website):
    app,_,_=website;client=app.test_client();login(client)
    fields={'title':'DraftOnlyTitle','category':'Team News','excerpt':'Summary','body':'Body','date':'2026-11-21','intent':'draft','media':(png(),'photo.png')}
    response=post(client,'/publish',fields,content_type='multipart/form-data');assert response.status_code==302
    with app.app_context():
        draft=store.records('posts')[0];url=draft['media'][0]['url'];ident=draft['id']
    assert b'DraftOnlyTitle' not in app.test_client().get('/blog').data
    assert app.test_client().get(url).status_code==404
    assert client.get(url).status_code==200
    fields.pop('media');fields.update(id=ident,intent='publish')
    assert post(client,'/publish',fields).status_code==302
    public=app.test_client();assert b'DraftOnlyTitle' in public.get('/blog').data
    assert public.get(url,headers={'Range':'bytes=0-7'}).status_code==206
    assert post(client,'/media-library/delete',{'id':url.split('/')[-1]}).status_code==400
    assert post(client,'/delete-post',{'id':ident}).status_code==302
    assert post(client,'/media-library/delete',{'id':url.split('/')[-1]}).status_code==302
    assert client.get(url).status_code==404


def test_page_draft_publish_and_navigation(website):
    app,_,_=website;client=app.test_client();login(client)
    fields={'title':'New Outreach Heading','intro':'New introduction','intent':'draft','block__0__title':'Community','block__0__body':'<p>Welcome</p><script>bad()</script>'}
    assert post(client,'/pages/outreach/edit',fields).status_code==302
    assert b'New Outreach Heading' not in app.test_client().get('/outreach').data
    assert b'New Outreach Heading' in client.get('/preview/outreach').data
    fields['intent']='publish';assert post(client,'/pages/outreach/edit',fields).status_code==302
    response=app.test_client().get('/outreach');assert b'New Outreach Heading' in response.data and b'bad()' not in response.data
    fields={'nav__0__label':'Home label','nav__0__url':'/','nav__0__visible':'1','nav__1__label':'Members Only','nav__1__url':'/team','nav__1__visible':'1','footer_brand':'Surf test'}
    assert post(client,'/site-editor/settings',fields).status_code==302
    for path in ('/','/about','/blog','/robot','/season','/outreach','/AI'):
        response=app.test_client().get(path);assert b'Home label' in response.data and b'Surf test' in response.data


def test_home_about_robot_and_season_editors(website):
    app,_,_=website;client=app.test_client();login(client)
    for slug in ('home','about'):
        action='/save-'+slug
        values=form_data(client.get('/'+slug+'/edit'),action)
        values['hero_title']='Changed '+slug
        assert client.post(action,data=values).status_code==302
        assert ('Changed '+slug).encode() in client.get('/' if slug=='home' else '/about').data
    assert post(client,'/save-robot',{'title':'New robot','description':'Description'}).status_code==302
    assert b'New robot' in client.get('/robot').data
    with app.app_context(): old=store.setting('active_season')
    response=post(client,'/seasons/manage',{'action':'create','label':'2027-28'})
    assert response.status_code==302
    ident=response.location.split('season_id=')[1]
    editor=client.get(response.location);values=form_data(editor,'/save-season')
    values['hero_title']='Next year'
    assert client.post('/save-season',data=values).status_code==302
    assert post(client,'/seasons/manage',{'action':'activate','id':ident}).status_code==302
    assert b'Next year' in client.get('/season').data
    assert client.get('/season?season='+old).status_code==200


def test_materials_outreach_and_account_revocation(website):
    app,_,_=website;client=app.test_client();login(client)
    fields={'name':'Test Member','email':'attygt520@gmail.com','vendor':'Test vendor','link':'https://example.com/item','quantity':'2','urgency':'Urgent','usage':'Robot'}
    assert post(client,'/submit-material',fields).status_code==302
    with app.app_context(): row=store.records('materials')[0];assert row['ordered']=='No'
    assert post(client,'/update-material-status',{'id':row['id'],'ordered':'Declined'}).status_code==302
    assert b'materials-status-badge declined' in client.get('/materials').data
    public=app.test_client();token=csrf(public,'/outreach/reach-out')
    response=public.post('/submit-outreach',data={'csrf_token':token,'kind':'reach-out','email':'contact@example.com','purpose':'Question','message':'Hello'})
    assert response.status_code==302
    with app.app_context(): response_id=store.records('outreach_responses')[0]['id']
    assert post(client,'/delete-outreach-response',{'id':response_id}).status_code==302
    admin=app.test_client()
    assert post(admin,'/admin-password-setter',{'action':'admin_login','admin_password':ADMIN}).status_code==302
    member_hash=hashlib.sha256(b'attygt520@gmail.com').hexdigest()
    assert post(admin,'/admin-password-setter',{'action':'remove_password','account_id':member_hash}).status_code==400
    assert client.get('/materials').status_code==200
    assert b'nav-logo' not in admin.get('/admin-password-setter').data


def test_blog_pages_search_and_later_comment_forms(website):
    app,_,_=website
    posts=[{'id':f'post{i:02}', 'title':f'Update {i}', 'category':'Software' if i == 12 else 'Hardware',
            'date':f'2026-11-{i+1:02}', 'excerpt':'Summary',
            'body':'A résumé of the old robot' if i == 12 else 'Build notes',
            'status':'published'} for i in range(14)]
    posts.append({'id':'private', 'title':'Private secret', 'category':'Software', 'date':'2026-11-30',
                  'excerpt':'Hidden', 'body':'Hidden', 'status':'draft'})
    with app.app_context():
        store.save_records('posts',posts)
        get_db().execute('INSERT INTO blog_comments(id,post_id,display_name,body,created_at,status) VALUES(?,?,?,?,?,?)',
                         ('later-comment','post12','Visitor','Later comment','2026-11-29T00:00:00Z','approved'))
    client=app.test_client()
    initial=BeautifulSoup(client.get('/blog').data,'html.parser')
    assert len(initial.select('.blog-card'))==6
    assert 'Update 12' not in initial.get_text()
    assert initial.select_one('#blog-load-more')['href'].startswith('/blog?')
    ids=[node['id'] for node in initial.select('.blog-card h3')]
    for offset in (6,12):
        response=client.get(f'/api/blog/posts?offset={offset}')
        assert response.headers['X-Total-Count']=='14'
        fragment=BeautifulSoup(response.data,'html.parser')
        ids.extend(node['id'] for node in fragment.select('.blog-card h3'))
        assert all(form.select_one('[name=csrf_token]') for form in fragment.select('.blog-comment-form'))
        if offset==12:
            assert b'Later comment' in response.data
            assert response.headers['X-Next-Offset']==''
    assert len(ids)==len(set(ids))==14
    result=client.get('/api/blog/posts?q=R%C3%89SUM%C3%89&topic=software&date_mode=range&from=2026-11-10&to=2026-11-20')
    assert result.headers['X-Total-Count']=='1'
    assert b'Update 12' in result.data and b'Private secret' not in result.data
    assert client.get('/api/blog/posts?date_mode=range&from=2026-12-01&to=2026-11-01').headers['X-Total-Count']=='0'
    fallback=BeautifulSoup(client.get('/blog?offset=6').data,'html.parser')
    assert fallback.select_one('.blog-card h3')['id']==ids[6]


def test_materials_pages_search_permissions_and_editing(website):
    app,_,_=website
    rows=[{'id':f'request{i:02}', 'created_at':f'2026-10-{i//24+1:02}T{i%24:02}:00:00Z',
           'email':'member@example.com', 'name':f'Member {i}',
           'vendor':'Rare Vendor' if i==0 else 'Parts Store', 'link':'https://example.com/part',
           'specifications':'', 'quantity':str(i+1), 'urgency':'Not Urgent', 'usage':'Robot',
           'comments':'', 'ordered':'Declined' if i==0 else 'No'} for i in range(70)]
    with app.app_context(): store.save_records('materials',rows)
    public=app.test_client()
    assert public.get('/api/materials/requests').status_code==401
    member=app.test_client();login(member)
    initial=BeautifulSoup(member.get('/materials').data,'html.parser')
    assert len(initial.select('#materials-rows tr[data-id]'))==30
    assert initial.select_one('#materials-visible-count').get_text()=='70'
    assert initial.select_one('#materials-load-more')['href'].startswith('/materials?')
    ids=[row['data-id'] for row in initial.select('#materials-rows tr[data-id]')]
    for offset in (30,60):
        response=member.get(f'/api/materials/requests?offset={offset}')
        assert response.headers['X-Total-Count']=='70'
        fragment=BeautifulSoup(response.data,'html.parser')
        ids.extend(row['data-id'] for row in fragment.select('tr[data-id]'))
        assert all(form.select_one('[name=csrf_token]') for form in fragment.select('form[method=post]'))
    assert len(ids)==len(set(ids))==70 and ids[-1]=='request00'
    result=member.get('/api/materials/requests?q=rare%20vendor&status_filter=declined')
    assert result.headers['X-Total-Count']=='1' and b'request00' in result.data
    token=csrf(member)
    update=member.post('/api/materials/cell',json={'id':'request00','field':'quantity','value':'42'},
                       headers={'X-CSRF-Token':token})
    assert update.status_code==200
    assert b'data-value="42"' in member.get('/api/materials/requests?q=rare%20vendor').data
    fallback=BeautifulSoup(member.get('/materials?offset=30').data,'html.parser')
    assert fallback.select_one('#materials-rows tr[data-id]')['data-id']==ids[30]


def test_whiteboards_isolation_and_conflicts(website):
    app,_,_=website;first=app.test_client();second=app.test_client();login(first);login(second,'second@example.com')
    board={'version':1,'width':1600,'height':1000,'objects':[{'id':'text1','type':'text','color':'#123456','text':'My drawing','x':1,'y':2,'fontSize':20,'font':'sans','bold':False}]}
    headers={'X-CSRF-Token':csrf(first)}
    assert first.put('/api/whiteboard',json={'revision':0,'board':board},headers=headers).status_code==200
    assert first.put('/api/whiteboard',json={'revision':0,'board':board},headers=headers).status_code==409
    assert second.get('/api/whiteboard').json['board']['objects']==[]
    assert first.get('/api/whiteboard').json['board']['objects'][0]['text']=='My drawing'


def test_consistent_backup_restore_and_restart(website,tmp_path):
    app,_,_=website;client=app.test_client();login(client)
    assert post(client,'/media-library',{'media':(png(),'backup.png')},content_type='multipart/form-data').status_code==302
    archive=create_backup(app.config['DATA_DIR'],tmp_path/'backup.tar.gz')
    restored=restore_backup(archive,tmp_path/'restored')
    with pytest.raises(ValueError): restore_backup(archive,app.config['DATA_DIR'])
    restored_app=create_app({'TESTING':True,'DATA_DIR':restored})
    with restored_app.app_context():
        assert len(store.records('posts'))==20
        assert get_db().execute('PRAGMA integrity_check').fetchone()[0]=='ok'
        for row in get_db().execute('SELECT path FROM assets'): assert (restored/row[0]).is_file()
    assert restored_app.test_client().get('/blog').status_code==200
    unsafe=tmp_path/'unsafe.tar.gz'
    with tarfile.open(unsafe,'w:gz') as tar:
        info=tarfile.TarInfo('data/../../escape');info.size=1;tar.addfile(info,io.BytesIO(b'x'))
    with pytest.raises(ValueError): restore_backup(unsafe,tmp_path/'unsafe-destination')


def test_published_post_keeps_its_public_version_until_republished(website):
    app,_,_=website;client=app.test_client();login(client)
    fields={'title':'First public version','category':'Team News','excerpt':'Summary','body':'Public body','date':'2026-11-21'}
    assert post(client,'/publish',fields).status_code==302
    with app.app_context(): ident=store.records('posts')[0]['id']
    fields.update(id=ident,title='Private edited version',body='Private draft body',intent='draft',media=(png(),'private-draft.png'))
    assert post(client,'/publish',fields,content_type='multipart/form-data').status_code==302
    with app.app_context():
        private=store.record('posts',ident);url=private['media'][0]['url']
    public=app.test_client()
    assert b'First public version' in public.get('/blog').data
    assert b'Private edited version' not in public.get('/blog').data
    assert public.get(url).status_code==404
    assert b'Private edited version' in client.get('/blog/edit?edit='+ident).data
    fields.pop('media');fields['intent']='publish'
    assert post(client,'/publish',fields).status_code==302
    assert b'Private edited version' in public.get('/blog').data
    assert b'First public version' not in public.get('/blog').data
    assert public.get(url).status_code==200


def test_page_and_season_drafts_preserve_published_content(website):
    app,_,_=website;client=app.test_client();login(client)
    values=form_data(client.get('/home/edit'),'/save-home')
    with app.app_context(): original=store.page('home',False)['hero_title']
    values.update(hero_title='Home draft heading',intent='draft')
    assert client.post('/save-home',data=values).status_code==302
    assert b'Home draft heading' not in app.test_client().get('/').data
    assert b'Home draft heading' in client.get('/preview/home').data
    with app.app_context(): assert store.page('home',False)['hero_title']==original
    values['intent']='publish';assert client.post('/save-home',data=values).status_code==302
    assert b'Home draft heading' in app.test_client().get('/').data
    values=form_data(client.get('/season/edit'),'/save-season')
    values.update(hero_title='Season draft heading',intent='draft')
    assert client.post('/save-season',data=values).status_code==302
    assert b'Season draft heading' not in app.test_client().get('/season').data
    assert b'Season draft heading' in client.get('/preview/season?season_id='+values['season_id']).data


def test_failed_upload_rolls_back_assets_and_login_survives_restart(website):
    app,_,_=website;client=app.test_client();login(client)
    directory=app.config['DATA_DIR']
    with app.app_context(): count=get_db().execute('SELECT COUNT(*) FROM assets').fetchone()[0]
    response=post(client,'/media-library',{'media':[(png(),'valid.png'),(io.BytesIO(b'not a real image'),'invalid.png')]},content_type='multipart/form-data')
    assert response.status_code==400
    with app.app_context(): assert get_db().execute('SELECT COUNT(*) FROM assets').fetchone()[0]==count
    assert not list((directory/'assets').glob('*.part'))
    with app.app_context(): assert sum(1 for path in (directory/'assets').rglob('*') if path.is_file())==count
    cookie=client.get_cookie('surf_session')
    restarted=create_app({'TESTING':True,'DATA_DIR':directory})
    new_client=restarted.test_client();new_client.set_cookie('surf_session',cookie.value)
    assert b'Website pages and media' in new_client.get('/team').data


def test_backup_detects_tampering(website,tmp_path):
    app,_,_=website
    archive=create_backup(app.config['DATA_DIR'],tmp_path/'good.tar.gz')
    bad=tmp_path/'bad.tar.gz'
    with tarfile.open(archive,'r:gz') as source,tarfile.open(bad,'w:gz') as target:
        for member in source.getmembers():
            if member.isfile():
                data=source.extractfile(member).read()
                if member.name=='data/secrets.json':
                    data=json.dumps({'session_secret':'changed'+('x'*40)}).encode()
                    member.size=len(data)
                target.addfile(member,io.BytesIO(data))
            else: target.addfile(member)
    with pytest.raises(ValueError,match='checksums'):
        restore_backup(bad,tmp_path/'tampered')
    assert not (tmp_path/'tampered').exists()


def test_member_page_media_stays_private_until_used_on_a_public_page(website):
    app,_,_=website;client=app.test_client();login(client)
    assert post(client,'/media-library',{'media':(png(),'members-photo.png')},content_type='multipart/form-data').status_code==302
    with app.app_context(): ident=get_db().execute("SELECT id FROM assets WHERE name='members-photo.png'").fetchone()[0]
    fields={'title':'Member space','block__0__title':'Team photo','block__0__body':'Members photo','block__0__asset':ident,'intent':'publish'}
    assert post(client,'/pages/team/edit',fields).status_code==302
    assert client.get('/media/'+ident).status_code==200
    public=app.test_client();assert public.get('/media/'+ident).status_code==404
    fields.update(title='Outreach photo')
    assert post(client,'/pages/outreach/edit',fields).status_code==302
    assert public.get('/media/'+ident).status_code==200

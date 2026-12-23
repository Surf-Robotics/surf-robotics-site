"""Private, per-member whiteboard documents with conflict detection."""
import json
import math
import re
from flask import Blueprint, abort, g, render_template, request
from .auth import member_required
from .db import get_db

bp=Blueprint('whiteboard',__name__)
SHAPES={'rectangle','square','ellipse','circle','triangle','diamond','line','arrow','star'}


def validate_board(board):
    def number(value): return type(value) in (int,float) and math.isfinite(value) and abs(value)<=100000
    def color(value): return isinstance(value,str) and bool(re.fullmatch(r'#[a-fA-F0-9]{6}',value))
    if not isinstance(board,dict) or board.get('version')!=1 or board.get('width')!=1600 or board.get('height')!=1000:
        raise ValueError('Choose a supported SURF whiteboard file.')
    objects=board.get('objects')
    if not isinstance(objects,list) or len(objects)>3000: raise ValueError('This board contains too many objects.')
    output=[]
    points=0
    for obj in objects:
        if not isinstance(obj,dict) or not color(obj.get('color')): raise ValueError('Invalid drawing color.')
        base={key:obj.get(key) for key in ('id','type','color')}
        if not isinstance(base['id'],str) or len(base['id'])>100: raise ValueError('Invalid drawing object.')
        if base['type']=='text':
            if not all(number(obj.get(key)) for key in ('x','y','fontSize')) or not 8<=obj['fontSize']<=240 or obj.get('font') not in {'sans','serif','mono'} or not isinstance(obj.get('bold'),bool) or not isinstance(obj.get('text'),str) or len(obj['text'])>10000: raise ValueError('Invalid text object.')
            base.update({key:obj[key] for key in ('x','y','fontSize','font','bold','text')})
        else:
            if not number(obj.get('width')) or not .25<=obj['width']<=200: raise ValueError('Invalid line width.')
            base['width']=obj['width']
            if base['type']=='pen':
                stroke=obj.get('points')
                if not isinstance(stroke,list) or not stroke: raise ValueError('Invalid pen stroke.')
                points+=len(stroke)
                if points>150000 or any(not isinstance(p,dict) or not number(p.get('x')) or not number(p.get('y')) for p in stroke): raise ValueError('This drawing has too many points or invalid coordinates.')
                base['points']=[{'x':p['x'],'y':p['y']} for p in stroke]
            else:
                if base['type'] not in SHAPES or not all(number(obj.get(key)) for key in ('x1','y1','x2','y2')) or (obj.get('fill') is not None and not color(obj['fill'])): raise ValueError('Invalid drawing shape.')
                base.update({key:obj.get(key) for key in ('x1','y1','x2','y2','fill')})
        output.append(base)
    return output


@bp.get('/whiteboard')
@bp.get('/whiteboard.html')
@member_required
def whiteboard(): return render_template('whiteboard.html')


@bp.route('/api/whiteboard',methods=['GET','PUT'])
@member_required
def board_data():
    connection=get_db()
    row=connection.execute('SELECT * FROM whiteboards WHERE user_id=?',(g.user['id'],)).fetchone()
    if request.method=='GET':
        return {'exists':row is not None,'revision':row['version'] if row else 0,'board':{'version':1,'width':1600,'height':1000,'objects':json.loads(row['objects']) if row else []}}
    if request.content_length and request.content_length>5*1024*1024: abort(413)
    data=request.get_json(silent=True)
    if not isinstance(data,dict): abort(400)
    expected=row['version'] if row else 0
    if type(data.get('revision')) is not int or data['revision']!=expected:
        return {'error':'This board was changed in another tab. Save a file copy, then reload before editing.'},409
    objects=validate_board(data.get('board'))
    connection.execute('INSERT INTO whiteboards(user_id,objects,version) VALUES(?,?,?) ON CONFLICT(user_id) DO UPDATE SET objects=excluded.objects,version=excluded.version,updated_at=CURRENT_TIMESTAMP',(g.user['id'],json.dumps(objects),expected+1))
    return {'revision':expected+1}

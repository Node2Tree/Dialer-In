import hashlib
import json
import queue
import threading
import time
import math
import uuid

from core import ACTIVE, STATUS, now, parse_recipe
from learning import TASTES, DIMS, VERSION, Learner, recommend


class TerminalService:
    def __init__(self, store, runner, address):
        self.store, self.runner, self.address = store, runner, address
        self.store.db.execute('CREATE TABLE IF NOT EXISTS terminal_requests(id TEXT PRIMARY KEY, digest TEXT NOT NULL, response TEXT NOT NULL, at TEXT NOT NULL)')
        self.store.db.commit()

    def brew(self, id):
        b=self.store.one('brews',id)
        r=parse_recipe(b['recipe_yaml'])
        return {'id':id,'number':self.store.brew_number(id),'user_id':b['user_id'],'bean_id':b['bean_id'],
                'sensory_only':self.store.is_anonymous(b['user_id']),'bean':b['bean_name'],'mode':b['mode'],'status':b['status'],'status_text':STATUS[b['status']],
                'dose':r.dose_g,'grind':r.grind,'water':r.total_water_ml,'temp':r.pours[0].temp_c}

    def handle(self, request):
        id=request.get('id')
        if not isinstance(id,str) or not 1<=len(id)<=96:
            return {'id':id,'ok':False,'error':'请求编号无效'}
        digest=hashlib.sha256(json.dumps(request,sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        writes=request.get('op') in ('recommend','configure','confirm','feedback','cancel')
        old=self.store.rows('SELECT * FROM terminal_requests WHERE id=?',(id,)) if writes else []
        if old:
            if old[0]['digest']!=digest:
                return {'id':id,'ok':False,'error':'请求编号冲突'}
            return json.loads(old[0]['response'])
        try:
            data=self.dispatch(request)
            result={'v':1,'id':id,'ok':True,'data':data}
            if writes:
                with self.store.db:
                    self.store.db.execute('INSERT INTO terminal_requests VALUES(?,?,?,?)',(id,digest,json.dumps(result,ensure_ascii=False),now()))
            return result
        except (ValueError,KeyError,TypeError) as exc:
            return {'v':1,'id':id,'ok':False,'error':str(exc)}

    def model(self,bean_id):
        self.store.one('beans',bean_id)
        sources=[self.store.rows('SELECT recipe_yaml FROM learning_baselines WHERE bean_id=?',(bean_id,)),
                 self.store.rows("SELECT recipe_yaml FROM brews WHERE bean_id=? AND status='completed' AND source!='模拟' ORDER BY rowid LIMIT 1",(bean_id,)),
                 self.store.rows('SELECT yaml AS recipe_yaml FROM recipes ORDER BY locked DESC,updated_at DESC LIMIT 1')]
        baseline=next((rows[0]['recipe_yaml'] for rows in sources if rows),None)
        if baseline is None:raise ValueError('缺少基准配方')
        return Learner(self.store,bean_id,baseline)

    def options(self,model):
        original=[p.agitation for p in model.base.pours]
        result=[]
        for text in model.texts:
            r=parse_recipe(text)
            if [p.agitation for p in r.pours]!=original:continue
            result.append((text,{'grind':r.grind,'ratio':r.total_water_ml/r.dose_g,'temp':r.pours[0].temp_c,'dose':r.dose_g,'water':r.total_water_ml}))
        return result

    def dispatch(self,q):
        op=q.get('op')
        if op=='hello':
            active=self.store.rows('SELECT id FROM brews WHERE status IN (?,?,?,?,?,?) ORDER BY rowid DESC LIMIT 1',ACTIVE)
            return {'users':[{**u,'anonymous':self.store.is_anonymous(u['id'])} for u in self.store.rows('SELECT id,name FROM users ORDER BY name LIMIT 64')],
                    'beans':self.store.rows('SELECT id,name FROM beans ORDER BY is_default DESC,name LIMIT 64'),
                    'tastes':list(TASTES),'active':self.brew(active[0]['id']) if active else None}
        if op in ('context','configure'):
            self.store.one('users',q['user_id'])
            model=self.model(q['bean_id']);options=self.options(model)
            if op=='context':
                targets,weights,_=model.preference(q['user_id'])
                known=[w>p+1e-8 for w,p in zip(weights,(0,0,0,.1))]
                taste = q.get('taste', '默认')
                chosen = model.choose(q['user_id'], '口味', taste)
                prediction = model.predict(chosen)
                adjustments, _ = model.personal_feedback(q['user_id'])
                return {'targets':[t if k else None for t,k in zip(targets,known)],
                        'prediction':[prediction[d]['mean'] for d in DIMS],
                        'adjustments':model.adjustment_summary(adjustments),
                        'candidates':[r for _,r in options],
                        'selected':next((i for i,(t,_) in enumerate(options) if model.key(t)==model.key(model.baseline)),0)}
            if q['mode']!='鉴定':raise ValueError('仅鉴赏模式可编辑配方')
            params=q['parameters']
            if set(params)!={'grind','ratio','temp'} or any(type(v) not in (int,float) or not math.isfinite(v) for v in params.values()):raise ValueError('配方参数无效')
            text=next((text for text,r in options if all(abs(r[k]-v)<1e-8 for k,v in params.items())),None)
            if text is None:raise ValueError('参数组合不在已验证范围内')
            r=parse_recipe(text);id=uuid.uuid4().hex
            recipe_id=self.store.rows('SELECT id FROM recipes ORDER BY locked DESC,updated_at DESC LIMIT 1')[0]['id']
            metadata={'version':VERSION,'kind':'manual_identification','prediction':model.predict(text),'baseline':model.baseline}
            with self.store.db:
                self.store.db.execute('INSERT OR IGNORE INTO learning_baselines VALUES(?,?)',(q['bean_id'],model.baseline))
                self.store.db.execute('INSERT INTO recommendations VALUES(?,?,?,?,?,?,?,?,NULL)',(id,q['user_id'],q['bean_id'],'鉴定',recipe_id,text,json.dumps(metadata,ensure_ascii=False),now()))
            return {'id':id,'dose':r.dose_g,'grind':r.grind,'water':r.total_water_ml,'temp':r.pours[0].temp_c,'taste_applied':False}
        if op=='recommend':
            rows=self.store.rows('SELECT id FROM recipes ORDER BY locked DESC,updated_at DESC LIMIT 1')
            if not rows:
                raise ValueError('缺少基准配方')
            rec=recommend(self.store,rows[0]['id'],q['user_id'],q['bean_id'],q['mode'],q.get('taste','默认'))
            r=parse_recipe(rec['recipe_yaml'])
            return {'id':rec['id'],'dose':r.dose_g,'grind':r.grind,'water':r.total_water_ml,'temp':r.pours[0].temp_c,'taste_applied':rec['taste_applied']}
        if op=='confirm':
            if q.get('confirmed') is not True:
                raise ValueError('需要确认配方')
            rows=self.store.rows('SELECT * FROM recommendations WHERE id=?',(q['recommendation_id'],))
            if not rows:
                raise ValueError('推荐不存在，请重新生成')
            rec=rows[0]
            if (rec['user_id'],rec['bean_id'],rec['mode'])!=(q['user_id'],q['bean_id'],q['mode']):
                raise ValueError('推荐会话不匹配')
            if rec['brew_id']:
                return self.brew(rec['brew_id'])
            if self.runner.busy or self.store.rows('SELECT id FROM brews WHERE status IN (?,?,?,?,?,?)',ACTIVE):
                raise ValueError('已有冲煮任务')
            address=self.address().strip().split(' ',1)[0]
            if not address:
                raise ValueError('请在电脑选择咖啡机')
            id=self.store.create_brew(rec['recipe_id'],q['user_id'],q['bean_id'],q['mode'],'BLE',rec['id'])
            try:
                self.runner.begin(id,'BLE',address,self.store.one('brews',id)['recipe_yaml'])
            except Exception as exc:
                self.store.status(id,'error',str(exc))
                raise ValueError(str(exc)) from exc
            return self.brew(id)
        if op=='state':
            id=q['brew_id']
            b=self.brew(id)
            since=q.get('since',0)
            if type(since) is not int or since<0:
                raise ValueError('遥测游标无效')
            rows=self.store.rows('SELECT id,elapsed,water_g,coffee_g FROM telemetry WHERE brew_id=? AND id>? ORDER BY id LIMIT 48',(id,since))
            b['samples']=rows
            return b
        if op=='history':
            self.store.one('users',q['user_id'])
            rows=self.store.rows('SELECT id FROM brews WHERE user_id=? OR id IN (SELECT brew_id FROM feedback WHERE user_id=?) ORDER BY rowid DESC LIMIT 24',(q['user_id'],q['user_id']))
            return [self.brew(b['id']) for b in rows]
        if op=='observations':
            self.store.one('users',q['user_id'])
            self.store.one('brews',q['brew_id'])
            return [{'id':r['observation_id'],'at':r['observed_at'],'scores':[r[k] for k in ('acid','bitter','strength','astringent','liking')],'directions':json.loads(r['adjustments'])} for r in self.store.observations(q['brew_id'],q['user_id'])]
        if op=='feedback':
            b=self.store.one('brews',q['brew_id'])
            self.store.add_feedback(q['brew_id'],q['user_id'],b['mode'],q['scores'],q.get('directions',{}),q['observation_id'])
            return {'saved':True}
        if op=='cancel':
            b=self.store.one('brews',q['brew_id'])
            if b['status'] not in ACTIVE:
                return self.brew(b['id'])
            if not self.runner.busy or self.runner.brew_id!=b['id']:
                raise ValueError('任务未在运行，请检查机器')
            self.runner.cancel.set()
            return {'requested':True}
        raise ValueError('未知操作')


class SerialBridge:
    def __init__(self, port, inbox):
        self.port,self.inbox=port,inbox
        self.outbox=queue.Queue(maxsize=128)
        self.stop=threading.Event()
        self.connected=False
        self.thread=threading.Thread(target=self.run,daemon=True)
        self.thread.start()

    def send(self,response):
        try:
            self.outbox.put_nowait(response)
        except queue.Full:
            pass

    def run(self):
        import serial
        while not self.stop.is_set():
            try:
                with serial.Serial(port=None,baudrate=115200,timeout=.05,write_timeout=1) as stream:
                    stream.dtr=False
                    stream.rts=False
                    stream.port=self.port
                    stream.open()
                    last_seen=0
                    buffer=bytearray()
                    while not self.stop.is_set():
                        chunk=stream.read(2048)
                        buffer.extend(chunk)
                        if len(buffer)>32768:
                            buffer.clear()
                        while b'\n' in buffer:
                            line,_,buffer=buffer.partition(b'\n')
                            try:
                                q=json.loads(line)
                                if isinstance(q,dict) and q.get('v')==1 and isinstance(q.get('op'),str):
                                    last_seen=time.monotonic()
                                    self.inbox.put(('terminal_request',q,self))
                            except (ValueError,UnicodeError):
                                pass
                        while not self.outbox.empty():
                            response=self.outbox.get_nowait()
                            stream.write(json.dumps(response,ensure_ascii=False,separators=(',',':')).encode()+b'\n')
                        self.connected=bool(last_seen and time.monotonic()-last_seen<5)
            except (serial.SerialException,OSError):
                self.connected=False
                self.stop.wait(1)
            finally:
                self.connected=False

    def close(self):
        self.stop.set()
        self.thread.join(2)

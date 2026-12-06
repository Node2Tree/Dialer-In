import json
import math
import sqlite3
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import yaml
from xbloom_ble.recipe import Recipe
from xbloom_ble.protocol import build_load_frames

ROOT = Path(__file__).resolve().parents[1]
STATUS = {
    'created': '已创建', 'connecting': '连接中', 'loading': '下发中',
    'waiting': '等待机器确认', 'brewing': '冲煮中', 'completed': '完成',
    'cancel_requested': '取消待确认', 'cancelled': '已取消', 'error': '错误',
    'unknown': '结果未知', 'manual': '手动待记录',
}
ACTIVE = ('created', 'connecting', 'loading', 'waiting', 'brewing', 'cancel_requested')
MODES = ('鉴定', '口味')
SOURCES = ('BLE', '手动', '模拟')
ANONYMOUS = '__anonymous__'


def now():
    return datetime.now(timezone.utc).isoformat(timespec='seconds')


class StrictLoader(yaml.SafeLoader):
    pass


def mapping(loader, node, deep=False):
    result = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if key in result:
            raise ValueError(f'重复字段：{key}')
        result[key] = loader.construct_object(value_node, deep=deep)
    return result


StrictLoader.add_constructor(yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG, mapping)


def parse_recipe(text):
    data = yaml.load(text, Loader=StrictLoader)
    if not isinstance(data, dict):
        raise ValueError('配方必须为 YAML 映射')
    allowed = {'name', 'dose_g', 'grind', 'stage_temps', 'ratio', 'pours',
               'dripper', 'kind', 'water_ml', 'hot_water_ml', 'ice_g', 'time', 'note'}
    extra = set(data) - allowed
    if extra:
        raise ValueError(f'未知字段：{extra}')
    if not isinstance(data.get('name'), str) or not data['name'].strip():
        raise ValueError('缺少配方名称')

    def number(v, key, integer=False):
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
            raise ValueError(f'{key} 必须为有限数字')
        if integer and int(v) != v:
            raise ValueError(f'{key} 必须为整数')

    for key in ('dose_g', 'grind'):
        number(data.get(key), key, True)
    if data.get('ratio') is not None:
        number(data['ratio'], 'ratio')
        if data['ratio'] <= 0:
            raise ValueError('ratio 必须大于 0')
    for t in data.get('stage_temps', []):
        number(t, 'stage_temps')
    if not isinstance(data.get('pours'), list):
        raise ValueError('缺少 pours')
    for p in data['pours']:
        if not isinstance(p, dict):
            raise ValueError('pours 必须为映射列表')
        extra = set(p) - {'ml', 'temp_c', 'pattern', 'agitation', 'pause_s', 'rpm', 'flow_ml_s', 'label'}
        if extra:
            raise ValueError(f'未知注水字段：{extra}')
        for k in ('ml', 'temp_c', 'pause_s', 'rpm'):
            if k in p:
                number(p[k], k, True)
        number(p.get('flow_ml_s', 3.0), 'flow_ml_s')
        if 'agitation' in p and type(p['agitation']) is not bool:
            raise ValueError('agitation 必须为 true / false')
        rpm = p.get('rpm', 0)
        if rpm % 10:
            raise ValueError('rpm 必须为 10 的倍数')
        flow = p.get('flow_ml_s', 3.0)
        if abs(flow * 10 - round(flow * 10)) > 1e-7:
            raise ValueError('flow_ml_s 步长为 0.1')
    recipe = Recipe.from_dict(data)
    build_load_frames(recipe.to_protocol_dict())
    return recipe


class Store:
    def __init__(self, path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(path, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.execute('PRAGMA foreign_keys=ON')
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS users(id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL);
        CREATE TABLE IF NOT EXISTS beans(id TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, is_default INTEGER NOT NULL DEFAULT 0);
        CREATE TABLE IF NOT EXISTS recipes(id TEXT PRIMARY KEY, name TEXT NOT NULL, yaml TEXT NOT NULL, locked INTEGER NOT NULL DEFAULT 0, origin TEXT UNIQUE, updated_at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS brews(id TEXT PRIMARY KEY, recipe_id TEXT REFERENCES recipes(id), recipe_yaml TEXT NOT NULL, protocol_json TEXT NOT NULL, user_id TEXT NOT NULL REFERENCES users(id), user_name TEXT NOT NULL, bean_id TEXT NOT NULL REFERENCES beans(id), bean_name TEXT NOT NULL, mode TEXT NOT NULL, source TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL DEFAULT '');
        CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY, brew_id TEXT NOT NULL REFERENCES brews(id), at TEXT NOT NULL, status TEXT NOT NULL, detail TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS feedback(id TEXT PRIMARY KEY, brew_id TEXT NOT NULL REFERENCES brews(id), user_id TEXT NOT NULL REFERENCES users(id), user_name TEXT NOT NULL, mode TEXT NOT NULL, acid INTEGER CHECK(acid BETWEEN 0 AND 4), bitter INTEGER CHECK(bitter BETWEEN 0 AND 4), strength INTEGER CHECK(strength BETWEEN 0 AND 4), astringent INTEGER CHECK(astringent BETWEEN 0 AND 4), liking INTEGER CHECK(liking BETWEEN 1 AND 5), adjustments TEXT NOT NULL, at TEXT NOT NULL);
        ''')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS learning_baselines(bean_id TEXT PRIMARY KEY REFERENCES beans(id), recipe_yaml TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS recommendations(id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id), bean_id TEXT NOT NULL REFERENCES beans(id), mode TEXT NOT NULL, recipe_id TEXT REFERENCES recipes(id), recipe_yaml TEXT NOT NULL, model_json TEXT NOT NULL, at TEXT NOT NULL, brew_id TEXT UNIQUE REFERENCES brews(id));
        ''')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS brew_numbers(number INTEGER PRIMARY KEY AUTOINCREMENT, brew_id TEXT UNIQUE NOT NULL REFERENCES brews(id));
        INSERT INTO brew_numbers(brew_id) SELECT id FROM brews WHERE id NOT IN (SELECT brew_id FROM brew_numbers) ORDER BY rowid;
        ''')
        if 'observation_id' not in {r[1] for r in self.db.execute('PRAGMA table_info(feedback)')}:
            self.db.execute("ALTER TABLE feedback ADD COLUMN observation_id TEXT NOT NULL DEFAULT 'initial'")
        self.db.executescript('CREATE TABLE IF NOT EXISTS telemetry(id INTEGER PRIMARY KEY, brew_id TEXT NOT NULL REFERENCES brews(id), elapsed REAL NOT NULL, water_g REAL, coffee_g REAL); CREATE INDEX IF NOT EXISTS telemetry_brew ON telemetry(brew_id,id);')
        if 'rater_key' not in {r[1] for r in self.db.execute('PRAGMA table_info(feedback)')}:
            self.db.execute('ALTER TABLE feedback ADD COLUMN rater_key TEXT')
        if not self.rows('SELECT id FROM users WHERE id=?',(ANONYMOUS,)):
            name='匿名';number=1
            while self.rows('SELECT id FROM users WHERE name=?',(name,)):
                number+=1;name=f'匿名访客{number}'
            self.db.execute('INSERT INTO users VALUES(?,?)',(ANONYMOUS,name))
        self.db.commit()

    def rows(self, sql, args=()):
        return [dict(r) for r in self.db.execute(sql, args)]

    def one(self, table, id):
        if table not in ('users', 'beans', 'recipes', 'brews'):
            raise ValueError(table)
        row = self.db.execute(f'SELECT * FROM {table} WHERE id=?', (id,)).fetchone()
        if not row:
            raise ValueError('记录不存在')
        return dict(row)

    def entity(self, table, name, id=None):
        if table not in ('users', 'beans') or not name.strip():
            raise ValueError('名称不能为空')
        if table=='users' and id and self.is_anonymous(id):
            raise ValueError('匿名用户不可改名')
        with self.db:
            if id:
                self.db.execute(f'UPDATE {table} SET name=? WHERE id=?', (name.strip(), id))
            else:
                id = uuid.uuid4().hex
                self.db.execute(f'INSERT INTO {table}(id,name) VALUES(?,?)', (id, name.strip()))
                if table == 'beans' and len(self.rows('SELECT id FROM beans')) == 1:
                    self.db.execute('UPDATE beans SET is_default=1 WHERE id=?', (id,))
        return id

    @staticmethod
    def is_anonymous(user_id):
        return user_id == ANONYMOUS

    def anonymous_feedback(self, brew_id, user_id):
        return self.is_anonymous(user_id) or self.is_anonymous(self.one('brews',brew_id)['user_id'])

    def anonymize_user(self, user_id):
        user=self.one('users',user_id)
        if self.is_anonymous(user_id):
            raise ValueError('已是匿名用户')
        if self.rows('SELECT id FROM brews WHERE user_id=? AND status IN (?,?,?,?,?,?)',(user_id,*ACTIVE)):
            raise ValueError('请先结束该用户的冲煮任务')
        anonymous=self.one('users',ANONYMOUS)
        rater=uuid.uuid4().hex
        with self.db:
            if self.rows("SELECT name FROM sqlite_master WHERE type='table' AND name='terminal_requests'"):
                self.db.execute("DELETE FROM terminal_requests WHERE json_extract(response,'$.data.user_id')=? OR json_extract(response,'$.data.id') IN (SELECT id FROM recommendations WHERE user_id=?)",(user_id,user_id))
            self.db.execute('DELETE FROM recommendations WHERE user_id=? AND brew_id IS NULL',(user_id,))
            for rec in self.rows('SELECT id,model_json FROM recommendations WHERE user_id=?',(user_id,)):
                model=json.loads(rec['model_json']);model.pop('targets',None)
                self.db.execute('UPDATE recommendations SET user_id=?,model_json=? WHERE id=?',(ANONYMOUS,json.dumps(model,ensure_ascii=False),rec['id']))
            for observation in self.rows('SELECT DISTINCT brew_id,observation_id FROM feedback WHERE user_id=?',(user_id,)):
                self.db.execute('UPDATE feedback SET observation_id=?,rater_key=COALESCE(rater_key,?) WHERE user_id=? AND brew_id=? AND observation_id=?',(uuid.uuid4().hex,rater,user_id,observation['brew_id'],observation['observation_id']))
            self.db.execute('UPDATE brews SET user_id=?,user_name=? WHERE user_id=?',(ANONYMOUS,anonymous['name'],user_id))
            self.db.execute('UPDATE feedback SET user_id=?,user_name=? WHERE user_id=?',(ANONYMOUS,anonymous['name'],user_id))
            self.db.execute("UPDATE feedback SET liking=NULL,adjustments='{}' WHERE user_id=? OR brew_id IN (SELECT id FROM brews WHERE user_id=?)",(ANONYMOUS,ANONYMOUS))
            self.db.execute('DELETE FROM users WHERE id=?',(user_id,))

    def default_bean(self, id):
        self.one('beans', id)
        with self.db:
            self.db.execute('UPDATE beans SET is_default=(id=?)', (id,))

    def save_recipe(self, text, id=None):
        recipe = parse_recipe(text)
        if id and self.one('recipes', id)['locked']:
            raise ValueError('基准只读；请复制')
        with self.db:
            if id:
                self.db.execute('UPDATE recipes SET name=?,yaml=?,updated_at=? WHERE id=?', (recipe.name, text, now(), id))
            else:
                id = uuid.uuid4().hex
                self.db.execute('INSERT INTO recipes VALUES(?,?,?,0,NULL,?)', (id, recipe.name, text, now()))
        return id

    def import_baselines(self, folder):
        errors = []
        for path in sorted(Path(folder).glob('*.y*ml')):
            origin = str(path.resolve())
            if self.rows('SELECT id FROM recipes WHERE origin=?', (origin,)):
                continue
            try:
                text = path.read_text(encoding='utf-8-sig')
                recipe = parse_recipe(text)
                with self.db:
                    self.db.execute('INSERT INTO recipes VALUES(?,?,?,1,?,?)', (uuid.uuid4().hex, recipe.name, text, origin, now()))
            except Exception as exc:
                errors.append(f'{path.name}: {exc}')
        return errors

    def create_brew(self, recipe_id, user_id, bean_id, mode, source, recommendation_id=None):
        if mode not in MODES or source not in SOURCES:
            raise ValueError('模式或来源无效')
        r = self.one('recipes', recipe_id)
        if recommendation_id:
            rec = self.rows('SELECT * FROM recommendations WHERE id=?', (recommendation_id,))
            if not rec or (rec[0]['user_id'], rec[0]['bean_id'], rec[0]['mode']) != (user_id, bean_id, mode):
                raise ValueError('推荐会话不匹配')
            if rec[0]['recipe_id'] != recipe_id:
                raise ValueError('推荐配方不匹配')
            r = {'yaml': rec[0]['recipe_yaml']}
        recipe = parse_recipe(r['yaml'])
        u, b = self.one('users', user_id), self.one('beans', bean_id)
        id, at = str(uuid.uuid4()), now()
        status = 'manual' if source == '手动' else 'created'
        with self.db:
            self.db.execute('INSERT INTO brews VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
                            (id, recipe_id, r['yaml'], json.dumps(recipe.to_protocol_dict()), user_id, u['name'], bean_id, b['name'], mode, source, at, at, status, ''))
            if recommendation_id:
                changed = self.db.execute('UPDATE recommendations SET brew_id=? WHERE id=? AND brew_id IS NULL', (id, recommendation_id)).rowcount
                if not changed:
                    raise ValueError('推荐已建档')
            self.db.execute('INSERT INTO events(brew_id,at,status,detail) VALUES(?,?,?,?)', (id, at, status, ''))
            self.db.execute('INSERT INTO brew_numbers(brew_id) VALUES(?)', (id,))
        return id

    def status(self, id, status, detail=''):
        if status not in STATUS:
            raise ValueError(status)
        self.one('brews', id)
        with self.db:
            self.db.execute('UPDATE brews SET status=?,detail=?,updated_at=? WHERE id=?', (status, detail, now(), id))
            self.db.execute('INSERT INTO events(brew_id,at,status,detail) VALUES(?,?,?,?)', (id, now(), status, detail))

    def recover(self):
        for row in self.rows('SELECT id,status FROM brews'):
            if row['status'] in ACTIVE:
                self.status(row['id'], 'unknown', '程序中断；未确认机器结果')

    def add_feedback(self, brew_id, user_id, mode, values, adjustments, observation_id='initial'):
        brew = self.one('brews', brew_id)
        if brew['status'] != 'completed':
            raise ValueError('仅完成冲煮可评价')
        user = self.one('users', user_id)
        if mode not in MODES or len(values) != 5:
            raise ValueError('反馈格式无效')
        for value, low, high in zip(values, (0, 0, 0, 0, 1), (4, 4, 4, 4, 5)):
            if value is not None and (type(value) not in (int,float) or not math.isfinite(value) or not low <= value <= high):
                raise ValueError('评分超出范围')
        if set(adjustments) - {'酸', '苦', '浓', '涩'} or any(v not in ('增加', '减少', '不变') for v in adjustments.values()):
            raise ValueError('调整方向无效')
        if not isinstance(observation_id, str) or not observation_id.strip():
            raise ValueError('评价编号无效')
        if self.anonymous_feedback(brew_id,user_id):
            values=[*values[:4],None];adjustments={}
            if not any(v is not None for v in values[:4]):
                raise ValueError('匿名仅记录感官评分')
        previous = self.rows('SELECT * FROM feedback WHERE brew_id=? AND user_id=? AND observation_id=? ORDER BY rowid DESC LIMIT 1', (brew_id, user_id, observation_id))
        if previous:
            f = previous[0]
            if f['mode'] == mode and [f[k] for k in ('acid', 'bitter', 'strength', 'astringent', 'liking')] == list(values) and json.loads(f['adjustments']) == adjustments:
                return f['id']
        id = uuid.uuid4().hex
        with self.db:
            self.db.execute('INSERT INTO feedback(id,brew_id,user_id,user_name,mode,acid,bitter,strength,astringent,liking,adjustments,at,observation_id,rater_key) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)', (id, brew_id, user_id, user['name'], mode, *values, json.dumps(adjustments, ensure_ascii=False), now(), observation_id,previous[0]['rater_key'] if previous else None))
        return id

    def add_telemetry(self, brew_id, elapsed, water_g, coffee_g):
        if self.one('brews', brew_id)['source'] != 'BLE':
            raise ValueError('仅保存设备遥测')
        if not isinstance(elapsed, (int, float)) or not math.isfinite(elapsed) or elapsed < 0:
            raise ValueError('遥测时间无效')
        for value in (water_g, coffee_g):
            if value is not None and (not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 2000):
                raise ValueError('遥测重量无效')
        if water_g is None and coffee_g is None:
            return
        with self.db:
            self.db.execute('INSERT INTO telemetry(brew_id,elapsed,water_g,coffee_g) VALUES(?,?,?,?)', (brew_id, elapsed, water_g, coffee_g))

    def observations(self, brew_id, user_id):
        return self.rows('''SELECT f.*, (SELECT MIN(h.at) FROM feedback h WHERE h.brew_id=f.brew_id AND h.user_id=f.user_id AND h.observation_id=f.observation_id) AS observed_at
            FROM feedback f WHERE f.brew_id=? AND f.user_id=? AND f.rowid IN
            (SELECT MAX(rowid) FROM feedback GROUP BY brew_id,user_id,observation_id)
            ORDER BY (SELECT MIN(h.rowid) FROM feedback h WHERE h.brew_id=f.brew_id AND h.user_id=f.user_id AND h.observation_id=f.observation_id) DESC''', (brew_id, user_id))

    def brew_number(self, id):
        brew = self.one('brews', id)
        number = self.rows('SELECT number FROM brew_numbers WHERE brew_id=?', (id,))[0]['number']
        day = datetime.fromisoformat(brew['created_at']).astimezone(timezone(timedelta(hours=8))).strftime('%Y%m%d')
        return f'{day}-{number:04d}'

    def resolve_brew(self, value):
        for row in self.rows('SELECT id FROM brews'):
            if value == row['id'] or value == self.brew_number(row['id']):
                return row['id']
        raise ValueError('记录不存在')

    def delete_brew(self, id):
        brew = self.one('brews', id)
        if brew['status'] in ACTIVE:
            raise ValueError('请先结束冲煮任务')
        with self.db:
            self.db.execute('DELETE FROM recommendations WHERE brew_id=? OR (bean_id=? AND brew_id IS NULL)', (id, brew['bean_id']))
            self.db.execute('DELETE FROM telemetry WHERE brew_id=?', (id,))
            self.db.execute('DELETE FROM feedback WHERE brew_id=?', (id,))
            self.db.execute('DELETE FROM events WHERE brew_id=?', (id,))
            self.db.execute('DELETE FROM brew_numbers WHERE brew_id=?', (id,))
            self.db.execute('DELETE FROM brews WHERE id=?', (id,))


def score_value(value):
    if value == '':return None
    number=float(value)
    if not math.isfinite(number):raise ValueError('评分无效')
    return int(number) if number.is_integer() else number

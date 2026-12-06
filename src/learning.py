import copy
import json
import math
import uuid
from functools import lru_cache
from itertools import product

import yaml

from core import now, parse_recipe

DIMS = ('acid', 'bitter', 'strength', 'astringent')
LABELS = ('酸', '苦', '浓', '涩')
VERSION = 5
PRIOR_VERSION = 'coffee-2026-12-05-v1'
PRIOR_SOURCES = ['https://doi.org/10.1038/s41598-020-73341-4', 'https://doi.org/10.1111/1750-3841.15326', 'https://doi.org/10.1002/jsfa.10323']
PRIORS = {
    'acid': [2, .08, -.10, -.05, -.04],
    'bitter': [2, -.04, -.18, .025, .03],
    'strength': [2, -.05, -.50, .04, .04],
    'astringent': [2, -.04, -.12, .025, .04],
}
PRECISION = [.5, .5, .5, .5, .5]


@lru_cache(maxsize=8192)
def recipe(text):
    return parse_recipe(text)


@lru_cache(maxsize=8192)
def protocol_key(text):
    return json.dumps(recipe(text).to_protocol_dict(), sort_keys=True)

TASTES = {
    '默认': None, '酸一点': ('acid', 1), '少酸一点': ('acid', -1),
    '苦一点': ('bitter', 1), '少苦一点': ('bitter', -1),
    '浓一点': ('strength', 1), '淡一点': ('strength', -1), '少涩一点': ('astringent', -1),
}


def dot(a, b):
    return sum(x * y for x, y in zip(a, b))


def inverse(a):
    n = len(a)
    m = [list(row) + [float(i == j) for j in range(n)] for i, row in enumerate(a)]
    for i in range(n):
        pivot = max(range(i, n), key=lambda j: abs(m[j][i]))
        m[i], m[pivot] = m[pivot], m[i]
        scale = m[i][i]
        m[i] = [v / scale for v in m[i]]
        for j in range(n):
            if j != i:
                scale = m[j][i]
                m[j] = [x - scale * y for x, y in zip(m[j], m[i])]
    return [row[n:] for row in m]


def fit(samples, prior, precision):
    n = len(prior)
    a = [[precision[i] if i == j else 0.0 for j in range(n)] for i in range(n)]
    b = [v * p for v, p in zip(prior, precision)]
    for x, y, noise in samples:
        for i in range(n):
            b[i] += x[i] * y / noise
            for j in range(n):
                a[i][j] += x[i] * x[j] / noise
    covariance = inverse(a)
    return [dot(row, b) for row in covariance], covariance


def posterior(model, x):
    mean, cov = model
    return dot(mean, x), max(0, dot(x, [dot(row, x) for row in cov]))


@lru_cache(maxsize=16)
def candidates(text):
    base = parse_recipe(text)
    if base.grind == 0 or base.ice_g or base.hot_water_ml:
        return [text]
    raw = yaml.safe_load(text)
    result = []
    seen = set()
    total = base.total_water_ml
    offsets = set(product((-2, -1, 0, 1, 2), (-1, -.5, 0, .5, 1), (0,), (False,)))
    offsets.update(product((-4, 0, 4), (-1, 0, 1), (-2, 0, 2), (False, True)))
    offsets.update((g, 0, 0, False) for g in range(-8, 9, 2))
    offsets.update((0, r, 0, False) for r in (-3, -2, 2, 3))
    offsets.update((0, 0, t, False) for t in (-4, 4))
    for dg, dr, dt, gentle in sorted(offsets):
        data = copy.deepcopy(raw)
        data['grind'] = base.grind + dg
        if data['grind'] <= 0:
            continue
        target = round(total + dr * base.dose_g)
        if target <= 0:
            continue
        exact = [p.ml * target / total for p in base.pours]
        amounts = [math.floor(v) for v in exact]
        for i in sorted(range(len(exact)), key=lambda i: (-(exact[i] - amounts[i]), i))[:target - sum(amounts)]:
            amounts[i] += 1
        for p, ml in zip(data['pours'], amounts):
            p['ml'] = ml
            p['temp_c'] += dt
            if gentle:
                p['agitation'] = False
        data['ratio'] = target / base.dose_g
        if 'water_ml' in data:
            data['water_ml'] = target
        candidate = yaml.safe_dump(data, allow_unicode=True, sort_keys=False)
        try:
            key = protocol_key(candidate)
        except ValueError:
            continue
        if key not in seen:
            seen.add(key)
            result.append(candidate)
    return result or [text]


class Learner:
    def __init__(self, store, bean_id, baseline):
        self.store = store
        self.bean_id = bean_id
        self.baseline = baseline
        self.base = parse_recipe(baseline)
        self.texts = candidates(baseline)
        self.allowed = {self.key(t) for t in self.texts}
        self.brews = []
        for row in store.rows("SELECT * FROM brews WHERE bean_id=? AND status='completed' AND source!='模拟' ORDER BY rowid", (bean_id,)):
            if self.key(row['recipe_yaml']) in self.allowed:
                self.brews.append(row)
        self.feedback = store.rows('''SELECT f.* FROM feedback f WHERE f.rowid IN
            (SELECT MAX(rowid) FROM feedback GROUP BY brew_id,user_id,observation_id) ORDER BY f.rowid''')
        self.feedback = [f for f in self.feedback if f['brew_id'] in {b['id'] for b in self.brews}]
        self.models = {}
        self.predictions = {}
        self.counts = {}
        for dim in DIMS:
            samples = []
            ratings = 0
            for brew in self.brews:
                values = [f[dim] for f in self.feedback if f['brew_id'] == brew['id'] and f[dim] is not None]
                if not values:
                    continue
                people = {}
                for f in self.feedback:
                    if f['brew_id'] == brew['id'] and f[dim] is not None:
                        people.setdefault(f.get('rater_key') or f['user_id'], []).append(f[dim])
                means = [sum(v) / len(v) for v in people.values()]
                avg = sum(means) / len(means)
                disagreement = sum((v - avg) ** 2 for v in values) / len(values)
                samples.append((self.features(brew['recipe_yaml']), avg, .5 + disagreement))
                ratings += len(values)
            self.models[dim] = fit(samples, PRIORS[dim], PRECISION)
            self.counts[dim] = {'brews': len(samples), 'ratings': ratings}

    def key(self, text):
        return protocol_key(text)

    def features(self, text):
        r = recipe(text)
        return [1, (r.grind - self.base.grind) / 4,
                (r.total_water_ml - self.base.total_water_ml) / self.base.dose_g / 2,
                (sum(p.temp_c for p in r.pours) - sum(p.temp_c for p in self.base.pours)) / len(r.pours) / 2,
                sum(p.agitation for p in r.pours) - sum(p.agitation for p in self.base.pours)]

    def predict(self, text):
        if text in self.predictions:
            return self.predictions[text]
        x = self.features(text)
        result = {}
        for dim in DIMS:
            mean, var = posterior(self.models[dim], x)
            result[dim] = {'mean': min(4, max(0, mean)), 'sd': math.sqrt(var), **self.counts[dim]}
        self.predictions[text] = result
        return result

    def personal_feedback(self, user_id):
        adjustments = [[] for _ in DIMS]
        satisfaction = []
        if self.store.is_anonymous(user_id):
            return adjustments, fit([], [0]*5, [2]*5)
        anonymous_brews={b['id'] for b in self.brews if self.store.is_anonymous(b['user_id'])}
        groups = {}
        for f in self.feedback:
            if f['user_id'] == user_id and f['brew_id'] not in anonymous_brews:
                groups.setdefault(f['brew_id'], []).append(f)
        for brew_id, observations in groups.items():
            brew = next(b for b in self.brews if b['id'] == brew_id)
            prediction = self.predict(brew['recipe_yaml'])
            sensory = []
            for d in DIMS:
                values = [f[d] for f in observations if f[d] is not None]
                sensory.append(sum(values) / len(values) if values else prediction[d]['mean'])
            liking = [f['liking'] for f in observations if f['liking'] is not None]
            if liking:
                satisfaction.append(([1] + [v - 2 for v in sensory], sum(liking) / len(liking) - 3, 1.0))
            for i, label in enumerate(LABELS):
                evidence = []
                for f in observations:
                    directions = json.loads(f['adjustments'])
                    if label not in directions:
                        continue
                    direction = {'增加': 1, '减少': -1, '不变': 0}[directions[label]]
                    value = f[DIMS[i]] if f[DIMS[i]] is not None else prediction[DIMS[i]]['mean']
                    evidence.append((direction, value))
                if evidence:
                    adjustments[i].append(evidence)
        return adjustments, fit(satisfaction, [0] * 5, [2] * 5)

    def preference(self, user_id):
        # Historical soft targets are retained for existing diagnostic clients.
        adjustments, utility = self.personal_feedback(user_id)
        totals, weights = [0, 0, 0, .05], [0, 0, 0, .1]
        for i, cups in enumerate(adjustments):
            for readings in cups:
                totals[i] += sum(min(4, max(0, value + direction * .75))
                                 for direction, value in readings) / len(readings)
                weights[i] += 1
        return [t / w if w else 0 for t, w in zip(totals, weights)], weights, utility

    @staticmethod
    def adjustment_summary(adjustments):
        result = []
        for cups in adjustments:
            votes = sum(sum(direction for direction, _ in cup) / len(cup) for cup in cups)
            if votes > 1e-8:
                result.append('增加')
            elif votes < -1e-8:
                result.append('减少')
            elif cups and all(direction == 0 for cup in cups for direction, _ in cup):
                result.append('不变')
            else:
                result.append(None)
        return result

    def choose(self, user_id, mode, taste='默认'):
        if taste not in TASTES or (mode != '口味' and taste != '默认'):
            raise ValueError('口味选择无效')
        known = any(v['brews'] for v in self.counts.values())
        if mode == '口味':
            adjustments, utility = self.personal_feedback(user_id)
            known = known or any(adjustments) or any(utility[0])
        if not known and taste == '默认':
            return self.baseline
        anchor = self.baseline if self.store.is_anonymous(user_id) else next((b['recipe_yaml'] for b in reversed(self.brews) if b['user_id'] == user_id), self.baseline)
        ar = parse_recipe(anchor)
        options = [t for t in self.texts if abs(recipe(t).grind - ar.grind) <= 4
                   and abs(recipe(t).total_water_ml - ar.total_water_ml) <= self.base.dose_g + 1e-8
                   and all(abs(p.temp_c - a.temp_c) <= 2 for p, a in zip(recipe(t).pours, ar.pours))]

        if not options:
            return self.baseline
        pending = {self.key(b['recipe_yaml']) for b in self.store.rows("SELECT recipe_yaml FROM brews WHERE bean_id=? AND source!='模拟' AND status IN ('created','connecting','loading','waiting','brewing','cancel_requested','manual')", (self.bean_id,))}
        if mode == '鉴定':
            available = [t for t in options if self.key(t) not in pending]
            if not available:
                raise ValueError('候选冲煮待完成')
            def information(t):
                repeats = sum(self.key(b['recipe_yaml']) == self.key(t) for b in self.brews)
                variance = sum(math.log1p(self.predict(t)[d]['sd'] ** 2 / .5) for d in DIMS)
                return variance / (1 + .25 * repeats)
            return max(available, key=information)
        def score(t):
            p = self.predict(t)
            sensory = [p[d]['mean'] for d in DIMS]
            liking, _ = posterior(utility, [1] + [v - 2 for v in sensory])
            loss = sum(
                sum(-direction * (value - reference) if direction else (value - reference) ** 2
                    for direction, reference in cup) / len(cup)
                for value, cups in zip(sensory, adjustments) for cup in cups
            )
            loss += .1 * sensory[3]
            uncertainty = sum(p[d]['sd'] ** 2 for d in DIMS if self.counts[d]['brews'])
            distance = sum(v * v for v in self.features(t)[1:])
            return liking - loss - .1 * uncertainty - .01 * distance
        default = max(options, key=score) if known else self.baseline
        if taste == '默认':
            return default
        dim, direction = TASTES[taste]
        reference = self.predict(default)[dim]['mean']
        target = min(4, max(0, reference + direction * .75))
        alternatives = [t for t in options if direction * (self.predict(t)[dim]['mean'] - reference) > 1e-8]
        if not alternatives:
            return default
        return max(alternatives, key=lambda t: score(t) - 2 * (self.predict(t)[dim]['mean'] - target) ** 2)


def recommend(store, recipe_id, user_id, bean_id, mode, taste='默认'):
    if mode not in ('鉴定', '口味'):
        raise ValueError('模式无效')
    if taste not in TASTES or (mode != '口味' and taste != '默认'):
        raise ValueError('口味选择无效')
    store.one('users', user_id)
    store.one('beans', bean_id)
    recipe = store.one('recipes', recipe_id)
    baseline = store.rows('SELECT recipe_yaml FROM learning_baselines WHERE bean_id=?', (bean_id,))
    if baseline:
        text = baseline[0]['recipe_yaml']
    else:
        real = store.rows("SELECT recipe_yaml FROM brews WHERE bean_id=? AND status='completed' AND source!='模拟' ORDER BY rowid LIMIT 1", (bean_id,))
        text = real[0]['recipe_yaml'] if real else recipe['yaml']
        parse_recipe(text)
        with store.db:
            store.db.execute('INSERT INTO learning_baselines VALUES(?,?)', (bean_id, text))
    learner = Learner(store, bean_id, text)
    default = learner.choose(user_id, mode)
    chosen = default if taste == '默认' else learner.choose(user_id, mode, taste)
    applied = taste != '默认' and learner.key(default) != learner.key(chosen)
    result = {'version': VERSION, 'prior_version': PRIOR_VERSION, 'prior_sources': PRIOR_SOURCES, 'prior_means': PRIORS, 'prior_precision': PRECISION, 'features': ['intercept','grind/4','ratio/2','temperature/2','agitation_count'], 'taste': taste, 'taste_applied': applied, 'default_recipe_yaml': default, 'baseline': text, 'feedback_ids': [f['id'] for f in learner.feedback], 'models': learner.models, 'prediction': learner.predict(chosen), 'targets': learner.preference(user_id)[:2]}
    id = uuid.uuid4().hex
    with store.db:
        store.db.execute('INSERT INTO recommendations VALUES(?,?,?,?,?,?,?,?,NULL)', (id, user_id, bean_id, mode, recipe_id, chosen, json.dumps(result, ensure_ascii=False), now()))
    return {'id': id, 'recipe_yaml': chosen, **result}

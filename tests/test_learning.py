import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core import ROOT, Store, parse_recipe
from learning import Learner, candidates, recommend

BASE = (ROOT / 'recipes' / 'baseline_v1.yaml').read_text(encoding='utf-8')


class SyntheticLearningTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'synthetic.sqlite3'
        self.s = Store(self.path)
        self.a = self.s.entity('users', 'synthetic-A')
        self.b = self.s.entity('users', 'synthetic-B')
        self.bean = self.s.entity('beans', 'synthetic-bean')
        self.r = self.s.save_recipe(BASE)

    def tearDown(self):
        self.s.db.close()
        self.tmp.cleanup()

    def brew(self, text=BASE, source='手动', user=None):
        r = self.s.save_recipe(text)
        id = self.s.create_brew(r, user or self.a, self.bean, '鉴定', source)
        self.s.status(id, 'completed')
        return id

    def model(self):
        return Learner(self.s, self.bean, BASE)

    def train(self):
        for grind, acid in ((53, 0), (55, 2), (57, 4)):
            id = self.brew(BASE.replace('grind: 55', f'grind: {grind}'))
            self.s.add_feedback(id, self.a, '鉴定', [acid, None, None, 1, None], {})

    def test_cold_start_and_candidate_protocol(self):
        a = recommend(self.s, self.r, self.b, self.bean, '口味')
        b = recommend(self.s, self.r, self.b, self.bean, '口味')
        self.assertEqual(a['recipe_yaml'], BASE)
        self.assertEqual(a['prediction'], b['prediction'])
        for text in candidates(BASE):
            r = parse_recipe(text)
            self.assertEqual(r.dose_g, 10)
            self.assertLessEqual(abs(r.grind - 55), 8)
            self.assertEqual(sum(p.ml for p in r.pours), round(r.ratio * r.dose_g))
            self.assertTrue(all(87 <= p.temp_c <= 95 for p in r.pours))
            self.assertEqual([p.pause_s for p in r.pours], [30, 10, 0])
            self.assertEqual(r.stage_temps, parse_recipe(BASE).stage_temps)
        edge = BASE.replace('grind: 55', 'grind: 80')
        self.assertTrue(all(parse_recipe(t).grind <= 80 for t in candidates(edge)))
        self.assertEqual(candidates(BASE.replace('grind: 55', 'grind: 0')), [BASE.replace('grind: 55', 'grind: 0')])

    def test_aggregation_missing_duplicates_revisions(self):
        id = self.brew()
        first = self.s.add_feedback(id, self.a, '鉴定', [0, None, None, None, None], {})
        self.assertEqual(first, self.s.add_feedback(id, self.a, '鉴定', [0, None, None, None, None], {}))
        self.s.add_feedback(id, self.b, '鉴定', [4, None, None, None, None], {})
        m = self.model()
        self.assertEqual(m.counts['acid'], {'brews': 1, 'ratings': 2})
        self.assertEqual(m.counts['strength']['brews'], 0)
        self.assertAlmostEqual(m.predict(BASE)['acid']['mean'], 2)
        self.s.add_feedback(id, self.a, '鉴定', [4, None, None, None, None], {})
        m = self.model()
        self.assertEqual(m.counts['acid']['brews'], 1)
        self.assertGreater(m.predict(BASE)['acid']['mean'], 2)
        self.s.add_feedback(id, self.a, '鉴定', [None] * 5, {})
        self.assertEqual(self.model().counts['acid']['ratings'], 1)

    def test_shared_labels_change_another_users_recommendation(self):
        self.train()
        personal = self.brew(user=self.b)
        self.s.add_feedback(personal, self.b, '口味', [None] * 5, {'酸': '增加'})
        before = recommend(self.s, self.r, self.b, self.bean, '口味')
        evidence = self.s.rows('SELECT * FROM brews WHERE user_id=?', (self.a,))
        for brew, acid in zip(evidence, (4, 2, 0)):
            self.s.add_feedback(brew['id'], self.a, '鉴定', [acid, None, None, 1, None], {})
        after = recommend(self.s, self.r, self.b, self.bean, '口味')
        self.assertNotEqual(parse_recipe(before['recipe_yaml']).grind, parse_recipe(after['recipe_yaml']).grind)
        self.assertNotEqual(before['models'], after['models'])

    def test_personal_directions_and_satisfaction_isolated(self):
        self.train()
        before = self.model()
        other = before.choose(self.b, '口味')
        id = self.brew()
        self.s.add_feedback(id, self.a, '口味', [None] * 5, {'酸': '增加'})
        more = self.model()
        self.assertEqual(more.models, before.models)
        self.assertEqual(more.choose(self.b, '口味'), other)
        self.assertGreater(parse_recipe(more.choose(self.a, '口味')).grind, 55)
        self.assertEqual(more.preference(self.a)[1][1:3], [0, 0])
        self.s.add_feedback(id, self.a, '口味', [None] * 5, {'酸': '减少', '苦': '不变'})
        less = self.model()
        self.assertLess(parse_recipe(less.choose(self.a, '口味')).grind, 55)
        self.assertEqual(less.preference(self.a)[1][1], 1)
        self.assertEqual(less.models, before.models)
        high = self.brew(BASE.replace('grind: 55', 'grind: 57'), user=self.b)
        self.s.add_feedback(high, self.b, '口味', [None] * 4 + [5], {})
        self.assertGreater(parse_recipe(self.model().choose(self.b, '口味')).grind, 55)
        self.assertEqual(self.model().models, before.models)

    def test_delayed_snapshot_failure_and_simulation(self):
        id = self.brew(BASE.replace('grind: 55', 'grind: 56'))
        self.brew()
        self.s.save_recipe(BASE.replace('grind: 55', 'grind: 54'), self.r)
        self.s.add_feedback(id, self.a, '鉴定', [4, None, None, None, None], {})
        self.assertGreater(self.model().predict(BASE.replace('grind: 55', 'grind: 56'))['acid']['mean'], self.model().predict(BASE.replace('grind: 55', 'grind: 54'))['acid']['mean'])
        sim = self.brew(source='模拟')
        self.s.add_feedback(sim, self.a, '鉴定', [0] * 4 + [1], {})
        self.assertEqual(self.model().counts['acid']['brews'], 1)
        for status in ('cancelled', 'error', 'unknown', 'manual'):
            self.s.status(id, status)
            with self.assertRaises(ValueError):
                self.s.add_feedback(id, self.a, '鉴定', [1] * 5, {})
            self.assertEqual(self.model().counts['acid']['brews'], 0)

    def test_session_atomic_snapshot_and_restart(self):
        self.train()
        rec = recommend(self.s, self.r, self.a, self.bean, '鉴定')
        count = len(self.s.rows('SELECT * FROM brews'))
        with self.assertRaises(ValueError):
            self.s.create_brew(self.r, self.b, self.bean, '鉴定', '手动', rec['id'])
        self.s.save_recipe(BASE.replace('grind: 55', 'grind: 54'), self.r)
        id = self.s.create_brew(self.r, self.a, self.bean, '鉴定', '手动', rec['id'])
        self.assertEqual(self.s.one('brews', id)['recipe_yaml'], rec['recipe_yaml'])
        with self.assertRaises(ValueError):
            self.s.create_brew(self.r, self.a, self.bean, '鉴定', '手动', rec['id'])
        self.assertEqual(len(self.s.rows('SELECT * FROM brews')), count + 1)
        first = recommend(self.s, self.r, self.b, self.bean, '口味')
        self.s.db.close()
        self.s = Store(self.path)
        second = recommend(self.s, self.r, self.b, self.bean, '口味')
        for k in ('recipe_yaml', 'prediction', 'models', 'targets', 'feedback_ids'):
            self.assertEqual(first[k], second[k])
        self.assertEqual(self.s.rows('PRAGMA foreign_key_check'), [])
        self.assertEqual(self.s.rows('PRAGMA integrity_check')[0]['integrity_check'], 'ok')
        other_bean = self.s.entity('beans', 'synthetic-other')
        fresh = recommend(self.s, self.r, self.a, other_bean, '口味')
        self.assertEqual(fresh['prediction']['acid']['brews'], 0)

    def test_exploration_uncertainty_repeat_and_step(self):
        id = self.brew()
        self.s.add_feedback(id, self.a, '鉴定', [2] * 4 + [None], {})
        m = self.model()
        chosen = m.choose(self.a, '鉴定')
        self.assertNotEqual(m.key(chosen), m.key(BASE))
        self.assertLessEqual(abs(parse_recipe(chosen).grind - 55), 4)
        self.assertLessEqual(abs(parse_recipe(chosen).total_water_ml - 150), 10)
        self.assertGreater(m.predict(chosen)['acid']['sd'], m.predict(BASE)['acid']['sd'])
        r = self.s.save_recipe(chosen)
        self.s.create_brew(r, self.a, self.bean, '鉴定', '手动')
        self.assertNotEqual(m.key(chosen), m.key(self.model().choose(self.a, '鉴定')))

    def test_additive_migration(self):
        id = self.brew()
        self.s.add_feedback(id, self.a, '鉴定', [1, None, 3, None, None], {})
        tables = ('users', 'beans', 'recipes', 'brews', 'events', 'feedback')
        before = {t: self.s.rows('SELECT * FROM ' + t) for t in tables}
        self.s.db.executescript('DROP TABLE recommendations; DROP TABLE learning_baselines;')
        self.s.db.close()
        self.s = Store(self.path)
        self.assertEqual(before, {t: self.s.rows('SELECT * FROM ' + t) for t in tables})
        self.assertEqual(recommend(self.s, self.r, self.a, self.bean, '口味')['prediction']['acid']['brews'], 1)

    def test_ui_recommend_confirm_and_feedback_switch(self):
        import tkinter as tk
        from main import App
        root = tk.Tk()
        root.withdraw()
        app = App(root, Path(self.tmp.name) / 'synthetic-ui.sqlite3')
        try:
            a = app.store.entity('users', 'synthetic-A')
            app.store.entity('users', 'synthetic-B')
            app.store.entity('beans', 'synthetic-bean')
            app.refresh_entities()
            app.brew_user.current(next(i for i,u in enumerate(app.users) if u['id']==a))
            app.feedback_user.current(next(i for i,u in enumerate(app.users) if u['id']==a))
            app.brew_mode.set('口味')
            app.source.set('手动')
            with patch('machine.Runner.begin', side_effect=AssertionError('hardware access')):
                app.generate_recommendation()
                with patch('main.messagebox.askyesno', return_value=True):
                    app.confirm_recommendation()
            id = app.selected_id()
            app.store.status(id, 'completed')
            app.scores[0].set('4')
            app.save_feedback()
            app.feedback_user.current(1)
            app.load_feedback()
            self.assertEqual(app.scores[0].get(), '')
            app.directions['酸'].set('增加')
            app.save_feedback()
            rows = app.store.rows('SELECT * FROM feedback WHERE brew_id=?', (id,))
            self.assertEqual(len(rows), 2)
            self.assertIsNone(rows[1]['acid'])
        finally:
            app.store.db.close()
            for job in root.tk.call('after', 'info'):
                root.after_cancel(job)
            root.destroy()


if __name__ == '__main__':
    unittest.main()

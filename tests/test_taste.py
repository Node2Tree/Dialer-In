import json
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core import ROOT, Store, parse_recipe
from learning import TASTES, Learner, recommend
from main import App

BASE = (ROOT / 'recipes/baseline_v1.yaml').read_text(encoding='utf-8')


class SyntheticTasteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'synthetic-taste.sqlite3'
        self.s = Store(self.path)
        self.u = self.s.entity('users', 'synthetic-A')
        self.other = self.s.entity('users', 'synthetic-B')
        self.bean = self.s.entity('beans', 'synthetic-bean')
        self.r = self.s.save_recipe(BASE)
        recommend(self.s, self.r, self.u, self.bean, '口味')

    def tearDown(self):
        self.s.db.close()
        self.tmp.cleanup()

    def train(self):
        for grind, ratio in ((53, 15), (57, 15), (55, 14), (55, 16), (55, 15)):
            from learning import candidates
            text = next(t for t in candidates(BASE) if (parse_recipe(t).grind, parse_recipe(t).ratio) == (grind, ratio))
            recipe = self.s.save_recipe(text)
            id = self.s.create_brew(recipe, self.other, self.bean, '鉴定', '手动')
            self.s.status(id, 'completed')
            self.s.add_feedback(id, self.other, '鉴定', [grind - 53, 57 - grind, round((16 - ratio) * 2), None, None], {})

    def test_taste_directions_change_legal_recipe(self):
        self.train()
        m = Learner(self.s, self.bean, BASE)
        default = m.choose(self.u, '口味')
        for taste, spec in TASTES.items():
            rec = recommend(self.s, self.r, self.u, self.bean, '口味', taste)
            r = parse_recipe(rec['recipe_yaml'])
            self.assertLessEqual(abs(r.grind - 55), 4)
            self.assertLessEqual(abs(r.total_water_ml - 150), 10)
            self.assertEqual(r.dose_g, 10)
            if spec:
                dim, sign = spec
                self.assertTrue(rec['taste_applied'], taste)
                change = rec['prediction'][dim]['mean'] - m.predict(default)[dim]['mean']
                self.assertGreater(sign * change, 0, taste)
            else:
                self.assertEqual(m.key(rec['recipe_yaml']), m.key(default))

    def test_cold_start_uses_prior_without_fake_observations(self):
        for taste, spec in TASTES.items():
            rec = recommend(self.s, self.r, self.u, self.bean, '口味', taste)
            self.assertEqual(rec['prediction']['strength']['brews'], 0)
            if spec:
                dim, sign = spec
                self.assertTrue(rec['taste_applied'], taste)
                default = Learner(self.s, self.bean, BASE).predict(BASE)
                self.assertGreater(sign * (rec['prediction'][dim]['mean'] - default[dim]['mean']), 0)
            else:
                self.assertEqual(rec['recipe_yaml'], BASE)
        self.assertEqual(self.s.rows('SELECT * FROM feedback'), [])

    def test_intent_does_not_train_models_or_other_preferences(self):
        self.train()
        before = Learner(self.s, self.bean, BASE)
        feedback = self.s.rows('SELECT * FROM feedback')
        other_default = before.choose(self.other, '口味')
        for taste in TASTES:
            recommend(self.s, self.r, self.u, self.bean, '口味', taste)
        after = Learner(self.s, self.bean, BASE)
        self.assertEqual(before.models, after.models)
        self.assertEqual(before.preference(self.u), after.preference(self.u))
        self.assertEqual(other_default, after.choose(self.other, '口味'))
        self.assertEqual(feedback, self.s.rows('SELECT * FROM feedback'))

    def test_intent_snapshot_and_restart(self):
        self.train()
        rec = recommend(self.s, self.r, self.u, self.bean, '口味', '浓一点')
        id = self.s.create_brew(self.r, self.u, self.bean, '口味', '手动', rec['id'])
        self.s.db.close()
        self.s = Store(self.path)
        saved = self.s.rows('SELECT * FROM recommendations WHERE brew_id=?', (id,))[0]
        self.assertEqual(json.loads(saved['model_json'])['taste'], '浓一点')
        self.assertEqual(saved['recipe_yaml'], self.s.one('brews', id)['recipe_yaml'])
        repeat = recommend(self.s, self.r, self.u, self.bean, '口味', '浓一点')
        self.assertEqual(rec['recipe_yaml'], repeat['recipe_yaml'])
        self.assertEqual(rec['prediction'], repeat['prediction'])

    def test_invalid_mode_and_taste_rejected(self):
        for mode, taste in (('鉴定', '酸一点'), ('口味', 'unknown')):
            with self.assertRaises(ValueError):
                recommend(self.s, self.r, self.u, self.bean, mode, taste)

    def test_ui_selection_reset_preview_and_snapshot(self):
        root = tk.Tk()
        root.withdraw()
        app = App(root, Path(self.tmp.name) / 'synthetic-ui.sqlite3')
        try:
            u = app.store.entity('users', 'synthetic-A')
            app.store.entity('beans', 'synthetic-bean')
            w = app.compact
            w.users()
            w.user_list.selection_set(u)
            w.select_user()
            w.select_mode('口味')
            self.assertEqual(tuple(w.taste_box['values']), tuple(TASTES))
            w.taste.set('苦一点')
            w.source.set('手动')
            w.preview()
            self.assertEqual(w.rec['taste'], '苦一点')
            self.assertIn('苦一点', w.title.cget('text'))
            self.assertTrue(any('先验' in child.cget('text') for child in w.body.winfo_children() if isinstance(child, __import__('tkinter').ttk.Label)))
            w.taste.set('酸一点')
            with patch.object(app.runner, 'begin', side_effect=AssertionError('hardware access')):
                w.start()
            saved = app.store.rows('SELECT * FROM recommendations WHERE brew_id=?', (w.brew,))[0]
            self.assertEqual(json.loads(saved['model_json'])['taste'], '苦一点')
            w.select_mode('鉴定')
            self.assertEqual(w.taste.get(), '默认')
            self.assertFalse(any(child.winfo_exists() and child.cget('text') == '口味' for frame in w.body.winfo_children() if isinstance(frame, __import__('tkinter').ttk.Frame) for child in frame.winfo_children() if isinstance(child, __import__('tkinter').ttk.Label)))
            w.select_mode('口味')
            self.assertEqual(w.taste.get(), '默认')
        finally:
            for job in root.tk.call('after', 'info'):
                root.after_cancel(job)
            app.store.db.close()
            root.destroy()


if __name__ == '__main__':
    unittest.main()

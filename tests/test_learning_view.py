import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core import ROOT, Store, parse_recipe
from learning import DIMS
from learning_view import LearningSnapshot, surface_recipe
from main import App

BASE = (ROOT / 'recipes/baseline_v1.yaml').read_text(encoding='utf-8')


class SyntheticLearningViewTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = App(self.root, Path(self.tmp.name) / 'synthetic-view.sqlite3')
        self.s = self.app.store
        self.a = self.s.entity('users', 'synthetic-A')
        self.b = self.s.entity('users', 'synthetic-B')
        self.bean = self.s.entity('beans', 'synthetic-bean')
        self.r = self.s.rows('SELECT * FROM recipes')[0]['id']
        self.app.refresh_entities()

    def tearDown(self):
        if hasattr(self.app, 'learning_view') and self.app.learning_view.window.winfo_exists():
            self.app.learning_view.close()
        for job in self.root.tk.call('after', 'info'):
            self.root.after_cancel(job)
        self.s.db.close()
        self.root.destroy()
        self.tmp.cleanup()

    def feedback(self):
        id = self.s.create_brew(self.r, self.a, self.bean, '鉴定', '手动')
        self.s.status(id, 'completed')
        self.s.add_feedback(id, self.a, '鉴定', [0, 2, None, 3, 1], {'浓': '增加'})
        self.s.add_feedback(id, self.b, '鉴定', [2, None, None, None, None], {})
        return id

    def test_shared_prediction_and_personal_scope_read_only(self):
        id = self.feedback()
        before = self.s.db.total_changes
        a = LearningSnapshot(self.s, self.bean, self.a)
        b = LearningSnapshot(self.s, self.bean, self.b)
        self.assertEqual(a.model.models, b.model.models)
        self.assertNotEqual(a.weights, b.weights)
        cell = a.cell(self.s.one('brews', id)['recipe_yaml'])
        self.assertEqual(len(cell['observed']), 1)
        self.assertEqual(cell['prediction']['acid']['brews'], 1)
        self.assertEqual(cell['prediction']['acid']['ratings'], 2)
        self.assertEqual(cell['prediction']['strength']['brews'], 0)
        self.assertNotEqual(cell['delta']['acid'], 0)
        self.assertEqual(cell['delta']['strength'], 0)
        self.assertEqual(before, self.s.db.total_changes)

    def test_empty_prior_and_legal_surface(self):
        before = self.s.db.total_changes
        data = LearningSnapshot(self.s, self.bean, self.a)
        cell = data.cell(BASE)
        self.assertTrue(all(cell['delta'][d] == 0 for d in DIMS))
        self.assertTrue(all(cell['prediction'][d]['brews'] == 0 for d in DIMS))
        self.assertEqual(self.s.db.total_changes, before)
        r = parse_recipe(surface_recipe(BASE, 59, 16, 89, True))
        self.assertEqual(r.total_water_ml, 160)
        self.assertEqual(r.stage_temps, (110, 90))
        self.assertTrue(all(p.temp_c == 89 and not p.agitation for p in r.pours))
        with self.assertRaises(ValueError):
            surface_recipe(BASE, 81, 16, 99, False)

    def test_ui_layers_slices_hover_refresh_without_brew(self):
        self.feedback()
        with patch.object(self.app.runner, 'begin', side_effect=AssertionError('hardware access')):
            before = self.s.db.total_changes
            self.app.open_learning()
            view = self.app.learning_view
            self.root.update()
            self.assertEqual(len(view.axes), 4)
            self.assertTrue(all(ax.name == '3d' for ax in view.axes.values()))
            from types import SimpleNamespace
            axes = dict(view.axes)
            view.axes['acid'].view_init(35, -70)
            view.rotated(SimpleNamespace(inaxes=view.axes['acid']))
            view.draw()
            self.assertEqual(view.axes, axes)
            self.assertTrue(all((ax.elev, ax.azim) == (35, -70) for ax in view.axes.values()))
            artist = next(a for a, data in view.artists.items() if data[1] == 'acid' and data[3] == 'o')
            view.pick(SimpleNamespace(artist=artist))
            self.assertIn('实测', view.detail.get())
            self.assertIn('预测', view.detail.get())
            for layer in ('预测强度', '不确定性 σ', '相对先验变化'):
                view.layer.set(layer)
                view.draw()
                self.assertTrue(view.axes['acid'].collections)
            view.user.current(1)
            view.reload()
            models = view.snapshot.model.models
            view.user.current(2)
            view.reload()
            self.assertEqual(view.snapshot.model.models, models)
            view.mode.set('切片')
            view.temp.set(89.5)
            view.agitation.set('关闭')
            view.draw()
            self.assertTrue(all(ax.name != '3d' for ax in view.axes.values()))
            self.assertEqual(view.temp.get(), 89.5)
            self.assertEqual(before, self.s.db.total_changes)
            self.s.entity('beans', 'synthetic-new')
            view.refresh()
            self.assertIn('synthetic-new', view.bean['values'])
            view.close()
            self.app.open_learning()
            self.assertTrue(self.app.learning_view.window.winfo_exists())


if __name__ == '__main__':
    unittest.main()

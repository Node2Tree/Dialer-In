import sqlite3
import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core import ROOT, Store
from learning import Learner
from main import App

BASE = (ROOT / 'recipes/baseline_v1.yaml').read_text(encoding='utf-8')


class SyntheticObservationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'synthetic.sqlite3'
        self.s = Store(self.path)
        self.a = self.s.entity('users', 'synthetic-A')
        self.b = self.s.entity('users', 'synthetic-B')
        self.bean = self.s.entity('beans', 'synthetic')
        self.recipe = self.s.save_recipe(BASE)
        self.brew = self.s.create_brew(self.recipe, self.a, self.bean, '鉴定', '手动')
        self.s.status(self.brew, 'completed')

    def tearDown(self):
        self.s.db.close()
        self.tmp.cleanup()

    def test_repeated_tastes_do_not_multiply_brews_or_taster_weight(self):
        self.s.add_feedback(self.brew, self.a, '鉴定', [0, None, None, None, None], {}, 'a1')
        self.s.add_feedback(self.brew, self.b, '鉴定', [4, None, None, None, None], {}, 'b1')
        before = Learner(self.s, self.bean, BASE)
        for i in range(5):
            self.s.add_feedback(self.brew, self.a, '鉴定', [0, None, None, None, None], {}, f'repeat-{i}')
        after = Learner(self.s, self.bean, BASE)
        self.assertEqual(before.models, after.models)
        self.assertEqual(after.counts['acid'], {'brews': 1, 'ratings': 7})
        self.assertEqual(after.counts['bitter']['ratings'], 0)

    def test_revision_idempotency_order_and_restart(self):
        first = self.s.add_feedback(self.brew, self.a, '口味', [0, None, None, None, 2], {'酸': '增加'}, 'first')
        self.s.add_feedback(self.brew, self.a, '口味', [4, None, None, None, 4], {'酸': '减少'}, 'second')
        self.assertEqual(first, self.s.add_feedback(self.brew, self.a, '口味', [0, None, None, None, 2], {'酸': '增加'}, 'first'))
        self.s.add_feedback(self.brew, self.a, '口味', [1, None, None, None, 3], {'酸': '增加'}, 'first')
        records = self.s.observations(self.brew, self.a)
        self.assertEqual([f['observation_id'] for f in records], ['second', 'first'])
        self.assertEqual(records[1]['acid'], 1)
        m = Learner(self.s, self.bean, BASE)
        self.assertEqual(m.counts['acid'], {'brews': 1, 'ratings': 2})
        self.assertEqual(m.preference(self.a)[1][0], 1)
        self.s.db.close()
        self.s = Store(self.path)
        self.assertEqual(m.models, Learner(self.s, self.bean, BASE).models)
        self.assertEqual(records, self.s.observations(self.brew, self.a))
        self.s.delete_brew(self.brew)
        self.assertEqual(self.s.rows('SELECT * FROM feedback'), [])
        self.assertEqual(self.s.rows('PRAGMA foreign_key_check'), [])

    def test_legacy_migration_preserves_revision_semantics(self):
        self.s.add_feedback(self.brew, self.a, '鉴定', [0, None, None, None, None], {})
        self.s.add_feedback(self.brew, self.a, '鉴定', [2, None, None, None, None], {})
        self.s.db.execute('ALTER TABLE feedback DROP COLUMN observation_id')
        self.s.db.commit()
        self.s.db.close()
        self.s = Store(self.path)
        self.assertEqual(len(self.s.rows('SELECT * FROM feedback')), 2)
        self.assertEqual(len(self.s.observations(self.brew, self.a)), 1)
        self.assertEqual(self.s.observations(self.brew, self.a)[0]['acid'], 2)
        self.assertEqual(Learner(self.s, self.bean, BASE).counts['acid']['ratings'], 1)

    def test_compact_multiple_people_and_tastes(self):
        root = tk.Tk()
        app = App(root, Path(self.tmp.name) / 'synthetic-ui.sqlite3')
        try:
            a = app.store.entity('users', 'synthetic-A')
            b = app.store.entity('users', 'synthetic-B')
            bean = app.store.entity('beans', 'synthetic')
            recipe = app.store.rows('SELECT * FROM recipes')[0]['id']
            id = app.store.create_brew(recipe, a, bean, '鉴定', '手动')
            app.store.status(id, 'completed')
            w = app.compact
            w.user, w.brew = a, id
            w.feedback()
            root.update()
            for widget in w.body.winfo_children():
                self.assertLessEqual(widget.winfo_y() + widget.winfo_height(), w.body.winfo_height())
            w.scores[0].set('0')
            w.save_feedback()
            w.observation_box.current(0)
            w.load_observation(True)
            w.scores[0].set('2')
            w.save_feedback()
            self.assertEqual(len(app.store.observations(id, a)), 2)
            w.evaluator_box.current(1)
            w.load_observation()
            self.assertEqual(w.scores[0].get(), '')
            w.scores[0].set('4')
            w.save_feedback()
            self.assertEqual(len(app.store.observations(id, b)), 1)
            w.user = b
            w.history()
            self.assertIn(id, w.records.get_children())
            with patch('compact.simpledialog.askstring', return_value=app.store.brew_number(id)):
                w.join_brew()
            self.assertEqual(w.feedback_session[:2], (id, b))
            w.scores[0].set('3')
            w.save_feedback()
            self.assertEqual(len(app.store.observations(id, b)), 1)
            self.assertEqual(app.store.observations(id, b)[0]['acid'], 3)
        finally:
            for job in root.tk.call('after', 'info'):
                root.after_cancel(job)
            app.store.db.close()
            root.destroy()


if __name__ == '__main__':
    unittest.main()

import sys
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core import ROOT, Store
from learning import Learner, recommend
from main import App

BASE = (ROOT / 'recipes/baseline_v1.yaml').read_text(encoding='utf-8')


class SyntheticRecordsTests(unittest.TestCase):
    def test_number_migration_delete_and_rebuild(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'synthetic.sqlite3'
            s = Store(path)
            try:
                user = s.entity('users', 'synthetic')
                bean = s.entity('beans', 'synthetic-bean')
                r = s.save_recipe(BASE)
                brew = s.create_brew(r, user, bean, '鉴定', '手动')
                s.status(brew, 'completed')
                s.add_feedback(brew, user, '鉴定', [4, None, None, None, None], {})
                snapshot = s.one('brews', brew)
                s.db.execute('DROP TABLE brew_numbers')
                s.db.commit()
                s.db.close()
                s = Store(path)
                number = s.brew_number(brew)
                self.assertRegex(number, r'^\d{8}-\d{4,}$')
                self.assertEqual(s.one('brews', brew), snapshot)
                self.assertEqual(s.resolve_brew(number), brew)
                self.assertEqual(s.resolve_brew(brew), brew)
                rec = recommend(s, r, user, bean, '口味')
                self.assertEqual(rec['prediction']['acid']['brews'], 1)
                s.db.close()
                s = Store(path)
                self.assertEqual(s.brew_number(brew), number)
                s.delete_brew(brew)
                for table in ('feedback', 'events', 'recommendations', 'brew_numbers'):
                    self.assertEqual(s.rows('SELECT * FROM '+table), [])
                self.assertEqual(Learner(s, bean, BASE).counts['acid']['brews'], 0)
                next_brew = s.create_brew(r, user, bean, '口味', 'BLE')
                self.assertNotEqual(s.brew_number(next_brew), number)
                with self.assertRaises(ValueError):
                    s.delete_brew(next_brew)
                self.assertEqual(s.rows('PRAGMA foreign_key_check'), [])
                with self.assertRaises(ValueError):
                    s.create_brew(r, user, bean, '口味', '手动', rec['id'])
            finally:
                s.db.close()


class SyntheticCompactTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = tk.Tk()
        self.root.withdraw()
        self.app = App(self.root, Path(self.tmp.name) / 'synthetic.sqlite3')
        self.a = self.app.store.entity('users', 'synthetic-A')
        self.b = self.app.store.entity('users', 'synthetic-B')
        self.app.store.entity('beans', 'synthetic-bean')
        self.app.refresh_entities()
        self.w = self.app.compact
        self.w.users()
        self.w.user_list.selection_set(self.a)
        self.w.select_user()

    def tearDown(self):
        self.app.store.db.close()
        for job in self.root.tk.call('after', 'info'):
            self.root.after_cancel(job)
        self.root.destroy()
        self.tmp.cleanup()

    def prepare(self, source='BLE'):
        self.w.select_mode('口味')
        self.w.source.set(source)
        self.w.address.set('synthetic-address')
        self.w.preview()

    def test_ble_confirmation_dispatch_snapshot_and_auto_feedback(self):
        self.prepare()
        text = self.w.rec['recipe_yaml']
        with patch('compact.messagebox.askyesno', return_value=False), patch.object(self.app.runner, 'begin') as begin:
            self.w.start()
            self.assertFalse(begin.called)
            self.assertEqual(self.app.store.rows('SELECT * FROM brews'), [])
        with patch('compact.messagebox.askyesno', return_value=True), patch.object(self.app.runner, 'begin') as begin:
            self.w.start()
            id = self.w.brew
            begin.assert_called_once_with(id, 'BLE', 'synthetic-address', text)
        self.assertEqual(self.w.page, 'brewing')
        with self.assertRaises(ValueError):
            self.w.start()
        self.app.q.put(('status', id, 'completed', 'synthetic'))
        self.app.poll()
        self.assertEqual(self.w.page, 'feedback')
        self.w.scores[0].set('4')
        self.w.directions['酸'].set('减少')
        self.w.save_feedback()
        f = self.app.store.rows('SELECT * FROM feedback')[0]
        self.assertEqual((f['brew_id'], f['user_id'], f['acid']), (id, self.a, 4))
        self.w.history()
        self.w.records.selection_set(id)
        self.w.open_record()
        self.assertEqual(self.w.scores[0].get(), '4')
        self.w.scores[0].set('2')
        self.w.save_feedback()
        self.assertEqual(Learner(self.app.store, self.app.store.one('brews', id)['bean_id'], BASE).counts['acid']['ratings'], 1)
        self.app.search.insert(0, self.app.store.brew_number(id))
        self.app.find_brew()
        self.assertEqual(self.app.selected_id(), id)

    def test_manual_delete_and_user_isolation(self):
        self.prepare('手动')
        with patch.object(self.app.runner, 'begin', side_effect=AssertionError('hardware access')):
            self.w.start()
            self.w.manual('completed')
        id = self.w.brew
        self.assertEqual(self.w.page, 'feedback')
        self.w.scores[4].set('5')
        self.w.save_feedback()
        self.w.user = self.b
        self.w.history()
        self.assertEqual(self.w.records.get_children(), ())
        self.w.user = self.a
        self.w.history()
        self.w.records.selection_set(id)
        with patch('compact.messagebox.askyesno', return_value=True):
            self.w.delete()
        self.assertEqual(self.app.store.rows('SELECT * FROM brews'), [])
        self.assertEqual(self.app.store.rows('SELECT * FROM feedback'), [])

    def test_workspace_navigation_preserves_layout_and_session(self):
        self.root.deiconify()
        self.root.update()
        width = self.root.winfo_width()
        self.assertGreaterEqual(width, 1200)
        self.prepare('手动')
        self.root.update()
        for widget in self.w.body.winfo_children():
            self.assertLessEqual(widget.winfo_y() + widget.winfo_height(), self.w.body.winfo_height())
        self.app.show_management()
        self.root.update()
        self.assertEqual(self.root.winfo_width(), width)
        self.assertEqual(self.app.desktop.route, '冲煮记录')
        session = self.w.session
        self.app.show_compact()
        self.root.update()
        self.assertEqual(self.root.winfo_width(), width)
        self.assertEqual(self.w.session, session)
        self.assertEqual(self.app.desktop.route, '咖啡')

    def test_legacy_confirm_cancel_preserves_recommendation(self):
        self.app.source.set('BLE')
        self.app.address.set('synthetic-address')
        self.app.generate_recommendation()
        rec = self.app.recommendation['id']
        with patch('main.messagebox.askyesno', side_effect=[True, False]):
            self.app.confirm_recommendation()
        self.assertEqual(self.app.recommendation['id'], rec)
        self.assertEqual(self.app.store.rows('SELECT * FROM brews'), [])


if __name__ == '__main__':
    unittest.main()

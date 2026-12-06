import asyncio
import queue
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core import ROOT, Store, parse_recipe
from machine import Lifecycle, Runner, run_ble
from xbloom_ble.telemetry import StatusEvent

BASE = (ROOT / 'recipes' / 'baseline_v1.yaml').read_text(encoding='utf-8')


def event(state):
    return StatusEvent(state, str(state), bytes([state]))


class DataTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / 'test.sqlite3'
        self.s = Store(self.path)
        self.u = self.s.entity('users', '甲')
        self.b = self.s.entity('beans', '豆一')
        self.r = self.s.save_recipe(BASE)

    def tearDown(self):
        self.s.db.close()
        self.tmp.cleanup()

    def brew(self, source='模拟'):
        return self.s.create_brew(self.r, self.u, self.b, '鉴定', source)

    def test_snapshot_feedback_restart(self):
        id = self.brew()
        self.assertNotEqual(id, self.brew())
        self.s.save_recipe(BASE.replace('grind: 55', 'grind: 56'), self.r)
        self.s.entity('users', '改名', self.u)
        self.s.entity('beans', '豆二', self.b)
        snapshot = self.s.one('brews', id)
        self.assertEqual(snapshot['recipe_yaml'], BASE)
        self.assertEqual(snapshot['user_name'], '甲')
        self.assertEqual(snapshot['bean_name'], '豆一')
        self.assertEqual(__import__('json').loads(snapshot['protocol_json'])['grind'], 55)
        self.s.status(id, 'completed')
        other = self.s.entity('users', '乙')
        self.s.add_feedback(id, self.u, '鉴定', [0, None, 4, 2, None], {})
        self.s.add_feedback(id, other, '口味', [None] * 4 + [5], {'酸': '减少'})
        self.s.db.close()
        self.s = Store(self.path)
        rows = self.s.rows('SELECT * FROM feedback WHERE brew_id=?', (id,))
        self.assertEqual(len(rows), 2)
        self.assertIsNone(rows[0]['bitter'])
        self.assertEqual(rows[0]['acid'], 0)
        self.s.recover()
        self.assertEqual(self.s.one('brews', id)['status'], 'completed')

    def test_baseline_locked_and_import_idempotent(self):
        folder = Path(self.tmp.name) / 'recipes'
        folder.mkdir()
        path = folder / 'baseline.yaml'
        path.write_text(BASE, encoding='utf-8')
        self.assertEqual(self.s.import_baselines(folder), [])
        self.assertEqual(self.s.import_baselines(folder), [])
        rows = self.s.rows('SELECT * FROM recipes WHERE locked=1')
        self.assertEqual(len(rows), 1)
        with self.assertRaises(ValueError):
            self.s.save_recipe(BASE, rows[0]['id'])
        copy = self.s.save_recipe(rows[0]['yaml'])
        self.assertFalse(self.s.one('recipes', copy)['locked'])
        self.assertEqual(path.read_text(encoding='utf-8'), BASE)

    def test_validation(self):
        self.assertEqual(parse_recipe(BASE).total_water_ml, 150)
        for text in (BASE.replace('dose_g: 10', 'dose_g: 10.4'),
                     BASE.replace('grind: 55', 'grind: true'),
                     BASE.replace('temp_c: 91', 'temp_c: 99'),
                     BASE.replace('ratio: 15', 'ratio: 16'),
                     BASE.replace('rpm: 100', 'rpm: 101'),
                     BASE.replace('flow_ml_s: 3.0', 'flow_ml_s: .nan'),
                     BASE + '\ngrind: 50', BASE + '\nunknown: 1',
                     BASE.replace('agitation: true', 'agitation: "false"')):
            with self.subTest(text=text), self.assertRaises(Exception):
                parse_recipe(text)
        id = self.brew()
        with self.assertRaises(ValueError):
            self.s.add_feedback(id, self.u, '鉴定', [5, None, None, None, None], {})
        with self.assertRaises(ValueError):
            self.s.add_feedback(id, self.u, '口味', [None] * 5, {'酸': '自动'})

    def test_default_and_manual(self):
        b2 = self.s.entity('beans', '另一豆')
        self.assertEqual(self.s.one('beans', self.b)['is_default'], 1)
        self.s.default_bean(b2)
        self.assertEqual(self.s.one('beans', self.b)['is_default'], 0)
        id = self.brew('手动')
        self.s.recover()
        self.assertEqual(self.s.one('brews', id)['status'], 'manual')


class MachineTests(unittest.TestCase):
    def test_lifecycle_requires_evidence(self):
        l = Lifecycle()
        self.assertIsNone(l.accept(event(0x41)))
        self.assertIsNone(l.accept(event(0x01)))
        self.assertEqual(l.accept(event(0x1F))[0], 'waiting')
        self.assertEqual(l.accept(event(0x22))[0], 'brewing')
        self.assertEqual(l.accept(event(0x24))[0], 'completed')
        l = Lifecycle()
        l.accept(event(0x10))
        self.assertEqual(l.accept(event(1))[0], 'unknown')
        l = Lifecycle()
        l.cancel_requested = True
        self.assertEqual(l.accept(event(1))[0], 'cancelled')

    def test_real_adapter_with_fake_client(self):
        class Fake:
            states = [0x1F, 0x22, 0x10, 0x24]
            calls = []
            is_connected = False

            def __init__(self, address):
                self.calls.append(('address', address))

            async def connect(self):
                self.is_connected = True
                self.calls.append('connect')

            async def open_session(self):
                self.calls.append('session')

            async def load_recipe(self, recipe):
                self.calls.append(('load', recipe.grind))

            async def stream_telemetry(self, callback, **kwargs):
                for state in self.states:
                    callback(event(state))
                    await asyncio.sleep(.01)
                await asyncio.sleep(2)

            async def cancel_brew(self):
                self.calls.append('cancel')
                self.states = [1]

            async def disconnect(self):
                self.is_connected = False
                self.calls.append('disconnect')

            async def start(self):
                raise AssertionError('remote start')

            async def brew(self, recipe):
                raise AssertionError('remote brew')

        states = []
        asyncio.run(run_ble('fake', BASE, lambda s, d: states.append(s), threading.Event(), threading.Event(), Fake, 1))
        self.assertEqual(states[-1], 'completed')
        self.assertIn(('load', 55), Fake.calls)
        self.assertEqual(Fake.calls[-1], 'disconnect')
        Fake.states = [0x1F]
        states.clear()
        asyncio.run(run_ble('fake', BASE, lambda s, d: states.append(s), threading.Event(), threading.Event(), Fake, .2))
        self.assertEqual(states[-1], 'unknown')
        Fake.states = [1]
        cancel = threading.Event()
        cancel.set()
        states.clear()
        asyncio.run(run_ble('fake', BASE, lambda s, d: states.append(s), cancel, threading.Event(), Fake, 1))
        self.assertIn('cancel', Fake.calls)
        self.assertEqual(states[-1], 'cancelled')

    def test_simulation(self):
        q = queue.Queue()
        runner = Runner(q)
        with patch('machine.XBloomClient', side_effect=AssertionError('hardware access')):
            runner.begin('test', '模拟', '', BASE)
            runner.thread.join(8)
        self.assertFalse(runner.busy)
        messages = []
        while not q.empty():
            messages.append(q.get())
        self.assertEqual([m[2] for m in messages if m[0] == 'status'], ['connecting', 'loading', 'waiting', 'brewing', 'completed'])


class UiTests(unittest.TestCase):
    def test_ui_complete_loop(self):
        import tkinter as tk
        from main import App
        with tempfile.TemporaryDirectory() as tmp:
            root = tk.Tk()
            root.withdraw()
            app = App(root, Path(tmp) / 'ui.sqlite3')
            try:
                a = app.store.entity('users', '甲')
                b = app.store.entity('users', '乙')
                app.store.entity('beans', '测试豆')
                app.refresh_entities()
                baseline = app.recipe_rows[0]['id']
                app.recipes.selection_set(baseline)
                app.select_recipe()
                self.assertEqual(app.editor.cget('state'), 'disabled')
                app.copy_recipe()
                app.save_recipe()
                self.assertFalse(app.dirty)
                app.source.set('模拟')
                app.brew_user.current(next(i for i,u in enumerate(app.users) if u['id']==a))
                app.begin_brew()
                deadline = time.monotonic() + 8
                while app.runner.busy and time.monotonic() < deadline:
                    root.update()
                    time.sleep(.03)
                root.update()
                app.poll()
                id = app.selected_id()
                self.assertEqual(app.store.one('brews', id)['status'], 'completed')
                app.feedback_user.current(next(i for i,u in enumerate(app.users) if u['id']==a))
                app.load_feedback()
                app.scores[0].set('0')
                app.save_feedback()
                app.feedback_user.current(next(i for i,u in enumerate(app.users) if u['id']==b))
                app.load_feedback()
                app.feedback_mode.set('口味')
                app.scores[4].set('4')
                app.directions['酸'].set('减少')
                app.save_feedback()
                self.assertEqual(len(app.feedback_tree.get_children()), 2)
                app.search.insert(0, id)
                app.find_brew()
                self.assertEqual(app.history.get_children(), (id,))
                self.assertIn('模拟', app.detail.get('1.0', 'end'))
            finally:
                app.store.db.close()
                for job in root.tk.call('after', 'info'):
                    root.after_cancel(job)
                root.destroy()


if __name__ == '__main__':
    unittest.main()

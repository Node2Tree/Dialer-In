import sys
import tkinter as tk
import unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from terminal_sim import TerminalSimulator


class TerminalPrototypeTests(unittest.TestCase):
    def setUp(self):
        self.root=tk.Tk()
        self.root.withdraw()
        self.ui=TerminalSimulator(self.root)

    def tearDown(self):
        self.ui.close()

    def test_flow_new_taste_revision_and_multiple_people(self):
        u=self.ui
        u.select_user('你')
        u.preview()
        u.start()
        self.assertEqual(u.brew['status'],'等待机器确认')
        self.assertEqual(u.brew['progress'],0)
        u.machine_confirm()
        u.finish()
        u.feedback()
        u.like(4)
        u.save_feedback()
        u.save_feedback()
        self.assertEqual(len(u.brew['feedback']['你']),1)
        u.change_observation('新评价')
        u.like(3)
        u.save_feedback()
        self.assertEqual(len(u.brew['feedback']['你']),2)
        u.feedback('队友')
        self.assertIsNone(u.liking)
        u.like(5)
        u.save_feedback()
        self.assertEqual(len(u.brew['feedback']['队友']),1)
        self.assertEqual(len(u.service.records),1)
        u.feedback('你',0)
        self.assertEqual(u.liking,4)
        u.like(2)
        u.save_feedback()
        self.assertEqual(len(u.brew['feedback']['你']),2)

    def test_disconnect_does_not_start_or_duplicate_brew(self):
        u=self.ui
        u.select_user('你')
        u.preview()
        u.start()
        u.start()
        self.assertEqual(len(u.service.records),1)
        u.connection()
        u.machine_confirm()
        self.assertEqual(u.brew['status'],'等待机器确认')
        u.connection()
        u.cancel()
        self.assertEqual(u.brew['status'],'取消待确认')
        u.machine_confirm()
        self.assertEqual(u.brew['status'],'已取消')

    def test_screen_bounds_for_main_pages(self):
        u=self.ui
        self.root.deiconify()
        u.select_user('你')
        for mode in ('享用','鉴赏'):
            u.select_mode(mode)
            u.preview()
            u.start()
            u.finish()
            u.feedback()
            for page in ('users','config','preview','brew','feedback','history'):
                u.go(page)
                self.root.update_idletasks()
                for widget in u.screen.winfo_children():
                    self.assertGreaterEqual(widget.winfo_x(),0,page)
                    self.assertGreaterEqual(widget.winfo_y(),0,page)
                    self.assertLessEqual(widget.winfo_x()+widget.winfo_width(),480,page)
                    self.assertLessEqual(widget.winfo_y()+widget.winfo_height(),320,page)
            u.go('config')


if __name__=='__main__':
    unittest.main()

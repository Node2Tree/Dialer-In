import json,sqlite3,sys,tempfile,unittest
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from core import ANONYMOUS,ROOT,Store
from learning import Learner,recommend
BASE=(ROOT/'recipes/baseline_v1.yaml').read_text(encoding='utf-8')

class SyntheticAnonymousTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.path=Path(self.tmp.name)/'synthetic.sqlite3';self.s=Store(self.path)
        self.a=self.s.entity('users','synthetic-A');self.b=self.s.entity('users','synthetic-B');self.c=self.s.entity('users','synthetic-C')
        self.bean=self.s.entity('beans','synthetic-bean');self.r=self.s.save_recipe(BASE)
    def tearDown(self):
        self.s.db.close();self.tmp.cleanup()
    def brew(self,user=None,text=BASE):
        r=self.s.save_recipe(text);id=self.s.create_brew(r,user or self.a,self.bean,'口味','手动');self.s.status(id,'completed');return id
    def model(self):return Learner(self.s,self.bean,BASE)
    def test_anonymous_feedback_shared_only_and_restart(self):
        prior=self.model().preference(ANONYMOUS)
        first=recommend(self.s,self.r,self.b,self.bean,'口味')
        for grind,acid in ((53,0),(55,2),(57,4)):
            id=self.brew(ANONYMOUS,BASE.replace('grind: 55',f'grind: {grind}'))
            self.s.add_feedback(id,ANONYMOUS,'口味',[acid,None,None,None,5],{'酸':'增加'},'warm')
            self.s.add_feedback(id,ANONYMOUS,'口味',[acid,None,None,None,5],{'酸':'增加'},'warm')
            row=self.s.observations(id,ANONYMOUS)[0]
            self.assertIsNone(row['liking']);self.assertEqual(json.loads(row['adjustments']),{})
            self.assertEqual(len(self.s.observations(id,ANONYMOUS)),1)
        self.assertEqual(self.model().preference(ANONYMOUS),prior)
        self.assertEqual(self.model().counts['acid'],{'brews':3,'ratings':3})
        rec=recommend(self.s,self.r,self.b,self.bean,'口味')
        self.assertNotEqual(first['prediction'],rec['prediction'])
        model=self.model().models;self.s.db.close();self.s=Store(self.path)
        self.assertEqual(self.model().models,model)
        self.assertEqual(len(self.s.rows('SELECT * FROM users WHERE id=?',(ANONYMOUS,))),1)
    def test_named_taster_on_anonymous_brew_has_no_personal_feedback(self):
        id=self.brew(ANONYMOUS);before=self.model().preference(self.a)
        self.s.add_feedback(id,self.a,'口味',[1,None,None,None,5],{'酸':'增加'})
        self.assertEqual(self.model().preference(self.a),before)
        self.assertEqual(self.model().counts['acid']['brews'],1)
        with self.assertRaises(ValueError):self.s.add_feedback(id,ANONYMOUS,'口味',[None]*4+[5],{'酸':'增加'})
    def test_merge_preserves_shared_weights_revisions_and_snapshots(self):
        id=self.brew();snapshot=self.s.one('brews',id);number=self.s.brew_number(id)
        for user,scores in ((self.a,[0,0,2]),(self.b,[4])):
            for index,value in enumerate(scores):
                obs='initial' if index<2 else 'cool'
                self.s.add_feedback(id,user,'口味',[value,None,None,None,4],{'酸':'增加'},obs)
        self.s.add_feedback(id,self.c,'口味',[1,None,None,None,4],{'酸':'减少'},'initial')
        other=self.brew(self.c);self.s.add_feedback(other,self.c,'口味',[3,None,None,None,4],{'酸':'增加'})
        models=self.model().models;counts=self.model().counts
        rec=recommend(self.s,self.r,self.a,self.bean,'口味')
        self.s.anonymize_user(self.a);self.s.anonymize_user(self.b)
        self.assertEqual(self.model().models,models);self.assertEqual(self.model().counts,counts)
        after=self.s.one('brews',id)
        for k in snapshot:
            if k not in ('user_id','user_name'):self.assertEqual(after[k],snapshot[k])
        self.assertEqual(self.s.brew_number(id),number)
        rows=self.s.observations(id,ANONYMOUS)
        self.assertEqual(len(rows),3);self.assertEqual(len({r['rater_key'] for r in rows}),2)
        self.assertEqual(self.s.rows('SELECT * FROM recommendations WHERE id=?',(rec['id'],)),[])
        self.assertTrue(all(f['liking'] is None and f['adjustments']=='{}' for f in self.s.rows('SELECT * FROM feedback WHERE brew_id=?',(id,))))
        self.assertEqual(self.s.observations(other,self.c)[0]['liking'],4)
        self.assertEqual(self.s.rows('PRAGMA foreign_key_check'),[])
        edit=rows[0];self.s.add_feedback(id,ANONYMOUS,'口味',[2,None,None,None,None],{},edit['observation_id'])
        self.assertEqual(next(f for f in self.s.observations(id,ANONYMOUS) if f['observation_id']==edit['observation_id'])['rater_key'],edit['rater_key'])
    def test_merge_guards_and_legacy_name_collision(self):
        id=self.s.create_brew(self.r,self.a,self.bean,'鉴定','BLE')
        with self.assertRaises(ValueError):self.s.anonymize_user(self.a)
        self.assertEqual(self.s.one('brews',id)['user_id'],self.a)
        with self.assertRaises(ValueError):self.s.entity('users','renamed',ANONYMOUS)
        path=Path(self.tmp.name)/'legacy.sqlite3';db=sqlite3.connect(path)
        db.execute('CREATE TABLE users(id TEXT PRIMARY KEY,name TEXT UNIQUE NOT NULL)');db.execute("INSERT INTO users VALUES('legacy','匿名')");db.commit();db.close()
        legacy=Store(path)
        try:
            self.assertEqual(legacy.one('users','legacy')['name'],'匿名')
            self.assertNotEqual(legacy.one('users',ANONYMOUS)['name'],'匿名')
        finally:legacy.db.close()

class SyntheticAnonymousUiTests(unittest.TestCase):
    def test_selection_feedback_and_merge_confirmation(self):
        import tkinter as tk
        from unittest.mock import patch
        from main import App
        with tempfile.TemporaryDirectory() as folder:
            root=tk.Tk();root.withdraw();app=App(root,Path(folder)/'synthetic-ui.sqlite3')
            try:
                a=app.store.entity('users','synthetic-person');bean=app.store.entity('beans','synthetic-bean');app.refresh_entities()
                r=app.recipe_rows[0]['id'];brew=app.store.create_brew(r,ANONYMOUS,bean,'口味','手动');app.store.status(brew,'completed')
                w=app.compact;w.users();w.user_list.selection_set(ANONYMOUS);w.select_user();w.brew=brew;w.feedback()
                self.assertEqual(w.directions,{})
                self.assertEqual(w.scores[-1].winfo_manager(),'')
                w.scores[0].set('2');w.save_feedback()
                self.assertEqual(app.store.observations(brew,ANONYMOUS)[0]['acid'],2)
                app.entity_trees['users'].selection_set(a)
                with patch('main.messagebox.askyesno',return_value=False):app.anonymize_user()
                self.assertEqual(app.store.one('users',a)['name'],'synthetic-person')
                with patch('main.messagebox.askyesno',return_value=True):app.anonymize_user()
                self.assertEqual(app.store.rows('SELECT id FROM users WHERE id=?',(a,)),[])
            finally:app.close()

if __name__=='__main__':unittest.main()

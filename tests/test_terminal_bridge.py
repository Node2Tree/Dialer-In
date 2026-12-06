import sys
import tempfile
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from core import ROOT, Store, parse_recipe
from terminal_bridge import TerminalService

BASE=(ROOT/'recipes'/'baseline_v1.yaml').read_text(encoding='utf-8')


class SyntheticTerminalBridgeTests(unittest.TestCase):
    def test_anonymous_catalog_and_feedback(self):
        from core import ANONYMOUS
        catalog=self.send('hello')
        self.assertTrue(next(u for u in catalog['users'] if u['id']==ANONYMOUS)['anonymous'])
        id=self.s.create_brew(self.recipe,ANONYMOUS,self.bean,'口味','手动')
        self.s.status(id,'completed')
        self.assertTrue(self.send('state',brew_id=id)['sensory_only'])
        self.send('feedback',brew_id=id,user_id=ANONYMOUS,observation_id='warm',scores=[1,None,None,None,5],directions={'酸':'增加'})
        observation=self.send('observations',brew_id=id,user_id=ANONYMOUS)[0]
        self.assertEqual(observation['scores'],[1,None,None,None,None])
        self.assertEqual(observation['directions'],{})
        self.assertEqual(self.send('context',user_id=ANONYMOUS,bean_id=self.bean)['targets'],[None]*4)

    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.s=Store(Path(self.tmp.name)/'synthetic-terminal.sqlite3')
        self.a=self.s.entity('users','synthetic-A')
        self.b=self.s.entity('users','synthetic-B')
        self.bean=self.s.entity('beans','synthetic-bean')
        self.recipe=self.s.save_recipe(BASE)
        self.calls=[]
        self.runner=SimpleNamespace(busy=False,brew_id=None,cancel=threading.Event(),begin=self.begin)
        self.service=TerminalService(self.s,self.runner,lambda:'mock-address')
        self.sequence=0

    def tearDown(self):
        self.s.db.close()
        self.tmp.cleanup()

    def begin(self,*args):
        self.calls.append(args)
        self.runner.brew_id=args[0]
        self.runner.busy=True

    def request(self,op,**values):
        self.sequence+=1
        return {'v':1,'id':f'synthetic:{self.sequence}','op':op,**values}

    def send(self,op,**values):
        result=self.service.handle(self.request(op,**values))
        self.assertTrue(result['ok'],result)
        return result['data']

    def context(self):
        return dict(user_id=self.a,bean_id=self.bean,mode='口味')

    def confirm(self):
        rec=self.send('recommend',**self.context())
        self.assertEqual(len(self.calls),0)
        q=self.request('confirm',recommendation_id=rec['id'],confirmed=True,**self.context())
        result=self.service.handle(q)
        self.assertTrue(result['ok'],result)
        return q,result['data']

    def test_manual_configuration_snapshot_float_feedback_and_validation(self):
        ctx=self.context();ctx['mode']='鉴定'
        changes=self.s.db.total_changes
        config=self.send('context',**ctx)
        self.assertEqual(config['targets'],[None]*4)
        self.assertEqual(self.s.db.total_changes,changes)
        selected=config['candidates'][config['selected']]
        choice=next(p for p in config['candidates'] if p['grind']!=selected['grind'])
        params={k:choice[k] for k in ('grind','ratio','temp')}
        q=self.request('configure',parameters=params,**ctx)
        rec=self.service.handle(q)
        self.assertTrue(rec['ok'],rec)
        self.assertEqual(self.service.handle(q),rec)
        self.assertEqual(self.calls,[])
        invalid=self.service.handle(self.request('configure',parameters={**params,'temp':110},**ctx))
        self.assertFalse(invalid['ok'])
        brew=self.send('confirm',recommendation_id=rec['data']['id'],confirmed=True,**ctx)
        actual=parse_recipe(self.calls[-1][3])
        self.assertEqual(actual.grind,choice['grind']);self.assertEqual(actual.pours[0].temp_c,choice['temp'])
        self.assertEqual(actual.total_water_ml,choice['water']);self.assertEqual(sum(p.ml for p in actual.pours),actual.total_water_ml)
        self.assertEqual(actual.dose_g,parse_recipe(BASE).dose_g)
        self.s.status(brew['id'],'completed');self.runner.busy=False
        self.send('feedback',brew_id=brew['id'],user_id=self.a,observation_id='warm',scores=[1.3,None,2.7,None,4.2],directions={})
        self.send('feedback',brew_id=brew['id'],user_id=self.a,observation_id='cool',scores=[1.6,None,None,None,None],directions={})
        observations=self.send('observations',brew_id=brew['id'],user_id=self.a)
        self.assertEqual({r['id']:r['scores'][0] for r in observations},{'warm':1.3,'cool':1.6})
        self.assertTrue(all(r['scores'][1] is None for r in observations))
        from learning import Learner
        self.assertEqual(Learner(self.s,self.bean,BASE).counts['acid'],{'brews':1,'ratings':2})
        for value in (True,float('nan'),float('inf'),4.1):
            result=self.service.handle(self.request('feedback',brew_id=brew['id'],user_id=self.a,observation_id='invalid',scores=[value,None,None,None,None]))
            self.assertFalse(result['ok'])

        self.s.db.close();self.s=Store(Path(self.tmp.name)/'synthetic-terminal.sqlite3')
        self.assertEqual({r['observation_id']:r['acid'] for r in self.s.observations(brew['id'],self.a)},{'warm':1.3,'cool':1.6})

    def test_forecast_with_no_history_and_explicit_adjustments(self):
        from learning import DIMS
        def context():
            return self.send('context', user_id=self.a, bean_id=self.bean)

        profile = context()
        self.assertEqual(profile['adjustments'], [None] * 4)
        self.assertEqual(len(profile['prediction']), 4)
        self.assertTrue(all(0 <= value <= 4 for value in profile['prediction']))
        brew = self.s.create_brew(self.recipe, self.a, self.bean, '鉴定', '手动')
        self.s.status(brew, 'completed')
        feedback = dict(brew_id=brew, user_id=self.a, observation_id='thin',
                        scores=[None, None, 0, 2, None])
        self.send('feedback', **feedback, directions={})
        self.assertEqual(context()['adjustments'], [None] * 4)
        self.send('feedback', **feedback, directions={'浓': '增加', '涩': '减少'})
        profile = context()
        self.assertEqual(profile['adjustments'], [None, None, '增加', '减少'])
        model = self.service.model(self.bean)
        recipe = model.choose(self.a, '口味')
        self.assertEqual(profile['prediction'], [model.predict(recipe)[d]['mean'] for d in DIMS])

    def test_identification_direction_changes_own_enjoyment_parameters(self):
        from learning import Learner,recommend
        for grind,acid in ((51,0),(55,2),(59,4)):
            text=BASE.replace('grind: 55',f'grind: {grind}');r=self.s.save_recipe(text)
            id=self.s.create_brew(r,self.b,self.bean,'鉴定','手动');self.s.status(id,'completed')
            self.s.add_feedback(id,self.b,'鉴定',[acid,None,None,0,None],{})
        before=recommend(self.s,self.recipe,self.a,self.bean,'口味')
        other_before=recommend(self.s,self.recipe,self.b,self.bean,'口味')
        model=Learner(self.s,self.bean,BASE).models
        id=self.s.create_brew(self.recipe,self.a,self.bean,'鉴定','手动');self.s.status(id,'completed')
        q=self.request('feedback',brew_id=id,user_id=self.a,observation_id='direction',scores=[None]*5,directions={'酸':'增加'})
        self.assertTrue(self.service.handle(q)['ok']);self.assertTrue(self.service.handle(q)['ok'])
        after=recommend(self.s,self.recipe,self.a,self.bean,'口味')
        self.assertNotEqual(parse_recipe(before['recipe_yaml']).grind,parse_recipe(after['recipe_yaml']).grind)
        self.assertEqual(recommend(self.s,self.recipe,self.b,self.bean,'口味')['recipe_yaml'],other_before['recipe_yaml'])
        self.assertEqual(Learner(self.s,self.bean,BASE).models,model)
        profile=self.send('context',user_id=self.a,bean_id=self.bean)
        self.assertIsNotNone(profile['targets'][0]);self.assertEqual(profile['targets'][1:],[None]*3)
        self.s.db.close();self.s=Store(Path(self.tmp.name)/'synthetic-terminal.sqlite3')
        self.service=TerminalService(self.s,self.runner,lambda:'mock-address')
        self.assertEqual(recommend(self.s,self.recipe,self.a,self.bean,'口味')['recipe_yaml'],after['recipe_yaml'])

    def test_confirm_snapshot_and_persistent_retry(self):
        q,brew=self.confirm()
        self.assertEqual(len(self.calls),1)
        self.assertEqual(self.calls[0][3],self.s.one('brews',brew['id'])['recipe_yaml'])
        self.assertEqual(self.s.one('brews',brew['id'])['source'],'BLE')
        self.service=TerminalService(self.s,self.runner,lambda:'mock-address')
        self.assertEqual(self.service.handle(q)['data'],brew)
        q['id']='synthetic:retry-after-reconnect'
        self.assertEqual(self.service.handle(q)['data'],brew)
        self.assertEqual(len(self.calls),1)
        q['user_id']=self.b
        self.assertFalse(self.service.handle(q)['ok'])

    def test_missing_confirmation_context_and_busy(self):
        rec=self.send('recommend',**self.context())
        for extra in ({'confirmed':False},{'confirmed':True,'user_id':self.b}):
            q=self.request('confirm',recommendation_id=rec['id'],**{**self.context(),**extra})
            self.assertFalse(self.service.handle(q)['ok'])
        self.runner.busy=True
        self.assertFalse(self.service.handle(self.request('confirm',recommendation_id=rec['id'],confirmed=True,**self.context()))['ok'])
        self.assertEqual(self.calls,[])
        self.assertEqual(self.s.rows('SELECT id FROM brews'),[])

    def test_delayed_multiple_people_observations_and_revision(self):
        _,brew=self.confirm()
        id=brew['id']
        self.assertFalse(self.service.handle(self.request('feedback',brew_id=id,user_id=self.a,observation_id='warm',scores=[1,None,None,None,None]))['ok'])
        self.s.status(id,'completed')
        self.runner.busy=False
        newer=self.s.create_brew(self.recipe,self.a,self.bean,'口味','手动')
        q=self.request('feedback',brew_id=id,user_id=self.a,observation_id='warm',scores=[1,None,None,None,None])
        self.assertTrue(self.service.handle(q)['ok'])
        self.assertTrue(self.service.handle(q)['ok'])
        self.send('feedback',brew_id=id,user_id=self.a,observation_id='cool',scores=[2,None,None,None,None])
        self.send('feedback',brew_id=id,user_id=self.b,observation_id='warm',scores=[4,None,None,None,None])
        self.send('feedback',brew_id=id,user_id=self.a,observation_id='warm',scores=[0,None,None,None,None])
        observations=self.send('observations',brew_id=id,user_id=self.a)
        self.assertEqual(len(observations),2)
        self.assertEqual({r['id']:r['scores'][0] for r in observations},{'warm':0,'cool':2})
        self.assertTrue(all(r['scores'][1:] == [None]*4 for r in observations))
        self.assertEqual(len(self.s.observations(id,self.b)),1)
        self.assertEqual(self.s.observations(newer,self.a),[])

    def test_telemetry_cursor_and_cancel_never_start(self):
        _,brew=self.confirm()
        id=brew['id']
        self.s.add_telemetry(id,1,10,None)
        self.s.add_telemetry(id,2,None,3)
        state=self.send('state',brew_id=id,since=0)
        self.assertEqual(len(state['samples']),2)
        cursor=state['samples'][0]['id']
        self.assertEqual(len(self.send('state',brew_id=id,since=cursor)['samples']),1)
        self.send('cancel',brew_id=id)
        self.assertTrue(self.runner.cancel.is_set())
        self.assertEqual(len(self.calls),1)


if __name__=='__main__':
    unittest.main()

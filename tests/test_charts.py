import asyncio
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/'src'))
from core import ROOT, Store
from learning import Learner
from learning_view import predict_field
from machine import run_ble
from xbloom_ble.telemetry import StatusEvent

BASE=(ROOT/'recipes/baseline_v1.yaml').read_text(encoding='utf-8')


class SyntheticChartTests(unittest.TestCase):
    def test_telemetry_real_adapter_filters_idle_and_terminal(self):
        class Fake:
            is_connected=False
            def __init__(self,address):
                pass
            async def connect(self):
                self.is_connected=True
            async def open_session(self):
                pass
            async def load_recipe(self,r):
                pass
            async def disconnect(self):
                self.is_connected=False
            async def stream_telemetry(self,callback,**kwargs):
                for state,w,c in ((None,999,None),(0x22,None,None),(None,30,None),(None,None,20),(0x24,None,None),(None,500,None)):
                    callback(StatusEvent(state,str(state),b'',w,c))
                    await asyncio.sleep(.001)
        samples=[]
        statuses=[]
        asyncio.run(run_ble('synthetic',BASE,lambda s,d:statuses.append(s),threading.Event(),threading.Event(),Fake,1,on_sample=lambda *p:samples.append(p)))
        self.assertEqual([(p[1],p[2]) for p in samples],[(30,None),(None,20)])
        self.assertTrue(all(p[0]>=0 for p in samples))
        self.assertEqual(statuses[-1],'completed')

    def test_telemetry_persistence_no_fake_series_and_delete(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'synthetic.sqlite3'
            s=Store(path)
            u=s.entity('users','synthetic')
            b=s.entity('beans','synthetic')
            r=s.save_recipe(BASE)
            id=s.create_brew(r,u,b,'鉴定','BLE')
            s.add_telemetry(id,1,30,None)
            s.add_telemetry(id,2,None,22)
            with self.assertRaises(ValueError):
                s.add_telemetry(id,3,float('nan'),None)
            m=Learner(s,b,BASE)
            self.assertEqual(m.counts['acid']['brews'],0)
            s.db.close()
            s=Store(path)
            rows=s.rows('SELECT * FROM telemetry WHERE brew_id=? ORDER BY id',(id,))
            self.assertEqual([(p['water_g'],p['coffee_g']) for p in rows],[(30,None),(None,22)])
            s.status(id,'completed')
            s.delete_brew(id)
            self.assertEqual(s.rows('SELECT * FROM telemetry'),[])
            self.assertEqual(s.rows('PRAGMA foreign_key_check'),[])
            s.db.close()

    def test_continuous_field_matches_discrete_model_and_is_read_only(self):
        with tempfile.TemporaryDirectory() as folder:
            s=Store(Path(folder)/'synthetic.sqlite3')
            b=s.entity('beans','synthetic')
            m=Learner(s,b,BASE)
            before=s.db.total_changes
            for dim in ('acid','bitter','strength','astringent'):
                self.assertAlmostEqual(float(predict_field(m,55.,15.,91.,False,dim,'预测强度')),m.predict(BASE)[dim]['mean'])
                self.assertAlmostEqual(float(predict_field(m,55.,15.,91.,False,dim,'不确定性 σ')),m.predict(BASE)[dim]['sd'])
            low=float(predict_field(m,54.,14.,89.,False,'strength','预测强度'))
            high=float(predict_field(m,55.,15.,90.,False,'strength','预测强度'))
            mid=float(predict_field(m,54.5,14.5,89.5,False,'strength','预测强度'))
            self.assertAlmostEqual(mid,(low+high)/2)
            self.assertEqual(before,s.db.total_changes)
            s.db.close()


if __name__=='__main__':
    unittest.main()

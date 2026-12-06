import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from core import ROOT, Store, parse_recipe
from learning import Learner, PRIORS, PRIOR_VERSION, candidates, recommend

BASE = (ROOT / 'recipes/baseline_v1.yaml').read_text(encoding='utf-8')


class SyntheticKnowledgeTests(unittest.TestCase):
    def test_expanded_candidates_preserve_protocol_constraints(self):
        texts = candidates(BASE)
        recipes = [parse_recipe(t) for t in texts]
        self.assertEqual((min(r.grind for r in recipes), max(r.grind for r in recipes)), (47, 63))
        self.assertEqual((min(r.ratio for r in recipes), max(r.ratio for r in recipes)), (12, 18))
        self.assertEqual({p.temp_c for r in recipes for p in r.pours}, {87, 89, 91, 93, 95})
        self.assertTrue(any(not any(p.agitation for p in r.pours) for r in recipes))
        for r in recipes:
            self.assertEqual(r.dose_g, 10)
            self.assertEqual(r.total_water_ml, round(r.ratio * 10))
            self.assertEqual(r.stage_temps, (110, 90))
            self.assertEqual([p.pause_s for p in r.pours], [30, 10, 0])
            self.assertTrue(all(p.flow_ml_s == 3 and p.rpm == 100 for p in r.pours))
        legacy = BASE.replace('grind: 55', 'grind: 54').replace('ratio: 15', 'ratio: 14.5').replace('ml: 30', 'ml: 29').replace('ml: 60', 'ml: 58')
        protocols = [r.to_protocol_dict() for r in recipes]
        self.assertIn(parse_recipe(legacy).to_protocol_dict(), protocols)
        for base in (BASE.replace('grind: 55', 'grind: 80'), BASE.replace('temp_c: 91', 'temp_c: 95')):
            for t in candidates(base):
                r = parse_recipe(t)
                self.assertLessEqual(r.grind, 80)
                self.assertTrue(all(p.temp_c <= 95 for p in r.pours))

    def test_real_feedback_can_reverse_temperature_prior(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'synthetic-prior.sqlite3'
            s = Store(path)
            try:
                u = s.entity('users', 'synthetic')
                b = s.entity('beans', 'synthetic')
                for temp, bitter in ((87, 4), (91, 2), (95, 0)):
                    text = BASE.replace('temp_c: 91', f'temp_c: {temp}')
                    r = s.save_recipe(text)
                    id = s.create_brew(r, u, b, '鉴定', '手动')
                    s.status(id, 'completed')
                    s.add_feedback(id, u, '鉴定', [None, bitter, None, bitter, None], {})
                m = Learner(s, b, BASE)
                self.assertGreater(PRIORS['bitter'][3], 0)
                self.assertLess(m.models['bitter'][0][3], 0)
                self.assertLess(m.models['astringent'][0][3], 0)
                self.assertEqual(m.counts['bitter']['brews'], 3)
                self.assertEqual(m.predict(BASE)['acid']['brews'], 0)
            finally:
                s.db.close()

    def test_prior_provenance_and_execution_snapshot_survive_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / 'synthetic-snapshot.sqlite3'
            s = Store(path)
            u = s.entity('users', 'synthetic')
            b = s.entity('beans', 'synthetic')
            r = s.save_recipe(BASE)
            rec = recommend(s, r, u, b, '口味', '少涩一点')
            id = s.create_brew(r, u, b, '口味', '手动', rec['id'])
            s.db.close()
            s = Store(path)
            try:
                meta = json.loads(s.rows('SELECT model_json FROM recommendations WHERE brew_id=?', (id,))[0]['model_json'])
                self.assertEqual(meta['prior_version'], PRIOR_VERSION)
                self.assertEqual(meta['prior_means'], PRIORS)
                self.assertTrue(meta['prior_sources'])
                self.assertEqual(meta['prediction']['astringent']['brews'], 0)
                self.assertEqual(s.one('brews', id)['recipe_yaml'], rec['recipe_yaml'])
                self.assertEqual(s.rows('SELECT * FROM feedback'), [])
            finally:
                s.db.close()


if __name__ == '__main__':
    unittest.main()

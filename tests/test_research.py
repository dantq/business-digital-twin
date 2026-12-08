import sys,unittest,tempfile
from pathlib import Path
from datetime import date,timedelta
import numpy as np
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
sys.path.append(str(ROOT/'scripts'))
from retail_app.ml_models import fit,predict,save,load,feature_indices
from research_forecasts import validate

class ResearchTests(unittest.TestCase):
    def test_bad_dates_and_values(self):
        rows=[dict(day='2026-01-01',revenue=1,units=2,orders=3)]
        with self.assertRaises(ValueError):validate(rows*2,'2026-01-03')
        with self.assertRaises(ValueError):validate(rows,'2026-01-01')
        with self.assertRaises(ValueError):validate([{**rows[0],'units':-1}],'2026-01-03')

    def test_ablated_models_roundtrip_and_seed(self):
        dates=[date(2025,1,1)+timedelta(days=i) for i in range(140)]
        values=np.arange(140)+10*np.sin(np.arange(140))
        params=dict(n_estimators=5,max_depth=3,min_samples_leaf=2)
        for group in ('all','no_calendar','no_rolling','lags_only'):
            a=fit(values,dates,'random_forest',params,seed=17,feature_group=group)
            self.assertEqual(a['model'].n_features_in_,len(feature_indices(group)))
            p=predict(a,values,dates)
            b=fit(values,dates,'random_forest',params,seed=17,feature_group=group)
            np.testing.assert_allclose(p,predict(b,values,dates))
            with tempfile.TemporaryDirectory() as directory:
                path=Path(directory)/'model.joblib';save(a,path)
                np.testing.assert_allclose(p,predict(load(path,'random_forest'),values,dates))

    def test_old_bundle_compatible(self):
        dates=[date(2025,1,1)+timedelta(days=i) for i in range(100)]
        values=np.arange(100)
        bundle=fit(values,dates,'random_forest',dict(n_estimators=2),seed=42)
        p=predict(bundle,values,dates);bundle.pop('feature_group');bundle.pop('seed')
        np.testing.assert_allclose(p,predict(bundle,values,dates))

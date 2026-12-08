import unittest
import tempfile
from pathlib import Path
from datetime import date, timedelta
import numpy as np
from retail_app.ml_models import (features, windows, fit, predict, save, load, HORIZON,
                                  calendar, classic_calendar, lstm_network)


class MLTests(unittest.TestCase):
    def setUp(self):
        self.dates = [date(2022,1,1)+timedelta(days=i) for i in range(140)]
        self.values = np.asarray([100+i*.1+(i%7)*3 for i in range(140)])

    def test_windows_stop_at_last_observed_label(self):
        x, seq, y = windows(self.values,self.dates)
        self.assertEqual(len(x),140-56-28+1)
        np.testing.assert_array_equal(y[-1],self.values[-28:].astype(np.float32))
        np.testing.assert_array_equal(seq[0,:,0],self.values[:56].astype(np.float32))
        self.assertEqual(x.shape[1],29)
        self.assertEqual(seq.shape[2],12)

    def test_features_do_not_read_future(self):
        old = features(self.values[:100],self.dates[100])
        self.values[100:] = 1e12
        np.testing.assert_array_equal(old,features(self.values[:100],self.dates[100]))

    def test_all_models_direct_horizon_and_roundtrip(self):
        configs = [('random_forest',dict(n_estimators=5,max_depth=3,min_samples_leaf=2)),
                   ('xgboost',dict(n_estimators=5,max_depth=2)),
                   ('lstm',dict(hidden=4,epochs=1,lr=.001))]
        for kind, params in configs:
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as tmp:
                bundle=fit(self.values,self.dates,kind,params,feature_group='all')
                self.assertAlmostEqual(bundle['center'],self.values.mean())
                predictions=predict(bundle,self.values,self.dates,True)
                self.assertEqual(predictions.shape,(HORIZON,))
                self.assertTrue(np.isfinite(predictions).all())
                self.assertTrue((predictions>=0).all())
                path=Path(tmp)/'model'
                save(bundle,path)
                np.testing.assert_allclose(predictions,predict(load(path,kind),self.values,self.dates,True))

    def test_bad_inputs(self):
        with self.assertRaises(ValueError): windows(self.values[:60],self.dates[:60])
        self.values[0]=np.nan
        with self.assertRaises(ValueError): fit(self.values,self.dates,'random_forest',{})

    def test_training_and_prediction_require_aligned_contiguous_days(self):
        with self.assertRaisesRegex(ValueError,'equal lengths'):
            fit(self.values,self.dates[:-1],'random_forest',{})
        gap_dates=list(self.dates)
        gap_dates[50]=gap_dates[50]+timedelta(days=1)
        with self.assertRaisesRegex(ValueError,'contiguous'):
            windows(self.values,gap_dates)
        with self.assertRaisesRegex(ValueError,'contiguous'):
            fit(self.values,gap_dates,'random_forest',{})
        with self.assertRaisesRegex(ValueError,'equal lengths'):
            predict({},self.values,self.dates[:-1])
        with self.assertRaisesRegex(ValueError,'contiguous'):
            predict({},self.values,gap_dates)

    def test_expanded_calendar_features_match_v4_known_events(self):
        self.assertEqual(len(classic_calendar(date(2026,2,10))),5)
        features_10=calendar(date(2026,2,10))
        self.assertEqual(len(features_10),11)
        self.assertEqual(features_10[5:],[1,0,0,1,0,0])
        self.assertEqual(calendar(date(2026,2,9))[8:], [0,1,0])
        self.assertEqual(calendar(date(2026,2,18))[8:], [0,0,1])
        self.assertEqual(calendar(date(2026,12,20))[5:8], [1,1,0])
        self.assertEqual(calendar(date(2026,5,20))[5:8], [1,0,1])
        from retail_app.ml_models import feature_indices
        self.assertEqual(len(feature_indices('classic')),23)
        self.assertEqual(len(feature_indices('promotion')),24)
        self.assertEqual(len(feature_indices('seasonality')),25)
        self.assertEqual(len(feature_indices('tet')),26)

    def test_pre_expansion_model_artifacts_still_load(self):
        import torch
        from sklearn.ensemble import RandomForestRegressor
        with tempfile.TemporaryDirectory() as tmp:
            tree_path=Path(tmp)/'old-tree.joblib'
            old_tree=RandomForestRegressor(n_estimators=2,random_state=1).fit(
                np.zeros((8,23)),np.zeros((8,HORIZON)))
            old_bundle=dict(kind='random_forest',params={},model=old_tree,center=0.0,scale=1.0,
                            seed=1,feature_group='all',fitted_through=str(self.dates[-1]),
                            lookback=56,horizon=HORIZON)
            save(old_bundle,tree_path)
            tree=load(tree_path,'random_forest')
            self.assertEqual(tree['feature_group'],'classic')
            self.assertEqual(predict(tree,self.values,self.dates).shape,(HORIZON,))

            lstm_path=Path(tmp)/'old-lstm.pt'
            old_net=lstm_network(4,calendar_size=5)
            torch.save(dict(kind='lstm',params=dict(hidden=4),state_dict=old_net.state_dict(),
                            center=0.0,scale=1.0,seed=1,feature_group='all',
                            fitted_through=str(self.dates[-1]),lookback=56,horizon=HORIZON),lstm_path)
            lstm=load(lstm_path,'lstm')
            self.assertEqual(lstm['feature_group'],'classic')
            self.assertEqual(predict(lstm,self.values,self.dates).shape,(HORIZON,))

    def test_split_protocol(self):
        import importlib.util
        spec=importlib.util.spec_from_file_location('trainer',Path(__file__).resolve().parents[1]/'scripts/train_ml.py')
        module=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        val,test=module.split_origins(1765)
        self.assertEqual(val[-1]+28,test[0])
        self.assertEqual(test[-1]+28,1765)
        self.assertEqual(test[0],1765-84)
        with self.assertRaises(ValueError):module.split_origins(100)

if __name__=='__main__':unittest.main()

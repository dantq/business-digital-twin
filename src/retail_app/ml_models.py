"""Direct 28-step models. Every supervised label ends before its fit cutoff."""
from datetime import date, timedelta
import numpy as np
from .calendar_signals import holiday_phase

LOOKBACK = 56
HORIZON = 28
SEED = 42
FEATURE_VERSION = 2  # Increment when feature extraction changes incompatibly


def _validated_series(values, dates, minimum):
    try:
        values = np.asarray(values, dtype=float)
        dates = list(dates)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Values and dates must be aligned numeric and date sequences') from exc
    if values.ndim != 1:
        raise ValueError('Values must be a one-dimensional daily series')
    if len(values) != len(dates):
        raise ValueError('Values and dates must have equal lengths')
    if len(values) < minimum:
        raise ValueError(f'Need at least {minimum} complete daily observations')
    if not np.isfinite(values).all():
        raise ValueError('Non-finite values in daily series')
    if any(not hasattr(day, 'weekday') or not hasattr(day, 'toordinal') for day in dates):
        raise ValueError('Dates must be date-like values')
    if any(right-left != timedelta(days=1) for left, right in zip(dates, dates[1:])):
        raise ValueError('Dates must be strictly increasing and contiguous by day')
    return values, dates


def classic_calendar(day):
    return [np.sin(2*np.pi*day.weekday()/7), np.cos(2*np.pi*day.weekday()/7),
            np.sin(2*np.pi*(day.timetuple().tm_yday-1)/365.25),
            np.cos(2*np.pi*(day.timetuple().tm_yday-1)/365.25), day.month/12]


def calendar(day):
    """Cyclic terms plus known promotions, seasonal regimes, and V4 Tet phases."""
    return classic_calendar(day)+[
        int(day.day in (10, 20)), int(day.month in (11, 12)), int(day.month in (5, 6)),
        *holiday_phase(day),
    ]


def _calendar_for(day, feature_group):
    base=classic_calendar(day)
    expanded=calendar(day)
    if feature_group=='classic':return base
    if feature_group=='promotion':return base+expanded[5:6]
    if feature_group=='seasonality':return base+expanded[6:8]
    if feature_group=='tet':return base+expanded[8:11]
    return expanded


def features(values, day):
    try:
        values = np.asarray(values, dtype=float)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Features require finite numeric history') from exc
    if values.ndim != 1 or len(values) < LOOKBACK or not np.isfinite(values).all():
        raise ValueError('Features require at least 56 finite daily values')
    if not hasattr(day, 'weekday') or not hasattr(day, 'toordinal'):
        raise ValueError('Forecast day must be date-like')
    result = [values[-lag] for lag in (1, 2, 7, 14, 21, 28, 35, 42, 49, 56)]
    for window in (7, 14, 28, 56):
        result.extend([values[-window:].mean(), values[-window:].std()])
    return np.asarray(result+calendar(day), dtype=np.float32)


def windows(values, dates):
    values, dates = _validated_series(values, dates, LOOKBACK+HORIZON)
    origins = range(LOOKBACK, len(values)-HORIZON+1)
    x = np.asarray([features(values[i-LOOKBACK:i], dates[i]) for i in origins])
    seq = np.asarray([[[values[j], *calendar(dates[j])] for j in range(i-LOOKBACK, i)] for i in origins], dtype=np.float32)
    y = np.asarray([values[i:i+HORIZON] for i in origins], dtype=np.float32)
    return x, seq, y


def lstm_network(hidden, calendar_size=11):
    import torch
    class Network(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.lstm = torch.nn.LSTM(calendar_size+1, hidden, batch_first=True)
            self.head = torch.nn.Linear(hidden+HORIZON*calendar_size, HORIZON)

        def forward(self, seq, future_calendar):
            encoded, _ = self.lstm(seq)
            return self.head(torch.cat((encoded[:, -1], future_calendar), dim=1))
    return Network()


def feature_indices(group):
    groups={'all':list(range(29)), 'classic':list(range(23)),
            'promotion':list(range(23))+[23],
            'seasonality':list(range(23))+[24,25],
            'tet':list(range(23))+[26,27,28],
            'no_calendar':list(range(18)),
            'no_rolling':list(range(10))+list(range(18,29)),
            'lags_only':list(range(10))}
    if group not in groups:raise ValueError('Unknown feature group: '+group)
    return groups[group]


def gru_network(hidden, calendar_size=11):
    import torch
    class Network(torch.nn.Module):
        def __init__(self):
            super().__init__()
            self.gru = torch.nn.GRU(calendar_size+1, hidden, batch_first=True)
            self.head = torch.nn.Linear(hidden+HORIZON*calendar_size, HORIZON)

        def forward(self, seq, future_calendar):
            encoded, _ = self.gru(seq)
            return self.head(torch.cat((encoded[:, -1], future_calendar), dim=1))
    return Network()


def fit(values, dates, kind, params, seed=SEED, feature_group='classic'):
    indices=feature_indices(feature_group)
    if kind in {'lstm', 'gru'} and feature_group not in {'all','classic','promotion','seasonality','tet'}:
        raise ValueError('Unsupported recurrent-model calendar feature group')
    values, dates = _validated_series(values, dates, LOOKBACK+HORIZON)
    center = float(values.mean())
    scale = max(float(values.std()), 1.0)
    normalized = (values-center)/scale
    x, seq, y = windows(normalized, dates)
    x=x[:,indices]
    calendar_size=len(_calendar_for(dates[-1],feature_group))
    if kind == 'random_forest':
        from sklearn.ensemble import RandomForestRegressor
        model = RandomForestRegressor(random_state=seed, n_jobs=2, **params).fit(x, y)
    elif kind == 'extra_trees':
        from sklearn.ensemble import ExtraTreesRegressor
        model = ExtraTreesRegressor(random_state=seed, n_jobs=2, **params).fit(x, y)
    elif kind == 'xgboost':
        from xgboost import XGBRegressor
        model = XGBRegressor(random_state=seed, n_jobs=2, tree_method='hist',
                             objective='reg:squarederror', **params).fit(x, y)
    elif kind in {'lstm', 'gru'}:
        import torch
        torch.set_num_threads(2)
        torch.manual_seed(seed)
        torch.use_deterministic_algorithms(True)
        network = lstm_network if kind == 'lstm' else gru_network
        model = network(params['hidden'],calendar_size)
        if feature_group!='all':
            seq = np.asarray([[[normalized[j], *_calendar_for(dates[j],feature_group)] for j in range(i-LOOKBACK, i)]
                              for i in range(LOOKBACK, len(values)-HORIZON+1)],dtype=np.float32)
        optimizer = torch.optim.Adam(model.parameters(), lr=params['lr'], weight_decay=1e-4)
        future = np.asarray([[v for k in range(HORIZON) for v in _calendar_for(dates[i+k],feature_group)]
                             for i in range(LOOKBACK, len(values)-HORIZON+1)], dtype=np.float32)
        tensors = [torch.from_numpy(a) for a in (seq, future, y)]
        generator = torch.Generator().manual_seed(seed)
        model.train()
        for _ in range(params['epochs']):
            permutation = torch.randperm(len(y), generator=generator)
            for indices in permutation.split(128):
                optimizer.zero_grad()
                prediction = model(tensors[0][indices], tensors[1][indices])
                loss = torch.nn.functional.mse_loss(prediction, tensors[2][indices])
                loss.backward()
                torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
                optimizer.step()
        model.eval()
    else:
        raise ValueError(kind)
    return dict(kind=kind, params=params, model=model, center=center, scale=scale,
                seed=seed,feature_group=feature_group,
                fitted_through=str(dates[-1]), lookback=LOOKBACK, horizon=HORIZON,
                calendar_size=calendar_size, feature_version=FEATURE_VERSION)


def _legacy_feature_width(group):
    """Map legacy feature_group to expected width for v1 bundles."""
    return {'classic': 23, 'promotion': 24, 'seasonality': 25, 'tet': 26, 'all': 29}.get(group, 29)


def _features_for_day(values, day, feature_group):
    """Generate features for a single day with specific feature group (for compat)."""
    try:
        values = np.asarray(values, dtype=float)
    except (TypeError, ValueError, OverflowError) as exc:
        raise ValueError('Features require finite numeric history') from exc
    if values.ndim != 1 or len(values) < LOOKBACK or not np.isfinite(values).all():
        raise ValueError('Features require at least 56 finite daily values')
    if not hasattr(day, 'weekday') or not hasattr(day, 'toordinal'):
        raise ValueError('Forecast day must be date-like')
    result = [values[-lag] for lag in (1, 2, 7, 14, 21, 28, 35, 42, 49, 56)]
    for window in (7, 14, 28, 56):
        result.extend([values[-window:].mean(), values[-window:].std()])
    return np.asarray(result + _calendar_for(day, feature_group), dtype=np.float32)


def predict(bundle, values, dates, nonnegative=False):
    values, dates = _validated_series(values, dates, LOOKBACK)
    normalized = (values-bundle['center'])/bundle['scale']
    day = dates[-1]+timedelta(days=1)
    
    feature_group = bundle.get('feature_group', 'all')
    
    if bundle['kind'] in {'lstm', 'gru'}:
        import torch
        group = feature_group
        seq = np.asarray([[[v, *_calendar_for(d,group)] for v, d in zip(normalized[-LOOKBACK:], dates[-LOOKBACK:])]], dtype=np.float32)
        future = np.asarray([[v for k in range(HORIZON) for v in _calendar_for(day+timedelta(days=k),group)]], dtype=np.float32)
        with torch.no_grad():
            values = bundle['model'](torch.from_numpy(seq), torch.from_numpy(future)).numpy()[0]
    else:
        # Auto-detect feature_group from model's trained width if missing or mismatched
        expected_width = getattr(bundle['model'], 'n_features_in_', None)
        if expected_width is not None:
            # Find feature_group that produces this width
            for grp in ('classic', 'promotion', 'seasonality', 'tet', 'all'):
                if _legacy_feature_width(grp) == expected_width:
                    feature_group = grp
                    break
        
        indices = feature_indices(feature_group)
        # Generate features using the correct feature_group for compatibility
        feat = _features_for_day(normalized, day, feature_group)
        values = bundle['model'].predict(feat[None, indices])[0]
    
    result = np.asarray(values)*bundle['scale']+bundle['center']
    if not np.isfinite(result).all():
        raise ValueError('Non-finite prediction')
    return np.maximum(0, result) if nonnegative else result


def save(bundle, path):
    import joblib
    if bundle['kind'] in {'lstm', 'gru'}:
        import torch
        torch.save({**{k:v for k,v in bundle.items() if k != 'model'},
                    'state_dict':bundle['model'].state_dict()}, path)
    else:
        joblib.dump(bundle, path)


def load(path, kind):
    if kind in {'lstm', 'gru'}:
        import torch
        bundle = torch.load(path, map_location='cpu', weights_only=True)
        state=bundle.pop('state_dict')
        # Infer feature width so artifacts trained before calendar expansion remain usable.
        layer = 'lstm' if kind == 'lstm' else 'gru'
        calendar_size=state[f'{layer}.weight_ih_l0'].shape[1]-1
        bundle['calendar_size']=calendar_size
        sizes={len(classic_calendar(date(2000,1,1))):'classic',6:'promotion',7:'seasonality',
               8:'tet',len(calendar(date(2000,1,1))):'all'}
        if calendar_size in sizes:bundle['feature_group']=sizes[calendar_size]
        network = lstm_network if kind == 'lstm' else gru_network
        model = network(bundle['params']['hidden'],calendar_size)
        model.load_state_dict(state)
        model.eval()
        bundle['model'] = model
        return bundle
    import joblib
    bundle=joblib.load(path)  # Only artifacts produced locally by this project.
    width=getattr(bundle['model'],'n_features_in_',None)
    legacy_groups={23:'classic',24:'promotion',25:'seasonality',26:'tet',29:'all'}
    if width in legacy_groups and bundle.get('feature_group')=='all' and width!=len(feature_indices('all')):
        bundle['feature_group']=legacy_groups[width]
    return bundle

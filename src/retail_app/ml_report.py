"""Read precomputed ML forecasts without loading ML libraries in the web server."""
import json
import hashlib
from datetime import date, timedelta


def read_report(path, as_of):
    if not path.exists():
        return dict(status='not_trained', message='Chưa có báo cáo huấn luyện học máy.')
    try:
        report=json.loads(path.read_text(encoding='utf-8'))
        train_end=date.fromisoformat(report['train_end'])
        checkpoint=date.fromisoformat(as_of[:10])
        if train_end>=checkpoint:
            return dict(status='incompatible', message='Báo cáo dùng dữ liệu sau mốc dashboard; không hiển thị dự báo.')
        targets={}
        for name,result in report['targets'].items():
            winner=result['selected_model']
            targets[name]=dict(selected_model=winner,forecast=result['forecasts'][winner],
                comparison=[dict(model=r['model'],validation_wape=r['validation']['wape'],
                    test_wape=r['metrics']['wape'],mae=r['metrics']['mae'],rmse=r['metrics']['rmse']) for r in result['evaluation']])
        holdout=_locked_holdout(path)
        return dict(status='ready',train_end=str(train_end),as_of=report['as_of'],run_id=report['run_id'],
                    stale=train_end<checkpoint-timedelta(days=1),targets=targets,
                    holdout=holdout,
                    note='Dự báo đã lưu từ lần huấn luyện; không tự huấn luyện khi mở dashboard. Chọn mô hình bằng validation; test chỉ dùng đánh giá. Dải sai số thực nghiệm chưa bảo đảm độ bao phủ.')
    except (ValueError,KeyError,TypeError,OSError):
        return dict(status='invalid',message='Không đọc được báo cáo ML; cần chạy lại đánh giá.')


def _locked_holdout(report_path):
    """Expose the pending preregistered test window so stale UI cannot invite leakage."""
    root=report_path.resolve().parent.parent
    pointer_path=root/'artifacts/ml/future-test-current.json'
    if not pointer_path.exists():
        return None
    pointer=json.loads(pointer_path.read_text(encoding='utf-8'))
    folder=(root/pointer['folder']).resolve()
    if not folder.is_relative_to(root.resolve()):
        raise ValueError('Future holdout folder escapes project root')
    lock_path=folder/'forecast-lock.json'
    raw=lock_path.read_bytes()
    if hashlib.sha256(raw).hexdigest()!=pointer['lock_sha256']:
        raise ValueError('Future holdout lock checksum mismatch')
    lock=json.loads(raw)
    return dict(start=lock['test_start'],end=lock['test_end'],
                pending=not (folder/'evaluation.json').exists())

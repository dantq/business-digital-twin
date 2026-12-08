"""Review privacy-minimized assistant feedback and manage governed synonym rules."""
import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))

from retail_app.feedback import (
    add_synonym_rule,
    get_learning_summary,
    list_pending_feedback,
    mark_feedback_reviewed,
    toggle_synonym_rule,
)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mark-reviewed', metavar='ID', help='Mark one pending feedback item as reviewed.')
    parser.add_argument('--summary', action='store_true', help='Print overall feedback & learning summary.')
    parser.add_argument('--add-synonym', nargs=2, metavar=('SRC', 'DST'), help='Add a governed synonym mapping rule.')
    parser.add_argument('--feedback-id', metavar='ID', help='Optional pending feedback_id resolved by --add-synonym.')
    parser.add_argument('--enable-rule', metavar='RULE_ID', help='Enable a learned synonym rule.')
    parser.add_argument('--disable-rule', metavar='RULE_ID', help='Disable a learned synonym rule.')
    args = parser.parse_args()
    if args.mark_reviewed:
        mark_feedback_reviewed(args.mark_reviewed)
        print('Đã đánh dấu phản hồi là đã rà soát; không có nội dung nào được tự đưa vào chatbot.')
        return
    if args.add_synonym:
        rule = add_synonym_rule(args.add_synonym[0], args.add_synonym[1], source_feedback_id=args.feedback_id)
        print(json.dumps(rule, ensure_ascii=False, indent=2))
        return
    if args.enable_rule:
        toggle_synonym_rule(args.enable_rule, True)
        print(f'Đã bật quy tắc {args.enable_rule}.')
        return
    if args.disable_rule:
        toggle_synonym_rule(args.disable_rule, False)
        print(f'Đã tắt quy tắc {args.disable_rule}.')
        return
    if args.summary:
        print(json.dumps(get_learning_summary(), ensure_ascii=False, indent=2))
        return
    pending = list_pending_feedback()
    print(json.dumps(pending, ensure_ascii=False, indent=2))
    print(f'\nSố phản hồi đang chờ: {len(pending)}')


if __name__ == '__main__':
    main()

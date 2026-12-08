"""Keep KOFIA morning status within its actual Korea-time window."""
import datetime as dt
import os
import sys
from zoneinfo import ZoneInfo

import preopen_daily_status as preopen

KST = ZoneInfo('Asia/Seoul')


def eligible(now, event):
    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError('timezone-aware execution time required')
    korea = now.astimezone(KST)
    if event not in ('schedule', 'workflow_run'):
        return False
    # Direct morning schedules are configured for weekdays; a very late
    # scheduled event must not become a new Saturday/Sunday morning status.
    if event == 'schedule' and korea.weekday() >= 5:
        return False
    return 7 <= korea.hour < 8


def clarify_query_label(message):
    # A FreeSIS request can finish with a timeout. Its attempt time is useful,
    # but calling it a completed source lookup would imply verified data.
    return message.replace('• 원자료 조회 완료:', '• 원자료 조회 시각:')


def main():
    now = dt.datetime.now(KST)
    event = os.getenv('GITHUB_EVENT_NAME', '')
    if not eligible(now, event):
        print(f'kofia_preopen_suppressed=true at_kst={now:%Y-%m-%dT%H:%M:%S%z} reason=outside_morning_window')
        return
    # Keep the shared status implementation and all its receipt/dedup guards;
    # customize only the KOFIA message in this isolated process.
    original_builder = preopen.build_kofia_message
    preopen.build_kofia_message = lambda current, reason: clarify_query_label(original_builder(current, reason))
    sys.argv = ['preopen_daily_status.py', '--family', 'kofia']
    preopen.main()


if __name__ == '__main__':
    main()

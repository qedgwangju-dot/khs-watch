"""Keep KOFIA morning status within its actual Korea-time window."""
import datetime as dt
import os
import subprocess
import sys
from zoneinfo import ZoneInfo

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


def main():
    now = dt.datetime.now(KST)
    event = os.getenv('GITHUB_EVENT_NAME', '')
    if not eligible(now, event):
        print(f'kofia_preopen_suppressed=true at_kst={now:%Y-%m-%dT%H:%M:%S%z} reason=outside_morning_window')
        return
    subprocess.run([sys.executable, 'scripts/preopen_daily_status.py', '--family', 'kofia'], check=True)


if __name__ == '__main__':
    main()

#!/usr/bin/env python3
"""Run War regressions with real network operations disabled in every process."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ('test_war_peace_delivery.py', 'test_war_peace_delivery_git.py',
           'test_war_peace_continuing_attack.py', 'test_war_peace_verified_headline_stage.py',
           'test_war_peace_run1106_power_target.py', 'test_war_peace_run1103_actor_label.py',
           'test_war_peace_run1134_actor_label.py', 'test_war_peace_run1144_service_cuts.py',
           'test_war_peace_run1148_truce_context.py',
           'test_war_peace_run1154_ceasefire.py',
           'test_war_peace_run1177_review_stage.py',
           'test_war_peace_run1180_source_faithful.py',
           'test_war_peace_run1183_commentary.py',
           'test_war_peace_run1151_civilian_harm.py',
           'test_war_peace_attack_continuation_quote.py',
           'test_war_peace_north_korea_summit_outlook.py',
           'test_war_peace_runtime.py', 'test_war_peace_regression.py',
           'test_war_peace_oct04_regression.py', 'test_war_peace_integrity.py',
           'test_war_peace_two_color.py', 'test_war_peace_escalation_display.py', 'test_war_peace_operations.py',
           'test_war_peace_run893_semantics.py', 'test_war_peace_run894_semantics.py',
           'test_war_peace_run897_semantics.py', 'test_war_peace_run898_semantics.py',
           'test_war_peace_run899_semantics.py', 'test_war_peace_run981_semantics.py',
           'test_war_peace_run984_semantics.py', 'test_war_peace_run987_semantics.py',
           'test_war_peace_run995_headlines.py', 'test_war_peace_run997_headlines.py',
           'test_war_peace_run1002_semantics.py', 'test_war_peace_run1007_uncertainty.py',
           'test_war_peace_run1012_1013_semantics.py',
           'test_war_peace_run1037_semantics.py', 'test_war_peace_run1039_direction.py')
BOOTSTRAP = '''
import runpy, socket, sys, urllib.request
from pathlib import Path

def offline(*args, **kwargs):
    raise OSError("offline regression: network disabled")

urllib.request.urlopen = offline
socket.create_connection = offline
original_connect = socket.socket.connect
def offline_connect(sock, address):
    if sock.family in (socket.AF_INET, socket.AF_INET6):
        return offline()
    return original_connect(sock, address)
socket.socket.connect = offline_connect
sys.path.insert(0, str(Path(sys.argv[1]).resolve().parent))
# Exercise the production wrapper with the full existing Oct04 guard fixtures.
if Path(sys.argv[1]).name == "test_war_peace_oct04_regression.py":
    import war_peace_reconstruction_watch_integrity
path = sys.argv[1]
sys.argv = [path]
runpy.run_path(path, run_name="__main__")
'''

if __name__ == '__main__':
    for script in SCRIPTS:
        subprocess.run([sys.executable, '-c', BOOTSTRAP, str(ROOT/'scripts'/script)],
                       cwd=ROOT, check=True)
    print('WAR_PEACE_OFFLINE_REGRESSIONS_OK')

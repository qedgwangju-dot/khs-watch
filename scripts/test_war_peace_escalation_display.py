#!/usr/bin/env python3
"""Regression checks for source-qualified display labels. No network or delivery."""
from types import SimpleNamespace
import war_peace_reconstruction_watch_two_color as presentation

stage = SimpleNamespace(_reported_attack_escalation=lambda title: False,
                        _reported_conflict_escalation=lambda title: False)

def check(title, description, expected):
    row = {'title_original': title, 'description': description,
           'tags': ['종전·협상', '확전'], 'score': 9, 'id': 'fixture'}
    block = ['🔴 [신규] <b>1. 기사</b>', '   └ 10분 전 · 종전·협상 · 확전 · Source']
    result = presentation._qualify_risk_tag(stage, row, block)
    assert row['tags'] == ['종전·협상', expected], (title, row)
    assert row['score'] == 9 and row['id'] == 'fixture'
    assert (' · ' + expected + ' · ') in result[1]
    assert result[0] == block[0]

check('Israeli air strike interrupts live report in eastern Lebanon',
      'An Israeli air strike hit a building.', '공격·타격 관련')
check('Israel intensifies air strikes in Lebanon', '', '확전')
check('Israel denies it intensified air strikes', '', '공격·타격 관련')
check('If Israel escalates attacks, talks may end', '', '공격·타격 관련')
check('Shipping disruption and blockade concerns', '', '봉쇄 관련')
check('Military deployment reported', '', '군사행동·위협 관련')
print('WAR_ESCALATION_DISPLAY_REGRESSIONS_OK')

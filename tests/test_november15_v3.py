"""V3 accepted sources, first-seven routing, separate reasons, and preserved history."""
from copy import deepcopy
import hashlib,json,runpy
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from advocate_bot_qualtrics.practice_areas.consumer_debt.workflow import (
 CONTENT,TREE,DEFENSES,CONTINUE_PAGES,SCREEN_LAYOUT,GuidedEditRequest,edit_review,
)
from advocate_bot_qualtrics.practice_areas.consumer_debt.script_formatting import SOURCE_FORMATTING
from test_november14_revisions import start,step,reach

ROOT=Path(__file__).resolve().parents[1]


def identity(*,recognized='yes',stolen='yes',card_choice='no'):
 current=start('identity_theft',guided_recognize=recognized)
 choices={'identity_stolen_card':stolen,'identity_theft_decision':card_choice}
 seen=[]
 for _ in range(30):
  seen.append(current.current)
  if current.current==DEFENSES['identity_theft']['summary']:return current,seen
  current=step(current,'continue' if current.current in CONTINUE_PAGES else choices[current.current])
 raise AssertionError('Identity did not complete')


def test_sources_use_v3_through_wrong_party_and_keep_later_paragraphs():
    module = runpy.run_path(str(ROOT / 'scripts/extract_script_formatting.py'))
    assert CONTENT['source'].endswith('2026.12.14 Affirmative-Defense-Scripts.docx')
    assert module['extract_prototype_formatting']() == SOURCE_FORMATTING
    for key in ('sol_source', 'revision_source', 'identity_source', 'wrong_party_source'):
        assert CONTENT[key] == SOURCE_FORMATTING[key] == CONTENT['source']
    assert CONTENT['shared_source'] == SOURCE_FORMATTING['shared_source']
    assert CONTENT['shared_source'].endswith('2026.12.14 Interface-Behavior.docx')
    assert SOURCE_FORMATTING['screen_headers'][SCREEN_LAYOUT['headers']['identity_theft_decision']['footnote']] == 'Do you want to raise an Identity Theft defense?'
    assert SOURCE_FORMATTING['screen_headers'][SCREEN_LAYOUT['headers']['wrong_party_identity_choice']['footnote']] == 'Do you want to raise a Wrong Party defense?'


@pytest.mark.parametrize('recognized',['yes','no'])
@pytest.mark.parametrize('first,second',[('yes','no'),('no','yes'),('no','no'),('yes','yes')])
def test_wrong_party_asks_both_grounds_and_combines_either_yes(recognized,first,second):
 current,_=identity(recognized=recognized,card_choice='yes')
 current=step(step(current,'continue'),'continue')
 assert current.current=='wrong_party_identity_choice'
 current=step(current,first)
 if first=='yes':
  assert current.current==DEFENSES['wrong_party']['summary']
  assert current.session.defense_results['wrong_party']['status']=='finished'
  assert current.session.checkbox_selections['wrong_party']['main']=='include'
  assert len(current.page()['rows'][0]['choice_reasons'])==1
  return
 assert current.current==('wrong_party_recognized_choice' if recognized=='yes' else 'wrong_party_account_choice')
 assert current.page()['title']=='Do you want to raise a Wrong Party defense?'
 current=step(current,second)
 if 'yes' in [first,second]:
  assert current.current==('wrong_party_recognized_notice' if recognized=='yes' else 'wrong_party_clinic_notice')
  current=step(current)
 assert current.current==DEFENSES['wrong_party']['summary']
 assert current.session.checkbox_selections['wrong_party']['main']==('include' if 'yes' in [first,second] else 'exclude')
 assert len(current.page()['rows'][0]['choice_reasons'])==2


@pytest.mark.parametrize('recognized',['yes','no'])
def test_wrong_party_without_identity_still_offers_recognition_choice(recognized):
 current=start('wrong_party',guided_recognize=recognized)
 current=step(current)
 assert current.current==('wrong_party_recognized_choice' if recognized=='yes' else 'wrong_party_account_choice')
 current=step(current,'no')
 assert current.current==DEFENSES['wrong_party']['summary']
 assert current.session.checkbox_selections['wrong_party']=={'main':'exclude'}


@pytest.mark.parametrize('node',['identity_stolen_card','identity_theft_decision','wrong_party_recognized_choice'])
def test_unknown_choices_require_clarification_and_draft_previews_do_not_advance(node):
 current=reach(start('identity_theft' if node.startswith('identity') else 'wrong_party',guided_recognize='no' if node=='identity_theft_decision' else 'yes'),node)
 before=deepcopy(current.__dict__)
 current.page();current.preview_response('yes')
 assert current.__dict__==before
 current=step(current,'unknown')
 assert current.session.defense_open_questions
 current=step(current,'retry')
 assert current.current==node


def test_cause_uses_substantive_headers_and_skips_old_parent_pages():
 current=start('failure_to_state_cause',guided_suit_type='both',guided_original_creditor='missing',guided_statement='no',guided_ownership_proof='no')
 seen=[]
 for _ in range(70):
  seen.append(current.current)
  if current.current==DEFENSES['failure_to_state_cause']['summary']:break
  if TREE.node_map.get(current.current) and TREE.node(current.current).selection_checkboxes:
   assert 'Do you want to argue' in current.page()['title']
   assert 'indented checkbox' not in ' '.join(current.page()['body'])
  current=step(current,'continue' if current.current in CONTINUE_PAGES else 'yes')
 else:pytest.fail('Cause did not complete')
 assert 'cause_breach_parent_result' not in seen and 'cause_common_parent_result' not in seen
 assert current.session.checkbox_selections['failure_to_state_cause']['main']=='include'


def test_research_records_independent_choices_and_the_combined_result(tmp_path):
 from test_research_collection import context,rows
 module=runpy.run_path(str(ROOT/'scripts/run_clickthrough.py'))
 client=TestClient(module['create_app'](collection_dir=tmp_path))
 from test_guided_november_scripts import reach as normal_reach
 current=normal_reach('identity_theft',recognize='no')
 current=step(current,'no')
 assert current.current=='identity_theft_decision'
 prefix=[a.model_dump(mode='json') for a in current.history]
 sid=str(uuid4())
 assert client.post('/api/state',json={'history':prefix,'session_id':sid}).status_code==200
 response=client.post('/api/advance',json={'history':prefix,'value':'yes','collection':context(sid)})
 assert response.status_code==200,response.text
 events=rows(tmp_path,'responses.csv')
 assert next(r for r in events if r['RESPONSE.ITEM.ID']=='identity_theft_decision')['RESPONSE.ITEM.VALUE']=='yes'
 assert next(r for r in events if r['RESPONSE.ITEM.ID']=='CHECKBOX.identity_theft.main')['RESPONSE.ITEM.VALUE']=='include'
 assert rows(tmp_path,'defenses.csv')[0]['DEFENSE.identity_theft.CHECKED']=='Yes'
 old_events=deepcopy(events);old_version=rows(tmp_path,'sessions.csv')[0]['SESSION.TREE.VERSION']
 app=module['create_app'](collection_dir=tmp_path)
 app.state.collection.version='future-source';app.state.collection.start(__import__('uuid').UUID(sid))
 assert rows(tmp_path,'responses.csv')==old_events
 assert rows(tmp_path,'sessions.csv')[0]['SESSION.TREE.VERSION']==old_version

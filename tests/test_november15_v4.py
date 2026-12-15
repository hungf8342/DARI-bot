"""V4 recognized-account choices, Wrong Party early finish, and mixed sources."""
import hashlib,json,runpy
from pathlib import Path
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient

from advocate_bot_qualtrics.practice_areas.consumer_debt.workflow import (
 CONTENT,TREE,SCREEN_LAYOUT,DEFENSES,GuidedEditRequest,edit_review,
)
from advocate_bot_qualtrics.practice_areas.consumer_debt.script_formatting import SOURCE_FORMATTING
from test_november15_v3 import identity
from test_november14_revisions import start,step,reach

ROOT=Path(__file__).resolve().parents[1]


def test_v4_scope_and_provenance_preserve_the_earlier_source_sections():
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
def test_wrong_party_acceptance_on_identity_path_finishes_immediately(recognized):
 current,_=identity(recognized=recognized,card_choice='yes')
 current=step(step(current))
 assert current.current=='wrong_party_identity_choice'
 current=step(current,'yes')
 assert current.current==DEFENSES['wrong_party']['summary']
 assert current.session.defense_results['wrong_party']['status']=='finished'
 assert current.session.checkbox_selections['wrong_party']['main']=='include'
 assert not any(a.node_id in ['wrong_party_account_choice','wrong_party_recognized_choice'] for a in current.history)
 assert 'Wrong Party' in current.page()['confirmation_reminder']


def test_editing_wrong_party_early_finish_opens_a_new_recognition_choice():
 current,_=identity(card_choice='yes')
 current=step(step(current));current=step(current,'yes')
 index=next(i for i,a in enumerate(current.history) if a.node_id=='wrong_party_identity_choice')
 current=edit_review({},GuidedEditRequest(history=current.history,debug_section=current.debug_section,edit_index=index,value='no'))
 assert current.current=='wrong_party_recognized_choice'
 assert current.session.defense_answers.get('wrong_party_recognized_choice') is None


def test_unknown_recognition_keeps_the_identity_theft_choice():
 current=reach(start('identity_theft',guided_recognize='unknown'),'identity_stolen_card')
 current=step(current,'no')
 assert current.current=='identity_theft_decision'
 assert 'still unclear' in ' '.join(current.page()['body'])
 assert step(current,'no').current==DEFENSES['identity_theft']['summary']


def test_debug_mode_runs_v4_without_creating_research_records(tmp_path):
 module=runpy.run_path(str(ROOT/'scripts/run_clickthrough.py'))
 directory=tmp_path/'collection'
 app=module['create_app'](debug=True,collection_dir=directory)
 client=TestClient(app)
 assert 'data-debug-mode="true"' in client.get('/').text
 result=client.post('/api/debug/jump',json={'section':'identity_theft'}).json()
 for value in ['continue','yes']:
  result=client.post('/api/advance',json={**{k:result[k] for k in ['history','revision','debug_section']},'value':value}).json()
 assert result['page']['node_id']=='identity_theft_decision'
 assert result['page']['title']=='Do you want to raise an Identity Theft defense?'
 assert app.state.collection is None and not directory.exists()


def test_other_nineteen_defenses_remain_available_with_december_choice_routes():
    assert len(DEFENSES) == 21
    for defense in DEFENSES:
        assert TREE.node(defense + '_intro').discussion_topic == DEFENSES[defense]['label']
    for node in ('laches_finish', 'accord_finish', 'waiver_finish', 'oral_modification_finish', 'tender_payment_finish'):
        assert TREE.node(node).kind == 'choice'
        assert TREE.node(node).selection_checkboxes


def test_collection_records_recognized_choice_and_recalculates_after_an_edit(tmp_path):
 from test_research_collection import context,rows
 from test_guided_november_scripts import reach as normal_reach
 module=runpy.run_path(str(ROOT/'scripts/run_clickthrough.py'))
 client=TestClient(module['create_app'](collection_dir=tmp_path))
 current=normal_reach('identity_theft',recognize='yes')
 current=step(current,'yes')
 assert current.current=='identity_theft_decision'
 history=[a.model_dump(mode='json') for a in current.history]
 sid=str(uuid4())
 assert client.post('/api/state',json={'session_id':sid,'history':history}).status_code==200
 response=client.post('/api/advance',json={'history':history,'value':'yes','collection':context(sid)})
 assert response.status_code==200,response.text
 result=response.json()
 assert result['page']['node_id']=='identity_clinic_notice'
 assert rows(tmp_path,'defenses.csv')[0]['DEFENSE.identity_theft.CHECKED']=='Yes'
 index=next(i for i,a in enumerate(result['history']) if a['node_id']=='identity_theft_decision')
 response=client.post('/api/edit',json={'history':result['history'],'revision':result['revision'],
     'edit_index':index,'value':'no','collection':context(sid)})
 assert response.status_code==200,response.text
 assert response.json()['page']['input_type']=='summary'
 events=rows(tmp_path,'responses.csv')
 choices=[r for r in events if r['RESPONSE.ITEM.ID']=='identity_theft_decision']
 assert [r['RESPONSE.ITEM.VALUE'] for r in choices]==['yes','no']
 assert [r['RESPONSE.EVENT.TYPE'] for r in choices]==['First submission','User change']
 combined=[r for r in events if r['RESPONSE.ITEM.ID']=='CHECKBOX.identity_theft.main']
 assert [r['RESPONSE.ITEM.VALUE'] for r in combined]==['include','exclude']
 assert all(r['RESPONSE.EVENT.TYPE']=='Program calculation' for r in combined)
 assert rows(tmp_path,'defenses.csv')[0]['DEFENSE.identity_theft.CHECKED']=='No'

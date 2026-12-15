"""December sources: explicit negative choices, skip semantics, and retained facts."""
from pathlib import Path
import hashlib
import runpy

import pytest

from advocate_bot_qualtrics.practice_areas.consumer_debt.workflow import (
    CONTENT, DEFENSES, PRELIMINARY, SCREEN_LAYOUT, TREE, GuidedEditRequest, edit_review,
)
from advocate_bot_qualtrics.practice_areas.consumer_debt.script_formatting import SOURCE_FORMATTING
from test_november14_revisions import start, reach, step

ROOT = Path(__file__).resolve().parents[1]


def test_december_sources_and_all_screen_references_are_current():
    module = runpy.run_path(str(ROOT / 'scripts/extract_script_formatting.py'))
    assert module['extract_prototype_formatting']() == SOURCE_FORMATTING
    assert '2026-12-14/' in CONTENT['source']
    assert '2026-12-13/' in PRELIMINARY['source']
    assert hashlib.sha256((ROOT / CONTENT['source']).read_bytes()).hexdigest() == SOURCE_FORMATTING['source_sha256']
    assert not SCREEN_LAYOUT['parent_screens']
    for node, spec in SCREEN_LAYOUT['headers'].items():
        assert spec['footnote'] in SOURCE_FORMATTING['screen_headers'], node
        assert all(v['footnote'] in SOURCE_FORMATTING['screen_headers'] for v in spec.get('variants', []))


@pytest.mark.parametrize('defense,question,values,choice', [
    ('laches', 'laches', ['no', 'no', 'no'], 'laches_finish'),
    ('failure_to_mitigate', 'mitigation_settlement', ['no'], 'mitigation_first_no'),
    ('accord_satisfaction', 'accord_compliance', ['no'], 'accord_finish'),
    ('waiver', 'waiver_payment_without_penalty', ['no'], 'waiver_finish'),
    ('oral_modification', 'oral_modification_agreement', ['no'], 'oral_modification_finish'),
    ('tender_payment', 'tender_payment_refused', ['no'], 'tender_payment_finish'),
    ('capacity', 'capacity_minor', ['no', 'yes', 'no'], 'capacity_staff'),
    ('lack_of_consideration', 'consideration_used_card', ['no', 'yes'], 'consideration_intended'),
])
@pytest.mark.parametrize('selected', ['yes', 'no'])
def test_negative_guidance_offers_an_independent_explicit_checkbox(defense, question, values, choice, selected):
    current = reach(start(defense), question)
    for value in values:
        current = step(current, value)
    assert current.current == choice
    assert TREE.node(choice).selection_checkboxes
    assert current.session.checkbox_selections.get(defense, {}).get(TREE.node(choice).selection_checkboxes[0].checkbox_id) is None
    current = step(current, selected)
    box = TREE.node(choice).selection_checkboxes[0].checkbox_id
    assert current.session.checkbox_selections[defense][box] == ('include' if selected == 'yes' else 'exclude')


@pytest.mark.parametrize('selected', ['yes', 'no'])
def test_capacity_skip_question_records_the_opposite_checkbox_value(selected):
    current = reach(start('capacity'), 'capacity_minor')
    current = step(step(current, 'no'), 'no')
    assert current.current == 'capacity_finish'
    assert current.page()['title'] == 'Do you want to skip a Capacity defense?'
    current = step(current, selected)
    assert current.current == DEFENSES['capacity']['summary']
    assert current.session.checkbox_selections['capacity']['main'] == ('exclude' if selected == 'yes' else 'include')
    assert current.page()['rows'][0]['checked'] == (selected == 'no')


@pytest.mark.parametrize('defense,question,skip_node,following', [
    ('rescission', 'rescission_request_close', 'rescission_no_request', 'rescission_refuse_close'),
])
@pytest.mark.parametrize('skip', ['yes', 'no'])
def test_explicit_skip_controls_whether_remaining_questions_are_asked(defense, question, skip_node, following, skip):
    current = reach(start(defense), question)
    current = step(current, 'no' if defense == 'rescission' else 'yes')
    assert current.current == skip_node
    assert 'skip' in current.page()['title']
    assert not TREE.node(skip_node).selection_checkboxes
    current = step(current, skip)
    assert current.current == (DEFENSES[defense]['summary'] if skip == 'yes' else following)
    assert current.session.checkbox_selections.get(defense, {}).get('main') != 'include'


def test_unknown_mitigation_contact_offers_a_choice_without_inventing_a_no():
    current = reach(start('failure_to_mitigate'), 'mitigation_settlement')
    current = step(step(current, 'no'), 'no')
    assert current.current == 'mitigation_contact'
    current = step(current, 'unknown')
    assert current.current == 'mitigation_second_checkbox'
    assert current.session.defense_answers['mitigation_contact'] == 'unknown'
    assert 'To your knowledge' in ' '.join(current.page()['body'])
    assert not current.session.defense_open_questions


def test_common_counts_negative_answers_offer_all_five_independent_choices():
    current = reach(start('common_counts', guided_suit_type='both'), 'common_counts_first_checkbox')
    for node, value in [('common_counts_first_checkbox', 'no'), ('common_counts_renege', 'no'),
                        ('common_counts_second_checkbox', 'yes'), ('common_counts_insurance', 'no'),
                        ('common_counts_third_checkbox', 'no'), ('common_counts_fourth_checkbox', 'no'),
                        ('common_counts_fifth_checkbox', 'no')]:
        assert current.current == node
        current = step(current, value)
    assert current.current == DEFENSES['common_counts']['summary']
    assert current.session.checkbox_selections['common_counts'] == {
        'first': 'exclude', 'second': 'include', 'third': 'exclude', 'fourth': 'exclude', 'fifth': 'exclude', 'main': 'include'}


def test_both_explicitly_missing_dates_offer_the_recent_debt_argument():
    current = reach(start('failure_to_state_cause', guided_suit_type='common',
                          guided_payment_date='missing', guided_breach_date='missing'), 'cause_recent_debt_choice')
    assert 'does not include a last payment date or breach date' in ' '.join(current.page()['body'])
    current = step(current, 'yes')
    assert current.session.checkbox_selections['failure_to_state_cause']['common_third_recent_debt'] == 'include'


def test_capacity_uncertain_disclosure_remains_unresolved_and_nonselecting():
    current = reach(start('capacity'), 'capacity_minor')
    current = step(step(step(current, 'no'), 'yes'), 'unknown')
    assert current.current == 'capacity_disclosure_uncertain_help'
    assert current.session.defense_open_questions
    assert current.session.checkbox_selections.get('capacity', {}).get('main') is None
    assert step(current, 'retry').current == 'capacity_disclosure'


def test_editing_negative_checkbox_retains_facts_and_recalculates_parent():
    current = reach(start('failure_to_mitigate'), 'mitigation_settlement')
    current = step(step(current, 'no'), 'yes')
    current = step(step(current, 'yes'), 'no')
    assert current.current == DEFENSES['failure_to_mitigate']['summary']
    index = next(i for i, a in enumerate(current.history) if a.node_id == 'mitigation_first_no')
    current = edit_review({}, GuidedEditRequest(history=current.history, debug_section=current.debug_section,
                                               edit_index=index, value='no'))
    assert current.session.defense_answers['mitigation_settlement'] == 'no'
    assert current.session.checkbox_selections['failure_to_mitigate']['first'] == 'exclude'
    assert current.session.checkbox_selections['failure_to_mitigate']['main'] == 'exclude'


def test_editing_capacity_skip_reverses_only_the_explicit_checkbox_choice():
    current = reach(start('capacity'), 'capacity_minor')
    current = step(step(step(current, 'no'), 'no'), 'yes')
    assert current.session.checkbox_selections['capacity']['main'] == 'exclude'
    index = next(i for i, a in enumerate(current.history) if a.node_id == 'capacity_finish')
    current = edit_review({}, GuidedEditRequest(history=current.history, debug_section=current.debug_section,
                                               edit_index=index, value='no'))
    assert current.session.checkbox_selections['capacity']['main'] == 'include'
    assert current.session.defense_answers['capacity_minor'] == 'no'
    assert current.session.defense_answers['capacity_incapacitated'] == 'no'
    assert current.session.defense_answers['capacity_finish'] == 'no'


@pytest.mark.parametrize('node', ['rescission_no_request', 'consideration_used'])
def test_uncertain_skip_or_checkbox_returns_to_the_same_pending_choice(node):
    defense, question, answer = ('rescission', 'rescission_request_close', 'no') if node.startswith('rescission') else (
        'lack_of_consideration', 'consideration_used_card', 'yes')
    current = step(reach(start(defense), question), answer)
    current = step(current, 'unknown')
    assert current.session.defense_open_questions
    assert current.session.checkbox_selections.get(defense, {}).get('main') is None
    assert step(current, 'retry').current == node


def test_capacity_skip_button_labels_match_the_recorded_polarity():
    current = reach(start('capacity'), 'capacity_minor')
    current = step(step(current, 'no'), 'no')
    labels = {o['value']: o['label'] for o in current.page()['options']}
    assert labels['yes'] == 'Yes, skip a Capacity defense'
    assert labels['no'] == 'No, do not skip a Capacity defense'


def test_declined_defenses_do_not_restate_unselected_facts_as_absent():
    current = reach(start('common_counts', guided_suit_type='both'), 'common_counts_fourth_checkbox')
    assert 'you chose not to check off the Identity Theft defense' in ' '.join(current.page()['body'])
    assert 'nobody stole' not in current.page()['help_text']
    current = step(current, 'no')
    assert 'you chose not to check off the Fraud' in ' '.join(current.page()['body'])
    assert 'nobody gave' not in current.page()['help_text']


def test_the_revised_intended_user_question_is_visible_beside_the_older_heading():
    current = reach(start('lack_of_consideration'), 'consideration_other_user')
    assert 'another person who used it?' in ' '.join(current.page()['body'])
    assert 'another person who used it?' in current.chat_node().question


def test_missing_payment_and_unknown_breach_date_require_intake_clarification():
    current = reach(start('failure_to_state_cause', guided_creditor_type='original',
                          guided_suit_type='common', guided_payment_date='missing',
                          guided_breach_date='unknown'), 'guided_breach_date')
    assert current.pending_preliminary_route == 'cause_recent_debt_gate'
    assert 'common_third_recent_debt' not in current.session.checkbox_selections.get('failure_to_state_cause', {})
    assert step(current, 'unknown').current == 'guided_breach_date'


def test_collection_records_capacity_skip_no_as_the_raw_answer_and_included_defense(tmp_path):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from test_guided_november_scripts import reach as normal_reach, submit
    from test_research_collection import context, rows
    module = runpy.run_path(str(ROOT / 'scripts/run_clickthrough.py'))
    client = TestClient(module['create_app'](collection_dir=tmp_path))
    current = submit(normal_reach('capacity'), 'continue', 'no', 'no')
    assert current.current == 'capacity_finish'
    sid = str(uuid4())
    history = [a.model_dump(mode='json') for a in current.history]
    assert client.post('/api/state', json={'session_id': sid, 'history': history}).status_code == 200
    response = client.post('/api/advance', json={'history': history, 'value': 'no', 'collection': context(sid)})
    assert response.status_code == 200, response.text
    assert rows(tmp_path, 'defenses.csv')[0]['DEFENSE.capacity.CHECKED'] == 'Yes'
    events = [r for r in rows(tmp_path, 'responses.csv') if r['RESPONSE.ITEM.ID'] == 'capacity_finish']
    assert events[-1]['RESPONSE.ITEM.VALUE'] == 'no'
    assert events[-1]['RESPONSE.EVENT.TYPE'] == 'First submission'


@pytest.mark.parametrize('selected', ['yes', 'no'])
def test_personal_card_use_offers_a_checkbox_and_finishes_without_other_user_questions(selected):
    current = reach(start('lack_of_consideration'), 'consideration_used_card')
    current = step(current, 'yes')
    assert current.current == 'consideration_used'
    page = current.page()
    assert page['title'] == 'Do you want to raise a Lack of Consideration defense?'
    assert 'You said you’ve used the card' in ' '.join(page['body'])
    assert 'skip' not in page['options'][0]['label']
    current = step(current, selected)
    assert current.current == DEFENSES['lack_of_consideration']['summary']
    assert current.session.checkbox_selections['lack_of_consideration']['main'] == ('include' if selected == 'yes' else 'exclude')
    assert not any(a.node_id == 'consideration_other_user' for a in current.history)


def test_editing_personal_card_use_invalidates_its_box_and_requires_the_other_user_answer():
    current = reach(start('lack_of_consideration'), 'consideration_used_card')
    current = step(step(current, 'yes'), 'yes')
    index = next(i for i, a in enumerate(current.history) if a.node_id == 'consideration_used_card')
    current = edit_review({}, GuidedEditRequest(history=current.history, debug_section=current.debug_section,
                                               edit_index=index, value='no'))
    assert current.current == 'consideration_other_user'
    assert current.session.checkbox_selections.get('lack_of_consideration', {}).get('main') is None
    assert not any(a.node_id == 'consideration_used' for a in current.history)
    current = step(current, 'no')
    assert current.current == 'lack_of_consideration_decision'
    assert 'neither you nor intended users actually used the card' in ' '.join(current.page()['body'])


def test_replaced_word_sources_preserve_the_initial_copies_and_correct_intake_meanings():
    module = runpy.run_path(str(ROOT / 'scripts/extract_script_formatting.py'))
    archive = ROOT / 'docs/source-material/2026-12-13/archive/initial'
    for source, digest in [('2026.12.13 Affirmative-Defense-Scripts.docx', '87d4515b17010c888378ef554c2403130acc5418c7b22bc8270492636166886b'),
                           ('2026.12.13 Preliminary-Question-Fields.docx', '98b99ce29906d72a9ff814e94366aa66e447e9571c78df38a655996529364d14')]:
        assert hashlib.sha256((archive / source).read_bytes()).hexdigest() == digest
    from zipfile import ZipFile
    with ZipFile(ROOT / PRELIMINARY['source']) as document:
        root = module['accepted_xml'](document.read('word/document.xml'))
    text = ' '.join(n.text or '' for n in root.findall('.//w:t', module['NS']))
    assert 'This field asks whether you recognize the account you’re being sued over.' in text
    assert 'This field asks if you opened your account with the party orally, without a written contract.' in text
    assert 'This field asks if you orally changed your contract' not in text
    assert PRELIMINARY['fields']['guided_recognize']['title'] == 'Do you recognize this account as one you opened?'
    assert PRELIMINARY['fields']['guided_oral']['title'] == 'Did you open this account orally, with no written contract?'


@pytest.mark.parametrize('selected', ['yes', 'no'])
def test_collection_records_the_clarified_personal_use_checkbox_as_an_explicit_choice(tmp_path, selected):
    from uuid import uuid4
    from fastapi.testclient import TestClient
    from test_guided_november_scripts import reach as normal_reach, submit
    from test_research_collection import context, rows
    module = runpy.run_path(str(ROOT / 'scripts/run_clickthrough.py'))
    client = TestClient(module['create_app'](collection_dir=tmp_path))
    current = submit(normal_reach('lack_of_consideration'), 'yes')
    assert current.current == 'consideration_used'
    sid = str(uuid4())
    history = [a.model_dump(mode='json') for a in current.history]
    assert client.post('/api/state', json={'session_id': sid, 'history': history}).status_code == 200
    response = client.post('/api/advance', json={'history': history, 'value': selected, 'collection': context(sid)})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['page']['node_id'] == DEFENSES['lack_of_consideration']['summary']
    assert not any(a['node_id'] == 'consideration_other_user' for a in result['history'])
    assert rows(tmp_path, 'defenses.csv')[0]['DEFENSE.lack_of_consideration.CHECKED'] == ('Yes' if selected == 'yes' else 'No')
    events = [r for r in rows(tmp_path, 'responses.csv') if r['RESPONSE.ITEM.ID'] == 'consideration_used']
    assert events[-1]['RESPONSE.ITEM.VALUE'] == selected
    assert events[-1]['RESPONSE.EVENT.TYPE'] == 'First submission'


def test_common_counts_declined_defense_restatements_match_the_replacement_source():
    source_text = {p['text'] for p in SOURCE_FORMATTING['paragraphs']}
    for node, defense in [('common_counts_fourth_checkbox', 'Identity Theft'),
                          ('common_counts_fifth_checkbox', 'Fraud, Misrepresentation, and Concealment')]:
        variant = next(v for v in TREE.node(node).question_variants if v.equals == 'no')
        restatement = next(part for part in variant.text.split('\n\n') if part.startswith('Earlier,'))
        assert restatement in source_text
        assert f'chose not to check off the {defense} defense' in restatement

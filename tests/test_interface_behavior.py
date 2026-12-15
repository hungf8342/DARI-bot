"""Source-defined navigation, same-checkbox summaries, answer labels, and idle expiry."""
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from pathlib import Path
import json
import runpy
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from advocate_bot_qualtrics.practice_areas.consumer_debt import research_collection as research
from advocate_bot_qualtrics.practice_areas.consumer_debt.workflow import (
    COMPLETE, DEFENSES, INTERFACE, ClickthroughReview, GuidedAnswer, navigation_state,
)
from test_clickthrough_workflow import both_defenses_history, intake
from test_november14_revisions import start, reach, step
from test_research_collection import context, rows

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope='module')
def completed():
    return [a.model_dump(mode='json') for a in both_defenses_history()]


@pytest.fixture
def client(tmp_path):
    module = runpy.run_path(str(ROOT / 'scripts/run_clickthrough.py'))
    return TestClient(module['create_app'](collection_dir=tmp_path))


def test_completed_header_navigation_does_not_record_answers_or_skip_pending_questions(client, tmp_path):
    history = [a.model_dump(mode='json') for a in intake()]
    sid = str(uuid4())
    page = client.post('/api/state', json={'history': history, 'session_id': sid}).json()
    assert set(page['navigation']['targets']) == {'preliminary', 'statute_of_limitations', 'current'}
    count = len(rows(tmp_path, 'responses.csv'))
    for target in ('ambiguity', 'final_review'):
        assert client.post('/api/navigate', json={'history': history, 'target': target}).status_code == 422
    back = client.post('/api/navigate', json={'history': history, 'target': 'preliminary', 'session_id': sid}).json()
    assert back['page']['node_id'] == 'guided_preliminary_summary'
    assert back['page']['navigation']['show_current']
    assert back['page']['navigation']['frontier_section'] == 'statute_of_limitations'
    pending = client.post('/api/navigate', json={'history': history, 'target': 'current', 'session_id': sid}).json()
    assert pending['page']['node_id'] == page['node_id']
    assert len(rows(tmp_path, 'responses.csv')) == count
    assert client.post('/api/state', json={'history': history, 'cursor': len(history) + 1}).status_code == 422


def test_edit_from_final_review_can_return_directly_after_an_unchanged_path(client, tmp_path, completed):
    sid = str(uuid4())
    client.post('/api/state', json={'history': completed, 'session_id': sid})
    index = next(i for i, a in enumerate(completed) if a['node_id'] == 'ambiguity_decision')
    response = client.post('/api/edit', json={'history': completed, 'edit_index': index,
                                             'value': 'no', 'collection': context(sid)})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['page']['node_id'] == DEFENSES['ambiguity']['summary']
    assert result['cursor'] < len(result['history'])
    assert 'final_review' in result['page']['navigation']['targets']
    assert rows(tmp_path, 'sessions.csv')[0]['SESSION.COMPLETED'] == 'No'
    event_count = len(rows(tmp_path, 'responses.csv'))
    final = client.post('/api/navigate', json={**{k: result[k] for k in ('history', 'revision')},
                                             'target': 'final_review', 'session_id': sid})
    assert final.status_code == 200, final.text
    assert final.json()['page']['node_id'] == COMPLETE
    assert rows(tmp_path, 'sessions.csv')[0]['SESSION.COMPLETED'] == 'Yes'
    assert len(rows(tmp_path, 'responses.csv')) == event_count
    group = next(g for g in final.json()['page']['groups'] if g['section'] == 'Ambiguity')
    assert group['rows'][0]['checked'] is False


def test_changed_path_requires_its_new_question_before_final_navigation(client, completed):
    index = next(i for i, a in enumerate(completed) if a['node_id'] == 'guided_oral')
    response = client.post('/api/edit', json={'history': completed, 'edit_index': index, 'value': 'yes'})
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['page']['navigation']['frontier_node_id'] == 'sol_checkbox_second'
    assert 'final_review' not in result['page']['navigation']['targets']
    body = {k: result[k] for k in ('history', 'revision')}
    assert client.post('/api/navigate', json={**body, 'target': 'final_review'}).status_code == 422
    pending = client.post('/api/navigate', json={**body, 'target': 'current'}).json()
    assert pending['page']['node_id'] == 'sol_checkbox_second'


@pytest.mark.parametrize("stolen,recognized", [("yes", "yes"), ("yes", "no"), ("no", "no"), ("no", "yes")])
def test_identity_theft_always_offers_one_choice(stolen, recognized):
    current = reach(start("identity_theft", guided_recognize=recognized), "identity_stolen_card")
    current = step(current, stolen)
    assert current.current == "identity_theft_decision"
    if (stolen, recognized) == ("no", "yes"):
        assert "skip this argument" in " ".join(current.page()["body"])
    assert step(current, "no").current == DEFENSES["identity_theft"]["summary"]
    current = step(current, "yes")
    assert current.current == "identity_clinic_notice"
    current = step(current)
    assert current.current == DEFENSES["identity_theft"]["summary"]
    row, = current.page()["rows"]
    assert row["checked"]
    facts = {answer["node_id"] for answer in current.page()["review_answers"]}
    assert "identity_stolen_card" in facts
    assert ("guided_recognize" in facts) == (stolen == "no")
    assert "identity_theft_decision" not in facts
    assert "identity_clinic_notice" not in facts


@pytest.mark.parametrize("creditor", ["buyer", "original"])
@pytest.mark.parametrize("reported", ["yes", "no"])
def test_fraud_screen_uses_creditor_type_and_offers_one_choice_after_either_answer(creditor, reported):
    current = reach(start("fraud", guided_creditor_type=creditor), "fraud_hidden_facts")
    page = current.page()
    assert (" or " in page["title"].split("give you")[0]) == (creditor == "buyer")
    current = step(current, reported)
    assert current.current == "fraud_decision"
    expected = "You did not report" if reported == "no" else "may have hidden"
    assert expected in " ".join(current.page()["body"])
    current = step(current, "no")
    row, = current.page()["rows"]
    assert row["label"] == "Fraud, Misrepresentation, and Concealment"
    assert row["status"] == "Not selected"
    assert current.history[row["edit_index"]].node_id == "fraud_decision"
    assert current.session.defense_answers["fraud_hidden_facts"] == reported
    assert "fraud_decision" not in {answer["node_id"] for answer in current.page()["review_answers"]}


def test_fraud_uses_separate_screening_when_identity_theft_is_declined():
    current = reach(start("identity_theft", guided_recognize="no"), "identity_stolen_card")
    current = step(step(current, "no"), "no")
    assert reach(current, "fraud_hidden_facts").current == "fraud_hidden_facts"


@pytest.mark.parametrize("fraud_choice", ["yes", "no"])
def test_raising_identity_theft_offers_an_independent_fraud_choice(fraud_choice):
    current = reach(start("identity_theft"), "identity_stolen_card")
    current = step(step(current, "no"), "yes")
    current = reach(current, "fraud_linked_decision")
    page = current.page()
    assert page["title"] == "Do you want to raise a Fraud, Misrepresentation, and Concealment defense?"
    assert "You said earlier that you suspect identity theft" in " ".join(page["body"])
    assert page.get("default_value") is None
    assert {option["value"] for option in page["options"]} == {"yes", "no", "unknown"}
    current = step(current, "unknown")
    assert current.page()["title"] == "Ready to return to the pending question?"
    current = step(current)
    assert current.current == "fraud_linked_decision"
    current = step(current, fraud_choice)
    assert current.current == DEFENSES["fraud"]["summary"]
    row, = current.page()["rows"]
    assert row["checked"] == (fraud_choice == "yes")
    assert current.history[row["edit_index"]].node_id == "fraud_linked_decision"
    assert current.session.checkbox_selections["identity_theft"]["main"] == "include"
    assert not current.session.defense_open_questions
    assert not any(answer.node_id == "fraud_hidden_facts" for answer in current.history)


def test_previous_identity_and_fraud_pages_replay_recorded_answers():
    current = reach(start("identity_theft"), "identity_stolen_card")
    legacy = [
        GuidedAnswer(node_id="identity_stolen_card", value="no"),
        GuidedAnswer(node_id="identity_negative_choice", value="no"),
        GuidedAnswer(node_id="identity_recognized_choice", value="yes"),
        GuidedAnswer(node_id="identity_recognized_notice", value="continue"),
    ]
    replayed = ClickthroughReview(debug_section="identity_theft").replay(current.history + legacy)
    assert replayed.current == DEFENSES["identity_theft"]["summary"]
    assert replayed.page()["rows"][0]["checked"]
    assert len(replayed.page()["rows"][0]["choice_reasons"]) == 2

    current = reach(start("fraud"), "fraud_hidden_facts")
    legacy = [
        GuidedAnswer(node_id="fraud_hidden_facts", value="no"),
        GuidedAnswer(node_id="fraud_finish", value="continue"),
    ]
    replayed = ClickthroughReview(debug_section="fraud").replay(current.history + legacy)
    assert replayed.current == DEFENSES["fraud"]["summary"]
    assert replayed.page()["rows"][0]["status"] == "Not offered on this path"


def test_rescission_skip_is_editable_from_the_checklist_and_not_fact_review():
    current = reach(start('rescission'), 'rescission_request_close')
    current = step(step(current, 'no'), 'yes')
    current = reach(current, DEFENSES['rescission']['summary'])
    page = current.page()
    assert [item['id'] for item in page['rows']] == ['main']
    assert 'rescission_no_request' not in {item['node_id'] for item in page['review_answers']}
    choice, = page['rows'][0]['choice_reasons']
    assert current.history[choice['edit_index']].node_id == 'rescission_no_request'


def test_attachment_four_checklists_include_all_physical_checkboxes():
    current = ClickthroughReview()
    counts = {
        'statute_of_limitations': 4, 'standing_privity': 3, 'failure_to_state_cause': 11,
        'failure_to_mitigate': 3, 'common_counts': 7, 'excuse_breach': 6,
    }
    for defense in DEFENSES:
        rows = current._rows(defense)
        assert len({item['id'] for item in rows}) == len(rows) == counts.get(defense, 1)
    other = next(item for item in current._rows('common_counts') if item['id'] == 'other')
    assert not other['checked'] and other['edit_index'] is None


@pytest.mark.parametrize('defense,target', [('identity_theft', 'identity_stolen_card'), ('laches', 'laches'),
    ('failure_to_mitigate', 'mitigation_settlement'), ('capacity', 'capacity_minor'),
    ('lack_of_consideration', 'consideration_used_card')])
def test_answer_buttons_are_capitalized_and_descriptive(defense, target):
    page = reach(start(defense), target).page()
    for option in page['options']:
        assert option['label'][0].isupper()
        assert option['label'].rstrip('.') not in {'Yes', 'No', 'Not sure'}


@pytest.mark.parametrize('node,yes,no', [
    ('mitigation_first_checkbox',
     'Yes, argue that Example Bank declined my settlement offer before suing me',
     'No, do not argue that Example Bank declined my settlement offer before suing me'),
    ('common_counts_first_checkbox',
     'Yes, argue that Example Bank did not give me credit for payments that I made',
     'No, do not argue that Example Bank did not give me credit for payments that I made'),
    ('common_counts_fourth_checkbox',
     'Yes, argue that someone may have stolen my identity to create this debt',
     'No, do not argue that someone may have stolen my identity to create this debt'),
    ('cause_breach_dates_choice',
     'Yes, argue that Example Bank failed to state both the last payment and breach date',
     'No, do not argue that Example Bank failed to state both the last payment and breach date'),
    ('sol_checkboxes_first_third',
     'Yes, raise a Statute of Limitations defense for California and Delaware written contracts',
     'No, do not raise a Statute of Limitations defense for California and Delaware written contracts'),
    ('capacity_finish', 'Yes, skip a Capacity defense', 'No, do not skip a Capacity defense'),
])
def test_checkbox_button_words_echo_the_screen_question(node, yes, no):
    current = ClickthroughReview().replay(intake())
    # Isolate presentation from whether this checkbox is offered for these facts.
    current.current = node
    before = deepcopy(current.session)
    page = current.page()
    labels = {o['value']: o['label'] for o in page['options']}
    assert labels['yes'] == yes
    assert labels['no'] == no
    assert set(labels) == {'yes', 'no', 'unknown'}
    assert current.session == before


def test_factual_labels_restate_the_question_without_introducing_card_use():
    page = reach(start('lack_of_consideration'), 'consideration_other_user').page()
    labels = {o['value']: o['label'] for o in page['options']}
    assert 'open the account explicitly for another person to use' in page['title']
    assert labels['yes'] == 'Yes, I opened the account explicitly for another person to use'
    assert labels['no'] == 'No, I did not open the account explicitly for another person to use'


@pytest.mark.parametrize('node', ['mitigation_contact', 'mitigation_settlement'])
@pytest.mark.parametrize('consolidation', ['yes', 'no'])
def test_factual_button_words_follow_the_active_consolidation_heading(node, consolidation):
    current = start('failure_to_mitigate', guided_consolidation=consolidation)
    current.current = node
    page = current.page()
    labels = {o['value']: o['label'] for o in page['options']}
    for value in ('yes', 'no'):
        assert ('debt consolidation company' in labels[value]) == (consolidation == 'yes')
        assert 'Example Bank' in labels[value]
    assert ('debt consolidation company' in page['title']) == (consolidation == 'yes')


def test_idle_expiry_preserves_answers_and_finalizes_unanswered_fields_as_na(tmp_path, monkeypatch):
    instant = datetime(2026, 12, 14, tzinfo=timezone.utc)
    monkeypatch.setattr(research, 'now', lambda: instant.isoformat(timespec='milliseconds'))
    collector = research.ResearchCollection(tmp_path)
    sid = uuid4()
    collector.start(sid)
    current = ClickthroughReview().replay(intake()[:2])
    collector.record(research.CollectionContext(**context(str(sid))), current, 'guided_case_number', '26CV-EXAMPLE')
    initial_version = rows(tmp_path, 'sessions.csv')[0]['SESSION.TREE.VERSION']
    instant += timedelta(hours=24)
    collector.expire_idle()
    assert rows(tmp_path, 'sessions.csv')[0]['SESSION.END.TIME'] == ''
    instant += timedelta(seconds=1)
    collector.expire_idle()
    assert rows(tmp_path, 'defenses.csv')[0]['DEFENSE.ambiguity.CHECKED'] == 'NA'
    events = rows(tmp_path, 'responses.csv')
    na = [e for e in events if e['RESPONSE.ITEM.VALUE'] == 'NA']
    assert na and all(e['RESPONSE.EVENT.TYPE'] == 'Program calculation' for e in na)
    with collector.connect() as db:
        data = json.loads(db.execute('SELECT data FROM sessions WHERE id=?', (str(sid),)).fetchone()[0])
    assert data['values']['CASE.NUMBER'] == '26CV-EXAMPLE'
    assert data['values']['PLAINTIFF'] == 'NA'
    assert data['session']['SESSION.TREE.VERSION'] == initial_version
    assert not collector.start(sid)
    collector.expire_idle()
    assert rows(tmp_path, 'responses.csv') == events
    new_sid = uuid4()
    assert collector.start(new_sid)
    with pytest.raises(research.SessionExpiredError):
        collector.record(research.CollectionContext(**context(str(sid))), current, 'guided_case_number', 'Changed')


def test_activity_extends_idle_deadline_and_expired_api_sessions_cannot_reopen(tmp_path, monkeypatch):
    instant = datetime(2026, 12, 14, tzinfo=timezone.utc)
    monkeypatch.setattr(research, 'now', lambda: instant.isoformat(timespec='milliseconds'))
    module = runpy.run_path(str(ROOT / 'scripts/run_clickthrough.py'))
    app = module['create_app'](collection_dir=tmp_path)
    client = TestClient(app)
    sid = str(uuid4())
    assert client.post('/api/state', json={'session_id': sid}).status_code == 200
    instant += timedelta(hours=23)
    assert client.post('/api/collection/activity', json={'session_id': sid}).status_code == 200
    instant += timedelta(hours=23)
    app.state.collection.expire_idle()
    assert rows(tmp_path, 'sessions.csv')[0]['SESSION.END.TIME'] == ''
    instant += timedelta(hours=1, seconds=1)
    assert client.post('/api/state', json={'session_id': sid}).status_code == 409
    assert client.post('/api/collection/activity', json={'session_id': sid}).status_code == 409
    assert rows(tmp_path, 'sessions.csv')[0]['SESSION.END.TIME']


def test_interface_source_changes_version_without_rewriting_historical_records(tmp_path, monkeypatch):
    collector = research.ResearchCollection(tmp_path)
    sid = uuid4(); collector.start(sid)
    historical = deepcopy(rows(tmp_path, 'sessions.csv'))
    original = Path.read_bytes
    monkeypatch.setattr(Path, 'read_bytes', lambda p: original(p) + (b'new interface revision' if str(p).endswith('Interface-Behavior.docx') else b''))
    revised = research.ResearchCollection(tmp_path)
    assert revised.version != collector.version
    assert rows(tmp_path, 'sessions.csv') == historical


def test_server_startup_expires_closed_browser_records_without_rewriting_legacy_rows(tmp_path, monkeypatch):
    instant = datetime(2026, 12, 14, tzinfo=timezone.utc)
    monkeypatch.setattr(research, 'now', lambda: instant.isoformat(timespec='milliseconds'))
    collector = research.ResearchCollection(tmp_path)
    active, legacy = uuid4(), uuid4()
    collector.start(active); collector.start(legacy)
    with collector.connect() as db:
        data = json.loads(db.execute('SELECT data FROM sessions WHERE id=?', (str(legacy),)).fetchone()[0])
        data.pop('last_activity_at')
        collector.save(db, legacy, data)
    old_legacy = next(r for r in rows(tmp_path, 'sessions.csv') if r['SESSION.ID'] == str(legacy))
    instant += timedelta(hours=25)
    restarted = research.ResearchCollection(tmp_path)
    result = {r['SESSION.ID']: r for r in rows(tmp_path, 'sessions.csv')}
    assert result[str(active)]['SESSION.END.TIME']
    assert result[str(legacy)] == old_legacy
    assert not restarted.start(active)


def test_an_expired_session_rejects_even_a_previously_recorded_event_id(tmp_path, monkeypatch):
    instant = datetime(2026, 12, 14, tzinfo=timezone.utc)
    monkeypatch.setattr(research, 'now', lambda: instant.isoformat(timespec='milliseconds'))
    collector = research.ResearchCollection(tmp_path)
    sid = uuid4(); collector.start(sid)
    current = ClickthroughReview().replay(intake()[:2])
    event = research.CollectionContext(**context(str(sid)))
    collector.record(event, current, 'guided_case_number', '26CV-EXAMPLE')
    instant += timedelta(hours=25)
    with pytest.raises(research.SessionExpiredError):
        collector.record(event, current, 'guided_case_number', '26CV-EXAMPLE')


def test_idle_finalization_keeps_an_already_recorded_browser_exit_time(tmp_path, monkeypatch):
    instant = datetime(2026, 12, 14, tzinfo=timezone.utc)
    monkeypatch.setattr(research, 'now', lambda: instant.isoformat(timespec='milliseconds'))
    collector = research.ResearchCollection(tmp_path)
    sid = uuid4(); collector.start(sid)
    instant += timedelta(hours=1)
    collector.end(sid)
    closed_at = rows(tmp_path, 'sessions.csv')[0]['SESSION.END.TIME']
    instant += timedelta(hours=24)
    collector.expire_idle()
    assert rows(tmp_path, 'sessions.csv')[0]['SESSION.END.TIME'] == closed_at
    assert rows(tmp_path, 'defenses.csv')[0]['DEFENSE.ambiguity.CHECKED'] == 'NA'


def test_debug_activity_and_navigation_never_create_collection_records(tmp_path):
    module = runpy.run_path(str(ROOT / 'scripts/run_clickthrough.py'))
    directory = tmp_path / 'debug-collection'
    client = TestClient(module['create_app'](debug=True, collection_dir=directory))
    sid = str(uuid4())
    assert client.post('/api/collection/activity', json={'session_id': sid}).json() == {'saved': False, 'debug_mode': True}
    assert client.post('/api/state', json={'session_id': sid}).status_code == 200
    assert client.post('/api/navigate', json={'session_id': sid, 'target': 'current'}).status_code == 200
    assert not directory.exists()

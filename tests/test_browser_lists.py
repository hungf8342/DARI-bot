"""Check list preservation through the browser's full page-rendering path."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from advocate_bot_qualtrics.practice_areas.consumer_debt.debug_navigation import jump_to_section
from advocate_bot_qualtrics.practice_areas.consumer_debt.workflow import ClickthroughReview, DEFENSES
from test_guided_november_scripts import reach, submit


@pytest.mark.skipif(shutil.which('node') is None, reason='Node is needed for the browser rendering harness')
def test_page_render_preserves_source_lists_in_every_defense_and_only_removes_reminder_paragraphs():
    pages = []
    for defense in DEFENSES:
        page = jump_to_section(ClickthroughReview(), defense).page()
        if any(block['type'] == 'list' for block in page['body_blocks']):
            pages.append(page)
    pages.extend([
        submit(reach('laches'), 'no', 'no', 'yes').page(),
        submit(reach('tender_payment'), 'unknown').page(),
    ])
    # Also exercise ordered/nested lists and confirmation-reminder deduplication.
    synthetic = dict(pages[0], node_id='ordered-nested-list', body=['Before.', 'After.'], body_blocks=[
        {'type': 'paragraph', 'text': 'Before.'},
        {'type': 'list', 'ordered': True, 'items': [
            {'text': 'First', 'children': [{'type': 'list', 'ordered': False, 'items': [{'text': 'Nested'}]}]},
            {'text': 'Second'},
        ]},
        {'type': 'paragraph', 'text': 'After.'},
    ])
    pages.append(synthetic)
    pages.append(dict(synthetic, node_id='list-with-reminder', confirmation_reminder='Check the main checkbox.',
                      body=[*synthetic['body'], 'Check the main checkbox.'],
                      body_blocks=[*synthetic['body_blocks'], {'type': 'paragraph', 'text': 'Check the main checkbox.'}]))
    script = r'''
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const fixtures = JSON.parse(fs.readFileSync(0, 'utf8'));
const nodes = new Map();
function makeNode(tagName) {return {
  tagName, children:[], listeners:{}, validity:{valid:true},
  append(...children) {this.children.push(...children);},
  replaceChildren(...children) {this.children=children;},
  addEventListener(type, handler) {this.listeners[type]=handler;},
  setAttribute() {}, focus() {}, close() {},
};}
function node(id) {if(!nodes.has(id))nodes.set(id,makeNode('div'));return nodes.get(id);}
const context = vm.createContext({
  setTimeout, clearTimeout, AbortController,
  document: {
    getElementById(id) {return ['date-answer','text-answer'].includes(id)?null:node(id);},
    createElement:makeNode,
    querySelector() {return null;}, querySelectorAll() {return [];}, addEventListener() {},
  },
  window:{addEventListener() {},scrollTo() {}},
  sessionStorage:{getItem() {return null;},setItem() {}},
  crypto:{randomUUID() {return 'render-test';}},
  fetch() {return new Promise(()=>{});},
});
vm.runInContext(fs.readFileSync('scripts/assets/clickthrough/app.js','utf8'),context);
vm.runInContext(`renderVisual=()=>{};inputControls=()=>{};detailsRows=()=>element('div');
                 renderChat=()=>{};updateAnswerResponse=()=>{};`,context);
function actual(n) {return {tag:n.tagName,text:n.textContent||'',children:n.children.map(actual)};}
function expected(block) {
  if(block.type==='paragraph')return {tag:'p',text:block.text,children:[]};
  return {tag:block.ordered?'ol':'ul',text:'',children:block.items.map(item=>({
    tag:'li',text:item.text,children:(item.children||[]).map(expected),
  }))};
}
for(const fixture of fixtures) {
  context.fixture=fixture;
  vm.runInContext('page=fixture;history=[];cursor=0;render(false);',context);
  const blocks=fixture.body_blocks.filter(block=>!(block.type==='paragraph'&&block.text===fixture.confirmation_reminder));
  assert.deepEqual(node('body').children.map(actual),blocks.map(expected),fixture.node_id);
}
const ambiguity=fixtures.find(p=>p.node_id==='ambiguity_decision');
context.fixture=ambiguity;
vm.runInContext('page=fixture;render(false);',context);
const bullets=node('body').children.find(n=>n.tagName==='ul');
assert.deepEqual(bullets.children.map(n=>n.textContent),[
  'the complaint; or','the amount of money you are being sued for',
]);
'''
    result = subprocess.run(['node', '-e', script], cwd=Path(__file__).resolve().parents[1],
                            input=json.dumps(pages), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr

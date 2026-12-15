"""Run actual browser navigation and idle-reset handlers without real-time waits."""
import json
from pathlib import Path
import shutil
import subprocess

import pytest

from advocate_bot_qualtrics.practice_areas.consumer_debt.workflow import ClickthroughReview

ROOT = Path(__file__).resolve().parents[1]

HARNESS = r'''
const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
let clock=Date.UTC(2026,11,14),answer='yes';
const nodes=new Map(),requests=[],stored=new Map(),listeners=new Map();
function makeNode(tagName='div') {return {
  tagName,children:[],listeners:{},validity:{valid:true},hidden:false,
  append(...n){this.children.push(...n);},replaceChildren(...n){this.children=n;},
  classes:new Set(),get classList(){return {toggle:(name,on)=>on?this.classes.add(name):this.classes.delete(name)};},
  setAttribute(){},removeAttribute(){},focus(){},close(){},addEventListener(t,f){this.listeners[t]=f;},
  querySelector(selector){return selector==='button'?this.children.find(n=>n.tagName==='button'):this.children.at(-1);},
};}
function node(id){if(!nodes.has(id))nodes.set(id,makeNode());return nodes.get(id);}
const progress=['ambiguity','final_review','current'].map(section=>{
 const n=makeNode('li');n.dataset={section};const label=makeNode('span');label.textContent=section;
 n.append(makeNode('span'),label);return n;
});
let welcome=JSON.parse(fs.readFileSync(0,'utf8'));
let responseFor=(path,data)=>path==='/api/state'?welcome:{saved:true};
const context=vm.createContext({
 Date:class extends Date {constructor(...args){super(...(args.length?args:[clock]));}static now(){return clock;}},
 setTimeout,clearTimeout,AbortController,
 document:{
  getElementById(id){return ['date-answer','text-answer'].includes(id)?null:node(id);},createElement:makeNode,
  querySelector(selector){return selector.includes('input[name=')&&answer?{value:answer}:null;},
  querySelectorAll(selector){return selector==='[data-section]'?progress:[];},
  addEventListener(type,handler){listeners.set(type,handler);},
 },
 window:{addEventListener(){},scrollTo(){}},
 sessionStorage:{getItem(k){return stored.get(k)||null;},setItem(k,v){stored.set(k,v);}},
 crypto:{randomUUID(){return 'fresh-session-'+requests.length;}},
 fetch(path,options){const data=JSON.parse(options.body);requests.push({path,data});const result=responseFor(path,data);return Promise.resolve({ok:true,status:200,json:async()=>result});},
});
function run(code){return vm.runInContext(code,context);}
async function settle(){for(let i=0;i<25;i++)await Promise.resolve();}
vm.runInContext(fs.readFileSync('scripts/assets/clickthrough/app.js','utf8'),context);
'''


def run_browser(script):
    result = subprocess.run(['node', '-e', HARNESS + script], cwd=ROOT,
                            input=json.dumps(ClickthroughReview().page()), capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


@pytest.mark.skipif(shutil.which('node') is None, reason='Node is required for browser tests')
def test_header_navigation_returns_to_saved_frontier_and_blocks_unsaved_edits():
    run_browser(r'''
(async()=>{
 await settle();
 run(`history=[{node_id:'old',value:'yes'},{node_id:'editing',value:'yes'}];cursor=1;
      page={...page,node_id:'editing',input_type:'choice',navigation:{targets:{ambiguity:0,current:2},show_current:true,frontier_section:'ambiguity'}};
      renderNavigation();`);
 assert.equal(progress[0].querySelector('button').disabled,false);
 assert.equal(progress[0].classes.has('pending'),true);
 assert.equal(progress[1].classes.has('pending'),false);
 assert.equal(progress[1].querySelector('button').disabled,true);
 assert.equal(progress[2].hidden,false);
 const count=requests.length;answer='no';
 await progress[2].querySelector('button').onclick();
 assert.equal(requests.length,count);
 assert.match(node('form-error').textContent,/Next to save/);
 answer='yes';responseFor=(path,data)=>({cursor:2,page:{...welcome,node_id:'pending',navigation:{targets:{ambiguity:0,current:2},show_current:false}}});
 await progress[2].querySelector('button').onclick();
 assert.equal(requests.at(-1).path,'/api/navigate');assert.equal(requests.at(-1).data.target,'current');
 assert.equal(requests.at(-1).data.history.length,2);
 assert.equal(run('cursor'),2);assert.equal(run('history.length'),2);
 run(`page.navigation={targets:{ambiguity:0,final_review:2},show_current:false};renderNavigation();`);
 assert.equal(progress[1].querySelector('button').disabled,false);
 responseFor=()=>({cursor:2,page:{...welcome,node_id:'guided_sol_complete',input_type:'complete',navigation:{targets:{final_review:2},show_current:false}}});
 await progress[1].querySelector('button').onclick();
 assert.equal(requests.at(-1).data.target,'final_review');assert.equal(run('page.node_id'),'guided_sol_complete');
 assert.equal(requests.some(r=>r.path==='/api/edit'||r.path==='/api/advance'),false);
})().catch(e=>{console.error(e);process.exitCode=1;});
''')


@pytest.mark.skipif(shutil.which('node') is None, reason='Node is required for browser tests')
def test_idle_expiry_clears_answers_edits_and_chat_without_creating_repeated_empty_records():
    run_browser(r'''
(async()=>{
 await settle();
 run(`history=[{node_id:'private-answer',value:'saved'}];cursor=1;revision={saved_answers:[{answer:{value:'old'}}]};
      drafts.set('private','draft');conversations.set('private',[{content:'private chat'}]);sessionId='old-session';
      save();`);
 clock+=24*60*60*1000;assert.equal(run('idleExpired()'),false);
 clock+=1;
 let prevented=false;
 listeners.get('pointerdown')({preventDefault(){prevented=true;},stopPropagation(){}});
 await settle();
 assert.equal(prevented,true);assert.equal(run('history.length'),0);assert.equal(run('cursor'),0);
 assert.equal(run('revision'),null);assert.equal(run('drafts.size'),0);assert.equal(run('conversations.size'),0);
 assert.notEqual(run('sessionId'),'old-session');assert.equal(run('sessionDormant'),true);
 assert.equal(requests.some(r=>r.path==='/api/collection/activity'&&r.data.session_id==='old-session'),true);
 assert.equal(requests.at(-1).path,'/api/state');assert.equal(requests.at(-1).data.session_id,null);
 const saved=JSON.parse([...stored.values()].at(-1));assert.deepEqual(saved.history,[]);assert.equal(saved.revision,null);
 assert.match(node('form-error').textContent,/24 hours/);
 clock+=48*60*60*1000;assert.equal(run('idleExpired()'),false);
})().catch(e=>{console.error(e);process.exitCode=1;});
''')

// Local UI logic fixtures only. No data requests or production frames.
'use strict';
const assert = require('node:assert/strict');
const test = require('node:test');
const {turningPoints,leaders,span,question,evaluate,findStock,endpointExercise} = require('../app/web/static/market_replay.js');

function frame(leader='甲', up=500){
  const sectors=[leader,leader==='甲'?'乙':'甲'].map((name,i)=>({
    name,mid:2-i,avg:2-i,n:10,up:6,mapped:10,
    stocks:[{name:'同名',code:name==='甲'?'a':'b',pct:1+i}]
  }));
  return {kind:'l1',n:1000,total:1100,mapping:'week',sectors,themes:[],mid:1,up,indices:{}};
}
function day(){
  return [null,...Array.from({length:48},()=>frame()),null];
}
const cuts=data=>turningPoints(data,'sectors');

test('a confirmed change is dated on the second observation and never crosses lunch',()=>{
  const list=day();
  list[6]=frame('乙');
  assert.deepEqual(cuts(list),[]);
  list[7]=frame('乙');
  assert.equal(cuts(list)[0].label,'领涨切换');
  assert.equal(cuts(list)[0].i,7);
  list[7]=null;
  for(let i=25;i<=48;i++)list[i]=frame('乙',200);
  assert.deepEqual(cuts(list),[]);
  list[12].sectors[0].mid=1;
  for(let i=13;i<=24;i++)list[i]=frame('乙');
  assert.deepEqual(cuts(list),[]);
});
test('missing slots, changed mapping or sample breaks cannot become a highlight',()=>{
  for(const variant of [null,{...frame(),mapping:'other'}, {...frame(),n:800}, {...frame(),total:1300}]){
    const list=day();list[2]=variant;
    assert.deepEqual(cuts(list),[]);
  }
  const list=day();list[2].up=620;list[1].indices.上证=.8;list[2].indices.上证=.3;
  assert.equal(cuts(list)[0].label,'指数与广度背离');
  list[1].indices={};
  assert.equal(cuts(list)[0].label,'上涨面扩大');
});
test('recognize expanding or narrowing participation and limit repeated jump buttons',()=>{
  const list=day();
  list[3].sectors[0].up=3;
  list[9].sectors[0].mid=3;
  list[9].sectors[0].up=8;
  assert.deepEqual(cuts(list).map(x=>x.label),['前排分化','板块扩散']);
  list.forEach((f,i)=>{if(f)f.up=i%2?600:400;});
  const result=cuts(list);
  assert.equal(result.length,4);
  assert(result.every((e,i)=>!i||e.i-result[i-1].i>=4));
});
test('most firsts use recorded denominators and neither ties nor mixed classifications elect a leader',()=>{
  const list=day();
  list[1]=null;list[2]=frame('乙');
  for(let i=13;i<19;i++)list[i]=frame('乙');
  list[28].mapping='other';
  for(let i=37;i<=48;i++)list[i]=null;
  const p=leaders(list,'sectors');
  assert.equal(p[0].observed,11);assert.equal(p[0].winner.count,10);assert.equal(p[0].winner.at,12);
  assert.deepEqual(p.slice(1).map(x=>x.note),['并列','分类变化','无记录']);
  assert(p.slice(1).every(x=>!x.winner));
  assert(leaders(list,'themes').every(x=>!x.winner));
});
test('blind tasks use only intraday prompts with a complete same-session observation path',()=>{
  const list=day(),ask=i=>question(list[i],i,'sectors',null,null,'market');
  for(const i of [0,22,23,24,46,47,48,49])assert.equal(ask(i),null);
  for(const i of [1,21,25,45])assert.equal(evaluate(list,ask(i)).up,false);
  const q=ask(1);list[4].up=530;
  assert.deepEqual(evaluate(list,q),{start:50,finish:53,up:true});
  list[2]=null;
  assert.deepEqual(ask(1),q);assert.equal(evaluate(list,q),null);
  assert(!span(list,23,26));assert(!span(list,1,4));
});
test('follow exact codes and industry names across ranks, grade change relative to market',()=>{
  const list=day(),r=list[1].sectors[0],s=r.stocks[0];
  const ask=k=>question(list[1],1,'sectors',r,s,k);
  list[4]=frame('乙');list[4].mid=2.5;
  assert.equal(findStock(list[4],'a').pct,2);
  assert.equal(evaluate(list,ask('stock')).up,false);
  assert.equal(evaluate(list,ask('group')).finish,-1.5);
  list[2].sectors.shift();
  assert.equal(evaluate(list,ask('stock')),null);
  assert.equal(evaluate(list,ask('group')),null);
  list[2].stock=s;
  assert.equal(evaluate(list,ask('stock')).finish,-.5);
});

test('daily pairs are separate from session scores, never mixed with any intraday record',()=>{
  const list=Array(50).fill(null);
  list[0]={...frame(),kind:'open'};
  assert.equal(endpointExercise(list),null);
  list[49]={...frame('甲',250),kind:'close'};
  assert.deepEqual(endpointExercise(list),{start:50,finish:25});
  assert.equal(question(list[0],0,'sectors',null,null,'market'),null);
  list[12]=frame();
  assert.equal(endpointExercise(list),null);
});

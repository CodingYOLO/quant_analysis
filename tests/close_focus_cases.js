'use strict';
// Synthetic fixtures only, no network, storage or archives.
const assert=require('node:assert/strict');
const src=require('node:fs').readFileSync(__dirname+'/../app/web/static/close_wave.js','utf8');
const w=require('node:vm').runInNewContext(src+'\nCloseWave');
const code='0'.repeat(6)+'.SZ';
const event=(k,id='entry',qty='1.55',date='20260403')=>[id,code,k,'20260401',date,qty].join(',');
const book=rows=>w.capital([w.eventHeader,...rows].join('\n'),'20260401','20260430');
const all=Array.from(w.kinds,(k,i)=>event(k,'n'+i,(i+1)+'.55'));
assert.equal(book(all).balance,155+355-255-455);
assert.equal(book(all).total['增持'],155);
assert.equal(book(all.slice(1)).balance,null);
assert.equal(book([event('增持','k','1.55','20260331')]).skipped,1);
for(const invalid of [all[0],event('增持','a','0.123'),event('减持','a','-1'),
   event('预案'),event('回购','b','1','20260230'),event('IPO','b','1','20260501'),
   event('增发','v','99999999999999.99')]){
  assert.throws(()=>book([...all,invalid]));
}
const days=['20260407','20260408','20260409','20260410','20260413'];
const times='09:45 10:00 10:15 10:30 10:45 11:00 11:15 11:30 13:15 13:30 13:45 14:00 14:15 14:30 14:45 15:00'.split(' ');
function parse(n,gap=false,onlyLast=false,touchAt=79){
  const raw=[w.header];
  for(let s=0;s<n;s++){
    for(let i=0;i<80;i++){
      if((gap===true&&i===50)||i===gap)continue;
      const c=100+i;
      raw.push([String(s).padStart(6,'0')+'.SZ','MOCK',days[Math.floor(i/16)]+' '+times[i%16],c,c+1,(i===touchAt||i===48&&!onlyLast)?c-5:c-1,c,100,days[4]].join(','));
    }
  }
  return w.parse(raw.join('\n'),days).flatMap(s=>s.signals);
}
const first=parse(30);
assert.equal(first[0].regime,'过半');
assert.equal(first[0].breadth,'30/30');
assert.equal(parse(29)[0].regime,'样本不足');
const gap=w.review(parse(30,true))[0];
assert.equal(gap.gaps,30);
assert.equal(gap.rate,null);
const nearClose=w.review(parse(1,78,true,77))[0];
assert.equal(nearClose.gaps,1);
assert.equal(nearClose.pending,0);
// A continuous D must not re-trigger. Use a separate file for an end-of-window event.
assert.equal(first.length,30);
const pending=parse(30,false,true);
assert.equal(pending.length,30);
const r=w.review([...first,...pending])[0];
assert.equal(r.ok,30);assert.equal(r.pending,30);assert.equal(r.n,60);assert.equal(r.rate,100);
assert.ok(r.median>0);
assert.equal(w.review([{state:'K',signal:'K',after:0}])[0].fail,1);

// Isolated synthetic bars, no live or historical security values.
'use strict';
const assert=require('node:assert/strict');
const src=require('node:fs').readFileSync(__dirname+'/../app/web/static/close_wave.js','utf8');
const w=require('node:vm').runInNewContext(src+'\nCloseWave');
const days=['20260302','20260303','20260304','20260305','20260306'];
const times=['09:45','10:00','10:15','10:30','10:45','11:00','11:15','11:30','13:15','13:30','13:45','14:00','14:15','14:30','14:45','15:00'];
function rows(n=80,amount=300){
  const lines=[];
  for(let i=0;i<n;i++){
    const c=i<55?100+i:100;
    const low=i===48||i===49?145:c-1;
    lines.push(['0'.repeat(6)+'.SZ','MOCK',days[Math.floor(i/16)]+' '+times[i%16],c,c+1,low,c,i===48?amount:300,days.at(-1)].join(','));
  }
  return lines;
}
const check=a=>w.parse([w.header,...a].join('\n'),days)[0];
const x=check(rows());
assert.equal(x.signals.length,2);
assert.equal(x.code,x.end.code);
assert.equal(x.code,x.signals[0].code);
assert.equal(x.signals[0].signal,'D');
assert.equal(x.signals[0].ix,48);
assert.equal(x.signals[1].ix,55);
assert.equal(x.signals[1].signal,'K');
assert.equal(x.end.state,'观察');
assert.equal(x.signals[1].after,0);
assert.ok(x.signals[0].after>0);
const before=check(rows(49));
assert.equal(before.end.state,'待核');
assert.equal(before.signals[0].signal,'D');
assert.equal(before.signals[0].after,undefined);
assert.equal(check(rows(49,299)).signals.length,0);
assert.equal(check(rows().reverse()).signals[1].time,days[3]+' 11:30');
assert.equal(check(rows().filter((_,i)=>i!==56)).signals[1].after,undefined);
assert.equal(check(rows().filter((_,i)=>i!==56)).end.state,'待核');
assert.equal(check(rows().filter((_,i)=>i!==42)).signals.length,0);
const first=rows()[0];
for(const data of [[first,first],[first.replace('09:45','09:30')],[first.replace('09:45','12:45')],
    [first.replace(days[4],days[3])],[first.replace('101,99','99,101')],[first.replace(',300,',',0,')],[]]){
  assert.throws(()=>check(data));
}
assert.throws(()=>w.parse(w.header.replace('amount_yuan','amount')+'\n'+first,days));
assert.doesNotMatch(src,/\b(fetch|localStorage|sessionStorage|XMLHttpRequest|sendBeacon|WebSocket)\b/);

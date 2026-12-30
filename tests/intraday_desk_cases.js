// Run against the actual browser state machine, without a browser connection.
const assert=require('node:assert/strict');
const base=Date.parse("2026-06-16T10:00:00+08:00")/1000;
const pm=Date.parse("2026-06-16T14:31:00+08:00")/1000;
const model=window.makeDesk();
const testFrame=(ts,i=0)=>{
  const m={name:'行业',up:7,down:2,n:10,flat:1,rest:.4,avg:.5,median:.5,snapshot:12,
    windows:{'5':{change:.4,breadth:10}}};
  const q={code:'X',name:'样本',ts,volume:100+i,price:10.1,pct:1,state:'接近昨 MA20',
    ma:10,low:9.97,relative:.5,sector:'行业',moves:{'5':.01,'15':.5}};
  return {ok:true,session:'continuous',live:true,today:'20260616',
    status:{source:'全推',live:true,running:true},
    theme_focus:{stamp:ts,oldest:ts-20,newest:ts,available:true,market:m,sectors:[{...m}],rows:[],
       desk:{revision:'a',watch:{X:q},candidates:[{...q}]}},
    watch:[{ts_code:'X',name:'自选'},{ts_code:'X',name:'持仓',is_holding:true}]};
};
const step=d=>model.update(d,d.theme_focus.stamp);
const q=d=>d.theme_focus.desk.watch.X;
const phase=(avg,rest,up,breadth,change)=>model.phase({avg,rest,n:10,up,windows:{5:{change,breadth}}});
assert.equal(phase(1,-.1,3,7,.1),'前三集中');
assert.equal(phase(1,.2,6,-2,.1),'价升面窄');
assert.equal(phase(1,.2,6,8,.1),'扩散');
assert.equal(phase(1,.2,6,8,-.1),'价弱面宽');
for(const change of [{ok:false},{live:false},{lunch:true},{_replay_date:'x'},{session:'closed'},
 {today:'20260615'},{status:{source:'补价',live:true,running:true}}]){
  step(testFrame(base));
  assert.ok(step({...testFrame(base+10),...change}).reason);
  assert.equal(step(testFrame(base+20)).trace.length,1);
}
assert.ok(step(testFrame(pm+1800)).reason);
assert.ok(model.quality(testFrame(base),base+16));
assert.ok(model.quality(testFrame(base),base-3));
for(const corrupt of [{oldest:base-301},{newest:base-16},{newest:base+1},
 {available:false},{market:{...testFrame(base).theme_focus.market,n:9}}]){
  let d=testFrame(base);Object.assign(d.theme_focus,corrupt);assert.ok(step(d).reason);
}
const one=step(testFrame(base));
assert.equal(one.shortlist.length,0);
assert.equal(one.watch.length,1);assert.equal(one.watch[0].held,true);
assert.strictEqual(one,step(testFrame(base)));
let d=testFrame(base+10,1);
Object.assign(q(d),{price:9.9,state:'跌破昨 MA20'});
assert.equal(step(d).events.length,1);
assert.equal(step(d).events.length,1);
const altered=testFrame(base+20,2);
altered.theme_focus.desk.revision='b';
assert.equal(step(altered).events.length,0);
assert.equal(step(testFrame(base+50)).trace.length,1);
assert.equal(step(testFrame(pm)).shortlist.length,1);
for(const mutate of [
 d=>d.theme_focus.desk.candidates[0].moves={5:.3},
 d=>d.theme_focus.sectors[0].up=5,
 d=>d.theme_focus.sectors[0].rest=0,
 d=>d.theme_focus.market.snapshot=16,
 d=>d.theme_focus.desk.candidates[0].relative=-.4]){
  d=testFrame(pm);model.reset();mutate(d);
  assert.equal(step(d).shortlist.length,0);
}
model.reset();
let view;
for(let i=0;i<=60;i++){
  const item=testFrame(base+i*10,i);
  Object.assign(q(item),{volume:1000+Math.min(i,30)*10+Math.max(0,i-30)*5,
    price:i<30?10.2-i/300:i===43?9.98:10.1+(i-30)*.01,spread_bp:10+i/10});
  view=step(item);
  if(i===29)assert.equal(view.watch[0].eff,undefined);
  if(i===59)assert.equal(view.watch[0].volumeRate,undefined);
}
assert.equal(view.watch[0].volumeRate,.5);
assert.equal(view.watch[0].state,'缩量收回昨线');
assert.equal(view.watch[0].spreadChange,3);
assert.ok(view.watch[0].eff>0 && view.watch[0].eff<100);
const reset=testFrame(base+610);
assert.equal(step(reset).watch[0].eff,undefined);
const broken=testFrame(base+620);q(broken).ts=base+600;
assert.equal(step(broken).watch[0].risk,4);
const samples=Array.from({length:61},(_,i)=>({ts:base+10*i,price:10+i*.001,volume:i*20}));
assert.equal(model.metrics(samples,{ma:10}).reclaim,undefined);
assert.equal(model.metrics(samples,{ma:10}).eff,100);
samples[45].price=9.7;
assert.equal(model.metrics(samples,{ma:10}).reclaim,'深穿后收回');
samples[45].price=10;
assert.equal(model.metrics(samples,{ma:10}).reclaim,'触线收回');
for(const p of samples)p.volume=2;
assert.equal(model.metrics(samples,{ma:10}).eff,null);
model.reset();
for(let i=0;i<600;i++){
  const d=testFrame(base+i*8,i);
  q(d).state=i%2?'接近昨 MA20':'触线';
  view=step(d);
}
assert.equal(view.started,base);
assert.equal(view.events.length,120);assert.equal(view.trace.length,240);
assert.ok(view.tapes.get('X').length<=128);
assert.equal(step(testFrame(pm)).events.length,0);
model.reset();
const timeCheck=testFrame(base);
timeCheck.as_of='09:59:45';
timeCheck.market_volume={today_yi:30,live:true};
assert.equal(step(timeCheck).amount,30);
const stale=testFrame(base+10);
stale.as_of='09:59:45';
stale.market_volume={today_yi:31,live:true};
assert.equal(step(stale).amount,null);
model.reset();
for(let i=0;i<=31;i++){
  const d=testFrame(base+i*10,i);
  Object.assign(q(d),{resistance:10.2,price:i===22?10.25:10.1});
  view=step(d);
}
assert.equal(view.watch[0].state,'冲压回落');
assert.equal(view.events.filter(e=>e.personal&&e.to==='冲压回落').length,1);
model.reset();
step(testFrame(base));
for(let i=1;i<3;i++){
  const frame=testFrame(base+i*10,i);
  frame.theme_focus.market.rest=-1;
  const v=step(frame);
  assert.equal(v.events.filter(e=>e.title==='市场').length,i-1);
}

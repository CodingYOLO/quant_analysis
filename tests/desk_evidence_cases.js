// Synthetic paths. No network, identity, or browser storage.
const assert=require('node:assert/strict');
const {path,cycles,sector}=window.makeDeskEvidence();
function steps(after=12){
  let volume=100;
  return Array.from({length:61},(_,i)=>{
    volume+=i<=30?10:i<=45?4:after;
    return {ts:i*10,volume,price:i<=30?12-i/30:i<=45?11-(i-30)/15:10+(i-45)/25};
  });
}
function run(a,ma=10.15){return path(a,{ma,ts:600,price:a.at(-1).price});}
const a=steps(), good=run(a);
assert.equal(good.state,'yes');
assert.equal(good.guard,10.15);
assert.ok(good.band.lo>a.at(-1).price&&good.band.share>0&&good.band.share<=100);
assert.equal(run(steps(6)).state,'wait');
assert.equal(run(steps(),9.8).state,'wait');
assert.equal(run(steps(),10.9).state,'no');
const down=steps(4);
down.slice(45).forEach((p,i)=>p.price=10-i/100);
assert.match(run(down).note,/缩量仍创新低/);
for(const tape of [a.slice(1),a.filter(x=>x.ts<320||x.ts>350),a.map((x,i)=>i===44?{...x,volume:1}:x)]){
  assert.equal(run(tape).state,undefined);
}
assert.equal(sector({industry:{strong:true},checked:0})[0],'missing');
assert.equal(sector({industry:{strong:true},checked:2,strong:0})[0],'wait');
assert.equal(sector({industry:{strong:true},checked:2,strong:1})[0],'yes');
const daily={holds:true,supportive:true};
const signal={state:'形成中',side:1,intact:true};
const periods={structure:{signal,direction:1},turn:{confirmed:true},compatible:true};
assert.equal(cycles({daily})[0],'missing');
assert.equal(cycles({daily,periods})[0],'wait');
signal.state='已锁定';
assert.equal(cycles({daily,periods})[0],'yes');
signal.intact=false;
assert.equal(cycles({daily,periods})[0],'no');
signal.intact=true;periods.structure.counter={side:-1,intact:true};
assert.equal(cycles({daily,periods})[0],'no');
const {ceiling}=window.makeDeskEvidence();
const h={markers:{P85:11.,P95:11.01,high20:11.02,high60:13.,average:9.9}};
assert.deepEqual(ceiling(10,h,{lo:11.03,hi:11.07}).types,['筹码','前高','采样量带']);
assert.equal(ceiling(11.5,h,null).low,13);
assert.equal(ceiling(14,h,null),null);
assert.equal(ceiling(10,null,{lo:10.3,hi:10.4}).low,10.3);
assert.notEqual(run(steps(),10.4).state,'yes');
assert.match(run(steps(),null).note,/参考位缺失/);
assert.match(run(steps(),10.3).note,/深穿/);

/* AStock 15m v1. Local analysis only. No upload, provider, storage or intraday feed. */
const CloseWave = (() => {
  'use strict';
  const header = 'code,name,time,open,high,low,close,amount_yuan,qfq_anchor';
  const slots = ['09:45','10:00','10:15','10:30','10:45','11:00','11:15','11:30',
                 '13:15','13:30','13:45','14:00','14:15','14:30','14:45','15:00'];
  const avg = a => a.reduce((x,y)=>x+y,0)/a.length;
  function parse(text, days) {
    const lines = text.trim().split(/\r?\n/);
    if(lines.shift()!==header || !lines.length || lines.length>300000 || !days.length)
      throw Error('请核对表头与行数。每次限 1 至 30 万行。');
    const stocks = new Map(), axis = new Map();
    days.forEach((d,i)=>slots.forEach((t,j)=>axis.set(d+' '+t,16*i+j)));
    for (const [i,line] of lines.entries()) {
      const [code,name,time,o,h,l,c,v,anchor,...extra] = line.split(',').map(s=>s.trim());
      const ix = axis.get(time);
      const [open,high,low,close,amt] = [o,h,l,c,v].map(Number);
      if(!/^(?:6\d{5}\.SH|[03]\d{5}\.SZ|(?:[48]\d{5}|920\d{3})\.BJ)$/.test(code)
         || !name || name.length>32 || extra.length || anchor!==days.at(-1) || !Number.isInteger(ix)
         || ![o,h,l,c,v].every(s=>/^\d+(\.\d+)?$/.test(s) && +s>0 && +s<1e14)
         || low>Math.min(open,close) || high<Math.max(open,close))
        throw Error('第 '+(i+2)+' 行的证券、时间、复权锚点、价量或字段数不符，已停止计算。');
      if(!stocks.has(code)) stocks.set(code, {code,name,bars:new Map()});
      const s = stocks.get(code);
      if(s.name!==name || s.bars.has(ix)) throw Error('第 '+(i+2)+' 行重名冲突或时点重复。');
      s.bars.set(ix,{ix,time,open,high,low,close,amt});
    }
    return regimes([...stocks.values()].map(s=>analyse(s,days.length*16-1)));
  }

  // Reset after gaps. Relative turnover uses past sessions at this exact close time.
  function analyse({code,name,bars},last) {
    let run=[], signals=[], state='待核', end=null;
    for(const b of [...bars.values()].sort((a,b)=>a.ix-b.ix)){
      if(run.at(-1)?.ix!==b.ix-1){run=[];state='待核';}
      run.push(b);
      if(run.length>49)run.shift();
      if(run.length<49)continue;
      const prev=run.at(-2), mean=(n,offset=0)=>avg(run.slice(-n-offset,run.length-offset).map(x=>x.close));
      const fast=mean(5), support=mean(5,1), slow=mean(20), prevSlow=mean(20,1);
      const ratio=b.amt/avg([16,32,48].map(n=>run.at(-n-1).amt));
      const floor=Math.min(...run.slice(-6,-1).map(x=>x.low));
      const trend=fast>slow && slow>prevSlow;
      const reclaim=b.low<=support && b.close>support && b.close>fast && b.close>prev.close;
      const broken=b.close<slow && (b.close<floor || prev.close<prevSlow);
      const d=trend && reclaim && ratio>=1, k=broken && ratio>=1;
      const before=state;
      if(d)state='D';
      else if(k)state='K';
      else if(!((state==='D' && trend && b.close>=slow)||(state==='K' && b.close<slow)))state='观察';
      const signal=(d||k)&&before!==state ? state : '';
      const row={code,name,...b,state,signal,fast,support,slow,prevSlow,ratio,floor,trend,reclaim,broken};
      if(signal)signals.push(row);
      if(b.ix===last)end=row;
    }
    // Forward outcomes are computed after detection. A missing bar invalidates the observation.
    for(const r of signals){
      const future=[1,2,3,4].map(k=>bars.get(r.ix+k));
      r.gap=future.some((b,i)=>!b && r.ix+1+i<=last);
      r.pending=!r.gap && r.ix+4>last;
      if(!r.pending&&!r.gap)r.after=100*(future[3].close/r.close-1);
    }
    return {code,end:end||{code,name,state:'待核',reason:bars.has(last)?'连续不足 49 根':'缺观察日收盘'}, signals, bars};
  }
  // A file-wide breadth comparison, not market breadth. Use only the previous
  // session close and the bar that just closed. The next four bars never set the group.
  function regimes(stocks){
    const stats=new Map();
    for(const {bars} of stocks){
      for(const b of bars.values()){
        const last=bars.get(b.ix-b.ix%16-1);
        if(!last)continue;
        if(!stats.has(b.ix))stats.set(b.ix,{n:0,up:0});
        const v=stats.get(b.ix);v.n++;if(b.close>last.close)v.up++;
      }
    }
    for(const {signals} of stocks){
      for(const row of signals){
        const x=stats.get(row.ix);
        row.regime=x&&x.n>=Math.max(30,Math.ceil(.9*stocks.length))?(x.up*2>x.n?'过半':'未过半'):'样本不足';
        row.breadth=x?x.up+'/'+x.n:'—';
      }
    }
    return stocks;
  }
  function review(rows){
    const out=[];
    for(const state of ['D','K']){
      for(const group of ['全部','过半','未过半','样本不足']){
        const selected=rows.filter(s=>s.signal===state&&(group==='全部'||s.regime===group));
        if(!selected.length)continue;
        const v=selected.map(s=>s.after).filter(Number.isFinite).sort((a,b)=>a-b);
        const success=v.filter(x=>state==='D'?x>0:x<0).length;
        const middle=Math.floor(v.length/2);
        out.push({state,group,n:selected.length,ok:success,fail:v.length-success,
          gaps:selected.filter(s=>s.gap).length,pending:selected.filter(s=>s.pending).length,
          rate:v.length?100*success/v.length:null,
          median:v.length?(v[middle]+v[Math.floor((v.length-1)/2)])/2:null});
      }
    }
    return out;
  }
  const eventHeader='event_id,code,kind,ann_date,event_date,amount_yuan';
  const kinds=['增持','减持','回购','IPO','增发','现金分红'];
  function capital(raw,start,end){
    const lines=raw.trim().split(/\r?\n/);
    if(lines.shift()!==eventHeader||!lines.length||lines.length>100000)throw Error('请核对事件表头和行数，最多 10 万笔。');
    const days={},total={},seen=new Set();
    let skipped=0;
    function validDate(d){
      if(!/^\d{8}$/.test(d||''))return false;
      const dt=new Date(d.slice(0,4)+'-'+d.slice(4,6)+'-'+d.slice(6));
      return Number.isFinite(+dt)&&dt.toISOString().slice(0,10).replaceAll('-','')===d;
    }
    const add=(map,k,v)=>{
      const value=(map[k]||0)+v;
      if(!Number.isSafeInteger(value))throw Error('金额超出精确范围。');
      map[k]=value;
    };
    for(const [i,line] of lines.entries()){
      const [id,code,k,ann,d,value,...rest]=line.split(',').map(s=>s.trim());
      if(rest.length||!/^[A-Za-z0-9_-]{1,64}$/.test(id)||seen.has(id)||!kinds.includes(k)||
         !/^\d{6}\.(?:SZ|SH|BJ)$/.test(code)||!validDate(ann)||!validDate(d)||ann>end||d>end||
         !/^\d{1,14}(\.\d{1,2})?$/.test(value))throw Error('第 '+(i+2)+' 行重复、日期、类型或金额不符合要求，未做合计。');
      seen.add(id);
      if(d<start){skipped++;continue;}
      const [yuan,cents='']=value.split('.');
      const fen=Number(yuan+cents.padEnd(2,'0'));
      add(total,k,fen);add(days[d]??={},k,fen);
    }
    let balance=null;
    if(kinds.slice(0,4).every(k=>Number.isSafeInteger(total[k]))){
      const incoming=total['增持']+total['回购'],outgoing=total['减持']+total.IPO;
      if(!Number.isSafeInteger(incoming)||!Number.isSafeInteger(outgoing))throw Error('金额超出精确范围。');
      balance=incoming-outgoing;
    }
    return {days,total,balance,count:seen.size-skipped,skipped};
  }
  return {header,parse,review,capital,kinds,eventHeader};
})();

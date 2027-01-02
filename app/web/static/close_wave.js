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
    return [...stocks.values()].map(s=>analyse(s,days.length*16-1));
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
      if(future.every(Boolean))r.after=100*(future[3].close/r.close-1);
    }
    return {code,end:end||{code,name,state:'待核',reason:bars.has(last)?'连续不足 49 根':'缺观察日收盘'}, signals, bars};
  }
  return {header,parse};
})();

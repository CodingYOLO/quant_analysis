(() => {
  'use strict';
  const $ = id => document.getElementById(id);
  const elem = (tag, text, cls = '') => {
    const el = document.createElement(tag);
    el.textContent = text; el.className = cls;
    return el;
  };
  const put = (id, text) => { $(id).textContent = text; };
  const pct = x => Number.isFinite(x) ? (x>0?'+':'')+x.toFixed(2)+'%' : '—';
  const ratio = f => 100 * f.up / f.n;
  const tone = x => x > 0 ? 'up' : x < 0 ? 'down' : '';
  const flow = x => (x>0?'+':'')+x.toFixed(3)+' 亿';
  const date = key => key.slice(0,4)+'-'+key.slice(4,6)+'-'+key.slice(-2);
  const pressed = (id,b) => $(id).setAttribute('aria-pressed',String(b));
  // An L1 comparison is between observations in the same half day, never an
  // interpolated bar. Counts are a guard against jumps in coverage, not proof
  // that the exact same securities were present in each sample.
  const groupAt=(f,key,name)=>f?.[key]?.find(r=>r.name===name);
  const comparable=(a,b)=>a>0 && b>0 && Math.min(a,b)>=.9*Math.max(a,b);
  function span(series,start,end) {
    if(start<1 || end>48 || start>=end || (start<=24 && end>24))return false;
    const base=series[start];
    for(let i=start;i<=end;i++){
      const f=series[i];
      if(f?.kind!=='l1'||f.mapping!==base.mapping||!comparable(f.n,base.n)||!comparable(f.total,base.total))return false;
    }
    return true;
  }
  const pp=x=>(x>0?'+':'')+x.toFixed(1)+' 个百分点';
  const clock=f=>f.clock.slice(0,5);
  function turningPoints(series,key) {
    const events=[];
    for(let i=2;i<=48;i++){
      if(!span(series,i-1,i))continue;
      const now=series[i],prev=series[i-1],a=now[key][0],b=prev[key][0];
      const d=ratio(now)-ratio(prev);
      const index=now.indices['上证']-prev.indices['上证'];
      const add=(score,label,why)=>events.push({i,label,why,score});
      if(Math.abs(d)>=2 && Math.abs(index)>=.1 && d*index<0){
        add(6+Math.abs(d),'指数与广度背离','上证涨跌幅变化 '+pp(index)+'，上涨占比变化 '+pp(d)+'。');
      }else if(Math.abs(d)>=3){
        add(Math.abs(d),d>0?'上涨面扩大':'上涨面收缩',
          '上涨占比从 '+ratio(prev).toFixed(1)+'% 到 '+ratio(now).toFixed(1)+'%。');
      }
      if(!a || !b || !now.mapping)continue;
      // Two observations on both sides prevent a one-frame spike from
      // making the original leader's return look like a regime change.
      const firstOf=f=>f[key].length>1 && f[key][0].mid>f[key][1].mid ? f[key][0].name : null;
      if(firstOf(now)===a.name && firstOf(prev)===a.name && span(series,i-3,i)){
        const old=series[i-2],prior=firstOf(old),oldRow=groupAt(old,key,a.name);
        if(prior && prior===firstOf(series[i-3]) && prior!==a.name && oldRow && comparable(oldRow.n,a.n)
          && comparable(old[key][0].n,series[i-3][key][0].n) && old[key][0].mapped===series[i-3][key][0].mapped
          && comparable(b.n,a.n) && oldRow.mapped===a.mapped && b.mapped===a.mapped){
          add(6,'领涨切换',prior+'之后，'+a.name+'连续两档排第一，当前 '+a.up+'/'+a.n+' 只上涨。');
        }
      }
      const last=groupAt(prev,key,a.name);
      if(last && last.mapped===a.mapped && comparable(last.n,a.n)){
        const diff=ratio(a)-ratio(last);
        if(diff<=-10 && a.mid>=last.mid && a.mid>0)
          add(5,'前排分化',a.name+'中位涨幅没有下降，但上涨占比变化 '+pp(diff)+'。');
        if(diff>=10 && a.mid>last.mid && a.up>a.n/2)
          add(5,'板块扩散',a.name+'中位涨幅上行，上涨占比变化 '+pp(diff)+'。');
      }
    }
    const picks=[];
    for(const e of events.sort((a,b)=>b.score-a.score || a.i-b.i)){
      if(picks.every(p=>Math.abs(p.i-e.i)>=4 || (p.i<=24)!==(e.i<=24)))picks.push(e);
      if(picks.length===4)break;
    }
    return picks.sort((a,b)=>a.i-b.i);
  }
  const blocks=[['早盘',1,12],['午休前',13,24],['午后',25,36],['尾段',37,48]];
  // Most frequent unambiguous leader in each block, not a continuous streak.
  function leaders(series,key){
    return blocks.map(([label,start,end])=>{
      const counts=new Map(), sources=new Set();
      let observed=0;
      for(let i=start;i<=end;i++){
        const f=series[i];
        if(f?.kind!=='l1'||!f.mapping||f[key].length<2)continue;
        const [a,b]=f[key];
        sources.add(f.mapping);
        observed++;
        if(a.mid===b.mid && a.avg===b.avg)continue;
        counts.set(a.name,{name:a.name,count:1+(counts.get(a.name)?.count||0),at:i});
      }
      const [first,second]=[...counts.values()].sort((a,b)=>b.count-a.count);
      const winner=sources.size===1 && first && first.count!==second?.count ? first:null;
      const note=sources.size>1?'分类变化':observed?'并列':'无记录';
      return {label,start,end,observed,winner,note};
    });
  }
  // A prompt is fixed with information available at the cursor. Only after
  // choosing a direction may we inspect whether the next three slots exist.
  function question(f,i,key,r,stock,target) {
    if(!f || f.kind!=='l1'||i<1||i>45||(i>21&&i<=24))return null;
    const base={i,key,target};
    if(target==='group'){
      if(!r || !f.mapping)return null;
      return {...base,name:r.name,mapped:r.mapped,n:r.n,label:r.name+'相对市场的强弱差'};
    }
    if(target==='stock'){
      if(!stock)return null;
      return {...base,code:stock.code,label:stock.name+'相对市场的强弱差'};
    }
    return {...base,label:'市场上涨占比'};
  }
  function findStock(f,code) {
    if(!f || !code)return null;
    if(f.stock?.code===code)return f.stock;
    for(const row of [...f.sectors,...f.themes]){
      const s=row.stocks.find(v=>v.code===code);
      if(s)return s;
    }
    return null;
  }
  function evaluate(series,q) {
    const end=q.i+3;
    if(!span(series,q.i,end))return null;
    const values=[];
    for(let i=q.i;i<=end;i++){
      const f=series[i];
      if(q.target==='market')values.push(ratio(f));
      else if(q.target==='group'){
        const r=groupAt(f,q.key,q.name);
        if(!r || r.mapped!==q.mapped || !comparable(r.n,q.n))return null;
        values.push(r.mid-f.mid);
      }else{
        const s=findStock(f,q.code);
        if(!s)return null;
        values.push(s.pct-f.mid);
      }
    }
    // Use displayed precision so values shown as unchanged cannot score up.
    const start=Number(values[0].toFixed(2)),finish=Number(values[3].toFixed(2));
    return {start,finish,up:finish>start};
  }
  function endpointExercise(series){
    if(series[0]?.kind!=='open'||series[49]?.kind!=='close'||series.slice(1,49).some(Boolean))return null;
    return {start:Number(ratio(series[0]).toFixed(2)),finish:Number(ratio(series[49]).toFixed(2))};
  }
  if(typeof document==='undefined'){
    if(typeof module!=='undefined')module.exports={turningPoints,span,question,evaluate,findStock,leaders,endpointExercise};
    return;
  }

  let reel, frames=[], slots=[], pos=0, timer, epoch=0, pending, query='', mode='sectors',
      chosen='', reverse=false, practice=new URLSearchParams(location.search).get('practice')==='1', busy=false;
  let cuts=[], periods=[], quiz=null, feedback='', target='market', focusCode='', focusName='', revealed=false;
  const scores=new Map();
  const before = () => slots.filter(i => i<pos && (!practice||i>0||!reel.samples)).pop();
  const after = () => slots.find(i => i>pos);
  function stop() {
    clearTimeout(timer);timer=null;
    pressed('highlights',false);
    put('play','▶ 播放');
  }
  function highlights(){
    if(busy||practice||!cuts.length)return;
    if($('highlights').getAttribute('aria-pressed')==='true'){stop();return;}
    stop();
    const queue=cuts.map(x=>x.i);
    if(slots.at(-1)>queue.at(-1))queue.push(slots.at(-1));
    pressed('highlights',true);put('play','Ⅱ 暂停');
    function step(){
      go(queue.shift(),false);
      if(queue.length)timer=setTimeout(step,6000);
      else stop();
    }
    step();
  }
  function go(at,manual=true){
    if(!reel||busy||practice||at<0||at>49)return;
    if(manual)stop();
    pos=at;render();
  }
  function play(){
    if(timer){stop();return;}
    if(busy||practice||slots.length<2)return;
    if(after()==null)go(slots[0]);
    put('play','Ⅱ 暂停');
    function schedule(){
      const speed=Number($('speed').value);
      const holds=cuts.some(c=>c.i===pos);
      timer=setTimeout(()=>{
        const next=after();
        if(next==null){stop();return;}
        go(next,false);
        if(after()==null)stop();else schedule();
      },holds ? Math.max(4500,speed*2) : speed);
    }
    schedule();
  }
  function firstTrainingSlot(at=1){
    return slots.find(i=>i>=at && i<=45 && (i<=21||i>=25));
  }
  function resetTraining(){
    stop();feedback='';target='market';$('target').value=target;
    pos=practice?(firstTrainingSlot()??slots[0]):slots[0];
  }
  function guess(rising){
    if(!quiz||busy||!practice || revealed)return;
    if(quiz.daily){
      const pair=endpointExercise(frames);
      if(!pair)return;
      const {start,finish}=pair;
      feedback=((finish>start)===rising?'判断相符':'判断不符')+' · 开盘 '+start.toFixed(2)+'% → 收盘 '+finish.toFixed(2)+'%。盘中路径未知。';
      pos=49;revealed=true;render();return;
    }
    const q=quiz, end=q.i+3, v=evaluate(frames,q);
    const key=[reel.day,q.i,q.target,q.name||q.code||'',q.target==='group'?q.key:''].join('/');
    const time=clock(frames[q.i])+' → '+(frames[end]?clock(frames[end]):reel.times[end]);
    if(v){
      const good=v.up===rising;
      const repeated=scores.has(key);
      if(!repeated)scores.set(key,{good,up:v.up});
      const unit=q.target==='market'?'%':' 个百分点';
      feedback=time+'　'+(good?'判断相符':'判断不符')+' · '+q.label+'从 '+v.start.toFixed(2)+unit+' 到 '+v.finish.toFixed(2)+unit+'。'+(repeated?'重复练习不计分。':'');
    }else feedback=time+'　样本、分类或中间记录不全，本题不计分。';
    pos=end;revealed=true;render();
  }
  function training(f,r,s){
    $('training').hidden=!practice;
    $('controls').hidden=practice;
    $('seek').disabled=practice;
    $('practice').textContent=practice?'退出盲盘':'盲盘训练';
    pressed('practice',practice);
    quiz=null;
    if(!practice)return;
    const score=[...scores.values()];
    put('score',score.length?'本页首次判断 '+score.filter(x=>x.good).length+'/'+score.length+' 次相符':'只计首次判断');
    put('result',feedback);
    if(!reel.samples&&frames[0]?.kind==='open'&&frames[49]?.kind==='close'){
      $('target').hidden=$('advance').hidden=true;
      $('choices').hidden=revealed;
      put('score','开收盘对照 · 不计分');
      put('prompt',revealed?'可切换交易日继续练习。':'从开盘到收盘，市场上涨占比会提高吗？');
      if(!revealed)quiz={daily:true};
      $('wider').disabled=$('narrower').disabled=revealed;
      return;
    }
    $('target').hidden=$('choices').hidden=revealed;
    $('advance').hidden=!revealed;
    const next=firstTrainingSlot(pos);
    if(revealed){
      $('advance').disabled=next==null;
      put('advance',next!=null?'继续练习':'本日练习结束');
      put('prompt',next==null?'本日练习结束，换个日期再练。':'先看同行有没有跟上，再做下一次判断。');
      return;
    }
    quiz=question(f,pos,mode,r,s,target);
    const eligible=firstTrainingSlot()!=null;
    $('target').hidden=$('choices').hidden=!eligible;
    put('prompt',!eligible?'没有可练的盘中时点。开收盘不能替代连续采样。':!quiz?'请先选择当前有记录的对象，或改练大盘。':
      '约 15 分钟后，'+quiz.label+'会提高吗？'+(target==='market'?'':'比较涨跌幅与市场中位数之差。'));
    $('wider').disabled=$('narrower').disabled=!quiz;
  }
  function stat(name,text,cls='') {
    const b=elem('div','','stat');
    b.append(elem('small',name),elem('b',text,cls));
    $('stats').append(b);
  }
  // Each row keeps one identity across the full width. A stock absent from the
  // returned lists is blank until the user explicitly requests its archive.
  function draw(f,r,s) {
    const chart=$('plot'), labels=$('labels');
    chart.replaceChildren();labels.replaceChildren();
    const group=r?.name||chosen, code=s?.code||focusCode;
    const benchmark=$('benchmark').value;
    const tracks=[
      ['上涨占比',x=>ratio(x)],
      [benchmark||'市场中位',x=>benchmark?x.indices[benchmark]:x.mid],
      [group||'板块',x=>groupAt(x,mode,group)?.mid],
      [s?.name||focusName||query||'代表股',x=>findStock(x,code)?.pct],
    ];
    const daily=!reel.samples;
    chart.classList.toggle('daily',daily);
    $('axes').hidden=daily;
    $('seek').hidden=daily||practice;
    if(daily){
      for(const i of [0,49]){
        const cell=elem('button','',pos===i?'selected':'');
        cell.disabled=practice || !frames[i];
        cell.onclick=()=>go(i);
        cell.append(elem('small',reel.times[i]));
        chart.append(cell);
      }
    }
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 1000 208');svg.setAttribute('preserveAspectRatio','none');
    svg.setAttribute('aria-label','同一时间轴 · 各行分别缩放，空档无可比记录');svg.setAttribute('role','img');
    function shape(tag,attrs){
      const el=document.createElementNS(svg.namespaceURI,tag);
      Object.entries(attrs).forEach(([k,v])=>el.setAttribute(k,String(v)));
      svg.append(el);return el;
    }
    tracks.forEach(([title,read],row)=>{
      const value=f?read(f):null;
      const label=elem('div','');
      label.title=title;
      const name=elem('small',title);
      const v=elem('b',Number.isFinite(value)?(row?pct(value):value.toFixed(1)+'%'):'—',Number.isFinite(value)?tone(value-(row?0:50)):'dim');
      label.append(name,v);
      labels.append(label);
      if(daily){
        [0,49].forEach((i,col)=>{
          const num=(!practice||pos>=i)&&frames[i]?read(frames[i]):null;
          chart.children[col].append(elem('b',Number.isFinite(num)?(row?pct(num):num.toFixed(1)+'%'):'—',
            Number.isFinite(num)?tone(num-(row?0:50)):'dim'));
        });
        return;
      }
      const vals=frames.map((x,i)=>x&&(!practice||(i>0&&i<=pos))?read(x):null);
      const scale=row?Math.max(.5,...vals.filter(Number.isFinite).map(Math.abs)):50;
      const base=row*52+26, mid=row?0:50;
      shape('rect',{x:0,y:row*52,width:1000,height:51,fill:'#101929'});
      shape('line',{x1:0,x2:1000,y1:base,y2:base,stroke:'#425574','stroke-dasharray':'5 6'});
      vals.forEach((num,i)=>{
        if(!Number.isFinite(num))return;
        const h=(num-mid)*21/scale,x=i*20+10;
        const color=num===mid?'#bac7de':num>mid?'#fc8c8f':'#57d6b0';
        const el=shape('rect',{x:x-7,y:base-Math.max(h,0),width:14,height:Math.max(1.6,Math.abs(h)),rx:1.3,
          fill:color,opacity:i===pos?1:(i>pos ? .56 : .83)});
        const tip=document.createElementNS(svg.namespaceURI,'title');
        tip.textContent=clock(frames[i])+' · '+title+' '+num.toFixed(2)+'%';el.append(tip);
      });
    });
    if(!daily){
      shape('line',{x1:500,x2:500,y1:0,y2:208,stroke:'#71829a','stroke-width':2});
      shape('rect',{x:pos*20+1,y:0,width:18,height:208,fill:'#ffd38b','fill-opacity':'.15',stroke:'#ffd38b','stroke-width':2});
      chart.append(svg);
    }
    put('chartHint',daily?'开收盘对照 · 横线表示缺档或榜外':
      '广度中线 50% · 其余按昨收 · 各行独立缩放'+(practice?' · 后市隐藏':' · 缺档或榜外留空'));
    const pick=$('lock');
    pick.disabled=!s && !query && !chosen;
    put('lock',chosen||query?'取消跟看':'固定板块与个股');
    pick.onclick=()=>{
      if(chosen||query){
        chosen='';$('group').value=$('symbol').value='';load('',true);
      }else if(r&&s)pin(r,s);
    };
  }
  function pin(r,s){
    chosen=r.name;$('group').value=chosen;$('symbol').value=s.code;
    load(s.code,true);
  }
  function podium(f,r){
    const box=$('podium');box.replaceChildren();
    const rows=f?.[mode]||[], list=reverse?[...rows].reverse().slice(0,3):rows.slice(0,3);
    if(!list.length){box.append(elem('p','当前没有达标板块。','dim'));return;}
    for(const a of list){
      const b=elem('button',''), v=reverse?a.stocks[1]:a.stocks[0];
      const name=elem('span',a.name);name.title=a.name;
      const pctText=elem('b',pct(a.mid),tone(a.mid));
      b.append(name,pctText,elem('span',a.up+'/'+a.n,'participation'),elem('span',v.name),elem('b',pct(v.pct),tone(v.pct)));
      b.setAttribute('aria-pressed',String(r?.name===a.name));
      b.onclick=()=>pin(a,v);
      box.append(b);
    }
  }
  function markers(){
    $('highlights').hidden=!cuts.length;
    const strip=$('leaders');strip.replaceChildren();
    strip.hidden=practice||!periods.some(p=>p.observed);
    $('leaderHint').hidden=strip.hidden;
    if(!strip.hidden){
      for(const {winner,observed,start,end,label,note} of periods){
        const cell=elem('button','');
        cell.disabled=!winner;
        if(pos>=start&&pos<=end)cell.setAttribute('aria-current','time');
        cell.append(elem('small',label+' '+(winner?winner.count+'/'+observed:'')),elem('span',winner?.name||note));
        if(winner){
          cell.title=winner.name+'在 '+observed+' 档中领涨 '+winner.count+' 次，跳到该段最后一次领涨。';
          cell.onclick=()=>{
            // A jump locates the observed frame without changing the pinned stock.
            reverse=false;go(winner.at);
          };
        }
        strip.append(cell);
      }
    }
    const section=$('chapters');section.replaceChildren();
    if(practice || !reel.samples){section.hidden=true;return;}
    section.hidden=false;
    for(const e of cuts){
      const b=elem('button','');
      b.append(elem('b',clock(frames[e.i])),document.createTextNode(' '+e.label));
      b.title=e.why;
      b.setAttribute('aria-pressed',String(pos===e.i));
      b.onclick=()=>go(e.i);section.append(b);
    }
    if(!cuts.length)section.append(elem('small','暂无通过相邻采样核对的明显转折。'));
  }
  function jumps(){
    const box=$('jump');box.replaceChildren();
    if(practice||!reel.samples){box.hidden=true;return;}
    box.hidden=false;
    const seen=new Set();
    for(const [i,label] of [[slots[0],'首条'],[7,'10:00'],[13,'10:30'],[24,'午休前'],[25,'午后'],[43,'14:30'],[49,'收盘']]){
      if(!frames[i]||seen.has(i))continue;
      seen.add(i);
      const b=elem('button',label);b.onclick=()=>go(i);box.append(b);
    }
  }
  function brief(f,r,s) {
    const box=$('voice');box.replaceChildren();
    if(!f){box.append(elem('strong','缺少这一档记录'),elem('p','保留空白，下一步跳到实存时点。'));return;}
    const event=practice?null:cuts.find(e=>e.i===pos);
    const prior=pos-1, prev=frames[prior];
    const same=span(frames,prior,pos);
    const broad=ratio(f);
    const conflict=f.indices['上证']>0 && f.down>f.n/2;
    let title=conflict?'上证上涨，多数个股下跌':broad>50?'多数个股在昨收上方':f.down>f.n/2?'多数个股在昨收下方':'涨跌都没过半';
    const parts=[];
    if(event){title=event.label;parts.push(event.why);}
    else if(same){
      const d=broad-ratio(prev);
      parts.push('较 '+clock(prev)+'，上涨占比'+(Math.abs(d)<.05?'基本持平。':'变化 '+pp(d)+'。'));
    }else if(pos===25)parts.push('午后重新观察，不跨午休计算跳变。');
    else if(f.kind==='l1'&&pos>1)parts.push('上档缺失或口径变化，单看当前。');
    if(r){
      let story=r.mid>0 && r.rest<=0?'剔除前三后平均不涨，强势集中。':
        r.mid>0 && r.up>r.n/2 && broad<50?'局部走强，大盘尚未跟上。':
        r.up>r.n/2?'多数成员上涨。':'上涨未过半。';
      const selected=s&&(r.stocks.some(x=>x.code===s.code)||(mode==='sectors'&&s.industry===r.name));
      if(selected && s.pct>0 && r.up<=r.n/2)story=s.name+'上涨，同行上涨未过半。';
      if(query && s && !selected)story=s.name+(s.pct>f.mid?'强于':s.pct<f.mid?'弱于':'持平于')+'市场中位数。';
      const prevStock=same&&s?findStock(prev,s.code):null;
      const old=same&&groupAt(prev,mode,r.name);
      if(selected && prevStock && old && comparable(old.n,r.n) && old.mapped===r.mapped){
        const ds=s.pct-prevStock.pct, dg=r.mid-old.mid;
        if(ds*dg<0 && Math.abs(ds)>=.1 && Math.abs(dg)>=.1){
          story=s.name+(ds>0?'走高，板块中位回落。':'回落，板块中位走高。');
        }else if(dg>0 && ds>0 && ratio(r)>ratio(old)){
          story=s.name+'与板块同步走高，上涨面扩大。';
        }
      }
      if(event?.label!=='领涨切换'||r.rank!==1)parts.push(r.name+' '+r.up+'/'+r.n+' 涨。'+story);
      else parts.push('再看多数成员能否跟上。');
    }else if(s)parts.push(s.name+'较市场中位数 '+pp(s.pct-f.mid)+'。');
    if(f.kind==='close' && mode==='sectors' && r?.net*r?.mid<0)parts.push('收盘大单与行业中位涨跌幅反向。');
    if(f.kind==='l1'&&event){
      if(event.label==='指数与广度背离')parts.push('下一档看指数和多数股票能否同向。');
      if(event.label==='上涨面收缩' && r?.up>r?.n/2)parts.push('再看局部强势能否守住。');
      if(event.label==='上涨面扩大' && r?.rest<=0)parts.push('再看其余成分股能否跟上。');
    }
    box.append(elem('strong',title),elem('p',parts.join('')||'先看上涨占比，再看板块内部是否同步。'));
  }
  function tabs(f) {
    pressed('themes',mode==='themes');pressed('sectors',mode==='sectors');pressed('reverse',reverse);
    put('reverse',reverse?'看前排':'看后排');
    const el=$('tiles'), detail=$('detail');el.replaceChildren();detail.replaceChildren();
    const all=f?.[mode]||[], total=f?.[mode+'N']||0;
    const rows=reverse?[...all].reverse().slice(0,5):all.slice(0,8);
    const current=rows.find(r=>r.name===chosen) || (chosen?'':rows[0]);
    put('sectorNote',rows.length?total+' 组可比 · 中位涨跌幅 / 上涨家数 · 点选跟看':'此时点没有符合覆盖要求的分类数据。');
    for(const item of rows){
      const b=elem('button',''), v=item.mid;
      b.style.backgroundColor='rgba('+(v>=0?'224,77,100':'31,171,139')+','+Math.min(.43,.09+Math.abs(v)*.085)+')';
      b.append(elem('span',item.rank+'  '+item.name),elem('b',pct(v),tone(v)),
        elem('small',item.up+'/'+item.n+' 涨'));
      b.setAttribute('aria-pressed',String(current===item));
      b.onclick=()=>{stop();chosen=chosen===item.name?'':item.name;$('group').value=chosen;
        if(chosen)load(query,true);else render();};
      el.append(b);
    }
    if(chosen) {
      const unpin=elem('button','取消跟看 · '+chosen);
      unpin.onclick=()=>{chosen='';$('group').value='';render();};detail.append(unpin);
    }
    const r=all.find(v=>v.name===chosen)||current;
    if (!r) {
      if(chosen)detail.append(elem('p','此时点没有同名达标记录。请检查分类与全名，缺报不代表转弱。','dim'));
      return null;
    }
    detail.append(elem('p',r.name+' · 第 '+r.rank+' / '+total+' · 上涨占 '+ratio(r).toFixed(1)+'% · 覆盖 '+r.n+'/'+r.mapped));
    const prior=frames[before()]?.[mode]?.find(x=>x.name===r.name);
    if(prior && chosen)detail.append(elem('p','上个记录点排第 '+prior.rank+'，上涨占 '+ratio(prior).toFixed(1)+'%。各档独立统计。','dim'));
    detail.append(elem('p','平均 '+pct(r.avg)+'，剔除涨幅前三后 '+pct(r.rest)+'。'+
      (r.avg>0 && r.rest<=0?'去掉靠前个股后，均涨幅已不为正。':r.up>r.n/2?'上涨覆盖多数成员。':'上涨未过半。'),'dim'));
    if(r.stocks.some(s=>Math.abs(s.pct)>=30)){
      detail.append(elem('p','有样本涨跌幅达到 30% 或以上。先核实上市阶段、交易规则和价格口径，再判断它能否代表同行。','notice'));
    }
    r.stocks.forEach((s,i)=>{
      const b=elem('button','','pick');
      b.append(elem('span',(i?'相对落后　':'相对领先　')+s.name),elem('b',pct(s.pct),tone(s.pct)));
      b.onclick=()=>{$('symbol').value=s.code; load(s.code,true);};detail.append(b);
    });
    return r;
  }
  function stockPanel(f) {
    const box=$('stock'), stock=f?.stock;box.replaceChildren();
    if (!query) {box.append(elem('p','点选板块里的个股，或输入代码，观察它在市场扩散和收缩时的表现。','dim'));return;}
    if (!stock) {
      box.append(elem('p',!practice&&reel.ambiguous?'同名股票，请改用完整证券代码。':'该时点没有唯一匹配的有效报价，未沿用旧价。','dim'));
    } else {
      box.append(elem('h2',stock.name+'  '+stock.code),elem('p',stock.price.toFixed(2)+' 元　'+pct(stock.pct),tone(stock.pct)));
      const ind=f.sectors.find(row=>row.name===stock.industry);
      const diff=ind?stock.pct-ind.mid:stock.pct-f.mid;
      box.append(elem('p',(stock.industry||'行业待核')+' · 较'+(ind?'行业':'市场')+'中位数 '+(diff>0?'+':'')+diff.toFixed(2)+' 个百分点。','dim'));
      if(stock.turnover!=null)box.append(elem('p','个股累计成交 '+stock.turnover.toFixed(4)+' 亿元','dim'));
      if(stock.age!=null)box.append(elem('small','采样时距这笔报价 '+stock.age+' 秒'));
    }
    box.append(elem('small','同一只股票的涨跌轨迹见上方第四行。'));
  }
  function funds(f,r) {
    const box=$('money'); box.replaceChildren();
    if(!f){box.append(elem('p','此时点缺少记录。','dim'));return;}
    if(f.amount!=null)box.append(elem('p','样本累计成交 '+f.amount.toLocaleString('zh-CN')+' 亿元'));
    if(f.kind!=='close'){box.append(elem('p','盘中净额未核验。成交活跃不能说明资金净流入。','dim'));return;}
    if(f.net==null)box.append(elem('p','收盘大单未核齐，不能判断资金方向。','dim'));
    else box.append(elem('p','收盘大单净额估算 '+flow(f.net)+' · '+f.netN+'/'+f.n));
    if (r && mode==='sectors') {
      box.append(elem('p',r.name+'　'+(r.net==null?'部分缺报，不合计':flow(r.net)),tone(r.net)));
      if(r.net*r.mid<0)box.append(elem('p','行业中位涨跌幅与大单方向相反。再看同行广度，避免只看一只强势股。','gold'));
    }
    if(f.stock?.net!=null)box.append(elem('p',f.stock.name+'　'+(f.stock.net*1e4).toFixed(2)+' 万元',tone(f.stock.net)));
    box.append(elem('small','日频大单含超大单，与盘中成交额口径不同。'));
  }
  function narrate(f,r) {
    const box=$('expanded'); box.replaceChildren();
    if(!f){box.append(elem('strong','这个时点没有可核实的记录。'),elem('span',' 播放时将跳到下一条实存记录，不填补这段行情。'));return;}
    const title=ratio(f)>50?'多数股票在昨收上方。':f.down>f.n/2?'多数股票在昨收下方。':'市场分化，涨跌都没过半。';
    const parts=[];
    const p=before();
    if(p!=null){
      const last=frames[p], gap=pos-p>1;
      const delta=ratio(f)-ratio(last);
      parts.push('与'+last.clock+'相比，上涨占比'+(Math.abs(delta)<.05?'基本不变':(delta>0?'提高':'下降')+Math.abs(delta).toFixed(1)+'个百分点')+
        (gap?'。中间缺档，变化发生的时刻未知。':p===24?'。这是午休前后的两个时点。':'。'));
      const front=f[mode][0],old=last[mode][0];
      if(front&&old&&front.name!==old.name)parts.push('两次排在前面的分别是'+old.name+'和'+front.name+'，可以观察领先方向的变化。');
      if(last.n!==f.n||last.mapping!==f.mapping)parts.push('两次的统计范围可能不同，按各时点样本比较。');
    }
    if(r) {
      const spread=ratio(r)-ratio(f);
      parts.push(r.name+'的上涨占比'+(Math.abs(spread)<.05?'和市场接近':(spread>0?'比市场高':'比市场低')+Math.abs(spread).toFixed(1)+'个百分点')+'。');
      if(r.mid>0 && r.rest<=0)parts.push('还有多少成员能接上前三名的涨势？');
      else if(r.mid>0 && ratio(f)<50)parts.push('这里有局部强势，全市场还未同步。');
    }
    if (f.kind==='close'&&Object.values(f.indices).some(x=>x>0)&&f.down>f.n/2)parts.push('有指数收红，却有过半个股下跌，只看指数会高估参与面。');
    if(f.kind==='close'&&r&&mode==='sectors'&&r.net!=null){
      if(r.mid*r.net<0)parts.push('看收盘大单，资金和价格并不同向。下一步核对强势个股是否只是少数。');
      else if(r.net>0&&r.mid>0&&ratio(r)>50)parts.push('多数成分股收涨，大单合计也为正。再看去掉前三后，同行是否还在上涨。');
      else if(r.net<0&&r.mid<0)parts.push('大单净额和中位涨跌幅都为负，少数逆势股未能改变行业的整体表现。');
    }
    box.append(elem('strong',title),elem('span',parts.join('')));
    if(f.kind!=='close')return;
    if(reel.samples){
      const lines=[];
      for(const [name,lo,hi] of blocks){
        const observed=frames.slice(lo,hi+1).filter(Boolean);
        if(!observed.length){lines.push(name+'没有可核对的盘中记录。');continue;}
        const a=observed[0], b=observed[observed.length-1];
        let line=name+'有 '+observed.length+'/12 档。'+a.clock+' 上涨占 '+ratio(a).toFixed(1)+'%';
        if(b!==a)line+='，到 '+b.clock+' 为 '+ratio(b).toFixed(1)+'%';
        const winner=b[mode][0];
        if(winner)line+='，末次记录中'+winner.name+'排在前面，'+winner.up+'/'+winner.n+' 只高于昨收';
        lines.push(line+'。');
      }
      box.append(elem('p','盘中回看 · 按各时点有效样本，不能据此还原资金路径','gold'));
      for(const line of lines)box.append(elem('p',line));
    }
    if(r){
      const top=r.stocks[0],bottom=r.stocks[1];
      const spread=top.pct-bottom.pct;
      const scope=r.rest>0?'剔除前三后，其余成员平均仍上涨。':'剔除前三后，其余成员平均没有上涨。';
      box.append(elem('p','回到'+r.name+'，涨幅排在两端的'+top.name+'和'+bottom.name+
        '相差 '+spread.toFixed(2)+' 个百分点。'+scope));
      box.append(elem('small','下次再看这个方向，先找出涨幅最大的几只，再检查多数同行能否跟上。'));
    }
  }
  function render(){
    const f=frames[pos];
    put('clock',f?.clock||reel.times[pos]);
    put('phase',!f?'无记录':f.kind==='l1'?(pos<=24?'上午':'午后'):'日线回看');
    put('coverage',f?'有效 '+f.n.toLocaleString()+' / '+f.total.toLocaleString()+' 只　'+(100*f.n/f.total).toFixed(1)+'%':'未补值');
    $('seek').value=pos;$('seek').setAttribute('aria-valuetext',f?.clock||reel.times[pos]);
    $('stats').replaceChildren();
    if(f){
      stat('上涨占比',ratio(f).toFixed(1)+'%',tone(f.up-f.down));
      stat('涨跌中位数',pct(f.mid),tone(f.mid));
      stat('等权均值',pct(f.avg),tone(f.avg));
      stat('涨幅 ≥ 5%',f.strong+' 只','up');stat('跌幅 ≥ 5%',f.weak+' 只','down');
    }
    $('distribution').hidden=!f;
    if(f){
      $('distribution').firstElementChild.style.width=ratio(f)+'%';
      $('distribution').lastElementChild.style.width=(100*f.down/f.n)+'%';
    }
    put('counts',f?'涨 '+f.up+'　平 '+(f.n-f.up-f.down)+'　跌 '+f.down:'');
    put('amount',f?.amount!=null?'累计成交 '+f.amount.toLocaleString('zh-CN',{maximumFractionDigits:1})+' 亿':'');
    put('indices',f?(Object.entries(f.indices).map(([k,v])=>k+' '+pct(v)).join('　')||'该时点无已核指数'):'');
    const r=tabs(f);
    const s=query?f?.stock:r?.stocks[reverse?1:0];
    if(s && query){focusCode=s.code;focusName=s.name;}
    put('relationship',chosen||query?(chosen?'固定板块':'板块随榜')+' · '+(query?'固定个股':'个股随榜'):
      reverse?'随末位切换 · 看相对落后股':'随首位切换 · 看相对领先股');
    put('rep',reverse?'落后股':'领先股');
    put('state',practice?'盲盘练习 · 只看当前及之前的记录。':(reel.samples?'盘中实存 '+reel.samples+'/48 档 · 按记录播放，跳过空档':'仅有日线时点，无盘中采样。')+
      (reel.closed&&!frames[49]?' 收盘日线待核。':''));
    training(f,r,s);draw(f,r,s);podium(f,r);brief(f,r,s);
    markers();jumps();stockPanel(f);funds(f,r);narrate(f,r);
    $('prev').disabled=before()==null;$('next').disabled=after()==null;
    $('play').disabled=slots.length<2;
    $('speed').disabled=!reel.samples;
    put('about',practice?'数据说明':'数据说明 · 盘中实存 '+reel.samples+' / 48 档 · '+(reel.recording?'记录线程已启动':'当前未启动记录'));
    put('quality',(f?.mapping||'分类来源待核')+(practice?'':'。已过窗口缺失 '+reel.missing.length+' 档，校验失败 '+reel.bad.length+' 档。'));
  }
  function changeMode(){
    stop();
    cuts=practice?[]:turningPoints(frames,mode);
    periods=practice?[]:leaders(frames,mode);
    if(reel)render();
  }
  async function get(params=''){
    const r=await fetch('/api/market-replay'+params,{cache:'no-store',signal:pending.signal});
    if(!r.ok)throw new Error(r.status===503?'档案正忙，请稍后再试。':'读取失败，请核对登录状态、日期和输入。');
    return r.json();
  }
  async function load(input='',keep=false,init=false) {
    const id=++epoch;
    pending?.abort(); pending=new AbortController(); busy=true;stop();
    $('stage').hidden=true;put('state','正在核对记录…');
    try {
      if(init) {
        const {days}=await get();if(id!==epoch)return;
        $('days').replaceChildren(...days.map(d=>new Option(date(d),d)));
      }
      const day=$('days').value;
      if(!day)throw new Error('还没有符合时间条件的归档。');
      const data=await get('?'+new URLSearchParams({day,stock:input,group:keep?chosen:''}));
      if(id!==epoch)return;
      if(data.day!==day)throw new Error('交易日不一致，已停止回放。');
      frames=data.frames;reel=data;query=input;
      slots=frames.flatMap((f,i)=>f?[i]:[]);
      if(!slots.length)throw new Error('该日没有通过时间与完整性核验的档案，请换一个交易日。');
      focusCode=focusName='';
      if(!keep){
        chosen='';reverse=false;revealed=false;
        $('symbol').value=$('group').value='';
        resetTraining();
      }
      $('stage').hidden=false;changeMode();
    } catch(e) {
      if(id===epoch){reel=null;frames=[];slots=[];put('state',e.message);$('stage').hidden=true;}
    } finally {if(id===epoch)busy=false;}
  }
  $('days').onchange=()=>load();
  $('reload').onclick=()=>load('',false,true);
  $('play').onclick=play;$('prev').onclick=()=>go(before()??pos);$('next').onclick=()=>go(after()??pos);
  $('highlights').onclick=highlights;
  $('speed').onchange=()=>{if(timer){stop();play();}};
  $('seek').oninput=e=>go(Number(e.target.value));
  $('plot').onclick=e=>{
    if(!reel||practice||!reel.samples)return;
    const box=$('plot').getBoundingClientRect();
    go(Math.min(49,Math.floor(50*(e.clientX-box.left)/box.width)));
  };
  $('benchmark').onchange=()=>{stop();if(reel)render();};
  $('practice').onclick=()=>{
    if(busy)return;
    practice=!practice;
    revealed=false;
    pressed('practice',practice);
    put('practice',practice?'退出盲盘':'盲盘训练');
    if(!reel)return;
    // No retrospectively selected boards or tickers survive entering a blind day.
    if(query||chosen){load();return;}
    reverse=false;resetTraining();changeMode();
  };
  $('advance').onclick=()=>{
    const i=firstTrainingSlot(pos);
    if(!practice || busy || i==null)return;
    pos=i;revealed=false;feedback='';render();
  };
  $('target').onchange=()=>{target=$('target').value;if(reel)render();};
  $('wider').onclick=()=>guess(true);$('narrower').onclick=()=>guess(false);
  $('search').onsubmit=e=>{e.preventDefault();load($('symbol').value.trim().toUpperCase(),true);};
  $('watchGroup').onsubmit=e=>{e.preventDefault();chosen=$('group').value.trim();load(query,true);};
  for(const key of ['themes','sectors','reverse'])$(key).onclick=()=>{
    stop();chosen='';$('group').value='';if(key==='reverse')reverse=!reverse;else {mode=key;reverse=false;}changeMode();
  };
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();});
  document.querySelector('nav .active')?.scrollIntoView({inline:'center',block:'nearest'});
  load('',false,true);
})();

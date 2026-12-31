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
  let reel, frames=[], slots=[], pos=0, timer, epoch=0, pending, query='', mode='sectors',
      chosen='', reverse=false, practice=false, busy=false;
  function stop() {
    clearInterval(timer); timer=null;
    put('play',practice?'揭晓下一步':'▶ 播放');
  }
  function go(at, manual=true) {
    if (!reel || busy || at<0 || at>49) return;
    if (manual) stop();
    pos=at; put('result',''); render();
  }
  const before = () => slots.filter(i => i<pos).pop();
  const after = () => slots.find(i => i>pos);
  function play() {
    if (timer) { stop(); return; }
    if (busy || slots.length<2) return;
    if (practice) { go(after() ?? slots[0]); return; }
    if (after() == null) go(slots[0]);
    put('play','Ⅱ 暂停');
    timer=setInterval(() => {
      if (after()!=null) go(after(),false);
      if (after()==null) stop();
    },Number($('speed').value));
  }
  function guess(wider) {
    const f=frames[pos], next=after();
    if (!f || next==null || busy) return;
    const d=ratio(frames[next])-ratio(f);
    const gap=next-pos>1, change=(d>0?'+':'')+d.toFixed(1);
    go(next);
    put('result',((d>0)===wider?'判断相符':'再看一次')+' · 上涨占比 '+change+' 个百分点'+(gap?'（跨缺档）':''));
  }
  function stat(name,text,cls='') {
    const b=elem('div','','stat');
    b.append(elem('small',name),elem('b',text,cls));
    $('stats').append(b);
  }
  function graph(id,stock=false) {
    const host=$(id); host.replaceChildren();
    host.classList.toggle('pair',reel.samples===0);
    if(!stock)put('chartHint',reel.samples?'柱高为上涨占比 · 虚线为 50% · 空白无采样':'仅比较开收盘 · 中间时段没有记录');
    if(!reel.samples){
      for(const i of [0,49]){
        const f=frames[i], hidden=practice&&pos<i;
        const side=elem('div','','side'+(pos===i?' focus':''));
        side.append(elem('small',reel.times[i]+' · '+(stock?'涨跌幅':'上涨占比')));
        if(hidden||!f||(stock&&!f.stock))side.append(elem('b',hidden?'待揭晓':'无记录','dim'));
        else if(stock)side.append(elem('b',pct(f.stock.pct),tone(f.stock.pct)));
        else{
          const bar=elem('div','','breadth'),up=elem('div',''),down=elem('div','');
          up.style.width=ratio(f)+'%';down.style.width=(100*f.down/f.n)+'%';
          bar.append(up,down);
          side.append(elem('b',ratio(f).toFixed(1)+'%',tone(f.up-f.down)),bar,
            elem('p','中位数 '+pct(f.mid)));
        }
        host.append(side);
      }
      return;
    }
    const svg=document.createElementNS('http://www.w3.org/2000/svg','svg');
    svg.setAttribute('viewBox','0 0 1000 120');svg.setAttribute('preserveAspectRatio','none');
    svg.setAttribute('aria-label',stock?'所选股票涨跌幅采样图':'上涨比例时间轴');svg.setAttribute('role','img');
    function shape(tag,attrs) {
      const el=document.createElementNS(svg.namespaceURI,tag);
      Object.entries(attrs).forEach(([k,v])=>el.setAttribute(k,String(v)));
      svg.append(el);return el;
    }
    const visible=slots.filter(i=>!practice||i<=pos);
    const magnify=stock?Math.max(1,...visible.map(i=>Math.abs(frames[i].stock?.pct||0))):1;
    shape('rect',{x:0,y:0,width:1000,height:120,fill:'#10192a'});
    shape('line',{x1:0,x2:1000,y1:60,y2:60,stroke:'#71829a','stroke-dasharray':'5 6'});
    shape('line',{x1:500,x2:500,y1:0,y2:120,stroke:'#687790','stroke-width':3});
    for(let i=0;i<50;i++){
      const x=i*20+10;
      if(i===pos)shape('rect',{x:x-9,y:0,width:18,height:120,fill:'#ffc97b',opacity:.19});
      if(practice && i>pos)continue;
      if(!frames[i] || (stock&&!frames[i].stock)){
        shape('rect',{x:x-4,y:114,width:8,height:2,fill:'#46526b'}); continue;
      }
      const v=stock?frames[i].stock.pct:ratio(frames[i]);
      const y=stock?60-v*53/magnify:110-v;
      const base=stock?60:110;
      const rect=shape('rect',{x:x-6,y:Math.min(y,base),width:12,height:Math.max(1.6,Math.abs(base-y)),
        rx:2,fill:v>(stock?0:50)?'#f58088':v<(stock?0:50)?'#50cfaf':'#8399b9'});
      const title=document.createElementNS(svg.namespaceURI,'title');
      title.textContent=frames[i].clock+' · '+v.toFixed(2)+'%';rect.append(title);
    }
    shape('line',{x1:pos*20+10,x2:pos*20+10,y1:1,y2:119,stroke:'#ffd193','stroke-width':2});
    host.append(svg);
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
      box.append(elem('p',reel.ambiguous?'同名股票，请改用完整证券代码。':'该时点没有唯一匹配的有效报价，未沿用旧价。','dim'));
    } else {
      box.append(elem('h2',stock.name+'  '+stock.code),elem('p',stock.price.toFixed(2)+' 元　'+pct(stock.pct),tone(stock.pct)));
      const ind=f.sectors.find(row=>row.name===stock.industry);
      const diff=ind?stock.pct-ind.mid:stock.pct-f.mid;
      box.append(elem('p',(stock.industry||'行业待核')+' · 较'+(ind?'行业':'市场')+'中位数 '+(diff>0?'+':'')+diff.toFixed(2)+' 个百分点。','dim'));
      if(stock.turnover!=null)box.append(elem('p','个股累计成交 '+stock.turnover.toFixed(4)+' 亿元','dim'));
      if(stock.age!=null)box.append(elem('small','采样时距这笔报价 '+stock.age+' 秒'));
    }
    const chart=elem('div','','plot');chart.id='singlePlot';box.append(chart);graph('singlePlot',true);
    box.append(elem('small',reel.samples?'相对昨收涨跌幅 · 中线为零 · 与主时间轴同步':'相对昨收涨跌幅 · 开收盘对照'));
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
    const box=$('voice'); box.replaceChildren();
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
    const blocks=[['开盘后',1,12],['午休前',13,24],['午后',25,36],['临近收盘',37,48]];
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
    const f=frames[pos], end=after()==null;
    put('clock',f?.clock||reel.times[pos]);
    put('phase',!f?'无记录':f.kind==='l1'?(pos<=24?'上午采样':'午后采样'):'盘后日线回看');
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
    put('indices',f?(Object.entries(f.indices).map(([k,v])=>k+' '+pct(v)).join('　')||'该时点无已核指数'):'');
    graph('plot'); const r=tabs(f);stockPanel(f);funds(f,r);narrate(f,r);
    $('prev').disabled=before()==null;$('next').disabled=end;$('play').disabled=slots.length<2;
    $('training').hidden=!practice;
    $('wider').disabled=$('narrower').disabled=!f||end;
    $('speed').disabled=practice;
    put('about','数据说明 · 盘中实存 '+reel.samples+' / 48 档 · '+(reel.recording?'记录线程已启动':'当前未启动记录'));
    put('quality',(f?.mapping||'分类来源待核')+'。已过窗口缺失 '+reel.missing.length+' 档，校验失败 '+reel.bad.length+' 档。');
    $('chapters').replaceChildren();
    for(const [i,label] of [[slots[0],'首条'],[7,'10:00'],[13,'10:30'],[24,'午休前'],[25,'午后'],[43,'14:30'],[49,'收盘']]){
      if(!frames[i])continue;
      const b=elem('button',label);b.setAttribute('aria-pressed',String(pos===i));b.onclick=()=>go(i);$('chapters').append(b);
    }
    if(!practice){
      const shifts=slots.filter(i=>i>1&&i<49&&i!==25&&frames[i-1]&&frames[i].mapping===frames[i-1].mapping);
      if(shifts.length){
        const move=i=>ratio(frames[i])-ratio(frames[i-1]);
        shifts.sort((a,b)=>Math.abs(move(b))-Math.abs(move(a)));
        const at=shifts[0], delta=move(at);
        if(Math.abs(delta)>=.05){
          const button=elem('button','看上涨占比变化最大的一档 · '+frames[at].clock.slice(0,5));
          button.title='相邻有效盘中档各自样本，跳过午休和断档';
          button.onclick=()=>go(at);$('chapters').append(button);
        }
      }
    }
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
      if(id!==epoch||data.day!==day)return;
      frames=data.frames;reel=data;query=input;
      slots=frames.flatMap((f,i)=>f?[i]:[]);
      if(!slots.length)throw new Error('该日没有通过时间与完整性核验的档案，请换一个交易日。');
      if(!keep){pos=slots[0];chosen='';$('symbol').value='';$('group').value='';}
      const note=data.samples?'盘中实存 '+data.samples+'/48 档。播放自动跳过空白，拖动可检查缺档。':'这个交易日没有盘中采样。仅回看日线中已核实的时点，无法还原盘中过程。';
      put('state',note+(data.closed&&!frames[49]?' 收盘日线尚未核实。':''));
      $('stage').hidden=false;render();
    } catch(e) {
      if(id===epoch){reel=null;frames=[];slots=[];put('state',e.message);$('stage').hidden=true;}
    } finally {if(id===epoch)busy=false;}
  }
  $('days').onchange=()=>load();
  $('reload').onclick=()=>load('',false,true);
  $('play').onclick=play;$('prev').onclick=()=>go(before()??pos);$('next').onclick=()=>go(after()??pos);
  $('speed').onchange=()=>{if(timer){stop();play();}};
  $('seek').oninput=e=>go(Number(e.target.value));
  $('plot').onclick=e=>{
    const box=$('plot').getBoundingClientRect(), fraction=(e.clientX-box.left)/box.width;
    go(!reel.samples?(fraction<.5?0:49):Math.min(49,Math.floor(50*fraction)));
  };
  $('practice').onclick=()=>{practice=!practice;pressed('practice',practice);put('practice',practice?'退出遮挡':'遮住后市');stop();if(reel&&!busy)go(slots[0]);};
  $('wider').onclick=()=>guess(true);$('narrower').onclick=()=>guess(false);
  $('search').onsubmit=e=>{e.preventDefault();load($('symbol').value.trim().toUpperCase(),true);};
  $('watchGroup').onsubmit=e=>{e.preventDefault();chosen=$('group').value.trim();load(query,true);};
  for(const key of ['themes','sectors','reverse'])$(key).onclick=()=>{
    stop();chosen='';$('group').value='';if(key==='reverse')reverse=!reverse;else mode=key;render();
  };
  document.addEventListener('visibilitychange',()=>{if(document.hidden)stop();});
  document.querySelector('nav .active')?.scrollIntoView({inline:'center',block:'nearest'});
  load('',false,true);
})();

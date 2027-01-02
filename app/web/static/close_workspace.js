/* Linked, authenticated close views. All archive strings use textContent. */
const CloseWorkspace=(()=>{
  'use strict';
  const $=id=>document.getElementById(id), host=$('rw-content'), date=$('rw-date');
  const num=Number.isFinite, fmt=(v,s='',n=2)=>num(v)?v.toFixed(n)+s:'—';
  const sign=(v,s='')=>num(v)?(v>0?'+':'')+fmt(v,s):'—';
  const ink=v=>v>0?'up':v<0?'down':'neu2';
  const iso=d=>d.replace(/^(\d{4})(\d{2})(\d{2})$/,'$1-$2-$3');
  function el(p,tag,label='',cls=''){
    const e=document.createElement(tag);
    e.textContent=label;e.className=cls;p.append(e);return e;
  }
  function action(p,label,fn){
    const b=el(p,'button',label);b.type='button';b.onclick=fn;return b;
  }
  function link(p,text,url){
    const a=el(p,'a',text);a.href=url;return a;
  }
  function select(p,title,options,value,onChange){
    const s=el(p,'select');s.setAttribute('aria-label',title);
    for(const [k,v] of options)el(s,'option',v).value=k;
    s.value=value;s.onchange=()=>onChange(s.value);return s;
  }
  const note=(p,text)=>el(p,'p',text,'neu2');
  function table(p,heads){
    const t=el(el(p,'div','','rw-scroll'),'table'),r=el(el(t,'thead'),'tr');
    for(const h of heads)el(r,'th',h);
    const body=el(t,'tbody');
    return (...cells)=>{
      const tr=el(body,'tr');
      cells.forEach(x=>typeof x==='function'?x(el(tr,'td')):el(tr,'td',x));
      return tr;
    };
  }
  const color=(n,unit)=>td=>el(td,'span',sign(n,unit),ink(n));
  const stock=s=>td=>{
    link(td,s.name||s.code,'/stock?code='+s.code.slice(0,6));
    if(s.name)el(td,'small',s.code);
  };
  let tab='topics',generation=0,chain='',span=30;
  const args=()=>({date:date.value.replaceAll('-',''),type:curType,name:sel||'',view:tab,span:String(span)});
  async function open(key){
    const id=++generation;
    if(tab==='topics' && key!=='topics' && !pinned)date.value=iso(curDate||$('date').value);
    tab=key;
    document.querySelectorAll('[data-research]').forEach(b=>{
      b.classList.toggle('active',b.dataset.research===key);
      b.setAttribute('aria-pressed',String(b.dataset.research===key));
    });
    $('rw').hidden=key==='topics';$('theme-layout').hidden=key!=='topics';
    host.replaceChildren();
    if(key==='topics'){
      if(pinned){pinned=null;history.replaceState(null,'',location.pathname+location.search);loadList();}
      return;
    }

    const linked=['matrix','focus'].includes(key);
    date.disabled=linked;
    const q=args();
    if(linked && pinned){
      q.name=pinned.name;q.date=pinned.date;q.type=pinned.type;date.value=iso(q.date);
    }
    if(linked&&!q.name){
      note(host,'先选一个行业或概念，再查看同日成分和优选。');
      action(host,'选择主题',()=>open('topics'));return;
    }
    if(!q.date){note(host,'请选择已收盘的观察日期。');return;}
    if(linked&&!pinned&&q.date!==curDate){
      note(host,'先在主题热点选择行业或概念，再点击「查看成分矩阵」。');
      action(host,'选择主题',()=>open('topics'));return;
    }
    if(key==='chain')q.name=chain;
    if(key==='capital'||key==='wave')q.name='';
    note(host,'正在核对 '+q.date+' 归档…');
    try{
      const data=await (await fetch('/api/theme/list?'+new URLSearchParams(q),{cache:'no-store',redirect:'error'})).json();
      if(id!==generation)return;
      host.replaceChildren();
      if(!data.ok||data.day!==q.date){
        note(host,data.error||'未能核实该日归档。');return;
      }
      if(key==='chain'&&!chain&&data.options.length){chain=data.options[0];return open('chain');}
      if(linked&&(data.kind!==q.type||data.name!==q.name||pinned&&data.pool!==pinned.pool)){
        note(host,'板块成分或价量已经变更，请重选。没有切换股票池。');return;
      }
      if(key==='focus'&&!pinned&&data.model&&String(data.model.version)!==String(listVersion)){
        note(host,'主题档案已更新，请重新加载主题热点再复核。');return;
      }
      ({matrix,capital,chain:report,wave,focus:review})[key](data);
      note(host,'观察日 '+iso(data.day)+'　·　核对 '+data.checked+'　·　历史复算可能包含后来修订的档案。');
    }catch{
      if(id===generation)host.textContent='本次未能完整读取，请检查登录或数据格式。未沿用旧结果。';
    }
  }
  function review(d){
    const b=d.board,m=d.market, ai=d.model, counts=d.counts;
    const header=el(host,'div','','rw-bar');
    el(header,'h2',d.name+' · '+(d.kind==='industry'?'行业':'概念')+'优选');
    action(header,'换主题',()=>open('topics'));
    link(header,'因子选股 ↗','/screener?'+new URLSearchParams({scope:d.kind,theme:d.name,day:d.day,pool:d.pool}));
    const lead=el(host,'div','','rf-lead');
    const top=d.rows.filter(s=>s.status==='优先复核');
    el(lead,'h3',top.length?'先复核 '+top.slice(0,3).map(s=>s.name||s.code).join('、')+(top.length>3?' 等 '+top.length+' 只':''):
      b.positive===null?'板块资金覆盖不足，暂不选股':m.up*2<=m.n?'市场上涨未过半，先观察':
      !b.positive?'板块资金与上涨面未同时确认':ai?.tier==='avoid'?'同日模型提示风险，先看反证':'没有全部通过的股票，展开看差哪一步');
    note(lead,'市场上涨 '+m.up+' / '+m.n+'　板块上涨 '+b.up+' / '+b.n+'　大单齐备 '+b.covered+' 只　前四日合计 '+sign(b.prior,' 亿')+'　今日 '+sign(b.today,' 亿'));
    if(ai?.tier){
      const text={avoid:'回避',watch:'观察',buy:'积极'}[ai.tier];
      el(lead,'b','归档模型 · '+text+'　热度 '+fmt(ai.heat,'',1)+'　记录 '+ai.stamp);
      note(lead,ai.reason||'本期无文字理由');
      for(const [key,title] of [['enter_conditions','待确认'],['falsify_conditions','反证'],['news_evidence','模型引用线索，待核实']])
        if(ai[key]?.length)el(lead,'p',title+'　'+ai[key].join(' / '));
    }else note(lead,'缺少同日可核的模型分层，仅按收盘数据筛选。');
    const guide=el(host,'details');
    el(guide,'summary','入选条件、映射与数据范围');
    note(guide,d.name+' → '+d.name+' · '+d.source+' · 同日同类同名，收盘匹配 '+b.n+' 只，热度表样本 '+(ai?.count??'—')+' 只。两者可能不同。没有近似匹配。');
    note(guide,'TuShare 收盘日线、复权因子、逐股大单和站内主题解读。模型只核对板块，回避会暂缓，积极不会加分。按条件分组，同组先按缺项或反证数，再按成交额排序。只看通过条件的股票，不凑数。');
    note(guide,'市场和板块上涨均过半。板块至少 5 只具备连续资金，前四日及今日分别净流入。剔除本股后仍须满足上涨面与资金两项，剔除前后资金覆盖均须达到九成。个股前四日合计和今日均为正，五日中至少三天为正，今日成交额至少 1 亿。');
    note(guide,'以观察日为锚的前复权日线。MA5 高于上行的 MA20，最低触及昨日 MA5，收回今昨两条 MA5，收盘不低于开盘，量低于前五日均量的八成。离昨日 MA5 不超过 3%，距前 20 日高点的空间至少覆盖距观察下限的距离。波动仅作描述。');
    note(guide,'收盘跌破昨日 MA5 的 99% 或 MA20 时排除。ST 等名称风险也排除。公告、成交限制等仍需核对。历史复算可包含修订，未验证收益。');
    const grid=el(host,'div','','rw-grid'), buttons=[];
    let filter=Object.keys(counts).find(k=>counts[k]>0)||'',page=0;
    for(const [k,n] of Object.entries(counts)){
      const btn=action(grid,'',()=>{filter=filter===k?'':k;page=0;draw();});
      el(btn,'span',k);el(btn,'strong',n+' 只');buttons.push([btn,k]);
    }
    const tools=el(host,'div','','rw-bar'),q=el(tools,'input');
    q.type='search';q.placeholder='查全部成分 · 股票或代码';
    q.oninput=()=>{page=0;filter='';draw();};
    action(tools,'全部成分',()=>{filter='';q.value='';page=0;draw();});
    const body=el(host,'div'),fold=el(host,'div','','rw-paper');
    fold.hidden=true;
    function explain(s){
      fold.hidden=false;fold.replaceChildren();
      const row=el(fold,'div','','rw-bar');el(row,'h3',(s.name||s.code)+' · '+s.status);
      link(row,'带到 AI 投研复核 ↗','/chat#'+new URLSearchParams({sector:d.name,kind:d.kind,day:d.day,stock:s.code}));
      note(fold,'只预填研究问题，自己决定是否发送。');
      for(const reason of s.reasons)el(fold,'p','· '+reason);
      el(fold,'p','前四日大单 '+sign(s.prior,' 亿')+'　今日 '+sign(s.net,' 亿')+'　五日流入 '+(s.positive??'—')+' 天　剔除本股 '+(s.peers==null?'待核':s.peers?'仍配合':'未配合'));
      if(s.level){
        el(fold,'p','昨日 MA5 '+fmt(s.level,'',3)+'　今日最低 '+fmt(s.low,'',3)+'　收盘 '+fmt(s.price,'',3)+'　今日 MA5 '+fmt(s.ma5,'',3)+'　MA20 '+fmt(s.ma20,'',3));
        el(fold,'p','前 20 日高点 '+fmt(s.high20,' 元',3)+'　近 20 日振幅中位数 '+fmt(s.amplitude,'%')+'　五日涨跌 '+sign(s.ret5,'%'));
        note(fold,'本次结构下限 '+fmt(Math.max(s.guard,s.ma20),' 元',3)+'。后续收盘跌破这条参考线，或板块资金失去配合，需重新判断。');
      }
      fold.scrollIntoView({block:'nearest'});
    }
    function draw(){
      fold.hidden=true;body.replaceChildren();
      for(const [btn,k] of buttons)btn.setAttribute('aria-pressed',String(filter===k));
      const rows=d.rows.filter(r=>(!filter||r.status===filter)&&((r.name||'')+r.code).includes(q.value.trim()));
      const add=table(body,['股票','结论','收盘 / 元','回踩','量 / 前五均量','五日大单 / 亿','首要反证','细项']);
      for(const s of rows.slice(page*12,page*12+12)){
        add(stock(s),s.status,fmt(s.price,'',3),s.test||'—',fmt(s.volume,' 倍'),color(s.five,''),s.reasons[0]||'所列条件通过',td=>action(td,'看依据',()=>explain(s)));
      }
      const pager=el(body,'div','','rw-bar');note(pager,rows.length?'共 '+rows.length+' 只 · 第 '+(page+1)+' 页':'当前筛选无符合项');
      action(pager,'上页',()=>{page--;draw();}).disabled=!page;
      action(pager,'下页',()=>{page++;draw();}).disabled=(page+1)*12>=rows.length;
    }
    draw();
  }
  let pinned=null;
  function fromBoard(){
    const p=new URLSearchParams(location.hash.slice(1));
    if(!p.has('scope'))return false;
    const scope={date:p.get('day'),name:p.get('theme'),type:p.get('scope'),pool:p.get('pool')};
    if(!/^\d{8}$/.test(scope.date||'')||!['industry','concept'].includes(scope.type)||!scope.name||
       scope.name.length>120||!/^[a-f0-9]{24}$/.test(scope.pool||'')){
      $('detail').textContent='板块链接不完整，请返回板块全景重选。';return true;
    }
    pinned=scope;date.value=iso(scope.date);open('focus');return true;
  }

  function matrix(d){
    const top=el(host,'div','','rw-bar');
    el(top,'h2',d.name+' · '+(d.kind==='industry'?'申万二级':'概念')+'成分');
    link(top,'在板块内做因子选股 ↗','/screener?'+new URLSearchParams({scope:d.kind,theme:d.name,day:d.day,pool:d.pool}));
    action(top,'优选复核',()=>open('focus'));
    action(top,'换主题',()=>open('topics'));
    const full=d.stocks.filter(s=>[s.net,s.five,s.bias].every(num));
    const both=s=>s.net>0&&s.five>0&&s.bias>0;
    note(host,'有效收盘 '+d.stocks.length+' 只，资金与均线齐备 '+full.length+' 只。其中 '+full.filter(both).length+' 只站上 MA20，且今日和近 5 日大单净额均为正。近 5 日包含今天。');
    note(host,'按当周截至该日收盘已存的同名成分匹配（'+d.source+'），可能与热度表原样本不同。TuShare 日线、逐股大单及当日因子表，金额单位为亿元。大单净额不等于机构仓位。点股票进入独立个股页，日期以该页为准。');
    const tools=el(host,'div','','rw-bar'),q=el(tools,'input');
    q.placeholder='名称或代码';q.type='search';
    const filter=select(tools,'证据',[['all','全部'],['both','价资同向'],['div','价涨资出'],['missing','证据不全']],'all',draw);
    const sort=select(tools,'排序',[['amount','成交额 ↓'],['five','五日大单 ↓'],['net','当日大单 ↓'],['pct','涨跌幅 ↓'],['rps','RPS120 ↓']],'amount',draw);
    const box=el(host,'div');
    q.oninput=draw;draw();
    function draw(){
      const list=d.stocks.filter(s=>(s.code+(s.name||'')).includes(q.value.trim())&&
        ({all:true,both:both(s),div:s.pct>0&&s.net<0&&num(s.net),missing:![s.net,s.five,s.bias].every(num)})[filter.value])
        .sort((a,b)=>(b[sort.value]??-Infinity)-(a[sort.value]??-Infinity));
      box.replaceChildren();note(box,'当前 '+list.length+' 只');
      const add=table(box,['股票','收盘 / 元','当日','成交额','当日大单','近 5 日大单','距 MA20','RPS120','核对重点']);
      for(const s of list)add(stock(s),fmt(s.price),color(s.pct,'%'),fmt(s.amount),color(s.net),color(s.five),color(s.bias,'%'),fmt(s.rps),
        ![s.net,s.five,s.bias].every(num)?'证据不全':s.pct>0&&s.net<0?'价涨资出':both(s)?'价资同向':s.bias<0?'仍低于均线':'分歧观察');
    }
  }
  const drivers={
    'AI算力·芯片':'芯片设计端有量产订单吗？代工排期和封测利用率能否印证，还是仍处于送样阶段？',
    'AI算力·光/PCB/连接':'交换机升级是否带来高速光模块与连接器批量交付？核对产品速率和交付时间。',
    'AI算力·服务器/散热':'服务器采购是否包含液冷方案？分开核对中标、交付和验收规模。',
    'AI应用·大模型/软件':'模型调用增长能否转成付费与续费？再查推理成本和毛利率。',
    '具身智能·机器人':'整机订单是否已分解到关节和传感器？区分样机验证与批量采购。',
    '稀土永磁':'原料价格变化后，磁材能否调价？同时核对库存成本、订单与毛利率。',
    '有色·小金属':'价格变化来自供给还是需求？对照库存、矿山产量和下游采购量。',
    '军工':'订单何时交付验收？对照合同负债、收入确认和应收账款回收。',
    '消费电子':'终端销量与备货是否同步？查零部件订单及渠道库存，区分备货与实际销售。',
    '光伏':'各环节降价幅度是否一致？对照硅料、电池片和组件价差、开工率与库存。',
    'PCB':'高端板是否已通过客户认证并量产？对照良率、产能利用率和覆铜板成本。',
    '医疗器械':'中标能否转成装机和耗材复购？核对实际采购量与降价幅度。'
  };
  function chainEvidence(paper,d){
    const x=el(paper,'section','','rf-lead');
    el(x,'h3','哪些环节有多数个股和资金配合？');
    const confirm=d.layers.filter(l=>l.detail?.status==='量价配合').map(l=>l.title);
    const caution=d.layers.filter(l=>l.detail?.status==='净额依赖单股').map(l=>l.title);
    el(x,'p',confirm.length?'价资配合　'+confirm.join('、'):'暂时没有环节同时通过连续资金和内部广度检查。');
    if(caution.length)el(x,'p','去掉最大净流入个股后，净额不再为正　'+caution.join('、'));
    note(x,'至少 3 只有效成分，今天上涨和大单流入都过半，前四日合计与今日净额均为正，剔除最大流入后今日仍为正。多环节同时符合也不能确定传导顺序。');
    if(Object.hasOwn(drivers,d.name)){
      el(paper,'h3','产业逻辑还要核对什么？');
      el(paper,'p',drivers[d.name]);
    }
    el(paper,'h3','同日新闻线索');
    if(!d.headlines?.length)note(paper,d.headlines?'没有命中成分股全名的标题。':'缺同日可核对的要闻档案。');
    for(const item of d.headlines||[]){
      const row=el(paper,'div');
      el(row,'b',item.title);
      note(row,item.source+' · '+item.stamp+' · '+item.layers.join('、')+(item.after?' · 收盘后，不能解释当天走势':' · 仅标题关联，需核对公告'));
    }
    el(paper,'h3','下一交易日怎么验证');
    note(paper,'先看领先环节上涨家数能否保持过半，再看剔除单只股票后大单是否仍为正。若只剩龙头上涨或其他环节转弱，产业链扩散判断就要下调。');
  }
  function sampleEvents(d){
    const data=d.events;
    el(host,'h3','公告明细 · 站内已存样本');
    if(!data){note(host,'样本档案暂不可用，未补采。');return;}
    note(host,'TuShare 单股快照 · '+iso(d.day)+'。仅含当天存过的股票，样本范围随日变化。按公告日查增减持与回购，按计划解禁日查区间及未来 30 天。');
    const controls=el(host,'div','','rw-bar');
    const choose=select(controls,'公告类型',[['holder','股东增减持'],['repurchase','回购进度'],['release','限售解禁']],'holder',reset);
    const q=el(controls,'input');q.placeholder='股票代码';q.oninput=reset;
    const area=el(host,'div');
    let page=0;draw();
    function reset(){page=0;draw();}
    function draw(){
      area.replaceChildren();
      const key=choose.value,g=data.groups[key];
      const rows=g.rows.filter(s=>s.code.includes(q.value.trim()));
      note(area,'可读文件 '+g.checked+' / '+g.files+'　重复记录 '+g.duplicates+'　排除不合规或未来公告 '+g.invalid+'　匹配 '+rows.length+' 条');
      if(!g.checked){note(area,'当日没有可核对的该类样本，不代表市场没有事件。');return;}
      const release=key==='release',buy=key==='repurchase';
      note(area,release?'按计划显示，不能视作已经卖出。':buy?'实施与完成金额是程序进度，可能为累计披露。缺少唯一方案编号，不把多次公告相加。':'每条金额按变动股数和均价估算，缺价不计金额。公告日期不一定是成交日。');
      const add=table(area,['股票','公告日','进度 / 类型',release?'计划解禁日':buy?'报告截止日':'变动 / 万股',release?'计划 / 万股':buy?'披露金额 / 亿':'估算金额 / 亿']);
      for(const r of rows.slice(12*page,12*page+12))add(stock(r),iso(r.ann),r.status,
        release?iso(r.day):buy?r.end?iso(r.end):'—':fmt(r.volume),fmt(release?r.volume:r.amount,'',4));
      if(rows.length>12){
        const pager=el(area,'div','','rw-bar');
        action(pager,'上页',()=>{page--;draw();}).disabled=!page;
        note(pager,'第 '+(page+1)+' 页');
        action(pager,'下页',()=>{page++;draw();}).disabled=12*(page+1)>=rows.length;
      }
    }
  }
  function ledger(d){
    const section=el(host,'details');
    el(section,'summary','补充核对 IPO、增发、分红与资本供需 · 本地事件表');
    note(section,'未接入连续全市场发行、回购与分红明细。可在浏览器中独立复核有权使用的标准事件表，不上传、不与站内样本相加。');
    el(section,'code',CloseWave.eventHeader);
    note(section,'UTF-8 CSV。每行对应一笔唯一事件。编号在文件中须唯一，代码带交易所后缀，日期 YYYYMMDD。公告日在观察日及以前，金额为非负人民币元，最多两位小数。');
    note(section,'类型为增持、减持、回购、IPO、增发、现金分红。只填已完成的逐笔金额，回购用独立发生额。依次按成交日、回购实际日、上市日、发行日、除权除息日归期。分红用税前总额。待发行、预案和滚动累计值不导入。');
    const picker=el(section,'input');picker.type='file';picker.accept='.csv';picker.setAttribute('aria-label','本地资本事件文件');
    const output=el(section,'div');let rev=0;
    picker.onchange=async()=>{
      const f=picker.files[0],id=++rev;output.replaceChildren();if(!f)return;
      try{
        if(f.size>8*1024*1024)throw Error('事件文件限 8 MiB。');
        const text=new TextDecoder('utf-8',{fatal:true}).decode(await f.arrayBuffer());
        if(id!==rev)return;
        const x=CloseWave.capital(text,d.start,d.day);
        const types=CloseWave.kinds;
        const yi=v=>v==null?'—':(v/1e10).toFixed(10).replace(/\.?0+$/,'');
        el(output,'h3','文件内四项差额　'+(x.balance==null?'四项未齐':yi(x.balance)+' 亿'));
        note(output,'只计算文件内的增持＋回购－减持－IPO。四项都出现才计算。不含增发和现金分红，不能代表全市场净流入。事件真实性、唯一性和范围须核实原始凭证。');
        note(output,'有效 '+x.count+' 笔 · 区间外 '+x.skipped+' 笔 · 空白以 — 表示，单位亿元。');
        const add=table(output,['事件日期',...types]);
        add('区间合计',...types.map(k=>yi(x.total[k])));
        for(const day of Object.keys(x.days).sort().reverse())add(iso(day),...types.map(k=>yi(x.days[day][k])));
      }catch(e){if(id===rev)output.textContent=e.message;}
    };
  }

  function report(d){
    const top=el(host,'div','','rw-bar');
    select(top,'选择产业链',d.options.map(x=>[x,x]),chain,k=>{chain=k;open('chain');});
    link(top,'产业链图谱 ↗','/chain');
    const paper=el(host,'article','','rw-paper');
    el(paper,'small',iso(d.day)+'　/　产业链收盘研究');
    el(paper,'h2',d.name+'，强势集中在哪一环？');
    const valid=d.layers.filter(s=>num(s.pct)).sort((a,b)=>b.pct-a.pct);
    const first=valid[0],last=valid.at(-1);
    if(valid.length>=2&&first.pct>last.pct){
      el(paper,'p',first.title+'相对领先（'+sign(first.pct,'%')+'），与'+last.title+'相差 '+fmt(first.pct-last.pct)+' 个百分点。'+
        (first.pct<=0?'领先环节也没有上涨。':first.up*2<=first.count?'领先环节上涨不足或等于半数，留意少数大涨个股的影响。':
          !num(first.net)?'领先环节缺少完整的资金证据。':first.net<=0?'领先环节上涨，但大单合计未流入，存在分歧。':'领先环节多数上涨，大单合计为正。下一交易日复核这两个条件能否延续。'));
    }else note(paper,'可比环节不足或收益相同，暂不排序。');
    note(paper,'本站当前产业链清单 · TuShare 日线和大单 · 去重匹配 '+d.matched+'/'+d.total+' 只。按各环节有效成分等权，覆盖不足九成留空。跨环节可能重叠，不相加。静态名单复算，不能当作历史当时已知的选股池。');
    chainEvidence(paper,d);
    for(const layer of d.layers){
      el(paper,'h3',layer.title);
      if(layer.nodes?.length)note(paper,'细分方向　'+layer.nodes.join(' · '));
      el(paper,'p','上涨 '+layer.up+'/'+layer.count+' 只（清单 '+layer.total+' 只）　等权 '+sign(layer.pct,'%')+'　大单净额 '+sign(layer.net,' 亿'));
      if(layer.detail){
        const v=layer.detail;
        el(paper,'b',v.status);
        note(paper,'连续资金覆盖 '+v.coverage+'/'+layer.count+'　前四日合计 '+sign(v.prior,' 亿')+'　剔除今日最大流入后 '+sign(v.without,' 亿'));
      }
      if(layer.leaders.length){
        const add=table(paper,['成交额居前','涨跌幅','成交额 / 亿','大单 / 亿']);
        for(const s of layer.leaders)add(stock(s),color(s.pct,'%'),fmt(s.amount),color(s.net));
      }
    }
    note(paper,'这份报告由归档计算生成，仅描述当日表现。成交活跃不能证明订单、营收或产业政策发生了变化。');
  }
  const labels={margin_balance:['融资余额','亿'],margin_buy_ratio:['融资买入占比','%'],
    mainflow_total:['沪深主力净额','亿'],northbound_turnover:['北向成交额','亿'],float_release:['未来四周解禁估值','亿']};
  function capital(d){
    const top=el(host,'div','','rw-bar');
    el(top,'h2','资本动向');
    select(top,'自然日范围',[7,30,90].map(n=>[n,'近 '+n+' 天']),span,n=>{span=+n;open('capital');});
    const days=Object.keys(d.series).sort(), keys=Object.keys(labels);
    note(host,iso(d.start)+' 至 '+iso(d.day)+' · 按指标所属日去重，共 '+days.length+' 个有记录的日期。融资可能滞后。北向成交额只反映活跃度，解禁估值不代表实际卖出。');
    const grid=el(host,'div','','rw-grid'),plot=el(host,'div');
    function show(key){
      plot.replaceChildren();
      const [title,unit]=labels[key], points=days.filter(k=>d.series[k][key]);
      const vs=points.map(k=>d.series[k][key].value);
      const last=d.series[points.at(-1)][key];
      el(plot,'h3',title+' · '+points.length+' 个有效观察值');
      note(plot,'来源 '+last.source+'　所属 '+iso(points.at(-1))+'　面板 '+iso(last.panel)+'　写入 '+last.updated);
      if(vs.length<2){note(plot,'单个观察值不能比较变化。');return;}
      const diff=vs.at(-1)-vs[0];
      note(plot,iso(points[0])+' 至 '+iso(points.at(-1))+' 首尾变化 '+sign(diff,unit==='%'?' 个百分点':unit)+'。每条柱对应一个有值日期，缺日不填零。');
      const bars=el(plot,'div','','rw-bars'),scale=Math.max(...vs.map(Math.abs))||1;
      vs.forEach((v,i)=>{
        const p=el(bars,'span'),b=el(p,'i');
        p.title=iso(points[i])+' · '+fmt(v,unit);p.tabIndex=0;p.setAttribute('aria-label',p.title);
        p.onmouseenter=p.onfocus=()=>focus.textContent=p.title;
        b.style.height=100*Math.abs(v)/scale+'%';b.style.background=v<0?'#45c69c':'#88acff';
        if(v<0)b.style.transform='translateY(100%)';
      });
      bars.classList.toggle('mixed',vs.some(x=>x<0));
      const focus=note(plot,iso(points.at(-1))+' · '+fmt(vs.at(-1),unit));
    }
    let chosen=null;
    for(const key of keys){
      const [label,u]=labels[key],day=days.filter(k=>d.series[k][key]).at(-1);
      const btn=action(grid,'',()=>show(key));btn.disabled=!day;el(btn,'span',label);
      el(btn,'strong',day?fmt(d.series[day][key].value,u):'—');el(btn,'small',day?iso(day):'本期缺档');
      if(day&&!chosen)chosen=key;
    }
    if(chosen)show(chosen);
    note(host,'融资买入占比沿用三所买入额与沪深成交额的比值。主力净额为沪深大单及超大单估算。缺少完整的增减持、回购、IPO 与分红明细，暂不合计资本供需差额。');
    sampleEvents(d);
    ledger(d);
    el(host,'h3','面板日度记录');
    const toggle=action(host,'全部日期',()=>{all=!all;draw();});
    const area=el(host,'div');let all=false;draw();
    function draw(){
      area.replaceChildren();toggle.textContent=all?'最近 7 条':'全部日期';
      const add=table(area,['所属日',...keys.map(k=>labels[k].join(' / '))]);
      for(const k of [...days].reverse().slice(0,all?days.length:7))
        add(iso(k),...keys.map(x=>td=>{const r=d.series[k][x];td.textContent=fmt(r?.value);if(r)td.title=r.source+' · 面板 '+iso(r.panel)+' · '+r.updated;}));
    }
  }
  function dailyWave(d){
    el(host,'h2','日线波段 · 回踩与破位');
    const a=d.daily;
    if(!a?.eligible){
      note(host,'本期连续日线、交易日历或复权因子不足。未沿用上期信号。');
      return;
    }
    const box=el(host,'div','','rw-grid');
    for(const k of ['D','K']){
      const rows=a.rows.filter(r=>r.state===k);
      const cell=el(box,'div');
      el(cell,'span',k==='D'?'D · 回踩后收回':'K · 破位确认');
      el(cell,'strong',rows.filter(r=>r.new).length+' 只新触发');
      note(cell,'当日符合 '+rows.length+' 只 · 昨日也符合 '+rows.filter(r=>r.new===false).length+' 只 · 前态待核 '+rows.filter(r=>r.new===null).length+' 只');
    }
    note(host,'TuShare 日线与复权因子 · '+iso(d.day)+' 前复权 · 当日有效价量及因子 '+a.present+' 只，连续 21 日可判断 '+a.eligible+' 只。以下均为日线，不含盘中信号。');
    const rules=el(host,'details');
    el(rules,'summary','看懂条件和失效点');
    note(rules,'D 要求 MA5 高于上行的 MA20，最低价触及或下穿昨天 MA5，收盘超过昨天收盘及今昨两条 MA5。下个收盘若失守 MA5，回踩确认减弱。');
    note(rules,'K 要求收盘低于 MA20，且跌破此前五日最低价或连续两天收在各自 MA20 下。下个收盘若收复 MA20，要重新判断破位。');
    note(rules,'两项都要求当日成交额至少达到前五日均额。新触发要求昨天可判断且不满足同一条件。每次触发只描述该日，不推定后续持仓。');
    const bar=el(host,'div','','rw-bar');
    const state=select(bar,'日线形态',[['D','D 回踩收回'],['K','K 破位']],'D',reset);
    const when=select(bar,'触发范围',[['new','新触发'],['all','全部符合']],'new',reset);
    const q=el(bar,'input');q.placeholder='搜索代码或名称';q.oninput=reset;
    const area=el(host,'div'),detail=el(host,'div','','rw-paper');
    let page=0;draw();
    function reset(){page=0;draw();}
    function draw(){
      detail.hidden=true;area.replaceChildren();
      const rows=a.rows.filter(r=>r.state===state.value && (when.value==='all'||r.new) && (r.code+(r.name||'')).includes(q.value.trim()));
      const make=table(area,['按当日成交额排序','是否新增','收盘 / 元','昨日 MA5','MA20','成交额 / 亿','较前五日均额','依据']);
      for(const r of rows.slice(page*12,page*12+12)){
        const [support,fast,prevSlow,slow,low,floor,prev]=r.levels;
        make(stock(r),r.new===null?'待核':r.new?'新增':'连续符合',fmt(r.price,'',3),fmt(support,'',3),fmt(slow,'',3),fmt(r.amount),fmt(r.ratio,' 倍'),
          td=>action(td,'复核',()=>{
            detail.replaceChildren();detail.hidden=false;
            el(detail,'h3',(r.name||r.code)+' · '+(r.state==='D'?'回踩收回':'破位')+' · '+iso(d.day));
            note(detail,'MA5 '+support+' → '+fast+'　MA20 '+prevSlow+' → '+slow+'　昨收 '+prev+'　最低 '+low+'　收盘 '+r.price+' 元');
            note(detail,r.state==='D'?'触及昨日 MA5 后，收盘重新站上今昨两条 MA5。下一日检查能否守住新的 MA5。':
              '此前五日最低 '+floor+' 元。下一日若收复 MA20，破位判断需重评。');
            note(detail,'成交额为前五日均额的 '+fmt(r.ratio,' 倍',3)+'。显示值已四舍五入，判断使用未舍入值。个股链接进入独立页面，按该页日期阅读。');
            detail.scrollIntoView({block:'nearest'});
          }));
      }
      const pager=el(area,'div','','rw-bar');note(pager,rows.length?'共 '+rows.length+' 只 · 第 '+(page+1)+' 页':'当前条件无符合项');
      action(pager,'上页',()=>{page--;draw();}).disabled=!page;
      action(pager,'下页',()=>{page++;draw();}).disabled=(page+1)*12>=rows.length;
    }
    const review=el(host,'details');el(review,'summary','过去 20 个交易日 · 新触发后四天，走势延续了吗？');
    note(review,iso(a.start)+' 至 '+iso(d.day)+'。以触发日收盘为起点，与之后第 4 个交易日收盘对照。只统计中间没有断档的样本。');
    const add=table(review,['样本','总次数','可比较','上涨','持平','下跌','涨跌中位数','待满四日','后续缺档']);
    for(const [key,label] of [['D','D 新触发'],['K','K 新触发'],['base','全部可判前态的股日']]){
      const v=a.review[key];add(label,v.total,v.mature,v.up,v.mature-v.down-v.up,v.down,color(v.median,'%'),v.pending,v.gaps);
    }
    note(review,'同一股票可多次出现，样本可能重叠。对照组包含触发样本，日期分布可能不同。只用于回顾方向，未模拟成交与成本，不能当作策略胜率。');
  }

  function wave(d){
    dailyWave(d);
    const section=el(host,'details');
    el(section,'summary','15 分钟波段 · 本地文件复验');
    minuteWave(d,section);
  }
  function minuteWave(d,host){
    const id=generation;
    el(host,'h2','15 分钟波段 · 收盘复验');
    note(host,'本地文件模式 · 未接入标准全市场分钟源。仅处理你选择的标准前复权 15 分钟 K 线，不上传、不保存。复权与来源需自行核对，站内仅校验格式、时点和价量。');
    const help=el(host,'details');
    el(help,'summary','D / K 具体怎么算？展开看文件格式');
    note(help,'本站规则 v1。D 代表回踩收回。MA5 高于向上的 MA20，本根最低价触及或跌破前一根 MA5，收盘高于前后两根 MA5 和上一收盘。K 代表破位，收在 MA20 下且跌破前五根最低价，或连续两根收在各自 MA20 下。两种新信号均要求成交额不低于过去三个交易日同一时段平均值。');
    note(help,'D 在多头趋势且收盘不低于 MA20 时延续，K 在收盘低于 MA20 时延续，其余转观察。仅状态首次进入时记信号。断档后重新积累 49 根，午休和隔夜按交易日历衔接。');
    el(help,'code',CloseWave.header);
    note(help,'UTF-8 纯 CSV，字段不带引号。代码含交易所后缀，时间为北京时间 YYYYMMDD HH:mm（结束时刻），成交额单位元，前复权锚点填 '+d.day+'。可用范围 '+d.days[0]+' 至 '+d.day+'，每交易日 09:45 至 11:30、13:15 至 15:00 共 16 根。');
    const file=el(host,'input');file.type='file';file.accept='.csv';file.setAttribute('aria-label','标准前复权 15 分钟 CSV');
    const result=el(host,'div');
    let sequence=0;
    file.onchange=async()=>{
      const f=file.files[0], ticket=++sequence;
      result.replaceChildren();
      if(!f)return;
      try{
        if(f.size>32*1024*1024)throw Error('单次限 32 MiB。');
        const text=new TextDecoder('utf-8',{fatal:true}).decode(await f.arrayBuffer());
        if(id!==generation||ticket!==sequence)return;
        const stocks=CloseWave.parse(text,d.days);
        showWave(result,stocks,d);
      }catch(e){if(ticket===sequence)result.textContent=e.message;}
    };
  }
  function candles(parent,bars,row){
    const ns='http://www.w3.org/2000/svg',svg=document.createElementNS(ns,'svg');
    svg.setAttribute('viewBox','0 0 560 160');
    svg.setAttribute('aria-label','截至所选时点的 24 根 15 分钟 K 线');
    svg.setAttribute('role','img');parent.append(svg);
    const data=Array.from({length:24},(_,i)=>bars.get(row.ix-23+i));
    const lo=Math.min(...data.map(k=>k.low)),hi=Math.max(...data.map(k=>k.high));
    const y=p=>hi===lo?80:146-132*(p-lo)/(hi-lo);
    function shape(tag,attrs){
      const item=document.createElementNS(ns,tag);
      for(const [k,v] of Object.entries(attrs))item.setAttribute(k,v);
      svg.append(item);return item;
    }
    data.forEach((b,i)=>{
      const x=12+23*i,color=b.close>b.open?'#ff7384':b.close<b.open?'#50c799':'#b4c4e5';
      shape('line',{x1:x,x2:x,y1:y(b.low),y2:y(b.high),stroke:color});
      const bar=shape('rect',{x:x-7,y:y(Math.max(b.open,b.close)),width:14,
        height:Math.max(1,Math.abs(y(b.close)-y(b.open))),fill:color});
      const title=document.createElementNS(ns,'title');
      title.textContent=b.time+'　开 '+b.open+'　高 '+b.high+'　低 '+b.low+'　收 '+b.close;
      bar.append(title);
    });
    note(parent,data[0].time+' 至 '+row.time+'　前复权 · 区间低 '+fmt(lo,'',3)+'　高 '+fmt(hi,'',3));
  }
  function showWave(box,stocks,d){
    const ends=stocks.map(s=>s.end),events=stocks.flatMap(s=>s.signals).sort((a,b)=>b.time.localeCompare(a.time));
    const bar=el(box,'div','','rw-bar');
    const mode=select(bar,'范围',[['end','每日状态 · 15:00'],['events','信号记录 · 文件全区间']],'end',reset);
    const state=select(bar,'状态',[['','全部'],['D','D 收回'],['K','K 破位'],['观察','观察'],['待核','待核']],'',reset);
    const find=el(bar,'input');find.placeholder='代码或名称';find.oninput=reset;
    const grid=el(box,'div','','rw-grid');
    for(const k of ['D','K','观察','待核']){
      const card=el(grid,'div');el(card,'span',d.day+' · '+k);el(card,'strong',ends.filter(s=>s.state===k).length+' 只');
    }
    const reviewBox=el(box,'details');
    el(reviewBox,'summary','信号复验 · 按触发时上涨面分组');
    note(reviewBox,'比较信号收盘与后四根连续收盘的终值。D 上涨、K 下跌算方向延续，持平计未延续。按当时高于昨收的股票占比，至少 30 只且覆盖文件股票九成才分组。文件可有选样偏差，不能代表全市场。统计跟随名称与状态筛选。');
    const metrics=el(reviewBox,'div');
    const check=el(box,'p'),panel=el(box,'div'),detail=el(box,'div','','rw-paper');
    detail.hidden=true;
    let page=0;render();
    function reset(){page=0;detail.hidden=true;render();}
    function render(){
      panel.replaceChildren();
      const matches=r=>(r.code+r.name).includes(find.value.trim())&&(!state.value||state.value===r.state);
      const rows=(mode.value==='end'?ends:events).filter(matches);
      metrics.replaceChildren();
      const stats=CloseWave.review(events.filter(matches));
      const line=table(metrics,['信号','上涨面','次数','延续','未延续','待满四根','中途断档','延续占比','涨跌中位数']);
      for(const s of stats)line(s.state,s.group,s.n,s.ok,s.fail,s.pending,s.gaps,fmt(s.rate,'%'),color(s.median,'%'));
      if(!stats.length)note(metrics,'当前条件没有已记录的新信号。');
      check.textContent=mode.value==='end'?'顶部计数按文件全部证券。末根状态与末根新信号分别展示。':
        ['D','K'].map(k=>{
          const all=rows.filter(x=>x.state===k),valid=all.filter(x=>num(x.after));
          const n=valid.filter(x=>k==='D'?x.after>0:x.after<0).length;
          return k+' 延续 '+n+'，未延续（含持平）'+(valid.length-n)+'，待观察或断档 '+(all.length-valid.length);
        }).join('　')+'。比较信号收盘与后 4 根收盘，可跨日。样本可重叠，未计成本与成交约束，不是交易胜率。';
      const add=table(panel,['股票','状态','本根新信号','K 线结束','前复权 / 元','成交额 / 万','同刻额比','后 4 根','依据']);
      for(const r of rows.slice(page*25,page*25+25)){
        add(r.name+' '+r.code,r.state,r.signal||'—',r.time||'—',fmt(r.close,'',3),fmt(r.amt/1e4),fmt(r.ratio),color(r.after,'%'),
          td=>r.reason?el(td,'span',r.reason):action(td,'查 K 线',()=>{
            detail.hidden=false;detail.replaceChildren();
            el(detail,'h3',r.name+' · '+r.time+'　'+(r.signal?'新 '+r.signal:r.state));
            note(detail,'前 MA5 '+fmt(r.support,'',3)+' → '+fmt(r.fast,'',3)+'　前 MA20 '+fmt(r.prevSlow,'',3)+' → '+fmt(r.slow,'',3)+'　前五低 '+fmt(r.floor,'',3));
            note(detail,[['趋势',r.trend],['收回',r.reclaim],['破位',r.broken],['成交额',r.ratio>=1]].map(([k,v])=>k+(v?' ✓':' 未满足')).join('　'));
            if(r.signal)note(detail,'触发时文件内上涨 '+r.breadth+'，'+r.regime+'。'+(r.pending?'后续不足四根':r.gap?'中途断档':'后四根涨跌 '+sign(r.after,'%')));
            const bars=stocks.find(s=>s.code===r.code).bars;
            candles(detail,bars,r);
            const line=table(detail,['结束时间','开','高','低','收','成交额 / 万']);
            for(let i=r.ix-5;i<=r.ix;i++){
              const k=bars.get(i);line(k.time,k.open,k.high,k.low,k.close,fmt(k.amt/1e4));
            }
            detail.scrollIntoView({block:'nearest'});
          }));
      }
      const pager=el(panel,'div','','rw-bar');note(pager,'共 '+rows.length+' 项 · 第 '+(page+1)+' 页');
      action(pager,'上页',()=>{page--;render();}).disabled=!page;
      action(pager,'下页',()=>{page++;render();}).disabled=(page+1)*25>=rows.length;
    }
  }
  for(const b of document.querySelectorAll('[data-research]'))b.onclick=()=>{
    if(['matrix','focus'].includes(b.dataset.research)&&!pinned)date.value=iso(curDate);
    open(b.dataset.research);
  };
  date.onchange=$('rw-refresh').onclick=()=>open(tab);
  function inspect(d,v){
    const block=document.createElement('div');block.className='sec';
    $('detail').prepend(block);
    const top=el(block,'div','','rw-bar');
    el(top,'h3','量价核对 · '+iso(d.trade_date));
    action(top,'AI 优选 →',()=>open('focus'));
    action(top,'查看成分矩阵 →',()=>{date.value=iso(curDate);open('matrix');});
    link(top,'板块诊断 ↗','/sector-desk?'+new URLSearchParams({date:curDate,[curType]:sel,from_day:curDate}));
    const a=v?.today,b=v?.three,p=d.pct_chg_3d,m=d.breadth_ma20;
    note(block,'同名'+(curType==='industry'?'行业':'概念')+'热度表 · 样本 '+(d.sample_count??'—')+' · 热度分不代表上涨概率。');
    if(v){
      note(block,'逐股大单复算 '+v.n+' 只 · 此前两日合计 '+sign(v.prior,' 亿')+'，今日 '+sign(a,' 亿')+'，三日合计 '+sign(b,' 亿')+'。');
    }else note(block,'三日逐股资金未通过同名成分、覆盖和金额复核，或正在核对其他板块。旧汇总仅供查阅，不判断资金方向。');
    const clues=[];
    if([b,p].every(num))clues.push(p>0&&b>0?'近三日价格和资金同向向上':p>0?'近三日价格上涨，资金没有同步净流入':b>0?'资金为正，价格尚未跟上':'近三日价资均未走强');
    if(num(m))clues.push(m>50?'超过一半有效样本站上 20 日线':'站上 20 日线的有效样本未过半');
    if(a<0&&b>0)clues.push('三日净额虽为正，今天已有流出');
    if(v?.prior<=0&&a>0&&b>0)clues.push('此前两日合计未流入，三日转正主要由今天拉动');
    el(block,'p',(clues.join('。')||'缺少可比数据')+'。');
    note(block,'下一交易日复核大单净额和 20 日广度。若资金转负或广度回落至一半以下，价资共振的依据会减弱。');
  }
  return {inspect,fromBoard};
})();

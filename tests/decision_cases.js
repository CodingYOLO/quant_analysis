// Browser layout and interaction fixture only. No personal records or actual quotes.
const day='20010101';
const fixture={brief:'fixture',day,checked:'示例',latest:true,market:{n:100,up:58},change:-5.4,turnover:13000,
  heading:'只等回踩，不追高',note:'成交额低于此前五日均值。留意板块走强时，跟涨家数能否继续增加。',
  series:[48,51,23,72,66,58].map(up=>({up,n:100})),dates:['20001225'],boards:{industry:100,concept:200},
  picks:['先进制造','科技硬件','特色材料'].map((name,i)=>({name:name+'（示例）',kind:i===1?'concept':'industry',phase:['启动观察','主升观察','加速'][i],up:12-i,matched:16,positive:5-i,five:12.3+i,relative:1.2+i,pool:'demo'}))};
const item=i=>({code:'示例'+i,name:'样本'+('甲乙丙丁戊己庚辛壬癸'[i%10]),industry:'示例行业',pct:i%2?1.4:-.2,close:12.1+i,volume:.55,net5:i%2?-2.19:.84,ref:{mode:'趋势回踩',test:'缩量收回'}});
const views=[];
window.fetch=async url=>{
  const p=new URL(url,'https://example.invalid').searchParams,v=p.get('view');views.push(v);
  let r;
  if(v==='risks')r={day,alerts:1,unknown:1,items:[{state:'留意',name:'专属示例',why:'单元测试'},{state:'资料不足'}]};
  if(v==='overview')r=fixture;
  if(v==='scan')r={day,kind:p.get('kind')||'market',history:271,eligible:98,pool:100,mapped:102,total:13,updated:'示例',page:+p.get('page'),size:12,revision:'abc',version:'demo',items:Array.from({length:p.get('page')==='1'?1:12},(_,i)=>item(i+12*p.get('page')))};
  if(v==='scan'&&p.get('brief')==='fixture')r.plans=fixture.picks.map((b,i)=>({...b,count:6,checked:5,
    stock:{...item(i),net5:1.24,previous:.90,net:.34,ret5:3.5,priority:i?3:2,status:i?'等资金持续':'等回踩',climate:'thin',
      mode:'趋势回踩',reason:'前收均线多头',test:'尚未回踩',positive:i?2:4,level:11+i,zone:[10.89+i,11.11+i],
      ceiling:11.11+i,obstacle:12.3+i,caution:i?'近五日流入不足三天，防单日拉动。':'收盘高于观察区，直接走高就放弃追价。'}}));
  if(v==='card')r={day,...item(1),state:'缩量收回',why:'示例',confirm:'继续观察',space:{up:2,down:1,ratio:2},updated:'示例',name:'<b>示例</b>',support:[10,11],resistance:[13,14]};
  if(!r)throw Error('unexpected route');
  return {ok:true,json:async()=>r};
};
window.addEventListener('load',()=>setTimeout(async()=>{
  const q=s=>document.querySelector(s),test=(x,m)=>{if(!x)throw Error(m)},pause=()=>new Promise(resolve=>setTimeout(resolve,40));
  const fits=()=>test(document.documentElement.scrollWidth<=innerWidth,'overflow '+document.documentElement.scrollWidth);
  try{
    test(views.join()==='risks,overview,scan','order '+views.join());fits();
    const nav=q('body>nav'), rows=[...nav.querySelectorAll('.navrow')];
    test(nav.offsetHeight>0&&rows.length===2&&rows.every(r=>r.offsetHeight>0),'navigation hidden');
    test(q('nav [aria-current=page]')?.getAttribute('href')==='/','home marker');
    for(const href of ['/realtime','/sector-desk','/portfolio','/?reports=1']){
      test(q('nav a[href="'+href+'"]')?.offsetWidth&&q('.bar a[href="'+href+'"]')?.offsetWidth,'missing '+href);
    }
    test(q('nav a[href="/chat"]')?.offsetWidth&&q('nav a[href="/macro"]')?.offsetWidth,'missing full menu');
    const allFit=()=>test(rows.every(r=>r.scrollWidth<=r.clientWidth+1),'clipped navigation');
    if(innerWidth<=980){
      test(rows.every(r=>r.scrollWidth>r.clientWidth&&getComputedStyle(r).overflowX==='auto'),'swipe');
      const toggle=q('#expand-nav');
      toggle.click();fits();allFit();
      test(toggle.getAttribute('aria-expanded')==='true','expand');
      toggle.click();fits();
      test(toggle.getAttribute('aria-expanded')==='false'&&nav.offsetHeight>0,'collapse');
    }else allFit();
    test(document.querySelectorAll('.item').length===5,'first five');
    test(!q('#risk').innerText.includes('专属示例'),'privacy');
    test(q('#verdict').innerText.includes('暂不新增买入计划')&&q('#verdict').innerText.includes('样本甲'),'verdict');
    test(q('.direction .idea').innerText.includes('10.89')&&q('.direction .idea').innerText.includes('放弃'),'guard');
    if(!window.frameElement){q('#asof').textContent='布局示例 · 非真实金融数据';return}
    q('.idea summary').click();test(q('.idea').innerText.includes('此前五日均量'),'details');fits();
    q('.idea summary').click();q('.direction .study').click();await pause();
    test(q('#review').open,'stock');q('#dismiss').click();q('#risk summary').click();fits();
    q('#pager button').click();test(document.querySelectorAll('.item').length===12,'expand');
    q('#pager button').click();await pause();test(q('.item').textContent.includes('示例12'),'page 2');
    q('.item').click();await pause();test(q('#review').open&&q('.dc strong').textContent.includes('<b>')&&!q('.dc strong b'),'card text');fits();
    q('#dismiss').click();q('.direction button').click();await pause();test(q('#scope').textContent==='先进制造（示例）','scope');
    q('#actions button').click();await pause();test(q('#scope').textContent==='全市场','reset');
    q('#modes button:nth-child(2)').click();await pause();test(q('#modes button:nth-child(2)').ariaPressed==='true','mode');
    const count=views.length;
    if(innerWidth<=980)rows[0].scrollLeft=80;
    window.scrollTo(0,600);
    test(q('.bar').getBoundingClientRect().top===0,'shortcut position');
    q('#tools').click();fits();
    test(scrollY===0&&rows[0].scrollLeft===0&&document.activeElement===q('nav [aria-current=page]'),'return to navigation');
    test(count===views.length,'unexpected refresh');
    document.body.dataset.result='OK'+innerWidth;
  }catch(e){document.body.dataset.result=e.message}
},180));

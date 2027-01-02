// Browser-only fixture. Inject before any page code. No provider, account or model.
(()=>{
  const errors=[],calls=[];
  window.addEventListener('error',e=>errors.push(e.message));
  const samples=Array.from({length:20},(_,i)=>({concept:'概念示例'+i,industry:'行业示例'+i,
    pct_chg:i/10,code:String(i),net_amount:i-10,main_flow:i-10,lead:'样本甲',company_num:8,rank:20-i}));
  window.fetch=async url=>{
    calls.push(url);
    const path=String(url).split('?')[0],d={date:'20010101',rows:samples,
      kpi:{board_count:20,concept_count:20,avg_pct:.1,total_up:10,total_down:8,total_flow:-10}};
    if(path==='/api/mainline')Object.assign(d,{
      analysis:'【风格切换】\n先看资金流入是否伴随上涨面扩大。**成交额和广度要分别核实。**\n---\n**主线候选一 · 示例方向**\n① **资金证据**　对照板块内上涨家数和资金连续性，先区分流出收窄和已经转正。\n② **催化剂与政策**　用当时披露的信息交叉核对。\n③ **风险与证伪**　只有少数个股走强时，暂不推断整个板块转强。',
      news:['仅作离线字体测试 <img>'],web:[{title:'样本 <em>',url:'javascript:void(1)'}],
      ind_evidence:[{name:'样本 <b>',cum5:.8}],disclaimer:'排版演示 · 非真实行情'});
    return {ok:true,json:async()=>['/api/mainline','/api/concept','/api/industry'].includes(path)?
      {ok:true,data:d}:{ok:false,error:'排版示例'}};
  };
  window.addEventListener('load',()=>setTimeout(()=>{
    const q=s=>document.querySelector(s),test=(x,m)=>{if(!x)throw Error(m)};
    const body=document.body,size=s=>parseFloat(getComputedStyle(q(s)).fontSize);
    try{
      const main=q('#ml-analysis'),text=main?'#ml-analysis p':'#mtf-ai',cell=main?'#tbl tbody td':'#fulltbl .flowgrid span';
      if(main){
        test(q('#ml-analysis h4')&&q('#ml-analysis .ml-mark'),'sections');
        test(!q('#ml-sources a, #ml-sources em, #ml-sources img, #ml-evidence b b, #ml-evidence span b'),'untrusted html');
        test(q('#ml-sources').innerText.includes('<em>'),'literal');
        q('#ml-toggle').click();test(q('#ml-body').style.display==='none','collapse');q('#ml-toggle').click();
      }else{
        renderInto('fulltbl',[{kind:'concept',sector:'概念示例',net_seq:[1,2,3,4,5]}]);
        q(text).textContent='排版测试 · 多周期观察';
      }
      const count=calls.length;
      for(const [k,a,b] of [['normal',16,15],['larger',21,19],['large',18,16]]){
        q('.size-picker button[data-size="'+k+'"]').click();
        test(size(text)>=a&&size(cell)>=b,k+' font '+size(text)+' '+size(cell));
        test(document.documentElement.scrollWidth<=innerWidth,k+' overflow '+document.documentElement.scrollWidth);
        if(main){
          const chart=window._flowChart.getOption();
          test(chart.series[0].data.length===20&&chart.series[0].label.fontSize>=b-1,'series');
          test(chart.xAxis[0].axisLabel.fontSize>=b-1,'x');
        }
        test(q('.sector-read').dataset.size===k&&q('.size-picker button[aria-pressed=true]').dataset.size===k,'button');
      }
      test(count===calls.length,'new request');test(!errors.length,errors[0]);
      body.dataset.result='OK'+innerWidth;
      window.scrollTo(0,document.querySelector('.sector-read').offsetTop-5);
    }catch(e){body.dataset.result=e.message+' '+errors.join(' ')}
  },1500));
})();

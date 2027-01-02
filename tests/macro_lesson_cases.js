// Browser fixture. Load before the rendered macro page with synthetic panel / saved.
let requests=0, hold, mode='normal';
const copy=x=>JSON.parse(JSON.stringify(x));
function response(data){ return {ok:true,json:async()=>data}; }
window.fetch=async(url,init)=>{
  if(String(url).startsWith('/api/macro/panel')){
    const p=copy(panel);
    p.explain_cached='';
    if(url.includes('date=')) {p.date='20240610';p.liquidity=null;p.is_lookback=true;}
    return response(p);
  }
  if(url==='/api/macro/explain'){
    requests++;
    if(mode==='hold') return await new Promise(res=>{hold=res;});
    if(mode==='fail') return response({ok:false});
    return response(copy(saved));
  }
  throw Error('unplanned request');
};
history.replaceState=()=>{};
window.addEventListener('load',async()=>{
  const check=(ok,msg)=>{if(!ok)throw Error(msg);};
  const tick=()=>new Promise(r=>setTimeout(r,15));
  try {
    await tick();
    const by=id=>document.getElementById(id);
    const page=by('macro-class');
    const choose=key=>document.querySelector('[data-topic="'+key+'"]').click();
    const lesson=JSON.parse(saved.text);
    check(window._mac.date===panel.date && !requests,'auto request');
    const html='<img src=x onerror=alert(1)>';
    showClassData({...panel,explain_cached:html});
    check(!by('mc-old').hidden && !by('mc-old').querySelector('img'),'unsafe legacy');
    const stale=copy(lesson);
    stale.facts.fdr007.value++;
    showClassData({...panel,explain_cached:JSON.stringify(stale)});
    check(!by('exp-text').textContent && !requests,'stale cache');
    const injected=copy(lesson);
    injected.lessons.bank.read=html;
    showClassData({...panel,explain_cached:JSON.stringify(injected)});
    check(!by('exp-text').querySelector('img'),'unsafe lesson');
    showClassData(window._mac);
    by('exp-btn').click(); by('exp-btn').click();
    await tick();
    check(requests===1 && by('exp-text').querySelectorAll('li').length===3,'interactive request');
    for(const [k,idx] of Object.entries({bank:1,credit:0,market:0,fx:1})){
      choose(k);
      check(!by('mc-feedback').textContent,'stale quiz');
      by('mc-options').children[1-idx].click();
      check(by('mc-feedback').textContent.startsWith('再想'),'wrong');
      by('mc-options').children[idx].click();
      check(by('mc-feedback').textContent.startsWith('答对'),'correct');
      check(by('exp-text').querySelectorAll('li').length===3,'steps');
      if(k==='credit'){
        const slider=by('mc-repay');
        check(!by('mc-lab').hidden && by('mc-result').textContent.includes('90 元'),'exercise');
        for (const [value,result] of [[10,'110 元，欠款上升'],[20,'100 元，欠款持平']]){
          slider.value=value; slider.dispatchEvent(new Event('input'));
          check(by('mc-result').textContent.includes(result),'change amount');
        }
      } else check(by('mc-lab').hidden,'wrong exercise');
      check(page.scrollWidth<=page.clientWidth+1 && page.getBoundingClientRect().right<=innerWidth+1,'overflow');
    }
    check(requests===1,'topic request');
    mode='fail'; by('exp-btn').click(); await tick();
    check(by('exp-text').querySelectorAll('li').length===3,'lost cache');
    mode='hold'; by('exp-btn').click(); await tick();
    await load('20240610');hold(response(saved)); await tick();
    check(!by('exp-text').textContent && by('exp-btn').disabled && by('mc-day').textContent.includes('06-10'),'race');
    await load(''); mode='normal'; choose('bank');
    by('exp-btn').click(); await tick();
    document.body.dataset.result='ok-'+innerWidth;
    if(!window.frameElement)page.scrollIntoView();
  } catch(e){document.body.dataset.result='failed-'+e.message;}
});

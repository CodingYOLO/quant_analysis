// Offline only. The fixture contains six named examples per board and two active peers.
(async () => {
  const q = sel=>document.querySelector(sel), all = sel=>Array.from(document.querySelectorAll(sel));
  const results = [];
  const expect = (condition,msg)=>{if(!condition)throw new Error(msg);results.push(msg);};
  const mobile=window.matchMedia('(max-width:950px)').matches;
  try {
    expect(all('#sd .board').length===2 && all('#sd button.row').length===10,'two boards');
    expect(q('#sd-info').hidden===mobile,'responsive initial');
    q('#sd .opening .jump').click();
    expect(!q('#sd-info').hidden && q('#sd-info').textContent.includes('行业甲'),'jump');
    expect(q('#sd-info').textContent.includes('只有一只上涨'),'peer conflict');
    expect(q('#sd .tabs [aria-pressed=true]').textContent==='优先复核','focus');
    q('[data-filter="全部"]').click();
    all('#sd button.row')[6].click();
    expect(q('#sd-info').textContent.includes('概念乙'),'linked concept');
    expect(all('#sd-info .track').length===5 && all('#sd-info .stock').length===2,'bars and stocks');
    if(mobile) {
      expect(q('#sd-info').previousElementSibling.getAttribute('aria-expanded')==='true','inline');
      q('#sd-info').previousElementSibling.click();
      expect(q('#sd-info').hidden,'collapse');
    }
    q('[data-filter="分歧风险"]').click();
    expect(all('#sd button.row').length===4,'risk');
    q('[data-filter="回流待证"]').click();
    expect(q('#sd button.row').textContent.includes('单日拉动'),'recovery');
    q('[data-filter="全部"]').click();
    expect(q('#sd-order').value==='five','retain sorting after jump');
    q('#sd-order').value='today';
    q('#sd-order').dispatchEvent(new Event('change'));
    q('[aria-label="行业下一页"]').click();
    expect(q('#sd button.row').textContent.includes('丁') && q('#sd .pager').textContent.includes('6–6 / 6'),'page');
    const find=q('#sd-find'); find.value='概念甲';find.dispatchEvent(new Event('input'));
    expect(all('#sd button.row').length===1,'search');
    find.value='无此板块';find.dispatchEvent(new Event('input'));
    expect(!q('#sd button.row') && q('#sd-info').hidden,'empty');
    find.value='';find.dispatchEvent(new Event('input'));
    const order=q('#sd-order');
    for(const field of ['heat','five','breadth','twenty','today','out']) {
      order.value=field;order.dispatchEvent(new Event('change'));
      expect(all('#sd button.row').length===10,field);
    }
    expect(q('#sd button.row').textContent.includes('丁'),'out order');
    if (mobile) q('#sd button.row').click();
    expect(document.documentElement.scrollWidth<=innerWidth+1,'no overflow');
    const stage=q('#sd-stage');
    stage.value='主升观察';stage.dispatchEvent(new Event('change'));
    expect(all('#sd button.row').length===2,'stage filter');
    stage.value='';stage.dispatchEvent(new Event('change'));
    const example=JSON.parse(q('#sd-data').textContent);
    let requests=0;
    window.fetch=async url=>{
      requests++;
      const p=new URL(url,'https://example.invalid').searchParams;
      if(!p.has('study')){
        expect(p.get('date')===example.dates[3],'previous session only');
        const prior={...example,day:example.dates[3]};
        return {ok:true,text:async()=>'<script type="application/json" id="sd-data">'+JSON.stringify(prior)+'<\/script>'};
      }
      expect(p.get('pool')==='a'.repeat(24)&&p.get('date')===example.day,'date locked');
      const item={code:'000000'+'.SZ',name:'样本',hits:['年线金叉'],missing:[],refs:[{mode:'年线金叉',test:'缩量收回',level:10,guard:9.9,why:'测试'}]};
      return {ok:true,json:async()=>({day:example.day,kind:p.get('study'),name:p.get('name'),page:+p.get('page'),size:12,total:13,items:[item,{code:'示例',error:'缺档'}],checked:example.checked})};
    };
    const wait=()=>new Promise(resolve=>setTimeout(resolve,0));
    q('[data-mode="rotation"]').click();
    expect(all('.squares').length===12 && all('.squares button').length===240,'heatmap');
    q('.squares button:last-child').click();
    expect(q('#sd-extra').textContent.includes(example.day),'heatmap date');
    expect(document.documentElement.scrollWidth<=innerWidth+1,'heatmap responsive');
    q('[data-mode="plan"]').click();
    expect(all('#sd-extra article').length>1&&requests===0,'watch and no prefetch');
    q('[data-mode="review"]').click();
    await wait();
    expect(q('#sd-extra').textContent.includes('单日确认')&&requests===1,'review verdict');
    q('#sd-extra article button').click();
    expect(!q('#sd-main').hidden && !q('#sd-info').hidden,'return to detail');
    q('#sd-info button.start').click();
    await wait();
    expect(all('.stock-study').length===2&&q('.stock-study').textContent.includes('缩量收回'),'partial study');
    expect(all('.stock-study[open]').length===1,'only first expanded');
    q('#sd-info button.start').click();q('#sd-info button.start').click();
    expect(requests===2,'collapse study without reread');
    const filter=q('#sd-info select');
    filter.value='年线金叉';filter.dispatchEvent(new Event('change'));
    expect(q('#sd-info').textContent.includes('资料不足 1'),'missing not rejected');
    expect(document.documentElement.scrollWidth<=innerWidth+1,'diagnostic responsive');
    const next=all('#sd-info button').find(b=>b.textContent==='下一页');
    next.click();await wait();
    expect(requests===3&&q('#sd-info').textContent.includes('第 13'),'page 2');
    q('[data-mode="review"]').click();
    await wait();
    expect(requests===3,'session view reuse');
    document.body.innerText='PASS '+results.length+' checks at '+innerWidth;
  } catch(e) {document.body.innerText='FAIL '+e.message+' after '+results.join(',');}
})();

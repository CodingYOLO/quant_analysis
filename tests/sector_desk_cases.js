// Offline only. The fixture contains six named examples per board and two active peers.
(() => {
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
    document.body.innerText='PASS '+results.length+' checks at '+innerWidth;
  } catch(e) {document.body.innerText='FAIL '+e.message+' after '+results.join(',');}
})();

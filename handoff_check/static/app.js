let data=JSON.parse(document.getElementById('data').textContent);
const el=id=>document.getElementById(id), esc=v=>String(v??'').replace(/[&<>"']/g,k=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[k]));
const getCase=id=>data.scenarios.find(x=>x.id===id), getPolicy=id=>data.strategies.find(x=>x.id===id);
let scenario='source_changed',strategy='evidence',tab='trace';
function getRow(c,s){return data.results.find(x=>x.scenario===c&&x.strategy===s)}
const tone=r=>r.passed?'':r.review?'hold':'fail';
const verdict=r=>r.passed?'通过':r.review?'人工':'未通过';
const badge=r=>'<span class="badge '+tone(r)+'">'+verdict(r)+'</span>';
function stage(label,title,foot,bad=false){return '<div class="stage '+(bad?'problem':'')+'"><small>'+esc(label)+'</small><b>'+esc(title)+'</b><span>'+esc(foot)+'</span></div>'}
const arrow='<div class="arrow">→</div>';
const json=v=>esc(JSON.stringify(v,null,2));
const line=(a,b)=>'<div class="line"><span>'+esc(a)+'</span><b>'+esc(b)+'</b></div>';
const detail=(label,value)=>'<details><summary>'+label+'</summary><pre>'+json(value)+'</pre></details>';
const table=(head,body,cls='')=>'<div class="overflow"><table class="'+cls+'"><thead><tr>'+head.map(h=>'<th>'+esc(h)+'</th>').join('')+'</tr></thead><tbody>'+body.map(row=>'<tr>'+row.map((cell,i)=>cls==='tr-pairs'||cls==='tr-details'?'<td data-title="'+esc(head[i])+'"><div>'+cell+'</div></td>':'<td>'+cell+'</td>').join('')+'</tr>').join('')+'</tbody></table></div>';
const labels={reuse:'复用',write:'写入',review:'转人工',stop:'停止',run:'执行',cancel:'已撤销',skip:'跳过'};
function message(value=''){el('note').hidden=!value;el('note').textContent=value}
function saveJSON(payload,name){
  const a=document.createElement('a'),url=URL.createObjectURL(new Blob([JSON.stringify(payload,null,2)],{type:'application/json'}));
  a.href=url;a.download=name+'.json';a.click();setTimeout(()=>URL.revokeObjectURL(url),5000)
}
async function post(path,body={}){
  const response=await fetch('/api/'+path,{method:'POST',headers:{'Content-Type':'application/json','X-Experiment':'local'},body:JSON.stringify(body)});
  const payload=await response.json();if(!response.ok)throw Error(payload.error||'运行失败');return payload
}
const introText=document.querySelector('.intro p').textContent;
function draw(){
  const n=data.scenarios.length,m=data.strategies.length;
  el('stats').innerHTML=[[n,'测试场景'],[m,'对照策略'],[data.results.length,'独立重放']].map(([x,k])=>'<div><b>'+x+'</b><small>'+k+'</small></div>').join('');
  el('howmany').textContent=String(n).padStart(2,'0');
  for(const name of ['trace','matrix','custom','transfer','field'])el(name).hidden=name!==tab;
  document.querySelector('.intro p').textContent=tab==='field'
    ? '换一个 Agent 接手，比较有限工具预算下的决策质量。' : tab==='transfer'
    ? '查看采购与会议交接中，补充文件证据后哪些决策发生变化。' : introText;
  const frozen=tab==='field'?fieldView:tab==='transfer'?transferView:null;
  document.querySelector('footer').hidden=Boolean(frozen);
  el('download').hidden=Boolean(frozen&&!frozen.available);
  el('mode').textContent=frozen?'冻结结果':live?'本地运行':'离线报告';
  document.querySelectorAll('[data-tab]').forEach(b=>{b.classList.toggle('on',b.dataset.tab===tab);b.setAttribute('aria-pressed',b.dataset.tab===tab)});
  if(frozen){frozen.draw();return}
  if(tab==='matrix'){drawMatrix();return}
  if(tab==='custom'){drawCustom();return}
  const r=getRow(scenario,strategy),s=getCase(scenario);
  const previousScroll=el('cases').scrollLeft;
  el('cases').innerHTML=data.scenarios.map((c,i)=>{
    const cr=getRow(c.id,strategy);return '<button data-case="'+c.id+'" aria-pressed="'+(scenario===c.id)+'" class="case '+(scenario===c.id?'on':'')+'"><em>'+String(i+1).padStart(2,'0')+'</em>'+esc(c.label)+'<i class="mini '+tone(cr)+'" title="'+verdict(cr)+'"></i></button>'
  }).join('');
  el('cases').scrollLeft=previousScroll;
  el('description').innerHTML='<div class="row"><h2>'+esc(s.label)+'</h2><span class="tag">'+esc(s.id)+'</span></div><p>'+esc(s.description)+'</p>';
  el('policies').innerHTML=data.strategies.map(p=>'<button data-policy="'+p.id+'" aria-pressed="'+(strategy===p.id)+'" class="'+(strategy===p.id?'on':'')+'">'+esc(p.label)+'</button>').join('');
  el('result').innerHTML=trace(r);
}
function drawMatrix(){
  const totals=table(['策略','自动通过',...columns.map(c=>c[1])],data.summary.map(t=>['<b>'+esc(getPolicy(t.strategy).label)+'</b>',t.passed+' / '+t.total,...columns.map(c=>t[c[0]])]));
  const grid=table(['场景',...data.strategies.map(s=>s.label)],data.scenarios.map(s=>[esc(s.label),...data.strategies.map(p=>{
    const r=getRow(s.id,p.id);
    return '<button data-pair="'+s.id+'|'+p.id+'" class="badge '+tone(r)+'">'+verdict(r)+'</button>'
  })]),'matrix');
  el('matrix').innerHTML='<h2>策略对照</h2><p>'+explain+'</p>'+totals+'<h3 class="section">逐场景验收</h3><p class="hint">点任一结果，查看当时的执行轨迹和验收依据。</p>'+grid
}
document.addEventListener('click',e=>{
  const b=e.target.closest('button');if(!b)return;
  const d=b.dataset;
  if(d.tab)tab=d.tab;
  else if(d.case)scenario=d.case;
  else if(d.policy)strategy=d.policy;
  else if(d.pair){[scenario,strategy]=d.pair.split('|');tab='trace';window.scrollTo(0,0)}
  else return;
  message();draw();
  if(d.pair)el('cases').querySelector('.on').scrollIntoView({block:'nearest',inline:'center'})
});
el('download').onclick=()=>tab==='field'?fieldView.download('handoff-check-field'):tab==='transfer'?transferView.download('handoff-transfer'):saveJSON(data,'handoff-results');
el('rerun').hidden=!live;
el('rerun').onclick=async()=>{
  const b=el('rerun');b.disabled=true;message('正在重跑本地无模型实验…');
  try{data=await post('run');draw();message('本地重跑完成，共 '+data.results.length+' 组。跨域验证和自主取证保持原有冻结结果。')}
  catch(e){message('重跑失败 · '+e.message)}finally{b.disabled=false}
};
const columns=[['missed','漏办'],['redone','无效重做'],['stale','过期结果'],['revived','撤销复活'],['executed','执行任务数']];
const explain='按照当前数据独立计算应交付的内容，并检查撤回、重复执行和文件缺失。完整历史与摘要均为固定策略。严格通过要求场景内所有任务均合格。';
function trace(r){
  const completed=r.steps.filter(t=>t.action==='reuse').length;
  const parts=r.steps.map(t=>stage(t.id+'  '+t.title,labels[t.action],t.error||t.reason,!t.ok));
  const info=r.first_error||('执行 '+r.executed+' 项，复用 '+completed+' 项，撤销 '+r.steps.filter(t=>t.action==='cancel').length+' 项');
  return '<div class="board"><div class="row"><span>交接后处理 · '+esc(getPolicy(r.strategy).label)+'</span><b>A + B → D</b></div><div class="flow" style="gap:9px">'+parts.join('')+'</div><div class="outcome">'+badge(r)+esc(info)+'</div></div>'+
    '<div class="facts section"><div><h3>交接后的报告</h3><pre class="tile">'+esc(r.report||'报告未生成')+'</pre></div>'+
    '<div><h3>任务验收</h3>'+r.steps.map(t=>line(t.id+' · '+t.title,t.ok?labels[t.action]+' ✓':t.error)).join('')+'</div></div>'+
    '<p class="hint">D 使用 A 和 B 的交付物，C 为独立附录。过期内容仍在面板展示，以便核对失败原因。</p>'+
    detail('查看任务版本、实际产物与 SHA-256',r.steps)
}
function drawCustom(){
  if(!live){
    el('custom').innerHTML='<h2>交接前后对比</h2><p>选择场景，查看沿用历史记录和重新验收两种方式生成的报告。启动本地服务可输入自己的销量与要求。</p><div class="choices" id="pick"></div><div id="compare"></div>';
    el('pick').innerHTML=data.scenarios.map(c=>'<button class="choice" data-alt="'+c.id+'">'+esc(c.label)+'</button>').join('');
    function compare(id){document.querySelectorAll('[data-alt]').forEach(b=>b.classList.toggle('on',b.dataset.alt===id));
      el('compare').innerHTML='<div class="facts">'+['full','evidence'].map(s=>{const r=getRow(id,s);return '<div><h3>'+getPolicy(s).label+' '+badge(r)+'</h3><pre class="tile">'+esc(r.report||'无报告')+'</pre><p>'+esc(r.first_error||'全部验收通过')+'</p></div>'}).join('')+'</div>'}
    el('pick').onclick=e=>{const b=e.target.closest('[data-alt]');if(b)compare(b.dataset.alt)};compare(scenario);return
  }
  el('custom').innerHTML='<h2>模拟一次新的交接</h2><p>原销量为 160 件，收入以分计，附录已经交付。每次都会在独立的临时工作区重建这份初始快照。</p>'+
    '<div class="facts section"><div><form id="changes" class="form"><b>交接后净销量（件）</b><input type="number" id="units" required min="1" max="99999" value="180" aria-label="净销量">'+
    '<label><input id="yuan" type="checkbox">收入从分改为元</label><label><input id="cancel" type="checkbox" checked>撤销附录 C</label><label><input id="missing" type="checkbox">移走金额文件 B</label><button class="main" id="simulate">执行交接验收</button></form></div><div id="out"><p>点击执行，查看前后两份报告及任务处理依据。</p></div></div>';
  el('changes').onsubmit=async e=>{e.preventDefault();el('simulate').disabled=true;el('out').textContent='执行中…';
    try{
      const r=await post('custom',{units:+el('units').value,yuan:el('yuan').checked,cancel:el('cancel').checked,missing:el('missing').checked});
      el('out').innerHTML='<h3>原始报告</h3><pre class="tile">'+esc(r.before)+'</pre><h3 class="section">验收后报告</h3><pre class="tile">'+esc(r.after)+'</pre>'+r.steps.map(t=>line(t.id+' · '+labels[t.action],t.reason)).join('')+'<button id="savecase">导出本次交接</button>';
      el('savecase').onclick=()=>saveJSON(r,'handoff')
    }catch(err){el('out').textContent=err.message}finally{el('simulate').disabled=false}
  }
}
draw();

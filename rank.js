(() => {
  'use strict';
  const oldBookSections = new Set(['#files','#directions','#reading','#papers','#recognition','#year-reader']);
  function openOldBookSection() {
    if (!oldBookSections.has(location.hash)) return false;
    const destination = new URL('./bibliography.html',location.href);
    destination.search = location.search;
    destination.hash = location.hash === '#papers' ? '#reading' : location.hash;
    location.replace(destination.href);
    return true;
  }
  if (openOldBookSection()) return;
  window.addEventListener('hashchange',openOldBookSection);
  const workerPath=document.currentScript?.dataset.worker || './rank-worker.js';
  const snapshotLifetime=15*60*1000;
  let manifestRequest, manifestChecked=0;
  const $ = id => document.getElementById(id);
  const regions = {world:'全球',cn:'国内'};
  const boardTypes = [{id:'overall',name:'综合榜'}];
  const crossTypes = [{id:'dtco',name:'DTCO 交叉分析'},{id:'pair',name:'自选交叉榜'}];
  let dtcoCoverage, dtcoReport, dtcoLoading=false, dtcoExpanded=false;
  let rankWorker=null, rankTimer, rankBusy=false, runId=0, lastScope='', rankRows=[], rankPage=0;
  const rankPageSize=20;
  let axes = [], active = 'overall', region = 'world';
  const param = new URLSearchParams(location.search);
  let rankQuery=param.get('q') || '';
  const option = (name,value) => new Option(name,value);
  const format = n => Number.isSafeInteger(n) ? new Intl.NumberFormat('zh-CN').format(n) : '—';
  function fieldItems() { return [...boardTypes,...axes,...crossTypes]; }
  function navLabel(item) {
    return item.kind==='joint' && !item.name.endsWith('联合榜') ? item.name+'联合榜' : item.name;
  }
  function setButtons(container,items) {
    $(container).replaceChildren(...items.map(item=>{
      const button=document.createElement('button');
      button.type='button';button.dataset.field=item.id;button.textContent=navLabel(item);
      return button;
    }));
  }
  function configureFields() {
    for (const id of ['field-buttons','mobile-field-buttons']) setButtons(id,axes);
    for (const id of ['board-types','mobile-board-types']) setButtons(id,boardTypes);
    for (const id of ['cross-buttons','mobile-cross-buttons']) setButtons(id,crossTypes);
    for (const select of [$('first'),$('second')]) {
      select.replaceChildren(option('选择细分方向',''));
      for (const axis of axes) {
        if (!axis.topics.length) continue;
        const group=document.createElement('optgroup');group.label=axis.name;
        group.append(...axis.topics.map(t=>option(t.name,t.id)));select.append(group);
      }
    }
  }
  function selectField(id,initialTopic='') {
    active=fieldItems().some(item=>item.id===id) ? id : 'overall';
    const axis=axes.find(item=>item.id===active);
    for (const button of document.querySelectorAll('button[data-field]')) button.setAttribute('aria-pressed',String(button.dataset.field===active));
    $('topic-label').hidden=!axis?.topics.length;
    if (axis) {
      $('topic').replaceChildren(option('本方向综合榜',''),...axis.topics.map(t=>option(t.name,t.id)));
      if (axis.topics.some(t=>t.id===initialTopic)) $('topic').value=initialTopic;
    }
    $('pair').hidden=active!=='pair'; updateBoard();
  }
  function updateBoard() {
    const axis=axes.find(item=>item.id===active);
    const fine=axis?.topics.find(item=>item.id===$('topic').value);
    const first=$('first'),second=$('second');
    for (const item of second.options) item.disabled=Boolean(first.value && item.value===first.value);
    if (first.value && second.value===first.value) second.value='';
    let name='综合榜', note='';
    if (axis) {
      const title=fine?.name || navLabel(axis);
      name=title.endsWith('榜') ? title : title + (/^[A-Za-z]+$/.test(title) ? ' 榜' : '榜');
      note=axis.description || '';
    }
    const isDtco=active==='dtco';
    $('dtco-data').hidden=!isDtco; $('dtco-analysis').hidden=!isDtco;

    if (active==='dtco') {
      name='DTCO 交叉分析';note='设计与工艺协同优化';
      if (!dtcoCoverage) dtcoCoverage=loadDtcoCoverage();
      if (!dtcoReport && !dtcoLoading) loadDtcoReport();
    }
    if (active==='pair') {
      name='交叉榜';
      note=first.value && second.value ? first.selectedOptions[0].text+' × '+second.selectedOptions[0].text : '选择两个不同的细分方向试算交叉榜。';
    }
    $('board-name').textContent=isDtco ? name : regions[region]+(/^[A-Z]/.test(name)?' ':'')+name;
    $('track-note').hidden=!note; $('track-note').textContent=note;
    for (const item of document.querySelectorAll('[data-region]')) item.setAttribute('aria-pressed',String(item.dataset.region===region));
    updateRankScope();
  }
  async function fetchJSON(path) {
    const response=await fetch(path,{cache:'no-cache'});
    if (!response.ok) throw Error(String(response.status)); return response.json();
  }
  function getManifest(refresh=false) {
    if (!manifestRequest || refresh || Date.now()-manifestChecked>=snapshotLifetime) {
      const request=fetchJSON('./data/manifest.json');
      manifestRequest=request;manifestChecked=Date.now();
      showStats(request);
      request.catch(()=>{if (manifestRequest===request) manifestRequest=null;});
    }
    return manifestRequest;
  }
  async function initFields() {
    try {
      const tracks=await fetchJSON('./tracks.json');
      axes=tracks.map(axis=>({...axis,topics:Array.isArray(axis.topics)?axis.topics:[]}));
      configureFields();
      region=Object.hasOwn(regions,param.get('region'))?param.get('region'):'world';
      if (param.get('field')==='pair') {
        for (const name of ['first','second']) {
          if (Array.from($(name).options).some(item=>item.value===param.get(name))) $(name).value=param.get(name);
        }
      }
      selectField(param.get('field') || 'overall',param.get('topic') || '');
    } catch {
      axes=[];configureFields();selectField('overall');$('notice').textContent='细分赛道目录暂时无法读取。';
    }
  }
  const escaped = value => String(value ?? '').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'})[c]);
  function publicSource(url) {
    try {
      const target=new URL(url);
      if (['https:','http:'].includes(target.protocol)) return target.href;
    } catch {}
    return '';
  }
  function sourceLink(url,text) {
    const target=publicSource(url);
    return target ? '<a target="_blank" rel="noopener noreferrer" href="'+escaped(target)+'">'+escaped(text)+'</a>' : escaped(text);
  }
  function selectedScope() {
    return {region,field:active,topic:axes.some(axis=>axis.id===active)?$('topic').value:'',
      first:active==='pair'?$('first').value:'',second:active==='pair'?$('second').value:''};
  }
  function stopCalculation(terminate=false) {
    clearTimeout(rankTimer);
    if (terminate) {rankWorker?.terminate();rankWorker=null;}
    rankBusy=false;
    $('cancel-rank').hidden=true;$('compute-rank').disabled=false;
    $('rank-calculator').removeAttribute('aria-busy');
  }
  function updateRankScope() {
    const scope=selectedScope(),key=JSON.stringify(scope);
    if (key===lastScope) return;
    const initial=!lastScope;
    if (!initial) rankQuery='';
    lastScope=key;runId++;stopCalculation();rankRows=[];$('rank-rows').replaceChildren();$('rank-output').hidden=true;
    const incomplete=active==='pair'&&(!scope.first||!scope.second||scope.first===scope.second);
    $('compute-rank').disabled=Boolean(incomplete);$('compute-rank').textContent='计算排名';
    const url=new URL(location.href);
    for (const [key,value] of Object.entries(scope)) {
      const isDefault=(key==='region' && value==='world') || (key==='field' && value==='overall');
      if (!value || (isDefault && !(initial && url.searchParams.get(key)===value))) url.searchParams.delete(key);
      else url.searchParams.set(key,value);
    }
    if (!rankQuery) url.searchParams.delete('q');
    history.replaceState(null,'',url);
    $('calc-status').textContent=incomplete?'请先选择两个不同的细分方向。':'正在准备'+regions[region]+'赛区试算…';
    if (!incomplete) rankTimer=setTimeout(startCalculation,active==='pair'?30:0);
  }
  function showModel(model) {
    if (!model || !model.title) return;
    const version=String(model.version || '');
    let label=model.title;
    if (version && !label.includes(version)) label+=' '+(/^\d/.test(version)?'v':'')+version;
    $('calc-title').textContent='试算榜 · '+label;
    $('calc-description').textContent=model.description || '';
    const notes=Array.isArray(model.notes)?model.notes:[];
    $('calc-parameters').replaceChildren(...notes.map(text=>{
      const item=document.createElement('li');item.textContent=text;return item;
    }));
  }
  function showRanks(result) {
    showModel(result.model);
    rankRows=(Array.isArray(result.rows)?result.rows.slice(0,100):[]).map(author=>{
      const source=publicSource(author.nameSource);
      const raw=String(author.name || '');
      const byline=String(author.authorId || '').startsWith('dblp:') ? raw.replace(/\s+0\d{3}$/u,'') : raw;
      const nameZh=source && typeof author.nameZh==='string' ? author.nameZh.trim() : '';
      const affiliation=String(author.affiliation || '').trim();
      const scholarSearch=new URL('https://scholar.google.com/citations');
      scholarSearch.searchParams.set('view_op','search_authors');
      scholarSearch.searchParams.set('mauthors',byline);
      return {...author,byline,nameZh,nameSource:source,affiliation,scholarSearch:scholarSearch.href};
    });
    const scored=Number.isSafeInteger(result.recentWorks) && Number.isSafeInteger(result.historicalHighCitedCount)
      ? '本榜计分 '+format(result.totalWorks)+' 篇（近期 '+format(result.recentWorks)+' 篇、历史高引 '+format(result.historicalHighCitedCount)+' 篇）'
      : '赛道文献 '+format(result.totalWorks)+' 篇';
    const stats=['符合条件 '+format(result.eligible)+' 位学者',scored];
    if (result.asOf) stats.unshift('数据截至 '+result.asOf);
    if (rankRows.length) stats.push('显示前 '+format(rankRows.length)+' 位');
    $('calc-status').textContent=stats.join(' · ')+(rankRows.length?'。':'。当前没有可列入的学者。');
    $('rank-output').hidden=!rankRows.length;
    $('rank-search').value=rankQuery;rankPage=0;renderRankPage();
  }
  function renderRankPage() {
    const start=rankPage*rankPageSize;
    const query=$('rank-search').value.trim().normalize('NFKC').toLowerCase();
    const matches=rankRows.map((author,index)=>({author,index})).filter(({author})=>
      !query || [author.nameZh,author.byline,author.name,author.affiliation,author.authorId].some(value=>String(value || '').normalize('NFKC').toLowerCase().includes(query)));
    const shown=matches.slice(start,start+rankPageSize);
    $('rank-search-status').textContent=query?'前 '+format(rankRows.length)+' 位中匹配 '+format(matches.length)+' 位':'';
    $('rank-pages').hidden=matches.length<=rankPageSize;
    $('rank-prev').disabled=rankPage===0;
    $('rank-next').disabled=start+shown.length>=matches.length;
    $('rank-page-status').textContent='第 '+(rankPage+1)+' / '+Math.ceil(matches.length/rankPageSize)+' 页';
    const ratingFmt=new Intl.NumberFormat('zh-CN',{maximumFractionDigits:2});
    $('rank-rows').innerHTML=shown.map(({author,index:i})=>{
      const count=Number.isSafeInteger(author.works)?format(author.works):'—';
      const name=author.nameZh && author.nameZh!==author.byline
        ? escaped(author.nameZh)+' <span class="byline">（'+escaped(author.byline)+'）</span>' : escaped(author.byline);
      const organization=author.affiliation ? escaped(author.affiliation) :
        '机构未记录 · '+sourceLink(author.scholarSearch,'Google Scholar 查单位 ↗');
      return '<tr><td>'+escaped(author.rank)+'</td><td><button class="author-btn" type="button" data-person="'+i+
        '" aria-expanded="false" aria-controls="person-'+i+'">'+name+' <span aria-hidden="true">⌄</span></button>'+
        '<small class="'+(author.affiliation?'':'missing-institution')+'">'+organization+'</small></td><td>'+escaped(Number.isFinite(author.rating)?ratingFmt.format(author.rating):'—')+
        '</td><td>'+count+'</td></tr><tr id="person-'+i+'" class="person-detail" hidden><td colspan="4"></td></tr>';
    }).join('');
  }
  async function startCalculation(refresh=false) {
    const scope=selectedScope();
    if (rankBusy || (scope.field==='pair' && (!scope.first||!scope.second||scope.first===scope.second))) return;
    clearTimeout(rankTimer);const id=++runId;rankBusy=true;
    rankRows=[];$('rank-rows').replaceChildren();$('rank-output').hidden=true;
    $('compute-rank').disabled=true;$('cancel-rank').hidden=false;
    $('rank-calculator').setAttribute('aria-busy','true');$('calc-status').textContent='正在读取计算数据…';
    function failed(message) {stopCalculation(true);$('calc-status').textContent=message;$('compute-rank').textContent='重新计算';}
    try {
      const worker=rankWorker || new Worker(workerPath);rankWorker=worker;
      worker.onerror=()=>{if(rankWorker===worker && runId===id)failed('计算工具暂时不可用，请稍后重试。');};
      worker.onmessage=event=>{
        const result=event.data;
        if (rankWorker!==worker || result.id!==id || runId!==id) return;
        if (result.kind==='progress') $('calc-status').textContent=result.message||'正在计算…';
        else if (result.kind==='error') failed(result.message||'本次计算未完成，请重试。');
        else if (result.kind==='result') {stopCalculation(false);showRanks(result);$('compute-rank').textContent='重新计算';}
      };
      const snapshot=await getManifest(refresh);
      if (id!==runId || rankWorker!==worker) return;
      worker.postMessage({id,...scope,manifest:snapshot,refresh,supersede:true});
    } catch { if (id===runId) failed('无法读取计算工具或数据清单，请重试。'); }
  }
  $('compute-rank').addEventListener('click',()=>startCalculation(true));
  $('cancel-rank').addEventListener('click',()=>{runId++;stopCalculation(true);$('calc-status').textContent='本次计算已取消。';});
  for (const [id,step] of [['rank-prev',-1],['rank-next',1]]) {
    $(id).addEventListener('click',()=>{rankPage+=step;renderRankPage();$('rank-output').scrollIntoView({block:'start'});});
  }
  $('rank-search').addEventListener('input',()=>{
    rankQuery=$('rank-search').value;
    const url=new URL(location.href);
    if (rankQuery.trim()) url.searchParams.set('q',rankQuery.trim());
    else url.searchParams.delete('q');
    history.replaceState(null,'',url);
    rankPage=0;renderRankPage();
  });
  function scoreBreakdown(author) {
    if (!Number.isFinite(author.temporalRating) || !Number.isFinite(author.classicBonus)) return '';
    const decimal=new Intl.NumberFormat('zh-CN',{minimumFractionDigits:1,maximumFractionDigits:1});
    const classics=Array.isArray(author.classicPapers) ? author.classicPapers.slice(0,3) : [];
    const metrics=[['时间 Elo',decimal.format(author.temporalRating)],['经典论文加分','+'+decimal.format(author.classicBonus)]];
    if (Number.isFinite(author.institutionBonus)) metrics.push(['研究单位加分','+'+decimal.format(author.institutionBonus)]);
    if (Number.isSafeInteger(author.recentWorks)) metrics.push(['近期计分论文',format(author.recentWorks)+' 篇']);
    if (Number.isSafeInteger(author.historicalHighCitedCount)) metrics.push(['历史高被引论文',format(author.historicalHighCitedCount)+' 篇']);
    const metricList='<dl class="score-parts">'+metrics.map(([label,value])=>
      '<div><dt>'+escaped(label)+'</dt><dd>'+escaped(value)+'</dd></div>').join('')+'</dl>';
    const count=Number.isSafeInteger(author.classicCount) ? author.classicCount : classics.length;
    const status=count ? '已核实 '+format(count)+' 篇经典论文。' : '暂无已核实的经典论文加分。';
    const evidence=classics.map(paper=>{
      const years=Object.entries(paper.citationYears || {}).filter(([year,cites])=>/^\d{4}$/.test(year) && Number.isSafeInteger(cites) && cites>=0)
        .sort(([a],[b])=>Number(a)-Number(b));
      const history=years.map(([year,cites])=>year+' 年 '+format(cites)+' 次').join(' · ');
      const published=Number.isSafeInteger(paper.publishedYear) ? '（'+paper.publishedYear+'）' : '';
      const citationStats=[];
      if (Number.isSafeInteger(paper.citations)) citationStats.push('引用 '+format(paper.citations)+' 次');
      if (Number.isSafeInteger(paper.peerRank) && Number.isSafeInteger(paper.peerSize))
        citationStats.push('比较组第 '+format(paper.peerRank)+' / '+format(paper.peerSize));
      if (paper.method) citationStats.push(String(paper.method));
      return '<li>'+sourceLink(paper.url,paper.title)+published+
        (publicSource(paper.evidenceUrl)?' · '+sourceLink(paper.evidenceUrl,'引用证据 ↗'):'')+
        (citationStats.length?'<p>'+escaped(citationStats.join(' · '))+'</p>':'')+
        (history?'<p>年度引用　'+history+'</p>':'')+'</li>';
    }).join('');
    return '<section class="score-breakdown" aria-label="评分分解"><strong>评分分解</strong>'+metricList+'<p>'+status+'</p>'+
      (evidence?'<ul class="classic-evidence">'+evidence+'</ul>':'')+'</section>';
  }
  function groupDetails(group) {
    if (!group?.name) return '';
    const chief=group.kind==='company' && group.role==='chief-scientist' && group.roleTitle && publicSource(group.roleUrl);
    const works=Array.isArray(group.evidence)?group.evidence:[];
    return '<section class="group-evidence" aria-label="研究单位依据"><strong>'+escaped(group.name)+'</strong><p>'+
      [sourceLink(group.url,'成员名录 ↗'),sourceLink(group.groupUrl,'研究单位 ↗')].join(' · ')+'</p>'+
      (chief?'<p>现任企业首席科学家　'+escaped(group.roleTitle)+' · '+sourceLink(group.roleUrl,'职位来源 ↗')+'</p>':'')+
      (works.length?'<p>团队近期代表论文</p><ul>'+works.map(w=>'<li>'+sourceLink(w.url,w.title)+'</li>').join('')+'</ul>':'')+'</section>';
  }
  $('rank-rows').addEventListener('click',event=>{
    const button=event.target.closest('[data-person]');if(!button)return;
    const i=Number(button.dataset.person), author=rankRows[i],row=$('person-'+i);if(!author||!row)return;
    const open=row.hidden;row.hidden=!open;button.setAttribute('aria-expanded',String(open));if(!open)return;
    const papers=Array.isArray(author.papers)?author.papers:[];
    const institutionLinks=[];
    if (author.affiliation && publicSource(author.affiliationUrl)) institutionLinks.push(sourceLink(author.affiliationUrl,'单位来源 ↗'));
    const scholarProfile=publicSource(author.scholarUrl);
    if (scholarProfile && !author.scholarAffiliation) institutionLinks.push(sourceLink(scholarProfile,'Google Scholar 主页 ↗'));
    const scholarNote=scholarProfile && author.scholarAffiliation
      ? '<p>Google Scholar 自述单位　'+escaped(author.scholarAffiliation)+' · '+sourceLink(scholarProfile,'Google Scholar 主页 ↗')+'</p>' : '';
    row.firstElementChild.innerHTML='<p>书目原始署名　'+escaped(author.name)+'</p>'+
      (author.nameZh?'<p>'+sourceLink(author.nameSource,'中文姓名来源 ↗')+'</p>':'')+
      (institutionLinks.length?'<p>'+institutionLinks.join(' · ')+'</p>':'')+scholarNote+
      '<p>'+sourceLink(author.url,'作者来源 ↗')+(author.authorId?' · '+escaped(author.authorId):'')+'</p>'+
      scoreBreakdown(author)+groupDetails(author.researchGroup)+'<strong>代表论文</strong>'+(papers.length?'<ul>'+papers.map(p=>'<li>'+sourceLink(p.url,p.title)+'</li>').join('')+'</ul>':'<p>本次结果未附代表论文。</p>');
  });
  function renderDtcoPapers() {
    if (!dtcoReport) return;
    const year=$('dtco-year').value,topic=$('dtco-topic').value;
    const filtered=dtcoReport.papers.filter(work=>(!year||String(work.year)===year) && (!topic||work.topics?.includes(topic)));
    const visible=dtcoExpanded?filtered:filtered.slice(0,4);
    $('dtco-paper-status').textContent='筛选结果 '+format(filtered.length)+' 篇'+(visible.length<filtered.length?'，当前显示前 '+visible.length+' 篇。':'。');
    $('dtco-papers').innerHTML=visible.map(work=>{
      const basis=work.basis==='abstract'?'摘要证据':work.basis==='title'?'题名证据':'来源证据';
      const tags=(work.topics||[]).join(' · ');
      return '<li><p>'+escaped([work.year,work.venueName||work.venue].filter(Boolean).join(' · '))+'</p><h5>'+
        sourceLink(work.url,work.title)+'</h5><p>'+escaped(tags)+'</p><div>'+sourceLink(work.url,'论文原文 ↗')+'　'+
        sourceLink(work.evidenceUrl,basis+' ↗')+'</div></li>';
    }).join('');
    $('dtco-more').hidden=filtered.length<=4;
    $('dtco-more').setAttribute('aria-expanded',String(dtcoExpanded));
    $('dtco-more').textContent=dtcoExpanded?'收起至前 4 篇':'展开其余 '+format(Math.max(0,filtered.length-4))+' 篇';
    for (const btn of $('annual-bars').children) btn.setAttribute('aria-pressed',String(btn.dataset.year===year));
    for (const btn of $('topic-counts').children) btn.setAttribute('aria-pressed',String(btn.dataset.topic===topic));
  }
  function renderDtcoReport(report) {
    const years=Object.entries(report.byYear||{}).sort((a,b)=>Number(a[0])-Number(b[0]));
    const topics=Object.entries(report.byTopic||{}).sort((a,b)=>b[1]-a[1]||a[0].localeCompare(b[0],'zh'));
    const venues=Object.entries(report.byVenue||{}).sort((a,b)=>b[1]-a[1]);
    const venueNames=new Map(report.papers.map(work=>[work.venue,work.venueName||work.venue]));
    const max=Math.max(1,...years.map(entry=>entry[1]));
    $('analysis-scope').textContent='数据截至 '+report.asOf+'。'+(report.scope || '依据来自公开题名或摘要，主题可交叉。')+(report.basisCounts ? '题名核验 '+format(report.basisCounts.title)+' 篇，摘要核验 '+format(report.basisCounts.abstract)+' 篇。' : '');
    const stats=[['去重论文',report.total],['IEDM 和 VLSI 专项论文',report.specialtyCount],['有记录的场馆',venues.length]];
    $('analysis-stats').innerHTML=stats.map(([label,count])=>'<div><span>'+escaped(label)+'</span><strong>'+format(count)+'</strong></div>').join('');
    $('annual-bars').replaceChildren(...years.map(([year,count])=>{
      const btn=document.createElement('button');btn.type='button';btn.dataset.year=year;
      btn.innerHTML='<span>'+escaped(year)+'</span><i aria-hidden="true"></i><b>'+format(count)+'</b>';
      btn.querySelector('i').style.width=(100*count/max)+'%';btn.setAttribute('aria-label',year+' 年 '+count+' 篇，筛选此年份');return btn;
    }));
    $('topic-counts').replaceChildren(...topics.map(([topic,count])=>{
      const btn=document.createElement('button');btn.type='button';btn.dataset.topic=topic;btn.textContent=topic+' '+format(count);return btn;
    }));
    $('venue-counts').innerHTML=venues.map(([id,count])=>'<span>'+escaped(venueNames.get(id)||id)+' <b>'+format(count)+'</b></span>').join('');
    $('dtco-year').replaceChildren(option('全部年份',''),...years.map(([year])=>option(year,year)));
    $('dtco-topic').replaceChildren(option('全部主题',''),...topics.map(([topic])=>option(topic,topic)));
    $('analysis-content').hidden=false;renderDtcoPapers();
  }
  async function loadDtcoReport() {
    dtcoLoading=true;
    try {
      const result=await fetchJSON('./data/dtco.json');
      if (!Array.isArray(result.papers) || !Number.isInteger(result.total)) throw Error('Invalid DTCO data');
      dtcoReport=result;renderDtcoReport(result);
    } catch {
      $('analysis-scope').textContent='当前未能读取逐篇分析文件，可先查看专项收录范围或进入独立论文书目。';
    } finally {dtcoLoading=false;}
  }
  async function loadDtcoCoverage() {
    try {
      const report=await fetchJSON('./data/coverage.json');
      const selected=report.venues.filter(item=>['special/iedm-dtco','special/vlsi-dtco'].includes(item.id));
      $('dtco-count').textContent=selected.length ? '专项原始书目 · '+selected.map(item=>item.name.replace(' · DTCO','')+' '+format(item.count)+' 篇').join(' · ')+'。' : '';
    } catch { $('dtco-count').textContent='专项原始书目的明细见收录范围。'; }
  }
  async function showStats(request) {
    try {
      const data=await request;
      if (request!==manifestRequest) return;
      $('stat-papers').textContent=format(data.total);
      $('stat-curated').textContent=format(data.curatedCount);
      const counts=Object.values(data.recognitionCounts||{});
      $('stat-records').textContent=counts.length && counts.every(Number.isSafeInteger)?format(counts.reduce((a,b)=>a+b,0)):'—';
      $('record-note').textContent='截至 '+data.asOf+' 的资料库统计，覆盖 '+data.firstYear+'–'+data.lastYear+' 年。';
    } catch { $('record-note').textContent='暂时无法读取资料库统计，可直接进入论文书目。'; }
  }
  for (const id of ['dtco-year','dtco-topic']) $(id).addEventListener('change',()=>{dtcoExpanded=false;renderDtcoPapers();});
  for (const [id,select,key] of [['annual-bars','dtco-year','year'],['topic-counts','dtco-topic','topic']]) {
    $(id).addEventListener('click',event=>{
      const button=event.target.closest('button');if (!button) return;
      const value=button.dataset[key];$(select).value=$(select).value===value?'':value;
      dtcoExpanded=false;renderDtcoPapers();
    });
  }
  $('dtco-more').addEventListener('click',()=>{dtcoExpanded=!dtcoExpanded;renderDtcoPapers();});
  for (const id of ['field-buttons','board-types','cross-buttons','mobile-field-buttons','mobile-board-types','mobile-cross-buttons']) {
    $(id).addEventListener('click',event=>{
      const button=event.target.closest('[data-field]');if (button) selectField(button.dataset.field);
    });
  }
  for (const id of ['topic','first','second']) $(id).addEventListener('change',updateBoard);
  const regionPicker=document.querySelector('.regions');
  const mobileFields=window.matchMedia('(max-width:640px)');
  function positionRegionPicker() {
    const boardTypes=mobileFields.matches ? 'mobile-board-types' : 'board-types';
    $(boardTypes).after(regionPicker);
  }
  positionRegionPicker();mobileFields.addEventListener('change',positionRegionPicker);
  regionPicker.addEventListener('click',event=>{const item=event.target.closest('[data-region]');if(item){region=item.dataset.region;updateBoard();}});
  initFields();getManifest();
})();

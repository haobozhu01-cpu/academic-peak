(() => {
  'use strict';
  const byId = id => document.getElementById(id);
  const number = new Intl.NumberFormat('zh-CN');
  const quantity = value => Number.isSafeInteger(value) ? number.format(value) : '—';
  const escape = value => String(value ?? '').replace(/[&<>"']/g, char => ({
    '&':'&amp;', '<':'&lt;', '>':'&gt;', '"':'&quot;', "'":'&#39;'
  })[char]);
  const normalize = value => String(value ?? '').normalize('NFKC').toLowerCase().trim();
  const sections = [{id:'all',name:'全部'},{id:'oral',name:'Oral'},{id:'spotlight',name:'Spotlight'},{id:'award',name:'获奖与提名'}];
  const pageSize = 12;
  let readingAxis = 'all', readingAxes = {}, expanded = false, papers = [], entries = [], category = 'all', query = '', page = 0;

  const initialAward=new URLSearchParams(location.search).get('award');
  if (initialAward!==null) {
    category='award';query=normalize(initialAward);
    byId('recognition-query').value=initialAward;
  }
  function shareAwardFilter() {
    const url=new URL(location.href);
    if (category==='award') {
      url.searchParams.set('award',byId('recognition-query').value.trim());
      url.hash='recognition';
    }
    else url.searchParams.delete('award');
    history.replaceState(null,'',url);
  }

  let filesByYear = new Map(), sourcesPath = '', worker = null, workerReady = false;
  let browsingYear = '', yearPage = 0, yearCount = 0, serial = 0, debounce;
  function fileURL(path) {
    if (typeof path !== 'string' || !path || path.startsWith('/') || path.includes('\\') || /^[a-z][\w+.-]*:/i.test(path)) return '';
    const root = new URL('.',location.href);
    const url = new URL(path,root);
    return url.origin === root.origin && url.pathname.startsWith(root.pathname) ? url.href : '';
  }
  function sourceURL(value) {
    try {
      const url = new URL(value);
      return ['https:','http:'].includes(url.protocol) ? url.href : '';
    } catch { return ''; }
  }
  function sourceLink(url,text) {
    const link = sourceURL(url);
    return link ? '<a target="_blank" rel="noopener noreferrer" href="' + escape(link) + '">' + escape(text) + '</a>' : escape(text);
  }
  function fileLink(path,label,download=false) {
    const url = fileURL(path);
    return url ? '<a class="action" href="' + escape(url) + '"' + (download ? ' download' : '') + '>' + escape(label) + '</a>' : '';
  }
  async function readJSON(path) {
    const url = fileURL(path);
    if (!url) throw new Error('Missing data file path');
    const response = await fetch(url,{cache:'no-cache'});
    if (!response.ok) throw new Error('Data file HTTP ' + response.status);
    return response.json();
  }
  function bytes(value) {
    if (!Number.isFinite(value) || value < 0) return '—';
    const unit = value >= 1048576 ? [1048576,'MiB'] : value >= 1024 ? [1024,'KiB'] : [1,'B'];
    return new Intl.NumberFormat('zh-CN',{maximumFractionDigits:1}).format(value/unit[0]) + ' ' + unit[1];
  }
  function renderFiles(manifest) {
    if (!Array.isArray(manifest.files) || !manifest.asOf || !Number.isSafeInteger(manifest.total)) throw new Error('Invalid manifest');
    const files = [...manifest.files].sort((a,b) => Number(b.year)-Number(a.year));
    filesByYear = new Map(files.map(file => [String(file.year),file]));
    sourcesPath = manifest.sourcesPath; readingAxes = manifest.curatedAxes || {};
    byId('year-select').innerHTML = files.map(file=>'<option value="' + escape(file.year) + '">' + escape(file.year) + '</option>').join('');
    byId('cutoff').textContent = manifest.asOf;
    byId('files-status').textContent = quantity(manifest.total) + ' 条书目 · ' + quantity(new Set(files.map(item=>item.year)).size) + ' 个年份' + (Number.isSafeInteger(manifest.venuesWithRecords) && Number.isSafeInteger(manifest.venuesInCatalog) ? ' · 有记录刊会 ' + quantity(manifest.venuesWithRecords) + ' / ' + quantity(manifest.venuesInCatalog) : '');
    byId('years').innerHTML = files.map(item => {
      const url = fileURL(item.path);
      const digest = /^[a-f0-9]{64}$/i.test(item.sha256 || '') ? '<details><summary>SHA-256</summary><code>' + escape(item.sha256) + '</code></details>' : '';
      const browse = url ? '<button type="button" class="inline-action" aria-controls="year-reader" aria-label="在线浏览 ' + escape(item.year) + ' 年书目" data-year="' + escape(item.year) + '">在线浏览</button>' : '';
      const link = url ? '<a href="' + escape(url) + '" download aria-label="下载 ' + escape(item.year) + ' 年书目">下载分片 ↓</a>' : '';
      return '<tr><td>' + escape(item.year) + '</td><td>' + quantity(item.count) + '</td><td>' + bytes(item.bytes) +
        '</td><td><div class="file-actions">' + browse + link + digest + '</div></td></tr>';
    }).join('');
    byId('source-links').innerHTML = fileLink(manifest.sourcesPath,'来源目录 ↗') + fileLink(manifest.coveragePath,'覆盖说明 ↗') +
      fileLink(manifest.affiliationsPath,'机构记录' + (Number.isSafeInteger(manifest.affiliationCount) ? '（' + quantity(manifest.affiliationCount) + '）' : ''),true);
    byId('reading-download').innerHTML = fileLink(manifest.curatedPath,'下载精选 JSON',true);
    byId('recognition-download').innerHTML = fileLink(manifest.recognitionCoveragePath,'核验范围 ↗') + fileLink(manifest.recognitionPath,'下载记录 JSON',true);
  }
  function requestYearPage(nextPage) {
    if (!worker || !workerReady) return;
    worker.postMessage({type:'page',page:nextPage,query:byId('year-query').value,serial:++serial});
  }
  function displayYearPage(result) {
    if (result.serial !== serial) return;
    yearPage = result.page;
    const query = byId('year-query').value.trim();
    const expected = filesByYear.get(browsingYear)?.count;
    const countNote = Number.isSafeInteger(expected) && expected !== yearCount ? '清单列出 ' + quantity(expected) + ' 条。' : '';
    byId('year-status').textContent = browsingYear + ' 年已加载 ' + quantity(yearCount) + ' 条。' + countNote +
      (query ? ' 搜索匹配 ' + quantity(result.count) + ' 条。' : '') +
      (result.count ? ' 当前显示第 ' + quantity(result.page*result.pageSize+1) + '–' + quantity(result.page*result.pageSize+result.records.length) + ' 条。' : '');
    byId('year-results').innerHTML = result.records.map(work => {
      const names = work.authors.join('、') + (work.authorCount > work.authors.length ? ' 等 ' + quantity(work.authorCount) + ' 位作者' : '');
      return '<li><p class="pub-meta">' + escape([work.venue,work.year].filter(Boolean).join(' · ')) + '</p><h3>' +
        sourceLink(sourceURL(work.url) || entryURL(work),work.title) + '</h3><p class="authors">' + escape(names) +
        '</p><details data-record="' + work.id + '"><summary>查看完整原始书目</summary><pre></pre></details></li>';
    }).join('');
    byId('year-pages').hidden = result.pages <= 1;
    byId('year-page').value = result.page+1;
    byId('year-page').max = Math.max(1,result.pages);
    byId('year-page-total').textContent = '共 ' + quantity(result.pages) + ' 页';
    byId('year-previous').disabled = result.page === 0;
    byId('year-next').disabled = result.page+1 >= result.pages;
  }
  function openYear(rawYear) {
    const year = String(rawYear), file = filesByYear.get(year);
    if (!file) return;
    byId('year-reader').hidden = false;
    byId('year-title').textContent = year + ' 年书目';
    byId('year-title').focus({preventScroll:true});
    byId('year-reader').scrollIntoView({block:'start'});
    if (browsingYear === year && worker) return;
    clearTimeout(debounce);
    worker?.terminate(); worker = null; workerReady = false; yearCount = 0;
    browsingYear = year; yearPage = 0; byId('year-select').value = year;
    byId('year-query').value = ''; byId('year-pages').hidden = true; byId('year-results').replaceChildren();
    byId('year-status').textContent = '正在读取 ' + year + ' 年分片（' + bytes(file.bytes) + '）…';
    function failed(reason) {
      byId('year-status').textContent = reason + ' 可再次点击年份的「在线浏览」重试。';
      worker?.terminate(); worker = null; workerReady = false;
    }
    try {
      const selected = new Worker('./catalog-worker.js');
      worker = selected;
      selected.onerror = () => { if (worker === selected) failed('浏览器未能载入年度检索工具。'); };
      selected.onmessage = event => {
        if (worker !== selected) return;
        const result = event.data;
        if (result.type === 'progress') byId('year-status').textContent = '正在建立检索 · 已读 ' + quantity(result.count) + ' / ' + quantity(file.count) + ' 条。';
        if (result.type === 'ready') { workerReady = true; yearCount = result.count; requestYearPage(0); }
        if (result.type === 'page') displayYearPage(result);
        if (result.type === 'record') {
          const pre = byId('year-results').querySelector('details[data-record="' + Number(result.id) + '"] pre');
          if (pre) pre.textContent = result.text;
        }
        if (result.type === 'error') failed(result.message);
      };
      selected.postMessage({type:'load',url:fileURL(file.path),sources:fileURL(sourcesPath)});
    } catch { failed('浏览器无法启动年度检索工具。'); }
  }
  function renderPapers() {
    const matching = readingAxis === 'all' ? papers : papers.filter(paper=>paper.axes?.includes(readingAxis));
    const visible = expanded ? matching : matching.slice(0,4);
    byId('reading-axes').innerHTML = Object.entries({all:'全部方向',...readingAxes}).map(([id,name])=>{
      const count = id === 'all' ? papers.length : papers.filter(paper=>paper.axes?.includes(id)).length;
      return '<button type="button" data-reading="' + escape(id) + '" aria-pressed="' + (id === readingAxis) + '">' + escape(name) + ' ' + quantity(count) + '</button>';
    }).join('');
    byId('reading-status').textContent = '共 ' + quantity(papers.length) + ' 篇精选，' +
      quantity(papers.filter(item=>item.inCorpus === true).length) + ' 篇收录于本期书目。跨方向出现的论文在总数中只计一次。' +
      (readingAxis === 'all' ? '' : '当前方向有 '+quantity(matching.length)+' 篇精选。');
    byId('papers').innerHTML = visible.map(item => '<li><p class="pub-meta">' +
      escape([item.venue,item.year,item.inCorpus === true ? '本期已收录' : '补充阅读'].filter(Boolean).join(' · ')) +
      '</p><h3>' + sourceLink(item.url,item.title) + '</h3><p>' + escape(item.why) + '</p><span class="paper-source">' +
      sourceLink(item.evidenceUrl || item.url,item.evidenceType || '查看原始出处') + '</span></li>').join('');
    byId('reading-more').hidden = matching.length <= 4;
    byId('reading-more').textContent = expanded ? '收起至前 4 篇' : '展开其余 ' + quantity(matching.length - visible.length) + ' 篇';
    byId('reading-more').setAttribute('aria-expanded',String(expanded));
  }
  function kind(label) {
    if (/spotlight|聚光/i.test(label)) return 'spotlight';
    if (/\boral\b|口头/i.test(label)) return 'oral';
    if (/award|prize|winner|best|outstanding|distinguished|honou?rable|runner[- ]?up|奖|提名/i.test(label)) return 'award';
    return 'other';
  }
  function entryURL(item) {
    if (sourceURL(item.paperUrl)) return item.paperUrl;
    if (item.doi && /^10\.\d+\//i.test(item.doi)) return 'https://doi.org/' + item.doi.split('/').map(encodeURIComponent).join('/');
    if (item.key && /^(conf|journals)\//.test(item.key)) return 'https://dblp.org/rec/' + item.key.split('/').map(encodeURIComponent).join('/');
    return item.url;
  }
  function renderEntries() {
    const filtered = entries.filter(item => (category === 'all' || item.category === category) && (!query || item.text.includes(query)));
    const pages = Math.ceil(filtered.length/pageSize);
    page = Math.max(0,Math.min(page,pages-1));
    const first = page*pageSize;
    const visible = filtered.slice(first,first+pageSize);
    const counts = {all:entries.length,oral:0,spotlight:0,award:0,other:0};
    for (const item of entries) counts[item.category]++;
    const choices = byId('kinds');
    if (!choices.children.length) {
      choices.innerHTML = sections.map(item => '<button type="button" data-kind="' + item.id + '"></button>').join('');
    }
    for (const item of sections) {
      const button = choices.querySelector('[data-kind="' + item.id + '"]');
      button.textContent = item.name + ' ' + quantity(counts[item.id]);
      button.setAttribute('aria-pressed',String(item.id===category));
    }
    byId('recognition-status').textContent = filtered.length ? '共 ' + quantity(filtered.length) + ' 条记录，显示第 ' +
      quantity(first+1) + '–' + quantity(first+visible.length) + ' 条。' : query ? '没有匹配的记录。' : '本类本期暂无已核验记录。';
    byId('recognitions').innerHTML = visible.map(({record}) => '<li><span class="pub-meta">' + escape([record.venue,record.year].filter(Boolean).join(' · ')) +
      '</span><div><h3>' + sourceLink(entryURL(record),record.title) + '</h3><span class="rec-label">' + escape(record.label) +
      ' · ' + (record.inCorpus === true ? '本期已收录' : '书目外记录') + '</span></div>' + sourceLink(record.url,'会议证据 ↗') + '</li>').join('');
    byId('pager').hidden = pages <= 1;
    byId('page-number').textContent = pages ? (page+1) + ' / ' + pages : '';
    byId('previous').disabled = page <= 0;
    byId('next').disabled = page+1 >= pages;
  }
  async function populateList(path,onReady,status) {
    try {
      const result = await readJSON(path);
      if (!Array.isArray(result)) throw new Error('Invalid record list');
      onReady(result);
    } catch {
      byId(status).textContent = '暂时无法读取列表，可使用本节的 JSON 下载链接核查。';
    }
  }
  async function loadDirections(path) {
    if (!path) return;
    const section=byId('directions');
    section.hidden=false;
    byId('direction-source').innerHTML=fileLink(path,'查看统计来源 ↗');
    try {
      const report=await readJSON(path);
      const fields=Object.entries(report.fields);
      byId('direction-status').textContent=quantity(fields.length)+' 个方向合计 '+quantity(report.distinctCount)+' 篇去重论文。'+(report.scope || '');
      byId('direction-files').innerHTML=fields.map(([id,field])=>
        '<li data-field="'+escape(id)+'"><span>'+escape(field.name)+'</span><strong>'+quantity(field.count)+' 篇</strong><div>'+fileLink(field.path,'下载书目',true)+' '+
        fileLink('index.html?field='+encodeURIComponent(id),'查看赛道榜 ↗')+'</div></li>').join('');
    } catch {byId('direction-status').textContent='暂时无法读取赛道统计。';}
  }
  async function load() {
    byId('load-error').hidden = true;
    byId('files-status').textContent = '正在读取年度清单…';
    let manifest;
    try {
      manifest = await readJSON('./data/manifest.json');
      renderFiles(manifest);
    } catch {
      byId('load-error').hidden = false;
      byId('cutoff').textContent = '暂不可用';
      byId('files-status').textContent = '无法读取本期清单。';
      return;
    }
    byId('reading-status').textContent = '正在读取精选书目…';
    byId('recognition-status').textContent = '正在读取展示与奖项记录…';
    await Promise.all([
      loadDirections(manifest.focusPath),
      populateList(manifest.curatedPath,items => { papers=items; renderPapers(); },'reading-status'),
      populateList(manifest.recognitionPath,items => {
        entries = items.map(record => ({record,category:kind(record.label),text:normalize([record.title,record.venue,record.year,record.label,record.doi].join(' '))}));
        renderEntries();
      },'recognition-status')
    ]);
    if (['#files','#directions','#reading','#recognition'].includes(location.hash)) requestAnimationFrame(()=>byId(location.hash.slice(1)).scrollIntoView());
  }
  byId('years').addEventListener('click',event=>{
    const button=event.target.closest('[data-year]'); if (button) openYear(button.dataset.year);
  });
  byId('year-select').addEventListener('change',event=>openYear(event.target.value));
  byId('year-query').addEventListener('input',()=>{clearTimeout(debounce);debounce=setTimeout(()=>requestYearPage(0),140);});
  byId('year-results').addEventListener('toggle',event=>{
    const detail = event.target;
    if (detail.tagName === 'DETAILS' && detail.open && !detail.querySelector('pre').textContent) {
      worker?.postMessage({type:'record',id:Number(detail.dataset.record)});
    }
  },true);
  byId('year-pages').addEventListener('submit',event=>{event.preventDefault();requestYearPage(Number(byId('year-page').value)-1);byId('year-status').scrollIntoView();});
  byId('year-previous').addEventListener('click',()=>{requestYearPage(yearPage-1);byId('year-status').scrollIntoView();});
  byId('year-next').addEventListener('click',()=>{requestYearPage(yearPage+1);byId('year-status').scrollIntoView();});
  byId('close-year').addEventListener('click',()=>{
    clearTimeout(debounce);worker?.terminate();worker=null;workerReady=false;
    byId('year-reader').hidden=true;byId('year-results').replaceChildren();
    const trigger=[...byId('years').querySelectorAll('[data-year]')].find(button=>button.dataset.year===browsingYear);
    trigger?.focus();
  });
  byId('retry').addEventListener('click',load);
  byId('reading-axes').addEventListener('click',event=>{
    const button=event.target.closest('[data-reading]');if (!button) return;
    readingAxis=button.dataset.reading;expanded=false;renderPapers();
    if (event.detail===0) byId('reading-axes').querySelector('[aria-pressed="true"]')?.focus({preventScroll:true});
  });
  byId('reading-more').addEventListener('click',()=>{expanded=!expanded; renderPapers();});
  byId('kinds').addEventListener('click',event=>{
    const button = event.target.closest('[data-kind]');
    if (button) { category=button.dataset.kind; page=0; shareAwardFilter(); renderEntries(); }
  });
  byId('recognition-query').addEventListener('input',event=>{query=normalize(event.target.value);page=0;shareAwardFilter();renderEntries();});
  byId('previous').addEventListener('click',()=>{page--;renderEntries();});
  byId('next').addEventListener('click',()=>{page++;renderEntries();});
  load();
})();

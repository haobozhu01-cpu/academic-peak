(() => {
  'use strict';
  const oldBookSections = new Set(['#files','#reading','#papers','#recognition','#year-reader']);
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
  const $ = id => document.getElementById(id);
  function drawSummit() {
    const canvas = $('summit');
    if (!canvas) return;
    const context = canvas.getContext('2d');
    if (!context) return;
    const width = canvas.clientWidth, height = canvas.clientHeight;
    if (!width || !height) return;
    const scale = Math.min(window.devicePixelRatio || 1, 2);
    canvas.width = Math.round(width * scale);
    canvas.height = Math.round(height * scale);
    context.scale(scale, scale);
    context.lineCap = 'round';
    context.lineJoin = 'round';
    const surface = (u, v) => {
      const slope = (x, y, a, b, h) => {
        const dx = u - x, dy = v - y;
        const angle = Math.atan2(dy, dx);
        const ridges = 1 + .14 * Math.sin(3 * angle - .5) + .11 * Math.sin(5 * angle + .6);
        const radius = Math.sqrt((dx / a) ** 2 + (dy / b) ** 2) * ridges;
        return h * Math.max(1 - radius, 0) ** 1.22;
      };
      const mountain = Math.max(slope(.17, -.10, .69, 1.06, 1.03), slope(-.33, .06, .40, .74, .56), slope(.57, -.28, .39, .67, .57));
      const texture = .025 * mountain * (Math.sin(28 * u + 6 * v) + Math.sin(26 * v - 7 * u));
      return mountain + texture;
    };
    const project = (u, v, z) => [width * (.49 + .48 * u + .16 * v), height * (.73 + .29 * v - .57 * z)];
    const path = points => {
      context.beginPath();
      points.forEach(([x, y], index) => index ? context.lineTo(x, y) : context.moveTo(x, y));
    };
    for (let i = -10; i <= 10; i++) {
      const p = i / 10;
      context.strokeStyle = 'rgba(157,173,145,.13)';
      context.lineWidth = .65;
      path([project(p,-1,0),project(p,1,0)]); context.stroke();
      path([project(-1,p,0),project(1,p,0)]); context.stroke();
    }
    const cols = 60, slices = 49;
    for (let j = 0; j < slices; j++) {
      const v = -1 + 2 * j / slices, nextV = -1 + 2 * (j + 1) / slices;
      for (let i = 0; i < cols; i++) {
        const u = -1 + 2 * i / cols, nextU = -1 + 2 * (i + 1) / cols;
        const a = surface(u,v), b = surface(nextU,v), c = surface(nextU,nextV), d = surface(u,nextV);
        const h = (a + b + c + d) / 4;
        if (h < .003) continue;
        const verts = [project(u,v,a),project(nextU,v,b),project(nextU,nextV,c),project(u,nextV,d)];
        const light = Math.max(0, Math.min(1, .50 + (b - a) * 6 - (d - a) * 4));
        const tint = light * Math.sqrt(h);
        const base = [30 + 74*tint, 42 + 43*tint, 34 + 23*tint].map(Math.round);
        context.fillStyle = 'rgb(' + base.join(',') + ')';
        path(verts); context.closePath(); context.fill();
        const alpha = Math.min(.92, .08 + Math.sqrt(h) * (.35 + .50 * light));
        context.strokeStyle = 'rgba(226,174,110,' + alpha + ')';
        context.lineWidth = h > .85 ? 1.05 : .75;
        path([verts[3],verts[2]]); context.stroke();
        if (i % 3 === 0) {
          context.strokeStyle = 'rgba(203,157,100,' + alpha * .43 + ')';
          path([verts[0],verts[3]]); context.stroke();
        }
      }
    }
    const [peakX,peakY] = project(.17, -.10, surface(.17, -.10));
    context.setLineDash([2,4]); context.strokeStyle = 'rgba(226,189,144,.48)'; context.lineWidth = .9;
    path([[peakX,peakY-4],[peakX,peakY-14],[peakX+width*.13,peakY-14]]); context.stroke(); context.setLineDash([]);
    context.fillStyle = '#e6bc8c'; context.beginPath(); context.arc(peakX,peakY,2.4,0,Math.PI*2); context.fill();
    const fade = context.createLinearGradient(0,0,width,0);
    fade.addColorStop(0,'rgba(24,35,29,1)'); fade.addColorStop(.16,'rgba(24,35,29,0)');
    context.globalCompositeOperation = 'destination-out';
    context.fillStyle = fade; context.fillRect(0,0,width,height);
    context.globalCompositeOperation = 'source-over';
  }

  const regions = {world:'全球',cn:'国内'};
  const special = [{id:'overall',name:'综合榜'},{id:'dtco',name:'DTCO 交叉赛道'},{id:'pair',name:'自选交叉赛道'}];
  let axes = [], active = 'overall', region = 'world';
  const param = new URLSearchParams(location.search);
  const option = (name,value) => new Option(name,value);
  const format = n => Number.isSafeInteger(n) ? new Intl.NumberFormat('zh-CN').format(n) : '—';
  function fieldItems() { return [special[0],...axes,...special.slice(1)]; }
  function configureFields() {
    $('mobile-field').replaceChildren(...fieldItems().map(item=>option(item.name,item.id)));
    $('field-buttons').replaceChildren(...fieldItems().map(item=>{
      const button=document.createElement('button');button.type='button';button.dataset.field=item.id;button.textContent=item.name;
      return button;
    }));
    for (const select of [$('first'),$('second')]) {
      select.replaceChildren(option('选择细分方向',''));
      for (const axis of axes) {
        const group=document.createElement('optgroup');group.label=axis.name;
        group.append(...axis.topics.map(t=>option(t.name,t.id)));select.append(group);
      }
    }
  }
  function selectField(id,initialTopic='') {
    active=fieldItems().some(item=>item.id===id) ? id : 'overall';
    const axis=axes.find(item=>item.id===active);
    $('mobile-field').value=active;
    for (const button of $('field-buttons').children) button.setAttribute('aria-pressed',String(button.dataset.field===active));
    $('topic-label').hidden=!axis;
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
    if (axis) name=(fine?.name||axis.name)+'榜';
    if (active==='dtco') {name='DTCO 交叉榜'; note='研究赛道 · 设计与工艺协同优化（DTCO）';}
    if (active==='pair') {
      name='交叉榜';
      note=first.value && second.value ? first.selectedOptions[0].text+' × '+second.selectedOptions[0].text : '选择两个不同的细分方向查看交叉榜单状态。';
    }
    $('board-name').textContent=regions[region]+(/^[A-Z]/.test(name)?' ':'')+name;
    $('track-note').hidden=!note; $('track-note').textContent=note;
    for (const item of document.querySelectorAll('[data-region]')) item.setAttribute('aria-pressed',String(item.dataset.region===region));
  }
  async function fetchJSON(path) {
    const response=await fetch(path,{cache:'no-cache'});
    if (!response.ok) throw Error(String(response.status)); return response.json();
  }
  async function initFields() {
    try {
      axes=await fetchJSON('./tracks.json'); configureFields();
      region=Object.hasOwn(regions,param.get('region'))?param.get('region'):'world';
      selectField(param.get('field')||'overall',param.get('topic')||'');
    } catch {
      axes=[];configureFields();selectField('overall');$('notice').textContent='细分赛道目录暂时无法读取。';
    }
  }
  async function showStats() {
    try {
      const data=await fetchJSON('./data/manifest.json');
      $('stat-papers').textContent=format(data.total);
      $('stat-curated').textContent=format(data.curatedCount);
      const counts=Object.values(data.recognitionCounts||{});
      $('stat-records').textContent=counts.length && counts.every(Number.isSafeInteger)?format(counts.reduce((a,b)=>a+b,0)):'—';
      $('record-note').textContent='截至 '+data.asOf+' 的资料库统计，覆盖 '+data.firstYear+'–'+data.lastYear+' 年。';
    } catch { $('record-note').textContent='暂时无法读取资料库统计，可直接进入论文书目。'; }
  }
  $('field-buttons').addEventListener('click',event=>{const item=event.target.closest('[data-field]');if(item) selectField(item.dataset.field);});
  $('mobile-field').addEventListener('change',event=>selectField(event.target.value));
  for (const id of ['topic','first','second']) $(id).addEventListener('change',updateBoard);
  document.querySelector('.regions').addEventListener('click',event=>{const item=event.target.closest('[data-region]');if(item){region=item.dataset.region;updateBoard();}});
  drawSummit(); if ('ResizeObserver' in window) new ResizeObserver(drawSummit).observe($('summit')); else window.addEventListener('resize',drawSummit);
  initFields();showStats();
})();

'use strict';

const pageSize = 20;
const lines = [];
const index = [];
let venues = new Map(), matches = null, query = null, ready = false;
const normalize = value => String(value ?? '').normalize('NFKD').replace(/\p{M}/gu,'').toLowerCase().trim();
const authorNames = paper => (Array.isArray(paper.authors) ? paper.authors : []).map(author => typeof author === 'string' ? author : author?.name).filter(Boolean);

async function loadVenues(url) {
  if (!url) return;
  try {
    const response = await fetch(url);
    if (!response.ok) return;
    const catalog = await response.json();
    for (const item of catalog.venues || []) venues.set(item.id,item);
  } catch { /* The original venue ID stays available if its catalog is offline. */ }
}

async function decodedStream(response) {
  if (!response.body) throw new Error('浏览器无法读取响应流。');
  const reader = response.body.getReader(), chunks = [], signature = [];
  while (signature.length < 2) {
    const entry = await reader.read();
    if (entry.done) break;
    chunks.push(entry.value);
    for (let i=0; i<entry.value.length && signature.length<2; i++) signature.push(entry.value[i]);
  }
  const body = new ReadableStream({
    start(controller) { for (const part of chunks) controller.enqueue(part); },
    async pull(controller) {
      try {
        const step = await reader.read();
        if (step.done) controller.close();
        else controller.enqueue(step.value);
      } catch (error) { controller.error(error); }
    },
    cancel(reason) { return reader.cancel(reason); }
  });
  if (signature[0] !== 0x1f || signature[1] !== 0x8b) return body;
  if (typeof DecompressionStream !== 'function') throw new Error('此浏览器缺少 gzip 流式解压支持，请使用较新版本的浏览器。');
  return body.pipeThrough(new DecompressionStream('gzip'));
}

function addLine(line) {
  if (!line.trim()) return;
  const paper = JSON.parse(line);
  if (!paper || typeof paper.title !== 'string') throw new Error('分片中出现缺少题名的书目。');
  const venue = venues.get(paper.venue);
  index.push(normalize([paper.title,authorNames(paper).join(' '),paper.venue,venue?.name,venue?.fullName,paper.doi,paper.key].filter(Boolean).join(' ')));
  lines.push(line);
}

async function loadYear(message) {
  const [response] = await Promise.all([fetch(message.url),loadVenues(message.sources)]);
  if (!response.ok) throw new Error('分片请求失败（HTTP ' + response.status + '）。');
  const stream = await decodedStream(response);
  const reader = stream.getReader(), decoder = new TextDecoder('utf-8',{fatal:true});
  let carry = '', nextProgress = 4000;
  while (true) {
    const step = await reader.read();
    if (step.done) break;
    const chunk = carry + decoder.decode(step.value,{stream:true});
    const records = chunk.split('\n');
    carry = records.pop();
    for (const record of records) addLine(record);
    if (lines.length >= nextProgress) {
      self.postMessage({type:'progress',count:lines.length});
      nextProgress = lines.length + 4000;
    }
  }
  addLine(carry + decoder.decode());
  ready = true;
  self.postMessage({type:'ready',count:lines.length});
}

function showPage(message) {
  if (!ready) return;
  const term = normalize(message.query);
  if (query !== term) {
    query = term;
    matches = null;
    if (term) {
      const tokens = term.split(/\s+/);
      matches = [];
      for (let i=0;i<index.length;i++) if (tokens.every(token => index[i].includes(token))) matches.push(i);
    }
  }
  const count = matches ? matches.length : lines.length;
  const pages = Math.ceil(count/pageSize);
  const page = Math.min(Math.max(0,Number(message.page)||0),Math.max(0,pages-1));
  const records = [];
  for (let position=page*pageSize; position<Math.min((page+1)*pageSize,count); position++) {
    const id = matches ? matches[position] : position;
    const work = JSON.parse(lines[id]);
    const names = authorNames(work);
    records.push({id,title:work.title,year:work.year,venue:venues.get(work.venue)?.name || work.venue,
      authorCount:names.length,authors:names.slice(0,6),url:work.url,key:work.key,doi:work.doi});
  }
  self.postMessage({type:'page',serial:message.serial,page,pages,count,records,pageSize});
}

self.onmessage = async event => {
  const message = event.data;
  try {
    if (message.type === 'load') await loadYear(message);
    else if (message.type === 'page') showPage(message);
    else if (message.type === 'record' && Number.isInteger(message.id) && lines[message.id]) {
      self.postMessage({type:'record',id:message.id,text:JSON.stringify(JSON.parse(lines[message.id]),null,2)});
    }
  } catch (error) {
    self.postMessage({type:'error',message:error.message || '无法读取书目分片。'});
  }
};

'use strict';
// The Pages bundle installs the same public model before the worker starts.
if (!globalThis.PeakRatingModel) importScripts('./rating-model.js');

const base=new URL('./',self.location.href);
const files=new Map(), boards=new Map();
const snapshotLifetime=15*60*1000, maxBoards=12;
let manifestRequest, manifestChecked=0, latestId, boardVersion;

function currentManifest(refresh) {
  if (!manifestRequest || refresh || Date.now()-manifestChecked>=snapshotLifetime) {
    manifestChecked=Date.now();
    const request=fetch(new URL('./data/manifest.json',base),{cache:'no-cache'}).then(response=>{
      if (!response.ok) throw Error('无法读取数据清单');
      return response.json();
    });
    manifestRequest=request;
    request.catch(()=>{if (request===manifestRequest) manifestRequest=null;});
  }
  return manifestRequest;
}

// Store promises as well as successful reads: rapid switches share one download.
function versionedFile(name,meta,decode) {
  const url=new URL(meta.path,base);
  url.searchParams.set('v',meta.sha256);
  const stored=files.get(name);
  if (stored?.url===url.href) return stored.request;
  const request=fetch(url).then(response=>{
    if (!response.ok) throw Error('无法读取数据文件 '+name);
    return decode(response);
  });
  files.set(name,{url:url.href,request});
  request.catch(()=>{if (files.get(name)?.request===request) files.delete(name);});
  return request;
}

async function readInput(response) {
  const buffer=await response.arrayBuffer();
  const bytes=new Uint8Array(buffer,0,Math.min(2,buffer.byteLength));
  let content=new Blob([buffer]).stream();
  if (bytes[0]===0x1f && bytes[1]===0x8b) content=content.pipeThrough(new DecompressionStream('gzip'));
  const input=await new Response(content).json();
  if (input.schemaVersion!==1 || !Array.isArray(input.papers) || !Array.isArray(input.people)) throw Error('不支持的评分数据格式');
  return {authors:new Map(input.people.map(a=>[a.id,a])),papers:input.papers,asOf:input.asOf};
}

function metadata(meta,name) {
  if (!meta) return {};
  return versionedFile(name,meta,async response=>{
    const value=(await response.json())[name];
    if (!value || Object.keys(value).length!==meta.count) throw Error('辅助数据记录数不一致');
    return value;
  }).catch(()=>null);
}

function scopedPapers(input,field,topic,first,second) {
  if (field==='overall') return input.papers;
  if (field==='pair' && (!first || !second || first===second)) return [];
  if (!input.byTag) {
    input.byTag=new Map();
    for (const paper of input.papers) {
      for (const tag of paper.tags) {
        if (!input.byTag.has(tag)) input.byTag.set(tag,[]);
        input.byTag.get(tag).push(paper);
      }
    }
  }
  if (field!=='pair' && !topic) return input.byTag.get(field) || [];
  const a=field==='pair'?first:field, b=field==='pair'?second:topic;
  const left=input.byTag.get(a) || [], right=input.byTag.get(b) || [];
  return left.length<right.length ? left.filter(p=>p.tags.includes(b)) : right.filter(p=>p.tags.includes(a));
}

function attachSources(rows,authors,names,profiles) {
  for (const row of rows) {
    const native=names?.[row.authorId];
    if (native) { row.nameZh=native.nameZh; row.nameSource=native.url; }
    const person=authors.get(row.authorId);
    if (person?.affiliationUrl) row.affiliationUrl=person.affiliationUrl;
    if (person?.scholarUrl) row.scholarUrl=person.scholarUrl;
    const profile=profiles?.[row.authorId];
    if (profile) {
      row.scholarUrl=profile.scholarUrl;
      row.scholarAffiliation=profile.affiliationOnScholar;
      if (!row.affiliation && profile.affiliationOnScholar) {
        row.affiliation=profile.affiliationOnScholar;
        row.affiliationUrl=profile.scholarUrl;
      }
    }
  }
}

self.onmessage=async({data:req})=>{
  const {id,field,topic,first,second,region,refresh}=req;
  latestId=id;
  try {
    postMessage({id,kind:'progress',message:'正在读取本期论文与机构数据…'});
    const manifest=req.manifest || await currentManifest(refresh);
    if (req.supersede && latestId!==id) return;
    const {ratingInput,authorNames,scholarProfiles,asOf,lastYear}=manifest;
    if (ratingInput?.schemaVersion!==1) throw Error('试算资料尚未就绪');
    const version=JSON.stringify([asOf,lastYear,ratingInput,authorNames,scholarProfiles]);
    if (version!==boardVersion) {boards.clear();boardVersion=version;}
    const key=JSON.stringify([region,field,topic||'',first||'',second||'']);
    let result=refresh?null:boards.get(key);
    if (!result) {
      const [input,names,profiles]=await Promise.all([
        versionedFile('ratingInput',ratingInput,readInput),
        metadata(authorNames,'names'),metadata(scholarProfiles,'profiles')
      ]);
      if (req.supersede && latestId!==id) return;
      if (input.asOf!==asOf || input.papers.length!==ratingInput.count) throw Error('输入版本或论文数不一致，请刷新重试');
      const papers=scopedPapers(input,field,topic,first,second);
      const fieldScopes=field==='overall' ? [] : field==='pair' ? [first?.split('.')[0],second?.split('.')[0]] : [field];
      postMessage({id,kind:'progress',message:'正在逐年计算学者 Elo…'});
      result=PeakRatingModel.rank({papers,authors:input.authors,region,lastYear,limit:100,fieldScopes});
      attachSources(result.rows,input.authors,names,profiles);
      if (names && profiles && boardVersion===version) boards.set(key,result);
    } else {
      boards.delete(key);boards.set(key,result);
    }
    if (boards.size>maxBoards) boards.delete(boards.keys().next().value);
    postMessage({id,kind:'result',asOf,model:PeakRatingModel.info,modelVersion:PeakRatingModel.version,...result});
  } catch(e) {
    if (!req.supersede || latestId===id) postMessage({id,kind:'error',message:e.message||'计算失败，请重新计算'});
  }
};

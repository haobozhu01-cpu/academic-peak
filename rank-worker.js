'use strict';
importScripts('./rating-model.js');
let cached;
const metadataCache=new Map();
async function loadMetadata(meta, base, key) {
  if (!meta) return {};
  const url=new URL(meta.path,base);
  url.searchParams.set('v',meta.sha256);
  const stored=metadataCache.get(key);
  if (stored?.url===url.href) return stored.value;
  const response=await fetch(url);
  if (!response.ok) return {};
  const data=await response.json();
  const value=data[key];
  if (!value || Object.keys(value).length!==meta.count) return {};
  metadataCache.set(key,{url:url.href,value});
  return value;
}
async function load(base) {
  const manifestURL=new URL('./data/manifest.json',base);
  const response=await fetch(manifestURL,{cache:'no-cache'});
  if (!response.ok) throw Error('无法读取数据清单');
  const manifest=await response.json();
  const info=manifest.ratingInput;
  if (!info || info.schemaVersion!==1) throw Error('试算资料尚未就绪');
  const url=new URL(info.path,base);
  url.searchParams.set('v',info.sha256);
  const [names,profiles]=await Promise.all([
    loadMetadata(manifest.authorNames,base,'names').catch(()=>({})),
    loadMetadata(manifest.scholarProfiles,base,'profiles').catch(()=>({}))
  ]);
  if (cached?.version===url.href) return {...cached.value,names,profiles};
  const file=await fetch(url);
  if (!file.ok) throw Error('无法读取试算输入数据');
  const bytes=new Uint8Array(await file.arrayBuffer());
  const compressed=bytes[0]===0x1f && bytes[1]===0x8b;
  const stream=new Blob([bytes]).stream();
  const decoded=compressed ? stream.pipeThrough(new DecompressionStream('gzip')) : stream;
  const input=await new Response(decoded).json();
  if (input.schemaVersion!==1 || input.asOf!==manifest.asOf || input.papers.length!==info.count) throw Error('输入版本或论文数不一致，请刷新重试');
  const authors=new Map(input.people.map(a=>[a.id,a]));
  const value={authors,papers:input.papers,lastYear:manifest.lastYear,asOf:manifest.asOf};
  cached={version:url.href,value}; return {...value,names,profiles};
}
self.onmessage=async({data:req})=>{
  const {id,field,topic,first,second,region}=req;
  try {
    postMessage({id,kind:'progress',message:'正在读取本期论文与机构数据…'});
    const base=new URL('./',self.location.href);
    const data=await load(base);
    const papers=data.papers.filter(w=>{
      if (field==='overall') return true;
      if (field==='pair') return first && second && first!==second && w.tags.includes(first) && w.tags.includes(second);
      return w.tags.includes(field) && (!topic || w.tags.includes(topic));
    });
    postMessage({id,kind:'progress',message:'正在逐年计算学者 Elo…'});
    const fieldScopes=field==='overall' ? [] : field==='pair' ? [first.split('.')[0],second.split('.')[0]] : [field];
    const result=PeakRatingModel.rank({papers,authors:data.authors,region,lastYear:data.lastYear,limit:100,fieldScopes});
    // A verified native name is presentation-only and cannot change points or ranks.
    for (const row of result.rows) {
      const native=data.names[row.authorId];
      if (native) { row.nameZh=native.nameZh; row.nameSource=native.url; }
      const person=data.authors.get(row.authorId);
      if (person?.affiliationUrl) row.affiliationUrl=person.affiliationUrl;
      if (person?.scholarUrl) row.scholarUrl=person.scholarUrl;
      const profile=data.profiles[row.authorId];
      if (profile) {
        row.scholarUrl=profile.scholarUrl;
        row.scholarAffiliation=profile.affiliationOnScholar;
        if (!row.affiliation && profile.affiliationOnScholar) {
          row.affiliation=profile.affiliationOnScholar;
          row.affiliationUrl=profile.scholarUrl;
        }
      }
    }
    postMessage({id,kind:'result',asOf:data.asOf,model:PeakRatingModel.info,modelVersion:PeakRatingModel.version,...result});
  } catch(e) {postMessage({id,kind:'error',message:e.message||'计算失败，请重新计算'});}
};

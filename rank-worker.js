'use strict';
importScripts('./rating-model.js');
let cached;
async function load(base) {
  const manifestURL=new URL('./data/manifest.json',base);
  const response=await fetch(manifestURL,{cache:'no-cache'});
  if (!response.ok) throw Error('无法读取数据清单');
  const manifest=await response.json();
  const info=manifest.ratingInput;
  if (!info || info.schemaVersion!==1) throw Error('试算资料尚未就绪');
  const url=new URL(info.path,base);
  url.searchParams.set('v',info.sha256);
  if (cached?.version===url.href) return cached.value;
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
  cached={version:url.href,value}; return value;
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
    const result=PeakRatingModel.rank({papers,authors:data.authors,region,lastYear:data.lastYear,limit:100});
    postMessage({id,kind:'result',asOf:data.asOf,model:PeakRatingModel.info,modelVersion:PeakRatingModel.version,...result});
  } catch(e) {postMessage({id,kind:'error',message:e.message||'计算失败，请重新计算'});}
};

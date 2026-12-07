/**
 * 学术巅峰赛可替换评分模块 · v0.1
 *
 * 稳定接口 PeakRatingModel.rank({papers, authors, region, lastYear, limit}).
 * papers 已按赛道、细分或交叉条件去重筛选。每篇有 key、title、url、year、
 * level（B/A/补充）、venue、authorIds（稳定 ID，原署名顺序）、authorCount（全部署名）、
 * labels（已核实的报告/奖项名称）。authors 是 Map<ID, {name, affiliation, country, url}>。
 * region=world|cn。返回 {eligible,totalWorks,rows}；每行包含 rank/authorId/name/rating/
 * works/affiliation/url/papers。rating 为显示分；排序使用未取整的估计值。
 *
 * 修改规则时替换此文件并增加版本号；保留上述接口即可复用网页、数据和 Worker。
 * 本模型衡量已收录的发表证据。刊会分档是试算参数，论文录用记一项正证据。
 * 每位已消歧合作者各记一次；无拒稿/投稿量数据，故不能估计作者真实录用概率。
 * Oral/奖项保留在输入端，v0.1 不加权。每周重算同一条完整时间线，
 * 同一篇论文不会因跨周或命中多个赛道在同一榜内重复计入。
 */
(() => {
  'use strict';
  const parameters = Object.freeze({
    base:1900, initialSD:200, annualRetention:0.9, annualSD:80,
    difficulty:Object.freeze({B:2000,A:2300,'补充':2500}), minPapers:2
  });
  const tierNames = Object.keys(parameters.difficulty);
  const difficulties = Object.values(parameters.difficulty);
  const slope = Math.log(10) / 400;
  const domestic = new Set(['CN','HK','MO','TW']);

  // x[t] 是第 t 年的分数相对基准的偏移。高斯先验和年度转移使目标严格凸。
  // 最大后验估计同时结合所有年份，按年更新，避免论文在同年内的处理顺序改变分数。
  function estimate(counts) {
    const n = counts.length / difficulties.length;
    if (!Number.isInteger(n) || n < 1) throw Error('年度输入结构有误');
    const x = new Float64Array(n);
    const initial = 1 / parameters.initialSD ** 2;
    const drift = 1 / parameters.annualSD ** 2;
    const keep = parameters.annualRetention;
    const off = -keep * drift;
    const prior = Float64Array.from({length:n},(_,i)=>
      (i === 0 ? initial : drift) + (i < n - 1 ? keep ** 2 * drift : 0));
    function loss(path) {
      let total = .5 * initial * path[0] ** 2;
      for (let i=0;i<n;i++) {
        if (i) total += .5 * drift * (path[i] - keep * path[i-1]) ** 2;
        for (let k=0;k<difficulties.length;k++) {
          const z = slope * (difficulties[k]-parameters.base-path[i]);
          total += counts[3*i+k] * (Math.max(z,0)+Math.log1p(Math.exp(-Math.abs(z))));
        }
      }
      return total;
    }
    for (let it=0;it<40;it++) {
      const diag = prior.slice();
      const step = new Float64Array(n);
      for (let i=0;i<n;i++) {
        step[i] = prior[i]*x[i] + off*((i?x[i-1]:0)+(i<n-1?x[i+1]:0));
        for (let k=0;k<3;k++) {
          const count = counts[3*i+k];
          if (!count) continue;
          // p = 1 / (1 + 10^((opponent-rating)/400)); gradient uses 1-p.
          const q = 1 / (1+Math.exp(slope*(parameters.base+x[i]-difficulties[k])));
          step[i] -= slope*count*q;
          diag[i] += slope*slope*count*q*(1-q);
        }
      }
      // 年度相邻关系给出三对角 Hessian；消元比通用矩阵求逆更省内存。
      for (let i=1;i<n;i++) {
        const f=off/diag[i-1]; diag[i]-=f*off; step[i]-=f*step[i-1];
      }
      step[n-1]/=diag[n-1];
      for (let i=n-2;i>=0;i--) step[i]=(step[i]-off*step[i+1])/diag[i];
      if (Math.max(...step.map(Math.abs)) < 1e-7) return parameters.base+x[n-1];
      const old=loss(x);
      let weight=1;
      for (let j=0;j<35;j++) {
        const trial=x.map((value,i)=>value-weight*step[i]);
        if (loss(trial) <= old+1e-12*(1+old)) { x.set(trial); break; }
        weight*=.5;
      }
    }
    throw Error('Elo 求解未收敛');
  }

  function rank({papers,authors,region,lastYear,limit=100,credit='full'}) {
    // alpha=0 为线上基线。另两种仅用于讨论和比较署名权重的影响。
    const exponents = {full:0, sqrt:0.5, fractional:1};
    if (!Object.hasOwn(exponents,credit)) throw Error('未知的合著计数方式');
    const alpha = exponents[credit];
    const histories=new Map();
    for (const paper of papers) {
      if (!parameters.difficulty[paper.level]) throw Error('未知的刊会分级');
      for (const id of new Set(paper.authorIds)) {
        const author=authors.get(id);
        if (!author || (region==='cn' && !domestic.has(author.country))) continue;
        if (!histories.has(id)) histories.set(id,[]);
        histories.get(id).push(paper);
      }
    }
    const memo=new Map();
    const candidates=[];
    for (const [id,works] of histories) {
      if (works.length<parameters.minPapers) continue;
      const first=works.reduce((y,w)=>Math.min(y,w.year),lastYear);
      const counts=new Float64Array(3*(lastYear-first+1));
      for (const work of works) {
        // “fractional” 用于离线敏感性检验，分母含所有署名，包括缺少稳定 ID 的作者。
        const contribution=Math.max(1,work.authorCount)**(-alpha);
        counts[3*(work.year-first)+tierNames.indexOf(work.level)]+=contribution;
      }
      const signature=counts.join(',');
      if (!memo.has(signature)) memo.set(signature,estimate(counts));
      candidates.push({id,score:memo.get(signature),works});
    }
    candidates.sort((a,b)=>b.score-a.score || b.works.length-a.works.length || (a.id<b.id?-1:a.id>b.id?1:0));
    const rows=candidates.slice(0,limit).map(({id,score,works},i)=>{
      const a=authors.get(id);
      const papers=[...works].sort((l,r)=>r.year-l.year || (l.key<r.key?-1:1)).slice(0,3)
        .map(w=>({title:w.title,url:w.url,year:w.year}));
      return {rank:i+1,authorId:id,name:a.name,affiliation:a.affiliation,url:a.url,
              rating:Math.round(score),works:works.length,papers};
    });
    return {eligible:candidates.length,totalWorks:papers.length,rows};
  }
  const info=Object.freeze({
    id:'publication-whr',version:'0.1',title:'Elo',description:'基于发表记录的全历史试算',
    notes:[
      '把已发表的研究论文当作对固定难度的一次胜绩。CCF B 类、A 类及专项旗舰的试算对手分依次为 2000、2300、2500。',
      '初始分为 1900，初始标准差为 200。每过一年保留偏离基准值的 90%，年度标准差为 80。各年联合拟合，无固定 K 值。',
      '每篇论文给每位可消歧的署名作者各记一次。同一赛道至少两篇才进入候选；依未取整分数、篇数、作者 ID 依次排序。',
      '国内依据有公开证据的现任主机构所在地区，含内地、香港、澳门和台湾。机构数据缺失可能导致漏收。',
      '仅有已发表论文，缺少投稿和拒稿记录。分数衡量指定来源内的发表证据。Oral、Spotlight 和奖项保留在数据中，当前权重为零。'
    ]
  });
  globalThis.PeakRatingModel=Object.freeze({id:info.id,version:info.version,info,parameters,rank});
})();

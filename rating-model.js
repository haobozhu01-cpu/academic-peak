/**
 * 学术巅峰赛可替换评分模块 · v0.2
 *
 * 稳定接口 PeakRatingModel.rank({papers, authors, region, lastYear, limit}).
 * papers 已按赛道、细分或交叉条件去重筛选。每篇有 key、title、url、year、
 * level（B/A/补充）、venue、authorIds（稳定 ID，原署名顺序）、authorCount（全部署名）、
 * labels（报告/奖项）及可选 classic（Crossref 引文和本库同年同方向的比较组）。
 * authors 是 Map<ID, {name, affiliation, country, url}>。
 * region=world|cn。返回 {eligible,totalWorks,rows}；每行包含 rank/authorId/name/rating/
 * works/affiliation/url/papers，并给出 temporalRating、classicBonus、classicCount 与 classicPapers。
 * rating 为近期 Elo、历史高引分与经核实的科研任职分之和。按未取整总分排序。
 * fieldScopes 为空表示综合榜，否则传入主方向 ID（交叉榜传入两个主方向）。
 *
 * 修改规则时替换此文件并增加版本号；保留上述接口即可复用网页、数据和 Worker。
 * 本模型衡量已收录的发表证据。刊会分档是试算参数，论文录用记一项正证据。
 * 每位已消歧合作者各记一次；无拒稿/投稿量数据，故不能估计作者真实录用概率。
 * Oral/当届奖项保留在输入端。每周重算同一条完整时间线，
 * 同一篇论文不会因跨周或命中多个赛道在同一榜内重复计入。
 */
(() => {
  'use strict';
  const parameters = Object.freeze({
    base:1900, initialSD:200, annualRetention:0.9, annualSD:80,
    difficulty:Object.freeze({B:2000,A:2300,'补充':2500}), minPapers:2,
    recentYears:3, classicBonusCap:40, teamBonus:5, chiefBonus:25
  });
  const tierNames = Object.keys(parameters.difficulty);
  const difficulties = Object.values(parameters.difficulty);
  const slope = Math.log(10) / 400;
  const domestic = new Set(['CN','HK','MO','TW']);
  // 评分只取决于从首次发文起的年度分档计数；不同页面可复用相同的推算结果。
  const temporalMemo = new Map();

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
    const diag = new Float64Array(n), step = new Float64Array(n), trial = new Float64Array(n);
    function loss(path) {
      let total = .5 * initial * path[0] ** 2;
      for (let i=0;i<n;i++) {
        if (i) total += .5 * drift * (path[i] - keep * path[i-1]) ** 2;
        for (let k=0;k<difficulties.length;k++) {
          const count = counts[3*i+k];
          if (count===0) continue;
          const z = slope * (difficulties[k]-parameters.base-path[i]);
          total += count * (Math.max(z,0)+Math.log1p(Math.exp(-Math.abs(z))));
        }
      }
      return total;
    }
    let oldLoss;
    for (let it=0;it<40;it++) {
      diag.set(prior);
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
      if (step.every(value=>Math.abs(value)<1e-7)) return parameters.base+x[n-1];
      oldLoss??=loss(x);
      let weight=1;
      for (let j=0;j<35;j++) {
        for (let i=0;i<n;i++) trial[i]=x[i]-weight*step[i];
        const nextLoss=loss(trial);
        if (nextLoss <= oldLoss+1e-12*(1+oldLoss)) { x.set(trial); oldLoss=nextLoss; break; }
        weight*=.5;
      }
    }
    throw Error('Elo 求解未收敛');
  }

  function temporalRating(counts) {
    const signature=counts.join(',');
    let score=temporalMemo.get(signature);
    if (score===undefined) {
      score=estimate(counts);
      // 限定长期运行 Worker 的缓存大小。清除只影响重算耗时。
      if (temporalMemo.size>=4096) temporalMemo.clear();
      temporalMemo.set(signature,score);
    }
    return score;
  }

  // A field filter uses its own publication-year cohort. The overall board
  // accepts any qualifying cohort, while a cross-board accepts either parent.
  function historicalCohort(work,fieldScopes) {
    const record=work.classic;
    if (!record || record.year!==work.year || !(record.citations>=20)) return null;
    const cohorts=Object.entries(record.cohorts || {});
    const relevant=cohorts.filter(([axis,c])=>(!fieldScopes.length || fieldScopes.includes(axis)) &&
      c.size>=20 && c.matched*10>=9*c.size && c.rank>=1 && c.rank<=Math.max(1,Math.floor(c.matched/20)));
    relevant.sort(([a,x],[b,y])=>x.rank/x.matched-y.rank/y.matched || a.localeCompare(b));
    return relevant[0] || null;
  }

  function roleEvidence(author,fieldScopes,lastYear) {
    const group=author.researchGroup;
    if (!group || group.activeYear!==lastYear || !group.url || !group.groupUrl || group.evidence?.length<2 ||
        !Array.isArray(group.evidence)) return null;
    if (fieldScopes.length && !group.evidence.some(work=>fieldScopes.some(axis=>work.tags.includes(axis)))) return null;
    return group;
  }

  function rank({papers,authors,region,lastYear,limit=100,credit='full',fieldScopes=[]}) {
    const exponents={full:0,sqrt:0.5,fractional:1};
    if (!Object.hasOwn(exponents,credit)) throw Error('未知的合著计数方式');
    const alpha=exponents[credit], recentStart=lastYear-parameters.recentYears+1;
    const histories=new Map(), included=new Set(), classics=new Map();
    for (const paper of papers) {
      if (paper.year>lastYear || included.has(paper.key)) continue;
      if (paper.year<recentStart) {
        const cohort=historicalCohort(paper,fieldScopes);
        if (!cohort) continue;
        classics.set(paper.key,cohort);
      }
      included.add(paper.key);
      if (!parameters.difficulty[paper.level]) throw Error('未知的刊会分级');
      for (const id of paper.authorIds ?? []) {
        // 同一篇论文的重复署名总是该作者最近一次入列的论文。
        const works=histories.get(id);
        if (!works) histories.set(id,[paper]);
        else if (works[works.length-1]!==paper) works.push(paper);
      }
    }
    const candidates=[];
    const yearCounts=new Float64Array(3*parameters.recentYears);
    for (const [id,works] of histories) {
      if (works.length<parameters.minPapers) continue;
      const author=authors.get(id);
      if (!author || (region==='cn' && !domestic.has(author.country))) continue;
      let first=lastYear, recentCount=0, historicalCount=0, historicCredit=0;
      yearCounts.fill(0);
      for (const work of works) {
        const contribution=alpha===0 ? 1 : Math.max(1,work.authorCount || work.authorIds.length)**(-alpha);
        if (work.year>=recentStart) {
          first=Math.min(first,work.year);
          recentCount++;
          yearCounts[3*(work.year-recentStart)+tierNames.indexOf(work.level)]+=contribution;
        } else if (work.year<recentStart) {
          historicalCount++;
          historicCredit+=contribution;
        }
      }
      const temporal=temporalRating(yearCounts.subarray(3*(first-recentStart)));
      // 边际递减：完整权重下第 1/2/3 篇历史高引分别再加 20/10/5 分。
      const bonus=parameters.classicBonusCap*(1-2**(-historicCredit));
      const group=roleEvidence(author,fieldScopes,lastYear);
      // 高校职级永不进入公式。正式企业首席取代普通团队分，兼任不叠加。
      let institutionBonus=0;
      if (group) institutionBonus=group.kind==='company' && group.role==='chief-scientist' && group.roleUrl
        ? parameters.chiefBonus : parameters.teamBonus;
      candidates.push({id,author,score:temporal+bonus+institutionBonus,temporal,bonus,group,institutionBonus,recentCount,historicalCount,works});
    }
    // 大榜只展示一小部分时，先按裸分找门槛，再对全部同分者按论文数与 ID 精排。
    let selected=candidates;
    if (Number.isInteger(limit) && limit>0 && limit*4<candidates.length) {
      const scores=Float64Array.from(candidates,c=>c.score).sort();
      const threshold=scores[scores.length-limit];
      if (!Number.isNaN(scores[scores.length-1])) selected=candidates.filter(c=>c.score>=threshold);
    }
    selected.sort((a,b)=>b.score-a.score || b.works.length-a.works.length || (a.id<b.id?-1:a.id>b.id?1:0));
    const rows=selected.slice(0,limit).map(({id,author:a,score,temporal,bonus,group,institutionBonus,recentCount,historicalCount,works},i)=>{
      const papers=[...works].sort((l,r)=>r.year-l.year || l.key.localeCompare(r.key)).slice(0,3)
        .map(w=>({title:w.title,url:w.url,year:w.year}));
      const classicPapers=works.filter(w=>w.year<recentStart).sort((l,r)=>r.classic.citations-l.classic.citations || l.key.localeCompare(r.key)).slice(0,3).map(w=>{
        const [axis,group]=classics.get(w.key);
        return {title:w.title,url:w.url,publishedYear:w.year,evidenceUrl:w.classic.url,
                citations:w.classic.citations,peerRank:group.rank,peerSize:group.matched,axis,method:'Crossref'};
      });
      return {rank:i+1,authorId:id,name:a.name,affiliation:a.affiliation,url:a.url,rating:Math.round(score),
              temporalRating:Math.round(temporal*10)/10,classicBonus:Math.round(bonus*10)/10,
              recentWorks:recentCount,historicalHighCitedCount:historicalCount,classicCount:historicalCount,
              institutionBonus,researchGroup:group,classicPapers,works:works.length,papers};
    });
    return {eligible:candidates.length,totalWorks:included.size,recentWorks:included.size-classics.size,
            historicalHighCitedCount:classics.size,recentStart,lastYear,rows};
  }
  const info=Object.freeze({
    id:'publication-whr',version:'0.2',title:'Elo',description:'近三年发表表现、历史高引与科研任职',
    notes:[
      '本年与前两个日历年的已收录论文用于年度 Elo。当前年统计至数据更新日。CCF B 类、A 类及专项旗舰的试算对手分分别为 2000、2300、2500。',
      '初始分 1900，初始标准差 200。年度模型保留上一年偏离基准值的 90%，年度标准差 80。将各年一起拟合，同一年内的论文顺序不影响结果。',
      '窗口之前，在本库同年同方向的论文中，Crossref 被引次数居前 5% 且至少 20 引的作品计入历史高引。比较组至少 20 篇且引用数匹配率至少 90%。引用次数相同者并列。',
      '历史高引分按 40 × (1 − 2⁻ⁿ) 计算，默认一篇加 20 分、两篇合计加 30 分。近期与历史论文互斥，合计至少两篇才进入候选。',
      '有公开证据的前沿实验室或企业科研成员加 5 分。经雇主确认的在任企业首席科学家加 25 分，取最高一项。高校教师职称不参与，任职分不能单独获得排名资格。',
      '学校及企业采用同一按研究产出核实的团队准入规则，首批核验覆盖有限。国内按有来源的现任主机构地区划分（内地、香港、澳门和台湾）。Oral 与当届奖项保留作资料展示。'
    ]
  });
  globalThis.PeakRatingModel=Object.freeze({id:info.id,version:info.version,info,parameters,rank});
})();

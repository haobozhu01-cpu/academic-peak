// Contract and numeric regression for the bundled reference model.
const assert=require('node:assert/strict');
require('../rating-model.js');
const model=globalThis.PeakRatingModel;
assert.equal(typeof model.rank,'function');
assert.equal(typeof model.info?.version,'string');
const probe=model.rank({papers:[],authors:new Map(),region:'world',lastYear:2026,limit:100});
assert.ok(Array.isArray(probe.rows) && Number.isInteger(probe.eligible) && Number.isInteger(probe.totalWorks));
if (model.info.id!=='publication-whr' || model.info.version!=='0.2') {
  console.log('Replacement model contract verified'); process.exit(0);
}
const authors=new Map(['a','b','c'].map((id,i)=>[id,{name:id,affiliation:'',country:i===1?'CN':'',url:'https://dblp.org/'}]));
const paper=(key,ids)=>({key,year:2024,level:'A',authorIds:ids,authorCount:ids.length,title:key,url:'https://dblp.org/'});
const papers=[paper('x',['a','b','c']),paper('y',['a','b'])];
const run=(extras={})=>model.rank({papers,authors,region:'world',lastYear:2024,limit:100,...extras});
const world=run();
assert.equal(world.eligible,2);
assert.equal(world.rows[0].rating,2197); // Reference MAP 2196.74 after two same-year A papers.
assert.equal(run({lastYear:2025}).rows[0].rating,2167);
assert.deepEqual(run({papers:[...papers].reverse()}).rows,world.rows);
assert.equal(run({region:'cn'}).rows[0].authorId,'b');
assert.equal(run({credit:'fractional'}).rows[0].rating<world.rows[0].rating,true);
assert.ok(run({credit:'sqrt'}).rows[0].rating < world.rows[0].rating);
assert.ok(run({credit:'sqrt'}).rows[0].rating > run({credit:'fractional'}).rows[0].rating);
assert.equal(run({papers:[]}).eligible,0);
const previous=(key)=>({...paper(key,['a','b']),year:2018});
const cohort={rank:1,size:20,matched:19};
const evidence={year:2018,url:'https://api.crossref.org/works/10.1234/example',citations:47,cohorts:{digital:cohort}};
const historic={...previous('classic'),classic:evidence};
const score=items=>run({papers:items}).rows[0];
const recent=paper('recent',['a','b']);
assert.equal(score([historic,recent]).classicBonus,20);
assert.equal(score([historic,recent]).recentWorks,1);
assert.equal(score([historic,{...historic,key:'second'}]).classicBonus,30);
assert.equal(score([historic,{...historic,key:'second'}]).temporalRating,1900);
assert.equal(score([historic,historic,recent,previous('ordinary')]).works,2);
assert.equal(run({papers:[historic,recent],fieldScopes:['analog']}).eligible,0);
assert.equal(run({papers:[historic,recent],fieldScopes:['digital']}).eligible,2);
assert.equal(run({papers:[previous('ordinary'),recent]}).eligible,0);
assert.equal(run({papers:[{...recent,key:'boundary',year:2022},recent]}).rows[0].recentWorks,2);
assert.equal(run({papers:[{...recent,key:'outside',year:2021},recent]}).eligible,0);
assert.equal(score([historic,recent]).classicPapers[0].evidenceUrl,evidence.url);
const group={activeYear:2024,kind:'company',url:'https://example.com/person',groupUrl:'https://example.com/group',role:'chief-scientist',roleUrl:'https://example.com/role',
  evidence:[{tags:['digital']},{tags:['digital']}]};
const teamRank=(g,items=papers,fields=[])=>{
  const team=new Map(authors);team.set('a',{...authors.get('a'),researchGroup:g});
  return run({papers:items,authors:team,fieldScopes:fields}).rows.find(r=>r.authorId==='a');
};
assert.equal(teamRank(group).institutionBonus,25);
assert.equal(teamRank({...group,kind:'lab'}).institutionBonus,5);
assert.equal(teamRank({...group,role:'professor',kind:'lab'}).rating,teamRank({...group,role:'assistant professor',kind:'lab'}).rating);
assert.equal(teamRank({...group,role:'researcher'}).institutionBonus,5);
assert.equal(teamRank({...group,activeYear:2022}).institutionBonus,0);
assert.equal(teamRank(group,papers,['analog']).institutionBonus,0);
assert.equal(teamRank(group,[recent]),undefined);
console.log('Verified recent-year boundary, career impact, corporate and academic roles, region, duplicates and per-field scoring.');

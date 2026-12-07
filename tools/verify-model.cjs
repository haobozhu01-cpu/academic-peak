// Contract and numeric regression for the bundled reference model.
const assert=require('node:assert/strict');
require('../rating-model.js');
const model=globalThis.PeakRatingModel;
assert.equal(typeof model.rank,'function');
assert.equal(typeof model.info?.version,'string');
const probe=model.rank({papers:[],authors:new Map(),region:'world',lastYear:2026,limit:100});
assert.ok(Array.isArray(probe.rows) && Number.isInteger(probe.eligible) && Number.isInteger(probe.totalWorks));
if (model.info.id!=='publication-whr' || model.info.version!=='0.1') {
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
console.log('Verified Elo module contract, year transition, tie ordering, geography and contribution modes.');

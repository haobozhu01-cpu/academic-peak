/** Compare authorship weights with a fixed window, corpus, geographic scope and eligibility threshold. */
const fs = require('node:fs');
const path = require('node:path');
const { gunzipSync } = require('node:zlib');
const root = path.resolve(__dirname, '..');
require(path.join(root, 'rating-model.js'));
const readJSON = file => JSON.parse(fs.readFileSync(file,'utf8'));
const manifest = readJSON(path.join(root,'data','manifest.json'));
const input = JSON.parse(gunzipSync(fs.readFileSync(path.join(root,manifest.ratingInput.path))));
const authors = new Map(input.people.map(person=>[person.id,person]));
const groupIds = ['overall',...Object.keys(manifest.curatedAxes),'dtco'];
console.log('As of',manifest.asOf,'· worldwide · model',PeakRatingModel.version);
const lines = groupIds.map(field=>{
  const papers = field==='overall' ? input.papers : input.papers.filter(paper=>paper.tags.includes(field));
  const context = {papers,authors,fieldScopes:field==='overall'?[]:[field],region:'world',lastYear:manifest.lastYear,limit:100};
  const results = ['full','sqrt','fractional'].map(credit=>PeakRatingModel.rank({...context,credit}));
  const [full, sqrt, fractional] = results;
  function shared(a,b) {
    const ids = new Set(a.rows.map(row=>row.authorId));
    return b.rows.filter(row=>ids.has(row.authorId)).length;
  }
  return {field,listLength:full.rows.length,eligible:full.eligible,
    fullAndSqrt:shared(full,sqrt),fullAndFractional:shared(full,fractional),
    sqrtAndFractional:shared(sqrt,fractional)};
});
console.table(lines);

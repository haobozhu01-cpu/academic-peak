/** Return only the current worldwide overall Top 100, using the actual website model. */
const fs = require('node:fs');
const path = require('node:path');
const { gunzipSync } = require('node:zlib');
const root = path.resolve(__dirname, '..');
require(path.join(root,'rating-model.js'));
const dataDir = process.argv[2] || path.join(root,'data');
const manifest = JSON.parse(fs.readFileSync(path.join(dataDir,'manifest.json'),'utf8'));
const data = JSON.parse(gunzipSync(fs.readFileSync(path.join(dataDir,path.basename(manifest.ratingInput.path)))));
const authors = new Map(data.people.map(person=>[person.id,person]));
const ranking = PeakRatingModel.rank({papers:data.papers,authors,region:'world',lastYear:manifest.lastYear,limit:100});
const names = JSON.parse(fs.readFileSync(path.join(dataDir,path.basename(manifest.authorNames.path)),'utf8')).names;
const candidates = ranking.rows.map(row=>({
  rank:row.rank,rating:row.rating,works:row.works,id:row.authorId,
  temporalRating:row.temporalRating,classicBonus:row.classicBonus,classicCount:row.classicCount,
  recentWorks:row.recentWorks,historicalHighCitedCount:row.historicalHighCitedCount,institutionBonus:row.institutionBonus,
  ...(row.researchGroup ? {researchGroup:row.researchGroup} : {}),
  name:row.name.replace(/\s+0\d{3}$/u,''),nameZh:names[row.authorId]?.nameZh || '',
  affiliation:row.affiliation,affiliationUrl:authors.get(row.authorId).affiliationUrl,
  titles:data.papers.filter(paper=>paper.authorIds.includes(row.authorId)).map(paper=>paper.title)
}));
process.stdout.write(JSON.stringify(candidates));

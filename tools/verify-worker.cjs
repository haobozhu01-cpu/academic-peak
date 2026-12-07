// Exercise snapshot changes and retries with the same messages the page sends.
'use strict';
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');
const { gzipSync } = require('node:zlib');

const root = path.resolve(__dirname, '..');
const base = 'https://example.org/academic-peak/';
const author = { id: 'a', name: 'Author', country: 'CN' };
const paper = key => ({ key, level: 'A', tags: ['digital'], year: 2026, title: key, authorIds: ['a'], authorCount: 1 });
const descriptor = (path, sha256, count) => ({ path, sha256, count, schemaVersion: 1 });
const manifest = {
  asOf: '2026-12-08', lastYear: 2026,
  ratingInput: descriptor('data/input.gz', 'input-1', 2),
  authorNames: descriptor('data/names.json', 'names-1', 1),
  scholarProfiles: descriptor('data/profiles.json', 'profiles-1', 0)
};
let papers = [paper('one'), paper('two')];
let name = '甲', failNextInput = false;
const requests = new Map(), replies = new Map();
async function fetchFixture(address) {
  const url = new URL(address, base);
  requests.set(url.href, (requests.get(url.href) || 0) + 1);
  if (url.pathname.endsWith('/manifest.json')) return Response.json(manifest);
  if (url.pathname.endsWith('/names.json')) return Response.json({names: {a: {nameZh: name, url: base}}});
  if (url.pathname.endsWith('/profiles.json')) return Response.json({profiles: {}});
  assert.ok(url.pathname.endsWith('/input.gz'), url.href);
  if (failNextInput) {
    failNextInput = false;
    return new Response(null, {status: 503});
  }
  const snapshot = { schemaVersion: 1, asOf: manifest.asOf, people: [author], papers };
  return new Response(gzipSync(JSON.stringify(snapshot)));
}

let scoreCalls = 0;
// Use a replaceable model fixture so this test only depends on the Worker contract.
const model = {
  info: {id: 'fixture', version: '1', title: 'Fixture'}, version: '1',
  rank({papers}) {
    scoreCalls++;
    return {eligible: 1, totalWorks: papers.length, rows: [
      {rank: 1, authorId: author.id, name: author.name, works: papers.length, rating: papers.length}
    ]};
  }
};
const worker = vm.createContext({
  URL, Response, Blob, DecompressionStream, fetch: fetchFixture,
  PeakRatingModel: model,
  self: {location: {href: base + 'rank-worker.js'}},
  postMessage(message) {
    if (message.kind !== 'progress') replies.set(message.id, message);
  },
  importScripts() {}
});
function readScript(file) {
  vm.runInContext(fs.readFileSync(path.resolve(root, file), 'utf8'), worker, {filename: file});
}
readScript('rank-worker.js');
async function calculate(id, options = {}) {
  await worker.self.onmessage({data: {id, region: 'world', field: 'overall', ...options}});
  const reply = replies.get(id);
  assert.ok(reply, 'Worker must deliver a result or error for request ' + id);
  return reply;
}

(async () => {
  const [first, concurrent] = await Promise.all([calculate(1), calculate(7, {region: 'cn'})]);
  assert.equal(first.kind, 'result', first.message);
  assert.equal(first.rows[0].works, 2);
  assert.equal(first.rows[0].nameZh, '甲');
  assert.equal(concurrent.rows[0].rating, first.rows[0].rating);
  assert.equal((await calculate(2, {field: 'digital'})).rows[0].rating, first.rows[0].rating);
  const callsBeforeRevisit = scoreCalls;
  assert.equal((await calculate(3)).rows[0].nameZh, '甲');
  assert.equal(scoreCalls, callsBeforeRevisit);
  const firstInput = base + 'data/input.gz?v=input-1';
  assert.equal(requests.get(firstInput), 1);
  assert.equal(requests.get(base + 'data/manifest.json'), 1);

  const callsBeforeRefresh = scoreCalls;
  assert.equal((await calculate(8, {refresh: true})).rows[0].works, 2);
  assert.equal(scoreCalls, callsBeforeRefresh + 1);
  assert.equal(requests.get(firstInput), 1);

  // A profile correction can arrive without any change to the papers.
  name = '乙';
  manifest.authorNames.sha256 = 'names-2';
  assert.equal((await calculate(4, {refresh: true})).rows[0].nameZh, '乙');
  assert.equal(requests.get(firstInput), 1);

  // A failed new snapshot must not poison the cache or return the old ranking.
  papers = [...papers, paper('three')];
  manifest.ratingInput = descriptor('data/input.gz', 'input-2', 3);
  failNextInput = true;
  assert.equal((await calculate(5, {refresh: true})).kind, 'error');
  const recovered = await calculate(6, {refresh: true});
  assert.equal(recovered.kind, 'result', recovered.message);
  assert.equal(recovered.rows[0].works, 3);
  assert.ok(recovered.rows[0].rating > first.rows[0].rating);
  const outdated = worker.self.onmessage({data: {id: 9, field: 'digital', region: 'world', supersede: true}});
  await calculate(10, {field: 'digital', region: 'cn', supersede: true});
  await outdated;
  assert.equal(replies.has(9), false);
  console.log('Verified Worker reuse, manual recalculation, updated sources, retries and rapid board switches.');
})().catch(error => { console.error(error); process.exitCode = 1; });

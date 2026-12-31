import assert from "node:assert/strict";
import { spawnSync } from "node:child_process";
import { gunzipSync } from "node:zlib";
import { Report } from "@apollo/usage-reporting-protobuf";

const { status, stdout, stderr } = spawnSync(process.argv[2], [], { timeout: 15000 });
assert.equal(status, 0, stderr.toString());
assert.match(stderr.toString(), /Post\.author .*parents=2 keys=2 unique=1 deduplicated=1 batches=1/);
assert.equal(stderr.toString().match(/graphql /g).length, 3);
const secrets = /Private|sensitive|secret|private-id|fixture-only|Ada|First|Second|invalid|POST_REMOVED/;
assert.doesNotMatch(stderr.toString(), secrets);
const counts = new Map();
let operations = 0;
let cached = 0;
for (let offset = 0; offset < stdout.length;) {
  const size = stdout.readUInt32LE(offset);
  offset += 4;
  assert.ok(size > 0 && size <= stdout.length - offset);
  const bytes = gunzipSync(stdout.subarray(offset, offset + size));
  offset += size;
  assert.doesNotMatch(bytes.toString(), secrets);
  const report = Report.decode(bytes);
  assert.equal(Report.verify(report), null);
  assert.equal(report.header.graphRef, "example@local");
  assert.equal(report.header.executableSchemaId, "example");
  operations += Number(report.operationCount);
  for (const [key, group] of Object.entries(report.tracesPerQuery)) {
    counts.set(key, (counts.get(key) ?? 0) + group.trace.length);
    for (const trace of group.trace) {
      assert.equal(trace.clientName, "local-demo");
      assert.ok(Number(trace.durationNs) > 0);
      assert.ok(trace.startTime && trace.endTime);
      if (key.startsWith("##")) {
        assert.equal(trace.root.error.length, 1);
        continue;
      }
      if (key === "# -\n{broken}") {
        assert.equal(trace.root.child[0].error[0].message, "Field error");
        continue;
      }
      const [posts] = trace.root.child;
      assert.deepEqual(group.referencedFieldsByType.Post.fieldNames, ["title", "author"]);
      if (!posts) {
        cached++;
        continue;
      }
      assert.equal(posts.parentType, "Query");
      assert.equal(posts.responseName, "posts");
      assert.deepEqual(posts.child.map(n => n.responseName), ["title", "author"]);
      for (const field of posts.child) {
        assert.ok(Number(field.startTime) <= Number(field.endTime));
        assert.ok(Number(field.endTime) <= Number(trace.durationNs));
      }
    }
  }
}
assert.equal(operations, 3);
assert.equal(cached, 1);
assert.deepEqual(Object.fromEntries(counts), {
  "# -\n{posts{author title}}": 2,
  "## GraphQLValidationFailure\n": 1,
  "## GraphQLParseFailure\n": 1,
  "# -\n{broken}": 1,
});
console.log("Apollo decoded five sanitized traces; shared loader counts and independent sampling passed");

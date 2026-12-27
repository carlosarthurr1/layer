const assert = require("node:assert/strict");
const csv = require(process.argv[2]);
const members = JSON.parse(process.env.LAYER_MEMBERS);

assert.equal(csv.toCsv(["email"], [{ email: "=1+2" }]), "email\n'=1+2\n");
assert.deepEqual(csv.parseCsv('x,y\n"a,b","c""d"'), [
  ["x", "y"],
  ["a,b", 'c"d'],
]);
const examples = [
  ["", []],
  ["email,name\r\n", []],
  ["bad column\nno address", []],
  [
    '\uFEFFFull Name;Email Address\r\n"Smith, A"; A@X.io \r\nB;a@x.io\r\n;\r\n ;b@x.io',
    [
      { email: "A@X.io", name: "Smith, A" },
      { email: "a@x.io", name: "B" },
      { email: "b@x.io", name: undefined },
    ],
  ],
  [
    "a@b.co\nb@b.co\nA@B.co",
    ["a@b.co", "b@b.co", "A@B.co"].map((email) => ({ email, name: undefined })),
  ],
];
for (let n = 1; n <= 64; n++) {
  const rows = Array.from({ length: n }, (_, i) => ({
    email: (i % 2 ? "u" : "U") + (i % 13) + "@test.net",
    name: i % 3 ? 'A, "B"\n' + i : undefined,
  }));
  examples.push([csv.toCsv(["name", "email"], rows), rows]);
}
for (const [input, rows] of examples) {
  const first = new Map();
  for (const row of rows) {
    const key = row.email.toLowerCase();
    if (!first.has(key)) first.set(key, row);
  }
  if (members.includes("dedupe"))
    assert.deepEqual(csv.uniqueContacts(input), [...first.values()]);
  if (members.includes("summary"))
    assert.deepEqual(csv.contactSummary(input), {
      total: rows.length,
      unique: first.size,
      duplicates: rows.length - first.size,
      named: rows.filter((r) => r.name).length,
    });
}

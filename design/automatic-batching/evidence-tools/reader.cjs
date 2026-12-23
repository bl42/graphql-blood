// Build an offline edition of the four source documents, including linked evidence.
const fs = require("node:fs");
const path = require("node:path");
const md = require("markdown-it")({ html: false });
const root = path.resolve(__dirname, "..");
const read = name => fs.readFileSync(path.join(root, name), "utf8");
const esc = md.utils.escapeHtml;
const slug = name => name.toLowerCase().replace(/[^\w -]/g, "").replace(/ /g, "-");
const chapters = [
  ["README.md", "design", "API design"],
  ["contract.md", "behavior", "Behavior"],
  ["compiler.md", "compiler", "Compiler"],
  ["evidence.md", "evidence", "Experiments"],
];
const sources = new Map();
const addSource = name => {
  if (name.startsWith(".") || path.isAbsolute(name) || name.split("/").includes("..")) throw Error(name);
  if (!sources.has(name)) sources.set(name, read(name));
  return `data-source="${esc(name)}" href="${esc(name)}"`;
};
const track = name => {
  const first = read(name).split("\n")[0];
  const [_, n, calls, answer] = first.match(/^checks=(\d+) groups=(\S+) (.*)$/);
  const {data,errors} = JSON.parse(answer);
  return { n, calls: calls.split("|"), data, errors, name };
};
const direct = track("first-query/matched.log");
const grouped = track("first-query/one.log");
if (JSON.stringify(direct.data) !== JSON.stringify(grouped.data) ||
    JSON.stringify(direct.errors) !== JSON.stringify(grouped.errors) ||
    direct.n !== grouped.n || grouped.calls.length !== 1) throw Error("Trace changed");
const summary = (trace, label) => `<a ${addSource(trace.name)}><span>${label}</span><b>${trace.calls.length} ${trace.calls.length === 1 ? "call" : "calls"}</b>
  <code>${trace.calls.map(keys => `[${esc(keys)}]`).join(" ")}</code></a>`;
const trace = `<figure class="trace">
<figcaption><strong>Author lookups</strong><span>Same ${grouped.n} checks · same ${grouped.errors.length} errors</span></figcaption>
${summary(direct, "Singleton")}${summary(grouped, "Grouped")}
</figure>`;
const originalLink = md.renderer.rules.link_open;
md.renderer.rules.link_open = (tokens,i,options,env,self) => {
  const token = tokens[i], href = token.attrGet("href");
  if (href.startsWith("https://")) {
    token.attrSet("target", "_blank");
    token.attrSet("rel", "noopener noreferrer");
  } else if (href.startsWith("../")) {
    return `<a ${addSource(href.slice(3))}>`;
  } else {
    const [file, anchor] = href.split("#");
    const id = file ? chapters.find(c => c[0] === file)[1] : env.id;
    token.attrSet("href", `#${id}${anchor ? "-"+anchor : ""}`);
  }
  return originalLink ? originalLink(tokens,i,options,env,self) : self.renderToken(tokens,i,options);
};
function highlight(text) {
  const pattern = /\/\/[^\n]*|"(?:[^"\\]|\\.)*"|@\w+(?:\.\w+)*|\b(?:return|for|in|fail|fails|priv|pub|needs|fn|service|layer|struct|move|let|match|if|else|try|catch|enum|provide|defer|errdefer|impl|true|false)\b|\b[A-Z]\w*\b|\b\d+\b|\b[a-z_]\w*(?=\()/g;
  const spans = [];
  let last = 0;
  for (const m of text.matchAll(pattern)) {
    const t = m[0];
    const color = t.startsWith("//") ? "dim" : /^["@\d]/.test(t) ? "literal" :
      /^[A-Z]/.test(t) ? "type" : text[m.index+t.length] === "(" ? "fn" : "kw";
    spans.push(esc(text.slice(last, m.index)), `<span class="${color}">${esc(t)}</span>`);
    last = m.index+t.length;
  }
  return spans.join("")+esc(text.slice(last));
}
md.renderer.rules.fence = (tokens, i) => {
  const {info,content} = tokens[i];
  const code = content.trimEnd();
  const language = {blood:"Blood",text:"Trace",graphql:"GraphQL",sh:"Shell"}[info] || "Text";
  return `<div class="sample"><div class="label"><span>${language}</span>
    <button class="copy" type="button" aria-label="Copy ${language} example">Copy</button></div>
    <pre tabindex="0"><code>${info === "blood" ? highlight(code) : esc(code)}</code></pre></div>`;
};
md.renderer.rules.table_open = () => '<div class="table" tabindex="0"><table>';
md.renderer.rules.table_close = () => '</table></div>';
function render([file,id,label], index) {
  const markdown = read("proposal/"+file);
  // The sidebar replaces the Markdown cross-chapter navigation.
  const body = markdown.replace(/^(# [^\n]+)\n\n[^\n]+\n\n/, "$1\n\n");
  const tokens = md.parse(body, {});
  const toc = [];
  const position = String(index+1).padStart(2,"0");
  for (let i=0; i<tokens.length; i++) {
    const t = tokens[i];
    if (t.type !== "heading_open") continue;
    const title = tokens[i+1].content;
    const anchor = t.tag==="h1" ? id : id+"-"+slug(title);
    t.attrSet("id",anchor);
    t.attrSet("tabindex","-1");
    if (t.tag !== "h1") toc.push(`<a class="${t.tag}" href="#${anchor}">${esc(title)}</a>`);
  }
  let html = md.renderer.render(tokens,md.options,{id});
  if (id === "design") html = html.replace(/(<p>For five posts [\s\S]*?<\/p>)/, "$1"+trace);
  const next = chapters[index+1];
  return {
    nav:`<div class="chapter"><a class="chapter-link" href="#${id}"><span>${position}</span>${label}</a>
      <div class="topics">${toc.join("")}</div></div>`,
    html:`<article aria-labelledby="${id}"><div class="kicker">${position} &nbsp;/&nbsp; ${label}</div>
      ${html}<footer><a href="#design">↑ Back to top</a>${next ? `<a href="#${next[1]}">Next: ${next[2]} →</a>` :
         `<a ${addSource("README.md")}>Reproduce the experiments ↗</a>`}</footer></article>`,
  };
}
const result = chapters.map(render);
const shell = `<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<meta name="color-scheme" content="dark light">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'">
<title>Automatic batching · GraphQL for Blood</title>
<style>${read("evidence-tools/reader.css")}</style>
</head><body>
<a class="skip" href="#design">Skip to content</a>
<header><div class="bar">
  <a class="brand" href="#design" aria-label="GraphQL for Blood, start">
    <svg width="36" height="30" viewBox="0 0 36 30" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8">
      <path d="M4 4h6c6 0 6 11 12 11h10M4 15h28M4 26h6c6 0 6-11 12-11"/><g fill="currentColor" stroke="none">
        <circle cx="4" cy="4" r="3"/><circle cx="4" cy="15" r="3"/><circle cx="4" cy="26" r="3"/><circle cx="31" cy="15" r="4"/></g>
    </svg>graphql<span>/</span>blood</a>
  <span class="issue">Design proposal &nbsp; / &nbsp; 23 Dec 2026</span>
  <button id="menu" aria-controls="contents" aria-expanded="false">Contents</button>
  <button id="find" aria-haspopup="dialog" aria-label="Search chapters and files"><svg width="16" height="16" viewBox="0 0 18 18" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><circle cx="7" cy="7" r="5"/><path d="m11 11 5 5"/></svg><span>Search</span><kbd>/</kbd></button>
  <button id="theme" aria-label="Switch color theme" title="Switch color theme"><svg aria-hidden="true" width="19" height="19" viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="10" cy="10" r="8"/><path d="M10 2v16a8 8 0 0 0 0-16" fill="currentColor"/></svg></button>
</div><div id="progress"></div></header>
<div class="spread">
  <nav aria-label="Contents" id="contents">${result.map(c=>c.nav).join("")}
    <div class="more"><a ${addSource("README.md")}>Reproduce results</a>
    <a href="https://github.com/bl42/graphql-blood/tree/3f7022eecf0e6ba0eb1121feed3fcdf51159b11e" target="_blank" rel="noopener noreferrer">Public revision ↗</a></div>
  </nav>
  <main>${result.map(c=>c.html).join("")}</main>
</div>
<dialog id="source" aria-labelledby="filename"><div class="bar"><strong id="filename"></strong>
  <button id="wrap" type="button" aria-pressed="false" aria-controls="source-code">Wrap lines</button>
  <button class="copy" type="button" aria-label="Copy entire file">Copy</button>
  <button class="close" type="button" autofocus>Close</button></div>
  <pre tabindex="0" id="source-code"><code></code></pre></dialog>
<dialog id="search" aria-label="Search chapters and files"><div class="bar">
  <input type="search" id="query" placeholder="Find a topic or file…" aria-label="Topic or file" autocomplete="off" autofocus>
  <button type="button" class="close">Close</button></div>
  <div class="hits"></div></dialog>
<div role="status" id="notice"></div>
<script type="application/json" id="files">${JSON.stringify(Object.fromEntries(sources)).replace(/</g,"\\u003c")}</script>
<script>${read("evidence-tools/reader.js")}</script>
</body></html>
`;
const ids = [...shell.matchAll(/ id="([^"]+)"/g)].map(m=>m[1]);
const links = [...shell.matchAll(/href="#([^"]+)"/g)].map(m=>m[1]);
if (new Set(ids).size !== ids.length || links.some(x=>!ids.includes(x)) || !shell.includes('<figure class="trace">')) {
  throw Error("Duplicate heading, missing destination or missing trace");
}
if (process.argv.includes("--check")) {
  if (read("index.html") !== shell) throw Error("Reader differs from its sources");
} else {
  fs.writeFileSync(path.join(root,"index.html"),shell);
}
console.log(`Offline reader: ${chapters.length} chapters, ${sources.size} embedded files, ${links.length} internal links.`);

(() => {
  "use strict";
  const $ = s => document.querySelector(s);
  const all = s => [...document.querySelectorAll(s)];
  const files = JSON.parse($("#files").textContent);
  const search = $("#search");
  const source = $("#source");
  const menu = $("#menu");
  const input = $("#query");
  const headings = all("article :is(h1,h2,h3)");
  const links = new Map(all("nav a[href^='#']").map(a => [a.hash.slice(1), a]));
  for (const table of all("article table")) {
    const labels = [...table.tHead.rows[0].cells].map(h=>h.textContent);
    for (const row of table.tBodies[0].rows) {
      for (const cell of row.cells) cell.dataset.label = labels[cell.cellIndex];
    }
    table.parentElement.classList.add("responsive");
  }
  const narrow = matchMedia("(max-width: 880px)");
  const isOpen = () => menu.getAttribute("aria-expanded") === "true";
  const toggleMenu = open => {
    menu.setAttribute("aria-expanded",String(open));
    document.body.classList.toggle("navigating", open);
  };
  menu.onclick = () => toggleMenu(!isOpen());
  narrow.addEventListener("change", () => toggleMenu(false));
  $("#theme").onclick = () => {
    document.documentElement.classList.toggle("light");
  };
  let active, scheduled = false;
  function updateView() {
    scheduled = false;
    const height = document.documentElement.scrollHeight - innerHeight;
    $("#progress").style.transform = `scaleX(${height ? Math.min(1, Math.max(0, scrollY/height)) : 1})`;
    const target = (scrollY >= height - 2 ? headings.at(-1) :
      headings.filter(h => h.getBoundingClientRect().top <= 120).at(-1)) || headings[0];
    if (target === active) return;
    active = target;
    const link = links.get(active.id);
    for (const section of all(".chapter")) section.classList.toggle("active",section.contains(link));
    for (const a of links.values()) a.removeAttribute("aria-current");
    link.setAttribute("aria-current","location");
    if (!narrow.matches) {
      const nav = $("#contents"), box = nav.getBoundingClientRect(), row = link.getBoundingClientRect();
      if (row.bottom > box.bottom || row.top < box.top) nav.scrollTop += row.top - box.top - box.height*.35;
    }
  }
  function schedule() {
    if (!scheduled) requestAnimationFrame(updateView);
    scheduled = true;
  }
  window.addEventListener("scroll", schedule, {passive:true});
  window.addEventListener("resize", schedule);
  window.addEventListener("pageshow", schedule);
  const wrap = $("#wrap");
  function setWrap(on) {
    wrap.setAttribute("aria-pressed",String(on));
    $("#source-code").classList.toggle("wrapped",on);
  }
  wrap.onclick = () => setWrap(wrap.getAttribute("aria-pressed") !== "true");
  function showSource(name) {
    if (!Object.hasOwn(files,name)) return;
    $("#filename").textContent = name;
    const block = $("#source code");
    block.textContent = files[name];
    setWrap(narrow.matches || /\.(md|log|tsv|out|mem|screen)$/.test(name));
    source.showModal();
    $("#source pre").scrollTo(0,0);
  }
  const entries = headings.map(h => {
    const text = [];
    for (let item=h.nextElementSibling; item && !item.matches("h1,h2,h3,footer"); item=item.nextElementSibling) {
      text.push(item.textContent);
    }
    return {title:h.textContent, id:h.id, chapter:h.closest("article").querySelector(".kicker").textContent,
      body:text.join(" ").toLowerCase().replace(/\s+/g," ")};
  });
  const fileList = Object.keys(files).sort().map(title => ({title,chapter:"File",source:true,body:""}));
  function showHits() {
    const term = input.value.trim().toLowerCase();
    const container = $(".hits");
    container.replaceChildren();
    const choices = term ? [...entries,...fileList].filter(e=>e.title.toLowerCase().includes(term))
      .concat(entries.filter(e=>!e.title.toLowerCase().includes(term) && e.body.includes(term))) : entries;
    if (!choices.length) container.textContent = "No matching chapter or file.";
    for (const entry of choices) {
      const link = document.createElement("a");
      link.href = entry.source ? entry.title : "#"+entry.id;
      if (entry.source) link.dataset.source = entry.title;
      const meta = document.createElement("small");
      meta.textContent = entry.chapter;
      link.append(meta,entry.title);
      container.append(link);
    }
    container.scrollTop = 0;
  }
  function openSearch() {
    toggleMenu(false);
    input.value = "";
    showHits();
    search.showModal();
    input.focus();
  }
  $("#find").onclick = openSearch;
  input.oninput = showHits;
  input.onkeydown = e => {
    if (e.isComposing) return;
    if (e.key === "Escape") { e.preventDefault(); search.close(); }
    if (e.key === "Enter") { e.preventDefault(); $(".hits a")?.click(); }
    if (e.key === "ArrowDown") { e.preventDefault(); $(".hits a")?.focus(); }
  };
  search.addEventListener("keydown",e => {
    if (!e.target.matches(".hits a")) return;
    if (e.key === "ArrowUp") { e.preventDefault(); (e.target.previousElementSibling || input).focus(); }
    if (e.key === "ArrowDown") { e.preventDefault(); e.target.nextElementSibling?.focus(); }
  });
  document.addEventListener("keydown",e => {
    if (source.open || search.open || e.metaKey || e.ctrlKey || e.altKey) return;
    if (e.key === "/") { e.preventDefault(); openSearch(); }
    if (e.key === "Escape" && isOpen()) { toggleMenu(false); menu.focus(); }
  });
  for (const dialog of [source,search]) {
    dialog.querySelector(".close").onclick = () => dialog.close();
    dialog.addEventListener("click", e => { if (e.target === dialog) dialog.close(); });
  }
  document.addEventListener("click",e => {
    if (isOpen() && !e.target.closest("#contents,#menu")) toggleMenu(false);
    const a = e.target.closest("a");
    if (!a || e.metaKey || e.ctrlKey || e.altKey || e.shiftKey) return;
    if (search.open) search.close();
    if (isOpen()) { toggleMenu(false); menu.focus({preventScroll:true}); }
    if (a.dataset.source && Object.hasOwn(files,a.dataset.source)) {
      e.preventDefault();
      showSource(a.dataset.source);
    }
  });
  for (const btn of all(".copy")) {
    btn.onclick = async () => {
      const code = btn.closest(".sample,dialog").querySelector("code");
      let status;
      try {
        await navigator.clipboard.writeText(code.textContent);
        status = "Copied";
      } catch {
        const range = document.createRange();
        range.selectNodeContents(code);
        const selection = getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        status = "Selected";
      }
      btn.textContent = status;
      $("#notice").textContent = status === "Copied" ? "Copied to clipboard" : "Selected text. Use the copy shortcut.";
      setTimeout(() => { btn.textContent = "Copy"; $("#notice").textContent = ""; },1800);
    };
  }
  updateView();
})();

// Read only public episode links beside the current Bilibili episode. No subtitle, cover,
// query parameter, player state blob, cookie, or guessed episode ID goes into storage.
(function(root) {
  "use strict";
  const pathPattern = /^\/bangumi\/play\/ep[1-9]\d{0,15}$/;
  const rowSelector = ".ep-item,[class*='numberListItem'],[class*='epListItem'],[class*='EpisodeItem']";
  const ignore = "#sl-overlay-root,[hidden],[aria-hidden=true],.rec-list,.recommend-list-v1,"+
    "bili-comments,.reply-list,.comment-list,[class*='recommendList'],[class*='RelatedVideo']";

  function pathOf(raw) {
    if (typeof raw !== "string" || raw.length > 2048 ||
        !/^(?:https:\/\/www\.bilibili\.com|\/\/www\.bilibili\.com)?\/bangumi\/play\/ep[1-9]\d{0,15}\/?(?:[?#].*)?$/.test(raw)) return "";
    return new URL(raw,"https://www.bilibili.com").pathname.replace(/\/$/,"");
  }
  function excluded(text) {
    return /预告|預告|先导|花絮|回顾|特别|特別|番外|特典|总集|總集|合集|片段|剪辑|混剪|彩蛋|未上线|未开播|敬请期待|即将|试看|(?:^|[^a-z])(?:sp|ova|oad|pv|op|ed|trailer)(?![a-z])/iu.test(text) ||
      /\d\s*(?:[话話集]\s*)?(?:[-~～—–至到、/]|[.])\s*\d/u.test(text);
  }
  function numberOf(raw) {
    if (typeof raw !== "string" || raw.length > 256) return 0;
    const text = raw.normalize("NFKC").trim();
    if (excluded(text)) return 0;
    const match = /^(?:第\s*|ep(?:isode)?[. ]*)?0*([1-9]\d{0,3})(?:\s*[话話集]|$|[\s:、.｜|])/iu.exec(text);
    if (!match || /(?:第\s*\d+\s*[话話集]|\bep\s*\d+)/iu.test(text.slice(match[0].length))) return 0;
    return +match[1];
  }

  function read(item) {
    const link = item.matches("a[href]") ? item : item.querySelector("a[href]") || item.closest("a[href]");
    if (!link || item.closest(ignore) || link.closest(ignore) ||
        item.closest("[aria-disabled=true]") || link.closest("[aria-disabled=true]")) return null;
    // A preview/special badge may be a sibling of the numeric label.
    const wrapper = link.contains(item) ? link : item;
    if (wrapper.textContent.length > 512 || excluded(wrapper.textContent.normalize("NFKC")) ||
        wrapper.querySelectorAll("a[href]").length > 1) return null;
    const path = pathOf(link.getAttribute("href"));
    const label = item.querySelector(".ep-title,[class*='epTitle'],[class*='numberItem'],[class*='epNumber']");
    const names = [label?.textContent,item.getAttribute("title"),link.getAttribute("title"),link.getAttribute("aria-label")];
    if (!label && !names.some(Boolean)) names.push(item.textContent);
    const values = names.filter(s=>s?.trim()).map(numberOf);
    if (!path || !values.length || !values[0] || new Set(values).size !== 1) return null;
    return {group:wrapper.parentElement,path,number:values[0]};
  }
  function nextLink(doc,work) {
    if (!work || !pathPattern.test(work.path) || !Number.isInteger(work.number) ||
        work.number < 1 || work.number >= (work.total || 9999)) return null;
    const targets = doc.querySelectorAll(rowSelector);
    if (!targets.length || targets.length > 1000) return null;
    const groups = new Map(), candidates = new Set(), otherPaths = new Set(), number = work.number+1;
    for (const item of targets) {
      const entry = read(item);
      if (!entry?.group) continue;
      if (!groups.has(entry.group)) groups.set(entry.group,[]);
      groups.get(entry.group).push(entry);
    }
    for (const entries of groups.values()) {
      if (!entries.some(e=>e.number === work.number && e.path === work.path)) continue;
      for (const e of entries) {
        if ((e.number === work.number) !== (e.path === work.path)) return null;
        (e.number === number ? candidates : otherPaths).add(e.path);
      }
    }
    if (candidates.size !== 1) return null;
    const path = candidates.values().next().value;
    return otherPaths.has(path) ? null : {number,path};
  }
  const api = {pathOf,numberOf,nextLink};
  root.EpisodeNav = api;
  if (typeof module !== "undefined" && module.exports) module.exports = api;
})(globalThis);

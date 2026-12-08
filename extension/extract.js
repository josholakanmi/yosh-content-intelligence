// Runs in the one tab the user selected, only when the assistant asks to inspect it.
// It reads; it never clicks, scrolls, types or sends anything to the site.
// The value of the last expression is the capture returned to the extension.
(() => {
  const MAX_TEXT = 2000;
  const clip = (s, n = MAX_TEXT) => (s == null ? null : String(s).slice(0, n));
  const norm = (s) => (s || "").replace(/\s+/g, " ").trim();
  const visible = (el) => {
    try {
      return el.checkVisibility({ checkOpacity: true, checkVisibilityCSS: true });
    } catch (e) {
      return !!(el.offsetParent || el.getClientRects().length);
    }
  };
  const textOf = (sel, root = document) => {
    const el = root.querySelector(sel);
    return el ? clip(norm(el.innerText || el.textContent)) : null;
  };
  const allTexts = (sel, limit = 10) =>
    Array.from(document.querySelectorAll(sel))
      .filter(visible)
      .slice(0, limit)
      .map((el) => clip(norm(el.innerText), 5000));

  // Meta tags (Open Graph, Twitter, description).
  const meta = {};
  for (const el of document.querySelectorAll("meta[property], meta[name]")) {
    const key = el.getAttribute("property") || el.getAttribute("name");
    if (key && !(key in meta) && Object.keys(meta).length < 200) {
      meta[key] = clip(el.getAttribute("content"));
    }
  }

  // JSON-LD blocks.
  const jsonld = [];
  for (const el of document.querySelectorAll('script[type="application/ld+json"]')) {
    if (jsonld.length >= 10 || (el.textContent || "").length > 200000) continue;
    try { jsonld.push(JSON.parse(el.textContent)); } catch (e) { /* ignore */ }
  }

  // Microdata (itemscope / itemprop), top-level items only, nested items kept nested.
  let propBudget = 400;
  const readItem = (scope) => {
    const item = { type: scope.getAttribute("itemtype") || "", props: {} };
    for (const el of scope.querySelectorAll("[itemprop]")) {
      if (propBudget-- <= 0) break;
      const owner = el.parentElement && el.parentElement.closest("[itemscope]");
      if (owner !== scope) continue;
      const name = el.getAttribute("itemprop");
      const value = el.hasAttribute("itemscope") ? readItem(el)
        : clip(el.getAttribute("content") ?? el.getAttribute("href") ??
               el.getAttribute("datetime") ?? norm(el.textContent));
      (item.props[name] = item.props[name] || []).push(value);
    }
    return item;
  };
  const microdata = Array.from(document.querySelectorAll("[itemscope]"))
    .filter((el) => !(el.parentElement && el.parentElement.closest("[itemscope]")))
    .slice(0, 20)
    .map(readItem);

  // Short visible texts that contain a number, and number-bearing aria-labels.
  const root = document.querySelector('main, [role="main"]') || document.body;
  const seen = new Set();
  const visibleTexts = [];
  const add = (text, via) => {
    const t = clip(norm(text), 120);
    if (!t || seen.has(via + t) || visibleTexts.length >= 400) return;
    seen.add(via + t);
    visibleTexts.push({ text: t, via });
  };
  let scanned = 0;
  for (const el of root.querySelectorAll("*")) {
    if (++scanned > 40000) break;
    if (el.childElementCount > 6) continue;
    const raw = el.textContent || "";
    if (raw.length > 80 || !/\d|^\s*No\s/i.test(raw)) {
      const label = el.getAttribute("aria-label");
      if (label && /\d/.test(label) && label.length <= 160 && visible(el)) add(label, "aria-label");
      continue;
    }
    if (!visible(el)) continue;
    add(el.innerText, "text");
    const label = el.getAttribute("aria-label");
    if (label && /\d/.test(label) && label.length <= 160) add(label, "aria-label");
  }

  const times = Array.from(root.querySelectorAll("time[datetime]"))
    .filter(visible).slice(0, 20)
    .map((el) => ({ datetime: clip(el.getAttribute("datetime"), 40),
                    text: clip(norm(el.innerText), 100) }));

  // Platform-specific readings.
  const host = location.hostname;
  const platform = {};
  if (/(^|\.)youtube\.com$/.test(host)) {
    const info = textOf("ytd-watch-metadata #info-container #info, #info-container #info");
    platform.views_text = info;
    if (info) {
      const m = info.match(/views?\s+(.*)$/i);
      platform.date_text = m ? clip(m[1], 100) : null;
    }
    const like = document.querySelector(
      "ytd-watch-metadata like-button-view-model button, ytd-watch-metadata #segmented-like-button button");
    if (like) {
      platform.like_label = clip(like.getAttribute("aria-label"), 200);
      platform.like_text = clip(norm(like.innerText), 40);
    }
    platform.comments_text =
      textOf("ytd-comments-header-renderer #count") ||
      textOf("ytd-comments ytd-message-renderer, #comments #message");
    // The full description is in #expanded only after "…more" is clicked; until then
    // only a snippet is shown.
    const expanded = document.querySelector(
      "ytd-watch-metadata #description-inline-expander #expanded yt-attributed-string");
    platform.description_expanded = expanded ? clip(expanded.textContent.trim(), 6000) : null;
    const snippet = document.querySelector("ytd-watch-metadata #description-inline-expander #snippet-text");
    platform.description_snippet = snippet ? clip(snippet.textContent.trim(), 6000) : null;
    const ellipsis = document.querySelector("ytd-watch-metadata #description-inline-expander #ellipsis");
    platform.description_collapsed = !!(ellipsis && visible(ellipsis));
    const channel = document.querySelector("ytd-watch-metadata ytd-channel-name a");
    if (channel) {
      platform.channel_name = clip(norm(channel.textContent), 200);
      platform.channel_href = clip(channel.getAttribute("href"), 300);
    }
    // Shorts: the visible action bar(s) beside the player. Labels such as "like this video
    // along with 599 thousand other people" and "View 13,260 comments".
    if (location.pathname.startsWith("/shorts/")) {
      const bars = Array.from(document.querySelectorAll("reel-action-bar-view-model")).filter(visible);
      const labels = (bar) => Array.from(bar.querySelectorAll("button[aria-label]"), (b) => b.getAttribute("aria-label"));
      platform.shorts_like_labels = bars.map((b) => labels(b).find((l) => /like this video/i.test(l)) || null);
      platform.shorts_comment_labels = bars.map((b) => labels(b).find((l) => /comments?\b/i.test(l)) || null);
    }
  } else if (/(^|\.)tiktok\.com$/.test(host)) {
    const e2e = {};
    for (const key of ["like-count", "comment-count", "share-count", "undefined-count",
                       "browse-video-desc", "video-desc", "browse-username",
                       "browser-nickname", "video-author-uniqueid"]) {
      e2e[key] = allTexts(`[data-e2e="${key}"]`);
    }
    platform.e2e = e2e;
    const data = document.getElementById("__UNIVERSAL_DATA_FOR_REHYDRATION__");
    if (data) {
      try {
        const it = JSON.parse(data.textContent).__DEFAULT_SCOPE__?.["webapp.video-detail"]
          ?.itemInfo?.itemStruct;
        if (it) {
          platform.item = {
            id: String(it.id),
            desc: clip(it.desc, 6000),
            createTime: it.createTime,
            author: it.author ? { uniqueId: clip(it.author.uniqueId, 100),
                                  nickname: clip(it.author.nickname, 200) } : null,
            stats: it.stats || null,
            statsV2: it.statsV2 || null,
            challenges: (it.challenges || []).slice(0, 60)
              .map((c) => ({ title: clip(c.title, 100) })),
          };
        }
      } catch (e) { /* ignore */ }
    }
  } else if (/(^|\.)instagram\.com$/.test(host)) {
    platform.caption = textOf("main h1");
    const a = root.querySelector('header a[href^="/"]:not([href*="/explore/"])');
    platform.author = a ? clip(norm(a.innerText), 100) || null : null;
    // Profile grid: each tile's link, the numbers on it, and the icon labels beside them
    // (Instagram labels the play icon "View count icon").
    const grid = [];
    const tiles = new Set();
    for (const link of root.querySelectorAll('a[href*="/reel/"], a[href*="/p/"]')) {
      const href = link.getAttribute("href");
      if (!/\/(reel|p)\/[\w-]+/.test(href || "") || tiles.has(href) || grid.length >= 60) continue;
      tiles.add(href);
      const texts = [];
      for (const el of link.querySelectorAll("*")) {
        const t = norm(el.textContent);
        if (el.childElementCount === 0 && t.length <= 20 && /\d/.test(t) && visible(el)) texts.push(t);
      }
      const labels = [link.getAttribute("aria-label"),
        ...Array.from(link.querySelectorAll("[aria-label]"), (e) => e.getAttribute("aria-label")),
        ...Array.from(link.querySelectorAll("svg title"), (e) => e.textContent)]
        .filter(Boolean).map((s) => clip(norm(s), 60)).slice(0, 8);
      grid.push({ href: clip(href, 300), texts: texts.slice(0, 4), labels });
    }
    platform.grid = grid;
  }

  return {
    capture_version: 1,
    url: location.href,
    title: clip(document.title, 300),
    captured_at: new Date().toISOString(),
    meta, jsonld, microdata,
    visible: visibleTexts,
    times, platform,
  };
})();

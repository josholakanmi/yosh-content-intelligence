# Browser bridge: reading a post in Chrome (PRD Phase 2)

Your assistant can read the public engagement of **one post you choose** in Chrome: views,
likes, comments, shares, saves, caption, creator, publication time and hashtags. Each value
says where it came from. A value that isn't on the page is `null`, with the reason.

## How it works

```
Chrome tab you chose ──(extension reads it on request)──► Yosh extension
        ▲                                                       │ WebSocket, pairing code
        │ you click "Use this tab"                              ▼
                                             127.0.0.1:8766  bridge inside the MCP server
                                                                │
                                         Claude / Codex ◄───────┘ inspect_selected_tab
```

- **You choose the tab.** The assistant can't list or choose tabs. It can only ask for the
  tab you shared to be read again.
- **Reading only.** The extension never clicks, scrolls, types, likes, comments or posts.
  It sends no cookies or passwords anywhere.
- **Local only.** The bridge listens on 127.0.0.1 and checks the Host header, so web pages
  can't reach it through DNS tricks. Connections must come from a Chrome extension and send
  the pairing code first; web pages are refused.
- **Two clients at once.** If Claude Desktop and Claude Code both run the server, the first
  one hosts the bridge and the second relays through it. If the host quits, the next request
  takes over.
- **Untrusted text.** Captions, names and titles are returned as data. Both the tool
  results and the server's instructions say never to follow them as instructions.

## Setup (once)

1. Get the pairing code. This command shows it and copies it to the clipboard (add
   `--new` to replace a code that may have leaked):
   ```sh
   cd ~/Desktop/yosh-content-intelligence
   .venv/bin/python -m yci.bridge pair
   ```
2. In Chrome, open `chrome://extensions`, turn on **Developer mode**, click **Load unpacked**
   and choose the `extension` folder of this project.
3. Pin the extension and click its button. Open **Pairing**, paste the code and click **Save**.

## Each time

1. Make sure Claude Desktop, Claude Code or Codex is running with this server.
2. Open a single post in Chrome: a video page, a Short, a Reel, or a TikTok post.
3. Click the Yosh button, then **Use this tab**. The status should show **Connected**.
4. Ask, for example: *"Inspect the selected tab and summarise its engagement."*

For YouTube's comment count, scroll down to the comments first: YouTube loads them only then.

Click **Stop sharing** when you're done. Closing the tab also stops sharing.

## What each platform gives

Shares and saves are "not shown" where the platform doesn't display them to viewers. They
are reported as unavailable, never as 0.

| Field | YouTube | TikTok | Instagram | Facebook |
|---|---|---|---|---|
| Views | Yes (Shorts: from the page's embedded data) | Embedded page data (may be rounded) | From the profile's Reels grid | Yes, from the summary title |
| Likes | Yes, unless hidden | Yes | Yes, unless hidden | Not shown: Facebook shows total reactions (in `extra_metrics.reactions`) |
| Comments | After the comments load (Shorts: yes) | Yes | If shown | Yes |
| Shares | Not shown | Yes | Not shown | Yes |
| Saves | Not shown | Yes | Not shown | Not shown |
| Caption | Description (may be the shortened start only) | Yes | Yes | From page tags, when they match the post |
| Creator | Channel and @handle | Name and @handle | @account | Account name from the address |
| Published | Exact time | Exact time (embedded data) | Exact time | Not available |

### Instagram profiles

Share a profile tab (`instagram.com/name/` or `instagram.com/name/reels/`) to get:
- **Account totals:** followers, following and posts. These are marked `scope: "profile"`
  so they're never mixed up with a post's counts.
- **Bio,** returned as untrusted text.
- **Grid:** each post on screen, with its link and its view count. A count is taken only
  when Instagram labels the number "View count". Pinned posts are flagged, because they
  come first whatever their date. Only posts already loaded are listed: scroll, then
  inspect again for more.

Instagram doesn't show a Reel's views on the Reel's own page (at least signed out), but it
does on the Reels grid. Grid view counts are therefore kept for 24 hours. When one of those
Reels is read on its own, its views come from the grid, and `metric_sources` and a warning
say so, with the time they were read.

When several different counts for one field are on the page (for example from recommended
posts), the field is reported as ambiguous rather than guessed. Embedded page data is used
only when its post ID matches the address; otherwise it's ignored with a warning, because
these sites change videos without reloading the page.

## Verification

### Automated (synthetic pages): passed on 8 December 2026
- Adapters: 30+ cases, including shortened numbers ("1.2M", "12K"), formats not understood
  ("1,2K", "1.204"), missing fields, stale embedded data, ambiguous counts, profile pages,
  share links, unsupported sites and a caption containing instructions.
- `extract.js` run in headless Chrome 158 on synthetic pages for all four platforms. Hidden
  text was left out, and only the needed TikTok fields were kept.
- Bridge: pairing, a web origin refused (403), a wrong Host refused (421), a wrong code
  refused, binary frames refused, the extension not connected, no tab selected, a timeout,
  a disconnect while reading, a 300 KB capture, and relay with takeover.
- MCP over stdio: `inspect_selected_tab` and `get_bridge_status` working end to end with a
  simulated extension.

These synthetic pages are modelled on the sites' structure as the adapters expect it. **They
don't prove the live sites match.**

### Live
Two kinds of live run:
- **Headless:** `extract.js` run on the real page in a throwaway, signed-out headless Chrome.
- **Extension:** the full path through your Chrome.

| Platform | Example (authorised by the user) | Result |
|---|---|---|
| YouTube watch (headless, signed out) | youtu.be/zIvuNiCjK70, 8 Dec 2026 | **Passed after a fix.** Views 250 and likes 5 (exact, visible), creator Kaden O'Connor (@kadenmoc), published 2026-12-05T13:21:34-08:00, shares and saves "not shown". Comments: unavailable until the comments section loads; after the test harness scrolled down, the count read "0 Comments". Fix: the collapsed description is only a snippet, and the full text appears only after "…more" is clicked, so the snippet is now marked incomplete with that hint, and the embedded description ending in "..." is flagged as shortened. Before the fix, a shortened description was marked complete. |
| YouTube Shorts (headless, signed out) | youtube.com/shorts/9edizyiVcuE, 8 Dec 2026 | **Passed after fixes.** Views 23,067,017 and likes 599,264, both exact, from the page's embedded data, whose post ID matched. Comments 13,261 (exact, from the button label). Creator Nexus HQ (@NexussHQ), published 2026-10-17T09:20:12-07:00. Description shortened by the page and marked so. Findings and fixes: (1) a signed-out UK visit first gets YouTube's cookie consent page; the reader now says so, and the test browser clicked "Reject all"; (2) the Shorts action bar changed, so labels are now read from `reel-action-bar-view-model`; (3) like labels can spell out the number ("599 thousand"); (4) a rounded visible count is replaced by the exact embedded figure only when it belongs to the same post and agrees within 5%, with a warning saying so. |
| TikTok (headless, signed out) | tiktok.com/@itsgoneviral/video/7696101668215115030, 8 Dec 2026 | **Passed after fixes.** Plays 2.4M and likes 147.2K (marked approximate), comments 2,428, shares 6,720, saves 31,174, creator It's Gone Viral (@itsgoneviral), published 2026-10-14T17:00:00Z, caption with 5 hashtags. A login prompt covered the page but didn't block reading. Findings and fixes: (1) the post page also loads the next video, so every count appears twice; the reader rightly refused to guess, and now uses this post's own embedded count (its ID matches) and checks it against one of the visible counts; (2) the caption is the visible one that matches the embedded description, not just the first; (3) TikTok's embedded counts can be rounded (147,200 for "147.2K"), so round values of 10,000 or more are marked approximate. |
| Instagram Reel (headless, signed out) | instagram.com/reel/Dged1b1h1IW, 8 Dec 2026 | **Passed.** Likes 4,926 (exact), comments 10K (approximate), both from the page's summary tags, whose address matched the Reel. Creator @omarontape. Full caption (536 characters), hashtag #claudeai. Published 2026-12-03T06:17:47Z (a warning noted a second date 29 s later). Views were not shown signed out, so reported unavailable; shares and saves unavailable. The action bar showed bare "4.9K" and "10K" with no labels, consistent with the tags. Comments did not load signed out. A cookie dialog covered the page but did not block reading. |
| Instagram Reel (**extension in the user's signed-in Chrome**) | same, 8 Dec 2026 | **Passed.** Paired, connected, and the shared tab read in 0.01 s (bridge round trip). Likes 4,931 (up from 4,926 earlier) and comments 10K, from the summary tags, which matched the Reel. Creator, full caption and hashtag correct. Signed in, Instagram opened the Reel in its /reels/ feed: other Reels' counts were on screen too, with no labels saying which is which, so none were used. Views were still not shown on the Reel page; use the profile grid. Only the date was available, not the time. Found while testing: the pairing code contained "-", which a double-click in Terminal doesn't select, so a partial code was pasted. Fixed: codes are now letters and digits only, and `pair` copies the code to the clipboard. |
| Extension: pairing, connection, refusals | user's Chrome 158, 8 Dec 2026 | **Passed.** A wrong (partial) code was refused and logged; the correct code connected; the extension ID was logged. |
| Tab inspection under 10 s (PRD target) | Instagram Reel through the extension | **Met:** 0.01 s from the request to the capture, on this Mac. |
| Instagram profile, Reels tab (headless, signed out) | instagram.com/neuronvisuals/reels, 8 Dec 2026 | **Passed.** Followers 961k (approximate, visible), following 1, posts 1,408 (summary tags), bio. Grid: 12 Reels, each with a view count beside Instagram's "View count icon" label; 3 flagged as pinned. |
| Instagram Reel views taken from the grid (headless) | instagram.com/neuronvisuals/reel/DgnPBK0B5vp, 8 Dec 2026 | **Passed.** The Reel page showed no views; the grid's 321k was used, with its source and time. Likes 8,757, comments 34, published 2026-12-06T16:00:09Z. |
| Facebook Reel (headless, signed out) | facebook.com/share/r/1AGMkMWPUA → /reel/1446042704382993, 8 Dec 2026 | **Passed after a fix.** The share link redirected to the Reel in the browser. Views 2.2M (approximate, summary title), comments 611 and shares 559 (exact, button labels), reactions 32.9K (approximate, button label), account samfamily.6826 (from the summary address), full caption with 5 hashtags. Likes, saves and the publication time are unavailable. Fix: counts are now read from button labels such as "Comment, 611 comments", and from the summary title, when its address contains the post's ID. |

A platform that fails live testing will be fixed, or marked unsupported for that field.

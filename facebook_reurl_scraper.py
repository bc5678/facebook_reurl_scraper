import sys
import os
import time
import json
import urllib.parse
from pathlib import Path
from playwright.sync_api import sync_playwright

BASE_DIR = Path(__file__).resolve().parent
TARGET_ID = "100075506845118"
TARGET_URL = f"https://www.facebook.com/people/恬日慢嚐/{TARGET_ID}/"
OUTPUT_FILE = Path(os.environ.get("REURL_OUTPUT_FILE", BASE_DIR / "reurl_links.txt"))
DEBUG_LOG_FILE = Path(os.environ.get("REURL_DEBUG_LOG_FILE", BASE_DIR / "scraper_debug.log"))
LINE = "=" * 70

links_set = set()

def log_debug(message):
    timestamp = time.strftime("%Y-%m-%d %H:%M:%S")
    log_line = f"[{timestamp}] {message}\n"
    try:
        DEBUG_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(DEBUG_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(log_line)
        preview = message if len(message) <= 120 else message[:120] + "..."
        print(f"\n[Log] {preview}")
    except Exception as e:
        print(f"\nFailed to write log: {e}")

def normalize_fb_url(url):
    try:
        parsed = urllib.parse.urlparse(url)
        if "permalink.php" in parsed.path:
            query_params = urllib.parse.parse_qs(parsed.query)
            story_fbid = query_params.get('story_fbid', [''])[0]
            fbid = query_params.get('fbid', [''])[0]
            fb_id = query_params.get('id', [''])[0]
            clean_query = []
            if story_fbid:
                clean_query.append(f"story_fbid={story_fbid}")
            elif fbid:
                clean_query.append(f"fbid={fbid}")
            if fb_id:
                clean_query.append(f"id={fb_id}")
            return f"{parsed.scheme}://{parsed.netloc}{parsed.path}?" + "&".join(clean_query)
        return f"{parsed.scheme}://{parsed.netloc}{parsed.path}"
    except Exception:
        return url

JS_INJECTION = r"""
window.reurlScraper = {
    visitedUrls: [],

    normalizeUrl: function(url) {
        if (!url.startsWith('http://') && !url.startsWith('https://')) {
            url = 'https://' + url;
        }
        return url.replace('http://', 'https://');
    },

    normalizeFbUrl: function(url) {
        try {
            const urlObj = new URL(url);
            if (urlObj.pathname.includes('permalink.php')) {
                const story_fbid = urlObj.searchParams.get('story_fbid') || urlObj.searchParams.get('fbid') || '';
                const id = urlObj.searchParams.get('id') || '';
                return urlObj.origin + urlObj.pathname + '?story_fbid=' + story_fbid + '&id=' + id;
            }
            return urlObj.origin + urlObj.pathname;
        } catch(e) { return url; }
    },

    getPostUrlFromContainer: function(el) {
        // Walk up to the closest article container - do NOT go beyond it
        const article = el.closest('div[role="article"]');
        if (article) {
            const link = article.querySelector('a[href*="/posts/"], a[href*="story_fbid="], a[href*="/photos/"], a[href*="/photo.php"], a[href*="/videos/"]');
            if (link) return this.normalizeFbUrl(link.href);
        }
        return null;
    },

    extractLinks: function() {
        const links = new Set();

        // Scan <a> tags for reurl.cc
        document.querySelectorAll('a').forEach(a => {
            const href = a.href;
            if (!href) return;
            if (href.includes('reurl.cc/')) {
                const m = href.match(/(https?:\/\/)?reurl\.cc\/[a-zA-Z0-9_\-]+/);
                if (m) links.add(this.normalizeUrl(m[0]));
            } else if (href.includes('l.facebook.com/l.php')) {
                try {
                    const u = new URL(href).searchParams.get('u');
                    if (u && u.includes('reurl.cc/')) {
                        const m = u.match(/(https?:\/\/)?reurl\.cc\/[a-zA-Z0-9_\-]+/);
                        if (m) links.add(this.normalizeUrl(m[0]));
                    }
                } catch(e) {}
            }
        });

        // Scan visible text for reurl.cc URLs
        const textRe = /(https?:\/\/)?reurl\.cc\/[a-zA-Z0-9_\-]+/g;
        document.querySelectorAll('span, div[dir="auto"]').forEach(el => {
            const t = el.innerText;
            if (t && t.includes('reurl.cc/')) {
                let m;
                while ((m = textRe.exec(t)) !== null) links.add(this.normalizeUrl(m[0]));
            }
        });

        links.forEach(url => window.onUrlFound(url));
    },

    logAndClick: function(el, type) {
        el.dataset.clickedScraper = 'true';
        window.onElementClicked(JSON.stringify({
            type: type,
            tag: el.tagName,
            text: (el.innerText || '').trim().slice(0, 80),
            label: el.getAttribute('aria-label') || '',
            html: (el.outerHTML || '').slice(0, 200)
        }));
        el.click();
        return true;
    },

    clickOneButton: function() {
        const currentHref = window.location.href;
        const isPermalink = currentHref.includes('/posts/') ||
                            currentHref.includes('story_fbid=') ||
                            currentHref.includes('/photos/') ||
                            currentHref.includes('/photo.php') ||
                            currentHref.includes('/videos/');

        // ── Step 1: On main feed only, close any accidental dialogs ────────
        if (!isPermalink) {
            const dialog = document.querySelector('div[role="dialog"]');
            if (dialog) {
                for (const sel of ['div[aria-label="關閉"]','div[aria-label="Close"]','button[aria-label="Close"]']) {
                    const btn = dialog.querySelector(sel);
                    if (btn && btn.getBoundingClientRect().width > 0) {
                        return this.logAndClick(btn, 'Close Dialog');
                    }
                }
            }
        }

        // Collect all clickable elements
        const all = Array.from(document.querySelectorAll('[role="button"], a'));

        for (const el of all) {
            if (el.dataset.clickedScraper === 'true') continue;

            // Skip real navigational <a> links
            if (el.tagName === 'A') {
                const href = el.getAttribute('href') || '';
                if (href && href !== '#' && !href.startsWith('javascript:')) continue;
            }

            const text   = (el.innerText || '').trim();
            const label  = el.getAttribute('aria-label') || '';
            // Also check aria-label on direct children (icons/SVGs)
            const childLabel = (!label && el.querySelector('[aria-label]'))
                               ? el.querySelector('[aria-label]').getAttribute('aria-label')
                               : '';
            const effectiveLabel = (label || childLabel).trim();

            // Skip management/report/edit/delete buttons
            const badLabel = /(隱藏|檢舉|編輯|刪除|管理|report|hide|edit|delete|manage|options)/i;
            if (badLabel.test(effectiveLabel) || badLabel.test(text)) continue;

            // ── Step 2: Click the 💬 comment button on the main feed ────────
            // The button has aria-label="留言" (exact), role="button", and is NOT an expander.
            // Its innerText may be "1" (a count) – that's fine, we trust aria-label here.
            const isCommentOpenBtn = /^(留言|comment)$/i.test(effectiveLabel.trim());
            if (isCommentOpenBtn) {
                // Don't revisit already-crawled posts
                const postUrl = this.getPostUrlFromContainer(el);
                if (postUrl && this.visitedUrls.includes(postUrl)) continue;

                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.top >= 0 && r.bottom <= window.innerHeight) {
                    return this.logAndClick(el, 'Open Comments');
                }
            }

            // ── Step 3: Expand "most relevant" → "all comments" ────────────
            if (text === '最相關' || text === 'Most relevant' || text.includes('最相關 •')) {
                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.top >= 0 && r.bottom <= window.innerHeight) {
                    el.dataset.clickedScraper = 'true';
                    el.click();
                    window.onElementClicked(JSON.stringify({type:'Filter Dropdown', text, label}));
                    setTimeout(() => {
                        for (const item of document.querySelectorAll('[role="menuitem"]')) {
                            const t = (item.innerText || '').trim();
                            if (/(所有留言|All comments)/i.test(t)) { item.click(); break; }
                        }
                    }, 800);
                    return true;
                }
            }

            // ── Step 4: Expand "view more comments" / "view replies" ────────
            // Only text-based buttons (no pure numbers)
            if (/^\d+$/.test(text)) continue;  // skip pure count numbers

            const hasVerb   = /(查看|展開|顯示|View|Show|See|More|先前|更多|Previous)/i.test(text);
            const hasTarget = /(留言|回覆|comment|reply|replies)/i.test(text);
            const isCount   = /^\d+\s*(則回覆|repl|reply|replies)$/i.test(text);

            if ((hasVerb && hasTarget) || isCount) {
                const skip = ['回覆','Reply','讚','Like','分享','Share'];
                if (skip.includes(text)) continue;

                const r = el.getBoundingClientRect();
                if (r.width > 0 && r.height > 0 && r.top >= 0 && r.bottom <= window.innerHeight) {
                    return this.logAndClick(el, 'Expand Comments/Replies');
                }
            }
        }
        return false;
    },

    scrollDown: function() { window.scrollBy(0, 300); },
    isAtBottom: function() {
        return (window.innerHeight + window.scrollY) >= (document.body.scrollHeight - 50);
    }
};
"""

def load_existing_links():
    if os.path.exists(OUTPUT_FILE):
        try:
            with open(OUTPUT_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    url = line.strip()
                    if url:
                        links_set.add(url)
            print(f"Loaded {len(links_set)} existing links from {OUTPUT_FILE}")
        except Exception as e:
            print(f"Error loading existing links: {e}")

def save_link(url):
    if url not in links_set:
        links_set.add(url)
        try:
            OUTPUT_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(OUTPUT_FILE, "a", encoding="utf-8") as f:
                f.write(url + '\n')
            print(f"\n[New Link Found] {url}  (total: {len(links_set)})")
        except Exception as e:
            print(f"\nError saving link: {e}")

def inject_if_needed(page):
    try:
        if not page.evaluate("typeof window.reurlScraper !== 'undefined'"):
            page.evaluate(JS_INJECTION)
    except Exception:
        pass

def is_permalink_url(url):
    return any(part in url for part in ("/posts/", "story_fbid=", "/photos/", "/photo.php", "/videos/"))

def make_browser_env():
    browser_home = BASE_DIR / ".chrome-home"
    browser_cache = BASE_DIR / ".chrome-cache"
    browser_tmp = BASE_DIR / ".chrome-tmp"
    for path in (browser_home, browser_cache, browser_tmp):
        path.mkdir(exist_ok=True)

    env = os.environ.copy()
    env.update({
        "HOME": str(browser_home),
        "TMPDIR": str(browser_tmp),
        "XDG_CACHE_HOME": str(browser_cache),
        "XDG_CONFIG_HOME": str(browser_home),
    })
    return env

def open_links_and_wait(page, links):
    """Open each link and wait 10 seconds."""
    if not links:
        print("No links to open.")
        return
    
    sorted_links = sorted(links)
    total = len(sorted_links)
    
    print(f"\n{LINE}")
    print(f"Opening {total} reurl.cc links (10 seconds each)")
    print(LINE)
    
    for idx, link in enumerate(sorted_links, 1):
        try:
            log_debug(f"Opening link {idx}/{total}: {link}")
            page.goto(link, wait_until="load")
            
            print(f"\n[{idx}/{total}] {link}")
            print("    Waiting 10 seconds...")
            
            time.sleep(10)
            
        except Exception as e:
            log_debug(f"Error opening link {link}: {e}")
            print(f"    Error: {e}")
    
    print(f"\n{LINE}")
    print(f"Finished opening all {total} links")
    print(LINE)

def main():
    load_existing_links()

    DEBUG_LOG_FILE.unlink(missing_ok=True)
    log_debug("=== New Session ===")

    print("\n" + LINE)
    print("Facebook Reurl Links Scraper")
    print(f"Target : {TARGET_URL}")
    print(f"Output : {OUTPUT_FILE}")
    print(f"Log    : {DEBUG_LOG_FILE}")
    print(LINE)

    with sync_playwright() as p:
        context = p.chromium.launch_persistent_context(
            user_data_dir=BASE_DIR / "fb_session",
            headless=False,
            viewport={"width": 1280, "height": 800},
            user_agent="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            env=make_browser_env(),
            args=[
                "--disable-notifications",
                "--disable-crash-reporter",
                "--disable-crashpad",
                "--start-maximized",
            ],
        )

        page = context.pages[0] if context.pages else context.new_page()
        page.expose_function("onUrlFound", save_link)

        def on_click(info_str):
            try:
                info = json.loads(info_str)
                log_debug(f"CLICK | {info.get('type')} | text='{info.get('text')}' label='{info.get('label')}' | {info.get('html','')[:120]}")
            except Exception as e:
                log_debug(f"Click log error: {e}")

        page.expose_function("onElementClicked", on_click)

        log_debug(f"Navigating to: {TARGET_URL}")
        page.goto(TARGET_URL)
        print("\n>>> If asked to log in, do so in the browser window. <<<\n")

        scroll_count   = 0
        at_bottom_count = 0
        last_link_count = len(links_set)
        visited_urls   = set()

        while True:
            try:
                cur = page.url

                # Wait through login/checkpoint
                if "login" in cur or "checkpoint" in cur:
                    sys.stdout.write("\r[Waiting for login...]")
                    sys.stdout.flush()
                    time.sleep(2)
                    continue

                # Redirect if we somehow left facebook
                if "facebook.com" not in cur:
                    page.goto(TARGET_URL)
                    time.sleep(3)
                    continue

                # Redirect if we landed on an unrelated page
                is_permalink = is_permalink_url(cur)

                if not is_permalink and TARGET_ID not in cur:
                    log_debug(f"Off-target URL: {cur}  → going back to main page")
                    page.goto(TARGET_URL)
                    time.sleep(3)
                    continue

                # Track which permalink pages we have visited
                if is_permalink:
                    clean = normalize_fb_url(cur)
                    if clean not in visited_urls:
                        visited_urls.add(clean)
                        log_debug(f"Entered permalink: {clean}")

                inject_if_needed(page)

                # Push visited list into JS
                page.evaluate("urls => window.reurlScraper.visitedUrls = urls", list(visited_urls))

                # Extract links
                page.evaluate("window.reurlScraper.extractLinks()")

                # Click one button
                page.evaluate("window.reurlScraper.clickOneButton()")

                # Scroll
                page.evaluate("window.reurlScraper.scrollDown()")
                scroll_count += 1

                at_bottom = page.evaluate("window.reurlScraper.isAtBottom()")

                if at_bottom:
                    cur_links = len(links_set)
                    if cur_links > last_link_count:
                        last_link_count = cur_links
                        at_bottom_count = 0
                    else:
                        at_bottom_count += 1

                    if is_permalink and at_bottom_count >= 5:
                        log_debug("Bottom of permalink → going back to main feed")
                        page.go_back()
                        time.sleep(3)
                        at_bottom_count = 0
                        last_link_count = len(links_set)

                    elif not is_permalink and at_bottom_count >= 12:
                        log_debug("Bottom of main feed with no new links → done")
                        break
                else:
                    at_bottom_count = 0

                mode = "POST" if is_permalink else "FEED"
                sys.stdout.write(
                    f"\r[{mode}] scroll={scroll_count}  links={len(links_set)}  idle={at_bottom_count}"
                )
                sys.stdout.flush()

                time.sleep(2.5)

            except KeyboardInterrupt:
                log_debug("Stopped by user.")
                break
            except Exception as e:
                log_debug(f"Loop error: {e}")
                if "Target page closed" in str(e) or "Browser closed" in str(e):
                    break
                time.sleep(2)

        # ===== After scraping, open all links and wait 5 seconds each =====
        log_debug("Scraping complete. Starting to open collected links...")
        open_links_and_wait(page, links_set)

        context.close()

    print("\n" + LINE)
    print(f"Done!  Total unique reurl.cc links: {len(links_set)}")
    print(f"Saved to : {OUTPUT_FILE}")
    print(LINE)

if __name__ == "__main__":
    main()

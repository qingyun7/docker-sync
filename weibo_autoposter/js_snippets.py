"""
JavaScript snippets executed inside the Weibo page via Playwright page.evaluate().

All functions are plain JS strings (function expressions) compatible with
Playwright's evaluate(fn_str, arg?) calling convention.
"""

# ---------------------------------------------------------------------------
# File injection via DragEvent simulation
# ---------------------------------------------------------------------------
# Accepts a list of file config objects:
#   { url: str, name: str, mime: str, type: "video"|"image" }
# Returns a list of results:
#   { name: str, size: int, ok: bool } | { name: str, ok: false, error: str }
#
# Why DragEvent?
#   Weibo's <input type="file"> rejects CDP setFileInputFiles and JS .files
#   assignment. The editor container listens to drop events and reads
#   event.dataTransfer.files directly, bypassing the input restriction.
INJECT_FILES_JS = r"""
async (files_config) => {
    // Locate the best drag-drop target in the composer area.
    const findTarget = () => {
        const candidates = [
            'textarea[placeholder*="新鲜事"]',
            'textarea[placeholder*="分享"]',
            'div[class*="compose"] textarea',
            'div[class*="Compose"] textarea',
            'textarea',
        ];
        for (const sel of candidates) {
            const el = document.querySelector(sel);
            if (el) {
                return (
                    el.closest('div[class*="compose"]') ||
                    el.closest('div[class*="Compose"]') ||
                    el.closest('div[class*="editor"]') ||
                    el.closest('div[class*="Editor"]') ||
                    el.parentElement.parentElement
                );
            }
        }
        const fileInput = document.querySelector('input[type="file"]');
        if (fileInput) {
            return (
                fileInput.closest('div[class*="compose"]') ||
                fileInput.closest('div[class*="Compose"]') ||
                fileInput.parentElement
            );
        }
        return document.body;
    };

    const target = findTarget();
    const results = [];

    for (const cfg of files_config) {
        try {
            const resp = await fetch(cfg.url, { cache: 'no-store' });
            if (!resp.ok) throw new Error('HTTP ' + resp.status + ' fetching ' + cfg.url);

            const blob = await resp.blob();
            const file = new File([blob], cfg.name, { type: cfg.mime });

            const dt = new DataTransfer();
            dt.items.add(file);
            const evtOpts = { bubbles: true, cancelable: true, dataTransfer: dt };

            target.dispatchEvent(new DragEvent('dragenter', evtOpts));
            await new Promise(r => setTimeout(r, 60));
            target.dispatchEvent(new DragEvent('dragover',  evtOpts));
            await new Promise(r => setTimeout(r, 60));
            target.dispatchEvent(new DragEvent('drop',      evtOpts));

            results.push({ name: cfg.name, size: file.size, ok: true });

            // Small gap between files keeps the editor's upload queue happy.
            await new Promise(r => setTimeout(r, 300));
        } catch (e) {
            results.push({ name: cfg.name, ok: false, error: e.message });
        }
    }

    return results;
}
"""

# ---------------------------------------------------------------------------
# Click the "发送" (Send) button
# ---------------------------------------------------------------------------
# Returns { ok: bool, strategy: str } or { ok: false, reason: str }
#
# The button's inner <span> has pointer-events:none in Weibo's CSS, so clicking
# the span fails. This snippet walks up the DOM to find the first ancestor
# element that is actually clickable.
CLICK_SEND_JS = r"""
() => {
    // Strategy 1: <button> whose direct text is '发送'
    for (const btn of document.querySelectorAll('button')) {
        if (btn.textContent.trim() === '发送') {
            btn.click();
            return { ok: true, strategy: 'button' };
        }
    }

    // Strategy 2: <span> with text '发送' → walk up to a clickable ancestor
    for (const span of document.querySelectorAll('span')) {
        if (span.textContent.trim() !== '发送') continue;
        let el = span.parentElement;
        while (el && el !== document.body) {
            const cs = window.getComputedStyle(el);
            const tag = el.tagName.toLowerCase();
            if (
                cs.pointerEvents !== 'none' &&
                (tag === 'button' || tag === 'a' ||
                 el.getAttribute('role') === 'button' || el.onclick)
            ) {
                el.click();
                return { ok: true, strategy: 'span_walk', tag };
            }
            el = el.parentElement;
        }
        // Last resort: click the span's immediate parent
        if (span.parentElement) {
            span.parentElement.click();
            return { ok: true, strategy: 'span_parent_fallback' };
        }
    }

    // Strategy 3: [role="button"] containing '发送'
    for (const el of document.querySelectorAll('[role="button"]')) {
        if (el.textContent.trim().includes('发送')) {
            el.click();
            return { ok: true, strategy: 'role_button' };
        }
    }

    return { ok: false, reason: '发送 button not found on page' };
}
"""

# ---------------------------------------------------------------------------
# Retrieve the URL of the most-recently-published Weibo post
# ---------------------------------------------------------------------------
# Returns a URL string or null.
GET_LATEST_WEIBO_URL_JS = r"""
() => {
    // Primary: scan <article> elements in the feed
    for (const article of document.querySelectorAll('article')) {
        for (const a of article.querySelectorAll('a[href]')) {
            if (/weibo\.com\/\d+\/\w+/.test(a.href)) return a.href;
        }
    }
    // Fallback: any link matching the post URL pattern
    for (const a of document.querySelectorAll('a[href]')) {
        if (/weibo\.com\/\d+\/[A-Za-z0-9]{6,}$/.test(a.href)) return a.href;
    }
    return null;
}
"""

# ---------------------------------------------------------------------------
# Check whether the composer textarea has been cleared (post sent)
# ---------------------------------------------------------------------------
# Returns { found: bool, empty: bool, value_length: int }
CHECK_EDITOR_EMPTY_JS = r"""
() => {
    const ta = document.querySelector('textarea');
    if (!ta) return { found: false, empty: true, value_length: 0 };
    return {
        found: true,
        empty: ta.value.trim() === '',
        value_length: ta.value.trim().length,
    };
}
"""

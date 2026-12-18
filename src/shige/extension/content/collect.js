/* 注入到页面：收集图片 URL 与正文文字。结果返回给 background.js。
 * 注意：此脚本在隔离环境中执行，返回结果必须可结构化克隆（纯 JSON）。
 */
(() => {
  const MAX = 200;
  const seen = new Set();
  const images = [];

  function add(src) {
    if (!src) return;
    const s = String(src).trim();
    if (!s || s.startsWith('data:') || s.startsWith('javascript:') || s.startsWith('blob:')) return;
    try {
      const abs = new URL(s, location.href).href;
      if (!/^https?:/i.test(abs)) return;
      if (seen.has(abs)) return;
      if (images.length >= MAX) return;
      seen.add(abs);
      images.push(abs);
    } catch (_) {}
  }

  function pickSrcset(srcset) {
    let best = '';
    let bestScore = -1;
    for (const part of String(srcset || '').split(',')) {
      const tokens = part.trim().split(/\s+/);
      if (!tokens[0]) continue;
      let score = 1;
      const d = tokens[1] || '';
      if (/^\d+w$/.test(d)) score = parseInt(d, 10);
      else if (/^[\d.]+x$/.test(d)) score = parseFloat(d) * 100;
      if (score > bestScore) { bestScore = score; best = tokens[0]; }
    }
    return best;
  }

  for (const img of Array.from(document.images)) {
    const lazy = img.getAttribute('data-original') || img.getAttribute('data-src') ||
      img.getAttribute('data-lazy-src') || img.getAttribute('data-lazy') || '';
    let src = lazy;
    if (!src) {
      const ss = img.getAttribute('srcset') || img.getAttribute('data-srcset') || '';
      if (ss) src = pickSrcset(ss);
    }
    if (!src) src = img.currentSrc || img.src || '';
    add(src);
  }

  // 背景图
  for (const el of Array.from(document.querySelectorAll('[style*="url("]'))) {
    const style = el.getAttribute('style') || '';
    const re = /url\(\s*['"]?([^'")]+)['"]?\s*\)/gi;
    let m;
    while ((m = re.exec(style))) add(m[1]);
  }

  // og:image
  for (const meta of Array.from(document.querySelectorAll('meta[property="og:image"],meta[name="twitter:image"]'))) {
    add(meta.getAttribute('content'));
  }

  // 正文：优先 article/main
  const root = document.querySelector('article, main, [role="main"]') || document.body;
  let text = '';
  if (root) {
    const clone = root.cloneNode(true);
    for (const tag of Array.from(clone.querySelectorAll('script,style,noscript,nav,footer,header,aside,form,iframe,svg,button'))) {
      tag.remove();
    }
    text = (clone.innerText || clone.textContent || '').replace(/\n{3,}/g, '\n\n').trim().slice(0, 60000);
  }

  return { title: document.title || '', text, images };
})();

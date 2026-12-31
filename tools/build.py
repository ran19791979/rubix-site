"""Build public/ from src/Main.dc.html (the design source).\nTurn the Design-canvas page (Main.dc.html) into a plain static site for Vercel:
index.html + app.js (tiny runtime: holes, <sc-if>, delegated events, morphdom diffing) + media/."""
import json, os, re, shutil, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# usage: python3 tools/build.py [src/Main.dc.html] [public]   (a sub-folder build, e.g. public/v2, links media from ../media)
SRC = os.path.join(ROOT, sys.argv[1]) if len(sys.argv) > 1 else ROOT + '/src/Main.dc.html'
OUT = os.path.join(ROOT, sys.argv[2]) if len(sys.argv) > 2 else ROOT + '/public'
SUB = os.path.relpath(OUT, ROOT + '/public') != '.'
os.makedirs(OUT + '/media', exist_ok=True)

src = open(SRC, encoding='utf-8').read()
xdc = src[src.index('<x-dc>') + 6: src.index('</x-dc>')]
helmet = xdc[xdc.index('<helmet>') + 8: xdc.index('</helmet>')]
tpl = xdc[xdc.index('</helmet>') + 9:]
m = re.search(r"<script type=\"text/x-dc\" data-dc-script data-props='([^']*)'>([\s\S]*?)</script>", src)
props_def = json.loads(m.group(1)); logic = m.group(2)
props = {k: v.get('default') for k, v in props_def.items()}

# Sections switched off by a prop (pricing, testimonials, tools) never show on the static site,
# so they are left out of the published page: their text (unapproved testimonials, old prices)
# must not sit in the page source where search engines and AI tools would read it.
def strip_off_sections(t):
    off = {k for k, v in props.items() if v is False}
    pat = re.compile(r'<sc-if value="{{(\w+)}}"[^>]*>')
    out, i = [], 0
    while True:
        m = pat.search(t, i)
        if not m: out.append(t[i:]); break
        if m.group(1) not in off: out.append(t[i:m.end()]); i = m.end(); continue
        depth, j = 1, m.end()
        while depth:
            o, c = t.find('<sc-if', j), t.find('</sc-if>', j)
            if o != -1 and o < c: depth += 1; j = o + 6
            else: depth -= 1; j = c + 8
        out.append(t[i:m.start()]); i = j
    return ''.join(out)
tpl = strip_off_sections(re.sub(r'<!--[\s\S]*?-->', '', tpl))

# only the fonts the page actually uses
helmet = re.sub(r'<link rel="stylesheet" href="https://fonts.googleapis.com/[^"]*">',
                '<link rel="preconnect" href="https://fonts.googleapis.com"><link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>'
                '<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Heebo:wght@300;400;500;600;700;800;900&amp;family=JetBrains+Mono:wght@500&amp;display=swap">', helmet)

# media files live in public/media and the source already points at media/<file>
left = re.findall(r'/_blob/[0-9a-f]+', tpl + logic)
assert not left, 'source still has artifact blob urls: %s' % left[:3]

morph = open(ROOT + '/tools/vendor/morphdom-umd.min.js', encoding='utf-8').read()
runtime = r'''
class DCLogic { constructor(p) { this.props = p; this.state = {}; } setState(u) { const n = typeof u === 'function' ? u(this.state) : u; Object.assign(this.state, n); window.__dcRender && window.__dcRender(); } }
''' + logic + r'''
(function () {
  const props = __PROPS__;
  const comp = new Component(props);
  const tpl = document.getElementById('dc-tpl');
  const root = document.getElementById('dc-root');
  let vals = {};
  const get = (path) => path.split('.').reduce((o, k) => (o == null ? o : o[k]), vals);
  const hole = (expr) => { expr = expr.trim(); if (expr === 'true') return true; if (expr === 'false') return false; return get(expr); };
  const fill = (s) => s.replace(/{{(.*?)}}/g, (_, e) => { const v = hole(e); return v == null || v === false ? '' : String(v); });
  const EV = { click: 'click', change: 'input', input: 'input', keydown: 'keydown', submit: 'submit' };
  function build() {
    vals = comp.renderVals();
    const frag = tpl.content.cloneNode(true);
    const walk = (node) => {
      for (const el of Array.from(node.children)) {
        if (el.tagName === 'SC-IF') {
          const h = (el.getAttribute('value') || '').match(/^{{(.*)}}$/);
          if (!(h && hole(h[1]))) { el.remove(); continue; }
          walk(el); el.replaceWith(...el.childNodes); continue;
        }
        for (const a of Array.from(el.attributes)) {
          if (!a.value.includes('{{')) continue;
          if (/^on[a-z]+$/i.test(a.name)) {
            const ev = EV[a.name.slice(2).toLowerCase()] || a.name.slice(2).toLowerCase();
            el.removeAttribute(a.name);
            el.setAttribute('data-on-' + ev, a.value.slice(2, -2).trim());
            continue;
          }
          el.setAttribute(a.name, fill(a.value));
        }
        walk(el);
      }
    };
    walk(frag);
    const tw = document.createTreeWalker(frag, NodeFilter.SHOW_TEXT);
    let n; while ((n = tw.nextNode())) if (n.nodeValue.includes('{{')) n.nodeValue = fill(n.nodeValue);
    const next = document.createElement('div'); next.id = 'dc-root'; next.appendChild(frag);
    return next;
  }
  function render() {
    morphdom(root, build(), {
      onBeforeElUpdated(from, to) {
        // scroll reveal: an element that already appeared keeps its 'rv-in' class
        if (from.classList && from.classList.contains('rv-in') && to.classList) to.classList.add('rv-in');
        if (from.isEqualNode(to)) return false;
        // never wipe what a visitor is typing
        if ((from.tagName === 'TEXTAREA' || (from.tagName === 'INPUT' && from.type !== 'range')) && !to.hasAttribute('value')) to.value = from.value;
        return true;
      },
    });
    if (window.__afterRender) window.__afterRender();
  }
  let pending = false;
  window.__dcRender = () => { if (pending) return; pending = true; requestAnimationFrame(() => { pending = false; render(); }); };
  for (const ev of ['click', 'input', 'keydown', 'submit']) {
    document.addEventListener(ev, (e) => {
      const el = e.target && e.target.closest ? e.target.closest('[data-on-' + ev + ']') : null;
      if (!el || !root.contains(el)) return;
      const fn = get(el.getAttribute('data-on-' + ev));
      if (typeof fn === 'function') fn(e);
    });
  }
  render();
  comp.componentDidMount && comp.componentDidMount();
})();
'''.replace('__PROPS__', json.dumps(props, ensure_ascii=False))

contact_fix = r'''
// contact form: "שליחה" sends the details to Rubi's email.
// Path: Make webhook -> Gmail (scenario "Rubix – פניות מהאתר למייל", team 2109855).
// Sent as a simple form POST in no-cors mode: no preflight, so the browser
// never blocks it; the reply can't be read, so a network error is the only
// failure we see, and then WhatsApp opens with the details as a fallback.
const LEAD_HOOK = 'https://hook.eu1.make.com/tv1vcdizrzi9hng3xu05hfoivaluh36r';
function formToast(msg, ms) {
  let t = document.getElementById('form-toast');
  if (!t) { t = document.createElement('div'); t.id = 'form-toast'; t.setAttribute('role', 'status'); t.style.cssText = 'position:fixed;left:50%;bottom:24px;transform:translateX(-50%);z-index:300;background:#111319;color:#fff;font:700 16px Heebo,sans-serif;padding:14px 20px;border-radius:14px;border:1px solid rgba(255,255,255,0.16);box-shadow:0 20px 50px -14px rgba(0,0,0,0.85);max-width:calc(100vw - 32px);text-align:center'; document.body.appendChild(t); }
  t.textContent = msg; t.hidden = false;
  clearTimeout(t._h); t._h = setTimeout(() => { t.hidden = true; }, ms || 2800);
}
document.addEventListener('click', (e) => {
  const b = e.target && e.target.closest ? e.target.closest('button.send') : null;
  if (!b || b.disabled) return;
  const v = (id) => ((document.getElementById(id) || {}).value || '').trim();
  const name = v('f-name'), mail = v('f-email'), need = v('f-need'), phone = v('f-phone');
  const hasMail = !!document.getElementById('f-email');
  const needPhone = !hasMail && !!document.getElementById('f-phone');
  if (!name || (hasMail && !mail) || (needPhone && !phone) || !need) {
    formToast(hasMail ? 'נא למלא שם, מייל ומה הייתם רוצים לבנות' : 'נא למלא שם, טלפון ומה הייתם רוצים לבנות');
    return;
  }
  const data = new URLSearchParams({ name, need, page: location.href });
  if (phone) data.set('phone', phone);
  if (mail) data.set('email', mail);
  if (v('f-biz')) data.set('biz', v('f-biz'));
  if (v('f-website')) data.set('website', v('f-website'));
  const label = b.textContent;
  b.disabled = true; b.textContent = 'שולח...';
  fetch(LEAD_HOOK, { method: 'POST', mode: 'no-cors', body: data })
    .then(() => {
      ['f-name', 'f-email', 'f-phone', 'f-biz', 'f-need'].forEach((id) => { const el = document.getElementById(id); if (el) el.value = ''; });
      formToast('תודה! הפרטים הגיעו אליי, ואחזור אליכם בהקדם.', 5000);
    })
    .catch(() => {
      formToast('השליחה לא הצליחה, אז פתחתי וואטסאפ עם הפרטים.', 5000);
      const lines = ['היי רובי, אשמח לשמוע עוד.', 'שם: ' + name];
      if (mail) lines.push('מייל: ' + mail);
      if (phone) lines.push('טלפון: ' + phone);
      if (v('f-biz')) lines.push('עסק: ' + v('f-biz'));
      lines.push('מה אני רוצה לבנות: ' + need);
      const wa = document.querySelector('a.fab');
      const base = wa ? wa.href.split('?')[0] : 'https://wa.me/972547714300';
      window.open(base + '?text=' + encodeURIComponent(lines.join('\n')), '_blank', 'noopener');
    })
    .finally(() => { b.disabled = false; b.textContent = label; });
});
'''

# WhatsApp greeting: regular WhatsApp can't answer automatically, so the greeting is shown on the site.
# It sits inline at the top of <body>, before the WhatsApp button exists: app.js arrives later, and on a
# slow connection a tap before it arrived went straight to WhatsApp. Plain old JavaScript and no <dialog>,
# so older phones and in-app browsers run it too.
wa_greet = r'''
(function () {
  var box = null, go = null, opener = null, off = [];
  function make() {
    var st = document.createElement('style');
    st.textContent = '.wg{position:fixed;top:0;right:0;bottom:0;left:0;z-index:1000;display:flex;align-items:center;justify-content:center;padding:16px;box-sizing:border-box;background:rgba(4,5,8,0.78);font-family:Heebo,sans-serif;direction:rtl;text-align:right}'
      + '.wg[hidden]{display:none}'
      + '.wg-card{box-sizing:border-box;width:100%;max-width:400px;max-height:100%;overflow:auto;padding:20px;border:1px solid rgba(255,255,255,0.16);border-radius:24px;background:#111319;color:#FFFFFF;box-shadow:0 30px 80px -20px rgba(0,0,0,0.9)}'
      + '.wg-top{display:flex;align-items:center;margin-bottom:16px}'
      + '.wg-pic{flex:none;width:52px;height:52px;border-radius:50%;object-fit:cover;background:#1D212B}'
      + '.wg-name{flex:1;min-width:0;margin:0 12px;font-size:18px;font-weight:800;line-height:1.3;color:#FFFFFF}'
      + '.wg-x{flex:none;width:44px;height:44px;padding:0;border-radius:50%;border:1px solid rgba(255,255,255,0.22);background:rgba(255,255,255,0.08);color:#FFFFFF;display:flex;align-items:center;justify-content:center;cursor:pointer}'
      + '.wg-msg{margin:0 0 18px;padding:16px 18px;border-radius:18px 4px 18px 18px;background:#1D212B;font-size:17px;line-height:1.6}'
      + '.wg-msg p{margin:0 0 8px}.wg-msg p:last-child{margin:0}.wg-nb{white-space:nowrap}'
      + '.wg-go{display:flex;align-items:center;justify-content:center;min-height:54px;box-sizing:border-box;padding:14px 22px;border-radius:999px;background:#25D366;color:#07080C;font-weight:800;font-size:18px;text-decoration:none}'
      + '.wg-go:active,.wg-x:active{transform:scale(0.97)}'
      + '.wg-x:focus-visible,.wg-go:focus-visible{outline:2px solid #C8F45A;outline-offset:3px}'
      + '@media (max-width:600px){.wg{align-items:flex-end}}'
      + '@media (prefers-reduced-motion:no-preference){.wg-card{animation:wgIn .32s cubic-bezier(.2,.8,.2,1) both}}'
      + '@keyframes wgIn{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}';
    document.head.appendChild(st);
    box = document.createElement('div');
    box.className = 'wg'; box.hidden = true;
    box.setAttribute('role', 'dialog'); box.setAttribute('aria-modal', 'true');
    box.setAttribute('aria-labelledby', 'wg-name'); box.setAttribute('aria-describedby', 'wg-msg');
    box.innerHTML = '<div class="wg-card"><div class="wg-top"><img class="wg-pic" src="media/rubi.webp" alt="" width="52" height="52"><h2 class="wg-name" id="wg-name">רובי | <bdi>Rubix Solutions</bdi></h2>'
      + '<button type="button" class="wg-x" aria-label="סגירה"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" aria-hidden="true"><path d="M6 6l12 12M18 6L6 18"></path></svg></button></div>'
      + '<div class="wg-msg" id="wg-msg"><p>היי, הגעתם לרובי <span class="wg-nb">מ-<bdi>Rubix Solutions</bdi></span> <span aria-hidden="true">👋</span></p><p>תודה שפניתם! אחזור אליכם בהקדם.</p><p>כתבו לי מתי נוח לכם לדבר, ונקבע שיחה.</p></div>'
      + '<a class="wg-go">המשך לוואטסאפ</a></div>';
    document.body.appendChild(box);
    go = box.querySelector('.wg-go');
    var x = box.querySelector('.wg-x');
    x.addEventListener('click', close);
    go.addEventListener('click', function () { setTimeout(close, 0); });
    box.addEventListener('click', function (e) { if (e.target === box) close(); });
    document.addEventListener('keydown', function (e) {
      if (box.hidden) return;
      if (e.key === 'Escape') { close(); return; }
      if (e.key === 'Tab') { e.preventDefault(); (document.activeElement === go ? x : go).focus(); }
    });
  }
  function close() {
    if (box.hidden) return;
    box.hidden = true;
    document.documentElement.style.overflow = '';
    off.forEach(function (n) { n.inert = false; }); off = [];
    if (opener && opener.focus) opener.focus({ preventScroll: true });
  }
  // Links that already carry a message (?text=) go straight to WhatsApp.
  document.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button || e.ctrlKey || e.metaKey || e.shiftKey || e.altKey) return;
    var a = e.target && e.target.closest ? e.target.closest('a[href^="https://wa.me/"]') : null;
    if (!a || a === go || a.href.indexOf('text=') !== -1) return;
    if (!box) make();
    go.href = a.href;
    if (a.target) { go.target = a.target; go.rel = 'noopener'; } else { go.removeAttribute('target'); go.removeAttribute('rel'); }
    e.preventDefault();
    opener = a;
    box.hidden = false;
    document.documentElement.style.overflow = 'hidden';
    off = Array.prototype.filter.call(document.body.children, function (n) { return n !== box && !n.inert; });
    off.forEach(function (n) { n.inert = true; });
    go.focus({ preventScroll: true });
  });
})();
'''

title = re.search(r'<title>(.*?)</title>', src).group(1)
# link previews (WhatsApp, Facebook, LinkedIn). Change SITE when the real domain is connected.
SITE = 'https://rubix-site-two.vercel.app'
page_url = SITE + '/' + (os.path.relpath(OUT, ROOT + '/public') + '/' if SUB else '')
og_title = 'Rubix Solutions | העסק שלכם עובד גם כשאתם לא'
og_desc = 'כלים חכמים לעסקים קטנים: דשבורדים, אתרים, אוטומציות וסוכני AI שעושים לבד את העבודה החוזרת. שיחת היכרות חינם.'
og_tags = (f'<meta property="og:type" content="website">\n<meta property="og:locale" content="he_IL">\n'
           f'<meta property="og:site_name" content="Rubix Solutions">\n<meta property="og:url" content="{page_url}">\n'
           f'<meta property="og:title" content="{og_title}">\n<meta property="og:description" content="{og_desc}">\n'
           f'<meta property="og:image" content="{SITE}/media/og.jpg">\n<meta property="og:image:width" content="1200">\n<meta property="og:image:height" content="630">\n'
           f'<meta property="og:image:alt" content="Rubix Solutions – העסק שלכם עובד גם כשאתם לא">\n<meta name="twitter:card" content="summary_large_image">')
# Search engines and AI tools: the main page may be indexed; the /v2 copy points to it as the original.
robots_tags = (f'<meta name="robots" content="noindex, follow">\n' if SUB else '') + f'<link rel="canonical" href="{SITE}/">'
# Structured data, so search engines and AI tools understand the business and read the FAQ answers
# (on the page the answers only appear when a question is opened).
def _txt(s): return re.sub(r'\s+', ' ', re.sub(r'<[^>]+>', '', s)).strip()
faq = [{'@type': 'Question', 'name': _txt(q), 'acceptedAnswer': {'@type': 'Answer', 'text': _txt(a)}}
       for q, a in re.findall(r'class="faq-q"[\s\S]*?<span>([\s\S]*?)</span>[\s\S]*?<p class="faq-a"[^>]*>([\s\S]*?)</p>', tpl)]
assert all('{{' not in x['name'] + x['acceptedAnswer']['text'] for x in faq), 'FAQ text has template holes'
ld = [{'@context': 'https://schema.org', '@type': 'ProfessionalService', 'name': 'Rubix Solutions', 'url': SITE + '/',
       'description': og_desc, 'telephone': '+972' + str(props.get('phone', '')).lstrip('0'), 'email': props.get('email'),
       'image': SITE + '/media/og.jpg', 'areaServed': {'@type': 'Country', 'name': 'ישראל'},
       'knowsAbout': ['אוטומציות לעסקים', 'Make.com', 'סוכני AI', 'בניית אתרים עם אוטומציה', 'דשבורדים לניהול', 'סדנאות AI לצוותים']}]
if faq: ld.append({'@context': 'https://schema.org', '@type': 'FAQPage', 'mainEntity': faq})
ld_tags = '\n'.join('<script type="application/ld+json">' + json.dumps(x, ensure_ascii=False).replace('</', '<\\/') + '</script>' for x in ld)
html = f'''<!doctype html>
<html lang="he" dir="rtl">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>{title}</title>
<meta name="description" content="רובי בונה לעסקים דשבורדים לניהול, אתרי תדמית ומידע, אוטומציות ב-Make וסוכני AI שחוסכים שעות עבודה כל שבוע.">
{robots_tags}
{og_tags}
{ld_tags}
<meta name="theme-color" content="#050A18">
<link rel="icon" href="favicon.svg" type="image/svg+xml">
{helmet}
</head>
<body>
<script>{wa_greet}</script>
<div id="dc-root"></div>
<template id="dc-tpl">{tpl}</template>
<script src="app.js" defer></script>
</body>
</html>
'''
appjs = morph + '\n' + runtime + '\n' + contact_fix
# cache-busting: media is cached for a week, so every reference carries the file's content hash
import hashlib
def _ver(m):
    f = os.path.join(ROOT, 'public', 'media', m.group(2))
    if not os.path.exists(f): return m.group(0)
    return m.group(1) + 'media/' + m.group(2) + '?v=' + hashlib.md5(open(f, 'rb').read()).hexdigest()[:8]
html = re.sub(r'(["\'(])media/([\w.-]+\.(?:mp4|jpg|webp))', _ver, html)
appjs = re.sub(r'(["\'(])media/([\w.-]+\.(?:mp4|jpg|webp))', _ver, appjs)
if SUB:  # media and favicon live once, in public/
    html = re.sub(r'(["\'(])media/', r'\1../media/', html).replace('href="favicon.svg"', 'href="../favicon.svg"')
    appjs = re.sub(r'(["\'(])media/', r'\1../media/', appjs)
open(OUT + '/index.html', 'w', encoding='utf-8').write(html)
open(OUT + '/app.js', 'w', encoding='utf-8').write(appjs)
if not SUB: open(OUT + '/favicon.svg', 'w').write('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 40 40"><rect width="40" height="40" rx="11" fill="#C8F45A"/><text x="20" y="28" font-family="Arial" font-weight="900" font-size="22" text-anchor="middle" fill="#07080C">R</text></svg>')
if not SUB:
    open(OUT + '/robots.txt', 'w').write(f'User-agent: *\nAllow: /\n\nSitemap: {SITE}/sitemap.xml\n')
    import datetime
    today = datetime.date.today().isoformat()
    open(OUT + '/sitemap.xml', 'w').write('<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n'
        + ''.join(f'  <url><loc>{SITE}/{p}</loc><lastmod>{today}</lastmod></url>\n' for p in ('', 'negishut.html', 'privacy.html')) + '</urlset>\n')
# The page is built by JavaScript in the browser. Tools that read only the raw file (many AI tools)
# would see an empty page, so the first render is saved into index.html ("pre-rendering").
import subprocess
subprocess.run([sys.executable, ROOT + '/tools/prerender.py', OUT], check=True)
print('built', OUT)

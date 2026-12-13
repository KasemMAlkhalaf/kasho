/* Kasho customer app: menu → cart → order → follow it / pay with Teryaq Bank.
   One file, no build step. Everything the customer sees comes from /api/public. */
(() => {
  const root = document.getElementById('app');
  const MODE = root.dataset.mode;           // restaurant | table | order
  const KEY = root.dataset.key;             // slug | table qr | order token
  const STATIC = root.dataset.static;
  const API = '/api/public';

  const S = {
    page: null, menu: null, items: {}, groups: {}, cart: [], tab: 'menu', cat: null,
    kind: null, pay: null, form: JSON.parse(localStorage.getItem('kasho.me') || '{}'),
    sheet: null, err: '', busy: false, track: null, billPay: null, timer: null,
  };
  const cartKey = 'kasho.cart.' + MODE + '.' + KEY;
  try { S.cart = JSON.parse(localStorage.getItem(cartKey) || '[]'); } catch { S.cart = []; }

  // ---------- helpers ----------
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const money = (v) => Math.round(Number(v) || 0).toLocaleString('en');
  const syp = (v) => `${money(v)} <small>ل.س</small>`;
  const $ = (sel) => root.querySelector(sel);
  const toast = (msg) => {
    const t = document.createElement('div');
    t.className = 'toast'; t.textContent = msg; document.body.appendChild(t);
    setTimeout(() => t.remove(), 2600);
  };
  async function call(path, opts = {}) {
    const res = await fetch(API + path, {
      method: opts.method || 'GET',
      headers: opts.body ? { 'Content-Type': 'application/json' } : {},
      body: opts.body ? JSON.stringify(opts.body) : undefined,
    });
    let data = {};
    try { data = await res.json(); } catch { /* empty */ }
    if (!res.ok) throw new Error(errorText(data) || (res.status === 429 ? 'كتير طلبات ورا بعض، استنى دقيقة.' : 'صار خطأ، جرّب كمان مرة.'));
    return data;
  }
  function errorText(d) {
    if (!d) return '';
    if (typeof d === 'string') return d;
    if (Array.isArray(d)) return d.map(errorText).join(' ');
    if (d.detail) return errorText(d.detail);
    return Object.values(d).map(errorText).join(' ');
  }
  const saveCart = () => localStorage.setItem(cartKey, JSON.stringify(S.cart));
  const myOrders = () => JSON.parse(localStorage.getItem('kasho.orders') || '[]');
  function rememberOrder(token) {
    const list = [token, ...myOrders().filter((t) => t !== token)].slice(0, 10);
    localStorage.setItem('kasho.orders', JSON.stringify(list));
  }

  // ---------- load ----------
  async function boot() {
    try {
      if (MODE === 'order') {
        S.track = await call(`/orders/${KEY}`);
        renderTrack();
        poll(() => `/orders/${KEY}`, (d) => { S.track = d; renderTrack(); }, () => !finished(S.track));
        return;
      }
      S.page = await call(MODE === 'table' ? `/t/${KEY}` : `/r/${KEY}`);
      S.menu = S.page.menu;
      for (const g of S.menu.modifier_groups) S.groups[g.id] = g;
      for (const c of S.menu.categories) for (const i of c.items) S.items[i.id] = i;
      S.cart = S.cart.filter((l) => S.items[l.item]);
      const r = S.page.restaurant;
      S.kind = MODE === 'table' ? 'table' : r.ways[0] || null;
      S.pay = r.pay[0] || null;
      document.title = r.name + ' · اطلب';
      render();
    } catch (e) {
      root.innerHTML = `<div class="loading"><div><img src="${STATIC}icon-192.png" alt=""><p>${esc(e.message)}</p></div></div>`;
    }
  }

  function poll(path, onData, keepGoing, every = 4000) {
    clearInterval(S.timer);
    S.timer = setInterval(async () => {
      if (document.hidden) return;
      try {
        const d = await call(path());
        onData(d);
        if (!keepGoing(d)) clearInterval(S.timer);
      } catch { /* the next tick tries again */ }
    }, every);
  }

  // ---------- menu ----------
  function render() {
    const r = S.page.restaurant;
    const count = S.cart.reduce((n, l) => n + l.qty, 0);
    const bill = S.page.bill;
    const head = `
      <div class="top">
        <h1>${esc(r.name)}</h1>
        <div class="sub">${esc([r.address, r.phone].filter(Boolean).join(' · '))}</div>
        ${MODE === 'table' ? `<div class="badge">🍽️ طاولة ${esc(S.page.table.name)}</div>` : ''}
        ${r.message ? `<div class="msg">${esc(r.message)}</div>` : ''}
      </div>
      ${!r.ordering ? `<div class="note">${MODE === 'table' ? 'الطلب من الموبايل متوقف هلق. فيك تتفرج عالمنيو واطلب من الجرسون.' : 'المطعم ما عم يستقبل طلبات أونلاين هلق. فيك تتفرج عالمنيو.'}</div>` : ''}
      ${bill ? `<div class="seg"><button data-tab="menu" class="${S.tab === 'menu' ? 'on' : ''}">المنيو</button>
        <button data-tab="bill" class="${S.tab === 'bill' ? 'on' : ''}">فاتورة الطاولة${bill.orders ? ` (${syp(bill.due).replace(/<[^>]+>/g, '')})` : ''}</button></div>` : ''}
      ${myOrders().length && MODE !== 'table' ? `<div class="mine"><a href="/o/${myOrders()[0]}">📦 آخر طلب إلك</a></div>` : ''}`;

    let body;
    if (S.tab === 'bill') body = billView();
    else {
      const cats = S.menu.categories.filter((c) => c.items.length);
      body = `<div class="cats">${cats.map((c) => `<button data-cat="${c.id}" class="${S.cat === c.id ? 'on' : ''}">${esc(c.name)}</button>`).join('')}</div>
        ${cats.map((c) => `<h2 class="cat" id="c${c.id}">${esc(c.name)}</h2>${c.items.map(itemCard).join('')}`).join('')}
        <div class="foot"><img src="${STATIC}icon-192.png" alt=""> بيشتغل على كاشو</div>`;
    }
    const barBtn = S.tab === 'bill' ? '' : count ? `<button class="big" data-open="cart"><span>عرض السلة</span><span class="n">${count}</span><span>${money(cartTotal())} ل.س</span></button>` : '';
    root.innerHTML = `<div class="wrap">${head}${body}</div>${barBtn ? `<div class="bar"><div class="in">${barBtn}</div></div>` : ''}`;
    if (S.sheet) renderSheet();
  }

  function inCart(id) { return S.cart.filter((l) => l.item === id).reduce((n, l) => n + l.qty, 0); }

  function itemCard(i) {
    const off = !i.is_available;
    const from = i.sizes.length ? Math.min(...i.sizes.map((s) => Number(s.price))) : i.price;
    const n = inCart(i.id);
    return `<div class="item ${off ? 'off' : ''}" data-item="${i.id}">
      <div class="ph" style="${i.image ? `background-image:url('${esc(i.image)}')` : ''}">${i.image ? '' : esc(i.name[0])}</div>
      <div class="bd"><b>${esc(i.name)}</b>${i.description ? `<div class="ds">${esc(i.description)}</div>` : ''}
        <div class="ft"><span class="price">${i.sizes.length ? '<small>من </small>' : ''}${syp(from)}</span>
          ${off ? '<small>مو متوفر هلق</small>' : S.page.restaurant.ordering ? `<span class="row">${n ? `<span class="inq">${n}</span>` : ''}<button class="add" data-item="${i.id}" aria-label="أضف">+</button></span>` : ''}</div>
      </div></div>`;
  }

  // ---------- item sheet ----------
  function openItem(id) {
    const i = S.items[id];
    if (!i || !i.is_available || !S.page.restaurant.ordering) return;
    const mods = {};
    for (const gid of i.modifier_groups) mods[gid] = [];
    S.sheet = { type: 'item', i, size: i.sizes[0]?.id || null, mods, qty: 1, note: '' };
    renderSheet();
  }

  function unitPrice(sh) {
    const i = sh.i;
    let p = Number(sh.size ? i.sizes.find((s) => s.id === sh.size).price : i.price);
    for (const gid in sh.mods) for (const mid of sh.mods[gid]) p += Number(S.groups[gid].modifiers.find((m) => m.id === mid)?.price || 0);
    return p;
  }

  function itemSheet(sh) {
    const i = sh.i;
    const groups = i.modifier_groups.map((g) => S.groups[g]).filter((g) => g && g.modifiers.length);
    const missing = groups.find((g) => sh.mods[g.id].length < g.min_select);
    return `${i.image ? `<div class="hero" style="background-image:url('${esc(i.image)}')"></div>` : ''}
      <div class="pad"><button class="x" data-close>✕</button><h3>${esc(i.name)}</h3>
      ${i.description ? `<div class="ds" style="color:var(--soft)">${esc(i.description)}</div>` : ''}
      ${i.sizes.length ? `<div class="grp"><div class="t">الحجم</div>${i.sizes.map((s) => `
        <div class="opt ${sh.size === s.id ? 'on' : ''}" data-size="${s.id}"><i class="dot"></i><span>${esc(s.name)}</span><em>${money(s.price)}</em></div>`).join('')}</div>` : ''}
      ${groups.map((g) => {
        const one = g.max_select === 1;
        const rule = g.min_select ? (g.min_select === g.max_select ? `لازم ${g.min_select}` : `من ${g.min_select} لـ ${g.max_select}`) : `اختياري${g.max_select > 1 ? ` · لحد ${g.max_select}` : ''}`;
        return `<div class="grp"><div class="t">${esc(g.name)} <small>${rule}</small></div>${g.modifiers.map((m) => `
          <div class="opt ${one ? '' : 'box'} ${sh.mods[g.id].includes(m.id) ? 'on' : ''}" data-mod="${g.id}:${m.id}"><i class="dot"></i><span>${esc(m.name)}</span>${Number(m.price) ? `<em>+${money(m.price)}</em>` : ''}</div>`).join('')}</div>`;
      }).join('')}
      <label class="f">ملاحظة للمطبخ</label><input class="in" data-note value="${esc(sh.note)}" placeholder="مثلاً: بلا بصل" maxlength="200">
      <div class="row" style="margin-top:16px"><div class="qty"><button data-q="1">+</button><b>${sh.qty}</b><button data-q="-1">−</button></div>
        <button class="big grow" data-addline ${missing ? 'disabled' : ''}><span>${missing ? `اختار من «${esc(missing.name)}»` : 'أضف للسلة'}</span><span>${money(unitPrice(sh) * sh.qty)} ل.س</span></button></div>
      </div>`;
  }

  // ---------- cart sheet ----------
  function cartTotal() {
    return S.cart.reduce((t, l) => t + l.unit * l.qty, 0);
  }

  function cartSheet() {
    const r = S.page.restaurant;
    const sub = cartTotal();
    const fee = S.kind === 'delivery' ? Number(r.delivery_fee) : 0;
    const f = S.form;
    const kinds = { pickup: ['🛍️ استلام', 'بتجي تاخدو'], delivery: ['🛵 توصيل', fee ? `أجرة ${money(r.delivery_fee)}` : 'لعندك'] };
    const pays = { teryaq: ['ترياق بنك', 'ادفع هلق من محفظتك'], restaurant: [MODE === 'table' ? 'عند الكاشير' : (S.kind === 'delivery' ? 'عند الاستلام' : 'بالمطعم'), 'كاش أو بطاقة'] };
    return `<div class="pad"><button class="x" data-close>✕</button><h3>السلة</h3>
      ${S.cart.map((l, n) => `<div class="line"><div class="grow"><b>${esc(l.name)}</b><small>${esc([l.sizeName, ...l.modNames].filter(Boolean).join(' · '))}${l.note ? ` · ${esc(l.note)}` : ''}</small><small>${money(l.unit * l.qty)} ل.س</small></div>
        <div class="qty"><button data-cq="${n}:1">+</button><b>${l.qty}</b><button data-cq="${n}:-1">${l.qty === 1 ? '🗑' : '−'}</button></div></div>`).join('')}
      ${MODE !== 'table' && r.ways.length > 1 ? `<label class="f">كيف بدك ياه؟</label><div class="choice">${r.ways.map((k) => `<div class="opt ${S.kind === k ? 'on' : ''}" data-kind="${k}"><b>${kinds[k][0]}</b><em>${kinds[k][1]}</em></div>`).join('')}</div>` : ''}
      ${MODE !== 'table' ? `<label class="f">الاسم</label><input class="in" data-f="name" value="${esc(f.name || '')}" autocomplete="name" maxlength="80">
        <label class="f">رقم الموبايل</label><input class="in" data-f="phone" value="${esc(f.phone || '')}" inputmode="tel" dir="ltr" autocomplete="tel" maxlength="20" placeholder="09xxxxxxxx">
        ${S.kind === 'delivery' ? `<label class="f">العنوان بالتفصيل</label><textarea class="in" data-f="address" rows="2" maxlength="250" placeholder="المنطقة، الشارع، البناية، الطابق">${esc(f.address || '')}</textarea>` : ''}`
        : `<label class="f">اسمك (اختياري)</label><input class="in" data-f="name" value="${esc(f.name || '')}" maxlength="80">`}
      <label class="f">ملاحظة</label><input class="in" data-f="note" value="${esc(f.note || '')}" maxlength="250">
      ${r.pay.length ? `<label class="f">الدفع</label><div class="choice">${r.pay.map((p) => `<div class="opt ${S.pay === p ? 'on' : ''}" data-pay="${p}"><b>${p === 'teryaq' ? '💳 ' : '💵 '}${pays[p][0]}</b><em>${pays[p][1]}</em></div>`).join('')}</div>` : ''}
      <div class="sum"><div><span>المجموع</span><span>${syp(sub)}</span></div>
        ${fee ? `<div><span>التوصيل</span><span>${syp(fee)}</span></div>` : ''}
        <div class="tot"><span>الإجمالي</span><span>${syp(sub + fee)}</span></div></div>
      ${S.kind === 'delivery' && Number(r.min_order) > sub ? `<div class="err">أقل طلب للتوصيل ${money(r.min_order)} ل.س.</div>` : ''}
      ${MODE === 'table' && r.approval && S.pay !== 'teryaq' ? '<p style="color:var(--soft);font-size:13px">الطلب بيوصل للكاشير ليأكّدو، وبعدين بيدخل عالمطبخ.</p>' : ''}
      ${S.err ? `<div class="err">${esc(S.err)}</div>` : ''}
      <div style="margin-top:14px"><button class="big ${S.pay === 'teryaq' ? 'teryaq' : ''}" data-send ${S.busy || !S.cart.length ? 'disabled' : ''}>
        ${S.busy ? '<span class="spin"></span>' : `<span>${S.pay === 'teryaq' ? 'اطلب وادفع بترياق بنك' : 'أرسل الطلب'}</span><span>${money(sub + fee)} ل.س</span>`}</button></div>
    </div>`;
  }

  function renderSheet() {
    let el = document.querySelector('.shade');
    if (!S.sheet) { el?.remove(); return; }
    const html = S.sheet.type === 'item' ? itemSheet(S.sheet) : S.sheet.type === 'cart' ? cartSheet() : S.sheet.html();
    if (!el) {
      el = document.createElement('div');
      el.className = 'shade';
      el.innerHTML = '<div class="sheet"></div>';
      document.body.appendChild(el);
      el.addEventListener('click', onClick);
      el.addEventListener('input', onInput);
    }
    const sheet = el.querySelector('.sheet');
    const top = sheet.scrollTop;
    const focus = document.activeElement?.dataset?.f;
    sheet.innerHTML = html;
    sheet.scrollTop = top;
    if (focus) { const i = sheet.querySelector(`[data-f="${focus}"]`); i?.focus(); i?.setSelectionRange?.(i.value.length, i.value.length); }
  }

  function closeSheet() { S.sheet = null; S.err = ''; renderSheet(); render(); }

  // ---------- sending ----------
  async function send() {
    const r = S.page.restaurant;
    const f = S.form;
    S.err = '';
    if (MODE !== 'table' && (!f.name || (f.phone || '').replace(/\D/g, '').length < 9)) { S.err = 'اكتب اسمك ورقم موبايلك.'; return renderSheet(); }
    if (S.kind === 'delivery' && (f.address || '').trim().length < 5) { S.err = 'اكتب عنوان التوصيل بالتفصيل.'; return renderSheet(); }
    if (!S.pay) { S.err = 'ما في طريقة دفع متاحة.'; return renderSheet(); }
    S.busy = true; renderSheet();
    try {
      const body = {
        lines: S.cart.map((l) => ({ item: l.item, size: l.size, modifiers: l.mods, qty: l.qty, note: l.note })),
        name: f.name || '', phone: f.phone || '', address: S.kind === 'delivery' ? f.address || '' : '', note: f.note || '', pay: S.pay,
      };
      if (MODE !== 'table') body.kind = S.kind;
      const t = await call(MODE === 'table' ? `/t/${KEY}/orders` : `/r/${r.slug}/orders`, { method: 'POST', body });
      localStorage.setItem('kasho.me', JSON.stringify({ name: f.name, phone: f.phone, address: f.address }));
      S.cart = []; saveCart(); f.note = '';
      rememberOrder(t.token);
      location.href = `/o/${t.token}`;
    } catch (e) {
      S.err = e.message; S.busy = false; renderSheet();
    }
  }

  // ---------- table bill ----------
  function billView() {
    const b = S.page.bill;
    const r = S.page.restaurant;
    if (!b.orders) return '<div class="card"><div class="state"><div class="ic">🧾</div><h2>ما في شي عالطاولة لسا</h2><p>اطلب من المنيو أو من الجرسون.</p></div></div>';
    const canPay = r.pay.includes('teryaq') && Number(b.due) > 0;
    return `<div class="card"><h3 style="margin:0 0 6px">فاتورة طاولة ${esc(S.page.table.name)}</h3>
      ${b.lines.map((l) => `<div class="line"><div class="grow"><b>${esc(l.name)}</b>${l.size ? `<small>${esc(l.size)}</small>` : ''}</div><span>${l.qty} ×</span><b>${money(l.line_total)}</b></div>`).join('')}
      <div class="sum"><div class="tot"><span>${Number(b.due) < Number(b.total) ? 'الباقي' : 'المطلوب'}</span><span>${syp(b.due)}</span></div></div>
      ${S.billPay ? payBox(S.billPay, true) : canPay ? '<div style="margin-top:14px"><button class="big teryaq" data-billpay>ادفع الفاتورة بترياق بنك</button></div>' : '<p style="color:var(--soft);text-align:center">ادفع عند الكاشير.</p>'}
    </div>`;
  }

  async function payBill() {
    try {
      S.billPay = await call(`/t/${KEY}/bill/pay`, { method: 'POST' });
      render();
      poll(() => `/t/${KEY}/bill/pay/${S.billPay.id}`, (d) => {
        S.billPay = d; S.page.bill = d.bill;
        if (d.status === 'succeeded') { toast('انوصلت الدفعة، شكراً! 🙏'); S.billPay = { ...d, done: true }; }
        render();
      }, (d) => d.status === 'pending');
    } catch (e) { toast(e.message); }
  }

  // ---------- Teryaq pay box ----------
  // The bank's payment id (pi_…): its app takes it typed or pasted, which is
  // the only way where there is no camera (the bank's web app, a computer).
  const payCode = (p) => String(p.qr_payload || '').split('/').pop();

  async function copyCode(text, btn) {
    try { await navigator.clipboard.writeText(text); }
    catch { const box = btn.parentNode.querySelector('[data-codebox]'); box.select(); document.execCommand('copy'); }
    toast('انسخ رمز الدفع ✓');
  }

  function payBox(p, bill = false) {
    if (p.status === 'succeeded') return `<div class="state"><div class="ic">✅</div><h2>اندفع ${money(p.amount)} ل.س</h2><p>من محفظة ترياق بنك</p></div>`;
    if (p.status !== 'pending') return `<div class="state"><div class="ic">⌛</div><h2>${p.status === 'expired' ? 'خلصت مهلة الدفع' : 'انلغى طلب الدفع'}</h2>
      <p>ما انسحب شي من محفظتك.</p></div>${bill ? '<button class="big teryaq" data-billpay>جرّب مرة تانية</button>' : '<button class="big teryaq" data-retry>ادفع مرة تانية</button>'}`;
    const qr = `/api/public/qr.svg?d=${encodeURIComponent(p.qr_payload)}`;
    const mins = Math.max(0, Math.round((new Date(p.expires_at) - Date.now()) / 60000));
    return `<div class="pay"><div class="brand">💳 ترياق بنك</div><div class="amt">${syp(p.amount)}</div>
      <a class="big teryaq" href="${esc(p.qr_payload)}" style="text-decoration:none">افتح تطبيق ترياق بنك وادفع</a>
      <img class="qr" src="${qr}" alt="QR">
      <div class="code"><span>رمز الدفع</span><input readonly dir="ltr" value="${esc(payCode(p))}" data-codebox><button data-copy="${esc(payCode(p))}">نسخ</button></div>
      <div class="hint">امسح الرمز من تطبيق ترياق بنك، أو انسخ رمز الدفع والصقو بـ «دفع QR».<br>
        <span class="spin"></span> عم نستنى الدفع… ${mins ? `(المهلة ${mins} دقيقة)` : ''}</div></div>`;
  }

  // ---------- tracking ----------
  const finished = (t) => ['rejected', 'cancelled', 'done'].includes(t.stage) || (t.stage === 'expired' && t.payment?.status !== 'pending');

  function renderTrack() {
    const t = S.track;
    const steps = [['accepted', 'انقبل'], ['preparing', 'عم يتحضّر'], ['ready', 'جاهز'], ['done', t.kind === 'delivery' ? 'انبعت' : 'انسلّم']];
    const at = { new: 0, accepted: 0, preparing: 1, ready: 2, done: 3 }[t.stage];
    const kitchenStage = t.stage === 'new' ? 'accepted' : t.stage;
    let state;
    if (t.stage === 'awaiting_payment' || (t.stage === 'expired' && t.pay === 'teryaq')) state = t.payment ? payBox(t.payment) : '';
    else if (t.stage === 'pending') state = `<div class="state"><div class="ic">⏳</div><h2>وصل طلبك للمطعم</h2><p>عم يستنى تأكيد الكاشير…</p></div>`;
    else if (t.stage === 'rejected') state = `<div class="state"><div class="ic">😕</div><h2>المطعم ما قدر ياخد الطلب</h2><p>${esc(t.reject_reason || 'تواصل مع المطعم إذا بدك.')}</p></div>`;
    else if (t.stage === 'cancelled') state = `<div class="state"><div class="ic">✖️</div><h2>انلغى الطلب</h2>${t.pay === 'teryaq' ? '<p>المبلغ رجع على محفظتك بترياق بنك.</p>' : ''}</div>`;
    else {
      const head = { new: ['👍', 'انقبل طلبك'], preparing: ['👨‍🍳', 'عم يتحضّر'], ready: ['🔔', t.kind === 'table' ? 'جاهز، جاي لعندك' : t.kind === 'delivery' ? 'جاهز وطالع للتوصيل' : 'جاهز، فيك تجي تاخدو'], done: ['🎉', 'صحتين وعافية'] }[t.stage];
      state = `<div class="state"><div class="ic">${head[0]}</div><h2>${head[1]}</h2>${t.number ? '<p>رقم الطلب</p><div class="num">#' + t.number + '</div>' : ''}
        ${t.paid ? '<p style="margin-top:8px;color:var(--ok);font-weight:700">✓ مدفوع</p>' : ''}</div>
        <div class="steps">${steps.map(([k, l], n) => `<div class="${n < at || t.stage === 'done' ? 'done' : k === kitchenStage ? 'now' : ''}"><i>${n < at || t.stage === 'done' ? '✓' : ''}</i>${l}</div>`).join('')}</div>`;
    }
    root.innerHTML = `<div class="wrap">
      <div class="top"><h1>${esc(t.restaurant)}</h1><div class="sub">${esc(t.kind_label)}${t.table ? ` · طاولة ${esc(t.table)}` : ''}${t.name ? ` · ${esc(t.name)}` : ''}</div></div>
      <div class="card">${state}</div>
      <div class="card"><h3 style="margin:0 0 4px">طلبك</h3>
        ${t.lines.map((l) => `<div class="line"><div class="grow"><b>${esc(l.name)}</b><small>${esc([l.size, ...(l.modifiers || [])].filter(Boolean).join(' · '))}</small></div><span>${l.qty} ×</span><b>${money(l.line_total)}</b></div>`).join('')}
        <div class="sum">${Number(t.delivery_fee) ? `<div><span>التوصيل</span><span>${syp(t.delivery_fee)}</span></div>` : ''}
          <div class="tot"><span>الإجمالي</span><span>${syp(t.total)}</span></div></div></div>
      <div class="mine"><a href="${esc(t.back)}">← رجوع للمنيو</a></div>
      <div class="foot"><img src="${STATIC}icon-192.png" alt=""> بيشتغل على كاشو</div></div>`;
  }

  async function retryPay() {
    try {
      S.track = await call(`/orders/${KEY}/pay`, { method: 'POST' });
      renderTrack();
      poll(() => `/orders/${KEY}`, (d) => { S.track = d; renderTrack(); }, () => !finished(S.track));
    } catch (e) { toast(e.message); }
  }

  // ---------- events ----------
  function onInput(e) {
    const t = e.target;
    if (t.dataset.f !== undefined) S.form[t.dataset.f] = t.value;
    if (t.dataset.note !== undefined && S.sheet) S.sheet.note = t.value;
  }

  function onClick(e) {
    const t = e.target.closest('[data-item],[data-open],[data-close],[data-size],[data-mod],[data-q],[data-addline],[data-cq],[data-kind],[data-pay],[data-send],[data-cat],[data-tab],[data-billpay],[data-retry],[data-copy],[data-codebox]');
    if (e.target.classList.contains('shade')) return closeSheet();
    if (!t) return;
    const d = t.dataset;
    const sh = S.sheet;
    if (d.close !== undefined) return closeSheet();
    if (d.retry !== undefined) return retryPay();
    if (d.copy) return copyCode(d.copy, t);
    if (d.codebox !== undefined) return t.select();
    if (d.billpay !== undefined) return payBill();
    if (d.tab) { S.tab = d.tab; return render(); }
    if (d.cat) { S.cat = Number(d.cat); document.getElementById('c' + d.cat)?.scrollIntoView({ behavior: 'smooth' }); return render(); }
    if (d.open === 'cart') { S.sheet = { type: 'cart' }; return renderSheet(); }
    if (d.send !== undefined) return send();
    if (d.kind) { S.kind = d.kind; return renderSheet(); }
    if (d.pay) { S.pay = d.pay; return renderSheet(); }
    if (d.cq) {
      const [n, by] = d.cq.split(':').map(Number);
      S.cart[n].qty += by;
      if (S.cart[n].qty <= 0) S.cart.splice(n, 1);
      saveCart();
      if (!S.cart.length) return closeSheet();
      render(); return renderSheet();
    }
    if (sh?.type === 'item') {
      if (d.size) { sh.size = Number(d.size); return renderSheet(); }
      if (d.mod) {
        const [g, m] = d.mod.split(':').map(Number);
        const max = S.groups[g].max_select;
        const list = sh.mods[g];
        if (list.includes(m)) list.splice(list.indexOf(m), 1);
        else if (max === 1) sh.mods[g] = [m];
        else if (list.length < max) list.push(m);
        else toast(`لحد ${max} من «${S.groups[g].name}»`);
        return renderSheet();
      }
      if (d.q) { sh.qty = Math.max(1, Math.min(50, sh.qty + Number(d.q))); return renderSheet(); }
      if (d.addline !== undefined) {
        const i = sh.i;
        const mods = Object.values(sh.mods).flat();
        const line = {
          item: i.id, name: i.name, size: sh.size, sizeName: sh.size ? i.sizes.find((s) => s.id === sh.size).name : '',
          mods, modNames: mods.map((m) => Object.values(S.groups).flatMap((g) => g.modifiers).find((x) => x.id === m)?.name),
          note: sh.note.trim(), qty: sh.qty, unit: unitPrice(sh),
        };
        const same = S.cart.find((l) => l.item === line.item && l.size === line.size && l.note === line.note && JSON.stringify(l.mods) === JSON.stringify(line.mods));
        if (same) same.qty += line.qty; else S.cart.push(line);
        saveCart();
        toast(`انضاف «${i.name}»`);
        return closeSheet();
      }
    }
    if (d.item) return openItem(Number(d.item));
  }

  root.addEventListener('click', onClick);
  root.addEventListener('input', onInput);
  boot();
})();

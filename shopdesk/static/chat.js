const $ = id => document.getElementById(id);
const memory = { get: () => { try { return sessionStorage.getItem('chat'); } catch { return null; } }, set: v => { try { sessionStorage.setItem('chat', v); } catch { /* private mode */ } } };
let chat = memory.get(), shown = 0, busy = false;

async function api(path, options) {
  const r = await fetch(path, options);
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw Object.assign(new Error(typeof data.detail === 'string' ? data.detail : 'Something went wrong. Please try again.'), { status: r.status });
  return data;
}
function bubble(role, text, note) {
  const el = document.createElement('div');
  el.className = 'msg ' + role;
  el.textContent = text;
  if (note) { const s = document.createElement('small'); s.textContent = note; el.append(s); }
  $('log').append(el);
  $('log').scrollTop = $('log').scrollHeight;
  return el;
}
function note(m) {
  if (m.role === 'staff') return 'A colleague';
  return m.sources.length ? 'From our rules: ' + m.sources.map(s => s.split('#')[1].replaceAll('-', ' ')).join(', ') : '';
}
function show(data) {
  $('start').hidden = $('start').hidden || data.messages.length > 0;
  for (const m of data.messages) if (m.id > shown) { bubble(m.role, m.body, note(m)); shown = m.id; }
  $('notice').hidden = data.state !== 'handed_off';
  $('notice').textContent = 'A colleague has this chat and answers here.';
}
async function send(text) {
  if (busy || !text.trim()) return;
  busy = true; $('send').disabled = true; $('start').hidden = true;
  const mine = bubble('customer', text), typing = bubble('agent typing', 'Writing…');
  try {
    if (!chat) { chat = (await api('/api/chats', { method: 'POST' })).id; memory.set(chat); }
    const data = await api(`/api/chats/${chat}/messages`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ text }) });
    mine.remove(); typing.remove(); show(data);
  } catch (e) {
    mine.remove(); typing.remove(); $('text').value = text;
    $('notice').hidden = false; $('notice').textContent = e.message;
  }
  busy = false; $('send').disabled = false; $('text').focus();
}
async function refresh() {
  if (!chat || busy || document.hidden) return;
  try { const data = await api(`/api/chats/${chat}`); if (!busy) show(data); }
  catch (e) { if (e.status === 404) { chat = null; } }
}
$('form').addEventListener('submit', e => { e.preventDefault(); const t = $('text').value; $('text').value = ''; send(t); });
$('start').addEventListener('click', e => { if (e.target.tagName === 'BUTTON') send(e.target.textContent); });
refresh(); setInterval(refresh, 4000);

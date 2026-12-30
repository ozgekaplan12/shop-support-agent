const $ = id => document.getElementById(id);
let key = '', open = null, drawn = '';
function el(tag, props = {}, ...children) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...children.filter(c => c !== null && c !== undefined)); return e;
}
async function api(path, body) {
  const r = await fetch('/api/staff' + path, { method: body ? 'POST' : 'GET', headers: { Authorization: 'Bearer ' + key, 'Content-Type': 'application/json' }, body: body && JSON.stringify(body) });
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Something went wrong');
  return data;
}
const act = fn => async () => { $('error').textContent = ''; try { await fn(); await refresh(true); } catch (e) { $('error').textContent = e.message; } };
const opener = (id, label) => el('button', { className: 'link', textContent: label, onclick: act(async () => { open = id; }) });
const empty = text => el('p', { className: 'soft', textContent: text });
function returnRow(r) {
  const row = el('div', { className: 'row' }, el('strong', { textContent: `${r.quantity} × ${r.item}, ${Number(r.amount).toFixed(2)} EUR` }), el('br'),
    el('small', { textContent: `${r.customer}, order ${r.number}. Reason: ${r.reason}` }));
  const acts = el('div', { className: 'acts' });
  if (r.status === 'pending') {
    const decide = decision => act(() => api('/returns/' + r.id, { decision, by: $('by').value }));
    acts.append(el('button', { textContent: 'Approve', onclick: decide('approved') }), el('button', { className: 'quiet', textContent: 'Reject', onclick: decide('rejected') }));
  } else acts.append(el('small', { textContent: `${r.status} by ${r.decided_by}` }));
  if (r.session_id) acts.append(opener(r.session_id, 'Open chat'));
  row.append(acts); return row;
}
function view(chat) {
  const box = $('view'); box.replaceChildren(el('h2', { textContent: 'Chat' }));
  for (const m of chat.messages) box.append(el('div', { className: 'msg ' + m.role }, m.body, el('small', { textContent: m.role + (m.sources.length ? ', sources: ' + m.sources.join(', ') : '') })));
  if (chat.state === 'handed_off') {
    const text = el('input', { placeholder: 'Answer the customer', maxLength: 2000 });
    text.setAttribute('aria-label', 'Answer the customer');
    box.append(text, el('div', { className: 'row acts' }, el('button', { textContent: 'Send', onclick: act(() => api(`/chats/${open}/messages`, { text: text.value })) }), ' ',
      el('button', { className: 'quiet', textContent: 'Give back to the agent', onclick: act(() => api(`/chats/${open}/close`, {})) })));
  }
  box.append(el('h2', { textContent: 'What the agent did' }));
  if (!chat.steps.length) box.append(empty('No steps yet.'));
  for (const s of chat.steps) {
    const bad = s.kind !== 'tool';
    box.append(el('div', { className: 'step' }, el('strong', { className: bad ? 'stop' : '', textContent: s.kind === 'reply_rejected' ? 'Reply stopped by the checks' : bad ? 'Model problem' : s.name }),
      el('pre', { textContent: JSON.stringify(s.args) + '\n→ ' + JSON.stringify(s.result, null, 1) })));
  }
}
async function refresh(force) {
  const data = await api('/desk');
  const chat = open ? await api('/chats/' + open) : null;
  const now = JSON.stringify([data, chat]);
  if (!force && (now === drawn || document.activeElement?.closest('#view input'))) return;
  drawn = now;
  $('returns').replaceChildren(...(data.returns.length ? data.returns.map(returnRow) : [empty('No returns yet.')]));
  $('handoffs').replaceChildren(...(data.handoffs.length ? data.handoffs.map(h => el('div', { className: 'row' }, opener(h.session_id, h.customer || 'Not verified'), el('br'), el('small', { textContent: h.reason }))) : [empty('Nobody is waiting.')]));
  $('chats').replaceChildren(...(data.chats.length ? data.chats.map(c => el('div', { className: 'row' }, opener(c.id, `${c.customer || 'Not verified'}, ${c.messages} messages`), ' ', c.state === 'handed_off' ? el('span', { className: 'tag', textContent: 'with a person' }) : null)) : [empty('No chats yet.')]));
  if (chat) view(chat);
}
$('login').addEventListener('submit', async e => {
  e.preventDefault(); key = $('key').value;
  try { await refresh(true); $('login').hidden = true; $('desk').hidden = false; setInterval(() => refresh().catch(() => {}), 4000); }
  catch (err) { $('wrong').textContent = err.message; }
});

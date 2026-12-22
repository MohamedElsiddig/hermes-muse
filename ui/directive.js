// The Desktop card of one Muse notice (K13-T22). Its attributes are untrusted: only a card id is taken from them,
// and everything it shows is what GET /notices/{id} returns, as text.
const MUSE_CARD_CSS = `
.muse-root.muse-notice-card{max-width:68ch;margin:0;padding:12px 16px;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) + 2px);background:var(--muse-card);--muse-ctl:44px}
.muse-notice-card p{margin:0 0 8px;white-space:pre-wrap}
.muse-notice-card .muse-btn{min-width:44px}
`;
function museNoticeId(attrs) {
  const id = attrs && attrs.notice_id;
  return typeof id === 'string' && /^[A-Za-z0-9_-]{1,64}$/.test(id) ? id : null;
}
// Only the two request bodies the route takes from a button: {action} or {choice}.
function museNoticeActions(actions) {
  return (Array.isArray(actions) ? actions : []).filter(a => a && typeof a.label === 'string' && a.body
    && Object.keys(a.body).length === 1 && typeof (a.body.action ?? a.body.choice) === 'string');
}
function makeMuseNoticeCard(React, useScope, request) {
  const h = React.createElement;
  return function MuseNoticeCard({attrs}) {
    const scope = useScope();
    const id = museNoticeId(attrs);
    const [card, setCard] = React.useState(null);
    const [failed, setFailed] = React.useState('');
    const [message, setMessage] = React.useState('');
    const [busy, setBusy] = React.useState(false);
    const pressing = React.useRef(false);
    const token = React.useRef(0);
    async function load() {
      const mine = ++token.current;
      setFailed('');
      try {
        const value = await request('/notices/' + id, scope);
        if (mine === token.current && scope.current()) setCard(value);
      } catch (e) {
        if (mine === token.current) setFailed(museErrorText(e));
      }
    }
    React.useEffect(() => {
      if (!id) return;
      setCard(null); setMessage('');
      load();
      return () => { token.current++; };
    }, [id, scope.key]);
    // The card can be drawn a moment before its delivery is recorded: look once more.
    const unconfirmed = card && (card.status === 'sending' || card.status === 'unknown');
    React.useEffect(() => {
      if (!unconfirmed) return;
      const timer = setTimeout(load, 3000);
      return () => clearTimeout(timer);
    }, [unconfirmed, scope.key]);
    async function press(body) {
      if (pressing.current) return;
      pressing.current = true; setBusy(true); setMessage(''); setFailed('');
      let note = '', error = '';
      try {
        const out = await request('/notices/' + id + '/answer', scope, {method: 'POST', body});
        note = out && out.result === 'unchanged' ? 'Already saved.' : 'Saved.';
      } catch (e) {
        error = museErrorText(e);
      }
      await load();
      pressing.current = false; setBusy(false); setMessage(note);
      if (error) setFailed(error);
    }
    if (!id) return h('p', null, 'This Muse card is not readable here.');
    const line = (label, value) => value ? h('p', {className: 'muse-row-meta'}, label + ': ' + value) : null;
    return h('div', {className: 'muse-root muse-notice-card', role: 'group', 'aria-label': 'Muse notice', 'aria-busy': busy || !card},
      h('style', null, MUSE_CSS + MUSE_CARD_CSS),
      card ? h('p', null, card.text) : failed ? null : h('p', {role: 'status'}, 'Loading this notice…'),
      card && line('Recommended', card.recommendation),
      card && line('Your answer', card.answer),
      card && line('Rated', card.rating && card.rating.replace('_', ' ')),
      card && card.note ? h('p', {className: 'muse-row-meta'}, card.note) : null,
      card ? h('div', {className: 'muse-idea-actions'}, museNoticeActions(card.actions).map(a =>
        h('button', {key: JSON.stringify(a.body), type: 'button', className: 'muse-btn secondary', disabled: busy,
          onClick: () => press(a.body)}, a.label))) : null,
      h('p', {role: 'status', 'aria-live': 'polite'}, message),
      failed ? h('p', {role: 'alert'}, failed) : null,
      !card && failed ? h('button', {type: 'button', className: 'muse-btn secondary', onClick: load}, 'Retry') : null);
  };
}

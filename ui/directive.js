// The Desktop card of one Muse notice (K13-T22). Desktop draws this instead of the card's text, so the text travels
// in the attributes and stays on screen whatever GET /notices/{id} does; that only adds buttons and state. The
// attributes are untrusted: a card id and a string, shown as text.
const MUSE_CARD_CSS = `
.muse-root.muse-notice-card{max-width:68ch;margin:0;padding:12px 16px;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) + 2px);background:var(--muse-card);--muse-ctl:44px}
.muse-notice-card p{margin:0 0 8px;white-space:pre-wrap}
.muse-notice-card .muse-btn{min-width:44px}
.muse-root.muse-notice-card:has(.muse-offers){container-type:inline-size}
.muse-notice-card .muse-offers{display:grid;grid-template-columns:repeat(2,minmax(0,1fr))}
.muse-notice-card .muse-offers>.muse-btn:last-child:nth-child(odd){grid-column:1/-1}
@container (max-width:360px){.muse-notice-card .muse-offers{grid-template-columns:minmax(0,1fr)}}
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
// One style element for every card in the transcript.
function museCardStyle() {
  if (typeof document === 'undefined' || document.getElementById('muse-card-css')) return;
  const style = document.createElement('style');
  style.id = 'muse-card-css';
  style.textContent = MUSE_CSS + MUSE_CARD_CSS;
  document.head.appendChild(style);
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
    const looks = React.useRef(0);
    const root = React.useRef(null), status = React.useRef(null), refocus = React.useRef(false);
    const own = attrs && typeof attrs.text === 'string' ? attrs.text : '';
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
    React.useEffect(museCardStyle, []);
    React.useEffect(() => {
      if (!id) return;
      looks.current = 0;
      setCard(null); setMessage('');
      load();
      return () => { token.current++; };
    }, [id, scope.key]);
    // The card can be drawn a moment before its delivery is recorded: look again, a few times.
    React.useEffect(() => {
      if (!card || (card.status !== 'sending' && card.status !== 'unknown') || looks.current >= 3) return;
      const timer = setTimeout(() => { looks.current++; load(); }, 3000);
      return () => clearTimeout(timer);
    }, [card, scope.key]);
    // The pressed button is gone after a tap: keyboard focus goes to the first button left, else the status line.
    React.useEffect(() => {
      if (!refocus.current || busy) return;
      refocus.current = false;
      const next = root.current && root.current.querySelector('.muse-idea-actions .muse-btn');
      const target = next || (message ? status.current : null);  // the status line only when it has something to say
      if (target) target.focus();
    });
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
      pressing.current = false; refocus.current = !error; setBusy(false); setMessage(note);
      if (error) setFailed(error);
    }
    if (!id) return h('p', null, own || 'This Muse card is not readable here.');
    const shown = card && card.forgotten ? '' : (card && card.text) || own;  // the attribute copy may be clipped
    const line = (label, value) => value ? h('p', {className: 'muse-row-meta'}, label + ': ' + value) : null;
    return h('div', {className: 'muse-root muse-notice-card', role: 'group', 'aria-label': 'Muse notice', 'aria-busy': busy || !card, ref: root},
      shown ? h('p', null, shown) : failed || card ? null : h('p', {role: 'status'}, 'Loading this notice…'),
      card && line('Recommended', card.recommendation),
      card && line('Your answer', card.answer),
      card && line('Rated', card.rating && card.rating.replace('_', ' ')),
      card && card.note ? h('p', {className: 'muse-row-meta'}, card.note) : null,
      card ? h('div', {className: card.offers ? 'muse-idea-actions muse-offers' : 'muse-idea-actions'}, museNoticeActions(card.actions).map(a =>
        h('button', {key: JSON.stringify(a.body), type: 'button', className: 'muse-btn secondary', disabled: busy,
          onClick: () => press(a.body)}, a.label))) : null,
      h('p', {role: 'status', 'aria-live': 'polite', tabIndex: -1, ref: status}, message),
      failed ? h('p', {role: 'alert'}, failed) : null,
      !card && failed ? h('button', {type: 'button', className: 'muse-btn secondary', onClick: load}, 'Retry') : null);
  };
}

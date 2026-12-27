"""Deterministic stdlib packaging; both SDKs share content views; only Dashboard adds read-only profile selection.

The Dashboard SDK has no chat composer, so its page passes no draft and every in-chat button shows the message to copy.
Only the Dashboard passes a file download (its authedFetch); the Desktop REST door returns JSON only, so its page has no CSV export.
Run: python ui/build.py (writes dashboard/dist/index.js and desktop/plugin.js)."""

from pathlib import Path

root = Path(__file__).resolve().parents[1]
page = (root / "ui/page.js").read_text()
directive = (root / "ui/directive.js").read_text()  # Desktop only: the dashboard has no chat transcript
(root / "dashboard/dist/index.js").write_text(
    """(function () {
const SDK = window.__HERMES_PLUGIN_SDK__;
if (!SDK?.React || typeof SDK.fetchJSON !== 'function') return;
const React = SDK.React;
function key() { return location.origin + ':' + (new URLSearchParams(location.search).get('profile') || ''); }
function useScope() {
  const [value, setValue] = React.useState(key());
  React.useEffect(() => { const check=()=>setValue(key()); const timer=setInterval(check,100); window.addEventListener('popstate',check); return ()=>{clearInterval(timer);window.removeEventListener('popstate',check);}; }, []);
  const profile = new URLSearchParams(location.search).get('profile');
  return {key:value, profile, label:location.host + ' · ' + (profile || 'Serving profile'), current:()=>key()===value};
}
function request(path,scope,options) {
 // any explicit method (writes, and the token-gated GET /models) addresses ?profile=X; plain reads keep selected_profile
 if (options && options.method)
  return SDK.fetchJSON('/api/plugins/hermes-muse'+path+(path.includes('?')?'&':'?')+'profile='+encodeURIComponent(scope.profile),{method:options.method,headers:{'Content-Type':'application/json'},body:JSON.stringify(options.body)});
 return SDK.fetchJSON('/api/plugins/hermes-muse'+path+(path.includes('?')?'&':'?')+'profile=default&selected_profile='+encodeURIComponent(scope.profile));
}
const profileAdmin={list:()=>SDK.fetchJSON('/api/plugins/hermes-muse/profiles?profile=default')};
// A file download (the subscriptions CSV): the SDK's authenticated fetch, saved through a temporary link.
const download=typeof SDK.authedFetch==='function'?async (path,scope,name)=>{
 const res=await SDK.authedFetch('/api/plugins/hermes-muse'+path+'?profile=default&selected_profile='+encodeURIComponent(scope.profile));
 if(!res.ok) throw new Error('Export failed: HTTP '+res.status);
 const url=URL.createObjectURL(await res.blob()), a=document.createElement('a');
 a.href=url;a.download=name;document.body.appendChild(a);a.click();a.remove();setTimeout(()=>URL.revokeObjectURL(url),1000);
}:null;
"""
    + page
    + "\nwindow.__HERMES_PLUGINS__.register('hermes-muse',makeMusePage(React,useScope,request,null,profileAdmin,download));\n})();\n"
)
(root / "desktop/plugin.js").write_text(
    """import React from 'react';
import {host, useValue, ROUTES_AREA, SIDEBAR_NAV_AREA} from '@hermes/plugin-sdk';
"""
    + page
    + directive
    + """
export default {
 id:'hermes-muse',name:'Muse',
 register(ctx) {
  if (!ctx.rest || !host.state.profile || !host.state.connectionId) {
   ctx.register({id:'page',area:ROUTES_AREA,data:{path:'/muse'},render:()=>React.createElement('p',null,'Update Hermes Desktop to a build with scoped plugin REST and connection identity to view Muse safely.')});
   return;
  }
  function useScope() {
   const profile=useValue(host.state.profile), connection=useValue(host.state.connectionId);
   return {key:connection+':'+profile,profile,connection,label:(connection || 'Local')+' · '+profile,
    current:()=>host.state.profile.get()===profile && host.state.connectionId.get()===connection};
  }
  async function request(path,scope,options) {
   if (!scope.current()) throw new Error('Connection changed; refresh Muse');
   if (options && options.method && options.method !== 'GET')
    return ctx.rest(path+(path.includes('?')?'&':'?')+'profile='+encodeURIComponent(scope.profile), options);
   return ctx.rest(path+(path.includes('?')?'&':'?')+'profile='+encodeURIComponent(scope.profile));
  }
  // Chat drafts only where this Desktop can address a session's composer; makeMusePage shows the text to copy otherwise.
  const draft=typeof host.composer?.insertText==='function' && host.state.focusedSessionOwner && host.state.focusedStoredSessionId ?
   (text,scope)=>museComposerDraft(host,text,scope) : null;
  const Page=makeMusePage(React,useScope,request,draft);
  ctx.register({id:'page',area:ROUTES_AREA,data:{path:'/muse'},render:()=>React.createElement(Page)});
  ctx.register({id:'nav',area:SIDEBAR_NAV_AREA,data:{path:'/muse',label:'Muse',codicon:'sparkle'}});
  // The literal of TRANSCRIPT_DIRECTIVE_AREA: importing a name an older Desktop lacks would break the whole plugin.
  const Card=makeMuseNoticeCard(React,useScope,request);
  ctx.register({id:'notice',area:'transcript.directives',data:{name:'muse-notice',
   render:({attrs})=>React.createElement(Card,{attrs})}});
 }
};
"""
)

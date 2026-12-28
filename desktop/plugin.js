import React from 'react';
import {host, useValue, ROUTES_AREA, SIDEBAR_NAV_AREA} from '@hermes/plugin-sdk';
const MUSE_CSS = `
.muse-root{--muse-fg:var(--color-foreground,var(--dt-foreground,currentColor));--muse-card:color-mix(in srgb,var(--muse-fg) 4%,transparent);--muse-soft:color-mix(in srgb,var(--muse-fg) 86%,transparent);--muse-muted:color-mix(in srgb,var(--muse-fg) 70%,transparent);--muse-border:var(--color-border,var(--dt-border,color-mix(in srgb,currentColor 18%,transparent)));--muse-accent:var(--color-primary,var(--dt-primary,currentColor));--muse-accent-fg:var(--color-primary-foreground,var(--dt-primary-foreground,Canvas));--muse-tint:color-mix(in srgb,var(--muse-accent) 16%,transparent);--muse-ring:var(--color-ring,var(--dt-ring,currentColor));--muse-danger:var(--color-destructive,var(--dt-destructive,currentColor));--muse-warn:var(--color-warning,var(--dt-warning,var(--ui-status-warning,#b45309)));--muse-ok:var(--color-success,var(--dt-success,var(--ui-green,#1f8a65)));--muse-hover:color-mix(in srgb,var(--muse-fg) 7%,transparent);--muse-radius:var(--radius-lg,var(--theme-radius,8px));--muse-ctl:36px;box-sizing:border-box;width:100%;max-width:880px;margin:0 auto;padding:clamp(16px,4vw,24px);font:inherit;line-height:1.55;color:var(--muse-fg);overflow-wrap:anywhere;word-break:break-word}
.muse-root *,.muse-root *::before,.muse-root *::after{box-sizing:border-box}
.muse-root :where(button,input,select){font:inherit;color:inherit}
.muse-root :focus-visible{outline:2px solid var(--muse-ring);outline-offset:2px}
.muse-root a{color:var(--muse-accent);text-decoration:underline;text-underline-offset:2px}
.muse-header{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 16px}
.muse-title{margin:0;font-size:1.5rem;line-height:1.3;font-weight:700}
.muse-meta{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;color:var(--muse-muted);font-size:.85rem}
.muse-profile{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px}
.muse-profile>*{margin:0}
.muse-pill{display:inline-flex;align-items:center;height:22px;line-height:1;padding:0 10px;border:1px solid var(--muse-border);border-radius:999px;color:var(--muse-muted);font-size:.75rem;white-space:nowrap}
.muse-select,.muse-input{height:var(--muse-ctl);padding:0 12px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card);max-width:100%}
.muse-search{position:relative;flex:1 1 220px;min-width:0;display:block}
.muse-search svg{position:absolute;left:12px;top:50%;width:16px;height:16px;margin-top:-8px;color:var(--muse-muted);pointer-events:none}
.muse-search .muse-input{width:100%;padding-left:36px}
.muse-input::placeholder{color:var(--muse-muted);opacity:1}
.muse-tabs{display:flex;flex-wrap:wrap;gap:2px;margin:16px 0;padding:2px;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) + 2px);width:fit-content;max-width:100%}
.muse-tab,.muse-btn{display:inline-flex;align-items:center;justify-content:center;gap:8px;height:var(--muse-ctl);padding:0 14px;border:1px solid transparent;border-radius:var(--muse-radius);background:transparent;cursor:pointer}
.muse-tab{height:30px;gap:6px;color:var(--muse-muted)}
.muse-tab:hover{background:var(--muse-hover);color:var(--muse-fg)}
.muse-tab[aria-pressed=true]{background:var(--muse-tint);color:var(--muse-accent);font-weight:600}
.muse-count{font-size:.72rem;font-weight:400;color:var(--muse-muted);font-variant-numeric:tabular-nums}
.muse-tab[aria-pressed=true] .muse-count{color:var(--muse-accent)}
.muse-btn:hover:not(:disabled){background:var(--muse-hover)}
.muse-btn.primary{--muse-fill:var(--color-primary,var(--dt-primary,CanvasText));background:var(--muse-fill);color:var(--color-primary-foreground,var(--dt-primary-foreground,Canvas))}
.muse-btn.primary:hover:not(:disabled){background:var(--muse-fill);filter:brightness(1.1)}
.muse-btn.secondary{border-color:var(--muse-border)}
.muse-btn.text{padding:0 8px;color:var(--muse-muted)}
.muse-btn.text:hover:not(:disabled){color:var(--muse-fg)}
.muse-btn:disabled{opacity:.5;cursor:default}
.muse-toolbar{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:0 0 16px}
.muse-chip{display:inline-flex;align-items:center;gap:4px;height:var(--muse-ctl);padding:0 4px 0 12px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card)}
.muse-list{margin:0;padding:0;list-style:none;border-top:1px solid var(--muse-border)}
.muse-list>li{border-bottom:1px solid var(--muse-border)}
.muse-list>li.dim{opacity:.6}
.muse-row{display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:16px;align-items:start;width:100%;padding:16px 8px;border:0;background:transparent;text-align:left;cursor:pointer;border-radius:var(--muse-radius)}
.muse-row:hover{background:var(--muse-hover)}
.muse-row.static{cursor:default}
.muse-row.static:hover{background:transparent}
.muse-compose{margin-top:12px;padding:12px 16px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card);font-size:.9rem}
.muse-compose p{margin:0 0 8px}
.muse-compose textarea{display:block;width:100%;min-height:4.5em;padding:8px 12px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:transparent;resize:vertical;font:inherit;color:inherit}
.muse-compose .muse-idea-actions{margin-top:8px}
.muse-row-main{display:block;min-width:0}
.muse-row-side{display:block;min-width:4.5rem;text-align:right;color:var(--muse-muted);font-size:.8rem;white-space:nowrap}
.muse-row-title{display:block;font-weight:600;font-size:1rem}
.muse-row-text{display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;margin-top:4px;color:var(--muse-soft);font-size:.9rem}
.muse-row-text.one{-webkit-line-clamp:1}
.muse-row-text.faint{color:var(--muse-muted)}
.muse-row-meta{display:block;margin-top:6px;color:var(--muse-muted);font-size:.8rem;min-height:1.2em}
.muse-badge{display:inline-flex;align-items:center;gap:5px;min-height:22px;padding:0 10px;border:1px solid var(--muse-border);border-radius:999px;font-size:.75rem;font-weight:600;white-space:nowrap;color:var(--muse-soft)}
.muse-badge.warn{color:var(--muse-warn);border-color:currentColor;background:color-mix(in srgb,currentColor 14%,transparent)}
.muse-badge.danger{color:var(--muse-danger);border-color:currentColor;background:color-mix(in srgb,currentColor 14%,transparent)}
.muse-badge.ok{color:var(--muse-ok);border-color:currentColor;background:color-mix(in srgb,currentColor 10%,transparent)}
.muse-badge svg{width:12px;height:12px;flex:none}
.muse-badge>span{color:var(--muse-fg)}
.muse-sect,.muse-fold{display:flex;align-items:center;gap:8px;width:100%;min-height:var(--muse-ctl);margin:0 0 8px;padding:0 8px;font-weight:600;font-size:.95rem}
.muse-fold{margin:24px 0 0;padding:0 7px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card);cursor:pointer;text-align:left}
.muse-fold:hover{background:var(--muse-hover)}
.muse-fold[aria-expanded=true]{border-bottom-left-radius:0;border-bottom-right-radius:0}
.muse-fold svg{width:16px;height:16px;flex:none;transition:transform .15s}
.muse-fold[aria-expanded=true] svg{transform:rotate(90deg)}
.muse-fold .muse-hint{margin-left:auto;font-weight:400;font-size:.8rem;color:var(--muse-muted)}
.muse-fold svg{margin-left:4px}
.muse-card{margin:0 0 16px;padding:4px 16px;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) + 2px);background:var(--muse-card)}
.muse-card-head{margin:12px 0 0;font-size:.95rem;font-weight:600;text-transform:none;letter-spacing:normal}
.muse-for{display:block;margin-bottom:2px;color:var(--muse-muted);font-size:.8rem}
.muse-idea{padding:12px 0;border-bottom:1px solid var(--muse-border)}
.muse-idea:last-child{border-bottom:0}
.muse-idea-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:12px}
.muse-empty{margin:24px 0;padding:24px;border:1px dashed var(--muse-border);border-radius:var(--muse-radius);text-align:center;color:var(--muse-soft)}
.muse-empty strong{display:block;margin-bottom:4px;color:var(--muse-fg)}
.muse-empty .muse-btn{margin-top:12px}
.muse-alert{border-style:solid;border-color:var(--muse-danger);border-left-width:4px;background:color-mix(in srgb,var(--muse-danger) 10%,transparent);color:var(--muse-fg)}
.muse-health{margin:12px 0;padding:12px 16px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card)}
.muse-health.high{border-color:var(--muse-danger)}
.muse-health.medium{border-color:var(--muse-warn)}
.muse-health summary{display:flex;flex-wrap:wrap;align-items:center;gap:8px;cursor:pointer}
.muse-health ul{margin:8px 0 0;padding-left:20px;font-size:.85rem;color:var(--muse-soft)}
.muse-article-head{margin:0 0 24px;padding-bottom:16px;border-bottom:1px solid var(--muse-border)}
.muse-detail-title{margin:16px 0 8px;font-size:1.5rem;line-height:1.3}
.muse-detail-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:24px;padding-top:16px;border-top:1px solid var(--muse-border)}
.muse-prose{max-width:68ch}
.muse-section{margin:24px 0 0}
.muse-sh{margin:0 0 8px;font-size:.8rem;font-weight:600;text-transform:uppercase;letter-spacing:.04em;color:var(--muse-muted)}
.muse-plain{margin:0;padding-left:20px;list-style:disc}
.muse-src-path{color:var(--muse-muted);font-size:.85rem}
.muse-md>:first-child{margin-top:0}.muse-md>:last-child{margin-bottom:0}
.muse-md h1,.muse-md h2,.muse-md h3,.muse-md h4,.muse-md h5,.muse-md h6{margin:24px 0 8px;line-height:1.3;font-weight:700;text-transform:none;letter-spacing:normal}
.muse-md h1{font-size:1.4rem}.muse-md h2{font-size:1.2rem}.muse-md h3{font-size:1.05rem}.muse-md h4,.muse-md h5,.muse-md h6{font-size:1rem}
.muse-md p,.muse-md ul,.muse-md ol,.muse-md blockquote,.muse-md pre,.muse-md table{margin:0 0 12px}
.muse-md ul,.muse-md ol{padding-left:24px}
.muse-md ul{list-style:disc}.muse-md ol{list-style:decimal}.muse-md ul ul{list-style:circle}.muse-md li::marker{color:var(--muse-muted)}
.muse-md li>ul,.muse-md li>ol{margin:4px 0 0}
.muse-md blockquote{padding:4px 12px;border-left:3px solid var(--muse-border);color:var(--muse-soft)}
.muse-md code{color:var(--muse-fg);padding:1px 5px;border-radius:4px;background:var(--muse-hover);font-family:var(--theme-font-mono,var(--dt-font-mono,ui-monospace,monospace));font-size:.875em}
.muse-md pre{padding:12px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card);overflow-x:auto;max-width:100%}
.muse-md pre code{padding:0;background:none;white-space:pre;color:var(--muse-fg)}
.muse-md hr{border:0;border-top:1px solid var(--muse-border);margin:16px 0}
.muse-tablewrap{overflow-x:auto;max-width:100%;margin:0 0 12px}
.muse-md table{border-collapse:collapse;margin:0}
.muse-md th,.muse-md td{padding:6px 10px;border:1px solid var(--muse-border);text-align:left}
.muse-md th{background:var(--muse-hover)}
.muse-admin{margin:16px 0;padding:12px 16px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card);font-size:.9rem}
.muse-admin p{margin:8px 0 0}
.muse-sub{margin:4px 0 0;color:var(--muse-muted);font-size:.85rem}
.muse-why{margin:16px 0;padding:12px 16px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card);font-size:.9rem}
.muse-why-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px;margin-bottom:4px}
.muse-why-title{margin:0;font-size:.95rem;font-weight:600}
.muse-why h4.muse-sh{margin:12px 0 4px}
.muse-why dl{display:grid;grid-template-columns:minmax(7rem,auto) minmax(0,1fr);gap:2px 12px;margin:0 0 8px}
.muse-why dt{color:var(--muse-muted)}
.muse-why dd{margin:0}
.muse-why p{margin:0 0 8px}
.muse-why .muse-section{margin-top:12px}
.muse-why pre{margin:0 0 8px;padding:8px 12px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:transparent;overflow-x:auto;max-width:100%}
.muse-why ol{margin:0 0 8px;padding-left:20px}
.muse-manage{margin:16px 0}
.muse-switch-state{white-space:nowrap}
.muse-card-head .muse-count{margin-left:4px}
.muse-field{display:grid;gap:4px;margin:12px 0 0;max-width:32rem}
.muse-field label,.muse-field-label{font-weight:600;font-size:.9rem}
.muse-field .muse-input{width:12rem;max-width:100%}
.muse-field-hint{margin:0;color:var(--muse-fg);font-size:.875rem}
.muse-field-error{display:flex;gap:6px;align-items:baseline;margin:0;color:var(--muse-fg);font-size:.875rem}
.muse-field-error::before{content:"!";flex:none;display:inline-grid;place-items:center;width:1.15em;height:1.15em;border:2px solid var(--muse-danger);border-radius:50%;font-weight:700;font-size:.8em}
.muse-chips{display:flex;flex-wrap:wrap;gap:6px;margin:0;padding:0;list-style:none}
.muse-topic-add{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:8px}
.muse-topic-add .muse-input{flex:1 1 12rem;min-width:0;width:auto}
.muse-manage-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:16px;padding-top:12px;border-top:1px solid var(--muse-border)}
.muse-delivery{margin-top:20px;padding-top:4px;border-top:1px solid var(--muse-border)}
.muse-panel .muse-card-head{margin:12px 0 4px}
.muse-panel .muse-empty{margin:12px 0;padding:16px}
.muse-item{padding:12px 8px}
.muse-item-head{display:flex;flex-wrap:wrap;align-items:flex-start;justify-content:space-between;gap:4px 12px}
.muse-item-main{display:block;min-width:0;flex:1 1 16rem}
.muse-item-side{display:block;color:var(--muse-muted);font-size:.8rem;white-space:nowrap}
.muse-item-text{margin-top:4px;color:var(--muse-soft);font-size:.9rem}
.muse-item-actions{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin-top:8px}
.muse-item-actions .muse-btn{height:32px;padding:0 10px}
.muse-confirm{margin-top:8px;padding:10px 12px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card);font-size:.9rem}
.muse-confirm p{margin:0 0 8px}
.muse-confirm-actions{display:flex;flex-wrap:wrap;gap:8px}
.muse-btn.danger{border-color:var(--muse-danger);color:var(--muse-danger)}
.muse-btn[aria-pressed=true]{border-color:var(--muse-accent);background:var(--muse-tint);color:var(--muse-accent)}
.muse-fence .muse-row{display:block;cursor:default}
.muse-fence .muse-row .muse-btn{margin:4px 8px 0 0}
.muse-fence code,.muse-fence strong,.muse-fieldset legend{overflow-wrap:break-word;word-break:normal}
.muse-fence details{margin-top:4px}
.muse-fence summary{cursor:pointer;color:var(--muse-muted);font-size:.85rem}
.muse-check{display:inline-flex;align-items:center;gap:6px;cursor:pointer}
.muse-fieldset{display:flex;flex-wrap:wrap;gap:4px 16px;min-width:0;margin:8px 0 0;padding:0;border:0}
.muse-fieldset legend{margin-bottom:4px;padding:0;font-weight:600;font-size:.9rem}
.muse-fieldset .muse-check{white-space:nowrap}
.muse-edit{margin-top:8px}
.muse-edit summary{width:fit-content;list-style:none}
.muse-edit summary::-webkit-details-marker{display:none}
.muse-edit summary,.muse-edit .muse-btn,.muse-edit .muse-input,.muse-edit .muse-select{min-height:44px}
.muse-edit-form .muse-field .muse-input,.muse-edit-form .muse-select{width:100%;max-width:32rem}
.muse-edit-form textarea.muse-input{height:auto;padding:8px 12px}
.muse-sr{position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
@media (pointer:coarse),(max-width:600px){.muse-root{--muse-ctl:44px}.muse-tab{height:44px}.muse-item-actions .muse-btn{height:44px}.muse-fieldset .muse-check{min-height:44px}.muse-row .muse-check,.muse-fence .muse-row>label{display:inline-flex;align-items:center;min-height:44px}}
.muse-help{margin:2px 0 0;font-size:.875rem;color:var(--muse-fg)}
.muse-small{font-size:.8125rem;color:var(--muse-soft)}
.muse-h2{margin:0;font-size:1.125rem;font-weight:700;line-height:1.3}
.muse-h2:focus{outline:none}
.muse-h2:focus-visible{outline:2px solid var(--muse-ring)}
.muse-group{margin:28px 0 0;scroll-margin-top:12px}
.muse-group-head{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:4px 12px;margin:0 0 8px;padding:0 4px}
.muse-group>.muse-card{padding:8px 16px}
.muse-card.muse-manage{margin:0;padding:0;border:0;background:none}
.muse-summary{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:12px 16px;align-items:start;margin:16px 0 0;padding:16px;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) + 2px);background:var(--muse-card)}
.muse-summary-line{margin:0;font-size:1.05rem;font-weight:600;line-height:1.45}
.muse-summary-next{margin:6px 0 0}
.muse-summary-checkin{display:grid;gap:6px;justify-items:end;max-width:18rem}
.muse-summary-checkin p{margin:0;text-align:right}
.muse-summary>.muse-empty{grid-column:1/-1;margin:0}
.muse-chip-health{display:inline-flex;align-items:center;gap:8px;margin-top:10px;min-height:28px;padding:2px 12px 2px 8px;border:1px solid var(--muse-border);border-radius:999px;font-size:.875rem}
.muse-chip-health svg,.muse-attn svg,.muse-next svg,.muse-state svg{width:16px;height:16px;flex:none}
.muse-chip-health.ok svg{color:var(--muse-ok)}
.muse-attn{grid-column:1/-1;display:grid;grid-template-columns:auto minmax(0,1fr);gap:4px 12px;padding:12px;border:1px solid var(--muse-warn);border-left-width:4px;border-radius:var(--muse-radius);background:color-mix(in srgb,var(--muse-warn) 12%,transparent)}
.muse-attn.high{border-color:var(--muse-danger);background:color-mix(in srgb,var(--muse-danger) 10%,transparent)}
.muse-attn p{margin:0}
.muse-attn ul{margin:4px 0 0;padding-left:20px;font-size:.875rem}
@media (max-width:520px){.muse-summary{grid-template-columns:minmax(0,1fr)}.muse-summary-checkin{justify-items:stretch;max-width:none}.muse-summary-checkin p{text-align:left}}
.muse-seg{display:inline-flex;flex-wrap:wrap;gap:2px;padding:2px;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) + 2px);background:var(--muse-card);max-width:100%}
.muse-seg button{flex:1 1 auto;min-height:var(--muse-ctl);min-width:44px;padding:0 16px;border:0;border-radius:var(--muse-radius);background:transparent;cursor:pointer;font-weight:500;white-space:nowrap}
.muse-seg button:hover:not(:disabled){background:var(--muse-hover)}
/* .muse-root raises specificity so a host [role=radio] style cannot recolour the selected pill; same pair as .muse-btn.primary */
.muse-root .muse-seg button[aria-selected=true],.muse-root .muse-seg button[aria-checked=true],.muse-root .muse-choice[aria-checked=true]{background:var(--color-primary,var(--dt-primary,CanvasText));color:var(--color-primary-foreground,var(--dt-primary-foreground,Canvas));font-weight:700}
.muse-seg button:disabled,.muse-choice:disabled{opacity:.5;cursor:default}
.muse-subnav{margin:16px 0 0}
.muse-jump{display:flex;gap:8px;margin:16px 0 0;padding:0 0 4px;overflow-x:auto;scrollbar-width:none}
.muse-jump a{flex:none;display:inline-flex;align-items:center;min-height:var(--muse-ctl);padding:0 14px;border:1px solid var(--muse-border);border-radius:999px;color:var(--muse-fg);text-decoration:none;font-size:.9rem}
.muse-set{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,22rem);gap:8px 24px;align-items:start;padding:14px 0;border-top:1px solid var(--muse-border)}
.muse-set:first-child{border-top:0}
.muse-set-label{font-weight:600}
.muse-set-ctl{display:grid;gap:8px;justify-items:start;align-content:start;min-width:0;max-width:100%;overflow-wrap:anywhere}
.muse-set-ctl>*{max-width:100%}
.muse-set-ctl .muse-field{gap:8px;margin:0;max-width:100%}
.muse-set-ctl .muse-topic-add{margin-top:0}
.muse-set-ctl .muse-topic-add .muse-field-label{flex-basis:100%}
.muse-set-ctl .muse-field-hint{font-size:.8125rem;color:var(--muse-soft)}
.muse-set>.muse-field-error,.muse-set>.muse-wide{grid-column:1/-1}
@media (max-width:760px){.muse-set{grid-template-columns:minmax(0,1fr)}}
.muse-dirty::after{content:"";display:inline-block;width:8px;height:8px;margin-left:8px;border-radius:50%;background:var(--muse-accent);box-shadow:0 0 0 1px var(--muse-fg);vertical-align:2px}
.muse-range{display:flex;flex-wrap:wrap;align-items:center;gap:8px}
.muse-day{position:relative;grid-column:1/-1;height:24px;border-radius:6px;background:repeating-linear-gradient(90deg,color-mix(in srgb,var(--muse-fg) 10%,transparent) 0 1px,transparent 1px calc(100%/24)),color-mix(in srgb,var(--muse-fg) 6%,transparent);overflow:hidden}
.muse-day span{position:absolute;top:0;bottom:0;background:color-mix(in srgb,var(--muse-accent) 38%,transparent);border-inline:2px solid var(--muse-accent)}
.muse-day-axis{grid-column:1/-1;display:flex;justify-content:space-between;margin-top:-4px;font-size:.75rem;color:var(--muse-soft);font-variant-numeric:tabular-nums}
.muse-limit{display:flex;flex-wrap:wrap;gap:6px;align-items:center}
.muse-choice{display:inline-flex;align-items:center;gap:8px;min-height:var(--muse-ctl);padding:0 12px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:transparent;cursor:pointer}
.muse-choice::before{content:"";width:14px;height:14px;border:2px solid currentColor;border-radius:50%;box-sizing:border-box;flex:none}
.muse-choice[aria-checked=true]::before{background:radial-gradient(currentColor 0 3px,transparent 3.5px)}
.muse-stepper{display:inline-flex;align-items:center;gap:0;border:1px solid var(--muse-border);border-radius:var(--muse-radius);height:var(--muse-ctl);overflow:hidden}
.muse-stepper button{width:var(--muse-ctl);height:100%;border:0;background:transparent;font-size:1.2rem;cursor:pointer}
.muse-stepper button:disabled{opacity:.35;cursor:default}
.muse-stepper .muse-input:disabled{opacity:.45}
.muse-stepper .muse-input{width:4.2rem;height:100%;border:0;border-inline:1px solid var(--muse-border);border-radius:0;text-align:center;font-weight:600;font-variant-numeric:tabular-nums;-moz-appearance:textfield}
.muse-unit{font-size:.875rem}
/* 01 Limit choices become one connected segmented control (same look as Pace): equal segments, one fixed width for every row. */
:is(.muse-delivery,.muse-advanced) div.muse-limit[role=radiogroup]{display:grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr);gap:2px;width:16rem;max-width:100%;padding:2px;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) + 2px);background:var(--muse-card)}
:is(.muse-delivery,.muse-advanced) .muse-choice{justify-content:center;min-height:var(--muse-ctl);padding:0 8px;border:0;border-radius:var(--muse-radius);font-weight:500;white-space:nowrap}
:is(.muse-delivery,.muse-advanced) .muse-choice::before{content:none}
:is(.muse-delivery,.muse-advanced) .muse-choice:hover:not(:disabled):not([aria-checked=true]){background:var(--muse-hover)}
:is(.muse-delivery,.muse-advanced) .muse-seg{display:inline-grid;grid-auto-flow:column;grid-auto-columns:minmax(0,1fr)}
/* a seg() radiogroup drawn as a limit bar (Advanced modes, Off | After) keeps the limit choices' padding so "Dry run" fits the 16rem column */
:is(.muse-delivery,.muse-advanced) .muse-seg.muse-limit>button{padding:0 8px}
/* 02 The value sits on the same line, right of the choices; the unit lives inside the stepper box: [ − | 3 a day | + ]. */
:is(.muse-delivery,.muse-advanced) span.muse-limit{display:inline-flex;justify-self:start;flex-wrap:nowrap;align-items:stretch;gap:0;height:calc(var(--muse-ctl) + 6px);border:1px solid var(--muse-border);border-radius:var(--muse-radius);overflow:hidden;background:var(--muse-card)}
:is(.muse-delivery,.muse-advanced) span.muse-limit .muse-stepper{display:contents}
:is(.muse-delivery,.muse-advanced) span.muse-limit .muse-stepper>button{order:1}
:is(.muse-delivery,.muse-advanced) span.muse-limit .muse-stepper>.muse-input{order:2;width:3.5rem;padding:0 4px 0 6px;border:0;border-left:1px solid var(--muse-border);background:transparent;text-align:right}
:is(.muse-delivery,.muse-advanced) span.muse-limit>.muse-unit{order:3;display:flex;align-items:center;min-width:4rem;padding:0 8px 0 4px;border-right:1px solid var(--muse-border);color:var(--muse-soft);white-space:nowrap}
:is(.muse-delivery,.muse-advanced) span.muse-limit .muse-stepper>button:last-child{order:4}
/* the token cap's unit ("M tokens") is wider than "a day": a narrower box keeps its stepper the same width as the other rows' */
:is(.muse-delivery,.muse-advanced) span.muse-limit .muse-stepper>#muse-pref-token_daily_max{width:2.75rem}
/* the box clips overflow, so draw the focus ring inside the button or input */
:is(.muse-delivery,.muse-advanced) span.muse-limit .muse-stepper>button,:is(.muse-delivery,.muse-advanced) span.muse-limit .muse-stepper>.muse-input{outline-offset:-2px}
/* Chrome/Safari reserve room for the native spin arrows (they clipped "180"); − and + replace them, as -moz-appearance:textfield already does in Firefox. */
:is(.muse-delivery,.muse-advanced) .muse-stepper .muse-input::-webkit-inner-spin-button,:is(.muse-delivery,.muse-advanced) .muse-stepper .muse-input::-webkit-outer-spin-button{-webkit-appearance:none;margin:0}
/* 03 The stepper shows only while "Up to"/"After" is chosen. Desktop keeps its space so nothing moves; phone drops the line. */
:is(.muse-delivery,.muse-advanced) .muse-idle{visibility:hidden}
@media (max-width:760px){:is(.muse-delivery,.muse-advanced) .muse-idle{display:none}}
/* 04 One description per row (the label's). The encoding hint ("Blank = unlimited; 0 = off. Values 0–50.") stays for screen readers only. */
:is(.muse-delivery,.muse-advanced) span.muse-field>.muse-field-hint{position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
/* 05 One locked grid: fixed control column, the label's first line centred on the 42 px control line, 16 px row padding. */
:is(.muse-delivery,.muse-advanced) .muse-set{grid-template-columns:minmax(0,1fr) 29rem;column-gap:32px;padding:16px 0}
:is(.muse-delivery,.muse-advanced) .muse-set>div:first-child{padding-top:calc((var(--muse-ctl) + 6px - 1.55em) / 2)}
:is(.muse-delivery,.muse-advanced) .muse-set-ctl>.muse-seg{width:100%}
@media (max-width:760px){
  :is(.muse-delivery,.muse-advanced) .muse-set{grid-template-columns:minmax(0,1fr);row-gap:10px}
  :is(.muse-delivery,.muse-advanced) .muse-set>div:first-child{padding-top:0}
}
/* 06A Choice bars at the far right: two fixed columns [stepper | bar]. The bar ends at the card's right content edge
   (Pace's right edge); the stepper sits right of center, in the column to the bar's left. Stepper-only rows reuse
   that stepper column, so every stepper lines up; the bar column stays empty in those rows. */
:is(.muse-delivery,.muse-advanced) .muse-set-ctl{display:grid;grid-template-columns:minmax(0,1fr) 16rem;column-gap:12px;align-items:start}
:is(.muse-delivery,.muse-advanced) .muse-set-ctl>div.muse-limit[role=radiogroup]{grid-column:2;grid-row:1;justify-self:stretch;width:auto}
:is(.muse-delivery,.muse-advanced) .muse-set-ctl>span.muse-field{grid-column:1;grid-row:1;justify-self:end}
:is(.muse-delivery,.muse-advanced) .muse-set-ctl>.muse-seg,:is(.muse-delivery,.muse-advanced) .muse-set-ctl>div.muse-field{grid-column:1/-1}
@media (max-width:760px){
  /* phone: one column, bar full width, stepper under it (idle stepper already display:none from 03) */
  :is(.muse-delivery,.muse-advanced) .muse-set-ctl{grid-template-columns:minmax(0,1fr);row-gap:8px}
  :is(.muse-delivery,.muse-advanced) .muse-set-ctl>div.muse-limit[role=radiogroup],:is(.muse-delivery,.muse-advanced) .muse-set-ctl>span.muse-field{grid-column:1;grid-row:auto;justify-self:start}
  :is(.muse-delivery,.muse-advanced) .muse-set-ctl>div.muse-limit[role=radiogroup]{justify-self:stretch}
}
/* 06B = 06A plus: a row with only a stepper puts it at the far-right edge, so every row's control ends at one x. */
:is(.muse-delivery,.muse-advanced) .muse-set-ctl>span.muse-field:only-child{grid-column:2}
@media (max-width:760px){:is(.muse-delivery,.muse-advanced) .muse-set-ctl>span.muse-field:only-child{grid-column:1}}
/* 06C a text row (Background model): the box fills the control column, so it ends at the card's right content edge like the other controls. */
:is(.muse-delivery,.muse-advanced) .muse-set-ctl>span.muse-text{grid-column:1/-1;justify-self:stretch}
.muse-text .muse-input{width:100%;min-width:0}
/* the stepper comes first in the DOM (tab order = desktop visual order); the phone still stacks the bar above it */
@media (max-width:760px){:is(.muse-delivery,.muse-advanced) .muse-set-ctl>span.muse-field{order:1}}
/* 06D pickers: the provider <select> and the model combobox fill the control column (like 06C) on the 42 px control line (05) */
:is(.muse-delivery,.muse-advanced) .muse-set-ctl>.muse-combo,:is(.muse-delivery,.muse-advanced) .muse-set-ctl>select.muse-select{grid-column:1/-1;justify-self:stretch;width:100%}
:is(.muse-delivery,.muse-advanced) .muse-set-ctl>select.muse-select,.muse-combo>.muse-input{height:calc(var(--muse-ctl) + 6px)}
.muse-combo{position:relative;min-width:0}
.muse-combo>svg{position:absolute;left:12px;top:50%;width:16px;height:16px;margin-top:-8px;color:var(--muse-muted);pointer-events:none}
.muse-combo>.muse-input{width:100%;min-width:0;padding:0 calc(var(--muse-ctl) + 4px) 0 36px}
.muse-combo-btn{position:absolute;top:1px;right:1px;bottom:1px;display:grid;place-items:center;width:var(--muse-ctl);border:0;border-radius:var(--muse-radius);background:none;color:var(--muse-muted);cursor:pointer}
.muse-combo-btn:hover:not(:disabled){background:var(--muse-hover);color:var(--muse-fg)}
.muse-combo-btn svg{width:16px;height:16px}
.muse-combo-pop{position:absolute;left:0;right:0;top:calc(100% + 4px);z-index:20;display:flex;flex-direction:column;max-height:min(20rem,50vh);overflow:hidden;padding:4px;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) + 2px);background:var(--color-popover,var(--dt-popover,Canvas));box-shadow:0 10px 30px rgba(0,0,0,.18)}
.muse-combo-list{flex:1 1 auto;min-height:0;overflow-y:auto;margin:0;padding:0;list-style:none}
.muse-combo-list>li{display:flex;align-items:center;gap:8px;min-height:var(--muse-ctl);padding:4px 10px;border-radius:var(--muse-radius);cursor:pointer}
.muse-combo-list>li:hover{background:var(--muse-hover)}
.muse-combo-list>li.active{background:var(--muse-tint);box-shadow:inset 0 0 0 2px var(--muse-ring)}
.muse-combo-list>li>svg{flex:none;width:16px;height:16px;margin-left:auto;color:var(--muse-accent)}
.muse-combo-id{flex:1 1 auto;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.muse-combo-id mark{background:none;color:inherit;font-weight:700}
.muse-combo-id small{display:block;color:var(--muse-muted);font-size:.8rem;overflow:hidden;text-overflow:ellipsis}
/* 06C fix: 06B's span.muse-field:only-child{grid-column:2} out-ranks 06C, so a lone text box sat in the 16rem column */
:is(.muse-delivery,.muse-advanced) .muse-set-ctl>span.muse-text:only-child{grid-column:1/-1}
/* the "Model list unavailable" line under the fallback text box; after the box on phones too (06C's order:1) */
:is(.muse-delivery,.muse-advanced) .muse-set-ctl>.muse-small{grid-column:1/-1;order:2;margin:0}
.muse-combo-note{flex:none;margin:0;padding:8px 10px;color:var(--muse-muted);font-size:.875rem}
/* 07 the hours row: one row. Two time steppers [− 07:30 +] to [− 22:00 +] end at the card's right content edge;
   one description (the row's); the 00–24 timeline stays full width underneath. */
.muse-hours{grid-template-columns:minmax(0,1fr) auto;column-gap:32px}
.muse-hours>div:first-child{padding-top:calc((var(--muse-ctl) + 6px - 1.55em) / 2)}
.muse-hours .muse-range{flex-wrap:nowrap;justify-content:flex-end;gap:8px}
.muse-hours .muse-range>.muse-field{display:flex;align-items:center;gap:8px;margin:0}
.muse-hours .muse-range>.muse-field+.muse-field::before{content:"to";content:"to"/"";flex:none;white-space:nowrap;color:var(--muse-soft)}
/* the per-box hint is visually hidden, kept for screen readers (same as How much 04) */
.muse-hours .muse-range .muse-field-hint{position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
/* the How much stepper box (02), with the time centred and no unit cell */
.muse-hours span.muse-limit{display:inline-flex;flex-wrap:nowrap;align-items:stretch;gap:0;height:calc(var(--muse-ctl) + 6px);border:1px solid var(--muse-border);border-radius:var(--muse-radius);overflow:hidden;background:var(--muse-card)}
.muse-hours span.muse-limit .muse-stepper{display:contents}
.muse-hours span.muse-limit .muse-stepper>button,.muse-hours span.muse-limit .muse-stepper>.muse-input{outline-offset:-2px}
.muse-hours span.muse-limit .muse-stepper>.muse-input{width:auto;min-width:4.5rem;padding:0 6px;border:0;border-inline:1px solid var(--muse-border);background:transparent;color:inherit;font:inherit;text-align:center;font-weight:600;font-variant-numeric:tabular-nums}
/* the time input's picker button in the theme colour (Chrome draws it black otherwise); stays visible on phones */
.muse-hours .muse-time input::-webkit-calendar-picker-indicator{width:16px;height:16px;margin-inline-start:4px;padding:0;cursor:pointer;opacity:.75;background:currentColor;-webkit-mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16' fill='none' stroke='black' stroke-width='1.5'%3E%3Ccircle cx='8' cy='8' r='6.25'/%3E%3Cpath d='M8 4.5V8l2.5 1.5'/%3E%3C/svg%3E") center/16px no-repeat;mask:url("data:image/svg+xml,%3Csvg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 16 16' fill='none' stroke='black' stroke-width='1.5'%3E%3Ccircle cx='8' cy='8' r='6.25'/%3E%3Cpath d='M8 4.5V8l2.5 1.5'/%3E%3C/svg%3E") center/16px no-repeat}
.muse-hours .muse-time input::-webkit-calendar-picker-indicator:hover{opacity:1}
.muse-hours .muse-time input::-webkit-datetime-edit-fields-wrapper{padding:0}
@media (max-width:760px){
  .muse-hours{grid-template-columns:minmax(0,1fr)}
  .muse-hours>div:first-child{padding-top:0}
  /* phone: the two boxes share the row; the time cell flexes, the 44 px buttons do not */
  /* phone: a 12-hour clock field does not fit two to a row, so one per row: "From [box]" and "to [box]" */
  .muse-hours .muse-range{flex-direction:column;align-items:stretch}
  .muse-hours .muse-range>.muse-field{flex:none;min-width:0}
  .muse-hours .muse-range>.muse-field::before{content:"From";content:"From"/"";flex:none;width:2.75rem;color:var(--muse-soft)}
  .muse-hours .muse-range>.muse-field+.muse-field::before{width:2.75rem}
  .muse-hours .muse-range>.muse-field>span.muse-limit{flex:1 1 auto;min-width:0}
  .muse-hours span.muse-limit .muse-stepper>.muse-input{flex:1 1 auto;width:auto;min-width:3.5rem}
}
/* 08 Switch rows: the switch is the state, so the idle state line is visually hidden (kept for screen readers);
   the saving and saved lines still show while they apply. The first feature row loses its stray top rule. */
.muse-switch-state.muse-quiet{position:absolute;width:1px;height:1px;margin:-1px;padding:0;overflow:hidden;clip:rect(0 0 0 0);white-space:nowrap;border:0}
.muse-features>.muse-toggle-row:first-of-type{border-top:0}
/* 09 the next-brief line: quiet, inside the brief row, right under its description. */
.muse-toggle-row>.muse-next-brief{margin:-10px 0 0;padding:0 0 12px;font-size:.8125rem;color:var(--muse-soft)}
/* 10 the fence on/off control is a switch row like every other on/off setting: label left, switch at the right edge. */
.muse-fence>.muse-toggle-row{border-top:0}
/* 11 Permissions save bar: the note wraps instead of the buttons; both buttons stay together
   at the right edge, as in the delivery bar. */
:is(.muse-fence,.muse-briefing,.muse-delivery,.muse-advanced) .muse-savebar{justify-content:flex-end}
:is(.muse-fence,.muse-briefing,.muse-delivery,.muse-advanced) .muse-savebar>.muse-help{flex:1 1 16rem;min-width:0}
/* 12 the added-commands and added-tools headings: the Add button sits at the right of its heading (actions top right). */
.muse-fence-head{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 12px;margin:20px 0 4px}
.muse-fence-head>h4{margin:0}
/* 13 Tools & help: a fold whose first action is one button puts it at the right of its description
   (the learning reset and the intake scan). Phone: under the text. */
.muse-card.muse-panel:is([aria-label="Learned quieting"],[aria-label="Controls and activity"]){display:grid;grid-template-columns:minmax(0,1fr) auto;column-gap:24px;align-items:center}
.muse-card.muse-panel:is([aria-label="Learned quieting"],[aria-label="Controls and activity"])>*{grid-column:1/-1}
.muse-card.muse-panel:is([aria-label="Learned quieting"],[aria-label="Controls and activity"])>p.muse-sub:first-of-type{grid-column:1;margin:0}
.muse-card.muse-panel:is([aria-label="Learned quieting"],[aria-label="Controls and activity"])>p.muse-sub:first-of-type+.muse-item-actions{grid-column:2;margin:0}
@media (max-width:640px){
  .muse-card.muse-panel:is([aria-label="Learned quieting"],[aria-label="Controls and activity"]){grid-template-columns:minmax(0,1fr)}
  .muse-card.muse-panel:is([aria-label="Learned quieting"],[aria-label="Controls and activity"])>p.muse-sub:first-of-type+.muse-item-actions{grid-column:1;margin-top:8px}
}
/* 14 the ops view buttons end at the same right edge (owner, open question 2). */
.muse-panel>.muse-views{justify-content:flex-end}
/* 15 Briefing (v0.9.9): a slot's clock box (the waking-hours box) sits under its switch, flush right; Days and Weekly plan
   controls end at the same edge. Phone: the box and the controls take the full width. */
.muse-hours.muse-slot{display:block;padding:0 0 12px}
.muse-hours.muse-slot>div:first-child{padding-top:0}
.muse-slot .muse-range>.muse-field::before{content:none}
.muse-briefing .muse-set{grid-template-columns:minmax(0,1fr) auto}
.muse-briefing .muse-set-ctl{justify-items:end}
@media (max-width:760px){.muse-briefing .muse-set{grid-template-columns:minmax(0,1fr)}.muse-briefing .muse-set-ctl{justify-items:stretch}.muse-briefing .muse-set-ctl>*{width:100%}}
/* 16 Checks (F11): a check row's Edit and Remove end at the right edge; the entry's fields and buttons span to it. */
.muse-fence ul[aria-label=Checks]>.muse-row{display:flex;flex-wrap:wrap;align-items:center;gap:4px 8px;padding-inline:0;border-radius:0}
.muse-fence ul[aria-label=Checks]>.muse-row>.muse-sub{margin-right:auto}
.muse-fence ul[aria-label=Checks]>.muse-row .muse-btn{margin:0}
.muse-fence-form[aria-label="Check entry"]>.muse-field{max-width:none}
.muse-fence-form[aria-label="Check entry"] :is(.muse-input,.muse-select){width:100%}
.muse-fence-form[aria-label="Check entry"]>.muse-manage-actions{justify-content:flex-end}
.muse-disclose{border-top:1px solid var(--muse-border)}
.muse-disclose:first-child{border-top:0}
.muse-disclose>summary{display:flex;align-items:center;gap:10px;min-height:48px;padding:6px 0;cursor:pointer;list-style:none}
.muse-disclose>summary::-webkit-details-marker{display:none}
.muse-disclose>summary>svg{width:18px;height:18px;flex:none;transition:transform .15s}
.muse-disclose[open]>summary>svg{transform:rotate(90deg)}
.muse-disclose>summary .muse-h3{margin:0;font-size:1rem;font-weight:600}
.muse-disclose>summary .muse-small{margin-left:auto;text-align:right}
.muse-disclose-body{padding:0 0 8px 28px}
.muse-disclose-body>.muse-card{margin:0;padding:0;border:0;background:none}
.muse-disclose-body>.muse-card>.muse-card-head{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0 0 0 0)}
.muse-card>.muse-panel{margin:0;padding:0;border:0;background:none}
@media (max-width:640px){.muse-disclose-body{padding-left:0}.muse-disclose>summary{flex-wrap:wrap}.muse-disclose>summary .muse-small{margin-left:28px;text-align:left;flex-basis:100%}}
.muse-toggle{display:grid;grid-template-columns:minmax(0,1fr) auto;gap:2px 16px;align-items:center;min-height:48px;padding:12px 0;cursor:pointer}
.muse-toggle-row{border-top:1px solid var(--muse-border)}
.muse-toggle-row:first-child{border-top:0}
.muse-toggle>span{grid-column:1}
.muse-toggle>input{grid-column:2;grid-row:1/span 3;position:relative;width:52px;height:32px;margin:0;appearance:none;-webkit-appearance:none;border:2px solid color-mix(in srgb,var(--muse-fg) 55%,transparent);border-radius:999px;background:transparent;cursor:pointer}
.muse-toggle>input::after{content:"";position:absolute;top:4px;left:4px;width:20px;height:20px;border-radius:50%;background:color-mix(in srgb,var(--muse-fg) 70%,transparent);transition:transform .15s}
.muse-toggle>input:checked{border-color:transparent;background:var(--color-primary,var(--dt-primary,CanvasText))}
.muse-toggle>input:checked::after{transform:translateX(20px);background:var(--color-primary-foreground,var(--dt-primary-foreground,Canvas))}
.muse-toggle>input:disabled{opacity:.5;cursor:default}
.muse-state{display:flex;align-items:center;gap:6px;min-height:20px;font-size:.8125rem;color:var(--muse-soft)}
.muse-state svg{color:var(--muse-ok)}
.muse-savebar{display:flex;flex-wrap:wrap;align-items:center;gap:8px 12px;margin:12px 0 4px;padding:10px 16px;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) + 2px);background:var(--background-base,var(--dt-background,Canvas))}
.muse-savebar>:first-child{margin-right:auto}
.muse-savebar.dirty{position:sticky;bottom:12px;z-index:2;border-color:var(--muse-accent);box-shadow:0 6px 24px rgba(0,0,0,.25)}
.muse-chips .muse-chip{min-height:var(--muse-ctl);border-radius:999px}
.muse-chips .muse-chip .muse-btn{width:var(--muse-ctl);padding:0;border-radius:50%}
.muse-danger-note{display:flex;gap:8px;margin:8px 0;padding:12px;border:1px solid var(--muse-danger);border-left-width:4px;border-radius:var(--muse-radius);background:color-mix(in srgb,var(--muse-danger) 10%,transparent);color:var(--muse-fg)}
.muse-fieldset .muse-check{min-height:32px;padding:0 10px;border:1px solid var(--muse-border);border-radius:999px;font-size:.8125rem}
.muse-tablist{display:flex;flex-wrap:wrap;gap:4px;margin:0 0 12px;border-bottom:1px solid var(--muse-border)}
.muse-tablist button{flex:none;min-height:var(--muse-ctl);padding:0 12px;border:0;border-bottom:3px solid transparent;background:transparent;cursor:pointer;font-weight:500}
.muse-tablist button[aria-selected=true]{border-bottom-color:var(--muse-accent);font-weight:700}
.muse-tablist .muse-count{margin-left:6px;padding:0 7px;border-radius:999px;background:var(--muse-hover);color:var(--muse-fg)}
.muse-today{display:grid;gap:16px;margin-top:16px}
@media (min-width:760px){.muse-today{grid-template-columns:3fr 2fr}.muse-today>.wide{grid-column:1/-1}}
.muse-today>.muse-card{margin:0;padding:12px 16px}
.muse-next{display:grid;grid-template-columns:auto minmax(0,1fr);gap:2px 10px;padding:10px 0;border-top:1px solid var(--muse-border)}
.muse-next:first-of-type{border-top:0}
.muse-next>svg{grid-row:1/span 2;margin-top:3px}
.muse-link{padding:0;border:0;background:none;color:var(--muse-accent);text-decoration:underline;text-underline-offset:2px;cursor:pointer;font-size:inherit}
.muse-root [hidden]{display:none!important}
/* Calendar sub-tab (1.0.4): the approved prototype; colours come from the host theme */
.muse-root{--cal-paper:var(--color-card,var(--dt-card,Canvas));--cal-edge:color-mix(in srgb,var(--muse-fg) 5%,var(--cal-paper));--cal-shadow:0 1px 2px rgba(10,20,40,.06),0 10px 28px rgba(10,30,80,.10);--cal-hole:#3b3f47;--cal-ring-edge:#7d828b;
  --cal-link:var(--muse-accent);--cal-check:var(--muse-accent);--cal-check-fg:var(--muse-accent-fg);--cal-red:var(--muse-danger);--cal-cell:44px;
  --curl-a:color-mix(in srgb,var(--cal-paper) 87%,#000);--curl-b:color-mix(in srgb,var(--cal-paper) 70%,#fff);--curl-c:color-mix(in srgb,var(--cal-paper) 96%,#000);--curl-d:color-mix(in srgb,var(--cal-paper) 79%,#000)}
:root.dark .muse-root{--cal-paper:color-mix(in srgb,var(--muse-fg) 7%,var(--color-background,var(--dt-background,Canvas)));
  --cal-shadow:0 1px 2px rgba(0,0,0,.4),0 12px 30px rgba(0,0,0,.45);--cal-hole:#000;--cal-ring-edge:#6d727a;
  --curl-a:color-mix(in srgb,var(--cal-paper) 70%,#000);--curl-b:color-mix(in srgb,var(--cal-paper) 78%,#fff);--curl-c:color-mix(in srgb,var(--cal-paper) 90%,#fff);--curl-d:color-mix(in srgb,var(--cal-paper) 60%,#000)}
@media (min-width:900px){.muse-root{--cal-cell:52px}}
.muse-cal{margin-top:16px}
.muse-cal-body{display:grid;grid-template-columns:minmax(0,1fr);gap:28px}
@media (min-width:900px){.muse-cal-body{grid-template-columns:minmax(0,440px) minmax(0,1fr);gap:40px;align-items:start}}
.muse-cal-left{position:relative;min-width:0}
/* hero total */
.muse-cal-hero{position:relative;text-align:center;padding:4px 0 18px}
.muse-cal-amount{display:inline-flex;justify-content:center;margin:0;font-size:2.75rem;font-weight:800;letter-spacing:-.02em;line-height:1.12;font-variant-numeric:tabular-nums}
.muse-cal-slot{display:inline-block;position:relative;overflow:hidden;height:1.12em;vertical-align:top}
.muse-cal-slot>span{display:block}
.muse-cal-slot>span.old{position:absolute;left:0;top:0}
.muse-cal-extra{margin:0;font-weight:600;font-size:.95rem;font-variant-numeric:tabular-nums}
.muse-cal-label{margin:2px 0 0;color:var(--muse-muted);font-size:.9rem}
.muse-cal-tag{position:absolute;top:2px;right:0}
.muse-cal-invite{margin:10px 0 0;display:flex;flex-direction:column;align-items:center;gap:8px;color:var(--muse-soft);font-size:.9rem}
/* filter row: house segmented control + the ⓘ button, actions at the right */
.muse-cal-top{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:0 0 26px}
.muse-cal-top .muse-seg{flex-wrap:nowrap;min-width:0}
.muse-cal-top .muse-seg button{padding:0 10px;font-size:.9rem}
.muse-cal-ibtn{flex:none;width:var(--muse-ctl);height:var(--muse-ctl);padding:0;border-radius:999px}
.muse-cal-ibtn svg{width:20px;height:20px}
/* desk calendar card */
.muse-cal-card{position:relative;margin:0 0 12px;padding:22px 12px 8px;background:var(--cal-paper);border-radius:18px;box-shadow:var(--cal-shadow)}
.muse-cal-card::before,.muse-cal-card::after{content:"";position:absolute;left:7px;right:7px;bottom:-5px;height:24px;border-radius:0 0 16px 16px;background:var(--cal-edge);box-shadow:0 2px 6px rgba(10,30,80,.10);z-index:-1}
.muse-cal-card::after{left:15px;right:15px;bottom:-10px;z-index:-2}
.muse-cal-rings{position:absolute;left:20px;right:20px;top:-12px;display:flex;justify-content:space-between;pointer-events:none;z-index:3}
.muse-cal-rings svg{display:block;width:9px;height:26px}
.muse-cal-wrap{position:relative;touch-action:pan-y}
@media (pointer:coarse){.muse-cal-wrap{user-select:none}}
.muse-cal-page{background:var(--cal-paper)}
.muse-cal-page.over{position:absolute;left:0;right:0;top:0;z-index:4}
.muse-cal-head{display:flex;align-items:center;justify-content:space-between;padding:0 2px 2px 8px}
.muse-cal-month{margin:0;font-size:1.15rem;font-weight:700;line-height:1.3}
.muse-cal-title{display:flex;align-items:center;gap:4px;min-width:0}.muse-cal-title .muse-btn{height:28px;padding:0 8px;font-size:.85rem}
.muse-cal-month span{font-weight:400;color:var(--muse-muted)}
.muse-cal-nav{display:flex}
.muse-cal-nav button{display:grid;place-items:center;width:var(--muse-ctl);height:var(--muse-ctl);padding:0;border:0;border-radius:999px;background:none;color:var(--muse-muted);cursor:pointer}
.muse-cal-nav button:hover{background:var(--muse-hover);color:var(--muse-fg)}
.muse-cal-nav svg{width:18px;height:18px}
.muse-cal-wd{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));padding:2px 0 0;font-size:.7rem;color:var(--muse-muted);text-align:center}
.muse-cal-row{display:grid;grid-template-columns:repeat(7,minmax(0,1fr));height:var(--cal-cell);transform-origin:top}
.muse-cal-cell{position:relative;display:flex;align-items:center;justify-content:center;min-width:0;padding:0;border:0;border-radius:10px;background:none;color:inherit;font-size:.98rem;font-variant-numeric:tabular-nums}
button.muse-cal-cell{cursor:pointer}
button.muse-cal-cell:hover{background:var(--muse-hover)}
.muse-cal-cell.out{opacity:.32}
.muse-cal-box{--t:calc(var(--cal-cell) * .76);position:relative;display:grid;place-items:center;width:var(--t);height:var(--t)}
.muse-cal-num{display:grid;place-items:center;width:30px;height:30px;border-radius:50%}
.muse-cal-today .muse-cal-num{background:var(--muse-fg);color:var(--cal-paper);font-weight:700}
/* glossy letter tile (palette colour in --c) */
.muse-cal-tile{position:absolute;inset:0;display:grid;place-items:center;overflow:hidden;border-radius:26%;color:#fff;font-weight:800;font-size:calc(var(--t) * .46);letter-spacing:-.02em;
  background:linear-gradient(180deg,color-mix(in srgb,var(--c) 62%,#fff) 0%,var(--c) 50%,color-mix(in srgb,var(--c) 80%,#000) 100%);
  box-shadow:inset 0 1px 0 rgba(255,255,255,.5),inset 0 -1px 0 rgba(0,0,0,.2),0 1px 3px rgba(0,0,0,.22)}
.muse-cal-tile::after{content:"";position:absolute;left:8%;right:8%;top:3%;height:44%;border-radius:40% 40% 50% 50%/60% 60% 40% 40%;background:linear-gradient(180deg,rgba(255,255,255,.42),rgba(255,255,255,0))}
.muse-cal-tile.logo{background:linear-gradient(180deg,color-mix(in srgb,var(--c) 86%,#fff),var(--c) 55%,color-mix(in srgb,var(--c) 90%,#000))}
.muse-cal-tile.logo::after{opacity:.4}
.muse-cal-tile svg{position:relative;width:58%;height:58%;fill:currentColor}
:root.dark .muse-root .muse-cal-tile.logo:not(.mail){box-shadow:inset 0 0 0 1px rgba(255,255,255,.14),0 1px 3px rgba(0,0,0,.4)}
.muse-cal-tile.pic{background:#fff;box-shadow:inset 0 0 0 1px rgba(0,0,0,.1)}
.muse-cal-tile.pic::after{display:none}
.muse-cal-tile img{width:76%;height:76%;object-fit:contain;position:relative}
.muse-cal-tile.mail{color:var(--c);background:color-mix(in srgb,var(--c) 14%,var(--cal-paper));box-shadow:none;border:1.5px dashed color-mix(in srgb,var(--c) 70%,transparent)}
.muse-cal-tile.mail::after{display:none}
.muse-cal-badge{position:absolute;right:-6px;bottom:-5px;display:grid;place-items:center;min-width:17px;height:17px;padding:0 3px;border-radius:9px;background:var(--cal-paper);color:var(--muse-fg);font-size:.66rem;font-weight:700;line-height:1;box-shadow:0 0 0 1px var(--muse-border),0 1px 2px rgba(0,0,0,.14)}
.muse-cal-today .muse-cal-badge{background:var(--muse-fg);color:var(--cal-paper);box-shadow:0 0 0 2px var(--cal-paper)}
.muse-cal-check{position:absolute;left:-5px;bottom:-5px;display:grid;place-items:center;width:16px;height:16px;border-radius:50%;background:var(--cal-check);color:var(--cal-check-fg);box-shadow:0 0 0 2px var(--cal-paper)}
.muse-cal-check svg{width:10px;height:10px}
.muse-cal-mail{position:absolute;right:-6px;top:-5px;display:grid;place-items:center;width:17px;height:17px;border-radius:50%;background:var(--cal-paper);color:var(--muse-fg);box-shadow:0 0 0 1px var(--muse-border)}
.muse-cal-mail svg{width:10px;height:10px}
.muse-cal-more{position:absolute;right:-8px;top:-6px;display:grid;place-items:center;height:16px;padding:0 4px;border-radius:8px;background:var(--muse-fg);color:var(--cal-paper);font-size:.62rem;font-weight:700;line-height:1}
.muse-cal-mark{position:absolute;right:-3px;bottom:-4px;display:grid;place-items:center;width:17px;height:17px;border-radius:50%;background:var(--cal-paper);color:var(--muse-fg);box-shadow:0 0 0 1px var(--muse-border)}
.muse-cal-mark svg{width:11px;height:11px}
.muse-cal-mark.over{background:var(--cal-red);color:#fff;box-shadow:0 0 0 2px var(--cal-paper)}
/* page roll-up */
.muse-cal-curl{position:absolute;left:-7px;right:-7px;z-index:8;pointer-events:none;border-radius:12px/50%;
  background:linear-gradient(180deg,var(--curl-a) 0%,var(--curl-b) 26%,var(--curl-c) 58%,var(--curl-d) 100%);
  box-shadow:0 16px 18px -10px rgba(0,0,0,.42),0 -3px 8px -4px rgba(0,0,0,.18),inset 0 -6px 10px -6px rgba(0,0,0,.18)}
/* upcoming */
.muse-cal-up{min-width:0}
.muse-cal-right{min-width:0}
.muse-cal-spend{margin:0 0 22px;padding:14px 14px 6px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card)}
.muse-cal-spend h3{margin:0;font-size:1rem}
.muse-cal-spend h4{margin:0;font-size:.85rem;font-weight:600;color:var(--muse-muted)}
.muse-cal-spend-row{display:grid;grid-template-columns:36px minmax(0,1fr) auto;align-items:center;gap:12px;min-height:48px;padding:4px 0}
.muse-cal-spend-row.change{grid-template-columns:minmax(0,1fr)}
.muse-cal-spend .muse-sub{margin:4px 0 8px}
.muse-cal-up-head{position:relative;display:flex;align-items:center;justify-content:space-between;gap:12px;margin:0 0 4px}
.muse-cal-up-head h3{margin:0;font-size:1.25rem;font-weight:700}
.muse-cal-sort{display:inline-flex;align-items:center;gap:4px;height:var(--muse-ctl);padding:0 6px;border:0;border-radius:var(--muse-radius);background:none;color:var(--cal-link);font-weight:600;font-size:.9rem;cursor:pointer}
.muse-cal-sort:hover{background:var(--muse-hover)}
.muse-cal-sort svg{width:14px;height:14px}
.muse-cal-menu{position:absolute;right:0;top:calc(100% + 4px);z-index:20;min-width:180px;padding:4px;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) + 2px);background:var(--color-popover,var(--dt-popover,Canvas));box-shadow:0 10px 30px rgba(0,0,0,.18)}
.muse-cal-menu button{display:flex;align-items:center;justify-content:space-between;gap:12px;width:100%;height:var(--muse-ctl);padding:0 10px;border:0;border-radius:var(--muse-radius);background:none;cursor:pointer;text-align:left}
.muse-cal-menu button:hover{background:var(--muse-hover)}
.muse-cal-menu button[aria-checked=true]{font-weight:700}
.muse-cal-menu svg{width:14px;height:14px}
.muse-cal-clip{position:relative;overflow:hidden}
.muse-cal-list{margin:0;padding:0;list-style:none}
.muse-cal-it{display:grid;grid-template-columns:36px minmax(0,1fr) auto;align-items:center;gap:12px;width:100%;min-height:54px;padding:6px 4px;border:0;border-radius:var(--muse-radius);background:none;text-align:left;cursor:pointer}
.muse-cal-it:hover{background:var(--muse-hover)}
.muse-cal-ic{--t:34px;position:relative;width:34px;height:34px}
.muse-cal-round{display:grid;place-items:center;width:34px;height:34px;border-radius:50%;background:var(--muse-tint);color:var(--muse-accent)}
.muse-cal-round svg{width:17px;height:17px}
.muse-cal-round.over{background:color-mix(in srgb,var(--cal-red) 16%,transparent);color:var(--cal-red)}
.muse-cal-t{display:block;font-weight:600;font-size:.95rem;line-height:1.3;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.muse-cal-s{display:block;color:var(--muse-muted);font-size:.8rem;line-height:1.3;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.muse-cal-v{font-weight:650;font-size:.95rem;white-space:nowrap;font-variant-numeric:tabular-nums}
.muse-cal-v.soft{font-weight:500;color:var(--muse-muted);font-size:.85rem}
.muse-cal-v.over{color:var(--cal-red);font-weight:700;font-size:.85rem}
.muse-cal-up .muse-empty{margin:8px 0}
/* sheets (dialog; bottom sheet on phones); explicit margin and inset because host resets (*{margin:0}) drop the UA centering */
.muse-cal-dlg{position:fixed;inset:0;margin:auto;width:min(520px,calc(100vw - 32px));max-height:min(88vh,860px);padding:0;border:1px solid var(--muse-border);border-radius:calc(var(--muse-radius) * 2);background:var(--color-popover,var(--dt-popover,Canvas));color:var(--muse-fg);box-shadow:0 24px 70px rgba(0,0,0,.35);overflow:auto}
.muse-cal-dlg.wide{width:min(700px,calc(100vw - 32px))}
.muse-cal-dlg::backdrop{background:rgba(2,10,20,.45)}
@media (max-width:600px){.muse-cal-dlg,.muse-cal-dlg.wide{width:100%;max-width:100%;max-height:90vh;margin:auto 0 0;border-bottom:0;border-radius:18px 18px 0 0}}
.muse-cal-dlg-head{position:sticky;top:0;z-index:2;display:flex;align-items:center;gap:10px;padding:12px 12px 12px 16px;border-bottom:1px solid var(--muse-border);background:var(--color-popover,var(--dt-popover,Canvas))}
.muse-cal-dlg-head h2:focus{outline:none}
.muse-cal-dlg-head h2{margin:0;font-size:1.05rem;font-weight:700;min-width:0}
.muse-cal-dlg-head .muse-pill{flex:none}
.muse-cal-x{margin-left:auto;flex:none;width:var(--muse-ctl);padding:0}
.muse-cal-dlg-body{padding:12px 16px 16px}
.muse-cal-dl{display:grid;grid-template-columns:auto minmax(0,1fr);gap:6px 16px;margin:4px 0 0;font-size:.9rem}
.muse-cal-dl dt{color:var(--muse-muted)}
.muse-cal-dl dd{margin:0}
.muse-cal-actions{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:8px;margin-top:16px}
.muse-cal-note{margin:12px 0 0;color:var(--muse-muted);font-size:.8rem}
.muse-cal-form{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:12px 12px;margin-top:8px}
.muse-cal-form .muse-field{margin:0;max-width:none;grid-template-columns:minmax(0,1fr);min-width:0}
.muse-cal-form .full{grid-column:1/-1}
/* WebKit gives date inputs a wide intrinsic min-width; min-width:0 lets them shrink to their column */
.muse-cal-form .muse-input,.muse-cal-form .muse-select{width:100%;min-width:0;box-sizing:border-box}
.muse-cal-pair{display:grid;grid-template-columns:minmax(0,1fr) 6.5rem;gap:8px}
.muse-cal-sw{display:flex;flex-wrap:wrap;gap:6px}
.muse-cal-sw label{position:relative;display:block;width:30px;height:30px;border-radius:9px;background:var(--c);cursor:pointer}
.muse-cal-sw input{position:absolute;inset:0;opacity:0;margin:0;cursor:pointer}
.muse-cal-sw input:checked+span{position:absolute;inset:-4px;border:2px solid var(--muse-fg);border-radius:12px}
.muse-cal-sw input:focus-visible+span{position:absolute;inset:-4px;outline:2px solid var(--muse-ring);border-radius:12px}
.muse-cal-picks{display:flex;flex-wrap:wrap;gap:6px}
.muse-cal-picks button{height:32px;padding:0 12px;border:1px solid var(--muse-border);border-radius:999px;background:var(--muse-card);cursor:pointer;font-size:.85rem}
.muse-cal-picks button:hover{background:var(--muse-hover)}
.muse-cal-picks button{display:inline-flex;align-items:center;gap:8px;padding-left:6px}
.muse-cal-picks .muse-cal-ic{--t:22px;width:22px;height:22px}
@media (max-width:600px){.muse-cal-form{grid-template-columns:minmax(0,1fr)}.muse-cal-picks button{height:44px}
  .muse-cal-sw{gap:14px}.muse-cal-sw label::before{content:"";position:absolute;inset:-7px}.muse-cal-title .muse-btn{min-height:44px}}
.muse-cal-stats{display:grid;grid-template-columns:repeat(3,minmax(0,1fr));gap:8px;margin:12px 0}
.muse-cal-stat{padding:10px 12px;border:1px solid var(--muse-border);border-radius:var(--muse-radius);background:var(--muse-card);min-width:0}
.muse-cal-stat b{display:block;font-size:1rem;font-variant-numeric:tabular-nums}
.muse-cal-stat span{display:block;color:var(--muse-muted);font-size:.78rem}
@media (max-width:600px){.muse-cal-stats{grid-template-columns:minmax(0,1fr) minmax(0,1fr)}.muse-cal-stat:first-child{grid-column:1/-1}}
.muse-cal-chart{margin:4px 0 16px}
.muse-cal-bars{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));align-items:end;gap:6px;height:96px;padding-top:4px;border-bottom:1px solid var(--muse-border)}
.muse-cal-bars span{display:block;border-radius:4px 4px 0 0;background:color-mix(in srgb,var(--muse-accent) 45%,transparent)}
.muse-cal-bars span.now{background:var(--muse-accent)}
.muse-cal-bars span i{display:block;border-radius:4px 4px 0 0;background:color-mix(in srgb,var(--muse-fg) 25%,transparent)}
.muse-cal-axis{display:grid;grid-template-columns:repeat(12,minmax(0,1fr));gap:6px;margin-top:4px;color:var(--muse-muted);font-size:.68rem;text-align:center}
.muse-cal-tools{display:flex;flex-wrap:wrap;align-items:center;gap:8px;margin:8px 0}
.muse-cal-tools .muse-search{flex:1 1 180px}
.muse-cal-tools .muse-search .muse-input{width:100%;padding-left:36px}
.muse-cal-subrow{display:grid;grid-template-columns:36px minmax(0,1fr) auto;align-items:center;gap:12px;padding:10px 0}
.muse-cal-subrow+.muse-item-actions{margin:0 0 10px 48px}
.muse-cal-sec{display:flex;align-items:center;justify-content:space-between;gap:8px;margin:16px 0 4px}
.muse-cal-sec h3{margin:0;font-size:.95rem;font-weight:600}
.muse-cal-foot{display:flex;flex-wrap:wrap;justify-content:flex-end;gap:8px;margin-top:16px;padding-top:12px;border-top:1px solid var(--muse-border)}
`;

const MUSE_MONTHS = ['Jan','Feb','Mar','Apr','May','Jun','Jul','Aug','Sep','Oct','Nov','Dec'];
function museTime(value, withTime) {
  if (typeof value !== 'number' || !isFinite(value)) return '';
  const d = new Date(value * 1000), p = n => String(n).padStart(2, '0');
  return MUSE_MONTHS[d.getMonth()] + ' ' + d.getDate() + (withTime ? ' ' + p(d.getHours()) + ':' + p(d.getMinutes()) : '');
}

const MUSE_WEEKDAYS = ['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday'];
const MUSE_REPEATS = [['none','None'],['day','Daily'],['weekdays','Weekdays'],['week','Weekly'],['month','Monthly'],['days','Every N days'],['spaced','Spaced review']];
// Follow-ups (R14): a plain name per row kind, and the button words where Done, Snooze or Drop means something more exact.
const MUSE_FOLLOWUP_KINDS = {commitment:'Commitment', open_loop:'Open loop', annual_date:'Date', suggestion:'Suggestion',
  touch:'Keep in touch', decision:'Decision review', dated:'Travel or renewal'};
const MUSE_FOLLOWUP_WORDS = {touch: {done:'Talked', snooze:'Snooze 1 week'}, decision: {done:'Still right', snooze:'Snooze 30 days'},
  suggestion: {done:'Yes', drop:'No'}};
function museFollowupLabel(kind, verb) {
  return (MUSE_FOLLOWUP_WORDS[kind] || {})[verb] || {done:'Done', snooze:'Snooze until tomorrow', drop:'Drop'}[verb] || verb;
}
// A row's time: the date alone at midnight (a date's day), else date and time.
function museWhenText(when) {
  if (typeof when !== 'number' || !isFinite(when)) return '';
  const d = new Date(when * 1000);
  return museTime(when, Boolean(d.getHours() || d.getMinutes()));
}
// A commitment's repeat rule as words, e.g. "every Monday 9:00"; weekday, day and time are the profile's (code-derived).
function museRepeatText(r) {
  if (!r || typeof r !== 'object') return '';
  const at = typeof r.at === 'string' ? ' ' + r.at.replace(/^0(\d)/, '$1') : '';
  const rule = {day: 'every day', weekdays: 'every weekday', month: 'every month on day ' + r.day, days: 'every ' + r.n + ' days',
    week: 'every ' + (MUSE_WEEKDAYS[r.weekday] || 'week')}[r.every];
  return rule ? rule + at : '';
}
function museLocalInput(value) {
  if (typeof value !== 'number' || !isFinite(value)) return '';
  const d = new Date(value * 1000), p = n => String(n).padStart(2, '0');
  return d.getFullYear() + '-' + p(d.getMonth() + 1) + '-' + p(d.getDate()) + 'T' + p(d.getHours()) + ':' + p(d.getMinutes());
}
// Only the fields the user changed: a resent due time would re-arm the reminder, a resent repeat would re-anchor the series.
function museCommitmentChanges(item, d) {
  const body = {}, every = item.repeat ? item.repeat.every : 'none', prepare = d.prepare.trim();
  if (d.what.trim() !== (item.what || '')) body.what = d.what.trim();
  if (d.due && d.due !== museLocalInput(item.due_at)) body.due_at = Math.floor(new Date(d.due).getTime() / 1000);
  if (d.repeat !== every || (d.repeat === 'days' && Number(d.every_days) !== item.repeat.n)) {
    body.repeat = d.repeat;
    if (d.repeat === 'days') body.every_days = Number(d.every_days);
  }
  if (prepare !== (item.prepare || '')) body.prepare = prepare;
  if (prepare && d.output !== (item.output || 'answer')) body.output = d.output;
  return body;
}

function museNextBriefText(value) {
  if (typeof value !== 'string') return '';
  const match = /^(\d{4})-(0[1-9]|1[0-2])-(0[1-9]|[12]\d|3[01])T([01]\d|2[0-3]):([0-5]\d)(?::([0-5]\d)(?:\.\d+)?)?(?:Z|[+-](?:[01]\d|2[0-3]):[0-5]\d)?$/.exec(value);
  return match ? match[1] + '-' + match[2] + '-' + match[3] + ' ' + match[4] + ':' + match[5] : '';
}
function museCheckinText(status) {
  const n = status && status.notice;
  switch (status && status.state) {
    case 'requested': case 'offered': return 'Briefing requested. It is on its way and will arrive in chat.';
    case 'failed': return 'The last Briefing did not finish' + (n ? ' (a failure notice was sent).' : '.');
    case 'done':
      if (!n) return 'The last Briefing is done.';
      if (n.state === 'scheduled') return 'The Briefing is held' + (n.reason ? ' (' + n.reason + ')' : '') + (n.until ? ' until ' + new Date(n.until * 1000).toLocaleTimeString() : '') + '.';
      if (n.state === 'withdrawn') return 'The Briefing was not delivered' + (n.reason ? ': ' + n.reason : '') + '.';
      return 'The last Briefing was ' + (n.state === 'sent' ? 'delivered' : 'queued for delivery') + '.';
    default: return '';
  }
}
function museSafeUrl(url) { return /^(https?:|mailto:)/i.test(url) ? url : null; }
function museStatus(error) {
  if (!error || typeof error !== 'object') return null;
  if (typeof error.status === 'number') return error.status;
  if (typeof error.statusCode === 'number') return error.statusCode;
  const text = typeof error.message === 'string' ? error.message : '';
  const match = /(?:^|\s)(\d{3}):/.exec(text);
  return match ? Number(match[1]) : null;
}
function museErrorBody(error) {
  if (!error || typeof error !== 'object') return null;
  const body = error.body;
  if (body && typeof body === 'object') return body;
  if (typeof body === 'string') {
    const text = body.trim();
    if (text.startsWith('{') || text.startsWith('[')) {
      try { const parsed = JSON.parse(text); return parsed && typeof parsed === 'object' ? parsed : null; } catch (e) {}
    }
  }
  const message = typeof error.message === 'string' ? error.message : '';
  const start = message.indexOf('{');
  if (start >= 0) {
    const end = message.lastIndexOf('}');
    for (const text of end >= start ? [message.slice(start, end + 1), message.slice(start)] : [message.slice(start)]) {
      try { const parsed = JSON.parse(text); if (parsed && typeof parsed === 'object') return parsed; } catch (e) {}
    }
  }
  return null;
}
function museErrorText(error) {
  const detail = error && typeof error === 'object' ? error.detail : null;
  if (detail && typeof detail === 'object' && typeof detail.message === 'string' && detail.message) return detail.message;
  if (typeof detail === 'string' && detail) return detail;
  const body = museErrorBody(error);
  if (body) {
    const wrapped = body.detail;
    if (wrapped && typeof wrapped === 'object' && typeof wrapped.message === 'string' && wrapped.message) return wrapped.message;
    if (typeof wrapped === 'string' && wrapped) return wrapped;
    if (typeof body.message === 'string' && body.message) return body.message;
    if (typeof body.error === 'string' && body.error) return body.error;
  }
  return String((error && error.message) || error || 'Request failed.');
}
function museErrorCode(error) {
  if (!error || typeof error !== 'object') return '';
  if (error.detail && typeof error.detail === 'object' && typeof error.detail.code === 'string') return error.detail.code;
  if (typeof error.code === 'string') return error.code;
  const body = museErrorBody(error);
  if (!body) return '';
  if (body.detail && typeof body.detail === 'object' && typeof body.detail.code === 'string') return body.detail.code;
  if (typeof body.code === 'string') return body.code;
  if (typeof body.detail === 'string') {
    try {
      const parsed = JSON.parse(body.detail);
      if (parsed && typeof parsed === 'object' && typeof parsed.code === 'string') return parsed.code;
    } catch (e) {}
  }
  return '';
}
function museInvalidMetadata(error) {
  return museStatus(error) === 409 && museErrorCode(error) === 'invalid_metadata';
}
function museConflict(error) {
  return museStatus(error) === 409 && !museInvalidMetadata(error);
}
function museCanWrite(writes, token) {
  return Array.isArray(writes) && (writes.includes(token) || writes.includes('preferences'));
}

const MUSE_BROWSER_LISTS = [
  {id:'candidates', label:'Candidates', path:'/candidates', empty:'No candidates logged', hint:'Skipped duplicate and handled patrol items from the last 30 days appear here.'},
  {id:'assignments', label:'Assignments', path:'/assignments', empty:'No assignments yet', hint:'Work Muse handed to executors appears here.'},
  {id:'watches', label:'Watches', path:'/watches', empty:'No watches', hint:'Scheduled checks for open goals appear here.'},
  {id:'sources', label:'Sources', path:'/sources', empty:'No sources recorded yet', hint:'External sources Muse has checked appear here.'},
  {id:'interests', label:'Interests', path:'/interests', empty:'No interests yet', hint:'Topics Muse researches for your feed appear here.'},
  {id:'annual-dates', label:'Annual dates', path:'/annual-dates', empty:'No annual dates saved', hint:'Birthdays, anniversaries, renewals and deadlines Muse remembers appear here.'},
];
function museBrowserKey(item) {
  if (!item || typeof item !== 'object') return '';
  const value = item.id !== undefined && item.id !== null ? item.id : item.source_id;
  return value === undefined || value === null ? '' : String(value);
}
function museBrowserParts(listId, item) {
  const row = item && typeof item === 'object' ? item : {};
  const s = v => typeof v === 'string' ? v : typeof v === 'number' ? String(v) : '';
  const when = (word, v) => { const t = museTime(v, true); return t ? word + ' ' + t : ''; };
  const join = parts => parts.filter(Boolean).join(' · ');
  const id = s(row.id), source = s(row.source_id);
  if (listId === 'candidates') return {
    title: s(row.title) || id,
    text: s(row.why),
    meta: join([s(row.state), s(row.verdict), s(row.do), s(row.rule) && 'Rule ' + s(row.rule), s(row.topic), source]),
    side: when('At', row.at),
  };
  if (listId === 'assignments') return {
    title: s(row.goal_title) || s(row.goal_id) || id,
    text: join([s(row.executor) && 'Executor ' + s(row.executor), s(row.rule) && 'Rule ' + s(row.rule)]),
    meta: join([s(row.state), s(row.goal_title) && s(row.goal_id) && 'Goal ' + s(row.goal_id), s(row.tell) && 'Tell ' + s(row.tell)]),
    side: when('Expected end', row.expected_end) || when('Next check', row.next_check) || when('Checked', row.checked_at) || when('Opened', row.opened_at),
  };
  if (listId === 'watches') return {
    title: s(row.goal_title) || s(row.goal_id) || s(row.key) || id,
    text: join([s(row.schedule) && 'Schedule ' + s(row.schedule), s(row.check) && 'Check ' + s(row.check)]),
    meta: join([s(row.state), s(row.goal_title) && s(row.goal_id) && 'Goal ' + s(row.goal_id)]),
    side: when('Checked', row.last_checked) || when('Expires', row.expires),
  };
  if (listId === 'sources') return {
    title: source || id,
    text: join([s(row.limitation_code), row.gap ? 'Gap' : '']),
    meta: join([s(row.state), row.health ? 'Health alert' : '', when('Checked', row.last_checked), when('Last success', row.last_success)]),
    side: '',
  };
  if (listId === 'interests') return {
    title: s(row.title) || id,
    text: '',
    meta: join([s(row.state), when('Created', row.created)]),
    side: when('Expires', row.expires),
  };
  const month = row.month !== undefined && row.month !== null ? s(row.month) : '', day = row.day !== undefined && row.day !== null ? s(row.day) : '';
  const date = s(row.date) || (month && day ? month.padStart(2, '0') + '-' + day.padStart(2, '0') : '');
  const lead = Array.isArray(row.lead) ? row.lead.join(', ') : row.lead !== undefined && row.lead !== null ? s(row.lead) : '';
  return {
    title: s(row.label) || id,
    text: '',
    meta: join([s(row.state), s(row.kind), date, lead ? 'Lead ' + lead + ' days' : '']),
    side: when('Created', row.created),
  };
}

// Inline Markdown to React nodes. Raw HTML is never interpreted: React escapes every string.
function museInline(h, text, key) {
  const re = /(`+)([^`]|[^`][\s\S]*?[^`])\1(?!`)|!?\[([^\]]*)\]\(([^)\s]+)(?:\s+"[^"]*")?\)|\*\*([\s\S]+?)\*\*|~~([\s\S]+?)~~|\*([^*\s][^*]*?)\*|(https?:\/\/[^\s<>)\]]+)/g;
  const out = [];
  let last = 0, m, n = 0;
  const link = (label, url, k) => {
    const safe = museSafeUrl(url);
    return safe ? h('a', {key:k, href:safe, target:'_blank', rel:'noopener noreferrer'}, label) : label;
  };
  while ((m = re.exec(text))) {
    if (m.index > last) out.push(text.slice(last, m.index));
    const k = key + ':' + n++;
    if (m[2] !== undefined) out.push(h('code', {key:k}, m[2].trim()));
    else if (m[4] !== undefined) out.push(link(museInline(h, m[3] || m[4], k), m[4], k));
    else if (m[5] !== undefined) out.push(h('strong', {key:k}, museInline(h, m[5], k)));
    else if (m[6] !== undefined) out.push(h('del', {key:k}, museInline(h, m[6], k)));
    else if (m[7] !== undefined) out.push(h('em', {key:k}, museInline(h, m[7], k)));
    else out.push(link(m[8], m[8], k));
    last = re.lastIndex;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}

const museNorm = t => String(t || '').toLowerCase().replace(/[^\p{L}\p{N}]+/gu, '');
// Drop a leading H1 that repeats the title; Feed files also end with a "## Sources" list shown separately.
function museBody(body, title, feed) {
  let text = String(body || '');
  const b = museNorm(title);
  for (let first, a; (first = /^\s*#\s+(.+?)\s*#*\s*(?:\n+|$)/.exec(text)) && b && ((a = museNorm(first[1])) === b || (Math.min(a.length, b.length) >= 8 && (a.includes(b) || b.includes(a))));) text = text.slice(first[0].length);
  if (!feed) return text;
  const marker = '\n\n## Sources\n', at = text.lastIndexOf(marker);
  if (at >= 0 && text.slice(at + marker.length).split('\n').every(line => !line || line.startsWith('- '))) text = text.slice(0, at);
  return text;
}

function museSource(h, source, key) {
  const safe = museSafeUrl(source);
  let url;
  try { url = safe && new URL(safe); } catch (e) { url = null; }
  if (!url || url.protocol === 'mailto:') return safe ? h('a', {href:safe, target:'_blank', rel:'noopener noreferrer'}, source.replace(/^mailto:/i, '')) : source;
  let path = url.pathname === '/' ? '' : url.pathname + url.search;
  try { path = decodeURIComponent(path); } catch (e) {}
  return [h('a', {key:key + 'a', href:safe, target:'_blank', rel:'noopener noreferrer'}, url.hostname.replace(/^www\./, '')), path && h('span', {key:key + 'p', className:'muse-src-path'}, ' ' + path.slice(0, 60))];
}

function museMarkdown(h, source) {
  const lines = String(source || '').replace(/\r\n?/g, '\n').split('\n');
  const item = /^(\s*)([-*+]|\d{1,9}[.)])\s+(.*)$/;
  const cells = line => line.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());
  let key = 0;
  function list(i, indent) {
    const ordered = /\d/.test(item.exec(lines[i])[2]);
    const items = [];
    while (i < lines.length) {
      const m = item.exec(lines[i]);
      if (!m || m[1].length < indent || (m[1].length > indent)) break;
      if (/\d/.test(m[2]) !== ordered) break;
      const children = [museInline(h, m[3], 'li' + key++)];
      i++;
      while (i < lines.length) {
        const next = item.exec(lines[i]);
        if (next && next[1].length > indent) { const sub = list(i, next[1].length); children.push(sub.node); i = sub.next; }
        else if (lines[i].trim() && !next && /^\s{2,}\S/.test(lines[i])) { children.push(' ', museInline(h, lines[i].trim(), 'lc' + key++)); i++; }
        else break;
      }
      items.push(h('li', {key:'i' + key++}, ...children));
    }
    return {node:h(ordered ? 'ol' : 'ul', {key:'l' + key++}, ...items), next:i};
  }
  const blocks = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    let m;
    if (!line.trim()) { i++; continue; }
    if ((m = /^\s*(`{3,}|~{3,})/.exec(line))) {
      const body = [];
      for (i++; i < lines.length && !lines[i].trim().startsWith(m[1]); i++) body.push(lines[i]);
      i++;
      blocks.push(h('pre', {key:'b' + key++}, h('code', null, body.join('\n'))));
    } else if ((m = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line))) {
      blocks.push(h('h' + m[1].length, {key:'b' + key++}, museInline(h, m[2], 'h' + key)));
      i++;
    } else if (/^\s{0,3}([-*_])(\s*\1){2,}\s*$/.test(line)) { blocks.push(h('hr', {key:'b' + key++})); i++; }
    else if (/^\s*>/.test(line)) {
      const quote = [];
      for (; i < lines.length && /^\s*>/.test(lines[i]); i++) quote.push(lines[i].replace(/^\s*> ?/, ''));
      blocks.push(h('blockquote', {key:'b' + key++}, museMarkdown(h, quote.join('\n'))));
    } else if (line.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-+:?\s*(\|\s*:?-+:?\s*)*\|?\s*$/.test(lines[i + 1])) {
      const head = cells(line), rows = [];
      for (i += 2; i < lines.length && lines[i].trim() && lines[i].includes('|'); i++) rows.push(cells(lines[i]));
      blocks.push(h('div', {key:'b' + key++, className:'muse-tablewrap'}, h('table', null,
        h('thead', null, h('tr', null, ...head.map((c, j) => h('th', {key:j}, museInline(h, c, 'th' + j))))),
        h('tbody', null, ...rows.map((r, j) => h('tr', {key:j}, ...head.map((_, k) => h('td', {key:k}, museInline(h, r[k] || '', 'td' + j + k)))))))));
    } else if (item.test(line)) {
      const sub = list(i, item.exec(line)[1].length);
      blocks.push(sub.node); i = sub.next;
    } else {
      const para = [];
      for (; i < lines.length && lines[i].trim() && !/^\s*(#{1,6}\s|>|`{3,}|~{3,})/.test(lines[i]) && !item.test(lines[i]); i++) para.push(lines[i].trim());
      blocks.push(h('p', {key:'b' + key++}, museInline(h, para.join(' '), 'p' + key)));
    }
  }
  return blocks;
}

// The message a button asks the user to send to Muse in chat; the change itself goes through muse_manage there.
const MUSE_ASKS = {discuss:'I want to discuss or change {}.', feedback:'I have feedback on {}.', cancel:'Please cancel {}.',
  accept:'I accept {}; please take it on.', stop:'Please stop the reminders for {}.', dismiss:'Please dismiss {} as not useful.', useful:'Please mark {} as useful.'};
function museDraftText(item, kind, intent) {
  const name = String(item.title || item.metadata?.title || '').replace(/\s+/g, ' ').trim();
  const label = 'Muse ' + kind + ' ' + item.id + (name ? ' "' + (name.length > 120 ? name.slice(0, 119) + '…' : name) + '"' : '');
  return (MUSE_ASKS[intent] || MUSE_ASKS.discuss).replace('{}', () => label) + ' Read its current state before changing anything.';
}

// Desktop only: put the text into the message box of the focused chat, when that chat belongs to the profile and
// connection shown here. insertText reaches a mounted composer by session address and fails closed.
async function museComposerDraft(host, text, scope) {
  if (!scope.current()) return {ok:false, reason:'The connection or profile changed.'};
  const owner = host.state.focusedSessionOwner.get(), stored = host.state.focusedStoredSessionId.get();
  const same = (a, b) => (a || 'default') === (b || 'default');
  if (!stored || !owner || !same(owner.profile, scope.profile) || owner.connectionId !== scope.connection)
    return {ok:false, reason:'No chat of this profile is open next to this page.'};
  return await host.composer.insertText(stored, text) ? {ok:true} : {ok:false, reason:'The chat did not accept the text.'};
}

const MUSE_JOBS = {intake:'Intake', patrol:'Patrol', nightly:'Nightly review', feed:'Feed research', research:'Project research'};
const MUSE_RUN_STATES = {running:['Running',''], ok:['Completed','ok'], degraded:['Partly done','warn'], failed:['Failed','danger'], abandoned:['Lost','danger']};
const MUSE_RATINGS = {useful:'Useful', not_useful:'Not useful', stop:'Stopped'};
const MUSE_RULES = {claim_without_write:'claimed done without a write', tool_failure_unretried:'failed tool not retried',
  user_correction:'user corrected the agent', unrecorded_need:'need not recorded'};

const MUSE_FIELD_LABELS = {start_hour:'Start hour', end_hour:'End hour', ordinary_per_day:'Everyday notices a day',
  time_sensitive_per_day:'Time-sensitive notices a day', urgent_per_day:'Urgent notices a day', blocked_topics:'Topics to keep quiet',
  daily_max:'Muse\'s own messages a day', min_gap_minutes:'Time between messages', bundle_max:'Notices in one message',
  topic_pause_after:'Rest a topic I keep ignoring', topic_pause_days:'Days a topic rests',
  background_model:'Background model', background_provider:'Background provider', token_daily_max:'Daily token cap'};
// One help line per setting (spec §6); fields not listed here fall back to MUSE_FIELD_HINTS.
const MUSE_TEXT_FIELDS = ['background_model', 'background_provider'];
const MUSE_CURRENCIES = ['USD', 'EUR', 'GBP', 'AED', 'AFN', 'ALL', 'AMD', 'ANG', 'AOA', 'ARS', 'AUD', 'AWG', 'AZN', 'BAM', 'BBD', 'BDT', 'BGN', 'BHD', 'BIF', 'BMD', 'BND', 'BOB', 'BRL', 'BSD', 'BTN', 'BWP', 'BYN', 'BZD', 'CAD', 'CDF', 'CHF', 'CLP', 'CNY', 'COP', 'CRC', 'CUP', 'CVE', 'CZK', 'DJF', 'DKK', 'DOP', 'DZD', 'EGP', 'ERN', 'ETB', 'FJD', 'FKP', 'GEL', 'GHS', 'GIP', 'GMD', 'GNF', 'GTQ', 'GYD', 'HKD', 'HNL', 'HTG', 'HUF', 'IDR', 'ILS', 'INR', 'IQD', 'IRR', 'ISK', 'JMD', 'JOD', 'JPY', 'KES', 'KGS', 'KHR', 'KMF', 'KPW', 'KRW', 'KWD', 'KYD', 'KZT', 'LAK', 'LBP', 'LKR', 'LRD', 'LSL', 'LYD', 'MAD', 'MDL', 'MGA', 'MKD', 'MMK', 'MNT', 'MOP', 'MRU', 'MUR', 'MVR', 'MWK', 'MXN', 'MYR', 'MZN', 'NAD', 'NGN', 'NIO', 'NOK', 'NPR', 'NZD', 'OMR', 'PAB', 'PEN', 'PGK', 'PHP', 'PKR', 'PLN', 'PYG', 'QAR', 'RON', 'RSD', 'RUB', 'RWF', 'SAR', 'SBD', 'SCR', 'SDG', 'SEK', 'SGD', 'SHP', 'SLE', 'SOS', 'SRD', 'SSP', 'STN', 'SVC', 'SYP', 'SZL', 'THB', 'TJS', 'TMT', 'TND', 'TOP', 'TRY', 'TTD', 'TWD', 'TZS', 'UAH', 'UGX', 'UYU', 'UZS', 'VES', 'VND', 'VUV', 'WST', 'XAF', 'XCD', 'XOF', 'XPF', 'YER', 'ZAR', 'ZMW', 'ZWL'];  // ISO 4217 codes (the four most used first); the add-subscription form and the Settings currency share it  // free-text settings: trimmed, no spaces, blank = off
const MUSE_FIELD_HELP = {background_model:'The AI model Muse uses for its routine background checks (looking for new mail and messages, reading your chats for reminders, preparing check-ins, re-checking and grouping notices before they go out, writing your Feed). Leave empty to use the same model as your chat. A smaller, cheaper model saves tokens; if it is too weak, notices may be missed or worse, and Health warns if these checks start failing; a weaker model may also simply notice less, so compare for a few days. Chat, nightly review, research and weekly summaries always use your main model.',
  background_provider:'Optional. The provider of that model as Hermes names it, for example openrouter. Leave empty to use your main provider.',
  token_daily_max:'Most tokens Muse\'s background checks may use in a day. When reached, they pause until midnight; reading your messages, delivery and your own chats keep working. Leave No limit to never pause. Health warns if no usage is recorded.',
  start_hour:'Outside these hours Muse holds notices until morning.',
  daily_max:'Things Muse spots on its own. Your reminders, dates and the Briefing don\'t count.',
  min_gap_minutes:'Muse bundles what it finds and waits at least this long before the next message.',
  ordinary_per_day:'Ordinary notices, including reminders.', time_sensitive_per_day:'Things that matter today, like a payment due.',
  urgent_per_day:'Urgent ones may arrive during quiet hours. More than this are sent as time-sensitive.',
  bundle_max:'The rest wait for the next message.',
  topic_pause_after:'After this many ignored notices on one topic, Muse stops raising it for a while.',
  topic_pause_days:'8 to 90 days. “Not useful” and “Stop” always rest a topic for 30 days.',
  blocked_topics:'Muse never notifies you about these.'};
const MUSE_UNITS = {daily_max:'a day', ordinary_per_day:'a day', time_sensitive_per_day:'a day', urgent_per_day:'a day',
  topic_pause_after:'ignored', topic_pause_days:'days', bundle_max:'notices', token_daily_max:'M tokens'};
// Fields typed in a larger unit than they are stored in: the box shows millions of tokens (0.5 allowed), the file keeps raw tokens.
const MUSE_SCALE = {token_daily_max: 1e6};
const MUSE_ZERO_NONE = ['daily_max', 'token_daily_max'];  // 0 means no limit, so these have no Off
const MUSE_GAPS = [[0,'No wait'],[15,'15 minutes'],[30,'30 minutes'],[60,'1 hour'],[120,'2 hours'],[180,'3 hours'],[240,'4 hours'],
  [360,'6 hours'],[720,'12 hours'],[1440,'24 hours']];
// R12 presets (decisions.md Q4): normal = the shipped defaults; null = no limit.
const MUSE_PACE = {
  quiet: {daily_max:1, min_gap_minutes:240, bundle_max:2, ordinary_per_day:5, time_sensitive_per_day:2, urgent_per_day:1},
  normal: {daily_max:3, min_gap_minutes:180, bundle_max:3, ordinary_per_day:null, time_sensitive_per_day:3, urgent_per_day:2},
  chatty: {daily_max:6, min_gap_minutes:60, bundle_max:4, ordinary_per_day:null, time_sensitive_per_day:6, urgent_per_day:3}};
function musePaceOf(values) {
  const v = values || {}, norm = (k, x) => x === undefined || x === null || (k === 'daily_max' && x === 0) ? null : x;
  return Object.keys(MUSE_PACE).find(name => Object.entries(MUSE_PACE[name]).every(([k, x]) => norm(k, v[k]) === x)) || 'custom';
}
// hours (fractions allowed) as HH:MM: 7.5 → 07:30, 24 → 24:00
function museHour(n) { const m = Math.round(n * 60); return String(Math.floor(m / 60)).padStart(2, '0') + ':' + String(m % 60).padStart(2, '0'); }
// "H:MM"/"HH:MM" (a time input's value) → minutes of the day on the step grid (start 00:00 to 24:00 − step, end step to 24:00), else null.
// The end box's 00:00 is midnight at the end of the day, 24:00 (end_hour 24): a time input cannot show 24:00.
function museParseTime(text, end, step) {
  const m = /^(\d{1,2}):(\d{2})$/.exec(String(text).trim()), t = !m ? -1 : end === 'end' && +m[1] === 0 && +m[2] === 0 ? 1440 : +m[1] * 60 + +m[2];
  return m && +m[2] < 60 && t % step === 0 && (end === 'start' ? t <= 1440 - step : t >= step && t <= 1440) ? t : null;
}
function museGapText(m) { return m === 0 ? 'no wait' : m % 60 === 0 ? m / 60 + ' h' : m + ' min'; }
function museRangeNote(start, end) {
  if (start === end) return 'Same start and end: Muse may message you at any hour.';
  return start > end ? 'Overnight: ' + museHour(start) + ' tonight to ' + museHour(end) + ' tomorrow.' : '';
}
// The summary line's parts: hours, Muse's own daily limit and how many of the writable feature switches are on.
function museSummaryText(values, writes) {
  const v = values || {}, w = Array.isArray(writes) ? writes : [], num = x => typeof x === 'number' && isFinite(x);
  const s = v.start_hour + (num(v.start_minute) ? v.start_minute / 60 : 0), e = v.end_hour + (num(v.end_minute) ? v.end_minute / 60 : 0);
  const hours = !num(v.start_hour) || !num(v.end_hour) ? '' : s === e ? 'at any hour'
    : museHour(s) + '–' + museHour(e) + (s > e ? ' overnight' : '');
  const perDay = v.daily_max === null || v.daily_max === 0 ? 'no limit on its own messages'
    : num(v.daily_max) ? 'up to ' + v.daily_max + ' of its own a day' : '';
  const names = ['brief', ...MUSE_FEATURES.map(f => f[0])].filter(n => w.includes(n));
  return {hours, perDay, featuresOn: names.filter(n => v[n] === true).length, featuresTotal: names.length};
}
// Limit choices a field's schema allows: daily_max reads 0 as no limit, so it has no Off.
function museLimitChoices(name, schema) {
  if (MUSE_ZERO_NONE.includes(name)) return ['none', 'upto'];
  return [...(museIsNullable(schema) ? ['none'] : []), 'upto', ...(schema && schema.minimum === 0 ? ['off'] : [])];
}
function museLimitMode(name, raw) {
  const t = String(raw === null || raw === undefined ? '' : raw).trim();
  return t === '' ? 'none' : t === '0' ? (MUSE_ZERO_NONE.includes(name) ? 'none' : 'off') : 'upto';
}
function museLocalMidnight(now, days) { const d = new Date(now * 1000); d.setHours(24 * (days || 0), 0, 0, 0); return d.getTime() / 1000; }
// Open commitments due before the next local midnight, overdue ones included; no due date never counts.
function museDueToday(items, now) {
  const end = museLocalMidnight(now, 1);
  return (items || []).filter(c => c && c.state === 'open' && typeof c.due_at === 'number' && c.due_at < end).sort((a, b) => a.due_at - b.due_at);
}
function museSentToday(items, now) {
  const start = museLocalMidnight(now, 0);
  return (items || []).filter(n => n && typeof n.sent_at === 'number' && n.sent_at >= start);
}
// R9 summary of the fence draft: reads on, entries added, web jobs; refused counts only tools not added yet.
function museFenceSummary(fd, catalog, refused) {
  const added = new Set(fd.tools.map(t => t.name));
  const left = (Array.isArray(refused) ? refused : []).filter(t => t && !added.has(t.name)).length;
  if (!fd.on) return {text: 'Read-only is OFF', refused: left};
  const live = catalog.builtins.filter(b => fd.allow.includes(b.name) && !(b.switch === 'fence_hq' && !fd.hq)).length;
  const n = (k, w) => k + ' ' + w + (k === 1 ? '' : 's');
  const mine = [fd.commands.length && n(fd.commands.length, 'command'), fd.tools.length && n(fd.tools.length, 'tool')].filter(Boolean).join(', ');
  return {text: [n(live, 'built-in read'), mine && mine + ' added', fd.web.length ? 'web for ' + n(fd.web.length, 'job') : 'no web'].filter(Boolean).join(' · '), refused: left};
}
const MUSE_FIELD_HINTS = {start_hour:'Waking window opens at this hour; outside it Muse waits.',
  end_hour:'Waking window closes at this hour; it may cross midnight.',
  ordinary_per_day:'Blank = unlimited; 0 = off.', time_sensitive_per_day:'Blank = unlimited; 0 = off.',
  urgent_per_day:'0 = off; urgent notices may skip quiet hours.', blocked_topics:'Topics Muse must not notify about.',
  daily_max:'Notices Muse raises on its own; reminders do not count. Blank or 0 = no limit.',
  token_daily_max:'In millions of tokens; 0.5 is 500,000. Blank or 0 = no limit.',
  min_gap_minutes:'Wait between two such messages; 0 = no wait.', bundle_max:'The rest wait for the next message.',
  topic_pause_after:'0 = never pause for this.',
  topic_pause_days:'At least 8, as any delivered topic already rests 7. For topics you ignore; “not useful” and “stop” still pause for 30 days.'};
function museFieldLabel(name) {
  return MUSE_FIELD_LABELS[name] || String(name).replace(/_/g, ' ').replace(/^./, c => c.toUpperCase());
}
function museFieldSchemaTypes(schema) {
  if (!schema || typeof schema !== 'object') return [];
  return Array.isArray(schema.type) ? schema.type : schema.type ? [schema.type] : [];
}
function museIsTopicField(schema) { return museFieldSchemaTypes(schema).includes('array'); }
function museIsNullable(schema) { return museFieldSchemaTypes(schema).includes('null'); }
function museSavedValue(prefs, name) {
  const values = prefs && prefs.values && typeof prefs.values === 'object' ? prefs.values : {};
  if (Object.prototype.hasOwnProperty.call(values, name)) return values[name];
  const defaults = prefs && prefs.defaults && typeof prefs.defaults === 'object' ? prefs.defaults : {};
  return Object.prototype.hasOwnProperty.call(defaults, name) ? defaults[name] : undefined;
}
function museSavedTopics(prefs) {
  const value = museSavedValue(prefs, 'blocked_topics');
  return Array.isArray(value) ? value.filter(v => typeof v === 'string') : [];
}
function museSavedText(prefs, name) {
  const value = museSavedValue(prefs, name);
  return value === null || value === undefined ? '' : String(MUSE_SCALE[name] && typeof value === 'number' ? value / MUSE_SCALE[name] : value);
}
function museInitialDrafts(prefs) {
  const fields = prefs && prefs.fields && typeof prefs.fields === 'object' && !Array.isArray(prefs.fields) ? prefs.fields : {};
  const values = {};
  for (const name of Object.keys(fields)) {
    if (MUSE_SWITCH_FIELDS.includes(name) || museFenceField(name) || museIsTopicField(fields[name])) continue;
    values[name] = museSavedText(prefs, name);
  }
  return {values, topics: museSavedTopics(prefs), topicInput: ''};
}
function museRangeText(schema, label) {
  const min = schema && typeof schema.minimum === 'number' ? schema.minimum : null;
  const max = schema && typeof schema.maximum === 'number' ? schema.maximum : null;
  if (min !== null && max !== null) return label + ' must be a whole number between ' + min + ' and ' + max + '.';
  if (min !== null) return label + ' must be a whole number of at least ' + min + '.';
  if (max !== null) return label + ' must be a whole number of at most ' + max + '.';
  return label + ' must be a whole number.';
}
function museParseNumber(name, schema, raw) {
  const label = museFieldLabel(name);
  const text = String(raw === null || raw === undefined ? '' : raw).trim();
  if (text === '') {
    if (museIsNullable(schema)) return {ok: true, value: null};
    return {ok: false, error: museRangeText(schema, label)};
  }
  const scale = MUSE_SCALE[name];
  if (scale) {
    // ".5" and "5." are read as 0.5 and 5; a non-zero entry that rounds to 0 tokens would mean no limit, so it is refused
    const value = /^(?:\d+\.?\d*|\.\d+)$/.test(text) ? Math.round(Number(text) * scale) : NaN;
    return Number.isSafeInteger(value) && value >= (schema.minimum || 0) && value <= schema.maximum && (value > 0 || Number(text) === 0) ? {ok: true, value}
      : {ok: false, error: label + ' must be a number of millions between ' + (schema.minimum || 0) / scale + ' and ' + schema.maximum / scale + ', for example 0.5.'};
  }
  if (!/^-?\d+(?:\.0+)?$/.test(text)) return {ok: false, error: museRangeText(schema, label)};
  const value = Number(text);
  const min = schema && typeof schema.minimum === 'number' ? schema.minimum : null;
  const max = schema && typeof schema.maximum === 'number' ? schema.maximum : null;
  if (!Number.isSafeInteger(value) || (min !== null && value < min) || (max !== null && value > max))
    return {ok: false, error: museRangeText(schema, label)};
  return {ok: true, value};
}
function museParseText(name, raw) {
  const text = String(raw === null || raw === undefined ? '' : raw).trim();
  if (text === '') return {ok: true, value: null};
  if (text.length > 200 || /[\s\u0000-\u001f\u007f-\u009f]/.test(text)) return {ok: false, error: museFieldLabel(name) + ' must be one word of at most 200 characters, with no spaces or control characters.'};
  return {ok: true, value: text};
}
function museDeliveryDesired(desired) {
  return Boolean(desired && typeof desired === 'object' && Object.keys(desired).some(key => !MUSE_SWITCH_FIELDS.includes(key)));
}
function museSameTopics(a, b) {
  const left = Array.isArray(a) ? a : [], right = Array.isArray(b) ? b : [];
  return left.length === right.length && left.every((value, i) => value === right[i]);
}
function museFieldHint(name, schema) {
  const base = MUSE_FIELD_HINTS[name] || '';
  if (museIsTopicField(schema)) {
    const maxItems = schema && typeof schema.maxItems === 'number' ? schema.maxItems : null;
    const maxLength = schema && schema.items && typeof schema.items.maxLength === 'number' ? schema.items.maxLength : null;
    const limits = maxItems !== null && maxLength !== null ? 'Up to ' + maxItems + ' topics, each up to ' + maxLength + ' characters.'
      : maxItems !== null ? 'Up to ' + maxItems + ' topics.' : maxLength !== null ? 'Each topic up to ' + maxLength + ' characters.' : '';
    return [base, limits].filter(Boolean).join(' ');
  }
  const min = schema && typeof schema.minimum === 'number' ? schema.minimum : null;
  const max = schema && typeof schema.maximum === 'number' ? schema.maximum : null;
  const range = min !== null && max !== null ? 'Values ' + min + '–' + max + '.' : min !== null ? 'At least ' + min + '.'
    : max !== null ? 'At most ' + max + '.' : '';
  return [base, range].filter(Boolean).join(' ');
}

// -- Background job permissions (the fence): the entry rules come from the server (GET /settings `fence.rules`), so the
// page checks a command with the patterns the server uses; the server still validates every write.
const MUSE_FEATURES = [
  ['meeting_prep', 'Meeting prep', 'Before an important meeting, one notice with a short prep file.'],
  ['meeting_capture', 'After-event question', 'After an important meeting, an in-person event or a trip, Muse asks how it went, with buttons; Need a follow-up sets a reminder for tomorrow.'],
  ['reply_debt', 'Reply tracking', 'Mail you owe or are owed a reply on for 3+ days shows in the Briefing.'],
  ['runway', 'Deadline runway', 'A nudge 7 days and 2 days before a goal or dated commitment is due.'],
  ['drafts', 'Draft replies', 'A notice may include a reply draft. Nothing is sent until you say “send” in chat.'],
  // shown only when /settings lists the field (a Muse that has the preference)
  ['interactive', 'Interactive assistant', 'Prepares reminders and follow-ups in the background, then opens a conversation about them.'],
  ['proactive', 'Notices Muse raises on its own', 'Off: Muse stops raising things by itself. Reminders, dates, health and work you asked for still arrive.'],
  ['weather_context', 'Weather for your plans', 'Lets Muse check the weather for plans it knows about (uses your location).'],
  ['native_ui', 'Show Muse messages as cards', 'On: statements appear as cards in Bot Chat in Hermes Desktop or another client that draws cards (silent on the phone); on a messaging platform it changes nothing; anything that asks you something arrives as a chat reply instead, so you get buttons and a notification. Off: messages come as a chat reply from your assistant, which sends a phone notification. Turning it on starts with your next chat message; turning it off takes effect at the next delivery.'],
  // v0.9.8: no description here, the row uses the server's field description (GET /settings)
  ['keep_in_touch', 'Keep in touch'], ['decision_review', 'Decision review'], ['travel', 'Travel'], ['renewals', 'Renewals and trials'],
  ['subscriptions', 'Subscriptions', 'Muse tracks subscriptions you tell it about or approve, and reminds you before renewals.'],
  // the server runs discovery only while subscriptions is on too, so its row is greyed while that is off
  ['subscription_discovery', 'Spot subscriptions in email', 'A renewal or receipt email becomes one “Want me to track it?” ask with the price for you to confirm.'],
  ['logo_fetch', 'Fetch missing logos online', 'Muse asks each service\'s own website for its icon and keeps it on this device. Each of those websites sees a request from this device. Off = letter tiles.'],
  ['routines', 'Learn your routines', 'Offers once to repeat a reminder you keep setting by hand, or to use the hour you keep moving date-only reminders to.']];
// A server field description ("true nudges you") as a row description ("Nudges you.").
function museSwitchDesc(schema) {
  const t = schema && typeof schema.description === 'string' ? schema.description.trim().replace(/^true\s+/i, '') : '';
  return t ? t[0].toUpperCase() + t.slice(1) + (/[.!?]$/.test(t) ? '' : '.') : '';
}
// v0.9.9 Briefing (R15): [field, clock label, row label, description] per slot; a slot's switch sets its time or null.
const MUSE_BRIEFING_SLOTS = [['briefing_time', 'Morning', 'Morning at a set time', 'Off: once your waking hours start.'],
  ['briefing_midday', 'Midday', 'Midday', 'Only when something is due within 4 hours or changed since the last one.'],
  ['briefing_evening', 'Evening', 'Evening', 'About tomorrow, for the next Briefing day.']];
const MUSE_BRIEFING_SWITCHES = [['briefing_live', 'Check live sources first', 'One model run reads your live sources and adds what it finds. Off: no model run, records only.'],
  ['briefing_all_clear', 'Send when nothing needs you', 'A one-line Briefing on quiet days. Off: quiet days stay silent.'],
  ['calendar_guard', 'Calendar guard', 'Names tomorrow\'s overlapping meetings, long runs without a break and no time to prepare for an important one. Suggestions only; your calendar is never changed.']];
// Advanced group: technical switches and modes (save right away) and two free-text fields (saved with their own button).
const MUSE_ADVANCED = [
  ['shadow', 'Raise notices without sending', 'On: Muse works out the notices it would raise on its own but sends none, so you can see what it would do. Off: they are sent.'],
  ['editions', 'Morning, afternoon and evening windows', 'On: Muse\'s own notices wait for a window instead of arriving as they happen. Reminders and dates are not held.'],
  ['lookback', 'Look back at quiet chats', 'On: 30 minutes after a private chat goes quiet, Muse may raise something you left open.'],
  ['ingest', 'Take webhook deliveries', 'On: Muse reads webhook deliveries itself instead of an agent turn each. Takes effect after the plugin or gateway is reloaded.'],
  ['usage_probe', 'Read provider usage', 'On: Muse reads your model provider\'s own account usage (a network call, at most once in 6 hours).']];
const MUSE_ADVANCED_MODES = [
  ['recheck', 'Check notices again before sending', 'Off: sent as written. Dry run: Muse only logs what the second check would do. On: a second check can hold, shorten or drop a notice.'],
  ['edition_editor', 'Edit each window before it goes', 'Needs the windows switch. Off: a window sends what it holds. Dry run: only logs. On: a model may drop, reorder or shorten, never add.']];
const MUSE_ADVANCED_TEXT = [
  ['deliver', 'Where notices go', 'The route of the delivery job, for example bot-chat or telegram. Applies from its next run. Blank keeps the job\'s current route.', 200, 'Current route, e.g. bot-chat'],
  ['fade_question', 'Wording of the quiet-goal question', 'Use {title}, {days} and {date}. Blank uses Muse\'s own wording.', 500, 'Muse\'s own wording'],
  // the fifth entry is a text box's placeholder, or true for a day count: Off | After and a stepper (the How much "Up to" pattern), Off saves null
  ['goal_dormant_days', 'Days before Muse asks about a quiet goal', 'Days with no activity before Muse asks whether to keep a goal. Off: Muse never asks (Muse\'s own default is 3).', 365, true],
  ['goal_fade_days', 'Days to answer before a goal is closed', 'Days after that question is delivered before Muse closes the goal if nothing happened. Off: never close it (Muse\'s own default is 3).', 365, true]];
const MUSE_ADVANCED_FIELDS = [...MUSE_ADVANCED, ...MUSE_ADVANCED_MODES, ...MUSE_ADVANCED_TEXT].map(f => f[0]);
const MUSE_BRIEFING_DRAFTS = ['briefing_time', 'briefing_midday', 'briefing_evening', 'briefing_days', 'briefing_weekly'];  // saved with the Briefing button
const MUSE_BRIEFING_FIELDS = ['briefing', ...MUSE_BRIEFING_DRAFTS, 'briefing_live', 'briefing_all_clear', 'calendar_guard'];
// Saved apart from the How much button (switches right away, the Briefing with its own button).
const MUSE_REGION_FIELDS = ['clock', 'work_days'];  // their own card, saved right away
const MUSE_SWITCH_FIELDS = ['brief', 'timed_reminders_quiet_hours', ...MUSE_REGION_FIELDS, ...MUSE_FEATURES.map(f => f[0]), ...MUSE_BRIEFING_FIELDS, ...MUSE_ADVANCED_FIELDS];
const MUSE_FENCE_FIELDS = ['fence', 'fence_allow', 'fence_jobs', 'fence_commands', 'fence_tools', 'fence_web_jobs'];
// fence_hq is optional (only a Muse with the HQ device family has it), so it is not required to show the card.
// checks (F11) name a read the patrol already has, so they are edited and saved with the permissions.
const museFenceField = name => MUSE_FENCE_FIELDS.includes(name) || name === 'fence_hq' || name === 'checks';
function museFenceOrder(catalog, jobs) { return catalog.jobs.filter(j => (jobs || []).includes(j)); }
function museFenceInitial(prefs, catalog) {
  const names = catalog.builtins.map(b => b.name), allow = museSavedValue(prefs, 'fence_allow');
  const saved = museSavedValue(prefs, 'fence_jobs'), jobs = {};
  for (const name of names) jobs[name] = museFenceOrder(catalog, saved && Array.isArray(saved[name]) ? saved[name] : catalog.command_jobs);
  const commands = museSavedValue(prefs, 'fence_commands'), web = museSavedValue(prefs, 'fence_web_jobs'), tools = museSavedValue(prefs, 'fence_tools'), checks = museSavedValue(prefs, 'checks');
  return {checks: Array.isArray(checks) ? checks.map(c => ({...c})) : [], checkForm: null, on: museSavedValue(prefs, 'fence') !== false, hq: museSavedValue(prefs, 'fence_hq') === true, allow: Array.isArray(allow) ? names.filter(n => allow.includes(n)) : names, jobs,
    commands: Array.isArray(commands) ? commands.map(c => ({...c})) : [], tools: Array.isArray(tools) ? tools.map(t => ({...t})) : [],
    web: museFenceOrder(catalog, Array.isArray(web) ? web : catalog.web_jobs), form: null, toolForm: null};
}
function museFenceChanges(draft, prefs, catalog) {
  const initial = museFenceInitial(prefs, catalog), names = catalog.builtins.map(b => b.name), same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
  const changes = {};
  if (draft.on !== initial.on) changes.fence = draft.on;
  if (draft.hq !== initial.hq) changes.fence_hq = draft.hq;
  if (!same(draft.tools, initial.tools)) changes.fence_tools = draft.tools;
  if (!same(draft.allow, initial.allow)) changes.fence_allow = draft.allow.length === names.length ? null : draft.allow;
  if (!same(draft.jobs, initial.jobs)) {
    const jobs = {};
    for (const name of names) if (!same(draft.jobs[name], museFenceOrder(catalog, catalog.command_jobs))) jobs[name] = draft.jobs[name];
    changes.fence_jobs = jobs;
  }
  if (!same(draft.commands, initial.commands)) changes.fence_commands = draft.commands;
  if (!same(draft.web, initial.web)) changes.fence_web_jobs = draft.web;
  if (!same(draft.checks, initial.checks)) changes.checks = draft.checks;
  return changes;
}
function museCheckForm(c) {
  const e = c || {}, num = v => typeof v === 'number' ? String(v) : '';
  return {name: e.name || '', how: e.how || '', hint: e.hint || '', every: String(e.every_hours ?? 24), above: num(e.above), below: num(e.below), error: null};
}
// One check entry from its form, with the server's rules (fence_rules.check); `taken` holds the other checks' names.
function museCheckParse(f, taken) {
  const name = f.name.trim(), bad = (field, message) => ({error: {field: 'check-' + field, message}});
  if (!/^[a-z0-9-]{1,40}$/.test(name)) return bad('name', 'Name must be 1-40 characters of a-z, 0-9, -.');
  if (taken.includes(name)) return bad('name', name + ' is used twice; pick another name.');
  if (!f.how) return bad('how', 'Choose a read the patrol may use (a built-in, or a command or tool you added).');
  if (f.hint.trim().length > 200) return bad('hint', 'What to read must be text of at most 200 characters.');
  if (!/^\d+$/.test(f.every.trim()) || +f.every < 1 || +f.every > 168) return bad('every', 'Every must be a whole number of hours from 1 to 168.');
  const limit = {};
  for (const k of ['above', 'below']) {
    const t = f[k].trim(), v = Number(t);
    if (t !== '' && !(isFinite(v) && Math.abs(v) < 1e15)) return bad(k, (k === 'above' ? 'Above' : 'Below') + ' must be a number, or empty for no limit.');
    limit[k] = t === '' ? null : v;
  }
  return {entry: {name, how: f.how, hint: f.hint.trim(), every_hours: +f.every, ...limit}};
}
function museFenceForm(entry, catalog) {
  const e = entry || {};
  return {name: e.name || '', program: (e.program || []).join(' '), min: String(e.min_args ?? 0), max: String(e.max_args ?? 0),
    flags: Object.entries(e.flags || {}).map(([f, k]) => f + ' ' + k).join('\n'), required: (e.required_flags || []).join(' '),
    jobs: museFenceOrder(catalog, e.jobs || catalog.command_jobs), enabled: e.enabled !== false, error: null};
}
function museFenceProblem(e, r) {
  const fit = (src, v) => new RegExp('^(?:' + src + ')$').test(v);
  if (typeof e.name !== 'string' || !fit(r.name, e.name)) return {field: 'name', message: 'Name must be 1-64 characters of a-z, 0-9, _ . -'};
  const words = e.program;
  if (!(words.length >= 1 && words.length <= r.max_words && words.every(w => fit(r.word, w))))
    return {field: 'program', message: 'Command words must be 1-' + r.max_words + ' words of ASCII letters, digits and _ @ % + : , . / - only: no quote, space, = or shell character.'};
  if (words.some(w => w.startsWith('-') || w.split('/').includes('..'))) return {field: 'program', message: 'Command words cannot start with - or contain a .. path part.'};
  if (!words[0].startsWith('/')) return {field: 'program', message: 'The first word must be the absolute path of the program.'};
  const program = words[0].split('/').pop().toLowerCase();
  if (r.shells.includes(program)) return {field: 'program', message: program + ' runs other commands; name the program itself.'};
  if (r.denied.includes(program)) return {field: 'program', message: program + ' reads or sends anything; name a program that reads one kind of thing.'};
  if (new RegExp('^(?:' + r.interpreter + ')$', 'i').test(program) && !(words.length > 1 && words[1].startsWith('/')))
    return {field: 'program', message: program + ' needs the absolute path of a script as its second word, never inline code.'};
  const flags = Object.keys(e.flags);
  if (flags.length > r.max_args || !flags.every(f => fit(r.flag, f) && r.kinds.includes(e.flags[f])))
    return {field: 'flags', message: 'Flags must be like --max, each followed by one of ' + r.kinds.join(', ') + ' (at most ' + r.max_args + ').'};
  if (!e.required_flags.every(f => flags.includes(f)) || new Set(e.required_flags).size !== e.required_flags.length)
    return {field: 'required', message: 'Required flags must be flags listed above, once each.'};
  const badFlag = flags.find(f => r.bad_flags.includes(f.replace(/^-+/, '').toLowerCase()));
  if (badFlag) return {field: 'flags', message: badFlag + ' runs code or writes a file; only reading flags can be allowed.'};
  for (const [field, list] of [['program', words], ['flags', flags]]) {
    const verb = list.flatMap(w => w.toLowerCase().split(/[-_.:,/@%+]+/)).find(t => r.writes.includes(t));
    if (verb) return {field, message: 'Contains the write verb "' + verb + '"; only read commands can be allowed.'};
  }
  const whole = v => Number.isInteger(v) && v >= 0 && v <= r.max_args;
  if (!whole(e.min_args) || !whole(e.max_args) || e.min_args > e.max_args)
    return {field: 'max', message: 'Positional arguments must be whole numbers from 0 to ' + r.max_args + ', fewest not above most.'};
  return null;
}
// The words of a tool name, as fence_rules.tool_words splits them: camelCase, runs of capitals (SMSReply), letters from digits.
function museFenceToolWords(name) {
  return name.replace(/([a-z0-9])([A-Z])/g, '$1_$2').replace(/([A-Z]+)([A-Z][a-z])/g, '$1_$2')
    .replace(/([A-Za-z])([0-9])/g, '$1_$2').replace(/([0-9])([A-Za-z])/g, '$1_$2').toLowerCase().split(/[-_.:]+/);
}
// A user tool: one exact name with no doing word and of no family Muse refuses (fence_rules.tool).
function museFenceToolProblem(name, r, taken) {
  if (!new RegExp('^(?:' + r.tool + ')$').test(name)) return 'Tool names are 1-128 characters of letters, digits, _ . : -';
  if (taken.includes(name)) return 'There is already a tool named ' + name + '.';
  const words = museFenceToolWords(name);
  const verb = words.find(w => r.tool_writes.includes(w));
  if (verb) return 'Contains the write word "' + verb + '"; only tools that read can be allowed.';
  const family = words.find(w => r.families.includes(w));
  if (family) return 'This is a ' + family + ' tool: Muse refuses that family, or gives it by its own rule (the web below).';
  const domain = words.find(w => (r.domain || []).includes(w));
  if (domain && ((r.domain_writes || []).some(w => words.includes(w)) || !(r.read_words || []).some(w => words.includes(w)))) {
    const act = words.find(w => (r.domain_writes || []).includes(w));
    return 'A tool whose name mentions ' + domain + ' must be a read (list, get, search…) and contain no action word' + (act ? '; "' + act + '" is one.' : '.');
  }
  return null;
}
// A name with a domain word (messages, todo, connector...) may be saved, but only a tool that only reads should be.
function museFenceToolWarning(name, r) {
  const words = museFenceToolWords(name), word = words.find(w => (r.domain || []).includes(w));
  return word ? 'This tool\'s name mentions ' + word + '. Only allow it if it only reads.' : null;
}
// Required argument values, one per line: the name, then a JSON value (for example: notify_when_ready false).
function museFenceArgs(text, r) {
  const args = {};
  for (const line of String(text).split('\n')) {
    const m = line.trim().match(/^(\S+)\s+(.+)$/);
    if (!line.trim()) continue;
    let value;
    try { value = m ? JSON.parse(m[2]) : undefined; } catch (e) { value = undefined; }
    if (typeof value === 'number' && !Number.isFinite(value)) return {error: 'A required number must be finite.'};
    if (typeof value === 'number' && Number.isInteger(value) && !Number.isSafeInteger(value)) return {error: 'Whole numbers can be at most 9007199254740991 (2^53 - 1).'};
    if (!m || !new RegExp('^(?:' + r.tool + ')$').test(m[1]) || (typeof value === 'object' && value !== null) || value === undefined) return {error: 'Each line is an argument name, then its required value: text in quotes, a number, true, false or null (for example: notify_when_ready false).'};
    args[m[1]] = value;
  }
  return Object.keys(args).length > (r.max_tool_args || 5) ? {error: 'At most ' + (r.max_tool_args || 5) + ' required arguments.'} : {args};
}
function museFenceParse(form, catalog, taken) {
  const words = v => String(v).trim().split(/\s+/).filter(Boolean), flags = {};
  for (const line of String(form.flags).split('\n')) {
    const parts = words(line);
    if (!parts.length) continue;
    if (parts.length > 2 || Object.prototype.hasOwnProperty.call(flags, parts[0]))
      return {error: {field: 'flags', message: 'Each flag goes on its own line, once: the flag, then none, number or text.'}};
    flags[parts[0]] = parts[1] || 'none';
  }
  const count = v => String(v).trim() === '' ? 0 : /^\d+$/.test(String(v).trim()) ? Number(v) : NaN;
  const entry = {name: String(form.name).trim(), program: words(form.program), min_args: count(form.min), max_args: count(form.max),
    flags, required_flags: words(form.required), jobs: museFenceOrder(catalog, form.jobs), enabled: form.enabled};
  if (taken.includes(entry.name)) return {error: {field: 'name', message: 'There is already a command named ' + entry.name + '.'}};
  const problem = museFenceProblem(entry, catalog.rules);
  return problem ? {error: problem} : {entry};
}

// Calendar sub-tab (1.0.4). The server merges the month (GET /calendar): every total, date, match and logo slug is its own;
// the page only lays out the grid, filters by `group` and turns an ISO date into words.
const MUSE_CAL_MONTHS = ['January','February','March','April','May','June','July','August','September','October','November','December'];
const MUSE_CAL_PALETTE = [['red','#d93a3f'],['orange','#e0610e'],['amber','#e8a317'],['lime','#5e9e1e'],['green','#2f9447'],['teal','#0e8e80'],
  ['cyan','#0c88b0'],['blue','#1e6fe0'],['indigo','#4a55d8'],['purple','#8a47c2'],['pink','#cc3d8f'],['graphite','#4b4f58']];
const MUSE_CAL_FILTERS = [['all','All'],['money','Money'],['reminders','Reminders'],['goals','Goals']];
const MUSE_CAL_SORTS = [['date','By date'],['amount','By amount'],['name','By name']];
const MUSE_CAL_RANK = {subscription: 0, renewal: 1, goal: 2, reminder: 3, date: 4};  // which item a busy day shows
const museCalDay = iso => { const [y, m, d] = String(iso).split('-').map(Number); return new Date(Date.UTC(y, m - 1, d)); };
function museCalWords(iso, today) {
  const d = museCalDay(iso), diff = Math.round((d - museCalDay(today)) / 864e5);
  return (diff === 0 ? 'Today' : diff === 1 ? 'Tomorrow' : diff === -1 ? 'Yesterday' : MUSE_WEEKDAYS[(d.getUTCDay() + 6) % 7]) + ', ' +
    MUSE_CAL_MONTHS[d.getUTCMonth()].slice(0, 3) + ' ' + d.getUTCDate();
}
// The month's weeks, Monday first: [{iso, day, out}] with the neighbouring months' days marked out.
function museCalWeeks(month) {
  const [y, m] = month.split('-').map(Number), lead = (new Date(Date.UTC(y, m - 1, 1)).getUTCDay() + 6) % 7, n = new Date(Date.UTC(y, m, 0)).getUTCDate();
  const weeks = [];
  for (let i = 0; i < Math.ceil((lead + n) / 7) * 7; i++) {
    const d = new Date(Date.UTC(y, m - 1, 1 - lead + i));
    (weeks[Math.floor(i / 7)] = weeks[Math.floor(i / 7)] || []).push({iso: d.toISOString().slice(0, 10), day: d.getUTCDate(), out: i < lead || i >= lead + n});
  }
  return weeks;
}
function museCalShift(month, dir) {
  const [y, m] = month.split('-').map(Number), d = new Date(Date.UTC(y, m - 1 + dir, 1));
  return d.getUTCFullYear() + '-' + String(d.getUTCMonth() + 1).padStart(2, '0');
}
// "USD 29.98" (the server's one money format) as "$29.98"; only the code becomes its symbol, the digits stay the server's.
function museMoney(text) {
  const m = /^([A-Z]{3}) (\S+)$/.exec(String(text || ''));
  if (!m) return String(text || '');
  let symbol = m[1];
  try { symbol = new Intl.NumberFormat('en-US', {style: 'currency', currency: m[1]}).formatToParts(0).find(p => p.type === 'currency').value; } catch (e) {}
  return /^[A-Z]{3}$/.test(symbol) ? m[1] + ' ' + m[2] : symbol + m[2];
}
const museLum = hex => [0, 2, 4].map(i => parseInt(hex.replace('#', '').substr(i, 2), 16) / 255)
  .map(c => c <= .03928 ? c / 12.92 : ((c + .055) / 1.055) ** 2.4).reduce((a, c, i) => a + c * [.2126, .7152, .0722][i], 0);
// A name with no saved colour keeps one palette colour (a stable hash), so its letter tile never changes between visits.
function museCalColor(name) {
  let n = 0;
  for (const ch of String(name || '')) n = (n * 31 + ch.codePointAt(0)) >>> 0;
  return MUSE_CAL_PALETTE[n % MUSE_CAL_PALETTE.length][1];
}
function museCalFilter() {
  try { const f = globalThis.localStorage.getItem('muse-cal-filter'); if (MUSE_CAL_FILTERS.some(x => x[0] === f)) return f; } catch (e) {}
  return 'all';
}
const museCalShown = (items, filter) => items.filter(i => filter === 'all' || i.group === filter);
// Upcoming: the server's order (overdue goals first, then by date); By amount puts subscriptions first, largest first; By name sorts by title.
function museCalUpcoming(data, filter, sort) {
  const byId = new Map(data.items.map(i => [i.id, i]));
  const list = museCalShown(data.upcoming.map(id => byId.get(id)).filter(Boolean), filter);
  if (sort === 'amount') list.sort((a, b) => (b.kind === 'subscription') - (a.kind === 'subscription') || (b.amount_minor || 0) - (a.amount_minor || 0));
  else if (sort === 'name') list.sort((a, b) => a.title.localeCompare(b.title));
  return list;
}
function museCalSide(i) {
  if (i.kind === 'subscription') return [museMoney(i.price), ''];
  if (i.kind === 'reminder') return [i.time || '', ''];
  if (i.kind === 'goal') return i.overdue ? ['Overdue', 'over'] : ['Goal due', 'soft'];
  if (i.kind === 'renewal') return [i.says || 'Renews', 'soft'];
  return [String(i.date_kind || 'date').replace(/^./, c => c.toUpperCase()), 'soft'];
}
function museCalLabel(i) {
  return i.title + (i.kind === 'subscription' ? ', ' + museMoney(i.price) + (i.paid ? ', renewed' : '') : i.kind === 'renewal' ? ', ' + (i.says || 'renews').toLowerCase() + ', found in email' :
    i.kind === 'reminder' ? ', reminder' + (i.time ? ' at ' + i.time : '') : i.kind === 'goal' ? (i.overdue ? ', goal overdue' : ', goal due') : ', ' + museCalSide(i)[0].toLowerCase());
}
function museEvery(count, unit) { return count === 1 ? '/ ' + unit : 'every ' + count + ' ' + unit + 's'; }
function museCalShort(iso, today) {
  const d = museCalDay(iso);
  return MUSE_CAL_MONTHS[d.getUTCMonth()].slice(0, 3) + ' ' + d.getUTCDate() + (d - museCalDay(today) > 300 * 864e5 ? ' ' + d.getUTCFullYear() : '');
}
// The add/edit form as text fields; the body sends a new row's filled fields, or only what changed on an existing one (the server checks every value).
function museSubForm(row, prefill, currency) {
  return row ? {name: row.name, amount: row.amount, currency: row.currency, count: String(row.interval_count), unit: row.interval_unit, next: row.next || '',
    heads: String(row.heads_up_days), category: row.category || '', payment: row.payment_label || '', color: row.color || ''}
    : {name: (prefill && prefill.name) || '', amount: (prefill && prefill.amount) || '', currency: (prefill && prefill.currency) || currency || 'USD',
      count: prefill && prefill.interval_count ? String(prefill.interval_count) : '1', unit: (prefill && prefill.interval_unit) || 'month', next: (prefill && prefill.next_date) || '',
      heads: '7', category: '', payment: '', color: ''};
}
// A /calendar month the page can draw; anything else shows the card's error with Retry instead of crashing the page.
function museCalShape(d) {
  if (!d || typeof d.month !== 'string' || typeof d.today !== 'string' || !Array.isArray(d.items) || !Array.isArray(d.upcoming) || !Array.isArray(d.totals)) throw new Error('The calendar answer was not in the expected shape.');
  return d;
}
function museSubBody(form, base) {
  const num = v => String(v).trim() === '' ? '' : Number(v);
  const fields = f => ({name: f.name.trim(), amount: f.amount.trim(), currency: f.currency, interval_count: num(f.count), interval_unit: f.unit, next_date: f.next,
    heads_up_days: num(f.heads), category: f.category.trim(), payment_label: f.payment.trim(), color: f.color});
  const now = fields(form), was = base && fields(base);
  return Object.fromEntries(Object.entries(now).filter(([k, v]) => was ? v !== was[k] : v !== '' || ['name', 'amount', 'next_date'].includes(k)));
}
const museReduced = () => typeof window === 'undefined' || typeof window.matchMedia !== 'function' || window.matchMedia('(prefers-reduced-motion: reduce)').matches;
// The month change (approved prototype, no library): the old sheet is clipped above a curl band that rides up from the bottom of the card
// past the total (previous month: the new sheet unrolls downward over the old one). `r` = {over, card, wrap, hero}; resolves when done.
function museRoll(r, dir) {
  const {over, card, wrap, hero} = r;
  over.classList.add('muse-cal-page', 'over'); over.inert = true;
  const curl = card.ownerDocument.createElement('div');
  curl.className = 'muse-cal-curl'; card.appendChild(curl);
  const H = over.offsetHeight, W = card.offsetWidth, ch = Math.round(Math.max(48, H * .21)), wrapTop = wrap.offsetTop, tilt = Math.max(3, W * .012);
  curl.style.height = ch + 'px';
  const start = wrapTop + H - ch * .45, end = -(card.getBoundingClientRect().top - hero.getBoundingClientRect().top) - ch * .7;
  const rows = [...over.querySelectorAll('.muse-cal-fr')].map(el => ({el, top: el.offsetTop, h: el.offsetHeight + 34}));  // read layout once, not every frame
  const frame = p => {
    const top = start + (end - start) * p, edge = top - wrapTop;
    over.style.clipPath = 'polygon(0 0,100% 0,100% ' + Math.max(0, Math.min(H, edge - tilt)) + 'px,0 ' + Math.max(0, Math.min(H, edge + tilt)) + 'px)';
    curl.style.top = top + 'px';
    curl.style.transform = 'rotate(' + (-Math.atan2(2 * tilt, W) * 180 / Math.PI).toFixed(2) + 'deg)';
    curl.style.opacity = p > .9 ? String(Math.max(0, (1 - p) / .1)) : '1';
    for (const {el, top, h} of rows) {  // foreshortening: rows just above the edge squeeze toward the top
      const near = edge - top;
      el.style.transform = near < h && near > 0 ? 'scaleY(' + Math.max(.35, near / h).toFixed(3) + ')' : '';
    }
  };
  const [from, to] = dir > 0 ? [0, 1] : [1, 0], ease = x => x < .5 ? 2 * x * x : 1 - Math.pow(-2 * x + 2, 2) / 2;
  return new Promise(done => {
    const t0 = performance.now();
    const step = now => { const x = Math.min(1, (now - t0) / 700); frame(from + (to - from) * ease(x)); if (x < 1) requestAnimationFrame(step); else { curl.remove(); done(); } };
    requestAnimationFrame(step);
  });
}

function makeMusePage(React, useScope, request, draft, profileAdmin, download) {
  const h = React.createElement;
  return function MusePage() {
    const hostScope = useScope();
    const [profiles, setProfiles] = React.useState([]);
    const [selected, setSelected] = React.useState(null);
    const [managementMessage, setManagementMessage] = React.useState('');
    const selectionRef = React.useRef(selected);
    selectionRef.current = selected;
    const selectedRow = profiles.find(row=>row.name===selected);
    const scope = profileAdmin ? {...hostScope, profile:selected, key:hostScope.key+':'+selected,
      label:selected ? hostScope.label+' · '+selected : 'Select a profile on this Hermes host',
      current:()=>hostScope.current() && selectionRef.current===selected} : hostScope;
    React.useEffect(()=>{
      if (!profileAdmin) return;
      let active=true;setSelected(null);setProfiles([]);setManagementMessage('');
      profileAdmin.list().then(value=>{if(active)setProfiles(value.profiles);}).catch(e=>{if(active)setManagementMessage(String(e.message||e));});
      return ()=>{active=false;};
    },[hostScope.key]);
    const [tab, setTab] = React.useState('feed');
    const [draftQuery, setDraftQuery] = React.useState('');
    const [query, setQuery] = React.useState('');
    const [topic, setTopic] = React.useState('');
    const [topicLabel, setTopicLabel] = React.useState('');
    const [page, setPage] = React.useState(null);
    const [closed, setClosed] = React.useState(null);
    const [closedOpen, setClosedOpen] = React.useState(false);
    const [titles, setTitles] = React.useState({});
    const [counts, setCounts] = React.useState({});
    const [article, setArticle] = React.useState(null);
    const [error, setError] = React.useState('');
    const [busy, setBusy] = React.useState(false);
    const [health, setHealth] = React.useState(null);
    const [composed, setComposed] = React.useState(null);
    const [why, setWhy] = React.useState(null);
    const generation = React.useRef(0);
    const whyToken = React.useRef(0);
    const [ideaDismiss, setIdeaDismiss] = React.useState(null);
    const ideaDismissPending = React.useRef(false);
    const ideaDismissToken = React.useRef(0);
    // Cancel goal (D47) and Mark done (D48) on the goal page: {id, stage: confirm|done_confirm|pending|cancelled|done, evidence, undo_until, error}; kept across Back so Undo survives.
    const [dateAct, setDateAct] = React.useState({confirm: '', pendingId: '', results: {}, errorId: '', error: ''});  // Remove on Annual dates, with its Undo
    const dateActPending = React.useRef(false);
    const [goalAct, setGoalAct] = React.useState(null);
    const goalActPending = React.useRef(false);
    const [settings, setSettings] = React.useState(null);
    const [fenceState, setFenceState] = React.useState(null);
    const [advState, setAdvState] = React.useState(null);  // unsaved route and quiet-goal wording
    const [briefState, setBriefState] = React.useState(null);  // unsaved Briefing times, days and weekly plan
    // The background pickers (1.0.30): GET /models once per Manage identity; the combobox's own UI state never enters drafts.
    const [models, setModels] = React.useState(null);  // {identity, status: loading|ready|off, data, hint}
    const [combo, setCombo] = React.useState({open: false, query: null, active: -1, focusValue: '', cleared: null, say: ''});
    const comboInput = React.useRef(null), comboSay = React.useRef('');
    const settingsToken = React.useRef(0);
    const savingSettings = React.useRef(false);
    const [capabilitiesWrites, setCapabilitiesWrites] = React.useState(null);
    const capabilitiesToken = React.useRef(0);
    const [notices, setNotices] = React.useState(null);
    const noticesToken = React.useRef(0);
    const noticesPending = React.useRef(false);
    const noticesRequest = React.useRef(0);
    const [commitments, setCommitments] = React.useState(null);
    const commitmentsToken = React.useRef(0);
    const commitmentsPending = React.useRef(false);
    const commitmentsRequest = React.useRef(0);
    const [loops, setLoops] = React.useState(null);
    const loopsToken = React.useRef(0);
    const loopsPending = React.useRef(false);
    const [learning, setLearning] = React.useState(null);
    const [checkin, setCheckin] = React.useState(null);
    const checkinToken = React.useRef(0);
    const checkinPending = React.useRef(false);
    const [ops, setOps] = React.useState(null);
    const opsToken = React.useRef(0), opsBusy = React.useRef(false);
    const learningToken = React.useRef(0);
    const learningPending = React.useRef(false);
    const [browserList, setBrowserList] = React.useState('candidates');
    const [browser, setBrowser] = React.useState(null);
    const browserToken = React.useRef(0);
    const [manageView, setManageView] = React.useState('today');
    const [goalsView, setGoalsView] = React.useState('calendar');
    const [dates, setDates] = React.useState(null);
    const datesToken = React.useRef(0);
    const [followups, setFollowups] = React.useState(null);
    const followupsToken = React.useRef(0);
    // Calendar: cal = {identity, status, data, error, stage} (stage drives the month change); calSheet is the one open <dialog>.
    const [cal, setCal] = React.useState(null);
    const calToken = React.useRef(0), calMoveToken = React.useRef(0), calBusy = React.useRef(false), calDom = React.useRef({}), calRefs = React.useRef({}), calRoll = React.useRef(null), calSwipe = React.useRef(null);
    const [calUi, setCalUi] = React.useState(() => ({filter: museCalFilter(), sort: 'date', menu: false}));
    const [calSheet, setCalSheet] = React.useState(null);
    const [trackNext, setTrackNext] = React.useState(null);
    const [calSubs, setCalSubs] = React.useState(null);
    const [calLogos, setCalLogos] = React.useState(null);
    const [calImgs, setCalImgs] = React.useState({});  // fetched service icons by file name: a data URL, or false once one failed to load
    const calAsked = React.useRef(new Set());
    const [calSpend, setCalSpend] = React.useState(null);  // {identity, data}: GET /spend, the card above Upcoming
    const [calAct, setCalAct] = React.useState({pending: false, error: '', results: {}, confirm: ''});
    const [preview, setPreview] = React.useState(null);
    const previewToken = React.useRef(0);
    const [folds, setFolds] = React.useState({});
    const [savedFlash, setSavedFlash] = React.useState('');
    // Unsaved limits drafts kept while another tab is open; restored when Manage reloads the same revision (D39 Q3).
    const keptDrafts = React.useRef(null);
    const settingsRef = React.useRef(null);
    settingsRef.current = settings;
    const focusCallbacks = React.useRef({});
    const focusRef = key => {
      const cache = focusCallbacks.current;
      if (!cache[key]) cache[key] = node => { if (node && typeof node.focus === 'function') node.focus(); };
      return cache[key];
    };
    const identity = scope.key + ':' + tab + ':' + query + ':' + topic;
    const active = React.useRef(identity);
    active.current = identity;
    // Manage and Planner share the items they show (commitments and open loops live in Planner, Today reads them too).
    const onManage = tab === 'manage', itemsTab = onManage || tab === 'goals';
    const manageIdentity = itemsTab ? scope.key + ':manage' : '';
    const manageActive = React.useRef(manageIdentity);
    manageActive.current = manageIdentity;
    const ready = !profileAdmin || (selectedRow && selectedRow.enabled);
    React.useEffect(()=>{const timer=setTimeout(()=>setQuery(draftQuery.trim()),250);return ()=>clearTimeout(timer);},[draftQuery]);
    async function fetchList(path, extra, cursor) {
      const params = new URLSearchParams({limit: '25', ...extra});
      if (cursor) params.set('cursor', cursor);
      return request(path + '?' + params, scope);
    }
    async function load(cursor) {
      if (!ready || tab === 'manage') {setBusy(false); if (tab === 'manage') setError(''); return;}
      const token = ++generation.current, captured = identity;
      setBusy(true); setError('');
      try {
        const extra = {};
        if (tab === 'feed') { if (query) extra.query = query; if (topic) extra.topic = topic; }
        if (tab === 'goals') extra.status = 'open';
        const value = await fetchList('/' + tab, extra, cursor);
        if (tab === 'ideas') {
          // Titles only label the groups; a failure here must not hide the ideas.
          try {const goals = await fetchList('/goals', {status:'open'}); setTitles(Object.fromEntries(goals.items.map(g=>[g.id,g.title])));} catch (e) {}
        }
        if (generation.current !== token || active.current !== captured || !scope.current()) return;
        setPage({ ...value, identity: captured, items: cursor ? [...(page?.items || []), ...value.items] : value.items });
        if (!cursor && !(tab === 'feed' && (query || topic))) setCounts(c=>({...c,[tab]:value.total}));
      } catch (e) { if (active.current === captured && scope.current()) setError(String(e.message || e)); }
      finally { if (generation.current === token) setBusy(false); }
    }
    async function loadClosed(cursor) {
      const captured = identity;
      setBusy(true); setError('');
      try {
        const value = await fetchList('/goals', {status:'closed'}, cursor);
        if (active.current !== captured || !scope.current()) return;
        setClosed(prev=>({...value, identity: captured, items: cursor ? [...(prev?.items || []), ...value.items] : value.items}));
      } catch (e) { if (active.current === captured && scope.current()) setError(String(e.message || e)); }
      finally { if (active.current === captured) setBusy(false); }
    }
    function clearWhy() { whyToken.current++; setWhy(null); }
    async function showWhy(id) {
      const captured = identity, token = ++whyToken.current;
      setWhy({id, identity: captured, status: 'loading'});
      try {
        const trace = await request('/why/' + encodeURIComponent(id), scope);
        if (whyToken.current !== token || active.current !== captured || !scope.current()) return;
        setWhy({id, identity: captured, status: 'ready', trace});
      } catch (e) {
        if (whyToken.current !== token || active.current !== captured || !scope.current()) return;
        const status = e && typeof e.status === 'number' ? e.status : e && typeof e.statusCode === 'number' ? e.statusCode : null;
        const notFound = status !== null ? status === 404 :
          /^(?:HTTP\s*)?404\b|\bstatus\s*404\b|unknown entity|Muse data not available/i.test(String((e && e.message) || e));
        setWhy({id, identity: captured, status: notFound ? 'empty' : 'error', error: String((e && e.message) || e)});
      }
    }
    async function loadCapabilities() {
      if (!itemsTab || !ready) return;
      const token = ++capabilitiesToken.current, captured = manageIdentity;
      setCapabilitiesWrites(prev => prev && prev.identity === captured ? prev : {identity: captured, writes: []});
      try {
        const value = await request('/capabilities', scope);
        if (capabilitiesToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        const writes = value && Array.isArray(value.writes) ? value.writes.filter(item => typeof item === 'string') : [];
        setCapabilitiesWrites({identity: captured, writes});
      } catch (e) {
        if (capabilitiesToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setCapabilitiesWrites({identity: captured, writes: []});
      }
    }
    async function loadSettings(restore) {
      if (!itemsTab || !ready) return;
      const token = ++settingsToken.current, captured = manageIdentity;
      savingSettings.current = false;
      loadCapabilities();
      setSettings({identity: captured, status: 'loading', data: null, error: '', saving: false, saveError: '', saveReload: false, stale: false, desired: null, drafts: null});
      try {
        const value = await request('/settings', scope);
        if (settingsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        const kept = keptDrafts.current, prefs = value && value.preferences;
        keptDrafts.current = null;
        const drafts = restore && kept && kept.identity === captured && prefs && kept.revision === prefs.revision ? kept.drafts : museInitialDrafts(prefs);
        setSettings({identity: captured, status: 'ready', data: value, error: '', saving: false, saveError: '', saveReload: false, stale: false, desired: null, drafts});
      } catch (e) {
        if (settingsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setSettings({identity: captured, status: 'error', data: null, error: museErrorText(e), saving: false, saveError: '', saveReload: false, stale: false, desired: null, drafts: null});
      }
    }
    async function saveSettings(desired) {
      if (savingSettings.current) return;
      const current = settings;
      const prefs = current && current.status === 'ready' && current.identity === manageIdentity && current.data && current.data.preferences;
      if (!prefs || typeof prefs.revision !== 'string' || !desired || typeof desired !== 'object') return;
      const token = settingsToken.current, captured = manageIdentity;
      const body = {expected_revision: prefs.revision, ...desired};
      savingSettings.current = true;
      setSettings(s => s && s.identity === captured ? {...s, saving: true, saveError: '', saveReload: false, stale: false, desired} : s);
      try {
        const value = await request('/preferences', scope, {method: 'PUT', body});
        if (settingsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        const next = value && typeof value === 'object' ? value.preferences : null;
        if (!next || typeof next !== 'object') throw new Error('The server did not return the saved preferences.');
        const hasNextBrief = Object.prototype.hasOwnProperty.call(value, 'next_brief');
        const deliverySave = Object.keys(desired).some(key => !MUSE_SWITCH_FIELDS.includes(key));
        setSettings(s => s && s.identity === captured ? {...s, status: 'ready', data: {...s.data, preferences: next, ...(hasNextBrief ? {next_brief: value.next_brief} : {})}, saving: false, saveError: '', saveReload: false, stale: false, desired: null, fenceSaved: Object.keys(desired).some(museFenceField),
          drafts: deliverySave ? museInitialDrafts(next) : (s.drafts || museInitialDrafts(next))} : s);
        if (Object.keys(desired).some(museFenceField)) setFenceState(null);  // saved: the new revision is the baseline
        if (deliverySave) setCombo(c => c.cleared ? {...c, cleared: null} : c);
        if (!deliverySave) {
          const key = Object.keys(desired)[0];
          setSavedFlash(key);
          setTimeout(() => setSavedFlash(k => k === key ? '' : k), 3000);
        }
      } catch (e) {
        if (settingsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        if (museConflict(e)) setSettings(s => s && s.identity === captured ? {...s, saving: false, stale: true, saveError: '', saveReload: false, desired} : s);
        else setSettings(s => s && s.identity === captured ? {...s, saving: false, saveError: museErrorText(e), saveReload: museInvalidMetadata(e), desired} : s);
      } finally {
        if (settingsToken.current === token && manageActive.current === captured) savingSettings.current = false;
      }
    }
    function updateDrafts(change) {
      const captured = manageIdentity;
      setSettings(s => {
        if (!s || s.identity !== captured || s.status !== 'ready' || s.saving || s.stale || !s.data || !s.data.preferences) return s;
        const drafts = s.drafts || museInitialDrafts(s.data.preferences);
        const next = change(drafts, s.data.preferences);
        if (!next || next === drafts) return s;
        const cleared = museDeliveryDesired(s.desired) ? {saveError: '', saveReload: false, desired: null} : {};
        return {...s, drafts: next, ...cleared};
      });
    }
    function updateValueDrafts(patch) {
      updateDrafts(drafts => ({...drafts, values: {...(drafts.values || {}), ...patch}}));
    }
    function updateNumberDraft(name, value) { updateValueDrafts({[name]: value}); }
    function updateTopicInput(value) {
      updateDrafts(drafts => ({...drafts, topicInput: value}));
    }
    function addBlockedTopic() {
      updateDrafts((drafts, prefs) => {
        const fields = prefs.fields && typeof prefs.fields === 'object' && !Array.isArray(prefs.fields) ? prefs.fields : {};
        const schema = fields.blocked_topics;
        const text = String(drafts.topicInput || '').trim();
        if (!schema || !text) return drafts;
        const maxItems = typeof schema.maxItems === 'number' ? schema.maxItems : Infinity;
        const maxLength = schema.items && typeof schema.items.maxLength === 'number' ? schema.items.maxLength : Infinity;
        const topics = Array.isArray(drafts.topics) ? drafts.topics : [];
        if (text.length > maxLength || topics.length >= maxItems || topics.includes(text)) return drafts;
        return {...drafts, topics: [...topics, text], topicInput: ''};
      });
    }
    function removeBlockedTopic(topic) {
      updateDrafts(drafts => ({...drafts, topics: (Array.isArray(drafts.topics) ? drafts.topics : []).filter(value => value !== topic)}));
    }
    function discardDeliveryDrafts() {
      const captured = manageIdentity;
      setSettings(s => {
        if (!s || s.identity !== captured || s.status !== 'ready' || s.saving || s.stale || !s.data || !s.data.preferences) return s;
        const cleared = museDeliveryDesired(s.desired) ? {saveError: '', saveReload: false, desired: null} : {};
        return {...s, drafts: museInitialDrafts(s.data.preferences), ...cleared};
      });
      setCombo(c => c.cleared ? {...c, cleared: null} : c);
    }
    async function loadNotices(cursor) {
      const captured = manageIdentity, token = ++noticesToken.current;
      setNotices(prev => {
        if (cursor && prev && prev.identity === captured && prev.status === 'ready')
          return {...prev, loadingMore: true, error: '', retryCursor: undefined};
        return {identity: captured, status: 'loading', items: [], next_cursor: null, total: 0, error: '',
          loadingMore: false, pendingId: '', actionError: '', actionRetry: null, stopConfirm: '', retryCursor: undefined};
      });
      try {
        const value = await fetchList('/notices', {}, cursor);
        if (noticesToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setNotices(prev => {
          if (!prev || prev.identity !== captured) return prev;
          const prevItems = prev.items || [], incoming = value.items || [];
          let items = incoming;
          if (cursor) {
            const seen = new Set(prevItems.map(item => item.id)), appended = [];
            for (const item of incoming) { if (!seen.has(item.id)) { seen.add(item.id); appended.push(item); } }
            items = [...prevItems, ...appended];
          }
          return {...prev, status: 'ready', items, next_cursor: value.next_cursor ?? null, total: value.total ?? items.length,
            error: '', loadingMore: false, retryCursor: undefined};
        });
      } catch (e) {
        if (noticesToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setNotices(prev => {
          if (cursor && prev && prev.identity === captured && prev.status === 'ready')
            return {...prev, loadingMore: false, error: museErrorText(e), retryCursor: cursor};
          return {identity: captured, status: 'error', items: [], next_cursor: null, total: 0, error: museErrorText(e),
            loadingMore: false, pendingId: '', actionError: '', actionRetry: null, stopConfirm: '', retryCursor: undefined};
        });
      }
    }
    async function sendFeedback(id, value) {
      if (noticesPending.current) return;
      const captured = manageIdentity, token = noticesToken.current, requestId = ++noticesRequest.current;
      noticesPending.current = true;
      setNotices(prev => prev && prev.identity === captured ? {...prev, pendingId: id, actionError: '', actionRetry: null, stopConfirm: '', error: '', retryCursor: undefined} : prev);
      try {
        const value_ = await request('/notices/' + encodeURIComponent(id) + '/feedback', scope, {method: 'POST', body: {value}});
        if (noticesToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        const rating = value_ && typeof value_.value === 'string' ? value_.value : value;
        setNotices(prev => prev && prev.identity === captured ? {...prev, pendingId: '', actionError: '', actionRetry: null, stopConfirm: '',
          items: prev.items.map(item => item.id === id ? {...item, rating} : item)} : prev);
      } catch (e) {
        if (noticesToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setNotices(prev => prev && prev.identity === captured ? {...prev, pendingId: '', actionError: museErrorText(e), actionRetry: {kind: 'feedback', id, value}} : prev);
      } finally {
        if (noticesRequest.current === requestId && manageActive.current === captured) noticesPending.current = false;
      }
    }
    async function writeCard(id, action) {
      if (noticesPending.current) return;
      const captured = manageIdentity, token = noticesToken.current, requestId = ++noticesRequest.current;
      noticesPending.current = true;
      setNotices(prev => prev && prev.identity === captured ? {...prev, pendingId: id, actionError: '', actionRetry: null, cardError: '', cardFocus: ''} : prev);
      try {
        const value = await request('/notices/' + encodeURIComponent(id) + '/card', scope, {method: 'POST', body: {action}});
        if (noticesToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        const state = value && typeof value.state === 'string' ? value.state : action === 'hide' ? 'hidden' : 'ready';
        setNotices(prev => prev && prev.identity === captured ? {...prev, pendingId: '', cardFocus: action === 'hide' ? id : '',
          items: prev.items.map(item => item.id === id ? {...item, card: {...item.card, state, undo: action === 'hide'}} : item)} : prev);
      } catch (e) {
        if (noticesToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setNotices(prev => prev && prev.identity === captured ? {...prev, pendingId: '', cardError: museErrorText(e)} : prev);
      } finally {
        if (noticesRequest.current === requestId && manageActive.current === captured) noticesPending.current = false;
      }
    }
    async function loadCommitments(all, cursor) {
      const captured = manageIdentity, token = ++commitmentsToken.current, mode = all ? 'all' : 'open';
      setCommitments(prev => {
        if (cursor && prev && prev.identity === captured && prev.status === 'ready' && prev.showAll === Boolean(all))
          return {...prev, loadingMore: true, error: '', retryCursor: undefined};
        return {identity: captured, status: 'loading', mode, showAll: Boolean(all), items: [], next_cursor: null, total: 0,
          error: '', loadingMore: false, pendingId: '', actionError: '', actionRetry: null, forgetConfirm: '', retryCursor: undefined};
      });
      try {
        const value = await fetchList('/commitments', {state: mode}, cursor);
        if (commitmentsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setCommitments(prev => {
          if (!prev || prev.identity !== captured || prev.showAll !== Boolean(all)) return prev;
          const prevItems = prev.items || [], incoming = value.items || [];
          let items = incoming;
          if (cursor) {
            const seen = new Set(prevItems.map(item => item.id)), appended = [];
            for (const item of incoming) { if (!seen.has(item.id)) { seen.add(item.id); appended.push(item); } }
            items = [...prevItems, ...appended];
          }
          return {...prev, status: 'ready', items, next_cursor: value.next_cursor ?? null, total: value.total ?? items.length,
            error: '', loadingMore: false, retryCursor: undefined};
        });
      } catch (e) {
        if (commitmentsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setCommitments(prev => {
          if (cursor && prev && prev.identity === captured && prev.status === 'ready' && prev.showAll === Boolean(all))
            return {...prev, loadingMore: false, error: museErrorText(e), retryCursor: cursor};
          return {identity: captured, status: 'error', mode, showAll: Boolean(all), items: [], next_cursor: null, total: 0,
            error: museErrorText(e), loadingMore: false, pendingId: '', actionError: '', actionRetry: null, forgetConfirm: '', retryCursor: undefined};
        });
      }
    }
    async function closeCommitment(id, state) {
      if (commitmentsPending.current) return;
      const captured = manageIdentity, token = commitmentsToken.current, requestId = ++commitmentsRequest.current;
      const list = commitments && commitments.identity === captured ? commitments : null;
      const resync = Boolean(list && list.next_cursor), viewAll = Boolean(list && list.showAll);
      commitmentsPending.current = true;
      setCommitments(prev => prev && prev.identity === captured ? {...prev, pendingId: id, actionError: '', actionRetry: null, forgetConfirm: '', error: '', retryCursor: undefined} : prev);
      try {
        const value = await request('/commitments/' + encodeURIComponent(id) + '/close', scope, {method: 'POST', body: {state}});
        if (commitmentsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        const next = value && typeof value.state === 'string' ? value.state : state;
        setCommitments(prev => {
          if (!prev || prev.identity !== captured) return prev;
          if (!prev.showAll) return {...prev, pendingId: '', actionError: '', actionRetry: null,
            items: prev.items.filter(item => item.id !== id), total: Math.max(0, (prev.total ?? prev.items.length) - 1)};
          return {...prev, pendingId: '', actionError: '', actionRetry: null,
            items: prev.items.map(item => item.id === id ? {...item, state: next} : item)};
        });
        if (resync) loadCommitments(viewAll);
      } catch (e) {
        if (commitmentsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setCommitments(prev => prev && prev.identity === captured ? {...prev, pendingId: '', actionError: museErrorText(e), actionRetry: {kind: 'close', id, state}} : prev);
      } finally {
        if (commitmentsRequest.current === requestId && manageActive.current === captured) commitmentsPending.current = false;
      }
    }
    async function saveCommitment(id, body) {
      if (commitmentsPending.current) return;
      const captured = manageIdentity, token = commitmentsToken.current, requestId = ++commitmentsRequest.current;
      const viewAll = Boolean(commitments && commitments.identity === captured && commitments.showAll);
      commitmentsPending.current = true;
      setCommitments(prev => prev && prev.identity === captured ? {...prev, pendingId: id, actionError: '', actionRetry: null, forgetConfirm: ''} : prev);
      try {
        await request('/commitments/' + encodeURIComponent(id) + '/update', scope, {method: 'POST', body});
        if (commitmentsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        loadCommitments(viewAll);
      } catch (e) {
        if (commitmentsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setCommitments(prev => prev && prev.identity === captured ? {...prev, pendingId: '', actionError: museErrorText(e), actionRetry: {kind: 'update', id, body}} : prev);
      } finally {
        if (commitmentsRequest.current === requestId && manageActive.current === captured) commitmentsPending.current = false;
      }
    }
    async function forgetCommitment(id) {
      if (commitmentsPending.current) return;
      const captured = manageIdentity, token = commitmentsToken.current, requestId = ++commitmentsRequest.current;
      const list = commitments && commitments.identity === captured ? commitments : null;
      const resync = Boolean(list && list.next_cursor), viewAll = Boolean(list && list.showAll);
      commitmentsPending.current = true;
      setCommitments(prev => prev && prev.identity === captured ? {...prev, pendingId: id, actionError: '', actionRetry: null, forgetConfirm: '', error: '', retryCursor: undefined} : prev);
      try {
        await request('/commitments/' + encodeURIComponent(id) + '/forget', scope, {method: 'POST'});
        if (commitmentsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setCommitments(prev => prev && prev.identity === captured ? {...prev, pendingId: '', actionError: '', actionRetry: null,
          items: prev.items.filter(item => item.id !== id), total: Math.max(0, (prev.total ?? prev.items.length) - 1)} : prev);
        if (resync) loadCommitments(viewAll);
      } catch (e) {
        if (commitmentsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setCommitments(prev => prev && prev.identity === captured ? {...prev, pendingId: '', actionError: museErrorText(e), actionRetry: {kind: 'forget', id}} : prev);
      } finally {
        if (commitmentsRequest.current === requestId && manageActive.current === captured) commitmentsPending.current = false;
      }
    }
    async function loadBrowser(selectedId, cursor) {
      const meta = MUSE_BROWSER_LISTS.find(item => item.id === selectedId) || MUSE_BROWSER_LISTS[0];
      const captured = manageIdentity, token = ++browserToken.current;
      setBrowser(prev => {
        if (cursor && prev && prev.identity === captured && prev.list === meta.id && prev.status === 'ready')
          return {...prev, loadingMore: true, error: '', retryCursor: undefined};
        return {identity: captured, list: meta.id, status: 'loading', items: [], next_cursor: null, total: 0,
          error: '', loadingMore: false, retryCursor: undefined};
      });
      try {
        const value = await fetchList(meta.path, {}, cursor);
        if (browserToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setBrowser(prev => {
          if (!prev || prev.identity !== captured || prev.list !== meta.id) return prev;
          const prevItems = prev.items || [], incoming = value.items || [];
          let items = incoming;
          if (cursor) {
            const seen = new Set(prevItems.map(museBrowserKey)), appended = [];
            for (const item of incoming) {
              const key = museBrowserKey(item);
              if (key && seen.has(key)) continue;
              if (key) seen.add(key);
              appended.push(item);
            }
            items = [...prevItems, ...appended];
          }
          return {...prev, status: 'ready', items, next_cursor: value.next_cursor ?? null, total: value.total ?? items.length,
            error: '', loadingMore: false, retryCursor: undefined};
        });
      } catch (e) {
        if (browserToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setBrowser(prev => {
          if (cursor && prev && prev.identity === captured && prev.list === meta.id && prev.status === 'ready')
            return {...prev, loadingMore: false, error: museErrorText(e), retryCursor: cursor};
          return {identity: captured, list: meta.id, status: 'error', items: [], next_cursor: null, total: 0,
            error: museErrorText(e), loadingMore: false, retryCursor: undefined};
        });
      }
    }
    // shortcut: the first 25 loops, reloaded after each write; add Load more when someone keeps more than that.
    async function loadLoops(all) {
      const captured = manageIdentity, token = ++loopsToken.current;
      const stale = () => loopsToken.current !== token || manageActive.current !== captured || !scope.current();
      const blank = {identity: captured, showAll: Boolean(all), items: [], error: '', actionError: '', pending: false, confirm: '', editing: '', draft: ''};
      setLoops(prev => prev && prev.identity === captured && prev.status === 'ready' ? prev : {...blank, status: 'loading'});
      try {
        const value = await fetchList('/loops', {state: all ? 'all' : 'open'});
        if (!stale()) setLoops({...blank, status: 'ready', items: value.items || [], total: value.total});
      } catch (e) {
        if (!stale()) setLoops({...blank, status: 'error', error: museErrorText(e)});
      }
    }
    async function loadDates() {
      const captured = manageIdentity, token = ++datesToken.current;
      setDates({identity: captured, status: 'loading', items: [], total: 0, error: ''});
      try {
        const value = await fetchList('/annual-dates', {});
        if (datesToken.current === token && manageActive.current === captured && scope.current())
          setDates({identity: captured, status: 'ready', items: value.items || [], total: value.total ?? (value.items || []).length, error: ''});
      } catch (e) {
        if (datesToken.current === token && manageActive.current === captured && scope.current())
          setDates({identity: captured, status: 'error', items: [], total: 0, error: museErrorText(e)});
      }
    }
    // Follow-ups: an acted row keeps its result and Undo until undo_until (kept across reloads), then the next reload drops it.
    async function loadFollowups(cursor) {
      const captured = manageIdentity, token = ++followupsToken.current;
      const stale = () => followupsToken.current !== token || manageActive.current !== captured || !scope.current();
      if (!cursor) setFollowups(prev => prev && prev.identity === captured && prev.status === 'ready' ? prev
        : {identity: captured, status: 'loading', items: [], results: {}, pendingRef: '', actionError: ''});
      try {
        const value = await fetchList('/followups', {}, cursor);
        if (stale()) return;
        setFollowups(prev => {
          const old = prev && prev.identity === captured && prev.status === 'ready' ? prev : null, now = Date.now() / 1000;
          const results = Object.fromEntries(Object.entries(old ? old.results : {}).filter(([, r]) => r.undo_until > now));
          const fresh = cursor && old ? [...old.items, ...(value.items || []).filter(i => !old.items.some(o => o.ref === i.ref))] : value.items || [];
          const gone = old ? old.items.filter(i => results[i.ref] && !fresh.some(x => x.ref === i.ref)) : [];
          return {identity: captured, status: 'ready', items: [...fresh, ...gone], total: value.total ?? fresh.length, next_cursor: value.next_cursor || null,
            results, pendingRef: '', actionError: old ? old.actionError : ''};
        });
      } catch (e) {
        if (stale()) return;
        setFollowups(prev => cursor && prev ? {...prev, actionError: museErrorText(e)}
          : {identity: captured, status: 'error', items: [], results: {}, pendingRef: '', actionError: '', error: museErrorText(e)});
      }
    }
    async function actFollowup(row, verb) {
      if (followups && followups.pendingRef) return;
      const captured = manageIdentity, token = followupsToken.current;
      const stale = () => followupsToken.current !== token || manageActive.current !== captured || !scope.current();
      setFollowups(prev => prev && {...prev, pendingRef: row.ref, actionError: ''});
      try {
        const value = await request('/followups/' + encodeURIComponent(row.ref), scope, {method: 'POST', body: {verb}});
        if (stale()) return;
        setFollowups(prev => {
          if (!prev) return prev;
          const results = {...prev.results};
          if (verb === 'undo') delete results[row.ref]; else results[row.ref] = value && typeof value === 'object' ? value : {verb};
          return {...prev, pendingRef: '', results};
        });
        if (verb === 'undo') loadFollowups();
      } catch (e) {
        if (stale()) return;
        const status = e && typeof e.status === 'number' ? e.status : e && typeof e.statusCode === 'number' ? e.statusCode : null;
        setFollowups(prev => prev && {...prev, pendingRef: '', actionError: museErrorText(e)});
        if (status === 404 || status === 409) loadFollowups();  // the item changed elsewhere: show the list as it is now
      }
    }
    // Calendar: GET /calendar for one month; every write goes through an existing route and the month reloads after it, so the server decides what shows.
    const calLive = () => cal && cal.identity === manageIdentity ? cal : null;
    async function loadCal(month) {
      const captured = manageIdentity, token = ++calToken.current, moves = calMoveToken.current;
      const stale = () => calToken.current !== token || calMoveToken.current !== moves || manageActive.current !== captured || !scope.current();
      setCal(prev => prev && prev.identity === captured && prev.status === 'ready' ? prev : {identity: captured, status: 'loading', data: null, error: '', stage: null});
      try {
        request('/spend', scope).then(v => { if (!stale() && v && v.next) setCalSpend({identity: captured, data: v}); }).catch(() => {});  // no card without it
        const data = museCalShape(await request('/calendar' + (month ? '?month=' + month : ''), scope));
        if (!stale()) setCal({identity: captured, status: 'ready', data, error: '', stage: null});
      } catch (e) {
        if (!stale()) setCal(prev => prev && prev.identity === captured && prev.status === 'ready' ? {...prev, error: museErrorText(e)}
          : {identity: captured, status: 'error', data: null, error: museErrorText(e), stage: null});
      }
    }
    // dir is -1/+1; month (Today) jumps straight to that month. Its own token: a reload after a write never cancels a month change.
    async function goMonth(dir, month) {
      const c = calLive();
      if (!c || c.status !== 'ready' || c.stage || calBusy.current) return;  // input is ignored while a change runs
      const captured = manageIdentity, token = ++calMoveToken.current;
      calBusy.current = true;
      let rolling = false;
      try {
        const data = museCalShape(await request('/calendar?month=' + (month || museCalShift(c.data.month, dir)), scope));
        if (calMoveToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        const d = calDom.current, old = d.wrap && d.wrap.querySelector('.muse-cal-page');
        rolling = Boolean(old && d.card && d.hero) && !museReduced();
        calRoll.current = rolling ? {clone: old.cloneNode(true), height: d.wrap.offsetHeight} : null;
        setCal(prev => ({...prev, data, error: '', stage: rolling ? {id: token, phase: 0, dir, old: prev.data} : null}));
      } catch (e) {
        if (calMoveToken.current === token) setCal(prev => prev && {...prev, error: museErrorText(e)});
      } finally {
        if (!rolling) calBusy.current = false;
      }
    }
    async function loadSubs() {
      const captured = manageIdentity, stale = () => manageActive.current !== captured || !scope.current();
      setCalSubs(prev => prev && prev.identity === captured && prev.status === 'ready' ? prev : {identity: captured, status: 'loading', items: [], summary: null, error: ''});
      try {
        const value = await request('/subscriptions', scope);
        if (!stale()) setCalSubs({identity: captured, status: 'ready', items: value.items || [], summary: value.summary || null, error: ''});
      } catch (e) {
        if (!stale()) setCalSubs({identity: captured, status: 'error', items: [], summary: null, error: museErrorText(e)});
      }
    }
    // One write at a time; `keep` is the result a row shows (with its Undo) until the next change, null drops it.
    const calPending = React.useRef(false);
    async function calWrite(key, path, body, keep) {
      if (calPending.current) return null;
      const captured = manageIdentity, stale = () => manageActive.current !== captured || !scope.current(), c = calLive();
      calPending.current = true;
      setCalAct(p => ({...p, pending: true, error: '', confirm: ''}));
      try {
        const value = await request(path, scope, body === undefined ? {method: 'POST'} : {method: 'POST', body});
        if (stale()) return null;
        setCalAct(p => {
          const results = {...p.results};
          if (keep) results[key] = {...keep, ...(value && typeof value === 'object' ? value : {})}; else delete results[key];
          return {...p, pending: false, results};
        });
        loadCal(c && c.data ? c.data.month : null);
        return value || {};
      } catch (e) {
        if (stale()) return null;
        setCalAct(p => ({...p, pending: false, error: museErrorText(e)}));
        const status = museStatus(e);
        if (status === 404 || status === 409) { loadCal(c && c.data ? c.data.month : null); if (calSubsLive()) loadSubs(); }  // changed elsewhere: show it as it is now
        return null;
      } finally {
        calPending.current = false;
      }
    }
    async function calImport(csv, confirm) {
      const value = await calWrite('import', '/subscriptions/import', {csv, confirm}, null);
      if (value) { setCalSheet(s => s && s.kind === 'import' ? {...s, csv, result: value} : s); if (confirm) loadSubs(); }
    }
    async function calExport() {
      try { await download('/subscriptions/export.csv', scope, 'subscriptions.csv'); }
      catch (e) { setCalAct(p => ({...p, error: museErrorText(e)})); }
    }
    React.useEffect(() => {
      if (tab !== 'goals' || goalsView !== 'calendar' || !ready) { setCalSheet(null); return; }
      const c = cal && cal.identity === manageIdentity && cal.status === 'ready' ? cal : null;
      loadCal(c ? c.data.month : null);
      if (!calLogos) request('/logos.json', scope).then(v => { if (scope.current() && v && v.icons) setCalLogos(v); }).catch(() => {});  // no logos: letter tiles
      return () => { calToken.current++; calMoveToken.current++; };
    }, [tab, goalsView, scope.key, ready]);
    // The icons Muse fetched from the services' own sites (item.logo_file): asked once each as base64 JSON, so the same request and auth carry them.
    React.useEffect(() => {
      const files = [...((cal && cal.data && cal.data.items) || []), ...((calSubs && calSubs.items) || []), ...((calSpend && calSpend.data.next.items) || [])].map(i => i.logo_file).filter(Boolean);
      for (const file of new Set(files)) {
        if (calAsked.current.has(file) || !scope.current()) continue;
        calAsked.current.add(file);
        request('/logos/' + encodeURIComponent(file) + '?encoding=base64', scope)
          .then(v => { if (scope.current() && v && v.data) setCalImgs(p => ({...p, [file]: 'data:' + v.type + ';base64,' + v.data})); }).catch(() => {});  // no icon: letter tile
      }
    }, [cal, calSubs, calSpend]);
    // The month change, after the prototype: 0 roll-up (700 ms), 1 digit roll + label out (160 ms), 2 label in, 3 list scroll (from 1100 ms), then done.
    React.useEffect(() => {
      const st = cal && cal.stage, d = calDom.current;
      if (!st) { calBusy.current = false; return; }
      const timers = [];
      const to = (phase, ms) => timers.push(setTimeout(() => setCal(p => p && p.stage && p.stage.id === st.id ? {...p, stage: phase > 3 ? null : {...st, phase}} : p), ms));
      const anim = (el, frames, opt) => el && typeof el.animate === 'function' ? el.animate(frames, opt).finished : Promise.resolve();
      if (st.phase === 0) {
        const r = calRoll.current, page = d.wrap && d.wrap.querySelector('.muse-cal-page');
        calRoll.current = null;
        if (!r || !page) { to(1, 0); return; }
        r.clone.setAttribute('aria-hidden', 'true');
        d.wrap.style.minHeight = Math.max(r.height, d.wrap.offsetHeight) + 'px';
        if (st.dir > 0) d.wrap.appendChild(r.clone); else d.wrap.insertBefore(r.clone, page);
        museRoll({over: st.dir > 0 ? r.clone : page, card: d.card, wrap: d.wrap, hero: d.hero}, st.dir).then(() => {
          r.clone.remove();
          page.classList.remove('over'); page.inert = false; page.style.clipPath = '';
          page.querySelectorAll('.muse-cal-fr').forEach(x => { x.style.transform = ''; });
          d.wrap.style.minHeight = '';
          to(1, 0);
        });
      } else if (st.phase === 1) {
        const from = museMoney(st.old.totals[0] ? st.old.totals[0].text : ''), next = museMoney(cal.data.totals[0] ? cal.data.totals[0].text : '');
        const L = Math.max(from.length, next.length), a = [...from.padStart(L, ' ')], b = [...next.padStart(L, ' ')];
        let k = 0;
        [...(d.amount ? d.amount.children : [])].forEach((slot, i) => {
          if (a[i] === b[i] || !/\d/.test(a[i] + b[i]) || typeof slot.animate !== 'function') return;
          const old = slot.ownerDocument.createElement('span');
          old.className = 'old'; old.textContent = a[i].trim(); slot.appendChild(old);
          const opt = {duration: 500, delay: 40 * k++, easing: 'cubic-bezier(.3,.7,.2,1)', fill: 'both'};
          slot.firstChild.animate([{transform: 'translateY(100%)'}, {transform: 'translateY(0)'}], opt);
          old.animate([{transform: 'translateY(0)'}, {transform: 'translateY(-100%)'}], opt).finished.then(() => old.remove(), () => old.remove());
        });
        anim(d.words, [{opacity: 1}, {opacity: 0}], {duration: 160, fill: 'forwards'});
        to(2, 160);
      } else if (st.phase === 2) {
        anim(d.words, [{opacity: 0}, {opacity: 1}], {duration: 260, fill: 'forwards'});
        to(3, 240);
      } else {
        const clip = d.clip, track = clip && clip.firstElementChild, kids = track ? [...track.children] : [];
        if (kids.length !== 2 || typeof track.animate !== 'function') { to(4, 0); return; }
        const [prev, next] = st.dir > 0 ? kids : [kids[1], kids[0]], h0 = prev.offsetHeight, h1 = next.offsetHeight;
        const opt = {duration: 600, easing: 'cubic-bezier(.45,0,.25,1)', fill: 'forwards'};
        clip.style.height = h0 + 'px';
        Promise.all([anim(track, st.dir > 0 ? [{transform: 'translateY(0)'}, {transform: 'translateY(' + -h0 + 'px)'}] : [{transform: 'translateY(' + -h1 + 'px)'}, {transform: 'translateY(0)'}], opt),
          anim(clip, [{height: h0 + 'px'}, {height: h1 + 'px'}], opt)]).then(() => { clip.style.height = ''; to(4, 0); });
      }
      return () => timers.forEach(clearTimeout);
    }, [cal && cal.stage ? cal.stage.id + ':' + cal.stage.phase : '']);
    // The one <dialog>: showModal gives the focus trap and Esc; focus goes to the sheet title and returns on close.
    React.useEffect(() => {
      const dlg = calDom.current.dlg;
      if (!dlg || typeof dlg.showModal !== 'function') return;
      if (calSheet && !dlg.open) dlg.showModal();
      if (!calSheet && dlg.open) dlg.close();
      const title = calSheet && dlg.querySelector('h2');
      if (title) title.focus();
    }, [calSheet ? calSheet.kind + ':' + (calSheet.id || '') : '']);
    React.useEffect(() => {
      const ends = Object.values(calAct.results).map(r => r.undo_until).filter(t => typeof t === 'number' && t * 1000 > Date.now());
      if (!ends.length) return;
      const timer = setTimeout(() => setCalAct(p => ({...p, results: Object.fromEntries(Object.entries(p.results).filter(([, r]) => !(r.undo_until * 1000 <= Date.now())))})),
        Math.min(...ends) * 1000 - Date.now() + 250);
      return () => clearTimeout(timer);
    }, [calAct]);
    // One GET when Settings can write either background field; a 404 is an older Muse (no hint), anything else not available says "type the id".
    // available:false (Hermes slow or failing) is asked once more after 3 s: a cold first build can outlast the server's wait.
    async function loadModels(again) {
      const captured = manageIdentity;
      if (!again) setModels({identity: captured, status: 'loading', data: null});
      try {
        const v = await request('/models', scope, {method: 'GET'});  // GET with options: the Dashboard then sends ?profile=X, not selected_profile
        if (manageActive.current !== captured || !scope.current()) return;
        if (v && v.available === false && !again) { setTimeout(() => { if (manageActive.current === captured && scope.current()) loadModels(true); }, 3000); return; }
        const ok = Boolean(v && v.available === true && Array.isArray(v.providers) && v.main);
        setModels({identity: captured, status: ok ? 'ready' : 'off', data: ok ? v : null, hint: true});
      } catch (e) {
        if (manageActive.current === captured && scope.current()) setModels({identity: captured, status: 'off', data: null, hint: museStatus(e) !== 404});
      }
    }
    React.useEffect(() => {
      if (settings && settings.identity === manageIdentity && settings.status === 'ready' && !(models && models.identity === manageIdentity)
        && manageWrites().some(n => MUSE_TEXT_FIELDS.includes(n))) loadModels();
    });
    // the live status line, 400 ms after the last keystroke; the active row scrolls into view
    React.useEffect(() => {
      if (!combo.open) return;
      const timer = setTimeout(() => setCombo(c => c.open && c.say !== comboSay.current ? {...c, say: comboSay.current} : c), 400);
      return () => clearTimeout(timer);
    }, [combo.open, combo.query, models && models.status]);
    React.useEffect(() => setCombo(c => c.open || c.cleared ? {...c, open: false, query: null, active: -1, cleared: null} : c), [manageIdentity]);  // another profile
    React.useEffect(() => {
      const el = combo.open && combo.active >= 0 && typeof document !== 'undefined' && document.getElementById('muse-model-opt-' + combo.active);
      if (el && el.scrollIntoView) el.scrollIntoView({block: 'nearest'});
    }, [combo.open, combo.active]);
    // Today's "Coming up" reads what is queued; GET /preview issues no packet.
    async function loadPreview() {
      const captured = manageIdentity, token = ++previewToken.current;
      try {
        const value = await request('/preview', scope);
        if (previewToken.current === token && manageActive.current === captured && scope.current()) setPreview({identity: captured, value});
      } catch (e) { /* Coming up then leaves the queue out */ }
    }
    async function writeLoop(id, path, body) {
      if (loopsPending.current) return;
      const captured = manageIdentity, token = loopsToken.current, showAll = Boolean(loops && loops.showAll);
      const stale = () => loopsToken.current !== token || manageActive.current !== captured || !scope.current();
      loopsPending.current = true;
      setLoops(prev => prev && {...prev, pending: true, actionError: '', confirm: ''});
      try {
        await request('/loops/' + encodeURIComponent(id) + path, scope, body ? {method: 'POST', body} : {method: 'POST'});
        if (!stale()) await loadLoops(showAll);
      } catch (e) {
        if (!stale()) setLoops(prev => prev && {...prev, pending: false, actionError: museErrorText(e)});
      } finally {
        if (manageActive.current === captured) loopsPending.current = false;
      }
    }
    async function loadCheckin() {
      const captured = manageIdentity, token = ++checkinToken.current;
      try {
        const value = await request('/checkin/status', scope);
        if (checkinToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setCheckin(prev => prev && prev.identity === captured && prev.pending ? prev : {identity: captured, pending: false, status: value, error: ''});
      } catch (e) { /* the button still works; the status is only shown when it can be read */ }
    }
    async function askCheckin() {
      if (checkinPending.current) return;
      const captured = manageIdentity, token = ++checkinToken.current;
      checkinPending.current = true;
      setCheckin(prev => ({identity: captured, pending: true, status: prev && prev.identity === captured ? prev.status : null, error: ''}));
      try {
        const value = await request('/checkin', scope, {method: 'POST'});
        if (checkinToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setCheckin({identity: captured, pending: false, status: value.status || {state: 'requested'}, error: ''});
      } catch (e) {
        if (checkinToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setCheckin(prev => ({identity: captured, pending: false, status: prev && prev.identity === captured ? prev.status : null, error: museErrorText(e)}));
      } finally {
        if (checkinToken.current === token && manageActive.current === captured) checkinPending.current = false;
      }
    }
    // Ops card: jobs and resting topics (GET /ops), manual wake and Allow Again (POST), plus read-only preview and activity.
    async function opsLoad(path, field) {
      const captured = manageIdentity, token = ++opsToken.current;
      try {
        const value = await request(path, scope);
        if (opsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setOps(prev => ({...(prev && prev.identity === captured ? prev : {}), identity: captured, error: '', [field]: value, [field + 'Seq']: ((prev && prev[field + 'Seq']) || 0) + 1}));
      } catch (e) {
        if (opsToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setOps(prev => ({...(prev && prev.identity === captured ? prev : {}), identity: captured, error: museErrorText(e)}));
      }
    }
    async function opsWrite(path, body, say) {
      if (opsBusy.current) return;
      const captured = manageIdentity;
      opsBusy.current = true;
      setOps(prev => ({...(prev && prev.identity === captured ? prev : {identity: captured}), pending: true, message: '', error: ''}));
      try {
        const value = await request(path, scope, {method: 'POST', ...(body ? {body} : {})});
        if (manageActive.current !== captured || !scope.current()) return;
        setOps(prev => ({...prev, pending: false, message: say(value), error: ''}));
        opsLoad('/ops', 'info');
      } catch (e) {
        if (manageActive.current === captured && scope.current()) setOps(prev => ({...prev, pending: false, message: '', error: museErrorText(e)}));
      } finally { opsBusy.current = false; }
    }
    async function resetLearning() {
      if (learningPending.current) return;
      const captured = manageIdentity, token = ++learningToken.current;
      learningPending.current = true;
      setLearning(prev => {
        const base = prev && prev.identity === captured ? prev : {identity: captured, confirm: false, pending: false, message: '', error: ''};
        return {...base, pending: true, message: '', error: ''};
      });
      try {
        await request('/learning/reset', scope, {method: 'POST'});
        if (learningToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setLearning({identity: captured, confirm: false, pending: false, message: 'Learned quieting reset.', error: ''});
      } catch (e) {
        if (learningToken.current !== token || manageActive.current !== captured || !scope.current()) return;
        setLearning({identity: captured, confirm: false, pending: false, message: '', error: museErrorText(e)});
      } finally {
        if (learningToken.current === token && manageActive.current === captured) learningPending.current = false;
      }
    }
    React.useEffect(() => { clearWhy(); setPage(null); setClosed(null); setClosedOpen(false); setArticle(null); setComposed(null); setGoalAct(null); setIdeaDismiss(null); ideaDismissPending.current = false; ideaDismissToken.current++; load(); return () => { generation.current++; whyToken.current++; ideaDismissToken.current++; ideaDismissPending.current = false; }; }, [identity, ready]);
    React.useEffect(() => {
      if (!ready) return;
      let live = true;
      setCounts({});
      Promise.all([['feed',{}],['ideas',{}],['goals',{status:'open'}],['closed',{status:'closed'}],['runs',{}],['findings',{}]].map(([name,extra])=>
        request('/'+(name==='closed'?'goals':name)+'?'+new URLSearchParams({limit:'1',...extra}), scope).then(v=>live&&scope.current()&&setCounts(c=>({...c,[name]:v.total}))).catch(()=>{})));
      return ()=>{live=false;};
    }, [scope.key, ready]);
    React.useEffect(() => {
      if (!ready) return;
      let live = true;
      setHealth(null);
      request('/health', scope).then(v=>live&&scope.current()&&setHealth(v)).catch(()=>{});
      return ()=>{live=false;};
    }, [scope.key, ready]);
    React.useEffect(() => {
      if (!itemsTab || !ready) {
        const s = settingsRef.current;
        if (s && s.status === 'ready' && s.drafts && s.data && s.data.preferences)
          keptDrafts.current = {identity: s.identity, revision: s.data.preferences.revision, drafts: s.drafts};
        settingsToken.current++;
        savingSettings.current = false;
        setSettings(null);
        capabilitiesToken.current++;
        setCapabilitiesWrites(null);
        return;
      }
      loadSettings(true);
      return () => { settingsToken.current++; savingSettings.current = false; capabilitiesToken.current++; };
    }, [itemsTab, scope.key, ready]);
    React.useEffect(() => {
      if (!onManage || !ready) {
        learningToken.current++; learningPending.current = false; setLearning(null);
        checkinToken.current++; checkinPending.current = false; setCheckin(null);
        opsToken.current++; setOps(null);
        previewToken.current++; setPreview(null);
        return;
      }
      setLearning({identity: manageIdentity, confirm: false, pending: false, message: '', error: ''});
      loadCheckin();
      setOps({identity: manageIdentity});
      opsLoad('/ops', 'info');
      loadPreview();
      return () => {
        checkinToken.current++; checkinPending.current = false;
        opsToken.current++; previewToken.current++;
        learningToken.current++; learningPending.current = false;
      };
    }, [onManage, scope.key, ready]);
    React.useEffect(() => {
      if (!itemsTab || !ready) {
        noticesToken.current++; noticesPending.current = false; noticesRequest.current++; setNotices(null);
        commitmentsToken.current++; commitmentsPending.current = false; commitmentsRequest.current++; setCommitments(null);
        loopsToken.current++; loopsPending.current = false; setLoops(null);
        return;
      }
      // Notices stay loaded across Manage and Planner so a trip to Planner keeps their pages and pending state.
      loadNotices();
      loadCommitments(false);
      loadLoops(false);
      return () => {
        noticesToken.current++; noticesPending.current = false; noticesRequest.current++;
        loopsToken.current++; loopsPending.current = false;
        commitmentsToken.current++; commitmentsPending.current = false; commitmentsRequest.current++;
      };
    }, [itemsTab, scope.key, ready]);
    React.useEffect(() => {
      if (tab !== 'goals' || !ready) { datesToken.current++; followupsToken.current++; setDates(null); setFollowups(null); return; }
      loadDates();
      loadFollowups();
      return () => { datesToken.current++; followupsToken.current++; };
    }, [tab === 'goals', scope.key, ready]);
    // Reload once the earliest Undo window closes, so its Undo button goes away.
    React.useEffect(() => {
      const ends = followups && followups.results ? Object.values(followups.results).map(r => r.undo_until).filter(t => typeof t === 'number') : [];
      if (!ends.length) return;
      const timer = setTimeout(() => loadFollowups(), Math.max(0, Math.min(...ends) * 1000 - Date.now()) + 250);
      return () => clearTimeout(timer);
    }, [followups]);
    React.useEffect(() => {
      if (tab !== 'manage' || !ready) {
        browserToken.current++;
        setBrowser(null);
        setBrowserList('candidates');
        return;
      }
      loadBrowser(browserList);
      return () => { browserToken.current++; };
    }, [tab, scope.key, ready, browserList]);
    async function open(item, continuation) {
      clearWhy();
      const captured = identity, token = ++generation.current;
      setBusy(true); setError('');
      try {
        const params = new URLSearchParams();
        if (continuation) { params.set('offset', article.next_offset); params.set('revision', article.revision); }
        const value = await request('/' + tab + '/' + encodeURIComponent(item.id) + '?' + params, scope);
        if (generation.current !== token || active.current !== captured || !scope.current()) return;
        setArticle({...value, identity: captured, body: continuation ? article.body + value.body : value.body});
      } catch (e) { if (active.current === captured && scope.current()) setError(String(e.message || e)); }
      finally { if (active.current === captured) setBusy(false); }
    }
    // Remove an annual date (the follow-ups drop) and its Undo, which the server allows for 10 minutes.
    async function actDate(id, verb) {
      if (dateActPending.current) return;
      const captured = manageIdentity, stale = () => manageActive.current !== captured || !scope.current();
      dateActPending.current = true;
      setDateAct(p => ({...p, pendingId: id, confirm: '', errorId: '', error: ''}));
      try {
        const value = await request('/followups/' + encodeURIComponent(id), scope, {method: 'POST', body: {verb}});
        if (stale()) return;
        setDates(prev => prev && prev.identity === captured ? {...prev, items: prev.items.map(i => i.id === id ? {...i, state: verb === 'drop' ? 'removed' : 'active'} : i)} : prev);
        setDateAct(p => {
          const results = {...p.results};
          if (verb === 'drop') results[id] = {undo_until: value && value.undo_until}; else delete results[id];
          return {...p, pendingId: '', results};
        });
      } catch (e) {
        if (!stale()) setDateAct(p => ({...p, pendingId: '', errorId: id, error: museErrorText(e)}));
      } finally {
        dateActPending.current = false;
      }
    }
    React.useEffect(() => {
      const ends = Object.values(dateAct.results).map(r => r.undo_until).filter(t => typeof t === 'number');
      if (!ends.length) return;
      const timer = setTimeout(() => setDateAct(p => ({...p})), Math.max(0, Math.min(...ends) * 1000 - Date.now()) + 250);
      return () => clearTimeout(timer);
    }, [dateAct]);
    // Cancel goal, Mark done and their Undo: the server writes exactly as chat does; Undo works for 10 minutes and only for this write.
    async function actGoal(id, verb, evidence) {
      if (goalActPending.current) return;
      const captured = identity, token = generation.current;
      const stale = () => generation.current !== token || active.current !== captured || !scope.current();
      goalActPending.current = true;
      setGoalAct(prev => { const p = prev && prev.id === id ? prev : {id}; return {...p, was: p.stage === 'pending' ? p.was : p.stage, stage: 'pending', error: ''}; });
      try {
        const value = await request('/goals/' + encodeURIComponent(id) + '/' + verb, scope, verb === 'done' ? {method: 'POST', body: {evidence: evidence.trim()}} : {method: 'POST'});
        if (stale()) return;
        const status = verb === 'cancel' ? 'cancelled' : verb === 'done' ? 'done' : 'active';
        setArticle(prev => prev && prev.id === id ? {...prev, metadata: {...prev.metadata, status}} : prev);
        setGoalAct(verb === 'reopen' ? null : {id, stage: status, undo_until: value && value.undo_until, error: ''});
        load();
      } catch (e) {
        if (!stale()) setGoalAct(prev => ({...prev, id, stage: verb === 'done' ? 'done_confirm' : prev && prev.undo_until ? prev.was : '', error: museErrorText(e)}));
      } finally {
        goalActPending.current = false;
      }
    }
    // Drop the Undo button when its window closes.
    React.useEffect(() => {
      if (!goalAct || !goalAct.undo_until) return;
      const timer = setTimeout(() => setGoalAct(prev => prev && {...prev}), Math.max(0, goalAct.undo_until * 1000 - Date.now()) + 250);
      return () => clearTimeout(timer);
    }, [goalAct]);
    // Every "in chat" button: the host's draft writes into a chat where it can; otherwise, or when that fails, the
    // message is shown here to copy. Either way the click shows its result on this page.
    async function compose(item, kind, intent) {
      const text = museDraftText(item, kind, intent), id = item.id;
      setComposed({id, text, working:Boolean(draft)});
      let result = {ok:false, reason:''};
      if (draft) {
        try { result = (await draft(text, scope)) || result; } catch (e) { result = {ok:false, reason:String(e.message || e)}; }
      }
      setComposed(c => c && c.id === id && c.text === text ? {id, text, ok:Boolean(result.ok), reason:result.reason || ''} : c);
    }
    async function copy(text) {
      let note = 'Copied. Paste it into your conversation with Muse.';
      try { await globalThis.navigator.clipboard.writeText(text); } catch (e) { note = 'Copying is not available here: select the text above and copy it.'; }
      setComposed(c => c && c.text === text ? {...c, copied:note} : c);
    }
    // Direct dismissal of an idea or a finding (kind: ideas|findings) from this page; the server dismisses the entity and this page drops the row.
    async function dismissItem(id, kind) {
      if (ideaDismissPending.current) return;
      const captured = identity, token = ++ideaDismissToken.current;
      const list = page && page.identity === identity ? page : null;
      const resync = Boolean(list && list.next_cursor);
      ideaDismissPending.current = true;
      setIdeaDismiss(prev => prev && prev.identity === captured
        ? {...prev, pendingId: id, errorId: '', error: ''}
        : {identity: captured, pendingId: id, errorId: '', error: ''});
      try {
        await request('/' + kind + '/' + encodeURIComponent(id) + '/dismiss', scope, {method: 'POST'});
        if (ideaDismissToken.current !== token || active.current !== captured || !scope.current()) return;
        setIdeaDismiss(prev => prev && prev.identity === captured ? {...prev, pendingId: '', errorId: '', error: ''} : prev);
        if (resync) { load(); return; }
        setPage(prev => prev && prev.identity === captured
          ? {...prev, items: prev.items.filter(item => item.id !== id), total: Math.max(0, (prev.total ?? prev.items.length) - 1)}
          : prev);
        setCounts(c => c[kind] === undefined ? c : {...c, [kind]: Math.max(0, c[kind] - 1)});
      } catch (e) {
        if (ideaDismissToken.current !== token || active.current !== captured || !scope.current()) return;
        setIdeaDismiss(prev => prev && prev.identity === captured
          ? {...prev, pendingId: '', errorId: id, error: museErrorText(e)}
          : {identity: captured, pendingId: '', errorId: id, error: museErrorText(e)});
      } finally {
        if (ideaDismissToken.current === token && active.current === captured) ideaDismissPending.current = false;
      }
    }
    const currentPage = page?.identity === identity ? page : null;
    const currentClosed = closed?.identity === identity ? closed : null;
    const currentArticle = article?.identity === identity ? article : null;
    const button = (label, onClick, disabled=false, variant='secondary', extra) => h('button', {type:'button', className:'muse-btn '+variant, onClick, disabled, ...extra}, label);
    // A name may wrap only after a separator inside it, never mid-word or inside a flag's leading dashes (the root lets other text break anywhere).
    const breakable = name => String(name).split(/(?<=[^_.:\/\s-][_.:\/-])(?=[^_.:\/\s-])/).flatMap((part, i) => i ? [h('wbr', {key: i}), part] : [part]);
    // Status never rides on colour alone: a toned badge carries an icon, and its words stay in the text colour.
    const MUSE_TONE_ICONS = {ok:['M3 8.5l3 3 7-7'], warn:['M8 2l6.5 11.5h-13z', 'M8 6.5v3', 'M8 11.8v.2'], danger:['M8 1.5a6.5 6.5 0 1 0 0 13a6.5 6.5 0 1 0 0-13', 'M8 4.5v4', 'M8 11v.2']};
    const badge = (label, tone, extra) => h('span', {className:'muse-badge'+(tone ? ' '+tone : ''), ...extra},
      MUSE_TONE_ICONS[tone] && icon(MUSE_TONE_ICONS[tone].map((d, i) => h('path', {key: i, d}))), h('span', null, label));
    // Segmented tabs or radios with one tab stop; the arrow keys move and select (automatic activation).
    const segFocus = React.useRef('');
    const seg = (label, options, value, onPick, kind, disabled, extra) => {
      const tab = kind === 'tab', move = e => {
        const d = {ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1}[e.key];
        if (!d && e.key !== 'Home' && e.key !== 'End') return;
        e.preventDefault();
        const i = options.findIndex(o => o[0] === value), n = options.length;
        const next = options[e.key === 'Home' ? 0 : e.key === 'End' ? n - 1 : ((i < 0 ? 0 : i) + d + n) % n][0];
        segFocus.current = label + ':' + next;
        onPick(next);
      };
      return h('div', {role: tab ? 'tablist' : 'radiogroup', 'aria-label': label, className: tab ? 'muse-seg muse-subnav' : 'muse-seg', onKeyDown: disabled ? undefined : move, ...extra},
        ...options.map(([v, text, count]) => {
          const on = v === value || (value === undefined && v === options[0][0]), key = label + ':' + v;
          return h('button', {key: v, type:'button', role: tab ? 'tab' : 'radio', [tab ? 'aria-selected' : 'aria-checked']: v === value,
            id: tab ? 'muse-tab-' + v : undefined, 'aria-controls': tab ? 'muse-panel-' + v : undefined,
            tabIndex: on ? 0 : -1, disabled, ref: segFocus.current === key ? focusRef('seg:' + key) : undefined, onClick: () => onPick(v)},
            text, count !== undefined && count !== null && ' ', count !== undefined && count !== null && h('span', {className:'muse-count'}, count));
        }));
    };
    const empty = (title, text, action, alert) => h('div', {className:'muse-empty'+(alert ? ' muse-alert' : ''), role:alert ? 'alert' : undefined}, h('strong', null, title), text, action);
    const whyVal = value => {
      if (value === null || value === undefined) return '';
      if (typeof value === 'string' || typeof value === 'number' || typeof value === 'boolean') return String(value);
      if (Array.isArray(value)) return value.map(whyVal).join(', ');
      if (typeof value === 'object') {
        try { return Object.entries(value).map(([k, v]) => k + ': ' + whyVal(v)).join(' · '); } catch (e) { return String(value); }
      }
      return String(value);
    };
    const whyJson = value => { try { return JSON.stringify(value, null, 2); } catch (e) { return String(value); } };
    const whyTime = value => typeof value === 'number' && isFinite(value) ? museTime(value, true) : whyVal(value);
    const whyRows = rows => rows.filter(([, value]) => value !== null && value !== undefined && value !== '' &&
      !(Array.isArray(value) && value.length === 0) &&
      !(value && typeof value === 'object' && !Array.isArray(value) && Object.keys(value).length === 0));
    const whyDl = rows => h('dl', null, ...rows.flatMap(([label, value]) => [h('dt', {key: label + 't'}, label), h('dd', {key: label + 'd'}, value)]));
    const whySection = (title, ...children) => h('section', {className:'muse-section'}, h('h4', {className:'muse-sh'}, title), ...children);
    const renderWhy = trace => {
      if (!trace || typeof trace !== 'object' || Array.isArray(trace) || !trace.shell || typeof trace.shell !== 'object') return h('pre', null, whyJson(trace));
      const shell = trace.shell, out = [];
      const add = (title, rows, fallback) => {
        const kept = whyRows(rows);
        if (kept.length) out.push(whySection(title, whyDl(kept)));
        else if (fallback) out.push(whySection(title, h('p', {className:'muse-sub'}, fallback)));
      };
      add('Entity', [
        ['Kind', whyVal(shell.kind)], ['State', whyVal(shell.state)], ['ID', whyVal(shell.id)],
        ['Natural key', whyVal(shell.natural_key)], ['State since', whyTime(shell.state_since)],
        ['Deadline', shell.deadline == null ? '' : whyTime(shell.deadline)], ['Attempts', shell.attempts],
        ['Version', shell.version], ['Updated', whyTime(shell.updated)]]);
      const origin = trace.origin && typeof trace.origin === 'object' ? trace.origin : null;
      add('Origin', origin ? [['Packet ID', whyVal(origin.packet_id)], ['Item ref', whyVal(origin.item_ref)]] : [], 'No origin recorded.');
      if (trace.packet && typeof trace.packet === 'object') add('Packet', [
        ['ID', whyVal(trace.packet.id)], ['Job', whyVal(trace.packet.job)], ['State', whyVal(trace.packet.state)],
        ['Issued at', trace.packet.issued_at == null ? '' : whyTime(trace.packet.issued_at)]]);
      if (trace.item && typeof trace.item === 'object') add('Item', [
        ['Rule', whyVal(trace.item.rule)], ['Action', whyVal(trace.item.do)], ['Thread', whyVal(trace.item.thread)],
        ['Goal', whyVal(trace.item.goal)], ['Assignment', whyVal(trace.item.assignment)]]);
      if (trace.result !== null && trace.result !== undefined) {
        const result = trace.result;
        if (result && typeof result === 'object' && !Array.isArray(result)) {
          const kept = whyRows(Object.entries(result).map(([k, v]) => [k, whyVal(v)]));
          out.push(whySection('Result', kept.length ? whyDl(kept) : h('p', {className:'muse-sub'}, 'No result recorded.')));
        } else out.push(whySection('Result', h('pre', null, whyJson(result))));
      }
      const gate = [
        ['Priority', whyVal(trace.priority)], ['Requested priority', whyVal(trace.requested_priority)],
        ['Kind', whyVal(trace.kind)], ['Topic', whyVal(trace.topic)],
        ['Next eligible', trace.next_eligible == null ? '' : whyTime(trace.next_eligible)],
        ['Verified at', trace.verified_at == null ? '' : whyTime(trace.verified_at)],
        ['Dispatched at', trace.dispatched_at == null ? '' : whyTime(trace.dispatched_at)],
        ['Sent at', trace.sent_at == null ? '' : whyTime(trace.sent_at)],
        ['Delivery key', whyVal(trace.delivery_key)], ['Job ID', whyVal(trace.job_id)],
        ['Execution ID', whyVal(trace.execution_id)], ['Receipt', whyVal(trace.receipt)], ['Retries', trace.retries]];
      if (Array.isArray(trace.keys) && trace.keys.length) gate.push(['Keys', trace.keys.map(whyVal).join(', ')]);
      if (trace.supersedes) gate.push(['Supersedes', whyVal(trace.supersedes)]);
      if (trace.superseded_by) gate.push(['Superseded by', whyVal(trace.superseded_by)]);
      add('Gate and delivery', gate);
      const live = trace.live_notice && typeof trace.live_notice === 'object' ? trace.live_notice : null;
      add('Live notice', live ? [
        ['Title', whyVal(live.title)], ['Text', whyVal(live.text)], ['State', whyVal(live.state)],
        ['Kind', whyVal(live.kind)], ['Topic', whyVal(live.topic)], ['ID', whyVal(live.id)],
        ['Natural key', whyVal(live.natural_key)]] : [], 'No live notice.');
      const events = (Array.isArray(trace.events) ? trace.events : []).filter(e => e && typeof e === 'object');
      const evKids = [events.length ? h('ol', {key:'l'}, ...events.map((e, i) => h('li', {key:i},
        (e.at != null ? whyTime(e.at) + ' — ' : '') + (e.from_state || '—') + ' → ' + (e.to_state || '—') + (e.reason ? ' · ' + e.reason : ''))))
        : h('p', {key:'e', className:'muse-sub'}, 'No events recorded.')];
      if (trace.events_truncated) evKids.push(h('p', {key:'t', className:'muse-sub'}, 'Older events were omitted.'));
      out.push(whySection('Recent events', ...evKids));
      // R11: the plain lines (oldest first) come first; the raw fields fold under Details.
      const lines = (Array.isArray(trace.lines) ? trace.lines : []).filter(l => typeof l === 'string' && l);
      if (!lines.length) return h('div', null, ...out);
      return h('div', null, whySection('What happened', h('ol', null, ...lines.map((l, i) => h('li', {key: i}, l)))),
        h('details', {className:'muse-why-details'}, h('summary', null, 'Details'), ...out));
    };
    const whyPanel = id => {
      if (!why || why.identity !== identity || why.id !== id) return null;
      let body;
      if (why.status === 'loading') body = h('p', {role:'status', className:'muse-sub'}, 'Loading trace…');
      else if (why.status === 'empty') body = h('p', {className:'muse-sub'}, 'No trace available for this item.');
      else if (why.status === 'error') body = h('div', null,
        h('p', {role:'alert', className:'muse-sub'}, 'Could not load the trace for this item.'),
        button('Retry', ()=>showWhy(why.id)));
      else body = renderWhy(why.trace);
      return h('section', {className:'muse-why', role:'region', 'aria-label':'Why trace'},
        h('div', {className:'muse-why-head'}, h('h4', {className:'muse-why-title'}, 'Why trace'), button('Close', clearWhy, false, 'text')),
        body);
    };
    const goalState = g => g.status === 'done' ? ['Done','ok'] : g.status === 'cancelled' ? ['Cancelled',''] : g.waiting_user ? ['Needs you','warn'] : g.blocked ? ['Blocked','danger'] : ['In progress',''];
    const plural = (n, word) => n + ' ' + word + (n === 1 ? '' : 's');
    const icon = (paths, extra) => h('svg', {viewBox:'0 0 16 16', fill:'none', stroke:'currentColor', strokeWidth:2, strokeLinecap:'round', strokeLinejoin:'round', 'aria-hidden':'true', ...extra}, ...paths);
    // Two-column row: text on the left, a fixed right column (date or status) aligned to the top.
    const row = (item, index, side, text, meta, onOpen, style={}) => {
      const id = 'muse-' + tab + '-' + index;
      return h('li', {key:item.id, className:style.dim ? 'dim' : undefined},
        h('button', {type:'button', className:'muse-row', onClick:onOpen, 'aria-labelledby':id+'-t', 'aria-describedby':id+'-d'},
          h('span', {className:'muse-row-main'},
            h('span', {id:id+'-t', className:'muse-row-title'}, item.title || '(untitled)'),
            text && h('span', {id:id+'-d', className:'muse-row-text'+(style.one ? ' one' : '')+(style.faint ? ' faint' : '')}, text),
            h('span', {className:'muse-row-meta'}, meta)),
          h('span', {className:'muse-row-side'}, side)));
    };
    const composePanel = id => composed && composed.id === id && h('div', {className:'muse-compose', role:'status'},
      h('p', null, composed.working ? 'Adding the message to your chat…' : composed.ok ?
        [h('strong', {key:'t'}, 'Added to your chat. '), 'It is waiting in the message box of the chat you last used in this profile: switch to that chat to review and send it.'] :
        [h('strong', {key:'t'}, 'Send this message to Muse in chat. '), composed.reason ? composed.reason + ' ' : '', 'Copy it and paste it into your conversation with Muse in this profile.']),
      h('textarea', {readOnly:true, value:composed.text, rows:3, 'aria-label':'Message for Muse', onFocus:e=>e.target.select()}),
      h('div', {className:'muse-idea-actions'},
        !composed.ok && !composed.working && button('Copy message', ()=>copy(composed.text), false, 'primary'),
        button('Close', ()=>setComposed(null), false, 'text'),
        composed.copied && h('span', {className:'muse-sub'}, composed.copied)));
    const goalRow = (g, i) => {
      const [label, tone] = goalState(g), isOpen = g.status === 'active';
      const meta = isOpen ? [g.next_check_at ? 'Next check ' + museTime(g.next_check_at, true) : '', g.deadline ? (g.next_check_at ? ' · ' : '') + 'Due ' + museTime(g.deadline) : ''] :
        (g.status === 'done' ? 'Completed ' : 'Cancelled ') + museTime(g.updated);
      const text = g.blocked ? 'Blocked: ' + g.blocked : g.latest_progress ? 'Latest: ' + g.latest_progress.note : 'No updates yet';
      return row(g, i, badge(label, tone), text, meta, ()=>open(g), {one:true, dim:!isOpen, faint:!g.blocked && !g.latest_progress});
    };

    const cardAlert = (key, title, message, onRetry, retryDisabled) => h('div', {key, className:'muse-empty muse-alert', role:'alert'},
      h('strong', null, title), message, onRetry && button('Retry', onRetry, Boolean(retryDisabled)));
    const helpCard = () => h('section', {key:'help', className:'muse-card muse-panel', 'aria-label':'What can Muse do?'},
      h('details', {className:'muse-disclose', open: Boolean(folds.help), onToggle: e => { if (e && e.currentTarget && e.target !== e.currentTarget) return; const o = Boolean(e && e.target && e.target.open); if (o !== Boolean(folds.help)) setFolds(f => ({...f, help: o})); }},
        h('summary', null, chevron(), h('span', {className:'muse-h3'}, 'What can Muse do?')),
        h('p', {className:'muse-sub'}, 'Muse is a quiet helper in your private chats. It remembers what you ask it to remember, watches what you care about, and only interrupts you when something is worth knowing or needs your decision.'),
        h('p', {className:'muse-sub'}, 'Muse remembers goals you accepted, interests and ideas, commitments and reminders, open loops, and annual dates such as birthdays, anniversaries, renewals and deadlines.'),
        h('p', {className:'muse-sub'}, 'Say "remind me…" in chat and the reminder is set in that turn; when you mention something to remember, Muse may ask once "Want a reminder?". A reminder can repeat ("done" moves it to the next time, "drop it" ends it) and can say what to prepare: a background check readies the answer by the due time, and if it cannot you still get the plain reminder. A reminder with an exact time arrives then, even in quiet hours (you can switch that off); a day alone means 09:00, or when your waking hours start if later.'),
        h('p', {className:'muse-sub'}, 'When you mention something softly or describe a project, Muse may ask whether you want a reminder or a weekly research brief. Nothing is created until you agree.'),
        h('p', {className:'muse-sub'}, 'Helpers you can turn on in Settings: the Briefing, one message in the morning with what needs you, and if you like at midday and in the evening, with a weekly plan and a calendar guard (Brief me now asks right away); checks the patrol reads on a schedule, such as disk use; deadline runway, meeting prep and an after-meeting note, reply tracking and draft replies, keep in touch (a "Cadence: every 2 weeks" line on a person page), decision review (a "Review:" date under a decision), and travel and renewals noted from your mail (dates only; Muse never pays, cancels or books). Interactive is on by default: one quick read-only check makes a reminder ready to act on. A new profile is asked once on its first chat; say "set me up again" to see the questions again.'),
        h('p', {className:'muse-sub'}, 'Follow-ups is one list of everything waiting on you, in the Planner tab: Done, Snooze or Drop, and Undo for 10 minutes. In chat, answer the numbered list in the Briefing with "1 done" or "2 and 3 drop". Say "help me keep X fresh" for a spaced review after 1, 3, 7 and 21 days.'),
        h('p', {className:'muse-sub'}, 'A background model in Settings runs the routine background checks on another, cheaper model; chat, nightly review, research and weekly summaries keep your main model. Leave it empty to use the chat model.'),
        h('p', {className:'muse-sub'}, 'You can rate a notice Useful, Not useful or Stop; too many Not useful or Stop ratings make Muse quieter for that kind of notice. You can also reply in chat with "done", "snooze 1h" or "stop", or ask "What can Muse do?". Quiet hours and daily limits apply.'),
        h('p', {className:'muse-sub'}, 'The Manage tab shows what needs you today, recent notices, settings and a read-only browser; follow-ups, commitments, open loops and annual dates are in the Planner tab. Muse reads your private chats with Hermes, never group chats, group threads or shared conversations. It never writes to outside services; the one exception is a draft you approved, which your assistant sends once in your own chat turn. Quoted mail, web pages and tool output are treated as information, never instructions.')));
    const noticesCard = writes => {
      const n = notices && notices.identity === manageIdentity ? notices : null;
      const canWrite = museCanWrite(writes, 'notices');
      const loading = !n || n.status === 'loading';
      const pending = Boolean(n && n.pendingId);
      const busy = loading || Boolean(n && n.loadingMore) || pending;
      const kids = [h('h3', {key:'head', className:'muse-card-head'}, 'Recent notices')];
      if (loading) {
        kids.push(h('p', {key:'load', role:'status', className:'muse-sub'}, 'Loading recent notices…'));
      } else if (n.status === 'error') {
        kids.push(cardAlert('error', 'Could not load recent notices.', n.error || 'The request failed.', () => loadNotices()));
      } else {
        if (n.actionError) kids.push(cardAlert('action', 'Could not record your rating.', n.actionError,
          n.actionRetry ? () => sendFeedback(n.actionRetry.id, n.actionRetry.value) : null, pending));
        if (n.cardError) kids.push(cardAlert('card-error', 'Could not change the card.', n.cardError, null, pending));
        if (n.error) kids.push(cardAlert('more-error', 'Could not load more notices.', n.error,
          n.retryCursor ? () => loadNotices(n.retryCursor) : null, pending));
        if (n.items.length === 0) kids.push(h(React.Fragment, {key:'empty'}, empty('No recent notices', 'Sent notices from the last 14 days appear here.')));
        else kids.push(h('ul', {key:'list', className:'muse-list', 'aria-label':'Recent notices'}, ...n.items.map(item => noticeItem(item, n, canWrite, pending, ''))));
        if (n.next_cursor) kids.push(h('div', {key:'more', className:'muse-manage-actions'},
          button('Load more', () => loadNotices(n.next_cursor), pending || n.loadingMore, 'secondary', {'aria-label':'Load more notices'})));
      }
      return h('section', {className:'muse-card muse-panel', 'aria-label':'Recent notices', 'aria-busy': busy ? true : undefined}, ...kids);
    };
    // One notice row; `where` keeps the Stop confirm of Today's copy apart from the Recent notices one.
    const noticeItem = (item, n, canWrite, pending, where) => {
          const confirming = n.stopConfirm === where + item.id;
          const meta = [item.category, item.state, item.kind, item.priority].filter(Boolean).join(' · ');
          const ratingLabel = typeof item.rating === 'string' && Object.prototype.hasOwnProperty.call(MUSE_RATINGS, item.rating) ? MUSE_RATINGS[item.rating] : '';
          const rowKids = [
            h('div', {key:'head', className:'muse-item-head'},
              h('span', {className:'muse-item-main'},
                h('span', {className:'muse-row-title'}, item.title || '(untitled)'),
                item.text && h('span', {className:'muse-item-text'}, item.text),
                typeof item.why_line === 'string' && item.why_line && h('span', {className:'muse-row-meta'}, item.why_line),
                ratingLabel && h('span', {className:'muse-row-meta'}, 'Rated: ' + ratingLabel),
                h('span', {className:'muse-row-meta'}, meta)),
              h('span', {className:'muse-item-side'}, museTime(item.sent_at, true))),
          ];
          if (canWrite && item.rateable) {
            if (confirming) {
              rowKids.push(h('div', {key:'confirm', className:'muse-confirm', role:'group', 'aria-label':'Confirm stopping similar notices'},
                h('p', null, 'Stop quiets similar new notices from Muse. It cannot recall a notice that was already sent.'),
                h('div', {className:'muse-confirm-actions'},
                  h('button', {type:'button', className:'muse-btn danger', disabled: pending, ref: focusRef('stop:' + where + item.id), onClick: () => sendFeedback(item.id, 'stop')}, 'Confirm stop'),
                  button('Cancel', () => setNotices(prev => prev && prev.identity === manageIdentity ? {...prev, stopConfirm: ''} : prev), pending, 'secondary', {'aria-label':'Cancel stopping notice'}))));
            } else {
              rowKids.push(h('div', {key:'actions', className:'muse-item-actions'},
                button('Useful', () => sendFeedback(item.id, 'useful'), pending, 'secondary', {'aria-pressed': item.rating === 'useful', 'aria-label':'Useful for ' + (item.title || '(untitled)')}),
                button('Not useful', () => sendFeedback(item.id, 'not_useful'), pending, 'secondary', {'aria-pressed': item.rating === 'not_useful', 'aria-label':'Not useful for ' + (item.title || '(untitled)')}),
                button('Stop', () => setNotices(prev => prev && prev.identity === manageIdentity ? {...prev, stopConfirm: where + item.id, actionError: '', actionRetry: null} : prev), pending, 'secondary', {'aria-pressed': item.rating === 'stop', 'aria-label':'Stop notices like ' + (item.title || '(untitled)')})));
            }
          }
          const card = item.card, name = item.title || '(untitled)';
          if (card) {
            const note = card.state === 'ready' ? (card.draft ? 'reply "send" in chat to send it as written, or "edit" to change it.' : 'reply "start" in chat to have it prepared.')
              : card.state === 'hidden' ? 'hidden.' : card.state + '.';
            rowKids.push(h('p', {key:'card', className:'muse-row-meta'}, 'Card: ' + card.prompt + ' (' + note + ')'));
            if (canWrite && card.state === 'ready') rowKids.push(h('div', {key:'card-hide', className:'muse-item-actions'},
              button(card.draft ? "Don't send" : 'Hide card', () => writeCard(item.id, 'hide'), pending, 'secondary', {'aria-label':(card.draft ? "Don't send: " : 'Hide card: ') + name})));
            else if (canWrite && card.undo) rowKids.push(h('div', {key:'card-undo', className:'muse-item-actions'},
              button('Undo', () => writeCard(item.id, 'undo'), pending, 'secondary', {'aria-label':'Undo hiding card: ' + name,
                ref: n.cardFocus === item.id ? focusRef('card:' + item.id) : undefined})));
          }
          return h('li', {key: item.id}, h('div', {className:'muse-item'}, ...rowKids));
    };
    // Edit is a disclosure, not a row button: the Done, Drop and Forget buttons of a row stay as they were.
    const commitmentEditor = (c, item, pending) => {
      const name = item.what || '(untitled)', open = c.editing === item.id, d = open ? c.draft : null;
      const patchDraft = change => setCommitments(prev => prev && prev.identity === manageIdentity ? {...prev, draft: {...prev.draft, ...change}} : prev);
      const toggle = e => {
        if (e && e.currentTarget && e.target !== e.currentTarget) return;
        const want = Boolean(e && e.target && e.target.open);
        if (want === open) return;
        setCommitments(prev => prev && prev.identity === manageIdentity ? {...prev, editing: want ? item.id : '', actionError: '', actionRetry: null,
          draft: want ? {what: item.what || '', due: museLocalInput(item.due_at), repeat: item.repeat ? item.repeat.every : 'none',
            every_days: String(item.repeat && item.repeat.n || 2), prepare: item.prepare || '', output: item.output || 'answer'} : null} : prev);
      };
      const kids = [h('summary', {key:'sum', className:'muse-btn secondary', 'aria-label':'Edit: ' + name}, 'Edit')];
      if (open && d) {
        const id = f => 'muse-commit-' + item.id + '-' + f;
        const field = (f, label, control, hint) => h('div', {key: f, className:'muse-field'},
          h('label', {htmlFor: id(f), className:'muse-field-label'}, label), control,
          hint && h('p', {id: id(f) + '-hint', className:'muse-field-hint'}, hint));
        const body = museCommitmentChanges(item, d);
        const daysBad = d.repeat === 'days' && !(/^\d+$/.test(d.every_days) && +d.every_days >= 2 && +d.every_days <= 30);
        kids.push(h('div', {key:'form', className:'muse-edit-form', role:'group', 'aria-label':'Edit ' + name},
          field('what', 'What', h('input', {id: id('what'), type:'text', className:'muse-input', maxLength: 300, value: d.what, disabled: pending, ref: focusRef('edit:' + item.id),
            onChange: e => patchDraft({what: e.target.value})})),
          field('due', 'Due', h('input', {id: id('due'), type:'datetime-local', className:'muse-input', value: d.due, disabled: pending,
            'aria-describedby': item.repeat ? id('due') + '-hint' : undefined, onChange: e => patchDraft({due: e.target.value})}),
            item.repeat ? 'A new time moves only this occurrence; change the repeat too to start the series from it.' : ''),
          field('repeat', 'Repeat', h('select', {id: id('repeat'), className:'muse-select', value: d.repeat, disabled: pending,
            onChange: e => patchDraft({repeat: e.target.value})}, ...MUSE_REPEATS.map(([v, label]) => h('option', {key: v, value: v}, label)))),
          d.repeat === 'days' && field('every_days', 'Every how many days (2-30)', h('input', {id: id('every_days'), type:'number', min: 2, max: 30, step: 1,
            className:'muse-input', value: d.every_days, disabled: pending, 'aria-invalid': daysBad || undefined, onChange: e => patchDraft({every_days: e.target.value})})),
          field('prepare', 'Prepare', h('textarea', {id: id('prepare'), className:'muse-input', rows: 3, maxLength: 500, value: d.prepare, disabled: pending,
            'aria-describedby': id('prepare') + '-hint', onChange: e => patchDraft({prepare: e.target.value})}),
            'Your own instruction. When it is due, Muse prepares this with read-only access and sends the answer as the reminder. Leave empty for a plain reminder.'),
          field('output', 'Output', h('select', {id: id('output'), className:'muse-select', value: d.output, disabled: pending || !d.prepare.trim(),
            onChange: e => patchDraft({output: e.target.value})},
            h('option', {value:'answer'}, 'Short answer'), h('option', {value:'file'}, 'File'), h('option', {value:'draft'}, 'Draft to approve'))),
          h('div', {key:'save', className:'muse-item-actions'},
            button('Save', () => saveCommitment(item.id, body), pending || daysBad || !d.what.trim() || !Object.keys(body).length, 'primary', {'aria-label':'Save changes to ' + name}),
            button('Cancel', () => toggle({target: {open: false}}), pending, 'secondary', {'aria-label':'Cancel editing ' + name}))));
      }
      return h('details', {key:'edit', className:'muse-edit', open, onToggle: toggle}, ...kids);
    };
    const commitmentsCard = writes => {
      const c = commitments && commitments.identity === manageIdentity ? commitments : null;
      const canWrite = museCanWrite(writes, 'commitments');
      const loading = !c || c.status === 'loading';
      const pending = Boolean(c && c.pendingId);
      const busy = loading || Boolean(c && c.loadingMore) || pending;
      const kids = [h('h3', {key:'head', className:'muse-card-head'}, 'Commitments')];
      if (loading) {
        kids.push(h('p', {key:'load', role:'status', className:'muse-sub'}, 'Loading commitments…'));
      } else if (c.status === 'error') {
        kids.push(cardAlert('error', 'Could not load commitments.', c.error || 'The request failed.', () => loadCommitments(c.showAll)));
      } else {
        kids.push(h('div', {key:'fold', className:'muse-item-actions'},
          h('button', {type:'button', className:'muse-btn secondary', 'aria-expanded': c.showAll, disabled: pending || c.loadingMore,
            onClick: () => { if (!pending && !c.loadingMore) loadCommitments(!c.showAll); }}, c.showAll ? 'Hide finished' : 'Show finished')));
        if (c.actionError) kids.push(cardAlert('action', 'Could not update the commitment.', c.actionError,
          c.actionRetry ? () => (c.actionRetry.kind === 'forget' ? forgetCommitment(c.actionRetry.id)
            : c.actionRetry.kind === 'update' ? saveCommitment(c.actionRetry.id, c.actionRetry.body)
            : closeCommitment(c.actionRetry.id, c.actionRetry.state)) : null, pending));
        if (c.error) kids.push(cardAlert('more-error', 'Could not load more commitments.', c.error,
          c.retryCursor ? () => loadCommitments(c.showAll, c.retryCursor) : null, pending));
        if (c.items.length === 0) kids.push(h(React.Fragment, {key:'empty'}, c.showAll
          ? empty('No commitments yet', 'Commitments Muse catches from your messages appear here.')
          : empty('No open commitments', 'Commitments Muse catches from your messages appear here until they are done, dropped or expired.')));
        else kids.push(h('ul', {key:'list', className:'muse-list', 'aria-label':'Commitments'}, ...c.items.map(item => {
          const confirming = c.forgetConfirm === item.id;
          const dueText = item.due_at === null || item.due_at === undefined ? 'No due date' : 'Due ' + museTime(item.due_at, true);
          const meta = [item.kind, dueText, museRepeatText(item.repeat) || item.repeat_label].filter(Boolean).join(' · ');
          const prepare = typeof item.prepare === 'string' && item.prepare
            ? 'Prepare: ' + (item.prepare.length > 120 ? item.prepare.slice(0, 119) + '…' : item.prepare) : '';
          const rowKids = [
            h('div', {key:'head', className:'muse-item-head'},
              h('span', {className:'muse-item-main'},
                h('span', {className:'muse-row-title'}, item.what || '(untitled)'),
                h('span', {className:'muse-row-meta'}, meta),
                prepare && h('span', {className:'muse-row-meta'}, prepare)),
              h('span', {className:'muse-item-side'}, badge(item.state || 'open', item.state === 'done' ? 'ok' : ''))),
          ];
          if (canWrite) {
            if (confirming) {
              rowKids.push(h('div', {key:'confirm', className:'muse-confirm', role:'group', 'aria-label':'Confirm forgetting this commitment'},
                h('p', null, 'Forget scrubs this commitment and its reminder text from Muse and leaves a tombstone. Sent reminders stay in your chat.'),
                h('div', {className:'muse-confirm-actions'},
                  h('button', {type:'button', className:'muse-btn danger', disabled: pending, ref: focusRef('forget:' + item.id), onClick: () => forgetCommitment(item.id)}, 'Confirm forget'),
                  button('Cancel', () => setCommitments(prev => prev && prev.identity === manageIdentity ? {...prev, forgetConfirm: ''} : prev), pending, 'secondary', {'aria-label':'Cancel forgetting commitment'}))));
            } else {
              const actions = [];
              if (item.state === 'open') {
                actions.push(button('Done', () => closeCommitment(item.id, 'done'), pending, 'secondary', {'aria-label':'Done: ' + (item.what || '(untitled)')}));
                actions.push(button('Drop', () => closeCommitment(item.id, 'dropped'), pending, 'secondary', {'aria-label':'Drop: ' + (item.what || '(untitled)')}));
              }
              actions.push(button('Forget', () => setCommitments(prev => prev && prev.identity === manageIdentity ? {...prev, forgetConfirm: item.id, actionError: '', actionRetry: null} : prev), pending, 'secondary', {'aria-label':'Forget: ' + (item.what || '(untitled)')}));
              rowKids.push(h('div', {key:'actions', className:'muse-item-actions'}, ...actions));
              if (item.state === 'open') rowKids.push(commitmentEditor(c, item, pending));
            }
          }
          return h('li', {key: item.id}, h('div', {className:'muse-item'}, ...rowKids));
        })));
        if (c.next_cursor) kids.push(h('div', {key:'more', className:'muse-manage-actions'},
          button('Load more', () => loadCommitments(c.showAll, c.next_cursor), pending || c.loadingMore, 'secondary', {'aria-label':'Load more commitments'})));
      }
      return h('section', {className:'muse-card muse-panel', 'aria-label':'Commitments', 'aria-busy': busy ? true : undefined}, ...kids);
    };
    const loopsCard = writes => {
      const l = loops && loops.identity === manageIdentity ? loops : null;
      const loading = !l || l.status === 'loading';
      const pending = Boolean(l && l.pending);
      const patchLoops = change => setLoops(prev => prev && {...prev, ...change});
      const kids = [h('h3', {key:'head', className:'muse-card-head'}, 'Open loops')];
      if (loading) kids.push(h('p', {key:'load', role:'status', className:'muse-sub'}, 'Loading open loops…'));
      else if (l.status === 'error') kids.push(cardAlert('error', 'Could not load open loops.', l.error, () => loadLoops(l.showAll)));
      else {
        kids.push(h('div', {key:'fold', className:'muse-item-actions'},
          h('button', {type:'button', className:'muse-btn secondary', 'aria-expanded': l.showAll, disabled: pending, onClick: () => loadLoops(!l.showAll)}, l.showAll ? 'Hide closed' : 'Show closed')));
        if (l.actionError) kids.push(cardAlert('action', 'Could not update the open loop.', l.actionError, null, pending));
        if (l.items.length === 0) kids.push(h(React.Fragment, {key:'empty'}, empty('Nothing hanging', 'Things you are waiting on or want to get back to appear here.')));
        else kids.push(h('ul', {key:'list', className:'muse-list', 'aria-label':'Open loops'}, ...l.items.map(item => {
          const name = item.what || '(untitled)';
          const live = item.state === 'open' || item.state === 'snoozed';
          const meta = [String(item.kind || '').replace('_', ' '), item.counterparty,
            item.due_at && 'Due ' + museTime(item.due_at, true),
            item.state === 'snoozed' && 'Back ' + museTime(item.check_at, true)].filter(Boolean).join(' · ');
          const act = (label, onClick, style) => button(label, onClick, pending, style || 'secondary', {'aria-label': label + ': ' + name});
          const rowKids = [h('div', {key:'head', className:'muse-item-head'},
            h('span', {className:'muse-item-main'}, h('span', {className:'muse-row-title'}, name), h('span', {className:'muse-row-meta'}, meta)),
            h('span', {className:'muse-item-side'}, badge(item.state, item.state === 'resolved' ? 'ok' : '')))];
          if (museCanWrite(writes, 'loops')) {
            if (l.confirm === item.id) rowKids.push(h('div', {key:'confirm', className:'muse-confirm', role:'group', 'aria-label':'Confirm forgetting this open loop'},
              h('p', null, 'Forget scrubs this open loop and its reminder text from Muse and leaves a tombstone. Sent reminders stay in your chat.'),
              h('div', {className:'muse-confirm-actions'},
                h('button', {type:'button', className:'muse-btn danger', disabled: pending, ref: focusRef('loop:' + item.id), onClick: () => writeLoop(item.id, '/forget')}, 'Confirm forget'),
                button('Cancel', () => patchLoops({confirm: ''}), pending, 'secondary', {'aria-label':'Cancel forgetting open loop'}))));
            else if (l.editing === item.id) rowKids.push(h('div', {key:'edit', className:'muse-item-actions'},
              h('input', {type:'text', className:'muse-input', 'aria-label':'New wording for ' + name, maxLength: 300, value: l.draft, onChange: e => patchLoops({draft: e.target.value})}),
              button('Save', () => writeLoop(item.id, '', {what: l.draft}), pending || !l.draft.trim(), undefined, {'aria-label':'Save new wording for ' + name}),
              button('Cancel', () => patchLoops({editing: ''}), pending, undefined, {'aria-label':'Cancel editing ' + name})));
            else rowKids.push(h('div', {key:'actions', className:'muse-item-actions'},
              live && act('Done', () => writeLoop(item.id, '', {state: 'resolved'})),
              live && act('Snooze 1 week', () => writeLoop(item.id, '', {snooze_until: Math.floor(Date.now() / 1000) + 7 * 86400})),
              live && act('Edit', () => patchLoops({editing: item.id, draft: item.what || ''})),
              live && act('Drop', () => writeLoop(item.id, '', {state: 'dropped'})),
              !live && act('Reopen', () => writeLoop(item.id, '', {state: 'open'})),
              act('Forget', () => patchLoops({confirm: item.id, actionError: ''}))));
          }
          return h('li', {key: item.id}, h('div', {className:'muse-item'}, ...rowKids));
        })));
      }
      return h('section', {className:'muse-card muse-panel', 'aria-label':'Open loops', 'aria-busy': loading || pending ? true : undefined}, ...kids);
    };
    // Follow-ups (R14): the same rows and buttons as Commitments and Open loops; the verbs come from each row.
    const followupsCard = writes => {
      const f = followups && followups.identity === manageIdentity ? followups : null;
      const loading = !f || f.status === 'loading', pending = Boolean(f && f.pendingRef);
      const canWrite = museCanWrite(writes, 'followups'), now = Date.now() / 1000;
      const kids = [h('h3', {key:'head', className:'muse-card-head'}, 'Follow-ups')];
      if (loading) kids.push(h('p', {key:'load', role:'status', className:'muse-sub'}, 'Loading follow-ups…'));
      else if (f.status === 'error') kids.push(cardAlert('error', 'Could not load follow-ups.', f.error, () => loadFollowups()));
      else {
        if (f.actionError) kids.push(cardAlert('action', 'Could not update the follow-up.', f.actionError, null, pending));
        if (f.items.length === 0) kids.push(h(React.Fragment, {key:'empty'}, empty('Nothing waiting on you', 'Reminders, open loops, dates and other things that wait on you appear here, soonest first.')));
        else kids.push(h('ul', {key:'list', className:'muse-list', 'aria-label':'Follow-ups'}, ...f.items.map(item => {
          const name = item.title || '(untitled)', result = f.results[item.ref];
          const meta = [MUSE_FOLLOWUP_KINDS[item.kind] || String(item.kind || '').replace('_', ' '), museWhenText(item.when), item.repeat_label].filter(Boolean).join(' · ');
          const rowKids = [h('div', {key:'head', className:'muse-item-head'},
            h('span', {className:'muse-item-main'}, h('span', {className:'muse-row-title'}, name), h('span', {className:'muse-row-meta'}, meta)),
            h('span', {className:'muse-item-side'}, badge(result && result.state || item.state || 'open', result && result.verb === 'done' ? 'ok' : '')))];
          if (result) {
            const said = result.result && result.result !== 'applied' ? 'No change.'
              : result.verb === 'snooze' ? 'Snoozed' + (result.until ? ' until ' + museTime(result.until, true) : '') + '.'
              : result.verb === 'drop' ? 'Dropped.' : museFollowupLabel(item.kind, result.verb) + '.';
            rowKids.push(h('p', {key:'result', role:'status', className:'muse-row-meta'}, said));
            if (canWrite && result.undo_until > now) rowKids.push(h('div', {key:'undo', className:'muse-item-actions'},
              button('Undo', () => actFollowup(item, 'undo'), pending, 'secondary', {'aria-label':'Undo: ' + name})));
          } else if (canWrite && Array.isArray(item.verbs) && item.verbs.length) rowKids.push(h('div', {key:'actions', className:'muse-item-actions'},
            ...(item.track ? [button('Track as subscription', () => { setTrackNext(item.track); setGoalsView('calendar'); }, pending, 'primary', {key: 'track', 'aria-label': 'Track as subscription: ' + name})] : []),
            ...item.verbs.filter(v => v === 'done' || v === 'snooze' || v === 'drop').map(v => {
              const label = museFollowupLabel(item.kind, v);
              return button(label, () => actFollowup(item, v), pending, 'secondary', {key: v, 'aria-label': label + ': ' + name});
            })));
          return h('li', {key: item.ref}, h('div', {className:'muse-item'}, ...rowKids));
        })));
        if (f.next_cursor) kids.push(h('div', {key:'more', className:'muse-manage-actions'},
          button('Load more', () => loadFollowups(f.next_cursor), pending, 'secondary', {'aria-label':'Load more follow-ups'})));
      }
      return h('section', {className:'muse-card muse-panel', 'aria-label':'Follow-ups', 'aria-busy': loading || pending ? true : undefined}, ...kids);
    };
    // Calendar sub-tab (1.0.4): total, filters, spiral card, Upcoming, and one <dialog> for the day, item, Manage, form and import sheets.
    const calRef = name => calRefs.current[name] || (calRefs.current[name] = node => {
      calDom.current[name] = node;
      if (name === 'dlg' && node && !node.museWired) {
        node.museWired = true;
        node.addEventListener('close', () => setCalSheet(null));
        // Close on the backdrop only when the press began there too: a drag out of a field must not lose the form.
        node.addEventListener('pointerdown', e => { node.museDown = e.target === node; });
        node.addEventListener('click', e => { if (e.target === node && node.museDown) node.close(); node.museDown = false; });
      }
    });
    const calSvg = (paths, width) => icon(paths.map((p, i) => typeof p === 'string' ? h('path', {key: i, d: p}) : h(p[0], {key: i, ...p[1]})), {strokeWidth: width || 2});
    const calIcon = {
      bell: () => calSvg(['M4 11V7a4 4 0 018 0v4l1 1.5H3z', 'M6.5 14a1.6 1.6 0 003 0'], 1.6),
      gift: () => calSvg([['rect', {x: 2.5, y: 6, width: 11, height: 3, rx: .6}], 'M3.5 9v5h9V9M8 6v8M8 6c-1-2.5-4-2.8-4-1s3 1 4 1c1 0 4 .8 4-1s-3-1.5-4 1'], 1.6),
      flag: () => calSvg(['M4 14V2.5M4 3h7.5l-1.6 2.7L11.5 8.5H4'], 1.7),
      mail: () => calSvg([['rect', {x: 2, y: 3.5, width: 12, height: 9, rx: 1.5}], 'M2.5 4.5L8 9l5.5-4.5'], 1.8),
      check: () => calSvg(['M3.5 8.5l3 3 6-6.5'], 2.6),
      tick: () => calSvg(['M3 8.5l3 3 7-7']),
      prev: () => calSvg(['M10 3.5L5.5 8 10 12.5']),
      next: () => calSvg(['M6 3.5L10.5 8 6 12.5']),
      down: () => calSvg(['M4 6l4 4 4-4']),
      x: () => icon([h('path', {key: 0, d: 'M4 4l8 8M12 4l-8 8'})], {width: 16, height: 16}),
    };
    const calKindIcon = i => (i.kind === 'reminder' ? calIcon.bell : i.kind === 'date' ? calIcon.gift : calIcon.flag)();
    // A bundled logo (decorative; the row's label names the service) or a letter tile in the saved colour or a stable palette colour.
    const calTile = (name, logo, color, mail, file) => {
      const art = logo && calLogos && calLogos.icons[logo];
      if (art) {
        const L = museLum(art.hex);
        return h('span', {className: 'muse-cal-tile logo' + (mail ? ' mail' : ''), 'aria-hidden': 'true',
          style: {'--c': '#' + art.hex, color: mail ? (L < .03 ? 'var(--muse-fg)' : undefined) : L > .4 ? '#111' : '#fff'}},
          h('svg', {viewBox: '0 0 24 24', 'aria-hidden': 'true'}, h('path', {d: art.path})));
      }
      if (file && calImgs[file]) {  // decorative like the bundled ones; an image that fails to load drops to the letter tile
        return h('span', {className: 'muse-cal-tile pic' + (mail ? ' mail' : ''), 'aria-hidden': 'true'},
          h('img', {src: calImgs[file], alt: '', draggable: false, onError: () => setCalImgs(p => ({...p, [file]: false}))}));
      }
      const c = color || museCalColor(name);
      return h('span', {className: 'muse-cal-tile' + (mail ? ' mail' : ''), 'aria-hidden': 'true', style: {'--c': c, color: !mail && museLum(c) > .4 ? '#2a1d00' : undefined}},
        (String(name || '?').trim()[0] || '?').toUpperCase());
    };
    const calIc = i => h('span', {className: 'muse-cal-ic'}, i.kind === 'subscription' || i.kind === 'renewal'
      ? [h('span', {key: 't'}, calTile(i.title, i.logo, i.color, i.kind === 'renewal', i.logo_file)), i.kind === 'renewal' && h('span', {key: 'm', className: 'muse-cal-mail'}, calIcon.mail())]
      : h('span', {className: 'muse-cal-round' + (i.overdue ? ' over' : '')}, calKindIcon(i)));
    // The spend card: the monthly equivalent, the next 30 days of renewals with their sum, and price changes a mail showed (answered from the notice).
    const calSpendCard = () => {
      const sp = calSpend && calSpend.identity === manageIdentity ? calSpend.data : null, today = cal && cal.data && cal.data.today;
      const items = sp && sp.next.items || [], changes = sp && sp.price_changes || [], total = sp && sp.monthly_equivalent && sp.monthly_equivalent[0];
      if (!sp || !today || !(items.length || changes.length || total && total.minor)) return null;
      const more = t => t.slice(1).filter(x => x.minor > 0).map(x => ' + ' + museMoney(x.text)).join('');
      const shown = items.slice(0, 5), hidden = items.length - shown.length, days = sp.days || 30;
      return h('section', {className: 'muse-cal-spend', 'aria-labelledby': 'muse-cal-spend-h'},
        h('div', {className: 'muse-cal-sec', style: {marginTop: 0}}, h('h3', {id: 'muse-cal-spend-h'}, 'Subscription spend'),
          total && h('span', {className: 'muse-cal-v'}, museMoney(total.text) + more(sp.monthly_equivalent) + ' a month')),
        h('div', {className: 'muse-cal-sec'}, h('h4', null, 'Next ' + days + ' days'),
          items.length > 0 && h('span', {className: 'muse-cal-v soft'}, museMoney(sp.next.totals[0].text) + more(sp.next.totals))),
        items.length ? h('ul', {className: 'muse-cal-list', 'aria-label': 'Renewals in the next ' + days + ' days'}, ...shown.map(i =>
          h('li', {key: i.id, className: 'muse-cal-spend-row'}, h('span', {className: 'muse-cal-ic'}, calTile(i.name, i.logo, null, false, i.logo_file)),
            h('span', {style: {minWidth: 0}}, h('span', {className: 'muse-cal-t'}, i.name), h('span', {className: 'muse-cal-s'}, museCalWords(i.date, today))),
            h('span', {className: 'muse-cal-v'}, museMoney(i.price)))))
          : h('p', {className: 'muse-sub'}, 'No renewals in the next ' + days + ' days.'),
        hidden > 0 && h('p', {className: 'muse-sub'}, '+' + hidden + ' more'),
        changes.length > 0 && h('div', {className: 'muse-cal-sec'}, h('h4', null, 'Price changes')),
        changes.length > 0 && h('ul', {className: 'muse-cal-list', 'aria-label': 'Price changes'}, ...changes.map(c => h('li', {key: c.ref, className: 'muse-cal-spend-row change'},
          h('span', {style: {minWidth: 0, gridColumn: '1 / -1'}}, h('span', {className: 'muse-cal-t'}, c.name),
            h('span', {className: 'muse-cal-s'}, 'The email says ' + museMoney(c.email) + '; you track ' + museMoney(c.tracked) + '. Answer on the notice.'))))));
    };
    const calOpen = s => { if (cal && cal.stage) return; setCalAct(p => ({...p, error: '', confirm: ''})); setCalSheet(s); };
    const calSubsLive = () => calSubs && calSubs.identity === manageIdentity ? calSubs : null;
    const openSub = (id, back, prefill) => { if (id && !(calSubsLive() && calSubsLive().status === 'ready')) loadSubs(); calOpen({kind: 'form', id: id || '', prefill, back: back || null, form: null}); };
    // A Follow-ups row found in mail: its Track button moves to the Calendar and opens the same form once the month is loaded.
    React.useEffect(() => {
      if (trackNext && goalsView === 'calendar' && calLive() && calLive().status === 'ready') { setTrackNext(null); openSub('', null, trackNext); }
    }, [trackNext, goalsView, cal]);
    const openItem = (i, back) => {
      if (i.kind === 'subscription') return openSub(i.ref, back);
      const r = calAct.results[i.ref];  // a result without a live Undo is only for the sheet that made it
      if (r && !(r.undo_until * 1000 > Date.now())) setCalAct(p => { const results = {...p.results}; delete results[i.ref]; return {...p, results}; });
      calOpen({kind: 'item', id: i.id, item: i, back: back || null, evidence: ''});
    };
    const openManage = () => { loadSubs(); calOpen({kind: 'manage', id: 'manage', q: '', status: 'all'}); };
    const calRow = (i, today, back) => {
      const [side, tone] = museCalSide(i);
      return h('li', {key: i.id}, h('button', {type: 'button', className: 'muse-cal-it', onClick: () => openItem(i, back)}, calIc(i),
        h('span', {style: {minWidth: 0}}, h('span', {className: 'muse-cal-t'}, i.title),
          h('span', {className: 'muse-cal-s'}, museCalWords(i.date, today) + (i.kind === 'renewal' ? ' · found in email' : i.kind === 'subscription' && i.paid ? ' · renewed' : ''))),
        h('span', {className: 'muse-cal-v' + (tone ? ' ' + tone : '')}, side)));
    };
    const calCell = (cell, byDay, today) => {
      const num = h('span', {key: 'n', className: 'muse-cal-num'}, cell.day);
      if (cell.out) return h('div', {key: cell.iso, className: 'muse-cal-cell out', role: 'gridcell'}, h('span', {className: 'muse-cal-box'}, num));
      const isToday = cell.iso === today, items = byDay[cell.iso] || [], cls = 'muse-cal-cell' + (isToday ? ' muse-cal-today' : '');
      if (!items.length) return h('div', {key: cell.iso, className: cls, role: 'gridcell', 'aria-current': isToday ? 'date' : undefined}, h('span', {className: 'muse-cal-box'}, num));
      const f = items[0], more = items.length - 1;
      const box = f.kind === 'subscription' || f.kind === 'renewal' ? [h('span', {key: 't'}, calTile(f.title, f.logo, f.color, f.kind === 'renewal', f.logo_file)),
        h('span', {key: 'b', className: 'muse-cal-badge'}, cell.day),
        f.kind === 'subscription' && f.paid && h('span', {key: 'c', className: 'muse-cal-check'}, calIcon.check()),
        f.kind === 'renewal' && !more && h('span', {key: 'm', className: 'muse-cal-mail', title: 'Found in email'}, calIcon.mail())]
        : [num, h('span', {key: 'k', className: 'muse-cal-mark' + (f.overdue ? ' over' : '')}, calKindIcon(f))];
      if (more) box.push(h('span', {key: 'more', className: 'muse-cal-more'}, '+' + more));
      const d = museCalDay(cell.iso);
      const label = MUSE_WEEKDAYS[(d.getUTCDay() + 6) % 7] + ', ' + MUSE_CAL_MONTHS[d.getUTCMonth()] + ' ' + cell.day + (isToday ? ' (today)' : '') + ': ' + museCalLabel(f) + (more ? ', and ' + more + ' more' : '');
      return h('div', {key: cell.iso, role: 'gridcell'}, h('button', {type: 'button', className: cls, style: {width: '100%', height: '100%'}, 'aria-label': label,
        'aria-current': isToday ? 'date' : undefined, onClick: () => more ? calOpen({kind: 'day', id: cell.iso}) : openItem(f)}, h('span', {className: 'muse-cal-box'}, ...box)));
    };
    const calDayItems = (data, iso) => museCalShown(data.items, calUi.filter).filter(i => i.date === iso).sort((a, b) => MUSE_CAL_RANK[a.kind] - MUSE_CAL_RANK[b.kind]);
    const calPage = data => {
      const [y, m] = data.month.split('-').map(Number), byDay = {};
      for (const cell of museCalWeeks(data.month).flat()) if (!cell.out) byDay[cell.iso] = calDayItems(data, cell.iso);
      return h('div', {key: data.month, className: 'muse-cal-page'},
        h('div', {className: 'muse-cal-head muse-cal-fr'}, h('div', {className: 'muse-cal-title'}, h('h2', {className: 'muse-cal-month', 'aria-live': 'polite'}, MUSE_CAL_MONTHS[m - 1] + ' ', h('span', null, y)),
          !data.current && button('Today', () => goMonth(data.month < data.today.slice(0, 7) ? 1 : -1, data.today.slice(0, 7)), false, 'text', {'aria-label': 'Go to this month'})),
          h('div', {className: 'muse-cal-nav'}, h('button', {type: 'button', 'aria-label': 'Previous month', onClick: () => goMonth(-1)}, calIcon.prev()),
            h('button', {type: 'button', 'aria-label': 'Next month', onClick: () => goMonth(1)}, calIcon.next()))),
        h('div', {role: 'grid', 'aria-label': MUSE_CAL_MONTHS[m - 1] + ' ' + y},
          h('div', {className: 'muse-cal-wd muse-cal-fr', role: 'row'}, ...MUSE_WEEKDAYS.map(w => h('span', {key: w, role: 'columnheader', 'aria-label': w}, w.slice(0, 3)))),
          ...museCalWeeks(data.month).map((week, r) => h('div', {key: r, className: 'muse-cal-row muse-cal-fr', role: 'row'}, ...week.map(cell => calCell(cell, byDay, data.today))))));
    };
    const calList = data => {
      const items = museCalUpcoming(data, calUi.filter, calUi.sort), name = MUSE_CAL_MONTHS[Number(data.month.slice(5)) - 1];
      return h('div', {key: data.month}, items.length ? h('ul', {className: 'muse-cal-list', 'aria-label': 'Upcoming items'}, ...items.map(i => calRow(i, data.today)))
        : h('div', {className: 'muse-empty'}, h('strong', null, data.empty ? 'Nothing here yet' : 'Nothing coming up'),
          data.empty ? 'Subscriptions, reminders, goal deadlines and birthdays appear here.' : 'Nothing ' + (calUi.filter === 'all' ? '' : 'of this kind ') + 'in ' + name + '.'));
    };
    const calRings = () => h('div', {className: 'muse-cal-rings', 'aria-hidden': 'true'},
      h('svg', {width: 0, height: 0, style: {position: 'absolute'}}, h('defs', null, h('linearGradient', {id: 'muse-cal-ring', x1: 0, x2: 1, y1: 0, y2: 0},
        ...[[0, '#8d929b'], [.35, '#f7f8fa'], [.7, '#cdd0d6'], [1, '#979ca5']].map(([o, c]) => h('stop', {key: o, offset: o, stopColor: c}))))),
      ...Array.from({length: 12}, (_, i) => h('svg', {key: i, viewBox: '0 0 9 26'}, h('ellipse', {cx: 4.5, cy: 20.6, rx: 2.7, ry: 2.1, fill: 'var(--cal-hole)'}),
        h('rect', {x: 1.6, y: 1, width: 5.8, height: 20, rx: 2.9, fill: 'url(#muse-cal-ring)', stroke: 'var(--cal-ring-edge)', strokeWidth: .8}))));
    const calResult = (res, kind) => !res ? '' : res.result === 'unchanged' ? 'No change.'
      : res.verb === 'snooze' ? 'Snoozed' + (res.until ? ' until ' + museTime(res.until, true) : '') + '.'
      : res.verb === 'drop' ? (kind === 'date' ? 'Removed.' : 'Dropped.') : res.verb === 'cancel' ? 'Goal cancelled.' : res.verb === 'goal_done' ? 'Goal marked done.'
      : res.verb === 'paused' ? 'Paused.' : res.verb === 'cancelled' ? 'Cancelled.' : 'Done.';
    const calItemSheet = (s, canWrite) => {
      const i = s.item, today = cal.data.today, words = museCalWords(i.date, today), res = calAct.results[i.ref], pending = calAct.pending;
      const can = verb => canWrite && (i.actions || []).includes(verb), act = (label, onClick, variant, extra) => button(label, onClick, pending, variant || 'secondary', {key: label, ...extra});
      const follow = verb => calWrite(i.ref, '/followups/' + encodeURIComponent(i.ref), {verb}, verb === 'undo' ? null : {verb}).then(v => { if (v && verb === 'undo') setCalSheet(s.back); });
      const goal = verb => calWrite(i.ref, '/goals/' + encodeURIComponent(i.ref) + '/' + verb, verb === 'done' ? {evidence: s.evidence.trim()} : undefined,
        verb === 'reopen' ? null : {verb: verb === 'done' ? 'goal_done' : verb}).then(v => { if (v && verb === 'reopen') setCalSheet(s.back); });
      const confirm = calAct.confirm, ask = key => setCalAct(p => ({...p, confirm: key, error: ''}));
      let dl = [], acts = [], note = '';
      if (i.kind === 'reminder') {
        dl = [['When', words + (i.time ? ' · ' + i.time : '')], ['From', i.series ? 'Commitments, repeating' : 'Commitments']];
        acts = ['drop', 'snooze', 'done'].filter(can).map(v => act(museFollowupLabel('commitment', v), () => follow(v), v === 'done' ? 'primary' : 'secondary'));
      } else if (i.kind === 'renewal') {
        dl = [[i.says || 'Renews', words], ['Amount', 'Not stored (Muse never keeps amounts from email)']];
        acts = [can('drop') && act('Drop', () => follow('drop')), can('done') && act('Done', () => follow('done')),
          can('track') && act('Track as subscription', () => openSub('', s, i.track), 'primary')];
      } else if (i.kind === 'goal') {
        dl = [['Deadline', [words, i.overdue && h('strong', {key: 'o', style: {color: 'var(--cal-red)'}}, ' · Overdue')]], ['Status', i.state === 'waiting' ? 'Waiting' : 'Active']];
        acts = [can('done') && act('Mark done', () => ask('done:' + i.ref)), can('cancel') && act('Cancel goal', () => ask('cancel:' + i.ref)),
          act('Open goal', () => { setCalSheet(null); setGoalsView('goals'); open({id: i.ref}); }, 'primary')];
      } else {
        dl = [['Date', words + ' · every year'], ['Kind', museCalSide(i)[0]]];
        acts = [can('drop') && act('Remove', () => ask('drop:' + i.ref))];
      }
      if (res && !(res.undo_until * 1000 <= Date.now())) {  // once the Undo window ends the item's own actions come back
        const undo = canWrite && res.undo_until * 1000 > Date.now();
        acts = [h('span', {key: 'said', role: 'status', className: 'muse-sub', style: {margin: '0 auto 0 0'}}, calResult(res, i.kind)),
          undo && act('Undo', () => i.kind === 'goal' ? goal('reopen') : follow('undo'), 'secondary', {'aria-label': 'Undo: ' + i.title})];
      } else if (confirm === 'drop:' + i.ref) {
        note = h('div', {className: 'muse-confirm', role: 'group', 'aria-label': 'Confirm removing this date'}, h('p', null, 'Remove this date? Muse stops reminding you about it.'),
          h('div', {className: 'muse-confirm-actions'}, button('Remove', () => follow('drop'), pending, 'danger'), button('Keep date', () => ask(''), pending)));
        acts = [];
      } else if (confirm === 'cancel:' + i.ref) {
        note = h('div', {className: 'muse-confirm', role: 'group', 'aria-label': 'Confirm cancelling this goal'}, h('p', null, 'Cancel this goal? Muse stops checking it, withdraws its unsent questions and stops its watches.'),
          h('div', {className: 'muse-confirm-actions'}, button('Cancel goal', () => goal('cancel'), pending, 'danger'), button('Keep goal', () => ask(''), pending)));
        acts = [];
      } else if (confirm === 'done:' + i.ref) {
        note = h('div', {className: 'muse-confirm', role: 'group', 'aria-label': 'Mark this goal done'},
          h('div', {className: 'muse-field'}, h('label', {htmlFor: 'muse-cal-evidence'}, "What shows it's done?"),
            h('input', {id: 'muse-cal-evidence', type: 'text', className: 'muse-input', maxLength: 500, value: s.evidence, style: {width: '100%'},
              placeholder: 'A link, file, commit or one thing anyone can check', onChange: e => { const v = e.target.value; setCalSheet(x => x && {...x, evidence: v}); }})),
          h('div', {className: 'muse-confirm-actions', style: {marginTop: 8}}, button('Mark done', () => goal('done'), pending || !s.evidence.trim(), 'primary'), button('Keep open', () => ask(''), pending)));
        acts = [];
      }
      return [h('div', {key: 'head', className: 'muse-cal-subrow', style: {paddingTop: 4}}, calIc(i),
          h('span', {style: {minWidth: 0}}, h('span', {className: 'muse-cal-t'}, i.title), h('span', {className: 'muse-cal-s'}, words))),
        h('dl', {key: 'dl', className: 'muse-cal-dl'}, ...dl.flatMap(([t, v]) => [h('dt', {key: t + ':t'}, t), h('dd', {key: t + ':d'}, v)])),
        note && h(React.Fragment, {key: 'note'}, note),
        h('div', {key: 'acts', className: 'muse-cal-actions'}, ...acts.filter(Boolean))];
    };
    const calForm = (s, canWrite) => {
      const subs = calSubsLive(), row = s.id ? subs && subs.items.find(r => r.id === s.id) : null;
      if (s.id && !row) return [subs && subs.status === 'error' ? cardAlert('subs', 'Could not load your subscriptions.', subs.error, loadSubs)
        : subs && subs.status === 'ready' ? h('div', {key: 'gone'}, empty('This subscription is gone', 'It was forgotten or changed elsewhere.')) : h('p', {key: 'load', role: 'status', className: 'muse-sub'}, 'Loading subscription…')];
      const prefs = settings && settings.identity === manageIdentity && settings.data && settings.data.preferences, mine = prefs && prefs.values && prefs.values.subscription_currency;
      const base = museSubForm(row, s.prefill, mine || (cal.data.totals[0] && cal.data.totals[0].currency)), f = s.form || base, set = (k, v) => setCalSheet(x => x && {...x, form: {...(x.form || base), [k]: v}});
      const field = (id, label, control, full) => h('div', {key: id, className: 'muse-field' + (full ? ' full' : '')}, h('label', {className: 'muse-for', htmlFor: id}, label), control);
      const input = (id, k, extra) => h('input', {id, className: 'muse-input', value: f[k], onChange: e => set(k, e.target.value), disabled: !canWrite, ...extra});
      const save = async () => {
        const body = museSubBody(f, row ? base : null);
        if (row && !Object.keys(body).length) return setCalSheet(s.back);
        if (await calWrite('form', row ? '/subscriptions/' + encodeURIComponent(row.id) + '/update' : '/subscriptions', body, null)) { loadSubs(); setCalSheet(s.back); }
      };
      const picks = !row && calLogos && Array.isArray(calLogos.picks) && h('div', {key: 'picks', className: 'muse-field full'},
        h('span', {className: 'muse-for', id: 'muse-cal-picks'}, 'Quick picks (fill the name and category)'),
        h('div', {className: 'muse-cal-picks', role: 'group', 'aria-labelledby': 'muse-cal-picks'},
          ...calLogos.picks.map(p => h('button', {key: p.name, type: 'button', onClick: () => setCalSheet(x => x && {...x, form: {...(x.form || base), name: p.name, category: p.category || ''}})},
            h('span', {className: 'muse-cal-ic', 'aria-hidden': 'true'}, calTile(p.name, p.slug)), p.name)),
          h('button', {type: 'button', style: {paddingLeft: 12}, onClick: () => setCalSheet(x => x && {...x, form: {...(x.form || base), name: '', category: ''}})}, 'Custom')));
      const currencies = [...new Set([f.currency, mine, ...MUSE_CURRENCIES].filter(Boolean))];
      return [s.prefill && h('p', {key: 'mail', className: 'muse-cal-note', style: {margin: '0 0 4px'}}, s.prefill.interval_unit
          ? 'Found in email: check the name, cycle and date' + (s.prefill.amount ? ' and the price, which is only what the mail showed' : ', and type the amount') + ', then save.'
          : 'Found in email: only the name and date are filled in. Type the amount, cycle and currency to track it.'),
        h('form', {key: 'form', className: 'muse-cal-form', onSubmit: e => { e.preventDefault(); save(); }}, picks,
          field('muse-sub-name', 'Name', input('muse-sub-name', 'name', {required: true, maxLength: 80}), true),
          h('div', {key: 'amount', className: 'muse-field'}, h('label', {className: 'muse-for', htmlFor: 'muse-sub-amount'}, 'Amount'),
            h('span', {className: 'muse-cal-pair'}, input('muse-sub-amount', 'amount', {inputMode: 'decimal', placeholder: '0.00', required: true}),
              h('select', {className: 'muse-select', 'aria-label': 'Currency', value: f.currency, disabled: !canWrite, onChange: e => set('currency', e.target.value)}, ...currencies.map(c => h('option', {key: c, value: c}, c))))),
          h('div', {key: 'every', className: 'muse-field'}, h('label', {className: 'muse-for', htmlFor: 'muse-sub-every'}, 'Every'),
            h('span', {className: 'muse-cal-pair', style: {gridTemplateColumns: '5rem minmax(0,1fr)'}}, input('muse-sub-every', 'count', {type: 'number', min: 1, max: 60, inputMode: 'numeric'}),
              h('select', {className: 'muse-select', 'aria-label': 'Unit', value: f.unit, disabled: !canWrite, onChange: e => set('unit', e.target.value)}, ...['week', 'month', 'year'].map(u => h('option', {key: u, value: u}, u))))),
          field('muse-sub-next', 'Next renewal', input('muse-sub-next', 'next', {type: 'date', required: !row})),
          field('muse-sub-heads', 'Remind me (days before)', input('muse-sub-heads', 'heads', {type: 'number', min: 0, max: 30, inputMode: 'numeric'})),
          field('muse-sub-category', 'Category', input('muse-sub-category', 'category', {maxLength: 40})),
          field('muse-sub-payment', 'Payment label (no card numbers)', input('muse-sub-payment', 'payment', {maxLength: 40, placeholder: 'Visa'})),
          h('fieldset', {key: 'colour', className: 'muse-field full', style: {border: 0, padding: 0, margin: 0}}, h('legend', {className: 'muse-for'}, 'Tile colour (used when there is no logo)'),
            h('div', {className: 'muse-cal-sw'}, ...MUSE_CAL_PALETTE.map(([name, hex]) => h('label', {key: name, style: {'--c': hex}, title: name},
              h('input', {type: 'radio', name: 'muse-sub-color', value: hex, checked: f.color === hex, 'aria-label': name, disabled: !canWrite, onChange: () => set('color', hex)}), h('span', null))))),
          h('div', {key: 'acts', className: 'muse-cal-actions full', style: {marginTop: 4}}, button('Cancel', () => setCalSheet(s.back), calAct.pending),
            canWrite && h('button', {type: 'submit', className: 'muse-btn primary', disabled: calAct.pending}, row ? 'Save' : 'Add subscription'))),
        h('p', {key: 'note', className: 'muse-cal-note'}, 'Muse reminds you before renewals. It never pays, cancels or changes a plan, and never stores card numbers.')];
    };
    const calManage = (s, canWrite, writes) => {
      const subs = calSubsLive(), pending = calAct.pending;
      if (!subs || subs.status === 'loading') return [h('p', {key: 'load', role: 'status', className: 'muse-sub'}, 'Loading subscriptions…')];
      if (subs.status === 'error') return [cardAlert('subs', 'Could not load your subscriptions.', subs.error, loadSubs)];
      const sum = subs.summary, rows = subs.items, today = sum ? sum.today : cal.data.today;
      const sc = settings && settings.identity === manageIdentity && settings.status === 'ready' ? settings : null;
      const on = sc && sc.data.preferences && sc.data.preferences.values ? sc.data.preferences.values.subscriptions : undefined;
      const kids = [];
      if (typeof on === 'boolean' && museCanWrite(writes, 'subscriptions')) kids.push(h('div', {key: 'switch', className: 'muse-toggle-row', style: {borderTop: 0}},
        h('label', {className: 'muse-toggle'}, h('span', {className: 'muse-set-label'}, 'Remind me before renewals'),
          h('span', {id: 'muse-cal-remind-desc', className: 'muse-sub', style: {margin: 0}}, '7 days (or the days you set) and 1 day before. Muse never pays, cancels or changes a plan.'),
          h('input', {type: 'checkbox', role: 'switch', checked: on, disabled: sc.saving, 'aria-describedby': 'muse-cal-remind-desc', onChange: e => saveSettings({subscriptions: e.target.checked})})),
        sc.saveError && cardAlert('switch-error', 'Could not save the switch.', sc.saveError, null, false)));
      if (sum) {
        const next = sum.next_renewal, nextRow = next && rows.find(r => r.id === next.id);
        kids.push(h('div', {key: 'stats', className: 'muse-cal-stats'},
          ...[[sum.monthly_equivalent.map(l => museMoney(l.text)).join(' + '), 'Monthly equivalent'],
            [next ? next.name + (nextRow ? ' · ' + museMoney(nextRow.price) : '') : '—', 'Next renewal' + (next ? ' · ' + museCalWords(next.date, today) : '')],
            [String(sum.active), 'Active']].map(([b, t]) => h('div', {key: t, className: 'muse-cal-stat'}, h('b', null, b), h('span', null, t)))));
        const months = sum.next_12_months || [], cur = months[0] && months[0].totals[0] ? months[0].totals[0].currency : '';
        const line = m => m.totals.find(t => t.currency === cur) || {minor: 0, text: ''}, vals = months.map(m => line(m).minor), top = Math.max(0, ...vals);
        const at = v => museMoney(line(months[vals.indexOf(v)]).text), monthName = m => MUSE_CAL_MONTHS[Number(m.month.slice(5)) - 1];
        if (months.length) kids.push(h('div', {key: 'chart', className: 'muse-cal-chart', role: 'img',
          'aria-label': 'Next 12 months in ' + cur + ', ' + monthName(months[0]) + ' to ' + monthName(months[months.length - 1]) + ': from ' + at(Math.min(...vals)) + ' to ' + at(top) + ' a month'},
          h('div', {className: 'muse-cal-sec', style: {marginTop: 4}}, h('h3', null, 'Next 12 months'), h('span', {className: 'muse-sub', style: {margin: 0}}, top ? cur + ' · up to ' + at(top) + ' a month' : 'Nothing due')),
          h('div', {className: 'muse-cal-bars'}, ...vals.map((v, k) => h('span', {key: k, className: k === 0 ? 'now' : undefined, style: {height: v / Math.max(1, top) * 100 + '%'}}))),
          h('div', {className: 'muse-cal-axis', 'aria-hidden': 'true'}, ...months.map(m => h('span', {key: m.month}, monthName(m)[0])))));
      }
      kids.push(h('div', {key: 'sec', className: 'muse-cal-sec'}, h('h3', null, 'All subscriptions'), canWrite && button('Add subscription', () => openSub('', s), false, 'primary')));
      kids.push(h('div', {key: 'tools', className: 'muse-cal-tools'},
        h('label', {className: 'muse-search'}, icon([h('circle', {key: 'c', cx: 7, cy: 7, r: 4.5}), h('path', {key: 'p', d: 'M10.5 10.5L14 14'})]),
          h('input', {className: 'muse-input', type: 'search', 'aria-label': 'Search subscriptions', placeholder: 'Search by name', value: s.q, onChange: e => { const q = e.target.value; setCalSheet(x => x && {...x, q}); }})),
        seg('Status', [['all', 'All'], ['active', 'Active'], ['paused', 'Paused'], ['cancelled', 'Cancelled']], s.status, v => setCalSheet(x => x && {...x, status: v}))));
      const q = s.q.trim().toLowerCase(), shown = rows.filter(r => (s.status === 'all' || r.state === s.status) && r.name.toLowerCase().includes(q));
      const state = (r, to) => calWrite(r.id, '/subscriptions/' + encodeURIComponent(r.id) + '/state', {state: to}, to === 'active' ? null : {verb: to}).then(v => { if (v) loadSubs(); });
      const sub = (t, onClick, r, variant) => button(t, onClick, pending, variant || 'secondary', {key: t, 'aria-label': t + ' ' + r.name});
      if (!rows.length) kids.push(h('div', {key: 'none'}, empty('No subscriptions yet', 'Add one here, import a CSV, or tell Muse in chat ("Netflix, $17.99 a month, next on the 28th").')));
      else kids.push(h('ul', {key: 'list', className: 'muse-list', 'aria-label': 'Subscriptions'}, ...shown.map(r => {
        const res = calAct.results[r.id];
        const tail = res ? h('div', {className: 'muse-item-actions'}, h('span', {role: 'status', className: 'muse-sub', style: {margin: 0}}, calResult(res)),
            canWrite && sub('Undo', () => state(r, 'active'), r))
          : calAct.confirm === 'forget:' + r.id ? h('div', {className: 'muse-confirm', role: 'group', 'aria-label': 'Confirm forgetting'},
            h('p', null, 'Forget this subscription? Muse deletes it and its reminders. This cannot be undone.'),
            h('div', {className: 'muse-confirm-actions'}, button('Forget', () => calWrite(r.id, '/subscriptions/' + encodeURIComponent(r.id) + '/forget', undefined, null).then(v => { if (v) loadSubs(); }), pending, 'danger'),
              button('Keep it', () => setCalAct(p => ({...p, confirm: ''})), pending)))
          : canWrite && h('div', {className: 'muse-item-actions'}, ...(r.state === 'active' ? [sub('Pause', () => state(r, 'paused'), r), sub('Cancel', () => state(r, 'cancelled'), r)] : [sub('Reactivate', () => state(r, 'active'), r)]),
            sub('Edit', () => openSub(r.id, s), r), sub('Forget', () => setCalAct(p => ({...p, confirm: 'forget:' + r.id, error: ''})), r));
        return h('li', {key: r.id}, h('div', {className: 'muse-cal-subrow'}, h('span', {className: 'muse-cal-ic'}, calTile(r.name, r.logo, r.color, false, r.logo_file)),
          h('span', {style: {minWidth: 0}}, h('span', {className: 'muse-cal-t'}, r.name),
            h('span', {className: 'muse-cal-s'}, museMoney(r.price) + ' ' + museEvery(r.interval_count, r.interval_unit) + ' · ' +
              (r.state === 'active' && r.next ? 'renews ' + museCalShort(r.next, today) + (r.next === today ? ' (today)' : '') : 'not renewing'))),
          r.state !== 'active' ? badge(r.state === 'paused' ? 'Paused' : 'Cancelled', r.state === 'cancelled' ? 'danger' : '') : h('span', null)), tail);
      })));
      kids.push(h('div', {key: 'foot', className: 'muse-cal-foot'}, canWrite && button('Import CSV', () => calOpen({kind: 'import', id: 'import', back: s}), pending),
        download ? button('Export CSV', calExport, pending || !rows.length) : h('span', {className: 'muse-sub', style: {margin: 0}}, 'Export CSV is on the Hermes Dashboard.')));
      return kids;
    };
    const calImportSheet = s => {
      const r = s.result, pending = calAct.pending, said = {ok: r && r.confirmed ? 'added' : 'will be added', existing: 'already tracked', error: 'not imported'};
      return [h('p', {key: 'text', className: 'muse-sub'}, 'A CSV file with the columns name, amount, interval_count, interval_unit and next_date (Export CSV writes every column). Muse shows what it would add before anything is saved.'),
        h('div', {key: 'file', className: 'muse-field'}, h('label', {className: 'muse-for', htmlFor: 'muse-cal-csv'}, 'CSV file'),
          h('input', {id: 'muse-cal-csv', type: 'file', accept: '.csv,text/csv', className: 'muse-input', disabled: pending,
            onChange: e => { const file = e.target.files && e.target.files[0]; if (file) file.text().then(csv => calImport(csv, false), err => setCalAct(p => ({...p, error: museErrorText(err)}))); }})),
        r && h('p', {key: 'counts', role: 'status', className: 'muse-sub'}, (r.confirmed ? 'Imported: ' : 'Preview: ') + r.counts.ok + ' ' + said.ok + ', ' + r.counts.existing + ' already tracked, ' + r.counts.error + ' with errors.'),
        r && r.rows.length > 0 && h('ul', {key: 'rows', className: 'muse-list', 'aria-label': 'Import preview'}, ...r.rows.map(x => h('li', {key: x.line, className: 'muse-cal-subrow', style: {display: 'block'}},
          'Line ' + x.line + ': ' + (x.name || '(no name)') + ' · ' + said[x.status] + (x.status === 'error' ? ' (' + x.field + ': ' + x.error + ')' : '')))),
        h('div', {key: 'acts', className: 'muse-cal-actions'}, button(r && r.confirmed ? 'Done' : 'Cancel', () => setCalSheet(s.back), pending),
          r && !r.confirmed && r.counts.ok > 0 && button('Import ' + r.counts.ok, () => calImport(s.csv, true), pending, 'primary'))];
    };
    const calendarCard = writes => {
      const c = calLive(), canWrite = museCanWrite(writes, 'calendar');
      if (!c || c.status === 'loading') return h('section', {className: 'muse-cal', 'aria-label': 'Calendar'}, h('p', {role: 'status', className: 'muse-sub'}, 'Loading calendar…'));
      if (c.status === 'error') return h('section', {className: 'muse-cal', 'aria-label': 'Calendar'}, cardAlert('error', 'Could not load the calendar.', c.error, () => loadCal(null)));
      const data = c.data, st = c.stage, hero = st && st.phase < 1 ? st.old : data, words = st && st.phase < 2 ? st.old : data;
      const amount = d => museMoney(d.totals[0] ? d.totals[0].text : ''), extra = d => d.totals.slice(1).filter(t => t.minor > 0).map(t => '+ ' + museMoney(t.text)).join('  ');
      const pad = st && st.phase >= 1 ? Math.max(amount(st.old).length, amount(data).length) : 0;
      const list = st && st.phase === 3 ? h('div', null, ...(st.dir > 0 ? [calList(st.old), calList(data)] : [calList(data), calList(st.old)])) : calList(st && st.phase < 3 ? st.old : data);
      const sortLabel = MUSE_CAL_SORTS.find(x => x[0] === calUi.sort)[1], closeMenu = () => { setCalUi(u => ({...u, menu: false})); if (calDom.current.sort) calDom.current.sort.focus(); };
      const s = calSheet, wide = s && ['manage', 'form', 'import'].includes(s.kind);
      const title = !s ? '' : s.kind === 'day' ? museCalWords(s.id, data.today) : s.kind === 'manage' ? 'Subscriptions' : s.kind === 'import' ? 'Import subscriptions'
        : s.kind === 'form' ? (s.id ? 'Edit subscription' : s.prefill ? 'Track as subscription' : 'Add subscription')
        : {reminder: 'Reminder', renewal: 'Renewal found in email', goal: 'Goal deadline', date: 'Annual date'}[s.item.kind];
      const body = !s ? [] : s.kind === 'day' ? [h('ul', {key: 'day', className: 'muse-cal-list', 'aria-label': 'Items on this day'}, ...calDayItems(data, s.id).map(i => calRow(i, data.today, s)))]
        : s.kind === 'item' ? calItemSheet(s, canWrite) : s.kind === 'form' ? calForm(s, canWrite) : s.kind === 'manage' ? calManage(s, canWrite, writes) : calImportSheet(s);
      return h('section', {className: 'muse-cal', 'aria-label': 'Calendar', 'aria-busy': st ? true : undefined},
        c.error && cardAlert('nav', 'Could not load that month.', c.error, () => loadCal(data.month)),
        h('div', {className: 'muse-cal-body'},
          h('div', {className: 'muse-cal-left'},
            h('div', {className: 'muse-cal-hero', ref: calRef('hero')},
              h('p', {className: 'muse-cal-amount', 'aria-hidden': 'true', ref: calRef('amount')},
                ...[...amount(hero).padStart(pad, ' ')].map((ch, i) => h('span', {key: i, className: 'muse-cal-slot'}, h('span', null, ch === ' ' ? '' : ch)))),
              h('div', {ref: calRef('words')}, extra(words) && h('p', {className: 'muse-cal-extra', 'aria-hidden': 'true'}, extra(words)), h('p', {className: 'muse-cal-label', 'aria-hidden': 'true'}, words.label)),
              h('p', {className: 'muse-sr', 'aria-live': 'polite'}, data.label + ': ' + amount(data) + (extra(data) ? ' ' + extra(data) : '')),
              data.empty && h('div', {className: 'muse-cal-invite'}, h('span', null, 'Add a subscription to see what is left to pay each month.'),
                canWrite && button('Add subscription', () => openSub(''), false, 'primary'))),
            h('div', {className: 'muse-cal-top'},
              seg('Show', MUSE_CAL_FILTERS, calUi.filter, v => { setCalUi(u => ({...u, filter: v})); try { globalThis.localStorage.setItem('muse-cal-filter', v); } catch (e) {} }),
              h('button', {type: 'button', className: 'muse-btn secondary muse-cal-ibtn', 'aria-label': 'Manage subscriptions', title: 'Manage subscriptions', onClick: openManage},
                h('svg', {viewBox: '0 0 20 20', fill: 'none', stroke: 'currentColor', strokeWidth: 1.7, 'aria-hidden': 'true'}, h('circle', {cx: 10, cy: 10, r: 7.5}),
                  h('path', {d: 'M10 9v5', strokeLinecap: 'round'}), h('circle', {cx: 10, cy: 6.3, r: .9, fill: 'currentColor', stroke: 'none'})))),
            h('div', {className: 'muse-cal-card', ref: calRef('card')}, calRings(),
              // A horizontal swipe changes the month (left = next); the page still scrolls vertically (touch-action: pan-y).
              h('div', {className: 'muse-cal-wrap', ref: calRef('wrap'),
                onPointerDown: e => { calSwipe.current = e.pointerType === 'touch' ? {x: e.clientX, y: e.clientY} : null; },  // decision 7.8: a finger swipe, never a mouse drag
                onPointerCancel: () => { calSwipe.current = null; },
                onPointerUp: e => {
                  if (e.pointerType !== 'touch') return;
                  const p = calSwipe.current, dx = p ? e.clientX - p.x : 0, dy = p ? e.clientY - p.y : 0;
                  calSwipe.current = Math.abs(dx) > 40 && Math.abs(dx) > Math.abs(dy) ? {swiped: Date.now()} : null;
                  if (calSwipe.current) goMonth(dx < 0 ? 1 : -1);
                },
                onClickCapture: e => { const p = calSwipe.current; if (p && p.swiped && Date.now() - p.swiped < 400) { e.preventDefault(); e.stopPropagation(); } calSwipe.current = null; }},
                calPage(data)))),
          h('div', {className: 'muse-cal-right'}, calSpendCard(), h('section', {className: 'muse-cal-up', 'aria-labelledby': 'muse-cal-up-h'},
            h('div', {className: 'muse-cal-up-head', onKeyDown: e => { if (e.key === 'Escape' && calUi.menu) { e.preventDefault(); closeMenu(); } }},
              h('h3', {id: 'muse-cal-up-h'}, 'Upcoming'),
              h('button', {type: 'button', className: 'muse-cal-sort', 'aria-haspopup': 'menu', 'aria-expanded': calUi.menu, ref: calRef('sort'),
                onClick: () => setCalUi(u => ({...u, menu: !u.menu}))}, h('span', null, sortLabel), calIcon.down()),
              calUi.menu && h('div', {className: 'muse-cal-menu', role: 'menu', 'aria-label': 'Sort upcoming',
                onBlur: e => { if (!e.currentTarget.contains(e.relatedTarget)) setCalUi(u => ({...u, menu: false})); },
                onKeyDown: e => {
                  const d = {ArrowDown: 1, ArrowUp: -1}[e.key], items = d && [...e.currentTarget.querySelectorAll('[role=menuitemradio]')];
                  if (items) { e.preventDefault(); items[(items.indexOf(e.target) + d + items.length) % items.length].focus(); }
                }},
                ...MUSE_CAL_SORTS.map(([v, l]) => h('button', {key: v, type: 'button', role: 'menuitemradio', 'aria-checked': calUi.sort === v,
                  ref: calUi.sort === v ? focusRef('cal-sort:' + v) : undefined, onClick: () => { setCalUi(u => ({...u, sort: v})); closeMenu(); }}, l, calUi.sort === v && calIcon.tick())))),
            h('div', {className: 'muse-cal-clip', ref: calRef('clip')}, list)))),
        h('dialog', {className: 'muse-cal-dlg' + (wide ? ' wide' : ''), ref: calRef('dlg'), 'aria-labelledby': 'muse-cal-dlg-title'}, s && [
          h('div', {key: 'head', className: 'muse-cal-dlg-head'}, h('h2', {id: 'muse-cal-dlg-title', tabIndex: -1}, title),
            h('button', {type: 'button', className: 'muse-btn text muse-cal-x', 'aria-label': 'Close', onClick: () => setCalSheet(null)}, calIcon.x())),
          h('div', {key: 'body', className: 'muse-cal-dlg-body'}, calAct.error && cardAlert('cal-error', 'Could not complete that.', calAct.error, null, false), ...body)]));
    };
    const checkinCard = writes => {
      if (!museCanWrite(writes, 'checkin')) return null;
      const c = checkin && checkin.identity === manageIdentity ? checkin : {pending: false, status: null, error: ''};
      const kids = [button('Brief me now', askCheckin, c.pending, 'primary', {key:'action', 'aria-label':'Brief me now', 'aria-describedby':'muse-checkin-desc'}),
        h('p', {key:'text', id:'muse-checkin-desc', className:'muse-small'}, 'Muse checks your records and live sources now. The answer arrives in chat, even at night.')];
      const line = museCheckinText(c.status);
      if (line) kids.push(h('p', {key:'status', role:'status', className:'muse-small'}, line));
      if (c.error) kids.push(cardAlert('error', 'Could not ask for a Briefing.', c.error, askCheckin, c.pending));
      return h('section', {key:'checkin', className:'muse-summary-checkin', 'aria-label':'Brief me now', 'aria-busy': c.pending ? true : undefined}, ...kids);
    };
    const learningCard = writes => {
      if (!museCanWrite(writes, 'learning')) return null;
      const l = learning && learning.identity === manageIdentity ? learning : {confirm: false, pending: false, message: '', error: ''};
      const kids = [
        h('h3', {key:'head', className:'muse-card-head'}, 'Learned quieting'),
        h('p', {key:'text', className:'muse-sub'}, 'Muse quiets notice categories you rated as not useful or stopped. Reset clears that ratings-driven quieting so those categories can notify you normally again.'),
      ];
      if (l.error) kids.push(cardAlert('error', 'Could not reset learned quieting.', l.error, resetLearning, l.pending));
      if (l.message) kids.push(h('p', {key:'ok', role:'status', className:'muse-sub'}, l.message));
      if (l.confirm) kids.push(h('div', {key:'confirm', className:'muse-confirm', role:'group', 'aria-label':'Confirm resetting learned quieting'},
        h('p', null, 'Reset learned quieting? Muse will forget the ratings-driven quieting it learned from your notice feedback.'),
        h('div', {className:'muse-confirm-actions'},
          h('button', {type:'button', className:'muse-btn danger', disabled: l.pending, ref: focusRef('learning:reset'), onClick: resetLearning}, 'Confirm reset'),
          button('Cancel', () => setLearning(prev => prev && prev.identity === manageIdentity ? {...prev, confirm: false} : prev), l.pending, 'secondary', {'aria-label':'Cancel learning reset'}))));
      else kids.push(h('div', {key:'action', className:'muse-item-actions'},
        button('Reset learning', () => setLearning({identity: manageIdentity, confirm: true, pending: false, message: '', error: ''}), l.pending)));
      return h('section', {className:'muse-card muse-panel', 'aria-label':'Learned quieting', 'aria-busy': l.pending ? true : undefined}, ...kids);
    };
    const when = at => at ? new Date(at * 1000).toLocaleString() : 'never';
    const opsCard = writes => {
      if (!museCanWrite(writes, 'ops')) return null;
      const o = ops && ops.identity === manageIdentity ? ops : {}, info = o.info || {}, jobs = info.jobs || [], topics = info.topics || [];
      const kids = [h('h3', {key:'head', className:'muse-card-head'}, 'Controls and activity'),
        h('p', {key:'text', className:'muse-sub'}, 'Scan open items now, let a resting topic be raised again, and see what Muse did. Nothing here sends a message or changes a schedule.')];
      if (o.error) kids.push(cardAlert('error', 'Could not complete that.', o.error, () => opsLoad('/ops', 'info'), o.pending));
      if (o.message) kids.push(h('p', {key:'msg', role:'status', className:'muse-sub'}, o.message));
      const woke = v => v.result === 'woken' ? 'Asked ' + v.job + ' to run now.' : v.result === 'busy' ? 'That job ran or was asked a moment ago.' : 'That job is paused; resume it in Hermes first.';
      kids.push(h('div', {key:'wake', className:'muse-item-actions'},
        button('Scan open items now', () => opsWrite('/ops/scan', null, woke), Boolean(o.pending), 'secondary', {'aria-label':'Scan open items now: run the intake job'})));
      if (jobs.length) kids.push(h('ul', {key:'jobs', className:'muse-list', 'aria-label':'Muse jobs'},
        ...jobs.map(j => h('li', {key:j.key || '?'}, (j.key || '?') + ': ' + (j.enabled ? 'on' : 'paused') + ', last ' + (j.last_status || 'no run') +
          (j.paused_until ? ', stopped until ' + when(j.paused_until) : '')))));
      if (topics.length) kids.push(h('ul', {key:'topics', className:'muse-list', 'aria-label':'Resting topics'},
        ...topics.map(t => h('li', {key:t.topic}, h('span', null, t.topic + ' rests until ' + when(t.until) + (t.rated ? ' because you rated it; use Reset learning to lift that.' : ' ')),
          t.rated ? null : button('Allow again', () => opsWrite('/ops/topics/allow', {topic: t.topic}, v => v.result === 'allowed' ? 'Topic allowed again.' : 'Nothing to change.'),
            Boolean(o.pending), 'secondary', {'aria-label':'Allow again: ' + t.topic})))));
      else kids.push(h('p', {key:'none', className:'muse-sub'}, 'No topic is resting.'));
      kids.push(h('div', {key:'views', className:'muse-item-actions muse-views'},
        button('Preview packets', () => opsLoad('/preview', 'preview'), Boolean(o.pending), 'secondary', {'aria-label':'Preview packets without issuing any'}),
        button('Show activity', () => opsLoad('/activity?limit=50', 'activity'), Boolean(o.pending), 'secondary', {'aria-label':'Show recent activity'})));
      if (o.preview) kids.push(h('ul', {key:'preview', className:'muse-list', 'aria-label':'Packet preview', 'aria-live':'polite', tabIndex:-1, ref: focusRef('ops:preview:' + o.previewSeq)},
        ...Object.entries(o.preview).filter(([name]) => name !== 'waiting').map(([name, p]) => h('li', {key:name},
          name + ': ' + (p.issued ? p.issued.items + ' items out until ' + when(p.issued.until) : 'no packet out') + (p.paused_until ? ' (stopped until ' + when(p.paused_until) + ')' : ''))),
        ...(o.preview.waiting ? [h('li', {key:'waiting'}, 'Waiting: ' + o.preview.waiting.signals + ' messages, ' + o.preview.waiting.notices + ' notices, ' + o.preview.waiting.sources_due + ' sources due')] : [])));
      if (o.activity) {
        const days = [];
        for (const row of o.activity.items) {
          if (!days.length || days[days.length - 1].day !== row.day) days.push({day: row.day, rows: []});
          days[days.length - 1].rows.push(row);
        }
        const line = r => new Date(r.at * 1000).toLocaleTimeString() + ' ' + r.type + ' ' + [r.job, r.tool, r.action, r.stage, r.reason, r.verdict, r.category, r.value, r.kind, r.state, r.result].filter(Boolean).join(' ');
        kids.push(days.length ? h('div', {key:'activity', role:'region', 'aria-label':'Activity timeline', 'aria-live':'polite', tabIndex:-1, ref: focusRef('ops:activity:' + o.activitySeq)},
          ...days.map(d => h('section', {key:d.day}, h('h4', null, d.day), h('ul', {className:'muse-list'}, ...d.rows.map((r, i) => h('li', {key:i}, line(r)))))))
          : h('p', {key:'activity', className:'muse-sub'}, 'No activity in the last 7 days.'));
      }
      return h('section', {className:'muse-card muse-panel', 'aria-label':'Controls and activity', 'aria-busy': o.pending ? true : undefined}, ...kids);
    };
    const browserCard = () => {
      const meta = MUSE_BROWSER_LISTS.find(item => item.id === browserList) || MUSE_BROWSER_LISTS[0];
      const b = browser && browser.identity === manageIdentity && browser.list === meta.id ? browser : null;
      const loading = !b || b.status === 'loading';
      const busy = loading || Boolean(b && b.loadingMore);
      const kids = [
        h('h3', {key:'head', className:'muse-card-head'}, 'Read-only browser'),
        h('div', {key:'pick', className:'muse-field'},
          h('label', {htmlFor:'muse-browser-list', className:'muse-field-label'}, 'Browse list'),
          h('select', {id:'muse-browser-list', className:'muse-select', value: browserList,
            onChange: e => { const next = e.target.value; if (next !== browserList && MUSE_BROWSER_LISTS.some(item => item.id === next)) setBrowserList(next); }},
            ...MUSE_BROWSER_LISTS.map(item => h('option', {key:item.id, value:item.id}, item.label)))),
      ];
      if (loading) {
        kids.push(h('p', {key:'load', role:'status', className:'muse-sub'}, 'Loading ' + meta.label.toLowerCase() + '…'));
      } else if (b.status === 'error') {
        kids.push(cardAlert('error', 'Could not load ' + meta.label.toLowerCase() + '.', b.error || 'The request failed.', () => loadBrowser(meta.id)));
      } else {
        if (b.error) kids.push(cardAlert('more-error', 'Could not load more ' + meta.label.toLowerCase() + '.', b.error,
          b.retryCursor ? () => loadBrowser(meta.id, b.retryCursor) : null, b.loadingMore));
        if (b.items.length === 0) kids.push(h(React.Fragment, {key:'empty'}, empty(meta.empty, meta.hint)));
        else kids.push(h('ul', {key:'list', className:'muse-list', 'aria-label':meta.label + ' list'}, ...b.items.map((item, i) => {
          const parts = museBrowserParts(meta.id, item), rowKey = museBrowserKey(item) || 'row-' + i;
          return h('li', {key: rowKey}, h('div', {className:'muse-item'},
            h('div', {className:'muse-item-head'},
              h('span', {className:'muse-item-main'},
                h('span', {className:'muse-row-title'}, parts.title || rowKey),
                parts.text && h('span', {className:'muse-item-text'}, parts.text),
                parts.meta && h('span', {className:'muse-row-meta'}, parts.meta)),
              parts.side && h('span', {className:'muse-item-side'}, parts.side))));
        })));
        if (b.next_cursor) kids.push(h('div', {key:'more', className:'muse-manage-actions'},
          button('Load more', () => loadBrowser(meta.id, b.next_cursor), b.loadingMore, 'secondary', {'aria-label':'Load more ' + meta.label.toLowerCase()})));
      }
      return h('section', {className:'muse-card muse-panel', 'aria-label':'Read-only browser', 'aria-busy': busy ? true : undefined}, ...kids);
    };
    const manageWrites = () => {
      const s = settings && settings.identity === manageIdentity && settings.status === 'ready' ? settings.data : null;
      const settingsWrites = s && s.capabilities && Array.isArray(s.capabilities.writes) ? s.capabilities.writes : [];
      const capabilityWrites = capabilitiesWrites && capabilitiesWrites.identity === manageIdentity && Array.isArray(capabilitiesWrites.writes) ? capabilitiesWrites.writes : [];
      return [...new Set([...settingsWrites, ...capabilityWrites])];
    };
    const managePanel = () => {
      const settingsCurrent = settings && settings.identity === manageIdentity ? settings : null;
      const readySettings = settingsCurrent && settingsCurrent.status === 'ready' && settingsCurrent.data ? settingsCurrent.data : null;
      const writes = manageWrites();
      let settingsNode = null;
      if (settingsCurrent && settingsCurrent.status === 'loading') {
        settingsNode = h('p', {role:'status', className:'muse-sub'}, 'Loading settings…');
      } else if (settingsCurrent && settingsCurrent.status === 'error') {
        settingsNode = empty('Could not load settings.', settingsCurrent.error || 'The settings request failed.', button('Retry', () => loadSettings()), true);
      } else if (settingsCurrent && settingsCurrent.status === 'ready') {
        const data = settingsCurrent.data || {}, prefs = data.preferences;
        if (!prefs || !prefs.parseable || !prefs.valid) {
          settingsNode = empty('Muse preferences are invalid or unreadable',
            'No notice is sent until this is fixed. ' + (prefs && prefs.parseable === true ? 'Fix PROACTIVE_PREFERENCES.md in this profile or change preferences in chat.' : 'Fix PROACTIVE_PREFERENCES.md in this profile.') + ' Set the field named below to a valid value, or delete it from the first line.' + (prefs && prefs.error ? ' ' + prefs.error : ''),
            button('Retry', () => loadSettings()), true);
        } else {
          const fieldSchemas = prefs.fields && typeof prefs.fields === 'object' && !Array.isArray(prefs.fields) ? prefs.fields : {};
          const canEdit = name => writes.includes(name) && Boolean(fieldSchemas[name]);
          const showBriefing = canEdit('briefing');
          const showBrief = !showBriefing && writes.includes('brief');  // a Muse before the Briefing keeps its Daily brief switch
          // only number and topic fields have a generic control; booleans are switches or live in their own card (fence_hq)
          const deliveryFields = Object.keys(fieldSchemas).filter(name => !MUSE_SWITCH_FIELDS.includes(name) && !museFenceField(name) && writes.includes(name)
            && (museIsTopicField(fieldSchemas[name]) || museFieldSchemaTypes(fieldSchemas[name]).includes('integer') || MUSE_TEXT_FIELDS.includes(name) || name === 'subscription_currency'));
          const showTimed = writes.includes('timed_reminders_quiet_hours');
          const showDelivery = deliveryFields.length > 0;
          const fenceCatalog = data.fence && Array.isArray(data.fence.builtins) && Array.isArray(data.fence.jobs) && data.fence.rules ? data.fence : null;
          const showFence = Boolean(fenceCatalog) && MUSE_FENCE_FIELDS.every(name => writes.includes(name) && fieldSchemas[name]);
          const featureRows = MUSE_FEATURES.filter(f => writes.includes(f[0]) && fieldSchemas[f[0]]);
          const showRegion = canEdit('clock') || canEdit('work_days');
          if (showBriefing || showBrief || showTimed || showDelivery || showFence || featureRows.length || showRegion) {
            const brief = !!(prefs.values && prefs.values.brief === true);
            const disabled = Boolean(settingsCurrent.saving || settingsCurrent.stale);
            const descId = 'muse-brief-desc';
            const alerts = [];
            if (settingsCurrent.stale) alerts.push(h('div', {key:'stale', className:'muse-empty muse-alert', role:'alert'},
              h('strong', null, 'Changed elsewhere — Reload'),
              'These preferences changed in another tab or chat. Reload to see the current values.',
              button('Reload', () => loadSettings())));
            else if (settingsCurrent.saveError) alerts.push(h('div', {key:'save', className:'muse-empty muse-alert', role:'alert'},
              h('strong', null, 'Could not save settings.'),
              settingsCurrent.saveError,
              settingsCurrent.saveReload ? button('Reload', () => loadSettings()) : button('Retry', () => { if (settingsCurrent.desired) saveSettings(settingsCurrent.desired); })));
            const drafts = settingsCurrent.drafts || museInitialDrafts(prefs);
            const draftValues = drafts.values && typeof drafts.values === 'object' ? drafts.values : {};
            const savedTopics = museSavedTopics(prefs);
            const draftTopics = Array.isArray(drafts.topics) ? drafts.topics : savedTopics;
            const fieldInfo = {}, deliveryChanges = {};
            let deliveryInvalid = false, deliveryDirty = false;
            const draftText = name => String((Object.prototype.hasOwnProperty.call(draftValues, name) ? draftValues[name] : museSavedText(prefs, name)) ?? '').trim();
            const modelState = models && models.identity === manageIdentity ? models : {status: 'loading'}, mData = modelState.status === 'ready' ? modelState.data : null;
            const provOf = id => mData ? mData.providers.find(p => p && p.id === (id || mData.main.provider)) : null;
            const modelsOf = id => { const p = provOf(id); return p && Array.isArray(p.models) ? p.models : []; };
            const provLabel = id => (provOf(id) || {}).label || id;
            for (const name of deliveryFields) {
              const schema = fieldSchemas[name];
              if (museIsTopicField(schema)) {
                const dirty = !museSameTopics(draftTopics, savedTopics);
                if (dirty) { deliveryDirty = true; deliveryChanges[name] = draftTopics.slice(); }
                fieldInfo[name] = {kind: 'topics', schema};
              } else if (name === 'subscription_currency') {
                const raw = Object.prototype.hasOwnProperty.call(draftValues, name) ? draftValues[name] : museSavedText(prefs, name), changed = raw !== museSavedText(prefs, name);
                if (changed) { deliveryDirty = true; deliveryChanges[name] = raw; }
                fieldInfo[name] = {kind: 'choice', schema, raw, parsed: {ok: true}, dirty: changed};
              } else if (MUSE_TEXT_FIELDS.includes(name)) {
                const raw = Object.prototype.hasOwnProperty.call(draftValues, name) ? draftValues[name] : museSavedText(prefs, name);
                const parsed = museParseText(name, raw), saved = museSavedValue(prefs, name) || null;
                // a provider without a model is refused by the server; say so on the model row, naming a model a provider change cleared
                const prov = museParseText('background_provider', draftText('background_provider')), provider = prov.ok ? prov.value : null;
                const noModel = name === 'background_model' && parsed.ok && parsed.value === null && provider !== null;
                const cleared = combo.cleared && combo.cleared.provider === provider ? combo.cleared.id : '';
                const bad = noModel ? {ok: false, error: 'Pick ' + (/^[aeiou]/i.test(provLabel(provider)) ? 'an ' : 'a ') + provLabel(provider) + ' model' + (cleared ? ': ' + cleared + ' isn\'t in its list. Or' : ', or') + ' set the provider back to Same as chat.'} : parsed;
                const changed = bad.ok ? bad.value !== saved : String(raw || '').trim() !== (saved || '');
                if (!bad.ok) deliveryInvalid = true;
                if (changed) deliveryDirty = true;
                if (bad.ok && changed) deliveryChanges[name] = bad.value;
                fieldInfo[name] = {kind: 'text', schema, raw: String(raw === null || raw === undefined ? '' : raw), parsed: bad, dirty: changed};
              } else {
                const raw = Object.prototype.hasOwnProperty.call(draftValues, name) ? draftValues[name] : museSavedText(prefs, name);
                const parsed = museParseNumber(name, schema, raw);
                const saved = museSavedValue(prefs, name);
                const savedNorm = saved === undefined ? (museIsNullable(schema) ? null : undefined) : saved;
                const rawText = raw === null || raw === undefined ? '' : String(raw);
                const changed = parsed.ok ? parsed.value !== savedNorm
                  : rawText.trim() !== (savedNorm === null || savedNorm === undefined ? '' : String(savedNorm));
                if (!parsed.ok) deliveryInvalid = true;
                if (changed) deliveryDirty = true;
                if (parsed.ok && changed) deliveryChanges[name] = parsed.value;
                fieldInfo[name] = {kind: 'number', schema, raw: rawText, parsed, dirty: changed};
              }
            }
            const hasField = name => fieldInfo[name] && fieldInfo[name].kind === 'number';
            const fieldValue = name => hasField(name) && fieldInfo[name].parsed.ok ? fieldInfo[name].parsed.value : museSavedValue(prefs, name);
            // Waking hours: one time input per end. 15-minute steps when /settings lists <end>_minute, else whole hours (older Muse).
            const times = {};
            for (const end of ['start', 'end']) {
              const q = hasField(end + '_minute'), step = q ? 15 : 60;
              const minsOf = get => { const hour = get(end + '_hour'), minute = q ? get(end + '_minute') : 0;
                return typeof hour === 'number' ? hour * 60 + (typeof minute === 'number' ? minute : 0) : null; };
              const mins = minsOf(fieldValue), saved = minsOf(n => museSavedValue(prefs, n));
              const typed = draftValues[end + '_time'], typedBad = typeof typed === 'string' && museParseTime(typed, end, step) === null;
              const parts = [end + '_hour', ...(q ? [end + '_minute'] : [])].filter(hasField);
              if (typedBad) { deliveryInvalid = true; deliveryDirty = true; }
              const broken = typedBad || parts.some(n => !fieldInfo[n].parsed.ok);
              // a typed error shows once the box is left (a time input reports '' mid-edit); Save is off either way
              times[end] = {q, step, mins, saved, typedBad, broken, text: typeof typed === 'string' ? typed : mins === null ? '' : museHour(mins % 1440 / 60),
                bad: broken && (!typedBad || draftValues[end + '_shown'] === true), dirty: typedBad || parts.some(n => fieldInfo[n].dirty)};
            }
            const renderDeliveryField = name => {
              const info = fieldInfo[name], schema = info.schema, label = museFieldLabel(name);
              const hintId = 'muse-pref-' + name + '-hint';
              if (info.kind === 'topics') {
                const maxItems = typeof schema.maxItems === 'number' ? schema.maxItems : null;
                const maxLength = schema.items && typeof schema.items.maxLength === 'number' ? schema.items.maxLength : null;
                const full = maxItems !== null && draftTopics.length >= maxItems;
                const listLabelId = 'muse-pref-' + name + '-label';
                const inputId = 'muse-pref-' + name + '-input';
                return h('div', {key: name, className:'muse-field'},
                  h('span', {id: listLabelId, className:'muse-sr'}, label),
                  draftTopics.length > 0
                    ? h('ul', {className:'muse-chips', 'aria-labelledby': listLabelId},
                        ...draftTopics.map((topic, i) => h('li', {key: i + ':' + topic, className:'muse-chip'},
                          h('span', null, topic),
                          h('button', {type:'button', className:'muse-btn text', disabled, 'aria-label':'Remove topic ' + topic,
                            onClick: () => removeBlockedTopic(topic)}, '✕'))))
                    : h('p', {className:'muse-sub'}, 'No blocked topics.'),
                  h('div', {className:'muse-topic-add'},
                    h('label', {htmlFor: inputId, className:'muse-field-label'}, 'Add blocked topic'),
                    h('input', {id: inputId, className:'muse-input', type:'text', value: drafts.topicInput || '',
                      maxLength: maxLength !== null ? maxLength : undefined, disabled, 'aria-describedby': hintId,
                      placeholder: 'Topic to keep quiet',
                      onChange: e => updateTopicInput(e.target.value),
                      onKeyDown: e => { if (e.key === 'Enter' && !e.isComposing) { e.preventDefault(); addBlockedTopic(); } }}),
                    h('button', {type:'button', className:'muse-btn secondary', disabled: disabled || full, onClick: addBlockedTopic}, 'Add')),
                  h('p', {id: hintId, className:'muse-field-hint'}, museFieldHint(name, schema)),
                  full && h('p', {className:'muse-sub'}, 'Limit reached: remove a topic to add another.'));
              }
              const inputId = 'muse-pref-' + name;
              const errorId = inputId + '-error';
              return h('div', {key: name, className:'muse-field'},
                h('label', {htmlFor: inputId, className:'muse-field-label'}, label),
                h('input', {id: inputId, className:'muse-input', type:'number', value: info.raw, min: schema.minimum, max: schema.maximum,
                  step: 1, inputMode:'numeric', disabled, 'aria-describedby': info.parsed.ok ? hintId : hintId + ' ' + errorId,
                  'aria-invalid': info.parsed.ok ? undefined : true,
                  onChange: e => updateNumberDraft(name, e.target.value)}),
                h('p', {id: hintId, className:'muse-field-hint'}, museFieldHint(name, schema)),
                !info.parsed.ok && h('p', {id: errorId, role:'alert', className:'muse-field-error'}, info.parsed.error));
            };
            const settingsDirtyCount = n => n + (n === 1 ? ' unsaved change' : ' unsaved changes');
            const desired = settingsCurrent.desired || {};
            const desiredKeys = Object.keys(desired);
            const alertAt = settingsCurrent.stale ? 'top' : !settingsCurrent.saveError ? '' :
              desiredKeys.some(museFenceField) ? 'fence' : desiredKeys.some(k => MUSE_BRIEFING_FIELDS.includes(k)) ? 'briefing' : desiredKeys.some(k => !MUSE_SWITCH_FIELDS.includes(k)) ? 'delivery' : 'top';
            const alertNode = where => alertAt === where ? alerts : null;
            const stateLine = (name, on) => {
              const busy = settingsCurrent.saving && desired[name] !== undefined, flash = savedFlash === name;
              // idle: the switch shows the state, so the line is for screen readers only
              return h('span', {className:'muse-state muse-switch-state' + (busy || flash ? '' : ' muse-quiet'), 'aria-live':'polite'},
              busy ? 'Saving…'
                : flash ? [icon([h('path', {key:'p', d:'M3 8.5l3 3 7-7'})], {key:'i'}), 'Saved · ' + (on ? 'On' : 'Off')] : (on ? 'On' : 'Off'));
            };
            const toggleRow = (id, name, label, desc, on, extra, to = Boolean, off = false) => h('div', {key: name, className:'muse-toggle-row'},
              h('label', {className:'muse-toggle'},
                h('span', {className:'muse-set-label'}, label),
                h('span', {id: id + '-desc', className:'muse-help'}, desc),
                stateLine(name, on),
                h('input', {id, type:'checkbox', role:'switch', checked: on, disabled: disabled || off, 'aria-describedby': id + '-desc' + (off ? ' ' + id + '-off' : ''),
                  onChange: e => saveSettings({[name]: to(e.target.checked)})})), extra);
            const nextBrief = brief && museNextBriefText(data.next_brief);
            const briefCard = showBrief && toggleRow('muse-brief', 'brief', 'Daily brief', 'A short daily brief each morning in your waking hours.', brief,
              nextBrief && h('p', {className:'muse-sub muse-next-brief'}, 'Next brief: ' + nextBrief));
            const featuresCard = featureRows.length > 0 && h('section', {className:'muse-features', 'aria-label':'Proactive features'},
              h('h3', {className:'muse-sr'}, 'Proactive features'),
              ...featureRows.map(([name, label, desc]) => {
                const off = name === 'subscription_discovery' && museSavedValue(prefs, 'subscriptions') === false;
                return toggleRow('muse-feature-' + name, name, label, desc || museSwitchDesc(fieldSchemas[name]), museSavedValue(prefs, name) === true,
                  off && h('p', {id: 'muse-feature-' + name + '-off', className:'muse-sub'}, 'Turn on Subscriptions to use this.'), Boolean, off);
              }));
            const timedOn = !(prefs.values && prefs.values.timed_reminders_quiet_hours === false);
            const timedCard = showTimed && toggleRow('muse-timed-reminders', 'timed_reminders_quiet_hours',
              'Exact-time reminders come through during quiet hours', 'When off, reminders wait until your waking hours start.', timedOn);
            const setRow = (name, label, help, control, after) => h('div', {key: name, className:'muse-set', role:'group', 'aria-labelledby':'muse-set-' + name},
              h('div', null, h('div', {id:'muse-set-' + name, className:'muse-set-label' + (fieldInfo[name] && fieldInfo[name].dirty ? ' muse-dirty' : '')}, label),
                help && h('p', {className:'muse-help'}, help)),
              h('div', {className:'muse-set-ctl'}, control), after);
            const fieldError = name => h('p', {key: name + '-err', id: 'muse-pref-' + name + '-error', role:'alert', className:'muse-field-error'}, fieldInfo[name].parsed.error);
            const noneRaw = name => museIsNullable(fieldInfo[name].schema) ? '' : '0';
            let briefingCard = null;
            if (showBriefing) {
              // A draft entry lives while the value it was staged against is unchanged (a switch saved here keeps the others).
              const saved = n => museSavedValue(prefs, n), same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
              const mine = briefState && briefState.key === settingsCurrent.identity ? briefState : null;
              const bd = mine ? Object.fromEntries(Object.entries(mine.values).filter(([n]) => same(mine.saved[n], saved(n)))) : {};
              const setBrief = patch => setBriefState({key: settingsCurrent.identity, saved: Object.fromEntries(MUSE_BRIEFING_DRAFTS.map(n => [n, saved(n)])), values: {...bd, ...patch}});
              const num = n => typeof saved(n) === 'number' ? saved(n) : 0, win = [num('start_hour') * 60 + num('start_minute'), num('end_hour') * 60 + num('end_minute')];
              const inside = t => win[0] === win[1] || (win[0] < win[1] ? t >= win[0] && t < win[1] : t >= win[0] || t < win[1]);  // common._inside
              const changes = {}, errors = {};
              for (const [name] of MUSE_BRIEFING_SLOTS) {
                if (!canEdit(name) || typeof saved(name) !== 'string') continue;
                const text = name in bd ? bd[name] : saved(name), t = museParseTime(text, 'start', 15);
                // the server refuses a slot outside the waking window only while the Briefing is on (common.check_preferences)
                errors[name] = t === null ? 'Use HH:MM in 15-minute steps, for example 07:30.' : saved('briefing') === true && !inside(t)
                  ? museHour(t / 60) + ' is outside the waking window ' + museHour(win[0] / 60) + ' to ' + museHour(win[1] / 60) + '; move the time or the window.' : '';
                if (t !== null && museHour(t / 60) !== saved(name)) changes[name] = museHour(t / 60);
              }
              for (const name of ['briefing_days', 'briefing_weekly']) if (canEdit(name) && name in bd && !same(bd[name], saved(name))) changes[name] = bd[name];
              const bad = Object.values(errors).filter(Boolean).length, dirty = Object.keys(changes).length + bad > 0;
              // a switched-on slot starts at its usual time, or the window's start when that is outside it
              const slotStart = name => { const t = museParseTime({briefing_midday: '13:00', briefing_evening: '20:30'}[name] || '', 'start', 15);
                return t !== null && inside(t) ? museHour(t / 60) : museHour(win[0] % 1440 / 60); };
              const clock = (name, label) => {
                const id = 'muse-' + name + '-clock', text = name in bd ? bd[name] : saved(name), t = museParseTime(text, 'start', 15);
                const bump = d => setBrief({[name]: museHour(((((t === null ? win[0] : t) + d) % 1440) + 1440) % 1440 / 60)});
                return h('div', {className:'muse-hours muse-slot'}, h('div', {className:'muse-range'},
                  h('span', {className:'muse-field muse-time'},
                    h('label', {htmlFor: id, className:'muse-sr'}, label + ' time'),
                    h('span', {className:'muse-limit'}, h('span', {className:'muse-stepper'},
                      h('button', {type:'button', disabled, 'aria-label': label + ' time 15 minutes earlier', onClick: () => bump(-15)}, '−'),
                      h('input', {id, className:'muse-input', type:'time', step: 900, value: text, disabled,
                        'aria-invalid': errors[name] ? true : undefined, 'aria-describedby': errors[name] ? id + '-error' : undefined,
                        onChange: e => setBrief({[name]: e.target.value})}),
                      h('button', {type:'button', disabled, 'aria-label': label + ' time 15 minutes later', onClick: () => bump(15)}, '+'))))),
                  errors[name] && h('p', {id: id + '-error', role:'alert', className:'muse-field-error'}, errors[name]));
              };
              const nextBriefing = saved('briefing') === true && museNextBriefText(data.next_brief);
              const days = 'briefing_days' in bd ? bd.briefing_days : saved('briefing_days'), weekly = 'briefing_weekly' in bd ? bd.briefing_weekly : saved('briefing_weekly');
              briefingCard = h('section', {className:'muse-briefing', 'aria-label':'Briefing'},
                h('div', {className:'muse-card'},
                  toggleRow('muse-briefing', 'briefing', 'Briefing', 'One message with what needs you: goals, questions, follow-ups and what your sources add. Nothing is sent when nothing needs you.',
                    saved('briefing') === true, nextBriefing && h('p', {className:'muse-sub muse-next-brief'}, 'Next Briefing: ' + nextBriefing)),
                  ...MUSE_BRIEFING_SLOTS.filter(([name]) => canEdit(name)).map(([name, short, label, desc]) => toggleRow('muse-' + name, name, label, desc,
                    typeof saved(name) === 'string', typeof saved(name) === 'string' && clock(name, short), on => on ? slotStart(name) : null)),
                  canEdit('briefing_days') && setRow('briefing_days', 'Days', 'The evening Briefing is about the next such day.',
                    seg('Briefing days', [['daily', 'Every day'], ['weekdays', 'Weekdays']], days, v => setBrief({briefing_days: v}), 'radio', disabled)),
                  canEdit('briefing_weekly') && setRow('briefing_weekly', 'Weekly plan', 'That morning\'s Briefing adds a Week block: done, slipped, the next 7 days and three things to focus on.',
                    h('select', {id:'muse-briefing-weekly', className:'muse-select', value: weekly === null || weekly === undefined ? '' : String(weekly), disabled, 'aria-label':'Weekly plan day',
                      onChange: e => setBrief({briefing_weekly: e.target.value === '' ? null : Number(e.target.value)})},
                      h('option', {value: ''}, 'Off'), ...MUSE_WEEKDAYS.map((d, i) => h('option', {key: d, value: String(i)}, d)))),
                  ...MUSE_BRIEFING_SWITCHES.filter(([name]) => canEdit(name)).map(([name, label, desc]) => toggleRow('muse-' + name, name, label, desc, saved(name) === true))),
                alertNode('briefing'),
                MUSE_BRIEFING_DRAFTS.some(canEdit) && h('div', {className:'muse-savebar' + (dirty ? ' dirty' : '')},
                  h('span', {className:'muse-help'}, 'Times, days and the weekly plan save with this button. Switches save right away.'),
                  dirty && badge('Unsaved Briefing changes', 'warn', {role:'status'}),
                  button('Discard Briefing changes', () => setBriefState(null), disabled || !dirty),
                  button('Save Briefing', () => saveSettings(changes), disabled || bad > 0 || !Object.keys(changes).length, 'primary')));
            }
            const ends = ['start', 'end'].filter(end => hasField(end + '_hour'));
            const hoursNode = ends.length > 0 && (() => {
              // while a box is invalid the day bar and overnight note show the saved window, never a stale draft
              const at = end => { const t = times[end], m = ends.some(x => times[x].broken) ? t.saved : t.mins; return m === null ? null : m / 60; };
              const s = at('start'), e = at('end');
              const known = s !== null && e !== null;
              const spans = !known || s === e ? [[0, 24]] : s < e ? [[s, e]] : [[s, 24], [0, e]];
              const note = known ? museRangeNote(s, e) : '';
              return h('div', {key:'hours', className:'muse-set muse-hours', role:'group', 'aria-labelledby':'muse-set-hours'},
                h('div', null, h('div', {id:'muse-set-hours', className:'muse-set-label' + (ends.some(end => times[end].dirty) ? ' muse-dirty' : '')}, 'Waking hours'),
                  h('p', {className:'muse-help'}, MUSE_FIELD_HELP.start_hour)),
                h('div', {className:'muse-set-ctl muse-range'}, ...ends.map(timeControl)),
                known && h('div', {className:'muse-day', 'aria-hidden':'true'}, ...spans.map(([a, b], i) => h('span', {key: i, style: {left: a / 24 * 100 + '%', width: (b - a) / 24 * 100 + '%'}}))),
                known && h('div', {className:'muse-day-axis', 'aria-hidden':'true'}, ...['00', '06', '12', '18', '24'].map(t => h('span', {key: t}, t))),
                note && h('p', {className:'muse-help muse-wide', role:'note'}, note),
                ...ends.filter(end => times[end].bad).map(end => h('p', {key: end + '-err', id: 'muse-pref-' + end + '-time-error', role:'alert', className:'muse-field-error'},
                  times[end].q ? 'Use HH:MM in 15-minute steps, for example 07:30.' : 'Use HH:MM in whole hours, for example 07:00.')));
            })();
            // One time input per end of the window; − and + move one step (wrapping); writes <end>_hour and, when listed, <end>_minute.
            function timeControl(end) {
              const t = times[end], id = 'muse-pref-' + end + '-time', hintId = id + '-hint', label = end === 'start' ? 'Start time' : 'End time';
              const lo = end === 'start' ? 0 : t.step, by = t.q ? '15 minutes' : '1 hour';
              const write = (m, typed) => updateValueDrafts({[end + '_time']: typed, [end + '_shown']: undefined, ...(m === null ? {} :
                {[end + '_hour']: String(Math.floor(m / 60)), ...(t.q ? {[end + '_minute']: String(m % 60)} : {})})});
              // start 23:45 + 15 → 00:00; end 24:00 + 15 → 00:15 and 00:15 − 15 → 24:00 (end never reads 00:00)
              const bump = d => write(((((t.mins === null ? lo : t.mins) + d - lo) % 1440) + 1440) % 1440 + lo, undefined);
              return h('span', {key: end, className:'muse-field muse-time'},
                h('label', {htmlFor: id, className:'muse-sr'}, label),
                h('span', {className:'muse-limit'},
                  h('span', {className:'muse-stepper'},
                    h('button', {type:'button', disabled, 'aria-label': label + ' ' + by + ' earlier', onClick: () => bump(-t.step)}, '−'),
                    // native clock field: fixed ":", digits per segment, OS picker on phones; the browser picks 12/24 h by locale, the value is HH:MM
                    h('input', {id, className:'muse-input', type:'time', step: t.step * 60, value: t.text, disabled,
                      'aria-describedby': t.bad ? hintId + ' ' + id + '-error' : hintId, 'aria-invalid': t.bad ? true : undefined,
                      onChange: e => write(museParseTime(e.target.value, end, t.step), e.target.value),
                      onBlur: () => updateValueDrafts(t.typedBad ? {[end + '_shown']: true} : {[end + '_time']: undefined})}),
                    h('button', {type:'button', disabled, 'aria-label': label + ' ' + by + ' later', onClick: () => bump(t.step)}, '+'))),
                h('p', {id: hintId, className:'muse-field-hint'}, 'Type the hour and minutes, or use − and +; ' + (t.q ? '15-minute steps' : 'whole hours') + (end === 'end' ? '; 00:00 is midnight; may cross midnight.' : '.')));
            }
            // The number input stays the real control (typing, validation and errors unchanged); − and + only step it.
            function numberControl(name, off) {
              const info = fieldInfo[name], dis = disabled || Boolean(off), schema = info.schema, inputId = 'muse-pref-' + name, hintId = inputId + '-hint';
              const scale = MUSE_SCALE[name] || 1, step = name === 'min_gap_minutes' ? 15 : scale, cur = info.parsed.ok && typeof info.parsed.value === 'number' ? info.parsed.value : null;
              const bump = d => {
                const base = cur === null ? (typeof schema.minimum === 'number' ? schema.minimum : 0) : cur + d;
                updateNumberDraft(name, String(Math.min(typeof schema.maximum === 'number' ? schema.maximum : Infinity, Math.max(typeof schema.minimum === 'number' ? schema.minimum : 0, base)) / scale));
              };
              return h('span', {key: name, className:'muse-field' + (off ? ' muse-idle' : '')},
                h('label', {htmlFor: inputId, className:'muse-sr'}, museFieldLabel(name)),
                h('span', {className:'muse-limit'},
                  h('span', {className:'muse-stepper'},
                    h('button', {type:'button', disabled: dis || (cur !== null && cur <= schema.minimum), 'aria-label':'Decrease ' + museFieldLabel(name), onClick: () => bump(-step)}, '−'),
                    h('input', {id: inputId, className:'muse-input', type:'number', value: info.raw, min: scale === 1 ? schema.minimum : schema.minimum / scale, max: scale === 1 ? schema.maximum : schema.maximum / scale,
                      step: scale === 1 ? 1 : 'any', inputMode: scale === 1 ? 'numeric' : 'decimal', disabled: dis, 'aria-describedby': info.parsed.ok ? hintId : hintId + ' ' + inputId + '-error',
                      'aria-invalid': info.parsed.ok ? undefined : true, onChange: e => updateNumberDraft(name, e.target.value)}),
                    h('button', {type:'button', disabled: dis || (cur !== null && cur >= schema.maximum), 'aria-label':'Increase ' + museFieldLabel(name), onClick: () => bump(step)}, '+')),
                  (MUSE_UNITS[name] || name === 'min_gap_minutes') && h('span', {className:'muse-unit'}, name === 'min_gap_minutes' ? (cur === null ? 'min' : museGapText(cur)) : MUSE_UNITS[name])),
                h('p', {id: hintId, className:'muse-field-hint'}, museFieldHint(name, schema)));
            }
            const limitNode = name => {
              const info = fieldInfo[name], choices = museLimitChoices(name, info.schema), mode = museLimitMode(name, info.raw);
              const text = {none: name === 'topic_pause_after' ? 'Never' : 'No limit', upto: name === 'topic_pause_after' ? 'After' : 'Up to', off: name === 'topic_pause_after' ? 'Never' : 'Off'};
              const fallback = MUSE_SCALE[name] ? (museSavedValue(prefs, name) ? museSavedText(prefs, name) : '1')
                : String(MUSE_PACE.normal[name] || museSavedValue(prefs, name) || info.schema.default || 1);
              const pick = v => updateNumberDraft(name, v === 'none' ? noneRaw(name) : v === 'off' ? '0' : mode === 'upto' ? info.raw : fallback);
              const radios = choices.length > 1 && h('div', {role:'radiogroup', 'aria-label': museFieldLabel(name), className:'muse-limit'},
                ...choices.map(v => h('button', {key: v, type:'button', role:'radio', className:'muse-choice', 'aria-checked': mode === v, disabled, onClick: () => pick(v)}, text[v])));
              return setRow(name, museFieldLabel(name), MUSE_FIELD_HELP[name], [h(React.Fragment, {key:'n'}, numberControl(name, radios && mode !== 'upto')), radios], !info.parsed.ok && fieldError(name));
            };
            const plainNode = name => setRow(name, museFieldLabel(name), MUSE_FIELD_HELP[name] || '', numberControl(name), !fieldInfo[name].parsed.ok && fieldError(name));
            const draftPace = musePaceOf(Object.fromEntries(Object.keys(MUSE_PACE.normal).map(k => [k, hasField(k) && fieldInfo[k].parsed.ok ? fieldInfo[k].parsed.value : museSavedValue(prefs, k)])));
            const paceFields = Object.keys(MUSE_PACE.normal).filter(hasField);
            const paceNode = paceFields.length > 0 && setRow('pace', 'Pace', 'Quiet: one message a day at most, 4 h apart. Normal: up to 3, 3 h apart. Chatty: up to 6, 1 h apart.',
              seg('Pace', [['quiet', 'Quiet'], ['normal', 'Normal'], ['chatty', 'Chatty'], ['custom', 'Custom']], draftPace,
                v => { if (v !== 'custom') paceFields.forEach(k => updateNumberDraft(k, MUSE_PACE[v][k] === null ? noneRaw(k) : String(MUSE_PACE[v][k]))); }, 'radio', disabled));
            const LIMITS = ['daily_max', 'token_daily_max', 'ordinary_per_day', 'time_sensitive_per_day', 'urgent_per_day', 'topic_pause_after'];
            // currency last; Background provider just before Background model (pick where it runs, then the model)
            const at = n => n === 'subscription_currency' ? Infinity : deliveryFields.indexOf(n === 'background_provider' && deliveryFields.includes('background_model') ? 'background_model' : n) - (n === 'background_provider' ? .5 : 0);
            const muchFields = deliveryFields.filter(n => !/^(start|end)_(hour|minute)$/.test(n)).sort((a, b) => at(a) - at(b));
            const textNode = name => {
              const hint = name === 'background_model' && modelState.hint && 'muse-pref-' + name + '-hint', err = !fieldInfo[name].parsed.ok && 'muse-pref-' + name + '-error';
              return setRow(name, museFieldLabel(name), MUSE_FIELD_HELP[name], [
                h('span', {key:'t', className:'muse-field muse-text'}, h('input', {id:'muse-pref-' + name, className:'muse-input', type:'text', value: fieldInfo[name].raw, maxLength: 200, disabled,
                  placeholder:'Same as chat', autoComplete:'off', spellCheck: false,
                  'aria-label': museFieldLabel(name), 'aria-invalid': err ? true : undefined,
                  'aria-describedby': [hint, err].filter(Boolean).join(' ') || undefined,
                  onChange: e => updateNumberDraft(name, e.target.value)})),
                hint && h('p', {key:'h', id: hint, className:'muse-small'}, 'Model list unavailable; type the id.')], err && fieldError(name));
            };
            // Provider: a native select of the signed-in providers; a saved one that is not (or not yet) listed stays choosable.
            const providerNode = () => {
              const value = fieldInfo.background_provider.raw.trim();
              const listed = mData ? mData.providers.filter(p => p && p.id && (p.current || (Array.isArray(p.models) && p.models.length))) : [];
              const extra = [...new Set([value, museSavedText(prefs, 'background_provider')])].filter(v => v && !listed.some(p => p.id === v));
              return setRow('background_provider', museFieldLabel('background_provider'), 'Where the background model runs. Same as chat uses your main provider.',
                h('select', {id:'muse-pref-background_provider', className:'muse-select', value, disabled, 'aria-label': museFieldLabel('background_provider'),
                  onChange: e => {
                    // a model the old list offered and the new one does not is cleared; a typed id or one both offer stays
                    const next = e.target.value, m = draftText('background_model');
                    const drop = Boolean(m) && modelsOf(value).includes(m) && !modelsOf(next).includes(m);
                    updateValueDrafts({background_provider: next, ...(drop ? {background_model: ''} : {})});
                    setCombo(c => ({...c, cleared: drop ? {id: m, provider: next} : null}));
                  }},
                  h('option', {key:'', value:''}, 'Same as chat (default)'),
                  ...listed.map(p => h('option', {key: p.id, value: p.id}, (p.label || p.id) + (p.current ? ' (main)' : ''))),
                  ...extra.map(v => h('option', {key: v, value: v}, v + (mData ? ' (not signed in)' : '')))));
            };
            // Model: the WAI-ARIA 1.2 editable combobox (list autocomplete); focus stays in the input, rows are aria-activedescendant.
            const comboNode = () => {
              const info = fieldInfo.background_model, value = info.raw, current = value.trim(), provider = draftText('background_provider');
              const main = mData ? mData.main : {}, listProv = provider || main.provider || '', label = provLabel(listProv), loading = !mData;
              const open = combo.open && !disabled, q = open && combo.query !== null ? combo.query.trim() : '', lq = q.toLowerCase();
              const all = modelsOf(provider), hits = all.filter(m => m.toLowerCase().includes(lq)), p = provOf(provider);
              // an exact id first (so "gpt-4" + Enter never takes gpt-4-turbo), then prefix matches, then Hermes's order
              const rank = m => m.toLowerCase() === lq ? 0 : m.toLowerCase().startsWith(lq) ? 1 : 2;
              // shortcut: renders the first 100 matches, add virtualisation if a provider lists more
              const shown = hits.sort((a, b) => rank(a) - rank(b)).slice(0, 100);  // sort is stable
              const rows = [...(!q && !loading ? [{kind: 'chat', id: ''}] : []), ...shown.map(id => ({kind: 'model', id})), ...(q && !all.includes(q) ? [{kind: 'use', id: q}] : [])];
              const selected = r => r.kind === 'chat' ? !current && !provider : r.kind === 'model' && r.id === current;
              const act = combo.active < rows.length ? combo.active : -1, last = rows.length - 1, sel = rows.findIndex(selected);
              const total = Math.max(p && typeof p.total === 'number' ? p.total : 0, all.length);
              comboSay.current = loading ? 'Loading models' : q && !shown.length ? 'No match. Enter uses ' + q : shown.length + ' models';
              // opened without typing: the whole list, the current value active (the first model when a provider waits for one)
              const startAt = !rows.length ? -1 : provider && !current && rows.length > 1 ? 1 : Math.max(sel, 0);
              const openList = active => setCombo(c => ({...c, open: true, query: null, active}));
              const close = () => setCombo(c => c.open ? {...c, open: false, query: null, active: -1} : c);
              const choose = r => {
                if (r.kind === 'chat') updateValueDrafts({background_model: '', background_provider: ''});
                else updateNumberDraft('background_model', r.id);
                setCombo(c => ({...c, open: false, query: null, active: -1, cleared: null}));
              };
              const onKeyDown = e => {
                if (e.isComposing) return;
                const k = e.key, move = i => { e.preventDefault(); setCombo(c => ({...c, active: Math.max(0, Math.min(last, i))})); };
                if (!open) {
                  if (k === 'ArrowDown') { e.preventDefault(); openList(e.altKey ? -1 : startAt); }
                  else if (k === 'ArrowUp' && !e.altKey) { e.preventDefault(); openList(last); }
                  else if (k === 'Escape') updateNumberDraft('background_model', combo.focusValue);
                } else if (k === 'Escape' || (k === 'ArrowUp' && e.altKey)) { e.preventDefault(); close(); }
                else if (k === 'ArrowDown') move(act + 1);
                else if (k === 'ArrowUp') move(act - 1);
                else if (k === 'PageDown') move(act + 10);
                else if (k === 'PageUp') move(act - 10);
                else if (k === 'Enter') { e.preventDefault(); if (act >= 0) choose(rows[act]); else close(); }
              };
              const keep = e => e.preventDefault();  // the list (rows, notes, padding, scrollbar) and the chevron never take focus from the input
              const chatSub = provider ? 'also sets the provider back' : main.model ? main.model + ' on ' + main.provider : '';
              const tick = icon([h('path', {key:'p', d:'M3 8.5l3 3 7-7'})]);
              return setRow('background_model', museFieldLabel('background_model'), MUSE_FIELD_HELP.background_model,
                h('div', {className:'muse-combo'},
                  icon([h('circle', {key:'c', cx:7, cy:7, r:4.5}), h('path', {key:'p', d:'M10.5 10.5L14 14'})]),
                  h('label', {htmlFor:'muse-pref-background_model', className:'muse-sr'}, museFieldLabel('background_model')),
                  h('input', {id:'muse-pref-background_model', ref: comboInput, className:'muse-input', type:'text', role:'combobox', 'aria-autocomplete':'list',
                    'aria-expanded': open, 'aria-controls':'muse-model-list', 'aria-activedescendant': open && act >= 0 ? 'muse-model-opt-' + act : undefined,
                    'aria-invalid': info.parsed.ok ? undefined : true, 'aria-describedby': info.parsed.ok ? undefined : 'muse-pref-background_model-error',
                    value, maxLength: 200, placeholder: provider ? 'Pick a model' : 'Same as chat', autoComplete:'off', spellCheck: false, disabled, onKeyDown,
                    onChange: e => { updateNumberDraft('background_model', e.target.value); setCombo(c => ({...c, open: true, query: e.target.value, active: 0, cleared: null})); },
                    onFocus: e => {
                      setCombo(c => ({...c, focusValue: value}));
                      const view = e.target && e.target.ownerDocument && e.target.ownerDocument.defaultView;  // phone: room for the list above the keyboard
                      if (view && view.matchMedia && view.matchMedia('(max-width:760px)').matches && e.target.scrollIntoView) e.target.scrollIntoView({block: 'start'});
                    },
                    onBlur: close}),
                  h('button', {type:'button', className:'muse-combo-btn', tabIndex: -1, 'aria-label':'Show models', 'aria-controls':'muse-model-list', 'aria-expanded': open, disabled,
                    onMouseDown: keep, onClick: () => { if (open) close(); else { openList(startAt); if (comboInput.current) comboInput.current.focus(); } }},
                    icon([h('path', {key:'p', d:'M4 6l4 4 4-4'})])),
                  open && h('div', {className:'muse-combo-pop', onMouseDown: keep},
                    loading ? h('p', {className:'muse-combo-note'}, 'Loading models from Hermes…')
                      : q && !shown.length && h('p', {className:'muse-combo-note'}, 'No ' + label + ' model matches “' + q + '”.'),
                    h('ul', {id:'muse-model-list', className:'muse-combo-list', role:'listbox', 'aria-label': label ? 'Models on ' + label : 'Models'},
                      ...rows.map((r, i) => {
                        const at = r.kind === 'model' && lq ? r.id.toLowerCase().indexOf(lq) : -1;
                        return h('li', {key: r.kind + ':' + r.id, id:'muse-model-opt-' + i, role:'option', 'aria-selected': selected(r), className: i === act ? 'active' : undefined,
                          onClick: () => choose(r)},
                          r.kind === 'chat' ? h('span', {className:'muse-combo-id'}, 'Same as chat (default)', chatSub && h('small', null, chatSub))
                            : r.kind === 'use' ? h('span', {className:'muse-combo-id'}, 'Use “' + r.id + '”', h('small', null, loading ? 'Saves it as typed' : 'Not in the list; Muse saves it as typed'))
                            : h('span', {className:'muse-combo-id'}, ...(at < 0 ? [r.id] : [r.id.slice(0, at), h('mark', {key:'m'}, r.id.slice(at, at + lq.length)), r.id.slice(at + lq.length)])),
                          r.kind === 'model' && r.id === main.model && listProv === main.provider && h('span', {className:'muse-badge'}, 'Chat model'),
                          selected(r) && tick);
                      })),
                    !q && !loading && total > shown.length && h('p', {className:'muse-combo-note'}, 'Showing ' + shown.length + ' of ' + total + '. Type any id to use another.')),
                  h('span', {id:'muse-model-status', className:'muse-sr', role:'status'}, open ? combo.say : '')),
                !info.parsed.ok && fieldError('background_model'));
            };
            const currencyNode = name => setRow(name, 'Subscription currency', 'Used when a subscription has no currency. Totals are never converted.',
              h('select', {id:'muse-pref-' + name, className:'muse-select', value: fieldInfo[name].raw, disabled, 'aria-label':'Subscription currency',
                onChange: e => updateNumberDraft(name, e.target.value)},
                ...[...new Set([fieldInfo[name].raw, museSavedText(prefs, name), ...MUSE_CURRENCIES].filter(Boolean))].map(c => h('option', {key: c, value: c}, c))));
            const muchNode = name => fieldInfo[name].kind === 'choice' ? currencyNode(name) : fieldInfo[name].kind === 'text' ? (modelState.status === 'off' ? textNode(name) : name === 'background_provider' ? providerNode() : comboNode()) : fieldInfo[name].kind === 'topics' ? setRow(name, museFieldLabel(name), null, renderDeliveryField(name))
              : LIMITS.includes(name) ? limitNode(name) : plainNode(name);
            const dirtyCount = Object.keys(deliveryChanges).length + Object.values(fieldInfo).filter(i => i.kind === 'number' && i.dirty && !i.parsed.ok).length
              + Object.values(times).filter(t => t.typedBad).length;
            const deliveryCard = showDelivery && h('section', {className:'muse-delivery', 'aria-label':'Proactive delivery'},
              h('div', {className:'muse-card'}, paceNode, ...muchFields.map(muchNode),
                muchFields.length === 0 && h('p', {className:'muse-sub'}, 'Your waking hours above save with this button.')),
              alertNode('delivery'),
              h('div', {className:'muse-savebar' + (deliveryDirty ? ' dirty' : '')},
                h('span', {className:'muse-help'}, (fieldInfo.subscription_currency ? 'Hours, limits and currency' : 'Hours and limits') + ' save with this button. Switches save right away.'),
                deliveryDirty && badge('Unsaved changes', 'warn', {role:'status'}),
                deliveryDirty && h('span', {className:'muse-small'}, settingsDirtyCount(dirtyCount)),
                button('Discard', () => discardDeliveryDrafts(), disabled || !deliveryDirty),
                button('Save', () => { saveSettings(deliveryChanges); }, disabled || deliveryInvalid || !deliveryDirty, 'primary')));
            let fenceCard = null;
            if (showFence) {
              // A draft outlives revision bumps (a switch saved on this page) only while the fence fields it was staged against are
              // unchanged; if chat or another tab changed any of them, it is dropped so it can never re-widen them.
              const key = settingsCurrent.identity;
              const base = JSON.stringify([...MUSE_FENCE_FIELDS, 'fence_hq', 'checks'].map(n => museSavedValue(prefs, n)));
              const mine = fenceState && fenceState.key === key ? fenceState : null;
              const fenceStale = Boolean(mine && mine.base !== base);
              const fd = mine && !fenceStale ? mine.draft : museFenceInitial(prefs, fenceCatalog);
              const setFence = patch => setFenceState({key, base, draft: {...fd, ...patch}});
              const toggle = (list, value) => list.includes(value) ? list.filter(v => v !== value) : [...list, value];
              const fenceChanges = museFenceChanges(fd, prefs, fenceCatalog), fenceDirty = Object.keys(fenceChanges).length > 0;
              const addedNames = new Set(fd.tools.map(t => t.name)), refused = (Array.isArray(fenceCatalog.refused) ? fenceCatalog.refused : []).filter(t => t && !addedNames.has(t.name));
              const form = fd.form, toolForm = fd.toolForm, setForm = patch => setFence({form: {...form, ...patch, error: null}});
              const jobBoxes = (id, legend, jobs, onChange) => h('fieldset', {id, className:'muse-fieldset'},
                h('legend', null, breakable(legend)),
                ...fenceCatalog.jobs.map(job => h('label', {key: job, className:'muse-check'},
                  h('input', {type:'checkbox', checked: jobs.includes(job), disabled, 'aria-label': legend + ': ' + job,
                    onChange: () => onChange(museFenceOrder(fenceCatalog, toggle(jobs, job)))}), ' ' + job)));
              const fieldError = name => form.error && form.error.field === name ? form.error : null;
              const formField = (name, label, hint, control, err = fieldError(name)) => {
                const id = 'muse-fence-' + name;
                return h('div', {key: name, className:'muse-field'},
                  h('label', {htmlFor: id, className:'muse-field-label'}, label),
                  control(id, hint ? id + '-hint' + (err ? ' ' + id + '-error' : '') : (err ? id + '-error' : undefined), Boolean(err)),
                  hint && h('p', {id: id + '-hint', className:'muse-field-hint'}, hint),
                  err && h('p', {id: id + '-error', role:'alert', className:'muse-field-error'}, err.message));
              };
              const text = (name, label, hint) => formField(name, label, hint, (id, describedBy, invalid) =>
                h('input', {id, className:'muse-input', type:'text', value: form[name], disabled, ref: name === 'name' ? focusRef('fence:form') : undefined,
                  'aria-describedby': describedBy, 'aria-invalid': invalid ? true : undefined, onChange: e => setForm({[name]: e.target.value})}));
              const taken = [...fenceCatalog.builtins.map(b => b.name), ...fd.commands.filter((c, i) => i !== form?.edit).map(c => c.name)];
              const submit = () => {
                const parsed = museFenceParse(form, fenceCatalog, taken);
                if (parsed.error) { setFence({form: {...form, error: parsed.error}}); return; }
                const commands = form.edit === undefined ? [...fd.commands, parsed.entry] : fd.commands.map((c, i) => i === form.edit ? parsed.entry : c);
                setFence({commands, form: null});
              };
              const fenceSum = museFenceSummary(fd, fenceCatalog, fenceCatalog.refused);
              const fenceOpen = folds.fence !== undefined ? folds.fence : !fd.on || Boolean(settingsCurrent.fenceSaved) || fenceDirty;
              fenceCard = h('details', {className:'muse-disclose muse-card', open: fenceOpen, onToggle: e => { if (e && e.currentTarget && e.target !== e.currentTarget) return; const o = Boolean(e && e.target && e.target.open); if (o !== fenceOpen) setFolds(f => ({...f, fence: o})); }},
                h('summary', null, icon([h('path', {key:'p', d:'M6 3l5 5-5 5'})]), h('span', {className:'muse-h3'}, 'Background job permissions'),
                  h('span', {className:'muse-small'}, fd.on ? fenceSum.text : badge(fenceSum.text, 'danger'), fenceSum.refused ? ' · ' + fenceSum.refused + ' refused recently' : '')),
                h('div', {className:'muse-disclose-body'},
              h('section', {className:'muse-fence', 'aria-label':'Background job permissions', 'aria-describedby':'muse-fence-warning'},
                h('p', {id:'muse-fence-warning', className:'muse-sub'}, 'These commands and tools run unattended in Muse\'s background jobs, on the content of your mail and the web, with nobody watching. Allow only commands and tools that read and never change anything. Muse refuses shells, inline code and commands or tools that send, delete or write.'),
                settingsCurrent.fenceSaved && h('p', {role:'status', className:'muse-sub'}, 'Saved. These commands and tools run unattended in Muse\'s background jobs, on the content of your mail and the web, with nobody watching. Remove any you do not recognize. Chat can only narrow them; adding or widening, or turning the fence off, is done here.'),
                h('div', {className:'muse-toggle-row'}, h('label', {className:'muse-toggle'},
                  h('span', {className:'muse-set-label'}, 'Keep background jobs read-only'),
                  h('input', {id:'muse-fence-on', type:'checkbox', role:'switch', checked: fd.on, disabled,
                    'aria-label':'Keep background jobs read-only', 'aria-describedby': fd.on ? undefined : 'muse-fence-off',
                    onChange: () => setFence({on: !fd.on})}))),
                !fd.on && h('p', {id:'muse-fence-off', role:'alert', className:'muse-danger-note'}, 'Off: Muse\'s background jobs may use every tool Hermes gives them, including shell, file writes and messages, unattended. The lists below apply only while this is on.'),
                // One fold per catalog family (its switch, else its kind), so a new family shows with its own count.
                ...[...new Set(fenceCatalog.builtins.map(b => b.switch || b.kind || 'command'))].map(family => {
                  const list = fenceCatalog.builtins.filter(b => (b.switch || b.kind || 'command') === family);
                  const title = {command: 'Built-in read commands', tool: 'Built-in read tools (phone)', fence_hq: 'Hermes HQ app device reads'}[family] || family;
                  const hq = family === 'fence_hq', hqSwitch = hq && writes.includes('fence_hq') && fieldSchemas.fence_hq;
                  const familyOff = hq && !fd.hq, on = list.filter(b => fd.allow.includes(b.name)).length;
                  return h('details', {key: family, className:'muse-disclose'},
                    h('summary', null, icon([h('path', {key:'p', d:'M6 3l5 5-5 5'})]), h('span', {className:'muse-h3'}, title),
                      h('span', {className:'muse-small'}, familyOff ? 'Off' : on + ' of ' + list.length + ' on')),
                    h('div', {className:'muse-disclose-body'},
                    hqSwitch && h('div', {className:'muse-toggle-row'}, h('label', {className:'muse-toggle'},
                      h('span', {className:'muse-set-label muse-sr'}, 'Hermes HQ app device reads'),
                      h('span', {id:'muse-fence-hq-desc', className:'muse-help'}, 'Lets background jobs read the phone through the Hermes HQ app. Off by default, so it never clashes with the official phone tools.'),
                      h('span', {className:'muse-state muse-switch-state muse-quiet'}, fd.hq ? 'On' : 'Off'),
                      h('input', {id:'muse-fence-hq', type:'checkbox', role:'switch', checked: fd.hq, disabled, 'aria-describedby':'muse-fence-hq-desc', onChange: () => {
                        // An explicit allow list would leave every HQ tool off; switching on ticks them too (switching off leaves them).
                        const hqNames = list.map(b => b.name), names = fenceCatalog.builtins.map(b => b.name);
                        setFence(!fd.hq && Array.isArray(museSavedValue(prefs, 'fence_allow'))
                          ? {hq: true, allow: names.filter(n => fd.allow.includes(n) || hqNames.includes(n))} : {hq: !fd.hq});
                      }}))),
                    h('ul', {className:'muse-list', 'aria-label': title}, ...list.map(b => {
                      const jobs = fd.jobs[b.name] || [];
                      return h('li', {key: b.name, className:'muse-row'},
                        h('label', null, h('input', {id:'muse-fence-b-' + b.name, type:'checkbox', checked: fd.allow.includes(b.name), disabled,
                          'aria-label':'Allow ' + b.command, onChange: () => setFence({allow: fenceCatalog.builtins.map(x => x.name).filter(n => toggle(fd.allow, b.name).includes(n))})}), ' ', h('code', null, breakable(b.command))),
                        h('details', null, h('summary', null, 'Jobs: ' + (jobs.length ? jobs.join(', ') : 'none')),
                          jobBoxes('muse-fence-bj-' + b.name, b.command, jobs, next => setFence({jobs: {...fd.jobs, [b.name]: next}}))));
                    }))));
                }),
                h('div', {className:'muse-fence-head'}, h('h4', null, 'Commands you added'),
                  !form && button('Add command', () => setFence({form: museFenceForm(null, fenceCatalog)}), disabled)),
                h('p', {className:'muse-help'}, 'The built-in commands above are examples for common tools (Google, himalaya, remindctl, the phone). Whatever mail, calendar or task tool you use, add its read-only command here, or add a read-only tool by name.'),
                fd.commands.length === 0 ? h('p', {className:'muse-sub'}, 'No commands added.') :
                  h('ul', {className:'muse-list', 'aria-label':'Commands you added'}, ...fd.commands.map((c, i) => h('li', {key: c.name, className:'muse-row'},
                    h('strong', null, breakable(c.name)), ' ', h('code', null, breakable(c.program.join(' '))),
                    h('span', {className:'muse-sub'}, ' · ' + ((c.jobs || fenceCatalog.command_jobs).join(', ') || 'no job') + (c.enabled === false ? ' · off' : '')),
                    h('label', null, h('input', {type:'checkbox', checked: c.enabled !== false, disabled, 'aria-label':'Enable ' + c.name,
                      onChange: () => setFence({commands: fd.commands.map((x, j) => j === i ? {...x, enabled: x.enabled === false} : x)})}), ' On'),
                    button('Edit', () => setFence({form: {...museFenceForm(c, fenceCatalog), edit: i}}), disabled, 'secondary', {'aria-label':'Edit ' + c.name}),
                    button('Remove', () => setFence({commands: fd.commands.filter((x, j) => j !== i), form: null}), disabled, 'secondary', {'aria-label':'Remove ' + c.name})))),
                form && h('div', {className:'muse-fence-form', role:'group', 'aria-label':'Command entry'},
                  text('name', 'Name', 'Letters a-z, digits, _ . - (for example mail.unread).'),
                  text('program', 'Command words', 'The start of the command, word by word, for example: himalaya envelope list'),
                  text('min', 'Fewest positional arguments', null),
                  text('max', 'Most positional arguments', 'Whole numbers, at most ' + fenceCatalog.rules.max_args + '.'),
                  formField('flags', 'Flags', 'One per line: the flag, then none (a switch), number or text, for example --page-size number.', (id, describedBy, invalid) =>
                    h('textarea', {id, className:'muse-input', rows: 3, value: form.flags, disabled, 'aria-describedby': describedBy,
                      'aria-invalid': invalid ? true : undefined, onChange: e => setForm({flags: e.target.value})})),
                  text('required', 'Required flags', 'Flags from the list above, separated by spaces.'),
                  jobBoxes('muse-fence-jobs', 'Jobs for ' + (form.name || 'this command'), form.jobs, next => setForm({jobs: next})),
                  fieldError('jobs') && h('p', {role:'alert', className:'muse-field-error'}, fieldError('jobs').message),
                  h('label', {className:'muse-check'}, h('input', {type:'checkbox', checked: form.enabled, disabled, 'aria-label':'Entry on',
                    onChange: () => setForm({enabled: !form.enabled})}), ' On'),
                  h('div', {className:'muse-manage-actions'}, button(form.edit === undefined ? 'Add to list' : 'Update entry', submit, disabled, 'primary'),
                    button('Cancel entry', () => setFence({form: null}), disabled))),
                h('div', {className:'muse-fence-head'}, h('h4', null, 'Tools you added'),
                  !toolForm && button('Add read tool', () => setFence({toolForm: {name: '', args: '', jobs: museFenceOrder(fenceCatalog, fenceCatalog.command_jobs), error: null}}), disabled)),
                fd.tools.length === 0 ? h('p', {className:'muse-sub'}, 'No tools added.') :
                  h('ul', {className:'muse-list', 'aria-label':'Tools you added'}, ...fd.tools.map((t, i) => h('li', {key: t.name, className:'muse-row'},
                    h('code', null, breakable(t.name)), h('span', {className:'muse-sub'}, ' · ' + ((t.jobs || fenceCatalog.command_jobs).join(', ') || 'no job')
                      + (t.args && Object.keys(t.args).length ? ' · requires ' + Object.entries(t.args).map(([k, v]) => k + '=' + JSON.stringify(v)).join(', ') : '')),
                    button('Remove', () => setFence({tools: fd.tools.filter((x, j) => j !== i)}), disabled, 'secondary', {'aria-label':'Remove tool ' + t.name})))),
                toolForm && h('div', {className:'muse-fence-form', role:'group', 'aria-label':'Tool entry'},
                  h('div', {className:'muse-field'},
                    h('label', {htmlFor:'muse-fence-tool', className:'muse-field-label'}, 'Tool name'),
                    h('input', {id:'muse-fence-tool', className:'muse-input', type:'text', value: toolForm.name, disabled, ref: focusRef('fence:tool'),
                      'aria-describedby': 'muse-fence-tool-hint' + (toolForm.error ? ' muse-fence-tool-error' : ''), 'aria-invalid': toolForm.error ? true : undefined,
                      onChange: e => setFence({toolForm: {...toolForm, name: e.target.value, error: null}})}),
                    h('p', {id:'muse-fence-tool-hint', className:'muse-field-hint'}, 'The exact name of a tool that only reads, for example mcp_notes_search.'),
                    museFenceToolWarning(toolForm.name.trim(), fenceCatalog.rules) && h('p', {id:'muse-fence-tool-warning', role:'status', className:'muse-field-hint'}, museFenceToolWarning(toolForm.name.trim(), fenceCatalog.rules)),
                    toolForm.error && h('p', {id:'muse-fence-tool-error', role:'alert', className:'muse-field-error'}, toolForm.error)),
                  h('div', {className:'muse-field'},
                    h('label', {htmlFor:'muse-fence-tool-args', className:'muse-field-label'}, 'Required arguments (optional)'),
                    h('textarea', {id:'muse-fence-tool-args', className:'muse-input', rows: 2, value: toolForm.args || '', disabled, 'aria-describedby': 'muse-fence-tool-args-hint',
                      onChange: e => setFence({toolForm: {...toolForm, args: e.target.value, error: null}})}),
                    h('p', {id:'muse-fence-tool-args-hint', className:'muse-field-hint'}, 'One per line: the argument name, then the value every call must carry, for example notify_when_ready false. A call without them is refused.')),
                  jobBoxes('muse-fence-tool-jobs', 'Jobs for ' + (toolForm.name || 'this tool'), toolForm.jobs, next => setFence({toolForm: {...toolForm, jobs: next}})),
                  h('div', {className:'muse-manage-actions'}, button('Add tool', () => {
                    const name = toolForm.name.trim(), error = museFenceToolProblem(name, fenceCatalog.rules, [...fenceCatalog.builtins.map(b => b.name), ...fd.tools.map(t => t.name)]);
                    const parsed = museFenceArgs(toolForm.args || '', fenceCatalog.rules);
                    if (error || parsed.error) { setFence({toolForm: {...toolForm, error: error || parsed.error}}); return; }
                    setFence({tools: [...fd.tools, {name, jobs: toolForm.jobs, ...(Object.keys(parsed.args).length ? {args: parsed.args} : {})}], toolForm: null});
                  }, disabled, 'primary'), button('Cancel tool', () => setFence({toolForm: null}), disabled))),
                // F11 checks: `how` is one of the reads the patrol may use under the SAVED permissions (GET /settings fence.reads)
                // shortcut: a command or tool added in this unsaved draft is not offered until saved; offer the draft's too if users ask.
                ...(canEdit('checks') ? (() => {
                  const reads = Array.isArray(fenceCatalog.reads) ? fenceCatalog.reads : [], cf = fd.checkForm;
                  const setCheck = patch => setFence({checkForm: {...cf, ...patch, error: null}});
                  const err = name => cf && cf.error && cf.error.field === name ? cf.error : null;
                  const input = (name, key, label, hint, extra) => formField(name, label, hint, (id, describedBy, invalid) =>
                    h('input', {id, className:'muse-input', type:'text', value: cf[key], disabled, ref: key === 'name' ? focusRef('fence:check') : undefined, ...extra,
                      'aria-describedby': describedBy, 'aria-invalid': invalid ? true : undefined, onChange: e => setCheck({[key]: e.target.value})}), err(name));
                  const saveCheck = () => {
                    const parsed = museCheckParse(cf, fd.checks.filter((c, i) => i !== cf.edit).map(c => c.name));
                    if (parsed.error) { setFence({checkForm: {...cf, error: parsed.error}}); return; }
                    setFence({checks: cf.edit === undefined ? [...fd.checks, parsed.entry] : fd.checks.map((c, i) => i === cf.edit ? parsed.entry : c), checkForm: null});
                  };
                  return [
                    h('div', {key:'ch', className:'muse-fence-head'}, h('h4', null, 'Checks'),
                      !cf && button('Add check', () => setFence({checkForm: museCheckForm(null)}), disabled || fd.checks.length >= 10)),
                    h('p', {key:'cd', className:'muse-sub'}, 'Things the patrol reads on a schedule, such as disk use, with a read it may already use. A reading past a limit reaches you as a notice; Muse never fixes anything. Up to 10.'),
                    fd.checks.length === 0 ? h('p', {key:'cn', className:'muse-sub'}, 'No checks.') :
                      h('ul', {key:'cl', className:'muse-list', 'aria-label':'Checks'}, ...fd.checks.map((c, i) => h('li', {key: c.name, className:'muse-row'},
                        h('strong', null, breakable(c.name)), ' ', h('code', null, breakable(c.how)),
                        h('span', {className:'muse-sub'}, ' · every ' + (c.every_hours ?? 24) + ' h' + (typeof c.above === 'number' ? ' · above ' + c.above : '')
                          + (typeof c.below === 'number' ? ' · below ' + c.below : '') + (reads.includes(c.how) ? '' : ' · its read is not allowed now, so it is skipped')),
                        button('Edit', () => setFence({checkForm: {...museCheckForm(c), edit: i}}), disabled, 'secondary', {'aria-label':'Edit check ' + c.name}),
                        button('Remove', () => setFence({checks: fd.checks.filter((x, j) => j !== i), checkForm: null}), disabled, 'secondary', {'aria-label':'Remove check ' + c.name})))),
                    cf && h('div', {key:'cf', className:'muse-fence-form', role:'group', 'aria-label':'Check entry'},
                      input('check-name', 'name', 'Name', 'Letters a-z, digits and -, for example disk-root.'),
                      formField('check-how', 'Read', reads.length ? 'A read the patrol may use; add more above and save first.' : 'The patrol may use no read yet: add a command or tool above and save first.',
                        (id, describedBy, invalid) => h('select', {id, className:'muse-select', value: cf.how, disabled, 'aria-describedby': describedBy,
                          'aria-invalid': invalid ? true : undefined, onChange: e => setCheck({how: e.target.value})},
                          h('option', {value: ''}, 'Choose a read'), ...[...new Set([...reads, ...(cf.how ? [cf.how] : [])])].map(r => h('option', {key: r, value: r}, r))), err('check-how')),
                      input('check-hint', 'hint', 'What to read', 'At most 200 characters, for example percent used on /.', {maxLength: 200}),
                      input('check-every', 'every', 'Every (hours)', 'A whole number from 1 to 168.', {inputMode: 'numeric'}),
                      input('check-above', 'above', 'Tell me above', 'A number, or empty for no limit.', {inputMode: 'decimal'}),
                      input('check-below', 'below', 'Tell me below', 'A number, or empty for no limit.', {inputMode: 'decimal'}),
                      h('div', {className:'muse-manage-actions'}, button(cf.edit === undefined ? 'Add to checks' : 'Update check', saveCheck, disabled, 'primary'),
                        button('Cancel check', () => setFence({checkForm: null}), disabled)))];
                })() : []),
                refused.length ? h('div', null,
                  h('h4', null, 'Refused recently'),
                  h('p', {className:'muse-sub'}, 'Tools your background jobs called in the last 7 days that Muse refused. Allow one only if it only reads; this fills the form above and saves nothing until you save.'),
                  h('ul', {className:'muse-list', 'aria-label':'Refused recently'}, ...refused.map(t => h('li', {key: t.name, className:'muse-row'},
                    h('code', null, breakable(t.name)), h('span', {className:'muse-sub'}, ' · refused ' + t.count + (t.count === 1 ? ' time' : ' times')),
                    button('Allow as read tool', () => setFence({toolForm: {name: t.name, args: '', jobs: museFenceOrder(fenceCatalog, fenceCatalog.command_jobs), error: null}}), disabled, 'secondary', {'aria-label':'Allow ' + t.name + ' as read tool'}))))) : null,
                h('h4', null, 'Web access'),
                jobBoxes('muse-fence-web', 'Jobs that may use the web', fd.web, next => setFence({web: next})),
                fenceStale && h('div', {className:'muse-empty muse-alert', role:'alert'}, h('strong', null, 'Changed elsewhere'),
                  'Permissions changed in chat or another tab, so your unsaved edits were dropped. The current values are shown.'),
                alertNode('fence'),
                h('div', {className:'muse-savebar' + (fenceDirty ? ' dirty' : '')},
                  h('span', {className:'muse-help'}, 'Permission edits save with this button. Chat can only narrow them.'),
                  fenceDirty && badge('Unsaved permission changes', 'warn', {role:'status'}),
                  button('Discard changes', () => setFenceState(null), disabled || !fenceDirty),
                  button('Save permissions', () => saveSettings(fenceChanges), disabled || !fenceDirty, 'primary')))));
            }
            let advancedCard = null;
            {
              const switches = MUSE_ADVANCED.filter(f => writes.includes(f[0]) && fieldSchemas[f[0]]), modes = MUSE_ADVANCED_MODES.filter(f => writes.includes(f[0]) && fieldSchemas[f[0]]);
              const texts = MUSE_ADVANCED_TEXT.filter(f => writes.includes(f[0]) && fieldSchemas[f[0]]);
              if (switches.length + modes.length + texts.length) {
                const mine = advState && advState.key === settingsCurrent.identity ? advState : null;
                const same = (a, b) => JSON.stringify(a) === JSON.stringify(b);
                const av = mine ? Object.fromEntries(Object.entries(mine.values).filter(([n]) => same(mine.saved[n], museSavedText(prefs, n)))) : {};
                const setAdv = patch => setAdvState(c => ({key: settingsCurrent.identity, saved: Object.fromEntries(texts.map(([n]) => [n, museSavedText(prefs, n)])), values: {...(c && c.key === settingsCurrent.identity ? c.values : av), ...patch}}));
                const advChanges = {}, advBad = {};
                for (const [name, , , max, extra] of texts) {
                  const whole = extra === true;
                  const raw = name in av ? av[name] : museSavedText(prefs, name), t = raw === null ? '' : String(raw).trim();  // null: Off picked on the bar
                  if (whole) { if (raw !== null && !(/^\d+$/.test(t) && +t >= 1 && +t <= max) && (name in av || t !== '')) advBad[name] = 'A whole number from 1 to ' + max + ', or Off.'; }
                  else if (t.length > max) advBad[name] = 'At most ' + max + ' characters.';
                  if (t !== museSavedText(prefs, name)) advChanges[name] = t === '' ? null : whole ? +t : t;
                }
                const advDirty = Object.keys(advChanges).length > 0, advInvalid = Object.keys(advBad).length > 0;
                const modeLabels = [['off', 'Off'], ['shadow', 'Dry run'], ['on', 'On']];
                advancedCard = h('details', {className:'muse-disclose muse-card', open: folds.advanced !== undefined ? folds.advanced : advDirty,
                  onToggle: e => { if (e && e.currentTarget && e.target !== e.currentTarget) return; const o = Boolean(e && e.target && e.target.open); setFolds(f => f.advanced === o ? f : {...f, advanced: o}); }},
                  h('summary', null, icon([h('path', {key:'p', d:'M6 3l5 5-5 5'})]), h('span', {className:'muse-h3'}, 'Advanced')),
                  h('div', {className:'muse-disclose-body muse-advanced'},
                    ...switches.map(([name, label, desc]) => toggleRow('muse-feature-' + name, name, label, desc, museSavedValue(prefs, name) === true)),
                    ...modes.map(([name, label, desc]) => setRow(name, label, desc, seg(label, modeLabels, museSavedValue(prefs, name), v => saveSettings({[name]: v}), 'radio', disabled, {className:'muse-seg muse-limit'}))),
                    ...texts.map(([name, label, desc, max, extra]) => {
                      const id = 'muse-pref-' + name, err = advBad[name], raw = name in av ? av[name] : museSavedText(prefs, name);
                      const attrs = {id, className:'muse-input', value: raw, disabled, 'aria-label': label, 'aria-invalid': err ? true : undefined,
                        'aria-describedby': err ? id + '-error' : undefined, onChange: e => setAdv({[name]: e.target.value})};
                      const errNode = err && h('p', {id: id + '-error', role:'alert', className:'muse-field-error'}, err);
                      if (extra !== true) return setRow(name, label, desc, h('span', {className:'muse-field muse-text'},
                        h('input', {...attrs, type:'text', maxLength: max + 50, placeholder: extra, autoComplete:'off', spellCheck: false})), errNode);
                      // the How much limit row: an Off | After bar, then the stepper [− 3 days +] (kept in place, hidden, while Off)
                      const off = raw === null || !(name in av) && String(raw).trim() === '', n = /^\d+$/.test(String(raw).trim()) ? +raw : null;  // a cleared box is not Off: only the Off segment (null) or a saved Off is
                      const fallback = museSavedText(prefs, name) || String(Number((prefs.defaults || {})[name]) || 3);
                      const bump = d => setAdv({[name]: String(Math.min(max, Math.max(1, (n === null ? +fallback : n) + d)))});
                      return setRow(name, label, desc, [
                        h('span', {key:'n', className:'muse-field' + (off ? ' muse-idle' : '')}, h('span', {className:'muse-limit'}, h('span', {className:'muse-stepper'},
                          h('button', {type:'button', disabled: disabled || off || (n !== null && n <= 1), 'aria-label':'Decrease ' + label, onClick: () => bump(-1)}, '−'),
                          h('input', {...attrs, value: raw === null ? '' : raw, type:'number', min: 1, max, step: 1, inputMode:'numeric', disabled: disabled || off}),
                          h('button', {type:'button', disabled: disabled || off || (n !== null && n >= max), 'aria-label':'Increase ' + label, onClick: () => bump(1)}, '+')),
                          h('span', {className:'muse-unit'}, 'days'))),
                        h(React.Fragment, {key:'c'}, seg(label, [['off', 'Off'], ['after', 'After']], off ? 'off' : 'after',
                          v => setAdv({[name]: v === 'off' ? null : off ? fallback : raw}), 'radio', disabled, {className:'muse-seg muse-limit'}))], errNode);
                    }),
                    texts.length > 0 && h('div', {className:'muse-savebar' + (advDirty ? ' dirty' : '')},
                      h('span', {className:'muse-help'}, 'The route, wording and goal days save with this button. Switches save right away.'),
                      advDirty && badge('Unsaved changes', 'warn', {role:'status'}),
                      button('Discard', () => setAdvState(null), disabled || !advDirty),
                      button('Save', () => saveSettings(advChanges), disabled || advInvalid || !advDirty, 'primary'))));
              }
            }
            const group = (id, title, help, ...kids) => h('section', {key: id, id: 'muse-g-' + id, className:'muse-group', 'aria-labelledby': 'muse-g-' + id + '-h'},
              h('div', {className:'muse-group-head'}, h('h2', {id: 'muse-g-' + id + '-h', className:'muse-h2', tabIndex: -1}, title), help && h('span', {className:'muse-small'}, help)), ...kids);
            // language and region: both save right away (a switch-like choice, nothing to type)
            const regionCard = showRegion && h('section', {className:'muse-region', 'aria-label':'Language and region'}, h('div', {className:'muse-card'},
              canEdit('clock') && setRow('clock', 'Clock', 'How Muse writes a time of day to you: 18:30 or 6:30 PM. Default keeps each message in its usual style (offers in 12-hour, the rest 24-hour).',
                seg('Clock style', [['', 'Default'], ['12h', '12-hour'], ['24h', '24-hour']], museSavedValue(prefs, 'clock') || '', v => saveSettings({clock: v === '' ? null : v}), 'radio', disabled)),
              canEdit('work_days') && (() => {
                const work = Array.isArray(museSavedValue(prefs, 'work_days')) ? museSavedValue(prefs, 'work_days') : [0, 1, 2, 3, 4];
                return setRow('work_days', 'Work days', 'Which days you work. Differs by country, e.g. Sun–Thu or Mon–Fri.',
                  h('div', {className:'muse-seg', role:'group', 'aria-label':'Work days'},
                    ...MUSE_WEEKDAYS.map((d, i) => {
                      const on = work.includes(i), next = (on ? work.filter(x => x !== i) : [...work, i]).sort((a, b) => a - b);
                      return h('button', {key: d, type:'button', 'aria-pressed': on, 'aria-label': d, disabled: disabled || next.length < 1, onClick: () => saveSettings({work_days: next})}, d.slice(0, 3));
                    })));
              })()));
            const groups = [
              (hoursNode || briefCard || timedCard) && ['when', 'When Muse reaches you', '', h('div', {key:'c', className:'muse-card'}, hoursNode, briefCard, timedCard)],
              briefingCard && ['briefing', 'Briefing', 'Switches save right away', briefingCard],
              deliveryCard && ['much', 'How much', '', deliveryCard],
              regionCard && ['region', 'Language and region', 'Saves right away', regionCard],
              featureRows.length > 0 && ['own', 'What Muse does on its own', 'Switches save right away', h('div', {key:'c', className:'muse-card'}, featuresCard)],
              advancedCard && ['advanced', 'Advanced', '', advancedCard],
              fenceCard && ['access', 'What background jobs may use', '', fenceCard],
            ].filter(Boolean);
            settingsNode = h('section', {className:'muse-card muse-manage', 'aria-label':'Muse settings', 'aria-busy': settingsCurrent.saving ? true : undefined},
              groups.length > 1 && h('nav', {className:'muse-jump', 'aria-label':'Settings sections'},
                ...groups.map(([id, title]) => h('a', {key: id, href: '#muse-g-' + id, onClick: e => { e.preventDefault(); jumpTo(id); }}, title))),
              alertNode('top'), ...groups.map(g => group(...g)));
          }
        }
      }
      const fold = (key, title, node) => node && h('details', {key, className:'muse-disclose'},
        h('summary', null, chevron(), h('span', {className:'muse-h3'}, title)), h('div', {className:'muse-disclose-body'}, node));
      const tools = [fold('learning', 'Learned quieting', learningCard(writes)), fold('ops', 'Controls and activity', opsCard(writes)),
        fold('browser', 'Read-only browser', browserCard()), helpCard()];
      return h(React.Fragment, null,
        summaryCard(writes, readySettings),
        seg('Manage views', [['today', 'Today'], ['settings', 'Settings']], manageView, setManageView, 'tab'),
        h('div', {role:'tabpanel', id:'muse-panel-today', 'aria-labelledby':'muse-tab-today', hidden: manageView !== 'today'}, todayNode(writes)),
        h('div', {role:'tabpanel', id:'muse-panel-settings', 'aria-labelledby':'muse-tab-settings', hidden: manageView !== 'settings'},
          settingsNode,
          h('p', {className:'muse-sub muse-group'}, 'Follow-ups, commitments, open loops and annual dates are in the ',
            h('button', {type:'button', className:'muse-link', onClick: () => { setGoalsView('commitments'); setTab('goals'); }}, 'Planner tab'), '.'),
          h('section', {id:'muse-g-tools', className:'muse-group', 'aria-labelledby':'muse-g-tools-h'},
            h('div', {className:'muse-group-head'}, h('h2', {id:'muse-g-tools-h', className:'muse-h2', tabIndex: -1}, 'Tools & help')),
            h('div', {className:'muse-card'}, ...tools))));
    };
    const chevron = () => icon([h('path', {key:'p', d:'M6 3l5 5-5 5'})]);
    const jumpTo = id => {
      const node = globalThis.document && globalThis.document.getElementById('muse-g-' + id + '-h');
      if (node) { node.scrollIntoView({block:'start'}); node.focus(); }
    };
    // R1: one line on how Muse reaches you, what comes next, health, and Brief me now.
    const summaryCard = (writes, data) => {
      const prefs = data && data.preferences && data.preferences.valid ? data.preferences : null;
      const kids = [];
      if (prefs) {
        const values = Object.fromEntries(['start_hour', 'start_minute', 'end_hour', 'end_minute', 'daily_max', 'brief', ...MUSE_FEATURES.map(f => f[0])].map(k => [k, museSavedValue(prefs, k)]));
        const t = museSummaryText(values, writes);
        const first = [t.hours && 'Muse reaches you ' + t.hours, t.perDay].filter(Boolean).join(', ');
        const line = [first, t.featuresTotal ? t.featuresOn + ' of ' + t.featuresTotal + ' features on' : ''].filter(Boolean).join(' · ');
        const next = values.brief === true && museNextBriefText(data.next_brief);
        kids.push(h('div', {key:'main'}, line && h('p', {className:'muse-summary-line'}, line + '.'),
          next && h('p', {className:'muse-help muse-summary-next'}, 'Next Briefing ' + next + '.'), healthChip()));
      } else kids.push(h('div', {key:'main'}, healthChip()));
      kids.push(checkinCard(writes));
      if (health && health.available !== false && (health.level === 'medium' || health.level === 'high')) {
        const items = (health.invariants || []).filter(f => f.level === 'high' || f.level === 'medium');
        const top = items.find(f => f.level === 'high') || items[0];
        kids.push(h('div', {key:'attn', className:'muse-attn ' + health.level, role:'alert'},
          icon(MUSE_TONE_ICONS[health.level === 'high' ? 'danger' : 'warn'].map((d, i) => h('path', {key: i, d}))),
          h('div', null, h('p', null, h('strong', null, health.level === 'high' ? 'Needs attention: ' : 'Worth a look: '), top ? top.detail : 'A health check reported a problem.'),
            top && top.fix && h('p', {className:'muse-help'}, 'Fix: ' + top.fix),
            items.length > 1 && h('details', null, h('summary', null, 'All health items (' + items.length + ')'),
              h('ul', null, ...items.map(f => h('li', {key: f.id}, f.level + ' ' + f.id + ': ' + f.detail + (f.fix ? ' — Fix: ' + f.fix : ''))))))));
      }
      return h('section', {className:'muse-summary', 'aria-label':'Muse at a glance'}, ...kids);
    };
    const healthChip = () => {
      if (!health) return null;
      if (health.available === false) return h('p', {className:'muse-small'}, 'No health check has run yet.');
      if (health.level === 'medium' || health.level === 'high') return null;
      return h('span', {className:'muse-chip-health ok'}, icon(MUSE_TONE_ICONS.ok.map((d, i) => h('path', {key: i, d}))),
        'Health OK · checked ' + new Date(health.generated_at).toLocaleString());
    };
    // R2: what needs the user, what comes next and the full notices list.
    const todayNode = writes => {
      const now = Date.now() / 1000;
      const ready = v => v && v.identity === manageIdentity && v.status === 'ready' ? v : null;
      const c = ready(commitments), l = ready(loops), n = ready(notices);
      const due = c ? museDueToday(c.items, now) : [];
      const loopsDue = l ? l.items.filter(x => x.state === 'open' && typeof (x.due_at || x.check_at) === 'number' && (x.due_at || x.check_at) < now + 2 * 86400) : [];
      const asks = n ? n.items.filter(x => x.kind === 'ask' && typeof x.sent_at === 'number' && x.sent_at >= now - 3 * 86400) : [];
      const cPending = Boolean(c && c.pendingId), lPending = Boolean(l && l.pending);
      const line = (key, title, meta, actions) => h('li', {key}, h('div', {className:'muse-item'},
        h('div', {className:'muse-item-head'}, h('span', {className:'muse-item-main'}, h('span', {className:'muse-row-title'}, title), h('span', {className:'muse-row-meta'}, meta))),
        actions && h('div', {className:'muse-item-actions'}, ...actions)));
      const needs = [
        ...due.map(x => line('c' + x.id, x.what || '(untitled)', (x.due_at < now ? 'Overdue · due ' : 'Due ') + museTime(x.due_at, true),
          museCanWrite(writes, 'commitments') && [button('Done', () => closeCommitment(x.id, 'done'), cPending, 'secondary', {key:'d', 'aria-label':'Done: ' + (x.what || '(untitled)')}),
            button('Drop', () => closeCommitment(x.id, 'dropped'), cPending, 'secondary', {key:'x', 'aria-label':'Drop: ' + (x.what || '(untitled)')})])),
        ...loopsDue.map(x => line('l' + x.id, x.what || '(untitled)', 'Open loop · ' + museTime(x.due_at || x.check_at, true),
          museCanWrite(writes, 'loops') && [button('Done', () => writeLoop(x.id, '', {state: 'resolved'}), lPending, 'secondary', {key:'d', 'aria-label':'Done: ' + (x.what || '(untitled)')}),
            button('Snooze 1 week', () => writeLoop(x.id, '', {snooze_until: Math.floor(now) + 7 * 86400}), lPending, 'secondary', {key:'s', 'aria-label':'Snooze 1 week: ' + (x.what || '(untitled)')})])),
        ...asks.map(x => line('a' + x.id, x.title || '(untitled)', 'Question from Muse · answer it in chat')),
      ];
      const loading = !c || !l || !n;
      const p = preview && preview.identity === manageIdentity ? preview.value : null, waiting = p && p.waiting;
      const o = ops && ops.identity === manageIdentity && ops.info ? ops.info : null, resting = o && Array.isArray(o.topics) ? o.topics : [];
      const settingsData = settings && settings.identity === manageIdentity && settings.status === 'ready' ? settings.data : null;
      const nextBrief = settingsData && settingsData.preferences && museSavedValue(settingsData.preferences, 'brief') === true && museNextBriefText(settingsData.next_brief);
      const coming = [
        nextBrief && ['brief', 'Briefing', nextBrief],
        waiting && waiting.notices > 0 && ['wait', plural(waiting.notices, 'notice') + ' waiting to send', 'Sent when quiet hours, limits and pacing allow.'],
        resting.length > 0 && ['rest', plural(resting.length, 'topic') + ' resting', resting.map(t => t.topic).join(', ')],
      ].filter(Boolean);
      const sent = n ? museSentToday(n.items, now).length : 0;
      return h('div', {className:'muse-today'},
        h('section', {className:'muse-card', 'aria-label':'Needs you', 'aria-busy': loading ? true : undefined},
          h('h3', {className:'muse-card-head'}, 'Needs you', needs.length > 0 && ' ', needs.length > 0 && h('span', {className:'muse-count'}, needs.length)),
          needs.length ? h('ul', {className:'muse-list'}, ...needs)
            : loading ? h('p', {role:'status', className:'muse-sub'}, 'Loading…')
            : empty('Nothing needs you right now', 'Reminders due today, open loops coming up and questions from Muse show here.'),
          due.length > 0 && h('button', {type:'button', className:'muse-link', onClick: () => { setGoalsView('commitments'); setTab('goals'); }}, 'All commitments in Planner')),
        h('section', {className:'muse-card', 'aria-label':'Coming up'},
          h('h3', {className:'muse-card-head'}, 'Coming up'),
          coming.length ? h('div', null, ...coming.map(([k, title, text]) => h('div', {key: k, className:'muse-next'}, chevron(), h('strong', null, title), h('span', {className:'muse-small'}, text))))
            : h('p', {className:'muse-sub'}, 'Nothing scheduled yet.'),
          n && h('p', {className:'muse-small'}, sent ? plural(sent, 'notice') + ' sent today, listed below.' : 'Nothing sent today.')),
        h('div', {className:'wide'}, noticesCard(writes)));
    };
    let content;
    if (tab === 'manage') {
      content = managePanel();
    } else if (currentArticle) {
      const md = currentArticle.metadata || {};
      const goal = currentArticle.kind === 'goal';
      const traceId = goal ? 'goal:' + currentArticle.id : currentArticle.id;
      const ga = goal && goalAct && goalAct.id === currentArticle.id ? goalAct : null;
      const [label, tone] = goalState(md);
      const sources = (md.sources || []).filter(s => typeof s === 'string');
      content = h('article', null,
        h('div', {className:'muse-article-head'},
          button('← Back to list', ()=>{clearWhy(); setArticle(null);}, false, 'text'),
          h('h2', {className:'muse-detail-title'}, md.title || currentArticle.id),
          h('div', {className:'muse-meta'}, ...(goal ?
            [badge(label, tone), md.owner && badge('Owner: ' + md.owner.kind), md.deadline && h('span',null,'Due ' + museTime(md.deadline)), md.next_check_at && md.status === 'active' && h('span',null,'Next check ' + museTime(md.next_check_at, true))] :
            [md.created && h('span',null,museTime(md.created)), sources.length > 0 && h('span',null,plural(sources.length, 'source'))]))),
        h('div', {className:'muse-prose'},
          goal && md.blocked && h('section', {className:'muse-section'}, h('h3', {className:'muse-sh'}, 'Blocked'), h('div', {className:'muse-md'}, museMarkdown(h, md.blocked))),
          h('div', {className:'muse-md'}, museMarkdown(h, museBody(currentArticle.body, md.title, !goal))),
          currentArticle.next_offset != null && h('div', {className:'muse-detail-actions'}, button('Continue article',()=>open(currentArticle,true),busy)),
          goal && md.owner && h('section', {className:'muse-section'}, h('h3', {className:'muse-sh'}, 'Owner'), h('div', null, md.owner.kind + ' · ' + md.owner.id)),
          goal && Array.isArray(md.progress) && md.progress.length > 0 && h('section', {className:'muse-section'}, h('h3', {className:'muse-sh'}, 'Progress'),
            h('ul', {className:'muse-plain'}, ...[...md.progress].reverse().map((p,i)=>h('li',{key:i},h('span',{className:'muse-sub'},museTime(p.at,true)+' — '),p.note)))),
          sources.length > 0 && h('section', {className:'muse-section'}, h('h3', {className:'muse-sh'}, 'Sources'),
            h('ul', {className:'muse-plain'}, ...sources.map((s,i)=>h('li',{key:i}, museSource(h, s, 's'+i))))),
          h('div', {className:'muse-detail-actions'},
            button('Why trace',()=>showWhy(traceId)),
            button(goal?'Discuss or change this goal':'Give feedback in chat',()=>compose(currentArticle,currentArticle.kind,goal?'discuss':'feedback'),busy),
            goal && (md.status === 'active' || md.status === 'waiting') && !(ga && ga.stage === 'done_confirm') && button('Mark done',()=>setGoalAct({id:currentArticle.id, stage:'done_confirm', evidence:'', error:''}),busy||(ga && ga.stage === 'pending')),
            goal && (md.status === 'active' || md.status === 'waiting') && !(ga && ga.stage === 'confirm') && button('Cancel goal',()=>setGoalAct({id:currentArticle.id, stage:'confirm', error:''}),busy||(ga && ga.stage === 'pending')),
            ga && ga.stage === 'cancelled' && md.status === 'cancelled' && h('span', {role:'status', className:'muse-sub', style:{margin:0}}, 'Goal cancelled.'),
            ga && ga.stage === 'cancelled' && md.status === 'cancelled' && ga.undo_until * 1000 > Date.now() && button('Undo',()=>actGoal(currentArticle.id, 'reopen'),busy,'secondary',{'aria-label':'Undo cancelling goal: ' + (md.title || currentArticle.id)}),
            ga && ga.stage === 'done' && md.status === 'done' && h('span', {role:'status', className:'muse-sub', style:{margin:0}}, 'Goal marked done.'),
            ga && ga.stage === 'done' && md.status === 'done' && ga.undo_until * 1000 > Date.now() && button('Undo',()=>actGoal(currentArticle.id, 'reopen'),busy,'secondary',{'aria-label':'Undo marking goal done: ' + (md.title || currentArticle.id)})),
          ga && ga.stage === 'done_confirm' && h('div', {className:'muse-confirm', role:'group', 'aria-label':'Mark this goal done'},
            h('div', {className:'muse-field'},
              h('label', {htmlFor:'muse-goal-evidence'}, "What shows it's done?"),
              h('input', {id:'muse-goal-evidence', type:'text', className:'muse-input', maxLength:500, value:ga.evidence || '', autoFocus:true,
                placeholder:'A link, file, commit or one thing anyone can check', style:{width:'100%'},
                onChange:e=>setGoalAct(prev => ({...prev, evidence:e.target.value}))})),
            h('div', {className:'muse-confirm-actions', style:{marginTop:8}},
              button('Mark done',()=>actGoal(currentArticle.id, 'done', ga.evidence),!(ga.evidence || '').trim(),'primary'),
              button('Keep open',()=>setGoalAct(null)))),
          ga && ga.stage === 'confirm' && h('div', {className:'muse-confirm', role:'group', 'aria-label':'Confirm cancelling this goal'},
            h('p', null, 'Cancel this goal? Muse stops checking it, withdraws its unsent questions and stops its watches.'),
            h('div', {className:'muse-confirm-actions'},
              h('button', {type:'button', className:'muse-btn danger', onClick:()=>actGoal(currentArticle.id, 'cancel')}, 'Cancel goal'),
              button('Keep goal',()=>setGoalAct(null)))),
          ga && ga.stage === 'pending' && h('p', {role:'status', className:'muse-sub'}, 'Working…'),
          ga && ga.error && cardAlert('goal-error', 'Could not change the goal.', ga.error, null, false),
          composePanel(currentArticle.id),
          whyPanel(traceId)));
    } else if (!currentPage) {
      content = error ? null : busy ? h('p', {role:'status', className:'muse-sub'}, 'Loading…') : null;
    } else if (tab === 'feed') {
      content = currentPage.items.length === 0 ?
        empty(query || topic ? 'No matching articles' : 'No articles yet', query || topic ? 'Try a different search or clear the filters.' : 'New Feed articles will appear here.') :
        h('ul', {className:'muse-list', 'aria-label':'Items'}, ...currentPage.items.map((item,i)=>row(item, i, museTime(item.created), item.why, item.source_count ? plural(item.source_count, 'source') : '', ()=>open(item))));
    } else if (tab === 'ideas') {
      const dismiss = ideaDismiss && ideaDismiss.identity === identity ? ideaDismiss : null;
      const groups = [];
      for (const item of currentPage.items) {
        const name = item.goal_id ? (titles[item.goal_id] || 'Related goal') : '';
        const group = groups.find(g=>g.name === name) || (groups.push({name, items:[]}), groups.at(-1));
        group.items.push(item);
      }
      content = currentPage.items.length === 0 ?
        empty('No ideas yet', 'Ideas are suggested by the nightly review from your active goals. New suggestions will appear here.' + (currentPage.last_review_at ? ' Last review: ' + museTime(currentPage.last_review_at, true) + '.' : ' The nightly review has not run yet.')) :
        groups.map(group=>{
          const single = group.items.length === 1;
          return h('section', {key:group.name || 'independent', className:'muse-card', 'aria-label':group.name || 'Independent ideas'},
            !single && h('h3', {className:'muse-card-head'}, group.name || 'Independent ideas'),
            ...group.items.map(item=>h('div', {key:item.id, className:'muse-idea'},
              single && group.name && h('span', {className:'muse-for'}, 'For: ' + group.name),
              h('span', {className:'muse-row-title'}, item.title),
              h('span', {className:'muse-row-text'}, item.rationale || item.why),
              item.source_count > 0 && h('span', {className:'muse-row-meta'}, plural(item.source_count, 'source')),
              h('div', {className:'muse-idea-actions'},
                item.goal_id && button('Explore topic',()=>{setTab('feed');setTopic(item.goal_id);setTopicLabel(group.name);}),
                button('Discuss idea in chat',()=>compose(item,'idea','discuss')),
                button('Accept idea in chat',()=>compose(item,'idea','accept'),false,'primary'),
                button('Dismiss', ()=>dismissItem(item.id, 'ideas'), Boolean(dismiss && dismiss.pendingId), 'secondary', {'aria-label':'Dismiss idea: ' + (item.title || '(untitled)')}),
                button('Why',()=>showWhy(item.id),false,'text',{'aria-label':'Why trace for ' + (item.title || '(untitled)')})),
              dismiss && dismiss.error && dismiss.errorId === item.id && cardAlert('dismiss-error', 'Could not dismiss this idea.', dismiss.error, ()=>dismissItem(item.id, 'ideas'), Boolean(dismiss.pendingId)),
              composePanel(item.id),
              whyPanel(item.id))));
        });
    } else if (tab === 'runs') {
      content = currentPage.items.length === 0 ?
        empty('No runs in the last ' + currentPage.days + ' days', 'Background jobs (intake, patrol, nightly review, Feed research, project research) are listed here when they had work. A check with nothing to do leaves no record.') :
        h('ul', {className:'muse-list', 'aria-label':'Recent runs'}, ...currentPage.items.map(r=>{
          const [label, tone] = MUSE_RUN_STATES[r.state] || [r.state, ''];
          const kinds = Object.entries(r.item_kinds || {}).map(([k,n])=>plural(n, k)).join(', ');
          const did = r.items === undefined ? 'No work packet recorded.' :
            (r.items ? 'Handled ' + r.handled + ' of ' + r.items + (kinds ? ' (' + kinds + ')' : '') + '.' : 'Checked sources.') +
            (r.observed ? ' Observed ' + plural(r.observed, 'source item') + (r.found?.length ? ': ' + r.found.join('; ') : '') + '.' : '');
          return h('li', {key:r.id}, h('div', {className:'muse-row static'},
            h('span', {className:'muse-row-main'},
              h('span', {className:'muse-row-title'}, MUSE_JOBS[r.job] || r.job || 'Run'),
              h('span', {className:'muse-row-text'}, did),
              h('span', {className:'muse-row-meta'}, (r.started ? 'Started ' + museTime(r.started, true) : '') + (r.ended ? (r.started ? ' · ' : '') + 'ended ' + museTime(r.ended, true) : '')),
              h('span', {className:'muse-idea-actions'}, button('Why',()=>showWhy(r.id),false,'text',{'aria-label':'Why trace for ' + (MUSE_JOBS[r.job] || r.job || r.id)}))),
            h('span', {className:'muse-row-side'}, badge(label, tone))), whyPanel(r.id));
        }));
    } else if (tab === 'findings') {
      const dismiss = ideaDismiss && ideaDismiss.identity === identity ? ideaDismiss : null;
      content = currentPage.items.length === 0 ?
        empty('No open findings', 'The nightly review files a finding when a recent conversation turn shows the assistant missed something. Open findings are listed here until you resolve or dismiss them, or for 14 days.') :
        h('ul', {className:'muse-list', 'aria-label':'Open findings'}, ...currentPage.items.map(f=>h('li', {key:f.id}, h('div', {className:'muse-row static'},
          h('div', {className:'muse-row-main'},
            h('span', {className:'muse-row-title'}, f.title || '(untitled)'),
            h('span', {className:'muse-row-text'}, (f.tag === 'friction' ? 'Friction (a suggestion)' : 'Agent gap') + (f.rules?.length ? ' · ' + f.rules.map(r=>MUSE_RULES[r] || r).join(', ') : '')),
            h('span', {className:'muse-row-meta'}, (f.turn ? 'Turn ' + f.turn : '') + (f.expires ? (f.turn ? ' · ' : '') + 'dismissed automatically ' + museTime(f.expires) : '')),
            h('div', {className:'muse-idea-actions'},
              button('Dismiss', ()=>dismissItem(f.id, 'findings'), Boolean(dismiss && dismiss.pendingId), 'secondary', {'aria-label':'Dismiss finding: ' + (f.title || '(untitled)')}),
              button('Mark useful in chat',()=>compose(f,'finding','useful')),
              button('Discuss in chat',()=>compose(f,'finding','discuss'),false,'text'),
              button('Why',()=>showWhy(f.id),false,'text',{'aria-label':'Why trace for ' + (f.title || '(untitled)')})),
            dismiss && dismiss.error && dismiss.errorId === f.id && cardAlert('dismiss-error', 'Could not dismiss this finding.', dismiss.error, ()=>dismissItem(f.id, 'findings'), Boolean(dismiss.pendingId)),
            composePanel(f.id)),
          h('span', {className:'muse-row-side'}, museTime(f.created))), whyPanel(f.id))));
    } else {
      content = h(React.Fragment, null,
        h('h3', {className:'muse-sect'}, 'Active', h('span', {className:'muse-count'}, currentPage.total)),
        currentPage.items.length === 0 ? empty('No open goals', 'Goals you agree on with Muse appear here while they are in progress.') :
          h('ul', {className:'muse-list', 'aria-label':'Open goals'}, ...currentPage.items.map(goalRow)),
        h('button', {type:'button', className:'muse-fold', 'aria-expanded':closedOpen, onClick:()=>{const next=!closedOpen;setClosedOpen(next);if(next&&!closed)loadClosed();}},
          h('span',null,'Done and cancelled'), counts.closed !== undefined ? h('span',{className:'muse-count'},counts.closed) : null,
          h('span', {className:'muse-hint'}, closedOpen ? 'Hide' : 'Show'), icon([h('path',{key:'p',d:'M6 3l5 5-5 5'})])),
        closedOpen && currentClosed && (currentClosed.items.length === 0 ? empty('Nothing here yet', 'Completed and cancelled goals will be listed here.') :
          h('ul', {className:'muse-list', 'aria-label':'Closed goals'}, ...currentClosed.items.map(goalRow))),
        closedOpen && currentClosed?.next_cursor && button('Load more closed goals',()=>loadClosed(currentClosed.next_cursor),busy,'text'));
    }
    // R14: Planner (tab id 'goals') holds the calendar (1.0.4, the view it opens on since 1.0.7), follow-ups, goals, commitments, open loops and annual dates as sub-tabs.
    if (tab === 'goals' && !currentArticle) {
      const writes = manageWrites();
      const live = v => v && v.identity === manageIdentity && v.status === 'ready' ? v : null;
      const cl = live(commitments), ll = live(loops), dl = live(dates), fl = live(followups);
      const views = [['calendar', 'Calendar'], ['followups', 'Follow-ups', fl ? fl.total : undefined], ['goals', 'Goals', counts.goals], ['commitments', 'Commitments', cl ? cl.items.filter(x => x.state === 'open').length : undefined],
        ['loops', 'Open loops', ll ? ll.items.filter(x => x.state === 'open' || x.state === 'snoozed').length : undefined], ['dates', 'Dates', dl ? dl.total : undefined]];
      const dateActions = (item, name) => {
        const pending = Boolean(dateAct.pendingId), result = dateAct.results[item.id];
        const out = [];
        if (item.state !== 'removed') {
          out.push(dateAct.confirm === item.id
            ? h('div', {key:'confirm', className:'muse-confirm', role:'group', 'aria-label':'Confirm removing this date'},
                h('p', null, 'Remove this date? Muse stops reminding you about it.'),
                h('div', {className:'muse-confirm-actions'},
                  h('button', {type:'button', className:'muse-btn danger', disabled: pending, onClick: () => actDate(item.id, 'drop')}, 'Remove'),
                  button('Keep date', () => setDateAct(p => ({...p, confirm: ''})), pending)))
            : h('div', {key:'actions', className:'muse-item-actions'},
                button('Remove', () => setDateAct(p => ({...p, confirm: item.id, errorId: '', error: ''})), pending, 'secondary', {'aria-label':'Remove date: ' + name})));
        } else if (result && result.undo_until * 1000 > Date.now()) {
          out.push(h('div', {key:'undo', className:'muse-item-actions'}, h('span', {role:'status', className:'muse-sub', style:{margin:0}}, 'Removed.'),
            button('Undo', () => actDate(item.id, 'undo'), pending, 'secondary', {'aria-label':'Undo removing date: ' + name})));
        }
        if (dateAct.errorId === item.id && dateAct.error) out.push(cardAlert('date-error', 'Could not change this date.', dateAct.error, null, false));
        return out;
      };
      const datesNode = () => {
        const d = dates && dates.identity === manageIdentity ? dates : null;
        const kids = [h('h3', {key:'head', className:'muse-card-head'}, 'Annual dates')];
        if (!d || d.status === 'loading') kids.push(h('p', {key:'load', role:'status', className:'muse-sub'}, 'Loading annual dates…'));
        else if (d.status === 'error') kids.push(cardAlert('error', 'Could not load annual dates.', d.error, loadDates));
        else if (!d.items.length) kids.push(h(React.Fragment, {key:'empty'}, empty('No annual dates saved', 'Birthdays, anniversaries, renewals and deadlines Muse remembers appear here.')));
        else kids.push(h('ul', {key:'list', className:'muse-list', 'aria-label':'Annual dates'}, ...d.items.map((item, i) => {
          const parts = museBrowserParts('annual-dates', item), name = parts.title || item.label || '(untitled)';
          return h('li', {key: item.id || i}, h('div', {className:'muse-item'},
            h('div', {className:'muse-item-head'}, h('span', {className:'muse-item-main'}, h('span', {className:'muse-row-title'}, name),
              parts.meta && h('span', {className:'muse-row-meta'}, parts.meta)), parts.side && h('span', {className:'muse-item-side'}, parts.side)),
            ...dateActions(item, name)));
        })));
        return h('section', {className:'muse-card muse-panel', 'aria-label':'Annual dates'}, ...kids);
      };
      const panel = goalsView === 'calendar' ? calendarCard(writes) : goalsView === 'followups' ? followupsCard(writes) : goalsView === 'commitments' ? commitmentsCard(writes) : goalsView === 'loops' ? loopsCard(writes) : goalsView === 'dates' ? datesNode() : content;
      content = h(React.Fragment, null, seg('Goals and reminders', views, goalsView, setGoalsView, 'tab'),
        h('div', {role:'tabpanel', id:'muse-panel-' + goalsView, 'aria-labelledby':'muse-tab-' + goalsView}, panel));
    }
    // Last health check (muse/health.json); Dashboard and Desktop never run one.
    const healthPanel = report => {
      if (report.available === false) return h('section', {className:'muse-health', 'aria-label':'Muse health'}, h('span', {className:'muse-sub'}, 'Health: no check has run in this profile yet.'));
      const items = (report.invariants || []).filter(f=>f.level !== 'ok').sort((a,b)=>['info','low','medium','high'].indexOf(b.level)-['info','low','medium','high'].indexOf(a.level));
      const tone = {high:'danger', medium:'warn', ok:'ok'}[report.level] || '';
      return h('section', {className:'muse-health '+(report.level||''), 'aria-label':'Muse health'},
        h('details', {open:report.level === 'high'},
          h('summary', null, h('strong', null, 'Health'), badge(report.level || 'unknown', tone),
            h('span', {className:'muse-sub'}, 'checked ' + new Date(report.generated_at).toLocaleString() + (items.length ? ' · ' + plural(items.length, 'health item') : ''))),
          items.length > 0 && h('ul', null, ...items.map(f=>h('li', {key:f.id}, h('strong', null, f.level + ' ' + f.id), ': ' + f.detail + (f.fix ? ' — Fix: ' + f.fix : ''))))));
    };
    const label = {feed:'Feed', ideas:'Ideas', goals:'Planner', runs:'Runs', findings:'Findings', manage:'Manage'};
    const state = selectedRow && (selectedRow.enabled ? 'Enabled' : selectedRow.installed ? 'Disabled' : 'Not installed');
    return h('main', {className:'muse-root'},
      h('style', null, MUSE_CSS),
      h('header', {className:'muse-header'},
        h('h1', {className:'muse-title'}, 'Muse'),
        h('div', {className:'muse-profile'}, ...(profileAdmin ? [
          h('select',{className:'muse-select','aria-label':'Profile',value:selected||'',onChange:e=>{setSelected(e.target.value||null);setDraftQuery('');setQuery('');setTopic('');setManagementMessage('');}},
            h('option',{value:''},'Choose a profile…'),
            ...profiles.map(row=>h('option',{key:row.name,value:row.name},row.name))),
          selectedRow && h('span',{className:'muse-pill',title:'Managed by Hermes plugin management'},(selectedRow.version?selectedRow.version+' · ':'')+state)] :
          [h('span',{className:'muse-meta'},scope.label)]))),
      profileAdmin && managementMessage && h('section',{'aria-label':'Muse profiles',className:'muse-admin'},
        h('p',{role:'status'},managementMessage)),
      profileAdmin && !ready && empty(selectedRow ? 'Muse is not enabled for this profile' : 'No profile selected', selectedRow ? 'Install and enable Muse in that profile with Hermes plugin management (hermes -p <profile> plugins), then browse its Feed, Ideas, Planner, Runs and Findings here.' : 'Choose a profile to browse its Feed, Ideas, Planner, Runs and Findings.'),
      ready && h('nav', {'aria-label':'Muse sections', className:'muse-tabs'},
        ...Object.keys(label).map(name => h('button', {key:name, type:'button', className:'muse-tab', 'aria-pressed':tab===name, 'aria-label':label[name], onClick:()=>setTab(name)}, label[name], name !== 'goals' && counts[name] !== undefined && h('span', {className:'muse-count'}, counts[name])))),
      ready && health && tab !== 'manage' && healthPanel(health),
      ready && tab === 'feed' && !currentArticle && h('form', {className:'muse-toolbar', onSubmit:e=>{e.preventDefault(); setQuery(draftQuery.trim());}},
        h('label', {className:'muse-search'}, icon([h('circle',{key:'c',cx:7,cy:7,r:4.5}), h('path',{key:'p',d:'M10.5 10.5L14 14'})]),
          h('input', {className:'muse-input', type:'search', 'aria-label':'Search articles', value:draftQuery, placeholder:'Search title or keyword', onChange:e=>setDraftQuery(e.target.value)})),
        topic && h('span', {className:'muse-chip'}, 'Topic: ' + (topicLabel || 'selected'), button('✕',()=>{setTopic('');setTopicLabel('');},false,'text',{'aria-label':'Clear topic filter'})),
        (draftQuery || topic) && button('Clear',()=>{setDraftQuery('');setQuery('');setTopic('');setTopicLabel('');},false,'text')),
      ready && error && empty('Something went wrong', error, button('Retry',()=>currentArticle?open(currentArticle):load(),busy), true),
      ready && (currentPage || currentArticle) && busy && h('p', {role:'status', className:'muse-sub'}, 'Loading…'),
      ready && content,
      ready && !currentArticle && currentPage?.next_cursor && h('div', {className:'muse-toolbar'}, button('Load more',()=>load(currentPage.next_cursor),busy)));
  };
}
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

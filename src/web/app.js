"use strict";

const view = document.querySelector("#view");
const dialog = document.querySelector("#dialog");
const notice = document.querySelector("#notice");
const routes = {today:"今天", codex:"Codex", needs:"我的需求", ideas:"想法", projects:"各项目", results:"成果"};
const terminal = new Set(["done", "cancelled", "unadopted"]);
const state = { data: null, filters: {}, detail: new Map(), review: null, lastError: "", viewReady: false };

const esc = value => String(value ?? "").replace(/[&<>"']/g, c => ({
  "&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"
}[c]));
const routeNow = () => {
  const value = location.hash.slice(1);
  const index = value.indexOf("/");
  const page = index < 0 ? value : value.slice(0, index);
  let arg = index < 0 ? "" : value.slice(index + 1);
  try { arg = decodeURIComponent(arg); } catch { arg = ""; }
  return [page || "today", arg];
};
const target = (page, id = "") => "#" + page + (id ? "/" + encodeURIComponent(id) : "");
const href = (page, id, text) => `<a class="button" href="${target(page,id)}">${esc(text)}</a>`;
const actionIcons={health:"pulse",copies:"folder",background:"settings",login:"settings",capture:"plus",folder:"plus",setup:"link",connect:"link","cx-bridge":"link",backup:"save",
  "cx-discover":"folder","home-refresh":"sync","home-manage":"settings","cx-settings":"settings",
  "cx-refresh":"sync",refresh:"sync",copy:"copy","copy-path":"copy","cx-assist":"copy","cx-note":"plus",
  "cx-review-preview":"spark","cx-queue-plan":"spark","cx-project-open":"talk",edit:"pen","project-name":"pen",
  scope:"settings","save-review":"book",relink:"folder",rules:"note"};
const btn = (action, text, { id = "", style = "", extra = "" } = {}) =>
  `<button type="button" class="${esc(style)}" data-action="${esc(action)}" data-id="${esc(id)}" ${extra}>${actionIcons[action]?hi(actionIcons[action]):""}${action==="dismiss"&&text==="×"?hi("close"):esc(text)}</button>`;
const C = () => state.data.constants;
const itemFor = id => state.data.items.find(item => item.id === id);
const refFor = id => state.data.refs.find(ref => ref.id === id);
const projectFor = id => state.data.projects.find(project => project.id === id);
const projectLabel = id => projectFor(id)?.label || "待归类";
const refLabel = id => refFor(id)?.title || id;
const sourcePage = id => id.startsWith("SJ-") ? "item" : "ref";
const norm = value => String(value ?? "").normalize("NFKC").toLocaleLowerCase().trim();
const short = (value, max = 180) => value?.length > max ? value.slice(0,max - 1) + "…" : (value || "");
const fmt = (value, precise = false) => {
  if (!value) return "时间未登记";
  if (/^\d{4}-\d{2}-\d{2}$/.test(value)) return value;
  const date = new Date(value);
  return Number.isFinite(+date) ? new Intl.DateTimeFormat("zh-CN", {
    month:"numeric", day:"numeric", ...(precise ? {hour:"2-digit",minute:"2-digit",hourCycle:"h23"} : {})
  }).format(date) : value;
};
const line = value => `<p class="line-text">${esc(value)}</p>`;
const helper = value => `<p class="metadata">${esc(value)}</p>`;
const nothing = text => `<p class="empty">${esc(text)}</p>`;
const blank = (text, action = "") => `<section class="card">${nothing(text)}${action}</section>`;
const title = (text, sub = "", action = "") => `<div class="titlebar"><div><h1>${esc(text)}</h1>${sub ? helper(sub) : ""}</div>${action}</div>`;
const section = (name, contents, action = "", classes = "") =>
  `<section class="card ${classes}"><div class="card-title"><h2>${esc(name)}</h2>${action}</div>${contents}</section>`;
const actions = (...values) => `<div class="actions">${values.join("")}</div>`;
const option = (value, label, selected) =>
  `<option value="${esc(value)}"${value === selected ? " selected" : ""}>${esc(label)}</option>`;
const options = (values, selected) => Object.entries(values).map(([v,label]) => option(v,label,selected)).join("");
const tag = (text, className = "") => `<span class="chip ${className}">${esc(text)}</span>`;
const tagClass = value => {
  if (["active","done","verified","released","closed"].includes(value)) return "good";
  if (["failed","conflict","blocked","partial"].includes(value)) return "danger";
  if (["data","external","acceptance_external","review","unknown","candidate"].includes(value)) return "warn";
  if (["decision","acceptance","snooze","planned"].includes(value)) return "violet";
  return "";
};
const fmtState = (key, source = false) => (source ? C().sourceStatus : C().states)[key] || "需核实";
const snoozed = item => item.snooze === "bookmark" || item.snooze > state.data.today;
const followDue = item => item.follow && item.follow <= state.data.today;
const snoozeDue = item => item.snooze && item.snooze !== "bookmark" && item.snooze <= state.data.today;
const due = item => item.due && item.due <= state.data.today;
const actionable = item => item.kind === "need" && !item.archived && !terminal.has(item.state) && item.state !== "paused"
  && !snoozed(item) && (["decision","acceptance"].includes(item.state) || followDue(item) || snoozeDue(item));
const itemTag = item => {
  const kind = item.archived ? "archived" : snoozed(item) ? "snooze" : item.state;
  const label = item.archived ? "已归档" : snoozed(item) ? "稍后看" :
    item.kind === "idea" && item.state === "planned" ? "想法" : fmtState(kind);
  return tag(label,tagClass(kind));
};
const refTag = ref => tag(ref.stale ? "需重新核实" : fmtState(ref.status,true),tagClass(ref.stale ? "review" : ref.status));
const row = ({page,id,title: name,subtitle = "",description = "",badge = ""}) =>
  `<a class="row" href="${target(page,id)}"><div><div class="row-heading">${esc(name)}</div>${subtitle ? helper(subtitle) : ""}
  ${description ? `<p>${esc(short(description))}</p>` : ""}</div>${badge}</a>`;
const itemRow = (item, next = false) => row({
  page:"item", id:item.id, title:item.title,
  subtitle: [item.pinned ? "置顶" : "", projectLabel(item.project),
    item.owner ? "由 " + item.owner + " 跟进" : "", item.follow ? "跟进 " + item.follow : ""].filter(Boolean).join(" · "),
  description:next ? item.next || item.summary || "下一步待补充" : item.summary || item.goal || item.original,
  badge:itemTag(item),
});
const refRow = (ref, next = false) => row({
  page:"ref", id:ref.id, title:ref.title, subtitle:[projectLabel(ref.project), ref.occurred].filter(Boolean).join(" · "),
  description:next ? ref.next || ref.summary : ref.summary, badge:refTag(ref),
});
const pinSort = (a,b) => Number(b.pinned)-Number(a.pinned) || b.activity.localeCompare(a.activity);
const urgency = (a,b) => Number(Boolean(due(b) || followDue(b) || snoozeDue(b)))-Number(Boolean(due(a) || followDue(a) || snoozeDue(a)))
  || Number(Boolean(b.blocks))-Number(Boolean(a.blocks)) || pinSort(a,b);
const actionableName = value => value.state === "decision" ? "等你决定" : value.state === "acceptance" ? "等你验收" : "到期跟进";

function nav(page) {
  const active = {item:"needs",ref:"projects",project:"projects",review:"results"}[page] || page;
  document.querySelector("#nav").innerHTML = Object.entries(routes).map(([key,label]) =>
    `<a href="${target(key)}"${active === key ? ' aria-current="page"' : ""}>${label}</a>`).join("");
  document.querySelector("#demo").hidden = !state.data?.demo;
}

let connected = false;
window.progressStatus = value => {
  connected = value;
  if (state.data && !dialog.open) render();
};
window.progressChange = async (message, value) => {
  connected = value;
  await load();
  await autoRefresh(true);
  tell(message);
  if(message==="已更新入门指引" && state.data.showGuide && !view.querySelector(".welcome"))
    popup("入门指引",'<div class="home home-options">'+homeWelcome()+'</div>',{wide:true});
};
function projectSetup(p) {
  const relink = btn("relink",p.relink ? "重新关联并授权" : "更换目录",{id:p.id,style:p.relink ? "primary":"secondary"});
  return `<div class="actions">${relink}
    ${p.enabled ? btn("rules","预览 Agent 规则",{id:p.id,style:"secondary"}) : ""}</div>
    ${p.relink ? helper("已保留历史。选定当前电脑上的文件夹后，才能重新读取和调用。") : ""}`;
}
function coverageStrip() {
  const {projects}=state.data;
  const active=projects.filter(p=>p.enabled);
  const issues=active.filter(p=>["failed","partial"].includes(p.state));
  const moved=projects.filter(p=>p.relink);
  const last=active.map(p=>p.last_success).filter(Boolean).sort().at(-1);
  const heading=moved.length ? moved.length+" 个项目需要重新关联" : issues.length ? "有项目需要核对" :
    active.length ? active.length+" 个项目已连接" : "个人工作台";
  const note=moved.length ? "在「各项目」选择新位置，原有记录会保留。" :
    issues.length ? issues.map(p=>p.label).join("、") : (last ? "最近更新 "+fmt(last,true)+" · " : "")+"仅保存在这台 Mac";
  const manage=projects.length ? btn("scope","项目权限") : "";
  const connect=connected ? tag("MCP 已接入","good") : btn("connect","接入 Codex MCP",{style:"secondary"});
  const setup=btn("setup","连接 Codex 项目",{style:"primary"});
  const add=btn("folder","添加项目",{style:"secondary"});
  return `<section class="intro-box"><div><b>${esc(heading)}</b>${helper(note)}</div>
    <div class="actions">${setup}${add}${connect}${manage}${moved.length ? href("projects","","去关联 →") : ""}</div>
    <div class="actions">${btn("health","运行自检")}${btn("backup","导出备份")}${btn("restore-backup","恢复或迁移")}${routeNow()[0]==="today" ? btn("show-guide","入门指引") : ""}</div>
    ${connected ? "" : helper("接入会在当前用户的 Codex 配置中登记本机工具。项目规则需单独确认。")}</section>`;
}

function mergedFeed() {
  const groups = new Map();
  for (const change of state.data.feed) {
    groups.set(change.id, {...change, changes:[...change.changes], page:"item"});
  }
  for (const change of state.data.ref_feed) {
    const matching = state.data.items.find(item => !item.archived && item.refs.includes(change.id));
    const key = matching?.id || change.id;
    const value = groups.get(key) || {id:matching?.id || change.id, title:matching?.title || change.title,
      changes:[], count:0, discovered:change.discovered, page:matching ? "item" : "ref"};
    if (!value.changes.some(entry => entry.detail === change.detail)) {
      value.changes.push(change);
      value.count++;
    }
    if (change.discovered > value.discovered) value.discovered = change.discovered;
    groups.set(key, value);
  }
  return [...groups.values()].sort((a,b) => b.discovered.localeCompare(a.discovered));
}

function projectReports(id = "") {
  const seen = new Set();
  const notes = (state.data.reports || []).filter(note => {
    if (id && id !== note.project) return false;
    const key = JSON.stringify([note.project, note.task]);
    if (seen.has(key)) return false;
    seen.add(key);
    return true;
  });
  if (!notes.length) return "";
  return section("项目 Agent 简报", (id ? notes : notes.slice(0, 4)).map(note =>
    `<div class="feed">${href("project",note.project,projectLabel(note.project) + " · " + note.task)}
    ${line(note.summary)}${helper("下一步 · " + note.next)}
    ${helper(fmt(note.at,true) + " · 依据 " + note.evidence)}</div>`).join(""));
}

let homeFilter="all", homeLimit=6;
const homeIcons={
  folder:'<path d="M3 6a2 2 0 0 1 2-2h5l3 3h6a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2zM3 10h18"/>',
  search:'<circle cx="10.5" cy="10.5" r="6.8"/><path d="m16 16 5 5"/>',
  plus:'<path d="M5 12h14M12 5v14"/>',
  pen:'<path d="m5 15 11-11a2.8 2.8 0 0 1 4 4L9 19l-5 1zM14 6l4 4"/>',
  copy:'<rect x="8" y="8" width="12" height="13" rx="2"/><path d="M15 5V3H4a1 1 0 0 0-1 1v11h2"/>',
  down:'<path d="m6 9 6 6 6-6"/>',
  back:'<path d="M20 12H4m7-7-7 7 7 7"/>',
  close:'<path d="M6 6l12 12M6 18 18 6"/>',
  save:'<path d="M12 3v12m-5-5 5 5 5-5M4 15v5h16v-5"/>',
  link:'<path d="m10 14 4-4m-6 1-3 3a4 4 0 0 0 6 6l3-3m2-4 3-3a4 4 0 0 0-6-6l-3 3"/>',
  spark:'<path d="m10 3 2.5 7L19 12.5 12.5 15 10 22l-2.5-7L1 12.5 7.5 10zM19 2v6m-3-3h6"/>',
  talk:'<path d="M20 12a8 8 0 0 1-8 8H4l1.8-3.1A8 8 0 1 1 20 12Z"/><path d="M9 10h6m-6 4h4"/>',
  note:'<rect x="5" y="3" width="14" height="18" rx="3"/><path d="M9 8h6m-6 4h6m-6 4h3"/>',
  pulse:'<path d="M2 12h5l3-8 4 16 3-8h5"/>',
  check:'<circle cx="12" cy="12" r="9"/><path d="m8 12 3 3 5-6"/>',
  book:'<path d="M5 3h14v18l-7-4-7 4z"/>',
  settings:'<path d="M3 7h4m4 0h10M3 17h10m4 0h4"/><circle cx="9" cy="7" r="2"/><circle cx="15" cy="17" r="2"/>',
  right:'<path d="m9 6 6 6-6 6"/>',
  calendar:'<rect x="3" y="5" width="18" height="16" rx="3"/><path d="M8 3v4m8-4v4M3 10h18m-14 5h3"/>',
  sync:'<path d="M20 10a8 8 0 0 0-14-3L3 10m0-6v6h6m-5 4a8 8 0 0 0 14 3l3-3m0 6v-6h-6"/>'
};
const hi=name=>`<svg aria-hidden="true" viewBox="0 0 24 24" width="19" height="19" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round">${homeIcons[name]}</svg>`;
function homeWelcome(){
  return `<section class="welcome"><div><span class="home-kicker">拾进度 · 本机工作台</span>
    <h1>从上次停下的地方继续</h1><p>找回散在 Codex 会话里的需求和进度。先看项目列表，再选择允许整理的目录。</p>
    <div class="actions">${cxOpen()}${btn("capture","先记一件事",{style:"secondary"})}</div></div>
    <svg class="welcome-art" viewBox="0 0 340 220" aria-hidden="true">
    <ellipse cx="176" cy="181" rx="114" ry="14" fill="#dcdbf3"/>
    <path d="M56 79q0-13 13-13h60l21 17h116q14 0 14 14v74H56Z" fill="#8673db"/>
    <g transform="rotate(-9 155 126)"><rect x="83" y="38" width="145" height="119" rx="12" fill="#fbfaff" stroke="#c7c1ef"/></g>
    <g transform="rotate(8 182 96)"><rect x="108" y="26" width="145" height="123" rx="12" fill="white" stroke="#d7d0f4"/>
    <rect x="126" y="47" width="38" height="8" rx="4" fill="#8673db"/><path d="M130 72h99m-99 17h72" stroke="#dfdcef" stroke-width="7" stroke-linecap="round"/></g>
    <path d="M48 108q-2-10 9-10h92l16 13h123q9 0 7 11l-13 52q-2 11-14 11H76q-13 0-16-12Z" fill="#6952c8"/>
    <path d="M77 123h50" stroke="#c8bffa" stroke-width="7" stroke-linecap="round"/>
    <circle cx="254" cy="158" r="34" fill="#a2e3d1" stroke="#f6f4ff" stroke-width="5"/><path d="m240 158 10 10 18-21" stroke="#216858" stroke-width="6" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
    <path d="m55 31 4 13 13 4-13 4-4 13-4-13-13-4 13-4zm231 11 3 10 10 3-10 3-3 10-3-10-10-3 10-3z" fill="#ecb763"/></svg></section>
    <div class="welcome-bottom"><h2>其他开始方式</h2>${btn("hide-guide","收起指引",{style:"quiet"})}</div>
    <div class="welcome-links">${[["setup","talk","连接 Codex 项目","让新会话可以提交进度"],["folder","book","添加项目","选择本地文件夹"],["restore-backup","sync","从旧 Mac 恢复","导入已有的备份文件"]].map(([action,icon,label,desc])=>`<button data-action="${action}"><span>${hi(icon)}</span><div>${label}<small>${desc}</small></div>${hi("right")}</button>`).join("")}</div>`;
}
function homeRows(){
  const {reports=[],projects}=state.data;
  const paths=new Map(projects.flatMap(p=>(p.paths||[]).map(path=>[path,p.id])));
  const rows=cx.groups.filter(g=>g.entries.length).map(g=>{
    const e=g.entries[0], project=paths.get(cx.projects[g.project]);
    return {key:"c"+g.id,kind:"talk",at:e.time,group:project||"cx:"+g.project,
      label:project?projectLabel(project):cxName(g.project),name:(e.request?.length>=10?e.request:g.title)||e.request,
      body:e.answer||e.next,status:e.status,g};
  });
  const seen=new Set();
  for (const n of reports){
    const key=JSON.stringify([n.project,n.task]);
    if(seen.has(key))continue;
    seen.add(key);
    rows.push({key:"n"+key,kind:"note",group:n.project,label:projectLabel(n.project),name:n.task,body:n.summary,at:n.at,n});
  }
  for (const f of mergedFeed()){
    const record=itemFor(f.id)||refFor(f.id), change=f.changes.at(-1);
    if(!record)continue;
    rows.push({key:"f"+f.id,kind:"pulse",group:record.project||"item:"+f.id,label:projectLabel(record.project),name:f.title,body:change?.detail,at:f.discovered,f,
      status:record.stale?"需核实":change?.kind==="risk"?"风险":change?.kind==="failure"||change?.status==="failed"?"失败":""});
  }
  return rows.sort((a,b)=>(Date.parse(b.at)||0)-(Date.parse(a.at)||0));
}
const homeKinds={all:"按项目",talk:"会话",note:"简报",pulse:"变化"};
function homeUpdates(rows){
  const groups=new Map();
  for(const row of rows){
    if(homeFilter!=="all" && row.kind!==homeFilter)continue;
    const key=homeFilter==="all"?row.group:row.key;
    if(!groups.has(key))groups.set(key,[]);
    groups.get(key).push(row);
  }
  const tabs=Object.entries(homeKinds).map(([id,label])=>btn("home-filter",label,{id,extra:`aria-pressed="${homeFilter===id}"`})).join("");
  const list=[...groups.values()].slice(0,homeLimit).map(([r,...others])=>{
    const status=r.status?`<span class="home-status ${["受阻","失败","风险","需核实","待你确认"].includes(r.status)?"attention":""}">${esc(r.status)}</span>`:"";
    return `<div class="update-row"><button class="update-main" data-action="home-read" data-id="${esc(r.key)}">
      <span class="home-icon ${r.kind}">${hi(r.kind)}</span>
      <span class="update-copy"><span class="update-meta"><b>${esc(r.label)}</b><span>${homeKinds[r.kind]}</span>${status}<time>${esc(fmt(r.at,true))}</time></span>
      <strong>${esc(short(r.name,140))}</strong>${r.body&&r.body!==r.name?`<span class="update-text">${esc(short(r.body,220))}</span>`:""}</span></button>
      ${others.length?btn("home-group","另有 "+others.length+" 条动态  ›",{id:r.group}):""}</div>`;
  }).join("");
  const changes=homeFilter==="pulse"&&groups.size>0;
  return `<section class="home-panel updates"><div class="panel-head"><h2>最近进展</h2><div class="home-tabs">${tabs}</div></div>
    ${changes?`<div class="home-caption">${state.data.last_seen?"上次查看后":"最近七天"}${btn("seen","记为已查看")}</div>`:""}
    ${list||`<div class="home-empty">${hi("pulse")}<p>${cx.running?"正在整理本机会话…":homeFilter==="all"?"暂时没有新进展":"暂无"+homeKinds[homeFilter]+"记录"}</p>${!hasHistory()&&["all","talk"].includes(homeFilter)?cxOpen():href("projects","","查看各项目")}</div>`}
    ${groups.size>homeLimit?btn("home-more","再看 "+Math.min(6,groups.size-homeLimit)+" 条",{style:"home-more"}):""}</section>`;
}
function homeRead(key){
  const row=homeRows().find(r=>r.key===key);
  if(!row)return tell("进展已更新，请重新选择。");
  const {g,n,f}=row;
  if(f)return jump(f.page,f.id);
  const content=g?g.entries.map(cxEntry).join("")+actions(btn("cx-note","记为我的需求",{id:g.id}),btn("cx-project-open","查看项目会话",{id:g.project})):
    line(n.summary)+helper("下一步 · "+n.next)+helper("依据 · "+n.evidence)+href("project",n.project,"查看项目");
  popup(g?row.label+" · 会话进展":short(row.name,95),g?content:helper(row.label+" · "+fmt(row.at,true))+content);
}
function homeSide(rows){
  const {items,refs,today,projects}=state.data;
  const personal=items.filter(actionable).sort(urgency);
  const linked=new Set(items.filter(i=>!i.archived).flatMap(i=>[...i.refs,...i.steps.flatMap(s=>s.refs)]));
  const actionableRefs=refs.filter(r=>!linked.has(r.id)&&!r.stale&&(["decision","acceptance"].includes(r.status)||r.follow&&r.follow<=today));
  const pending=[...personal.map(i=>[i,actionableName(i)]),...actionableRefs.map(r=>[r,r.status==="decision"?"等你决定":r.status==="acceptance"?"等你验收":"到期跟进"])];
  const waiting=rows.filter(r=>r.g&&r.status==="待你确认"&&!r.g.entries[0].archived&&Date.parse(r.at)>=Date.parse(today)-7*86400000);
  const todo=pending.map(([r,label])=>`<div class="todo"><a href="${target(sourcePage(r.id),r.id)}"><small>${label} · ${esc(projectLabel(r.project))}</small>${esc(r.title)}</a>${itemFor(r.id)?btn("snooze","稍后再看",{id:r.id}):""}</div>`);
  for(const r of waiting){
    const request=r.g.entries[0].next || r.body?.split(/[。！？\n]/).find(sentence=>/请.*(确认|选择|决定|验收)/.test(sentence)) || r.name;
    todo.push(`<button class="todo" data-action="home-read" data-id="${esc(r.key)}"><small>会话待确认 · ${esc(r.label)}</small>${esc(short(request,60))}</button>`);
  }
  const partial=projects.some(p=>p.enabled&&["pending","partial","failed"].includes(p.state));
  const targets=new Set(pending.map(([r])=>r.id));
  const shown=new Set(rows.filter(r=>r.g).slice(0,homeLimit).map(r=>JSON.stringify([r.group,norm(r.name)])));
  const follow=[...items.filter(i=>i.kind==="need"&&!i.archived&&!terminal.has(i.state)&&!snoozed(i)&&i.state!=="paused").sort(pinSort),
    ...refs.filter(r=>r.type==="task"&&!r.stale&&!["closed","paused","unknown","conflict"].includes(r.status)).sort((a,b)=>(b.occurred||"").localeCompare(a.occurred||""))].filter(r=>!targets.has(r.id)&&!linked.has(r.id)&&!shown.has(JSON.stringify([r.project,norm(r.title)])));
  const side=(icon,name,extra,body)=>`<section class="home-panel side-panel"><div class="panel-head">${hi(icon)}<h2>${name}</h2>${extra}</div>${body}</section>`;
  const recent=collectedResults().filter(r=>r.state!=="draft"&&!refFor(r.id)?.snapshot).slice(0,3);
  return `<aside class="home-side">${side("check","待我处理",`<span class="todo-count">${todo.length}</span>`,
    todo.length?todo.slice(0,3).join("")+(todo.length>3?`<details><summary>其余 ${todo.length-3} 件</summary>${todo.slice(3).join("")}</details>`:""):
    `<div class="home-clear">${hi("check")}${partial?"已读取范围内暂无待办":"暂无需要处理的事"}</div>`)}
    ${follow.length?side("book","正在跟进",href("needs","","我的需求"),follow.slice(0,4).map(r=>`<a class="follow-link" href="${target(sourcePage(r.id),r.id)}"><small>${esc(projectLabel(r.project))} · ${esc(fmtState(r.state||r.status,!r.state))}</small><span>${esc(r.title)}</span></a>`).join("")+href("projects","","查看各项目 →")):""}
    ${recent.length?side("note","近期成果",href("results","","全部"),recent.map(r=>`<a class="follow-link" href="${target(r.item?"item":"ref",r.item||r.id)}">${esc(r.title)}</a>`).join("")):""}</aside>`;
}
function todayView(){
  const {projects,today,items,showGuide,demo}=state.data;
  const active=projects.filter(p=>p.enabled);
  const issues=projects.filter(p=>p.relink||p.enabled&&["partial","failed"].includes(p.state));
  const fresh=!hasHistory()&&!projects.length&&!items.length&&!demo;
  const welcome=fresh&&showGuide;
  const last=active.map(p=>p.last_success).filter(Boolean).sort().at(-1);
  const date=new Date(today+"T12:00:00").toLocaleDateString("zh-CN",{month:"long",day:"numeric",weekday:"long"});
  const rows=homeRows();
  const toolbar=`<div class="home-tools">${!welcome?`<button data-action="home-refresh">${hi("sync")}刷新</button><a class="button" href="#review">${hi("calendar")}工作回顾</a>`:""}<button data-action="home-manage">${hi("settings")}管理</button></div>`;
  return `<div class="home"><div class="home-head"><div>${welcome?"":'<h1>工作概览</h1>'}<span>${esc(date)}</span></div>${toolbar}</div>
    ${welcome?homeWelcome():`<div class="home-info">${active.length?`<a class="home-connected" href="#projects">${active.length} 个项目已连接</a>`:`<a href="#projects">各项目</a>`}${hasHistory()?`<a href="#codex">Codex · ${cx.stats.sessions||0} 条会话</a>`:btn("cx-discover","发现本机项目")}
    ${last?`<span>项目更新于 ${esc(fmt(last,true))}</span>`:""}${cx.running?"<span>正在整理…</span>":""}</div>
    ${issues.length||cx.error?`<a class="home-warn" href="${issues.length?"#projects":"#codex"}">${issues.length?issues.length+" 个项目需要核对读取范围":"会话读取遇到问题"} · 查看详情 →</a>`:""}
    ${cx.automation?.error||Object.values(cx.automation?.projects||{}).some(p=>p.failure)?btn("health","自动整理需要检查 · 运行自检",{style:"home-warn"}):""}
    <div class="home-layout">${homeUpdates(rows)}${homeSide(rows)}</div>`}</div>`;
}


function filtersFor(page) {
  const found = state.filters[page];
  if (found) return found;
  try { state.filters[page] = JSON.parse(sessionStorage.getItem("sj-filters-" + page)) || {}; }
  catch { state.filters[page] = {}; }
  return state.filters[page];
}

function listView(kind) {
  const page = kind === "need" ? "needs" : "ideas";
  const filter = filtersFor(page);
  const available = state.data.items.filter(item => item.kind === kind);
  const items = available.filter(item => {
    if (filter.status === "archived") return item.archived;
    if (item.archived) return false;
    if (filter.project && item.project !== filter.project &&
        !item.refs.some(ref => refFor(ref)?.project === filter.project)) return false;
    if (filter.pinned && !item.pinned) return false;
    if (filter.status === "mine") return actionable(item);
    if (filter.status === "snooze") return Boolean(item.snooze);
    if (filter.status === "finished") return terminal.has(item.state);
    if (filter.status) return item.state === filter.status;
    return !terminal.has(item.state);
  }).sort(pinSort);
  const titleText = kind === "need" ? "我的需求" : "想法";
  const statuses = kind === "need" ? {"":"进行中的需求","mine":"需要我处理","snooze":"稍后看",
    decision:"等我决定", acceptance:"等我验收", planned:"待安排", active:"进行中", external:"等他人",
    data:"等数据", paused:"已暂停", finished:"已结束", archived:"已归档"} :
    {"":"待整理的想法",snooze:"稍后看",unadopted:"暂不采纳",archived:"已归档"};
  const projectOptions = Object.fromEntries(state.data.projects.filter(p => p.available !== "excluded").map(p => [p.id,p.label]));
  return `<div class="narrow">${title(titleText, kind === "idea" ? "先记原话，准备推进时再整理。" : "",
    btn("capture", kind === "need" ? "记一条需求" : "随手记", {id:kind,style:"primary"}))}
    <div class="filters" data-filter-page="${page}">
      <label><span class="small">状态</span><select name="status" aria-label="状态">${options(statuses,filter.status || "")}</select></label>
      <label><span class="small">业务或项目</span><select name="project" aria-label="业务或项目">${option("","各项目",filter.project || "")}
      ${options(projectOptions,filter.project)}</select></label>
      <label class="check"><input type="checkbox" name="pinned"${filter.pinned ? " checked" : ""}>只看置顶</label>
    </div><section class="card">${items.map(item => itemRow(item)).join("") || nothing("这个范围暂无记录。")}</section></div>`;
}

function back(page, label) {
  return `<div class="breadcrumb"><a class="button" href="${target(page)}" data-action="back">${hi("back")}${esc(label)}</a></div>`;
}

function detailView(id) {
  const item = itemFor(id);
  if (!item) return blank("没有找到这条个人记录。",href("needs","","我的需求"));
  const detail = state.detail.get(id);
  const meta = [item.id,projectLabel(item.project),C().priority[item.priority],item.owner && "负责方 " + item.owner]
    .filter(Boolean).join(" · ");
  const heading = title(item.title,meta, itemTag(item));
  const edit = item.archived ? btn("restore","恢复到列表",{id}) : btn("edit","修改记录",{id,style:"secondary"});
  const intro = `<section class="card">${item.kind === "need" ? `<h2>想解决什么</h2>${line(item.goal || item.original)}` :
    `<h2>原话</h2>${line(item.original)}`}
    ${actions(edit,item.archived ? "" : btn("pin",item.pinned ? "取消置顶" : "置顶",{id}),
      item.kind === "idea" && !item.archived ? btn("plan","整理成需求",{id,style:"primary"}) : "")}</section>`;
  const resultBox = item.kind === "need" ? section("已有成果",
    item.results.length ? [...item.results].reverse().map(result => resultTile({...result,item:item.id})).join("")
      : nothing("成果待补充。"),
    item.archived ? "" : btn("result","补充成果",{id})) : "";
  const proposal = item.state === "decision" || item.decisions.length ? `<section class="card hero">
    <span class="hero-label">${item.state === "decision" ? "待本人决定" : "个人决定"}</span><h2>建议怎么处理</h2>
    ${line(item.acceptance || "建议待补充。")}${item.impact ? `<p class="small line-text">${esc(item.impact)}</p>` : ""}
    ${helper("确认后保存你的选择。执行状态为尚未下发。")}
    ${!item.archived && !terminal.has(item.state) ? actions(
      btn("decision",item.state === "decision" ? "记下这个方案" : "更改决定",{id,style:"primary"}),
      item.snooze ? btn("unsnooze","移出稍后看",{id}) : btn("snooze","稍后再看",{id})) : ""}</section>` : "";
  const follow = [item.owner ? "由 " + item.owner + " 跟进" : "", item.follow ? "跟进日 " + item.follow : "",
    item.due ? "截止日 " + item.due : ""].filter(Boolean);
  const next = item.kind === "need" ? section("接下来谁做什么",
    `${line(item.next || "下一步待补充。")}${helper(follow.join(" · ") || "负责方和跟进日待确认。")}${item.snooze ?
    helper("稍后看 · " + (item.snooze === "bookmark" ? "仅收藏" : item.snooze)) : ""}
    ${item.archived ? "" : actions(btn("transition",item.state === "done" ? "退回或重开" : "更新状态",{id,style:"secondary"}),
      btn("copy","复制续办说明",{id}), item.state === "decision" || item.decisions.length ? "" :
      btn(item.snooze ? "unsnooze" : "snooze",item.snooze ? "移出稍后看" : "稍后再看",{id}))}`) : "";
  const refs = [...new Set([...item.refs,...item.steps.flatMap(step => step.refs)])];
  const relatedBack = state.data.items.filter(other => other.related.includes(id)).map(other => other.id);
  const related = [...new Set([...item.related,...relatedBack])].map(itemFor).filter(Boolean);
  const supports = refs.map(id => refFor(id) ? refRow(refFor(id),true) :
    `<p class="tip small">原记录 ${esc(id)} 当前不可读。</p>`).join("");
  const planning = item.kind === "need" ? section("计划与原卡",
    `${item.plan_basis ? helper("计划依据 · " + item.plan_basis) : ""}
    ${item.steps.length ? "<ol class='steps-list'>" + item.steps.map(step => `<li><b>${esc(step.title)}</b> ${tag(C().conditions[step.condition])}
      ${step.verified ? tag("已验收","good") : ""}${step.trigger ? tag("条件已触发","warn") : ""}
      ${[step.owner,step.depends,step.basis].filter(Boolean).map(helper).join("")}
      ${step.refs.map(ref => href("ref",ref,refLabel(ref))).join("")}</li>`).join("") + "</ol>" : helper("简单事项可保持一条。")}
    ${supports || ""}`, item.archived ? "" : btn("plan","编辑步骤与关联",{id})) : "";
  const historic = section("原话与记录",
    `${item.kind === "need" ? `<details><summary>查看原话</summary>${line(item.original)}</details>` : ""}
    ${related.length ? `<details open><summary>相关个人记录</summary>${related.map(value => itemRow(value)).join("")}</details>` : ""}
    ${item.decisions.length ? `<details><summary>决定历史 · ${item.decisions.length}</summary>${[...item.decisions].reverse().map(value =>
      `<div class="tip"><b>${esc(({accept:"接受方案",revise:"提出修改",reopen:"重新决定"})[value.choice])} · ${esc(value.execution)}</b>
      ${helper(fmt(value.at,true))}${line(value.proposal)}${value.reason ? line(value.reason) : ""}</div>`).join("")}</details>` : ""}
    ${item.judgments.length ? `<details><summary>重要判断</summary>${[...item.judgments].reverse().map(value => `<div class="tip">
      ${line(value.statement)}${[["预期",value.expectation],["反例",value.counterexample],["后续效果",value.effect]]
      .map(([label,text]) => text ? helper(label+" · "+text) : "").join("")}</div>`).join("")}</details>` : ""}
    ${item.notes.map(value => `<div class="tip">${helper([({progress:"进展",risk:"风险",failure:"失败"})[value.kind],fmt(value.occurred || value.at,true)].filter(Boolean).join(" · "))}${line(value.text)}</div>`).join("")}
    <details id="item-history"><summary>查看变更历史</summary>${detail?.history ?
      `<ol class="history">${detail.history.map(value => `<li>${esc(value.comment)} ${helper(fmt(value.occurred,true))}</li>`).join("")}</ol>` :
      helper("正在读取历史…")}</details>
    ${item.archived ? "" : actions(btn("note","补充说明",{id}),btn("judgment","记下重要判断",{id}),
      item.kind === "idea" ? btn("transition",item.state === "unadopted" ? "重新考虑" : "暂不采纳",{id}) : "",
      btn("archive","归档",{id,style:"quiet"}))}`);
  return `<div class="narrow stack">${back(item.kind === "idea" ? "ideas" : "needs","返回")}
    ${heading}${proposal}${intro}${item.kind === "need" ? section("目前结论",line(item.summary || "还没有结论。")) : ""}
    ${resultBox}${next}${planning}${historic}</div>`;
}

function projectDirectory(){
  const {projects,reports=[],refs}=state.data;
  const byPath=new Map(Object.entries(cx.projects).map(([key,path])=>[path,key]));
  const matched=new Set();
  function entry(p,key){
    if(key)matched.add(key);
    const groups=key?cx.groups.filter(g=>g.project===key):[];
    const e=groups[0]?.entries[0];
    const note=p&&reports.find(n=>n.project===p.id);
    const ref=p&&refs.filter(r=>r.project===p.id&&!r.stale&&r.type==="task")
      .sort((a,b)=>(b.occurred||"").localeCompare(a.occurred||""))[0];
    const latest=[e&&[e.time,"会话",e.answer||e.request],note&&[note.at,"简报",note.summary],
      ref&&[ref.occurred,"任务卡",ref.title]].filter(Boolean).sort((a,b)=>(Date.parse(b[0])||0)-(Date.parse(a[0])||0))[0];
    return {p,key,groups,latest,label:p?.label||cxName(key),issue:p&&(p.relink||["partial","failed"].includes(p.state))};
  }
  const rows=projects.map(p=>entry(p,p.paths?.map(path=>byPath.get(path)).find(Boolean)));
  for(const key of Object.keys(cx.projects))if(!matched.has(key))rows.push(entry(null,key));
  return rows.sort((a,b)=>Number(!!b.issue)-Number(!!a.issue)||(Date.parse(b.latest?.[0])||0)-(Date.parse(a.latest?.[0])||0)||a.label.localeCompare(b.label,"zh"));
}
let directoryQuery="";
function projectCards(){
  const status=filtersFor("projects").source||"";
  const rows=projectDirectory().filter(({p,key,label,issue})=>{
    if(directoryQuery&&!norm([label,p?.aliases,...(p?.paths||[]),cx.projects[key]].join(" ")).includes(norm(directoryQuery)))return false;
    if(!status)return true;
    if(status==="history")return !!key;
    if(status==="issue")return !!issue;
    if(status==="checked")return p?.checked;
    if(status==="enabled")return p?.enabled;
    return p?.state===status;
  });
  return rows.map(({p,key,groups,latest,label,issue})=>{
    const link=p?`href="${target("project",p.id)}"`:`data-action="cx-project-open" data-id="${esc(key)}"`;
    const el=p?"a":"button";
    const meta=[key?groups.length+" 组会话":"",p?.indexed?p.indexed+" 张在办卡":"",p?.waiting?p.waiting+" 件等待或待核对":""].filter(Boolean);
    const status=p?.relink?"待重新关联":p?.state_label||"仅会话";
    return `<article class="directory-card">
      <${el} class="project-open" ${link}>
        <span class="directory-title"><span class="home-icon ${issue?"caution":key?"":"note"}">${hi("folder")}</span>
          <strong>${esc(label)}</strong>${tag(status,issue?"warn":p?.state==="ready"?"good":"")}</span>
        <span class="directory-meta">${esc(meta.join(" · ")||p?.scope||"暂无进展")}</span>
        <span class="directory-text">${esc(issue?(p.relink?"项目目录已变化，请重新选择文件夹。":p.issues?.[0]||"部分来源未能读取，请查看详情。"):latest?.[2]||"还没有可展示的进展。")}</span>
      </${el}>
      <footer><span>${esc(latest?[latest[1],latest[0]?fmt(latest[0],true):""].join(" · "):"暂无动态")}</span>
      ${key?btn("cx-project-open","会话",{id:key}):""}
      ${p?.relink?btn("relink","重新关联",{id:p.id}):""}
      ${p?`<a class="button" href="${target("project",p.id)}">项目详情${hi("right")}</a>`:""}</footer></article>`;
  }).join("")||blank(directoryQuery||status?"没有符合条件的项目。":"还没有项目。可以选择本机文件夹，或从 Codex 发现项目。",directoryQuery||status?btn("directory-reset","清除筛选"):cxOpen());
}
function projectsView(){
  const list=projectDirectory(), count=list.filter(r=>r.issue).length;
  const header=title("各项目",`${list.length} 个项目 · ${list.filter(r=>r.key).length} 个已接入会话${count?" · "+count+" 个需核对":""}`,
    `<div class="tools">${btn("home-refresh","刷新")}${btn("home-manage","管理")}${btn("folder","添加项目",{style:"primary"})}</div>`);
  const status=filtersFor("projects").source||"";
  const choices={"":"全部项目",issue:"需要核对",history:"有会话权限",enabled:"已授权项目",checked:"曾读取过",ready:"索引已读取",docs:"仅简报",partial:"部分读取",failed:"读取失败",paused:"已暂停",unavailable:"未接入",empty:"无可用记录",excluded:"已排除"};
  return header+`<div class="directory-bar">
    <label class="input-icon">${hi("search")}<input aria-label="搜索项目" type="search" name="directory-query" placeholder="搜索项目名称或目录" value="${esc(directoryQuery)}"></label>
    <div data-filter-page="projects"><select name="source" aria-label="项目范围">${options(choices,status)}</select></div>
    ${btn("cx-discover",hasHistory()?"会话范围":"发现本机项目")}</div>
    <div class="directory-grid" id="directory-grid">${projectCards()}</div>`;
}


function projectView(id) {
  const project = projectFor(id);
  if (!project) return blank("没有找到这个项目。",href("projects","","各项目"));
  const refs = state.data.refs.filter(ref => ref.project === id).sort((a,b) =>
    Number(Boolean(a.stale))-Number(Boolean(b.stale)) || b.occurred.localeCompare(a.occurred));
  const sessions=Object.keys(cx.projects).find(k=>project.paths.includes(cx.projects[k]));
  const items = state.data.items.filter(item => item.project === id || item.refs.some(ref => refFor(ref)?.project === id));

  return `<div class="narrow stack">${back("projects","返回各项目")}${title(project.label,project.scope,tag(project.state_label,tagClass(project.state)))}
    ${sessions?actions(btn("cx-project-open","查看项目会话",{id:sessions,style:"secondary"})):""}
    <details class="card project-settings" ${project.relink||project.issues?.length?"open":""}><summary>读取情况与项目设置</summary>
    ${projectSetup(project)}
    ${section("读取情况", `${helper(project.last_success ? "最近成功 " + fmt(project.last_success,true) : "尚无成功读取记录")}
      ${project.checked ? helper("最近尝试 " + fmt(project.checked,true)) : ""}
      ${project.indexed ? line(`${project.state === "ready" ? "在办索引" : "已读在办"} ${project.indexed} 张
        · 推进 ${project.active} 件 · 等待或待核对 ${project.waiting} 件`) : ""}
      ${project.preserved ? line(`保留上次读取 ${project.preserved} 条，原卡标注旧值及日期。`) : ""}
      ${project.issues?.length ? `<details open><summary>查看读取缺口 · ${project.issues.length}</summary>
      <ul>${project.issues.map(value => `<li>${esc(value)}</li>`).join("")}</ul></details>` : ""}
      ${project.excluded?.length ? `<details><summary>本轮排除的记录</summary><ul>${project.excluded.map(value => `<li>${esc(value)}</li>`).join("")}</ul></details>` : ""}
      ${project.paths.map(p => `<p class="metadata code">${esc(p)}</p>`).join("")}`,
      btn("project-name","设置业务名称",{id}))}</details>
    ${projectReports(id)}
    ${section("原项目记录",refs.map(ref => refRow(ref,true)).join("") || nothing(
      project.state === "empty" ? "指定来源已读取，没有可用记录。" : project.state === "excluded" ?
        "该范围已排除。" : "这个范围还没有已读取的记录。"))}

    ${items.length ? section("我的关联需求",items.map(item => itemRow(item,true)).join("")) : ""}</div>`;
}

function trustedLink(value) {
  if (!value) return "";
  try {
    const url = new URL(value);
    if (url.protocol !== "https:" || !url.hostname ||
      url.username || url.password || url.search) return "";
    return url.href;
  } catch { return ""; }
}

function external(value, label = "打开原入口 ↗") {
  const url = trustedLink(value);
  return url ? `<a class="button secondary" href="${esc(url)}" target="_blank" rel="noopener noreferrer">${esc(label)}</a>` : "";
}

function refView(id) {
  const ref = refFor(id);
  if (!ref) return `<div class="narrow">${back("projects","返回")}${blank("该原记录目前不在可读范围。")}</div>`;
  const related = state.data.items.filter(item => item.refs.includes(id) || item.steps.some(step => step.refs.includes(id)));

  const path = [ref.checkout,ref.path].filter(Boolean).join("/");
  return `<div class="narrow stack">${back("projects","返回")}${title(ref.title,projectLabel(ref.project),refTag(ref))}
    ${ref.stale ? `<div class="tip error" role="status">${esc(ref.conflict || "本次没有读到原记录。")}
    ${ref.read_at ? helper("上一次可读取值 · " + fmt(ref.read_at,true)) : ""}</div>` : ""}
    ${section("目前结论",line(ref.summary) + helper(ref.occurred ? "原记录日期 " + fmt(ref.occurred) :
      "来源未登记发生日期") + (ref.proposal ? `<div class="tip"><h3>原卡建议</h3>${line(ref.proposal)}</div>` : ""))}
    ${section("接下来谁做什么",line(ref.next || "请沿原项目确认下一步。") +
      helper([ref.owner || projectLabel(ref.project),ref.source_follow ? "原卡复查 " + ref.source_follow : "",
      ref.due ? "等待期限 " + ref.due : ""].filter(Boolean).join(" · ")) +
      (ref.wait && ref.wait !== ref.summary ? line(ref.wait) : "") +
      actions(external(ref.url),btn("copy-ref","复制续办说明",{id}),related.length ? "" :
        btn("capture-ref","关联到个人需求",{id,style:"secondary"})))}

    ${(() => {
      const relatedRefs = [...new Set([...ref.links,...state.data.refs.filter(other => other.links.includes(id))
        .map(other => other.id)])];
      return relatedRefs.length ? section("原卡关联",relatedRefs.map(link => href("ref",link,refLabel(link))).join("")) : "";
    })()}
    ${related.length ? section("我的关联需求",related.map(item => itemRow(item,true)).join("")) : ""}
    ${section("查看依据",`${helper("原项目记录 · 只读")}
    ${path ? `<p class="code small">${esc(path)}</p>${btn("copy-path","复制原文件路径",{id})}` : ""}
    ${helper([ref.branch ? "分支 " + ref.branch : "",ref.commit ? "提交 " + ref.commit : "",
      ref.version ? "原文版本 " + ref.version : "",ref.raw ? "原状态 " + ref.raw : "",
      ref.stage ? "原步骤 " + ref.stage : "",ref.read_at ? "读取 " + fmt(ref.read_at,true) : ""].filter(Boolean).join(" · "))}
    ${ref.evidence.map((evidence,index) => `<div class="tip"><p class="small line-text">${esc(
    evidence.label + " · " + evidence.path + " · " + evidence.version)}</p>${state.data.demo ? "" :
    btn("evidence","查看原文摘录",{id,extra:`data-index="${index}"`})}</div>`).join("")}
    ${ref.candidate ? `<div class="tip"><h3>本轮候选</h3>${line(ref.candidate.summary)}${helper(
      [ref.candidate.raw,ref.candidate.checkout,ref.candidate.occurred,ref.candidate.version].filter(Boolean).join(" · "))}</div>` : ""}
    ${ref.alternates?.length ? `<details><summary>其他检出 · ${ref.alternates.length}</summary>
      ${ref.alternates.map(value => `<div class="tip">${line(value.summary)}
      ${helper([value.checkout,value.branch,value.occurred,value.version].filter(Boolean).join(" · "))}</div>`).join("")}</details>` : ""}
    `)}</div>`;
}

function collectedResults() {
  const personal = state.data.items.filter(item => !item.archived).flatMap(item => item.results.map(result => ({
    ...result,item:item.id, project:item.project, origin:"我的成果", date:result.actual || result.recorded,
  })));
  const source = state.data.refs.filter(ref=> ["verified","released","asset"].includes(ref.status)).map(ref => ({
    id:ref.id,ref:ref.id,project:ref.project,title:ref.title,kind:ref.url?.includes("dashboards") ? "dashboard" : "file",
    state:ref.stale ? "stale" : ref.status === "verified" ? "verified" : ref.status === "released" ? "delivered" : "asset",
    summary:ref.summary,limit:ref.next,date:ref.occurred,origin:"原项目",url:ref.url,
  }));
  return [...personal,...source].sort((a,b) => (b.date || "").localeCompare(a.date || ""));
}

function resultTile(entry, compact = false) {
  const label = C().resultStates[entry.state] || (entry.state === "stale" ? "旧值待复核" : "入口资料");
  const link = entry.ref ? href("ref",entry.ref,"查看依据") : href("item",entry.item,"所属需求");
  const original = external(entry.url,entry.kind === "dashboard" ? "打开原报表 ↗" : "打开原入口 ↗");
  const file = entry.file && entry.item ? `<a class="button secondary" href="/api/files/${esc(entry.item)}/${esc(entry.id)}" download>下载本机文件</a>` : "";
  return `<article class="result" id="result-${esc(entry.id)}"><div class="card-title"><h3>${esc(entry.title)}</h3>
    ${tag(label,tagClass(entry.state))}</div>
    ${!compact ? helper([C().resultTypes[entry.kind],entry.project && projectLabel(entry.project),entry.origin,
      entry.date && fmt(entry.date)].filter(Boolean).join(" · ")) : ""}
    <p class="line-text small">${esc(compact ? short(entry.summary,95) : entry.summary)}</p>
    ${!compact && entry.limit ? `<p class="metadata line-text">${esc(entry.limit)}</p>` : ""}
    ${actions(original,file,link)}</article>`;
}

function resultsView() {
  const filter = filtersFor("results");
  const values = collectedResults().filter(value => (!filter.kind || value.kind === filter.kind)
    && (!filter.state || value.state === filter.state)
    && (!filter.from || value.date && value.date.slice(0,10) >= filter.from)
    && (!filter.until || value.date && value.date.slice(0,10) <= filter.until));
  return `<div class="narrow">${title("成果","查看报告、报表、文件、版本和当时的结论。",href("review","","日周回顾"))}
    <div class="filters" data-filter-page="results">
    <label><span class="small">成果类型</span><select name="kind" aria-label="成果类型">${options({"":"全部类型",...C().resultTypes},filter.kind || "")}</select></label>
    <label><span class="small">交付状态</span><select name="state" aria-label="交付状态">${options({"":"全部状态",...C().resultStates,asset:"入口资料"},filter.state || "")}</select></label>
    <label><span class="small">开始日期</span><input type="date" name="from" value="${esc(filter.from)}"></label>
    <label><span class="small">结束日期</span><input type="date" name="until" value="${esc(filter.until)}"></label></div>
    <section class="card">${values.map(value => resultTile(value)).join("") || nothing("这个范围暂无成果。")}</section></div>`;
}

function score(query, name, id, body) {
  const head = norm(name), key = norm(id), info = norm(body);
  const tokens = norm(query).split(/[\s、]+/).filter(Boolean);
  if (!tokens.length) return 0;
  let total = 0;
  for (const word of tokens) {
    const identifier = /^(?:[a-z]{1,4}-?)?\d+[a-z]*$/i.test(word);
    const exactToken = text => text.split(/[^a-z0-9_-]+/i).includes(word);
    if (word === key || word === head) total += 120;
    else if (exactToken(key) || exactToken(head)) total += 65;
    else if (!identifier && head.includes(word)) total += 45;
    else if (identifier ? exactToken(info) : info.includes(word)) total += 24;
    else {
      const parts = [...new Set([...word].slice(0,-1).map((c,i) => c + [...word][i+1]))];
      const match = parts.filter(part => head.includes(part) || info.includes(part)).length;
      if (identifier || parts.length < 3 || match / parts.length < .55) return 0;
      total += 3 + match;
    }
  }
  return total;
}

function searchEntries(query) {
  const entries = [];
  const add = (entry,name,id,body,kind) => {
    const match = score(query,name,id,body);
    if (match) entries.push({entry,match,kind,date:entry.date || entry.updated || entry.occurred || ""});
  };
  for (const item of state.data.items) {
    add(item,item.title,item.id,[item.original,item.summary,item.goal,item.aliases,item.next,item.project,
      projectFor(item.project)?.aliases,...item.refs.map(refLabel)].join(" "), "item");
  }
  for (const ref of state.data.refs) {
    add(ref,ref.title,ref.id,[ref.key,ref.aliases,ref.summary,ref.next,projectFor(ref.project)?.aliases].join(" "), "ref");
  }
  for (const value of collectedResults().filter(entry => !entry.ref)) {
    add(value,value.title,value.item,[value.summary,value.limit,itemFor(value.item)?.aliases,projectFor(value.project)?.aliases].join(" "), "result");
  }
  for (const project of state.data.projects) {
    add(project,project.label,project.id,[project.scope,project.aliases,...project.paths].join(" "), "project");
  }
  return entries.sort((a,b) => b.match - a.match || b.date.localeCompare(a.date));
}

function searchResults(query) {
  if (!query.trim()) return nothing("输入原话、业务别名或报表编号。");
  const entries = searchEntries(query);
  if (!entries.length) return nothing("这个范围没有匹配记录。") +
    actions(btn("search-capture","把这句话记下来",{id:query,style:"secondary"}));
  return helper(`${entries.length} 条匹配${entries.length > 100 ? " · 显示前 100 条" : ""}`) +
    entries.slice(0,100).map(({entry,kind}) => {
      if (kind === "result") return resultTile(entry,true);
      if (kind === "ref") return refRow(entry);
      if (kind === "project") return row({page:"project",id:entry.id,title:entry.label,
        subtitle:"项目 · " + entry.state_label,description:entry.scope});
      return itemRow(entry);
    }).join("");
}

function searchView(query) {
  return `<div class="narrow stack">${title("搜索")}
    <label class="search-line"><span class="metadata">想法、需求、项目和成果</span>
      <span class="input-icon">${hi("search")}<input id="search-field" autocomplete="off" type="search" placeholder="搜索标题、项目或关键词" value="${esc(query)}"></span></label>
    <section class="card" id="search-results">${searchResults(query)}</section></div>`;
}

function reviewPart(name, entries, render) {
  return section(name, entries.length ? entries.map(render).join("") : nothing("这个期间暂无记录。"));
}

function reviewEntry(value) {
  return row({page:sourcePage(value.id),id:value.id,title:value.title,subtitle:value.state ?
    fmtState(value.state,!value.id.startsWith("SJ-")) : "",description:value.next || value.detail || ""});
}

function reviewView(saved) {
  const review = state.review;
  const matches = review && ((!saved && !review.id) || review.id === saved);
  const filter = filtersFor("review");
  const toolbar = `<form class="filters" data-form="review">
    <label><span class="small">回顾周期</span><select name="kind" aria-label="回顾周期">${options({day:"按日",week:"按周（周一至周日）"},filter.kind || "week")}</select></label>
    <label><span class="small">选择日期</span><input type="date" name="date" required max="${state.data.today}" value="${esc(filter.date || state.data.today)}"></label>
    <button class="primary">生成回顾</button>
    </form>`;
  const body = matches ? [
    section(review.start + (review.end !== review.start ? " 至 " + review.end : ""),
      review.saved ? helper("保存于 " + fmt(review.saved,true)) : helper("回顾预览"),
      !review.saved ? btn("save-review","保存这份回顾",{style:"secondary"}) : ""),
    reviewPart("待我决定和验收",review.decisions,reviewEntry),
    reviewPart("成果交付",review.deliveries,value=>value.results.map(result=>resultTile({...result,item:value.id},true)).join("")),
    reviewPart("进展与完成",[...review.completed,...review.progress,...review.source.filter(v => v.status !== "failed")],reviewEntry),
    reviewPart("失败、风险与读取缺口",[...(review.incidents || []),...review.source.filter(v => v.status === "failed"),
      ...review.source_gaps],value=> reviewEntry({...value,next:(value.kind === "risk" ? "风险 · " :
        value.kind === "failure" ? "失败 · " : "") + (value.next || value.detail || "")})),
    reviewPart("已解除等待",review.cleared,reviewEntry),
    reviewPart("到期跟进",review.followups,reviewEntry),
    reviewPart("建议核实",review.suggestions,reviewEntry),
    review.stale.length ? reviewPart("七天未有实质记录",review.stale,reviewEntry) : "",
  ].join("") : saved ? blank("正在读取已保存的回顾…") : "";
  const history = state.data.reviews;
  return `<div class="narrow stack">${title("日周回顾","","")}${toolbar}${body}
    ${section("已保存的回顾",history.map(value => row({page:"review",id:value.id,
      title:(value.kind === "day" ? "日回顾" : "周回顾") + " · " + value.start,subtitle:"保存于 " + fmt(value.saved,true)})).join("") ||
      nothing("保存后可以回到当时看到的结果。"))}</div>`;
}

function render() {
  const [page,arg] = routeNow();
  nav(page);
  view.dataset.page=page;
  if (!state.data) {
    view.innerHTML = state.lastError ? blank(state.lastError,btn("reload","重新连接",{style:"primary"}))
      : "<p class='loading'>正在读取本机工作台…</p>";
    return;
  }
  const pages = {
    today: todayView, codex: codexView, needs: () => listView("need"), ideas: () => listView("idea"), item: detailView,
    projects: projectsView, project: projectView, ref: refView, results: resultsView,
    search: searchView, review: reviewView,
  };
  view.innerHTML = (pages[page] || todayView)(arg);
  document.title = (view.querySelector("h1")?.textContent || "首页") + " · 拾进度";
}

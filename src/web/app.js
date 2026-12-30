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
const btn = (action, text, { id = "", style = "", extra = "" } = {}) =>
  `<button type="button" class="${esc(style)}" data-action="${esc(action)}" data-id="${esc(id)}" ${extra}>${esc(text)}</button>`;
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
};
function projectSetup(p) {
  const relink = btn("relink",p.relink ? "重新关联并授权" : "更换目录",{id:p.id,style:p.relink ? "primary":"secondary"});
  return `<div class="actions">${relink}
    ${p.enabled ? btn("rules","预览 Agent 规则",{id:p.id,style:"secondary"}) : ""}</div>
    ${p.relink ? helper("已保留历史。选定当前电脑上的文件夹后，才能重新读取和调用。") : ""}`;
}
function coverageStrip() {
  const {projects,items,showGuide}=state.data;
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
  if (!hasHistory() && showGuide && routeNow()[0]==="today" && !moved.length) {
    const step=(n,done,name,note,action)=>`<div class="starter"><span class="${done?"ready":""}">${done?"✓":n}</span><h3>${name}</h3>${helper(note)}<div>${action}</div></div>`;
    return `<section class="start-here">
      <div class="intro-heading"><h2>从一件小事开始</h2>${btn("hide-guide","收起指引",{style:"quiet"})}</div>
      <div class="start-steps">
      ${step(1,items.length,"记下第一件事","写下想法，之后可整理成需求。不接入 Codex 也能用。",
          items.length ? btn("capture","再记一条") : btn("capture","随手记一条",{style:"primary"}))}
      ${step(2,active.length && connected,"连接自己的 Codex","选择一个项目文件夹，按提示确认。只在本机登记工具，无需手写配置。",setup)}
      ${step(3,false,"在 Codex 新开会话","在同一目录工作。确认项目规则后，Agent 可以主动汇报后续进展。历史可在 Codex 页另行授权。",active.length ? href("projects","","查看项目") : "")}
      </div>
      <div class="actions">${add}${connect}${btn("restore-backup","从旧 Mac 恢复")}${manage}
      ${active.length ? href("projects","","设置 Agent 规则 →") : helper("项目接入后，可在「各项目」预览 Agent 规则。")}</div>
      </section>`;
  }
  return `<section class="intro-box"><div><b>${esc(heading)}</b>${helper(note)}</div>
    <div class="actions">${setup}${add}${connect}${manage}${moved.length ? href("projects","","去关联 →") : ""}</div>
    <div class="actions">${btn("backup","导出备份")}${btn("restore-backup","恢复或迁移")}${routeNow()[0]==="today" ? btn("show-guide","入门指引") : ""}</div>
    ${connected ? "" : helper("接入会在当前用户的 Codex 配置中登记本机工具。项目规则需单独确认。")}</section>`;
}

function mergedFeed() {
  const groups = new Map();
  for (const change of state.data.feed) {
    groups.set(change.id, {...change, page:"item"});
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

function todayView() {
  const {items,refs,demo,projects,last_seen,today} = state.data;
  const actionsNow = items.filter(actionable).sort(urgency);
  const first = actionsNow[0];
  const sourceActions = refs.filter(ref => !ref.stale && (["decision","acceptance"].includes(ref.status) ||
    (ref.follow && ref.follow <= today))).filter(ref => !items.some(item => !item.archived &&
    ([...item.refs, ...item.steps.flatMap(step => step.refs)]).includes(ref.id)));
  const remaining = actionsNow.length + sourceActions.length - 1;
  const focus = first || sourceActions[0];
  const firstName = first ? actionableName(first) : focus?.status === "decision" ? "等你决定" :
    focus?.status === "acceptance" ? "等你验收" : "到期跟进";
  const partial = !demo && (!state.data.scope_saved || projects.some(p => p.enabled && ["partial","pending","failed"].includes(p.state)));
  const firstPage = first ? "item" : "ref";
  const hero = focus ? `<section class="card hero"><span class="hero-label">${firstName} · ${remaining + 1} 件可处理</span>
    <h2>${esc(focus.title)}</h2>${line(focus.summary || focus.goal || focus.next || "打开原记录查看接下来要做什么。")}
    ${focus.next && focus.next !== focus.summary ? `<p class="dim small">${esc(focus.next)}</p>` : ""}
    ${actions(`<a class="button primary" href="${target(firstPage,focus.id)}">${focus.state === "decision" ? "看看怎么写" : "查看详情"}</a>`,
      first ? btn("snooze","稍后再看",{id:first.id}) : "", remaining > 0 ? btn("other-actions","查看其余") : "")}
    <div id="other-actions" hidden>${actionsNow.filter(item => item.id !== focus.id).map(value => itemRow(value)).join("")}
    ${sourceActions.filter(ref => ref.id !== focus.id).map(value => refRow(value)).join("")}</div></section>` :
    `<div class="strip"><span>${partial ? "已读取范围内暂无待决定事项" : "暂无待决定事项"}${actionsNow.length ? "" : " · 可继续查看工作变化"}</span></div>`;
  const active = items.filter(item => item.kind === "need" && !item.archived && !terminal.has(item.state)
    && !snoozed(item) && item.state !== "paused" && item.id !== focus?.id).sort(pinSort);
  const changes = mergedFeed();
  const distinct = new Set(changes.map(value => value.id));
  const activeRefs = refs.filter(ref => ref.type === "task" && !ref.stale && ref.id !== focus?.id && distinct.has(ref.id) &&
    !["closed","paused","unknown","conflict"].includes(ref.status)).sort((a,b) => b.occurred.localeCompare(a.occurred));
  const renderChange = change => `<div class="feed">
    <a href="${target(change.page,change.id)}">${esc(change.title)}</a>
    ${change.changes.slice(-3).reverse().map(entry => `<p>${["risk","failure"].includes(entry.kind) || entry.status === "failed" ?
      tag(entry.kind === "risk" ? "风险" : "失败","danger") + " " : ""}${esc(short(entry.detail,130))}</p>`).join("")}
    ${helper(change.changes.at(-1)?.occurred ? "发生 " + fmt(change.changes.at(-1).occurred) +
      " · 发现 " + fmt(change.discovered,true) + (change.count > 3 ? " · 共 " + change.count + " 条" : "") : fmt(change.discovered,true))}
    </div>`;
  const feed = changes.slice(0,3).map(renderChange).join("");
  const rest = changes.length > 3 ? `<details><summary>其余变化 · ${changes.length - 3} 组</summary>
    ${changes.slice(3).map(renderChange).join("")}</details>` : "";
  return title("今天的工作", today, href("review","","查看日周回顾")) + historyBanner() + coverageStrip() +
    `<div class="columns"><div>${hero}
    ${section("正在跟进", active.slice(0,5).map(item => itemRow(item,true)).join("") +
      activeRefs.slice(0,Math.max(0,5-active.length)).map(ref => refRow(ref,true)).join("") ||
      nothing("还没有要跟进的需求。可以随手记下一句，或到各项目查看原卡。"), href("needs","","全部需求 →"))}
    </div><aside class="stack">${projectReports()}${section(last_seen ? "上次查看后" : "最近七天的变化",
      (last_seen ? helper("从 " + fmt(last_seen,true) + " 开始") : "") +
      (feed || nothing("目前没有新的实质变化。")) + rest,
      feed ? btn("seen","记为已查看") : "")}
    ${section("近期成果", renderRecent(), href("results","","全部成果 →"))}</aside></div>`;
}

function renderRecent() {
  const results = collectedResults().filter(entry => entry.state !== "draft").slice(0,4);
  return results.map(entry => resultTile(entry,true)).join("") || nothing("成果会在这里汇总。");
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
  return `<div class="breadcrumb"><a class="button" href="${target(page)}" data-action="back">← ${esc(label)}</a></div>`;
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

function projectsView() {
  const {projects} = state.data;
  const status = filtersFor("projects").source || "";
  const selected = projects.filter(project => !status || (status === "checked" ?
    project.checked : status === "enabled" ? project.enabled : project.state === status));
  const command = projects.some(p=>p.enabled) ? btn("refresh","立即刷新") : "";
  return title("各项目", "按项目职责查看原卡、成果和接下来要做的事。",command) + historyBanner() + cxProjects() + coverageStrip() +
    `<div class="filters" data-filter-page="projects"><label><span class="small">读取状态</span>
      <select name="source" aria-label="读取状态">${options({"":"全部项目",checked:"曾读取过",enabled:"已纳入范围",failed:"读取失败",
        paused:"已暂停",unavailable:"未接入",empty:"无可用记录",excluded:"已排除"},status)}</select></label></div>
    <div class="project-list">${selected.map(projectCard).join("") || blank("选择上方的「添加项目」开始。")}</div>
`;
}

function projectCard(project) {
  const refs = state.data.refs.filter(ref => ref.project === project.id && !ref.stale);
  const waiting = refs.filter(ref => ["acceptance_external","external","data","failed","review"].includes(ref.status))
    .sort((a,b) => b.occurred.localeCompare(a.occurred));
  const latest = [...refs].filter(ref => ["released","verified"].includes(ref.status))
    .sort((a,b) => b.occurred.localeCompare(a.occurred))[0];
  const report = state.data.reports?.find(note => note.project === project.id);
  return `<section class="card mini-card">${row({page:"project",id:project.id,title:project.label,
    subtitle:project.scope,badge:tag(project.state_label,tagClass(project.state))})}
    ${report ? helper("Agent 简报 · " + fmt(report.at,true) + " · " + short(report.summary,96)) : ""}
    ${project.indexed ? helper(`${project.state === "ready" ? "在办索引" : "已读在办 " + project.indexed + " 张"}
      · 推进 ${project.active} 件 · 等待或待核对 ${project.waiting} 件`) : ""}
    ${project.preserved ? helper(`保留上次读取 ${project.preserved} 条`) : ""}
    ${waiting[0] ? `<p class="small">待办条件 · ${esc(short(waiting[0].next || waiting[0].summary,96))}</p>` : ""}
    ${latest ? `<p class="small">近期成果 · ${esc(latest.title)}</p>` : ""}
    ${projectSetup(project)}
    ${project.last_success ? helper("最近成功 " + fmt(project.last_success,true)) : ""}</section>`;
}

function projectView(id) {
  const project = projectFor(id);
  if (!project) return blank("没有找到这个项目。",href("projects","","各项目"));
  const refs = state.data.refs.filter(ref => ref.project === id).sort((a,b) =>
    Number(Boolean(a.stale))-Number(Boolean(b.stale)) || b.occurred.localeCompare(a.occurred));
  const items = state.data.items.filter(item => item.project === id || item.refs.some(ref => refFor(ref)?.project === id));

  return `<div class="narrow stack">${back("projects","返回各项目")}${title(project.label,project.scope,tag(project.state_label,tagClass(project.state)))}
    ${projectSetup(project)}
    ${projectReports(id)}
    ${section("读取情况", `${helper(project.last_success ? "最近成功 " + fmt(project.last_success,true) : "尚无成功读取记录")}
      ${project.checked ? helper("最近尝试 " + fmt(project.checked,true)) : ""}
      ${project.indexed ? line(`${project.state === "ready" ? "在办索引" : "已读在办"} ${project.indexed} 张
        · 推进 ${project.active} 件 · 等待或待核对 ${project.waiting} 件`) : ""}
      ${project.preserved ? line(`保留上次读取 ${project.preserved} 条，原卡标注旧值及日期。`) : ""}
      ${project.issues?.length ? `<details open><summary>查看读取缺口 · ${project.issues.length}</summary>
      <ul>${project.issues.map(value => `<li>${esc(value)}</li>`).join("")}</ul></details>` : ""}
      ${project.excluded?.length ? `<details><summary>本轮排除的记录</summary><ul>${project.excluded.map(value => `<li>${esc(value)}</li>`).join("")}</ul></details>` : ""}
      ${project.paths.map(p => `<p class="metadata code">${esc(p)}</p>`).join("")}`,
      btn("project-name","设置业务名称",{id}))}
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
      <input id="search-field" autocomplete="off" type="search" placeholder="例如：设计评审、版本发布" value="${esc(query)}"></label>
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

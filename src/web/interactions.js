"use strict";

const fieldLabel = (name, label, value = "", opts = {}) => {
  const {area = false, required = false, type = "text", max = area ? 4000 : 240, placeholder = ""} = opts;
  const common = `name="${esc(name)}" aria-label="${esc(label)}" ${required ? "required" : ""} placeholder="${esc(placeholder)}"`;
  return `<label><span>${esc(label)}</span>${area ?
    `<textarea ${common} maxlength="${max}">${esc(value)}</textarea>` :
    `<input ${common} type="${type}"${type === "text" ? ` maxlength="${max}"` : ""} value="${esc(value)}">`}</label>`;
};
const selectLabel = (name,label,values,value) =>
  `<label><span>${esc(label)}</span><select name="${esc(name)}" aria-label="${esc(label)}">${options(values,value)}</select></label>`;
const projectsOptions = () => ({"":"待归类", ...Object.fromEntries(
  state.data.projects.filter(p => p.available !== "excluded").map(p=>[p.id,p.label]))});
const formTag = (name, body, submit) => `<form class="form-stack" data-form="${name}">${body}
  <div class="tip error" data-form-error role="alert" hidden></div>
  <footer class="actions inline"><button class="primary">${esc(submit)}</button>${btn("dismiss","取消")}</footer></form>`;
const selectedValues = form => Object.fromEntries(new FormData(form));
const reason = (text = "记录原因", required = false) => fieldLabel("reason",text,"",{area:true,max:2000,required});
const randomKey = () => crypto.randomUUID();
let returnFocus, returnURL, activeForm, planContext, announcement, csrf = "", navigatedURL = "";
const navMemo = new Map();
const currentURL = () => location.pathname + location.hash;

class RequestError extends Error {
  constructor(message,status,data) { super(message); this.status = status; this.data = data; }
}

async function api(path, {body,token, signal} = {}) {
  const init = {credentials:"same-origin",cache:"no-store",signal};
  if (body !== undefined) {
    init.method = "POST";
    init.headers = {"Content-Type":"application/json","X-Shijindu":csrf,"Idempotency-Key":token || randomKey()};
    init.body = JSON.stringify(body);
  }
  let response;
  try { response = await fetch("/api" + path,init); }
  catch { throw new RequestError("本机服务暂时无法连接。可以重试。",0); }
  const result = await response.json().catch(() => ({}));
  if (!response.ok) throw new RequestError(result.error || "本机服务暂时无法完成操作。",response.status,result.data);
  return result;
}

async function load({draw = true} = {}) {
  const data = await api("/state");
  state.data = data;
  state.lastError = "";
  csrf = data.csrf;
  if (draw) render();
  return data;
}

function tell(message, links = "") {
  clearTimeout(announcement);
  notice.innerHTML = `<span>${esc(message)}</span>${links}${btn("hide-notice","关闭",{extra:'aria-label="关闭提示"'})}`;
  notice.hidden = false;
  announcement = setTimeout(() => { notice.hidden = true; },links ? 14000 : 6000);
}

function jump(page,id = "",{replace = false, focus = true} = {}) {
  const to = target(page,id);
  if (to === location.hash) return;
  navMemo.set(currentURL(),window.scrollY);
  history[replace ? "replaceState" : "pushState"]({sj:true, depth:(history.state?.depth || 0) + (replace ? 0 : 1)},"",to);
  void navigate({focus});
}

async function navigate({restore = false,focus = true} = {}) {
  const url = currentURL();
  navigatedURL = url;
  render();
  const [page,id] = routeNow();
  if (restore) requestAnimationFrame(() => window.scrollTo(0,navMemo.get(url) || 0));
  else window.scrollTo(0,0);
  if (focus) {
    if (page === "search") view.querySelector("#search-field")?.focus({preventScroll:true});
    else document.querySelector("#main").focus({preventScroll:true});
  }
  if (!state.data) return;
  if (page === "item" && itemFor(id)) {
    try {
      const detail = await api("/items/" + encodeURIComponent(id));
      state.detail.set(id,detail);
      if (currentURL() === url) {
        const history = view.querySelector("#item-history");
        if (history) history.querySelector(".metadata")?.insertAdjacentHTML("afterend",
          '<ol class="history">' + detail.history.map(value =>
            `<li>${esc(value.comment)} ${helper(fmt(value.occurred,true))}</li>`).join("") + "</ol>");
        history?.querySelector(":scope > p.metadata")?.remove();
      }
    } catch (error) {
      if (currentURL() === url) view.querySelector("#item-history p")?.replaceChildren(error.message);
    }
  }
  if (page === "review" && id) {
    try {
      const value = await api("/reviews/" + encodeURIComponent(id));
      if (currentURL() === url) { state.review = value; render(); }
    } catch (error) { if (currentURL() === url) tell(error.message); }
  }
}

function popup(titleText, content, {wide = false, capture = false} = {}) {
  if (!dialog.open) {
    returnFocus = document.activeElement;
    returnURL = currentURL();
  }
  dialog.className = "popup" + (wide ? " wider" : "");
  dialog.dataset.capture = capture ? "yes" : "";
  dialog.innerHTML = `<header><h2 id="dialog-title">${esc(titleText)}</h2>
    ${btn("dismiss","×",{extra:'aria-label="关闭弹层"'})}</header>${content}`;
  activeForm = dialog.querySelector("form");
  if (!dialog.open) dialog.showModal();
  dialog.scrollTop = 0;
  const focus = (capture ? dialog.querySelector("textarea[name=text]") :
    dialog.querySelector("[data-first]") || dialog.querySelector("textarea,input:not([type=checkbox]),select")) ||
    dialog.querySelector("header button");
  focus?.focus();
}

function close() {
  if (dialog.open && !activeForm?.dataset.saving) dialog.close();
}

function savedDraft() {
  try { return JSON.parse(localStorage.getItem("shijindu-capture-v1") || "{}"); }
  catch { return {}; }
}

function saveDraft() {
  if (dialog.dataset.capture !== "yes" || !activeForm) return;
  const values = selectedValues(activeForm);
  try { localStorage.setItem("shijindu-capture-v1",JSON.stringify({...values,
    request:activeForm.dataset.request || "", signature:activeForm.dataset.signature || ""})); }
  catch { /* input remains in the dialog */ }
}

function removeDraft() {
  try { localStorage.removeItem("shijindu-capture-v1"); } catch { /* private mode */ }
}

function capture({kind = "idea",preset = "",related = "",reference = ""} = {}) {
  const draft = savedDraft();
  const ref = refFor(reference);
  const restored = Boolean(draft.text && !preset && !ref);
  const values = restored ? draft : {text:preset || ref?.title || "",kind,project:ref?.project || "",related,ref:reference};
  const relativeTo = values.related && itemFor(values.related);
  popup(ref ? "记一条关联需求" : "随手记",formTag("capture",
    `${fieldLabel("text",(values.kind || kind) === "need" ? "想解决什么？" : "记下一句话",values.text || "",
      {area:true,required:true,max:12000,placeholder:"写下想法或需要跟进的事"})}
    ${restored ? helper("已恢复上次没提交的输入。") : ""}
    ${relativeTo ? helper("关联当前记录 · " + relativeTo.title) : ""}
    ${ref ? helper("保留原卡关联 · " + ref.title) : ""}
    <input type="hidden" name="related" value="${esc(values.related)}"><input type="hidden" name="ref" value="${esc(values.ref)}">
    <div class="fields">${selectLabel("kind","放到",{"idea":"想法","need":"我的需求"},values.kind || kind)}
    ${selectLabel("project","业务或项目（选填）",projectsOptions(),values.project || "")}</div>
    <details><summary>优先级和日期（选填）</summary><div class="fields">
      ${selectLabel("priority","优先级",C().priority,values.priority || "")}
      ${fieldLabel("due","截止日",values.due || "",{type:"date"})}
      ${fieldLabel("occurred","实际发生日期",values.occurred || "",{type:"date"})}</div></details>
    ${helper("按 Ctrl 或 ⌘ 加 Enter 保存。")}`,"记下来"),{capture:true});
  if (restored) {
    activeForm.dataset.request = draft.request || "";
    activeForm.dataset.signature = draft.signature || "";
  }
}

function edit(item) {
  popup(item.kind === "idea" ? "修改想法" : "修改需求",formTag("edit",`
    ${fieldLabel("title","标题",item.title,{required:true})}
    ${item.kind === "need" ? `${fieldLabel("goal","想解决什么",item.goal,{area:true})}
      ${fieldLabel("summary","目前结论",item.summary,{area:true})}
      ${fieldLabel("next","下一步",item.next,{area:true})}
      ${fieldLabel("owner","由谁跟进",item.owner)}` :
      fieldLabel("summary","补充想法",item.summary,{area:true})}
    <div class="fields">${selectLabel("project","业务或项目",projectsOptions(),item.project)}
      ${selectLabel("priority","优先级",C().priority,item.priority)}
      ${fieldLabel("follow","下次跟进日",item.follow,{type:"date"})}
      ${fieldLabel("due","截止日",item.due,{type:"date"})}</div>
    ${fieldLabel("aliases","搜索别名",item.aliases,{max:1500,placeholder:"常用叫法、报表编号"})}
    ${fieldLabel("related","关联已有个人记录编号",item.related.join(" "),{max:1000,placeholder:"多个编号用空格隔开"})}
    <label class="check"><input type="checkbox" name="blocks"${item.blocks ? " checked" : ""}>当前会阻止其他工作</label>
    ${item.kind === "need" ? `<details${item.state === "decision" ? " open" : ""}><summary>建议文案及影响</summary>
    ${fieldLabel("acceptance","建议或要验收的内容",item.acceptance,{area:true,max:5000})}
    ${fieldLabel("impact","影响和主要代价",item.impact,{area:true})}</details>` : ""}`,"保存修改"));
  setItemForm(item);
}

function setItemForm(item) {
  activeForm.dataset.item = item.id;
  activeForm.dataset.rev = String(item.rev);
  activeForm._initial = selectedValues(activeForm);
}

function drawPlanRefs(query) {
  const list = dialog.querySelector("#plan-refs");
  if (!list || !planContext) return;
  const used = new Set(planContext.refs);
  const source = state.data.refs.map(ref=>({ref,rank:score(query,ref.title,ref.id,
    [ref.aliases,ref.summary,projectLabel(ref.project)].join(" "))}));
  const selected = source.filter(value => used.has(value.ref.id));
  const hits = source.filter(value=> !used.has(value.ref.id) && (query.trim() ? value.rank : true))
    .sort((a,b)=>b.rank-a.rank||b.ref.occurred.localeCompare(a.ref.occurred)).slice(0,14);
  list.innerHTML = [...selected,...hits].map(({ref}) => `<label class="check">
    <input type="checkbox" data-ref-check value="${esc(ref.id)}"${used.has(ref.id) ? " checked" : ""}>
    <span>${esc(ref.title)}<span class="metadata"> · ${esc(projectLabel(ref.project))}</span></span></label>`).join("") ||
    nothing("没有匹配的可读原卡。可先保存需求，稍后关联。");
  for (const id of used) {
    if (!refFor(id)) list.insertAdjacentHTML("beforeend",`<label class="check">
      <input type="checkbox" data-ref-check value="${esc(id)}" checked>
      <span>${esc(id)} · 当前不可读</span></label>`);
  }
  dialog.querySelector("#ref-count").textContent = `已选 ${used.size} 张原卡`;
}

function plan(item) {
  planContext = {refs:new Set(item.refs)};
  const similar = searchEntries(item.title).filter(value => value.kind === "result" ||
    value.kind === "item" && value.entry.id !== item.id && value.entry.results?.length).slice(0,4);
  popup(item.kind === "idea" ? "把想法整理成需求" : "编辑计划与原卡",formTag("plan",`
    <div class="tip"><b>记录时的原话</b>${line(item.original)}</div>
    ${similar.length ? `<details><summary>查看可能可沿用的成果</summary>${similar.map(({entry,kind}) =>
      kind === "result" ? resultTile(entry,true) : itemRow(entry)).join("")}</details>` : ""}
    ${fieldLabel("title","业务问题",item.title,{required:true})}
    ${fieldLabel("goal","想解决什么",item.goal,{area:true,placeholder:"一句话即可，稍后也可以补充"})}
    ${fieldLabel("acceptance","怎样算做完",item.acceptance,{area:true,max:5000})}
    <details open><summary>已有原卡与关联</summary>
      ${fieldLabel("ref_query","查找可复用原卡")}
      <div class="check-list" id="plan-refs"></div><p id="ref-count" class="metadata"></p>
    </details>
    <div><div class="card-title"><h3>计划步骤</h3>${btn("add-step","加一步")}</div><div class="stack" id="plan-steps"></div></div>
    <details><summary>导入一份已有的 Codex 建议</summary>
    <p class="small">可粘贴既有建议的 JSON。预览后在本页修改并保存。</p>
    ${fieldLabel("plan_json","建议内容","",{area:true,max:50000})}
    ${btn("import-plan","预览并填入建议")}</details>
    ${fieldLabel("plan_basis","计划依据（选填）",item.plan_basis,{max:3000})}
    ${helper("保存后是一份个人计划。原卡执行方和发布状态以原项目为准。")}`,"保存需求计划"),{wide:true});
  setItemForm(item);
  const guess = "";
  dialog.querySelector('[name=ref_query]').value = guess;
  for (const step of item.steps) addStep(step);
  drawPlanRefs(guess);
}

function addStep(step = {}) {
  const list = dialog.querySelector("#plan-steps");
  if (list.children.length >= 24) { problem(activeForm,"最多记录 24 步。"); return; }
  const badge = step.refs || [];
  const candidates = Object.fromEntries(state.data.refs.map(ref=>[ref.id, ref.title]));
  for (const id of badge) if (!candidates[id]) candidates[id] = id;
  const node = document.createElement("div");
  node.className = "tip step";
  node.dataset.stepId = step.id || "";
  node._otherRefs = badge.slice(1);
  node.innerHTML = `
    ${fieldLabel("step_title","独立结果或验收步骤",step.title,{required:true})}
    <div class="fields">${selectLabel("step_condition","执行条件",C().conditions,step.condition || "required")}
    ${fieldLabel("step_owner","建议由谁跟进",step.owner)}
    ${fieldLabel("step_depends","依赖或触发条件",step.depends,{max:500})}
    ${fieldLabel("step_basis","怎样核验",step.basis,{max:2000})}</div>
    ${selectLabel("step_ref","复用原卡（选填）",{"":"未关联",...candidates},badge[0] || "")}
    <label class="check"><input type="checkbox" name="step_verified"${step.verified ? " checked" : ""}>已验收这一步</label>
    <label class="check"><input type="checkbox" name="step_trigger"${step.trigger ? " checked" : ""}>条件已发生（仅用于条件触发）</label>
    ${actions(btn("up-step","上移"),btn("down-step","下移"),btn("remove-step","删去这一步",{style:"delete"}))}`;
  list.append(node);
  return node;
}

function importPlan() {
  const form = activeForm;
  try {
    const value = JSON.parse(form.elements.plan_json.value);
    if (!value || typeof value !== "object" || Array.isArray(value)) throw new Error();
    const fields = ["title","goal","acceptance","plan_basis"];
    for (const key of fields) if (value[key] != null && typeof value[key] !== "string") throw new Error();
    const refs = value.refs ?? [];
    const steps = value.steps ?? [];
    if (!Array.isArray(refs) || refs.some(id => typeof id !== "string") || refs.length > 40 ||
      !Array.isArray(steps) || steps.length > 24 || steps.some(step =>
        !step || typeof step.title !== "string" || !step.title.trim() ||
        ["owner","depends","basis"].some(key=> step[key] != null && typeof step[key] !== "string") ||
        step.condition && !Object.hasOwn(C().conditions,step.condition) ||
        step.refs && (!Array.isArray(step.refs) || step.refs.some(id=>typeof id !== "string")))) throw new Error();
    const unread = new Set();
    const known = id => { if (refFor(id)) return true; unread.add(id); return false; };
    for (const key of fields) if (value[key]) form.elements[key].value = value[key];
    for (const id of refs.filter(known)) planContext.refs.add(id);
    const list = dialog.querySelector("#plan-steps");
    list.replaceChildren();
    for (const step of steps) addStep({
      title:step.title, condition:step.condition, owner:step.owner, depends:step.depends, basis:step.basis,
      refs:(step.refs || []).filter(known)
    });
    drawPlanRefs(form.elements.ref_query.value);
    problem(form,unread.size ? `建议已填入待编辑区域。有 ${unread.size} 张原卡不在可读范围。` : "");
    tell("建议已填入。核对后可保存需求计划。");
  } catch {
    problem(form,"未识别建议格式。可参考项目中的建议示例，或直接填写计划。");
  }
}

function snooze(item) {
  popup("稍后再看",formTag("snooze",
    `${helper("可在「我的需求」或「想法」的「稍后看」筛选里随时找回。")}
    ${selectLabel("when","何时再看",{tomorrow:"明天",next:"下周一",date:"自定日期",bookmark:"仅收藏"},"tomorrow")}
    ${fieldLabel("date","自定日期","",{type:"date"})}`,"移入稍后看"));
  setItemForm(item);
}

function dateAdd(start, days) {
  const date = new Date(start + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0,10);
}

function decision(item) {
  const revisiting = item.state !== "decision";
  popup(revisiting ? "更改你的决定" : "记录你的决定",formTag("decision",`
    ${selectLabel("choice","决定",{"accept":"接受这个方案","revise":"提出修改","reopen":"恢复为待决定"},
      revisiting ? "reopen" : "accept")}
    ${fieldLabel("proposal","具体文案或方案",item.acceptance,{area:true,max:5000})}
    ${item.impact ? `<div class="tip"><h3>业务影响</h3>${line(item.impact)}</div>` : ""}
    ${reason("补充原因或修改意见")}
    ${helper("保存的是个人决定。执行状态为尚未下发。")}`,"记录决定"));
  setItemForm(item);
}

function transition(item) {
  const choose = item.kind === "idea" ? (item.state === "unadopted" ? {planned:"重新考虑"} : {unadopted:"暂不采纳"}) :
    Object.fromEntries(Object.entries(C().states).filter(([key]) => key !== "unadopted" && key !== item.state));
  const selected = item.kind === "idea" ? Object.keys(choose)[0] : item.state === "done" ? "acceptance" :
    item.state === "acceptance" ? "done" : item.state === "planned" ? "active" : "planned";
  popup(item.kind === "idea" ? "更新想法状态" : "更新个人进度",formTag("transition",`
    ${selectLabel("state","更新为",choose,selected)}
    ${reason("变更原因或接受范围",true)}
    <div id="close-basis"${selected !== "done" ? " hidden" : ""}>
      ${selectLabel("close_basis","完成依据",{verified:"必要结果已有核验",accepted:"本人明确接受上述范围"},"verified")}</div>
    ${helper("保留历史。原项目进度继续以原卡为准。")}`,"更新状态"));
  setItemForm(item);
}

function resultForm(item) {
  popup("补充成果",formTag("result",`
    ${fieldLabel("title","成果名称","",{required:true,max:180})}
    <div class="fields">${selectLabel("kind","成果类型",C().resultTypes,"conclusion")}
    ${selectLabel("state","核验状态",C().resultStates,"delivered")}</div>
    ${fieldLabel("summary","现有结论","",{area:true,required:true})}
    ${fieldLabel("limit","适用范围或已知限制","",{area:true,max:3000})}
    ${fieldLabel("url","HTTPS 链接（选填）","",{type:"url",max:1000})}
    ${fieldLabel("file","本机资料目录内相对路径（选填）","",{max:340})}
    ${fieldLabel("occurred","实际交付日期（选填）","",{type:"date"})}`,"保存成果"));
  setItemForm(item);
}

function noteForm(item, kind) {
  const body = kind === "note" ? `${fieldLabel("text","补充说明","",{area:true,required:true,max:5000})}
    <div class="fields">${selectLabel("kind","记录类型",{note:"一般说明",progress:"实际进展",risk:"风险",failure:"失败"},"note")}
    ${fieldLabel("occurred","实际发生日期（选填）","",{type:"date"})}</div>` :
    `${fieldLabel("statement","当时的判断","",{area:true,required:true,max:2500})}
    ${fieldLabel("expectation","预期（选填）","",{area:true,max:3000})}
    ${fieldLabel("counterexample","哪些情况会改变判断（选填）","",{area:true,max:3000})}
    ${fieldLabel("effect","后续效果（选填）","",{area:true,max:3000})}`;
  popup(kind === "note" ? "补充说明" : "记录重要判断",formTag(kind,body,"保存"));
  setItemForm(item);
}

async function showScope() {
  const scope = await api("/work/scope");
  popup("项目权限",formTag("scope",`
    ${scope.root ? helper(scope.root) : helper("当前未选择目录。")}
    <input type="hidden" name="proof" value="${esc(scope.proof)}">
    <div class="stack">${scope.projects.map(project => {
      const enabled = projectFor(project.id)?.enabled;
      const available = project.available === "pending";
      return `<div class="tip"><label class="check">
      <input type="checkbox" name="project" value="${esc(project.id)}"${enabled ? " checked" : ""}${available ? "" : " disabled"}>
      <span><b>${esc(project.label)}</b>${helper(project.scope)}</span></label>
      ${available ? `<details><summary>核对读取入口</summary>${project.paths.map(path=>helper(path)).join("")}
        <ul class="small">${project.allowed.map(path=>`<li>${esc(path)}</li>`).join("")}</ul></details>` :
        helper(project.available === "excluded" ? "已排除" : "未接入")}</div>`;
    }).join("")}</div>`,"保存读取范围"),{wide:true});
}

function projectName(project) {
  popup("项目显示名称",formTag("project",`
    <input type="hidden" name="project" value="${esc(project.id)}">
    ${fieldLabel("label","业务名称",project.label,{max:80})}
    ${fieldLabel("aliases","另加搜索别名",project.custom_aliases || "",{max:500})}
    ${helper("显示名称和搜索别名只在这台 Mac 上生效。")}`,"保存名称"));
}

function problem(form, message, button = "") {
  const error = form.querySelector("[data-form-error]");
  if (!error) return;
  error.hidden = !message;
  error.innerHTML = `${esc(message)}${button}`;
  if (message && !button) {
    error.tabIndex = -1;
    error.focus({preventScroll:true});
    error.scrollIntoView({block:"nearest"});
  }
}

function stepsBody() {
  return [...dialog.querySelectorAll(".step")].map(node => {
    const find = name => node.querySelector('[name="step_' + name + '"]');
    return {id:node.dataset.stepId,title:find("title").value,condition:find("condition").value,
      owner:find("owner").value,depends:find("depends").value,basis:find("basis").value,
      trigger:find("trigger").checked,verified:find("verified").checked,
      refs:[find("ref").value,...node._otherRefs].filter(Boolean)};
  });
}

function formBody(form, raw) {
  const action = form.dataset.form;
  const body = {...raw,action};
  if (form.dataset.item) Object.assign(body,{id:form.dataset.item,rev:Number(form.dataset.rev)});
  if (action === "edit") {
    for (const [key,value] of Object.entries(raw)) if (value === form._initial[key]) delete body[key];
    if (raw.related !== form._initial.related) body.related = raw.related.trim().split(/[\s、，,]+/).filter(Boolean);
    if (raw.blocks !== form._initial.blocks) body.blocks = Boolean(raw.blocks);
  }
  if (action === "plan") {
    delete body.ref_query;
    delete body.plan_json;
    for (const key of Object.keys(raw)) if (key.startsWith("step_")) delete body[key];
    body.steps = stepsBody();
    body.refs = [...planContext.refs];
  }
  if (action === "snooze") {
    body.bookmark = raw.when === "bookmark";
    body.date = ({
      tomorrow:dateAdd(state.data.today,1),next:dateAdd(state.data.week_start,7),
      date:raw.date,bookmark:""
    })[raw.when];
  }
  return body;
}

async function handleSubmit(form) {
  if (form.dataset.saving) return;
  const raw = selectedValues(form);
  const name = form.dataset.form;
  let endpoint = "/records";
  let body = formBody(form,raw);
  if (name === "scope") {
    endpoint = "/work/scope";
    body = {proof:raw.proof,enabled:new FormData(form).getAll("project")};
  } else if (name === "project") {
    endpoint = "/projects";
    body = raw;
  } else if (name === "review") {
    endpoint = "/reviews/preview";
    body = raw;
  }
  const signature = JSON.stringify(body);
  if (signature !== form.dataset.signature || !form.dataset.request) {
    form.dataset.request = randomKey();
    form.dataset.signature = signature;
  }
  if (name === "capture") saveDraft();
  problem(form,"");
  form.dataset.saving = "yes";
  const save = form.querySelector("button:not([type])");
  if (save) save.disabled = true;
  form.setAttribute("aria-busy","true");
  try {
    const result = await api(endpoint,{body,token:form.dataset.request});
    if (name === "review") {
      const filters = filtersFor("review");
      Object.assign(filters,raw);
      state.review = result;
      if (routeNow()[1]) jump("review");
      else render();
      return;
    }
    const top = window.scrollY;
    if (result.item) {
      const detail = await api("/items/" + encodeURIComponent(result.item.id));
      state.detail.set(result.item.id,detail);
      const index = state.data.items.findIndex(value=>value.id === result.item.id);
      if (index < 0) state.data.items.unshift(detail.item);
      else state.data.items[index] = detail.item;
      if (name === "capture") removeDraft();
      try { await load(); }
      catch { render(); }
    } else await load();
    window.scrollTo(0,top);
    delete form.dataset.saving;
    if (dialog.contains(form)) close();
    if (name === "capture") {
      tell(`${result.message} · ${result.item.id}`,href("item",result.item.id,"打开") +
        btn("undo-capture","撤销",{id:result.item.id,extra:`data-rev="${result.item.rev}"`}));
    } else if (name === "snooze") {
      tell(result.message,btn("unsnooze","撤销",{id:result.item.id,extra:`data-rev="${result.item.rev}"`}));
    } else if (name === "scope") {
      tell(result.message);
      void autoRefresh(true);
    } else {
      tell(result.message || "已保存");
    }
  } catch (error) {
    if (error.status === 409 && error.data?.item) {
      form._newVersion = error.data.item;
      problem(form,error.message,btn("reload-version","查看最新版本后继续",{style:"secondary"}));
    } else {
      problem(form,error.message);
      if (!form.querySelector("[data-form-error]")) tell(error.message);
    }
  } finally {
    delete form.dataset.saving;
    form.removeAttribute("aria-busy");
    if (save) save.disabled = false;
  }
}

async function direct(item, action, extra = {}, version) {
  const result = await api("/records",{body:{action,id:item.id,rev:version || item.rev,...extra}});
  const readBack = await api("/items/" + encodeURIComponent(item.id));
  state.detail.set(item.id,readBack);
  const top = window.scrollY;
  await load();
  window.scrollTo(0,top);
  const undo = action === "archive" ? btn("restore","撤销归档",{id:item.id,extra:`data-rev="${result.item.rev}"`}) :
    action === "pin" ? btn("pin","撤销",{id:item.id,extra:`data-rev="${result.item.rev}"`}) : "";
  tell(result.message,undo);
}

function handoff(item, ref) {
  const reachable = item ? [...new Set([...item.refs,...item.steps.flatMap(step=>step.refs)])].map(refFor).filter(Boolean) : [ref];
  const links = reachable.map(value => [value.title,value.id,value.path,value.version,value.url].filter(Boolean).join(" · "));
  return [`目标｜${item ? item.goal || item.title : ref.title}`,
    `已确认｜${item ? item.summary || "待补充" : ref.summary}`,
    `范围与待核实｜${item ? item.results.map(r=>r.limit).filter(Boolean).join("；") || item.acceptance || "沿原依据核实" :
      ref.stale ? ref.conflict : ref.wait || "沿原卡核实尚未验收的范围"}`,
    `接下来｜${item ? [item.owner,item.next].filter(Boolean).join(" · ") || "待安排" :
      [ref.owner,ref.next].filter(Boolean).join(" · ") || "沿原卡确认"}`,
    `依据｜${links.join("\n      ") || (item ? item.id : "待补充")}`,
    "授权边界｜先核对原卡与当前范围。此说明仅供续办，外部发送、修改、发布和实施另行授权。"].join("\n");
}

async function copyText(textValue, titleText) {
  try {
    await navigator.clipboard.writeText(textValue);
    tell("已复制到剪贴板");
  } catch {
    popup(titleText,`<div class="form-stack">${fieldLabel("copy",titleText,textValue,{area:true,max:8000})}</div>`);
    dialog.querySelector("textarea")?.select();
  }
}

async function operate(action, element) {
  if(dialog.open && element.closest(".home-options") && action!=="scope")close();
  if(action==="cx-project-open" && dialog.open)close();
  if (action.startsWith("cx-")) return codexAction(action,element);
  const id = element.dataset.id;
  const item = itemFor(id);
  const ref = refFor(id);
  const version = Number(element.dataset.rev) || undefined;
  switch (action) {
    case "capture": {
      const [page,key] = routeNow();
      return capture({kind:id === "need" ? "need" : "idea",related:page === "item" ? key : ""});
    }
    case "capture-ref": return capture({kind:"need",reference:id});
    case "directory-reset": directoryQuery="";filtersFor("projects").source="";
      try {sessionStorage.removeItem("sj-filters-projects");}catch{}return render();
    case "home-read": {
      if(dialog.open)close();
      return homeRead(id);
    }
    case "home-group": {
      const list=homeRows().filter(r=>r.group===id);
      if(!list.length)return tell("进展已更新，请重新选择。");
      return popup(list[0].label,list.map(r=>`<button class="follow-link" data-action="home-read" data-id="${esc(r.key)}"><small>${homeKinds[r.kind]} · ${esc(fmt(r.at,true))}</small>${esc(short(r.name,110))}</button>`).join(""));
    }
    case "health": case "copies": case "background": case "login":
      return window.webkit.messageHandlers.desktop.postMessage(action);
    case "health-projects":close();return jump("projects");
    case "health-queue":close();digestMode="review";return jump("codex");
    case "home-manage": return popup("工作台管理",`<div class="home-options">${coverageStrip()}</div>`);
    case "home-filter": {
      homeFilter=id;homeLimit=6;render();
      view.querySelector('.home-tabs [aria-pressed="true"]')?.focus({preventScroll:true});return;
    }
    case "home-more": homeLimit+=6;return render();
    case "home-refresh": {
      element.disabled=true;
      try {
        await Promise.all([pollHistory("refresh"),refreshSources()]);
        await load();
        tell("已重新读取项目，正在检查会话更新");
      } finally {element.disabled=false;}
      return;
    }
    case "search": return jump("search");
    case "search-capture": return capture({preset:id});
    case "dismiss": return close();
    case "hide-notice": notice.hidden = true; return;
    case "edit": return edit(item);
    case "plan": return plan(item);
    case "add-step": addStep()?.querySelector("input")?.focus(); return;
    case "import-plan": return importPlan();
    case "remove-step": element.closest(".step").remove(); return;
    case "up-step": {
      const step = element.closest(".step");
      if (step.previousElementSibling) step.previousElementSibling.before(step);
      element.focus();
      return;
    }
    case "down-step": {
      const step = element.closest(".step");
      step.nextElementSibling?.after(step);
      element.focus();
      return;
    }
    case "snooze": return snooze(item);
    case "unsnooze": return direct(item,"unsnooze",{},version);
    case "decision": return decision(item);
    case "transition": return transition(item);
    case "result": return resultForm(item);
    case "note": case "judgment": return noteForm(item,action);
    case "pin": return direct(item,"pin",{value:!item.pinned},version);
    case "undo-capture": case "archive": return direct(item,"archive",{},version);
    case "restore": return direct(item,"restore",{},version);
    case "copy": return copyText(handoff(item),"续办说明");
    case "copy-ref": return copyText(handoff(null,ref),"续办说明");
    case "evidence": {
      const result = await api("/evidence/preview",{body:{ref:id,index:Number(element.dataset.index)}});
      return popup(result.title,`<div class="stack">${helper(result.path + " · " + result.version)}
        <div class="tip">${line(result.excerpt)}</div></div>`);
    }
    case "copy-path": return copyText([ref.checkout,ref.path].filter(Boolean).join("/"),"原文件路径");
    case "restore-backup": return window.webkit.messageHandlers.desktop.postMessage("restore");
    case "setup": case "backup": case "hide-guide": case "show-guide":
      return window.webkit.messageHandlers.desktop.postMessage(action);
    case "relink": case "rules": {
      const p=projectFor(id);
      return window.webkit.messageHandlers.desktop.postMessage({action,id,label:p.label,index:p.index});
    }
    case "folder": return window.webkit.messageHandlers.desktop.postMessage("add");
    case "connect": return window.webkit.messageHandlers.desktop.postMessage("connect");
    case "scope": return showScope();
    case "project-name": return projectName(projectFor(id));
    case "reload": await load(); return navigate();
    case "seen":
      await api("/seen",{body:{through:state.data.as_of}});
      await load();
      return tell("已记下查看位置");
    case "refresh": {
      const label = element.innerHTML;
      element.disabled = true;
      element.textContent = "读取中…";
      try {
        const outcome = await refreshSources();
        await load();
        const failures = Object.values(outcome.projects).filter(value=>["failed","partial"].includes(value.status)).length;
        tell(failures ? `读取结束 · ${failures} 个项目有缺口` : outcome.message);
      } finally { element.disabled = false; element.innerHTML = label; }
      return;
    }
    case "save-review": {
      const filter = filtersFor("review");
      const review = await api("/reviews",{body:{kind:filter.kind || "week",date:filter.date || state.data.today}});
      state.review = review;
      await load({draw:false});
      jump("review",review.id);
      return tell("已保存回顾");
    }
    case "other-actions": {
      const other = view.querySelector("#other-actions");
      other.hidden = !other.hidden;
      element.textContent = other.hidden ? "查看其余" : "收起其余";
      element.setAttribute("aria-expanded",String(!other.hidden));
      return;
    }
    case "reload-version": {
      const form = element.closest("form");
      const latest = form._newVersion;
      const changes = Object.entries(form._initial).filter(([key,value]) =>
        Object.hasOwn(latest,key) && String(latest[key]) !== String(value)).map(([key]) => key);
      const labels = {title:"标题",summary:"结论",goal:"目标",acceptance:"方案",next:"下一步",owner:"负责方",
        due:"截止日",follow:"跟进日",project:"项目",aliases:"别名",priority:"优先级"};
      const info = changes.filter(key=>labels[key]).map(key=>`${labels[key]}：${short(latest[key] || "空",100)}`);
      const newerSteps = form.dataset.form === "plan" ? latest.steps.map(step=>step.title).join("、") : "";
      form.dataset.rev = String(latest.rev);
      const index = state.data.items.findIndex(value=>value.id === latest.id);
      if (index !== -1) state.data.items[index] = latest;
      problem(form,`最新状态为「${fmtState(latest.state)}」。${info.length ? " " + info.join("；") : ""}
        ${newerSteps ? " 当前计划：" + newerSteps + "。" : ""}请核对后再次保存你的输入。`);
      return;
    }
  }
}

document.addEventListener("click", async event => {
  const link = event.target.closest("a");
  const control = event.target.closest("[data-action]");
  if (link?.classList.contains("skip")) {
    event.preventDefault();
    const main = document.querySelector("#main");
    main.focus({preventScroll:true});
    main.scrollIntoView({block:"start"});
    return;
  }
  if (link?.getAttribute("href")?.startsWith("#") && link.className !== "skip" && !event.metaKey &&
      !event.ctrlKey && !event.shiftKey && !event.altKey) {
    event.preventDefault();
    if (dialog.open) close();
    if (control?.dataset.action === "back" && history.state?.depth > 0) {
      history.back();
      return;
    }
    const value = link.getAttribute("href").slice(1);
    const index = value.indexOf("/");
    jump(index < 0 ? value : value.slice(0,index),index < 0 ? "" : decodeURIComponent(value.slice(index+1)));
    return;
  }
  if (!control || !state.data && control.dataset.action !== "reload") return;
  event.preventDefault();
  try { await operate(control.dataset.action,control); }
  catch (error) { tell(error.message || "暂时无法完成操作。"); }
});

document.addEventListener("submit", event => {
  if (!event.target.matches("[data-form]")) return;
  event.preventDefault();
  void handleSubmit(event.target);
});

document.addEventListener("input", event => {
  const node = event.target;
  if (node.name==="directory-query" && !event.isComposing){
    directoryQuery=node.value;
    view.querySelector("#directory-grid").innerHTML=projectCards();
  }
  if(node.name==="cx-query" && !node.value && cxQuery && !event.isComposing){
    cxQuery="";cxLimit=20;render();view.querySelector("[name=cx-query]")?.focus({preventScroll:true});
  }
  if (node.id === "search-field" && !event.isComposing) {
    const q = node.value;
    history.replaceState(history.state,"",target("search",q));
    navigatedURL = currentURL();
    view.querySelector("#search-results").innerHTML = searchResults(q);
  }
  if (node.name === "ref_query" && !event.isComposing) drawPlanRefs(node.value);
  if (dialog.open && dialog.contains(node) && dialog.dataset.capture === "yes") saveDraft();
});

document.addEventListener("compositionend", event => {
  if (event.target.matches("#search-field,[name=ref_query],[name=directory-query]")) {
    event.target.dispatchEvent(new Event("input",{bubbles:true}));
  }
});

document.addEventListener("change", event => {
  const node = event.target;
  if (node.matches("[data-ref-check]")) {
    if (node.checked) planContext.refs.add(node.value);
    else planContext.refs.delete(node.value);
    dialog.querySelector("#ref-count").textContent = `已选 ${planContext.refs.size} 张原卡`;
  }
  if (node.name === "state" && node.form?.dataset.form === "transition") dialog.querySelector("#close-basis").hidden = node.value !== "done";
  const filters = node.closest("[data-filter-page]");
  if (filters) {
    const page = filters.dataset.filterPage;
    const values = filtersFor(page);
    values[node.name] = node.type === "checkbox" ? node.checked : node.value;
    try { sessionStorage.setItem("sj-filters-" + page, JSON.stringify(values)); } catch { /* session only */ }
    render();
    view.querySelector(`[data-filter-page="${page}"] [name="${node.name}"]`)?.focus({preventScroll:true});
  }
  if (node.form === activeForm && dialog.dataset.capture === "yes") saveDraft();
});

document.addEventListener("keydown", event => {
  if (event.isComposing || event.keyCode === 229 || !state.data) return;
  if ((event.metaKey || event.ctrlKey) && event.key === "Enter" && dialog.open) {
    event.preventDefault();
    activeForm?.requestSubmit();
  } else if (!dialog.open && event.key === "/" && !event.metaKey && !event.ctrlKey &&
      !event.target.matches("textarea,input,select,[contenteditable]")) {
    event.preventDefault();
    if (routeNow()[0] === "search") view.querySelector("#search-field")?.focus();
    else jump("search");
  }
});

dialog.addEventListener("cancel", event => {
  if (activeForm?.dataset.saving) event.preventDefault();
  else saveDraft();
});
dialog.addEventListener("close", () => {
  if (dialog.open) return;
  activeForm = null;
  planContext = null;
  if (currentURL() !== returnURL) return;
  if (returnFocus?.isConnected) returnFocus.focus({preventScroll:true});
  else {
    const action = returnFocus?.dataset.action;
    const id = returnFocus?.dataset.id;
    const fallback = action && [...document.querySelectorAll("button[data-action]")].find(
      button => button.dataset.action === action && button.dataset.id === id);
    (fallback || document.querySelector("#main")).focus({preventScroll:true});
  }
});
window.addEventListener("popstate", () => {
  if (currentURL() === navigatedURL) return;
  navigatedURL = currentURL();
  void navigate({restore:true,focus:false});
});
window.addEventListener("hashchange", () => {
  if (currentURL() === navigatedURL || routeNow()[0] === "main") return;
  navigatedURL = currentURL();
  void navigate({restore:true,focus:false});
});

let pendingRefresh, lastRefresh = 0, deferred = false;
function refreshSources() {
  if (!pendingRefresh) {
    pendingRefresh = api("/work/refresh",{body:{}}).catch(async error => {
      if (error.status !== 403) throw error;
      // The local process may have restarted. Renew only the read session.
      await fetch("/",{cache:"no-store", credentials:"same-origin"});
      const latest = await api("/state");
      if (!latest.scope_saved || latest.demo) throw error;
      csrf = latest.csrf;
      return api("/work/refresh",{body:{}});
    }).then(result => {
      lastRefresh = Date.now();
      return result;
    }).finally(() => { pendingRefresh = null; });
  }
  return pendingRefresh;
}
function editing() {
  return dialog.open || document.activeElement?.matches("input,textarea,select,[contenteditable]") ||
    !!document.querySelector("form[data-saving]");
}
async function autoRefresh(force = false) {
  const previous = state.data;
  if (!previous?.scope_saved || previous.demo ||
      !previous.projects.some(p => p.enabled) || document.hidden || pendingRefresh) return;
  if (!force && Date.now() - lastRefresh < 30000) return;
  if (editing()) { deferred = true; return; }
  deferred = false;
  try {
    const outcome = await refreshSources();
    const latest = await api("/state");
    if (editing()) { deferred = true; return; }
    if (previous !== state.data) return;
    state.data = latest;
    csrf = latest.csrf;
    render();
    const gaps = Object.values(outcome.projects).filter(p => ["partial","failed"].includes(p.status));
    if (gaps.length) tell("已更新，有 " + gaps.length + " 个项目需要核对读取缺口");
  } catch (error) {
    tell("自动更新失败，保留上次记录。" + error.message,btn("refresh","重试"));
  }
}
function resumeRefresh() { void autoRefresh(deferred); }
// A rapid return can follow an MCP write even if the previous scan just finished.
// AppKit activation and WebKit visibility callbacks can arrive in either order.
let returnTimer;
function foregroundRefresh(event) {
  // AppKit may notify us before WebKit has made the page visible.
  const native=event?.type==="sj-active";
  if (native && state.data) void pollHistory("refresh");
  clearTimeout(returnTimer);
  if (document.hidden || !state.data) return;
  returnTimer = setTimeout(async () => {
    if (pendingRefresh) {
      try { await pendingRefresh; } catch { /* retry once on return */ }
    }
    if (!document.hidden) { if (!native) void pollHistory("refresh"); await autoRefresh(true); }
  }, 120);
}
window.addEventListener("focus", foregroundRefresh);
window.addEventListener("sj-active", foregroundRefresh);
document.addEventListener("visibilitychange", foregroundRefresh);
dialog.addEventListener("close", () => { if (deferred) resumeRefresh(); });
document.addEventListener("focusout", () => {
  if (deferred) setTimeout(resumeRefresh, 100);
});
setInterval(() => { if (document.hasFocus()) resumeRefresh(); }, 300000);

if ("scrollRestoration" in history) history.scrollRestoration = "manual";
history.replaceState({sj:true,depth:0},"",location.hash || "#today");
void load({draw:false}).then(async () => {
  await navigate({focus:false});
  void pollHistory();
  await autoRefresh();
}).catch(error => {
  state.lastError = error.message;
  render();
});

window.showHealth = info => {
  const auto=cx.automation || {}, folders=state.data?.projects || [];
  const queue=Object.values(auto.projects || {});
  const pending=queue.reduce((n,p)=>n+(p.pending||0),0);
  const retry=queue.filter(p=>p.failure).length;
  const unavailable=folders.filter(p=>p.relink||["failed","partial"].includes(p.state)).length;
  info["项目读取"]=unavailable?unavailable+" 个需核对":folders.filter(p=>p.enabled).length+" 个已启用";
  info["自动整理"]=auto.error?"需检查":!auto.enabled?"未授权":auto.paused?"已暂停":retry?retry+" 个待重试":auto.running?"整理中":cx.running||!queue.length?"正在检查":pending?pending+" 条待处理":"已同步";
  if(auto.enabled) info["今日模型调用"]=auto.used+" / "+(auto.daily||"不限");
  const rows=Object.entries(info).map(([name,value])=>{
    const issue=/失败|需检查|需核对|待重试|不同|未完整/.test(value);
    return `<div class="care-row"><span>${esc(name)}</span><b class="${issue?"care-alert":""}">${esc(value)}</b></div>`;
  }).join("");
  popup("运行自检",`<div class="care-grid">${rows}</div>
    ${helper("RSS 含共享内存，不含系统 WebKit 进程。钩子是否受信任、Codex 是否已登录，请以 Codex 显示为准。")}
    <div class="actions">${btn("health","重新检查")}${btn("health-projects","查看项目")}${btn("health-queue","查看整理进度")}</div>
    <h3>后台与启动</h3>${helper("只处理已授权项目。开启后台后，关闭窗口仍会继续整理，按 ⌘Q 可完全退出。")}
    <div class="actions">${btn("background",info["关闭窗口后"]==="继续运行"?"关闭后台运行":"开启后台运行",{style:"secondary"})}
    ${btn("login",info["登录时启动"]==="已开启"?"取消登录启动":"登录时启动",{style:"secondary"})}</div>
    <h3>接入与恢复</h3>${helper("修复接入前会列出目录，请核对权限。自动备份仅保存在本机，未加密。")}
    <div class="actions">${btn("cx-bridge","检查并修复接入")}${btn("copies","查看自动备份")}${btn("restore-backup","恢复备份")}</div>`);
};

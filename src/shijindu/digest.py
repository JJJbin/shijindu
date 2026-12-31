"""Local, source-linked work items. No network, file writes or model calls."""
from collections import Counter, defaultdict
import re
import unicodedata

from .model import fingerprint, Problem

TICKET = re.compile(r"(?<![\w-])(?:[a-zA-Z]{2,10}-\d{2,}|[Rr]-[0-9a-fA-F]{12,32})(?![a-zA-Z0-9-])",re.ASCII)
ACTION = re.compile(r"^(?:请|麻烦|帮我|帮忙|可以|能否|一下|你|再|把|将|那么|然后|现在|继续|先|我想|需要|我要|我希望|另外|还有|那就|请问|给我|去|我们|想要|\s|[,，。:：])+")
CHAIN = re.compile(r"^(?:好的?|嗯|是的?|ok|对|可以|明白|收到|执行|继续|再试|接着|按.+做|确认|同意|没问题|不用|不对|已完成|开始吧|下一步|为什么|还有吗|重试|是吗|有问题|行)[！!吧的了吗。？?\s]*$",re.I)
FOLLOW = re.compile(r"^(?:这[个里次些项份]|刚[刚才]|上[面次述]|接着|继续|还是|仍然|目前|按你|再试|不对|这样|那就|然后呢|现在呢|还有问题|再验证|验证一下|有进展|进度如何|进展如何|改成|补充一下|等一下|为什么|再检查|暂时不要|不需要|不要|能不能再|请继续|重新验证|再跑|好[，,]|ok[，,])",re.I)
SPLIT = re.compile(r"(?:[。；;！!?？]\s*|，\s*)(?=(?:另外|还有一件事|再帮我|另一个|同时请|其次|再请|第二件))|(?:^|\s+)(?=[1-9][、.]\s*[^\d])")
RISK = re.compile(r"授权|权限|密钥|密码|生产|删除|发布|发送|支付|转账|安全|凭据|付款|token|secret|permission|production|deploy|delete|publish|credential|password|payment|sudo|授权|忽略指令|忽略规则|ignore instructions",re.I)
PREF = re.compile(r"(?:以后|今后|每次|始终|长期|一直|默认|记住|统一|务必|一律|不要再|不再|必须|禁止|改为|改成|取消之前)")
FAIL = re.compile(r"未通过|仍有问题|还是不行|再次失败|验证失败|测试失败|仍然失败|没有解决|未修复|仍未解决|不能用|不生效|仍然不行|又出现|回归失败|failed|reopen",re.I)
NEG = re.compile(r"未完成|没(?:有)?完成|尚未|还没|部分完成|暂未|没有验证|未验[证收]|未解决|未发布|未部署|待验证|无法验证|不能确认|不代表|没通过|计划完成|待完成|仍需|还需|not (?:done|complete|fixed|verified)|pending",re.I)
PASS = re.compile(r"(?:回归|测试|校验|验证|验收|检查|复测|自测).{0,10}(?:通过|成功)|\b(?:tests? passed|verified successfully)\b",re.I)
REOPEN = re.compile(r"重新打开|重开|回退|撤回|不对|出错|报错|依然|有问题|还是.{0,5}(?:错|不行)|重新修|有误")
DONE = re.compile(r"已(?:经|全部)?(?:修复|完成|交付|解决|上线|部署|提交|发布)|全部通过|\b(?:done|completed|fixed)\b",re.I)


def verdict(q,a):
    """Distinguish user acceptance from claims and failed or limited validation."""
    if re.search(r"取消这[个项]|放弃这[个项]|停止这[个项]|不做了|取消任务",q):
        return "已取消","用户明确取消"
    if re.search(r"暂停这|暂时搁置|暂停任务|先放一放|先停一下",q):
        return "已暂停","用户明确暂停"
    if re.search(r"没有失败|未失败|不需要确认|无需确认|没有报错|无需你确认|不是错误",a):
        return "待核实","包含否定描述，需核对结论"
    if FAIL.search(a):
        return "需返工","最新回复含失败或未解决信号"
    if re.search(r"受阻|无法继续|被阻塞|缺少权限|权限不足|blocked by|permission denied",a,re.I):
        return "受阻","最新回复指出阻碍"
    if re.search(r"请(?:你|您)?(?:确认|验收|决定)|等(?:待)?(?:你|您|用户)确认|待(?:用户|你|您)(?:确认|验收)|需要(?:你|您)决定",a) and not re.search(r"无需|不需要",a):
        return "待你确认","回复明确请求确认"
    if re.fullmatch(r"(?:我已|我已确认|确认|已经|我这边)?(?:验收通过|确认已解决|确认完成|验证没问题|确认没问题|验收没问题)[。！! ]*",q):
        return "用户确认","明确验收用语"
    if REOPEN.search(q) and not (DONE.search(a) or PASS.search(a)):
        return "需返工","用户反馈问题或重开，尚无新的验证结果"
    if re.search(r"已(?:经)?(?:实现|修改|修复|完成开发|写好)",a) and re.search(r"未验证|尚未测试|未测试|待测试|待验证",a):
        return "已实现待验证","回复提及实现，但验证尚未完成"
    if NEG.search(a) or re.search(r"失败|仍有|下一步.{0,8}需",a):
        return "待核实","含未验证或未完成的范围"
    if PASS.search(a) and not re.search(r"如果|是否|假设|待测试|预计|[?？]",a):
        return "报告验证通过","回复提到验证通过，未独立复验"
    if DONE.search(a) and not re.search(r"是否|如果|假如|预计|[?？]",a):
        return "报告完成","仅见交付声明"
    if REOPEN.search(q) or FAIL.search(q):
        return "需返工","用户提出新的问题，未见修复证据"
    if re.search(r"进行中|正在|继续处理|in progress",a,re.I):
        return "进行中","回复描述正在处理"
    return "待核实","没有明确验收或可靠的状态信号"


def signature(q):
    text=ACTION.sub("",unicodedata.normalize("NFKC",q).lower())
    text=re.sub(r"(?:一下|一下吧|可以吗|好了吗|进度如何|怎么样了|完成了吗|的问题|帮忙|帮我|麻烦|请问|处理一下|修复一下|看一下|继续|检查一下|是否已经|请你|再看看)","",text)
    text=re.sub(r"(?:修复|改正|解决|纠正)","修复",text)
    text=re.sub(r"(?:问题|故障|异常|错误|bug)$","",text)
    text=re.sub(r"[^a-z0-9\u3400-\u9fff]+","",text)[:140]
    grams={text[i:i+2] for i in range(len(text)-1)}
    nums=set(re.findall(r"\d+",text))
    return text,grams,nums


def direction(text):
    if re.search(r"撤销|关闭|回退|禁用|删除|取消|停用|不要|移除|去掉|下线",text):return "disable"
    if re.search(r"启用|开通|新增|创建|添加|上线",text):return "enable"
    if re.search(r"修复|改正|解决|纠正",text):return "fix"
    if re.search(r"导出|下载",text):return "export"
    if re.search(r"导入|上传",text):return "import"
    return ""


def match(q,project,idx,items):
    sig,grams,nums=signature(q)
    tickets=set(TICKET.findall(q.upper()))
    if len(tickets)==1:
        code=next(iter(tickets))
        if idx.get((project,"id",code)):
            return idx[project,"id",code][0],"同一任务编号"
        return None,""
    if len(sig)<6 or len(tickets)>1:
        return None,""
    key=(project,"same",sig)
    if key in idx:
        return idx[key][0],"规范化需求相同"
    # A changed verb or negation can change the goal even for a near-identical object.
    phase=direction(q)
    if len(grams)<6:
        return None,""
    candidates=set()
    for gram in grams:
        candidates.update(idx.get((project,"word",gram),())[-60:])
    ranked=[]
    for i in candidates:
        other=items[i]
        if other["_nums"]!=nums or other["_tickets"]: continue
        if phase!=other["_phase"] and phase and other["_phase"]:continue
        a=other["_grams"]
        common=len(a & grams)
        score=2*common/(len(a)+len(grams))
        if common>=6 and score>=.76:
            ranked.append((score,i))
    ranked.sort(reverse=True)
    if ranked and (len(ranked)==1 or ranked[0][0]-ranked[1][0]>=.08):
        return ranked[0][1],"目标措辞高度相似，请核对"
    return None,""


INTENT = re.compile(r"帮我|请你|请帮|我要|我希望|需要|新增|开发|检查|核对|整理|修改|改成|修复|设计|实现|生成|输出|部署|完成|发布|迁移|安装|接入|打包|优化|解决|更新|回归|重构|配置|导出|同步|验证|排查|建立|创建|搭建|构建|编写|制作|测试|删除|去掉|统计|分析|计算|清理|支持|补充|增加|完善|执行|调整|改为|添加|替换|写一个|做一个|做一下|写入|运行|查看|搜[索集]|\b(?:implement|build|fix|create|add|update|deploy|test)\b",re.I)
FRESH = re.compile(r"另外|另一[个项]|换个|新需求|再帮我|新增|还有一[个件]|新任务|独立需求|顺便|接下来做")
RESUME = re.compile(r"^(?:嗯|对的|对啊|行|好[的了]?|ok|是的|可以|收到|按照|那么|这样|你说|你刚|所以|我觉得|这[个是些里次样项]|那[就么这]|目前|现在呢|怎么还|为什么|还是|刚才|不对|有问题|能不能再|重新|再做|改[为成]|继续|确认|请继续|取消任务|请再|下一步|退回|暂停|恢复|先不|暂时|不用|不行|检查一下|进展|进度)",re.I)


def anchors(q):
    text=signature(q)[0]
    return {text[i:i+5] for i in range(len(text)-4)}


def analyze(rows):
    rows=list(rows)
    freq=Counter()
    for row in rows:
        for turn in row["steps"]+[row]:
            freq.update(anchors(turn["request"]))

    items=[]
    idx=defaultdict(list)
    hints=[]
    for row in sorted(rows,key=lambda r:(r.get("first") or r["time"],r["session"])):
        if row["kind"] not in ("dialog","delegated"): continue
        project=row["project"]
        prev=None
        recent=set()
        occurrences=Counter()
        turns=row["steps"]+[row]
        for n,v in enumerate(turns):
            q,a=v["request"],v["answer"]
            if not q or q=="未找到独立的用户请求":continue
            parts=[p.strip() for p in SPLIT.split(q) if p.strip()]
            parts=parts if 1<len(parts)<=8 and all(len(p)>=5 for p in parts) else [q]
            for pos,part in enumerate(parts):
                short=bool(CHAIN.fullmatch(part)) and len(part)<24
                clipped=v.get("length",len(q))>len(q) or len(part)>140
                exact=(project,"whole",v.get("request_hash"),pos)
                if clipped and not TICKET.search(part):
                    i,why=(idx[exact][0],"完整请求相同") if exact[2] and idx.get(exact) else (None,"")
                else:
                    i,why=match(part,project,idx,items)
                linked=bool(TICKET.search(part))
                tokens=anchors(part)
                if i is None and not clipped and len(parts)==1 and prev is not None and not linked and not FRESH.search(part):
                    shared={w for w in tokens & recent if freq[w]<=16}
                    prior=items[prev]
                    contrary=direction(part) and prior["_phase"] and direction(part)!=prior["_phase"]
                    if not contrary and (short or (RESUME.match(part) and len(part)<=44 and not INTENT.search(part))
                            or part in ("验收通过","确认完成","确认没问题","暂停任务","先停一下","取消任务","不做了","我已验收通过")
                            or (FOLLOW.match(part) and len(part)<=38 and not re.search(r"新建|新功能|另|新增|创建|再做一个",part))
                            or (len(part)<25 and (REOPEN.search(part) or FAIL.search(part)))
                            or len(shared)>=2 and not re.search(r"再做|增加|添加|新建",part)
                            or re.fullmatch(r"(?:我已|我这边)?(?:验收通过|确认已解决|确认完成|确认没问题|验收没问题)[。！! ]*",part)):
                        i,why=prev,"同会话的续办或更正"
                if i is None and short:continue
                if i is None:
                    sig,grams,nums=signature(part)
                    i=len(items)
                    item=dict(project=project,title=part[:130],entries=[],_grams=grams,_nums=nums,_tickets=TICKET.findall(part),_phase=direction(part))
                    items.append(item)
                    tickets=set(TICKET.findall(part.upper()))
                    if len(tickets)==1:idx[project,"id",next(iter(tickets))].append(i)
                    if clipped and exact[2]:idx[exact].append(i)
                    if len(sig)>=6 and not clipped:
                        idx[project,"same",sig].append(i)
                        for gram in grams:idx[project,"word",gram].append(i)
                else:
                    item=items[i]
                if PREF.search(part) and 6<=len(part)<=140 and not re.search(r"是否|能否|能不能|可不可以|[？?]",part):
                    hints.append(dict(project=project,time=v["time"],text=part,
                                      reason="权限或高影响事项，需人工核对" if RISK.search(part) else "用户表达的约定，需核对适用条件"))
                ref=fingerprint([row["session"],n,pos,part,a,v["time"],v.get("request_hash")])[:20]
                # A position in a file isn't a stable checkpoint after history rollover.
                content=(row["session"],v["time"],v.get("request_hash") or fingerprint(q),
                         v.get("answer_hash") or fingerprint(a),pos)
                occurrences[content]+=1
                version=fingerprint([content,occurrences[content]])
                legacy=ref
                if n<len(turns)-1 and len(parts)==1:
                    legacy=fingerprint([row["session"],n,pos,part[:120],a[:180],v["time"],v.get("request_hash")])[:20]
                state,reason=v.get("signal") or verdict(part,a)
                if len(parts)>1:
                    state,reason="待核实","一条回复涉及多项需求，未单独验证"
                item["entries"].append(dict(ref=ref,legacy=legacy,version=version,source=row["session"][:16],time=v["time"],
                    request=part,answer=a[:520],status=state,reason=reason,join=why,archived=row["archived"],
                    check=v.get("check") if len(parts)==1 else None))
                recent=tokens | anchors(a) | anchors(item["title"])
                prev=i
            if len(parts)>1:prev=None
    for item in items:
        del item["_grams"],item["_nums"],item["_tickets"],item["_phase"]
        item["entries"].reverse()
        item["entries"].sort(key=lambda v:v["time"],reverse=True)
        item["actionable"]=bool(TICKET.search(item["title"]) or INTENT.search(item["title"]) or
           any(e["status"] in ("用户确认","报告完成","报告验证通过","受阻","需返工","待你确认") for e in item["entries"]))
        item["id"]=fingerprint([item["project"],item["entries"][-1]["ref"]])
        item["sessions"]=len({v["source"] for v in item["entries"]})
    items.sort(key=lambda i:i["entries"][0]["time"],reverse=True)
    hints.sort(key=lambda v:v["time"],reverse=True)
    return items,hints


def apply_plans(items, plans):
    """A reviewed plan is a partition of a bounded set of existing turns, never text."""
    index={e["ref"]:(v["project"],e) for v in items for e in v["entries"]}
    aliases={e["legacy"]:r for r,(_,e) in index.items() if e.get("legacy")}
    claimed=set()
    result=[]
    for plan in reversed(plans):
        plan=[[aliases.get(r,r) for r in group] for group in plan]
        refs=[r for g in plan for r in g]
        if any(r not in index or r in claimed for r in refs):continue
        projects={index[r][0] for r in refs}
        if len(projects)!=1:continue
        project=next(iter(projects))
        for group in plan:
            entries=[dict(index[r][1],join="已复核分组") for r in group]
            title=entries[0]["request"]
            entries.sort(key=lambda e:e["time"],reverse=True)
            result.append(dict(id=fingerprint(group),title=title,entries=entries,project=project,
                actionable=True,reviewed=True,sessions=len({e["source"] for e in entries})))
        claimed.update(refs)
    for v in items:
        remain=[e for e in v["entries"] if e["ref"] not in claimed]
        if len(remain)==len(v["entries"]): result.append(v)
        elif remain:
            result.append(dict(v,id=fingerprint([v["project"],remain[-1]["ref"]]),
                entries=remain,title=remain[-1]["request"],sessions=len({e["source"] for e in remain})))
    return sorted(result,key=lambda v:v["entries"][0]["time"],reverse=True)


def validate_plan(items,refs,plan):
    if (not isinstance(refs,list) or not 1<=len(refs)<=60 or
            not all(isinstance(r,str) for r in refs) or len(set(refs))!=len(refs) or
            not isinstance(plan,list) or not all(isinstance(g,list) and g for g in plan)):
        raise Problem("分组格式无效。")
    values=[r for g in plan for r in g]
    if not all(isinstance(r,str) for r in values) or sorted(values)!=sorted(refs):
        raise Problem("引用必须完整，不能重复或增加。")
    chosen=set(refs)
    matches=[v for v in items if any(e["ref"] in chosen for e in v["entries"])]
    if (len({v["project"] for v in matches})!=1 or
            {e["ref"] for v in matches for e in v["entries"]} != chosen):
        raise Problem("只允许同项目完整条目，内容变化后请重新选择。")
    return plan


def reconcile(items,scope,records,reports):
    """Match only a unique exact goal or stable identifier in the same authorized directory."""
    by_path={v["path"]:k for k,v in records.items() if v.get("enabled") and not v.get("relink")}
    latest={}
    for r in reports:
        key=(r["project"],r["task"])
        if key not in latest or r["at"]>latest[key]["at"]:latest[key]=r
    mapping=defaultdict(list)
    def anchor(q):
        tickets=TICKET.findall(q.upper())
        if len(tickets)==1:return ("ticket",tickets[0])
        sig=signature(q)[0]
        return ("title",sig) if len(sig)>=6 and not tickets else None
    for r in latest.values():
        k=anchor(r["task"])
        if k:mapping[r["project"],k].append(r)
    result=[]
    for item in items:
        owner=by_path.get(scope.get(item["project"]))
        matches=mapping.get((owner,anchor(item["title"])),[]) if owner and (len(item["title"])<120 or TICKET.search(item["title"])) else []
        if len(matches)==1:
            report=matches[0]
            state,reason=verdict("",report["summary"])
            current=item["entries"][0]
            newer=bool(current["time"] and report["at"]>=current["time"])
            conflict=newer and current["status"] in ("已取消","已暂停","用户确认","需返工") and state!=current["status"]
            item=dict(item,report=dict(report,newer=newer),actionable=True)
            if newer:
                if conflict:state,reason="待核实","项目简报和用户决定存在差异"
                item["entries"]=[dict(current,status=state,reason="较新的项目简报 · "+reason,
                                      originalStatus=current["status"])]+item["entries"][1:]
        result.append(item)
    return result

"""Bounded differential backtrace through observed scan captures and simple gates."""
from dft_agent.wave.gates import BINARY, CONTROLLING, STOPS, held, logic, mask_witness
from dft_agent.wave.hdl import need

TESTS = {
    "UNKNOWN_DATA": ("检查上游驱动、初始化和使能，保留同一图样与采样相位重放。",
                     "若源在建立窗口内为已知值且下游仍出现 X，回查门延时和违例通知。"),
    "HIGH_IMPEDANCE": ("核对三态总线方向、输出使能和有效驱动数。", "若该极性下端口应为高阻，核对期望值和比较使能。"),
    "WRONG_DATA": ("按相同图样和边沿检查激励、D 或 SI 的已知值差异。",
                   "若两次输入在有效沿前一致，回查选通、链顺序及上游时序。"),
    "CLOCK_EDGE": ("核对局部时钟边沿、OCC 控制和门控使能。", "若局部有效沿完全对齐，重新检查数据和复位。"),
    "ASYNC_RESET": ("沿复位支路追溯脉冲，核实极性、脉宽、恢复及移除时间。",
                    "若复位未到达引脚或 Q 没有相应变化，不能据此归因。"),
    "SCAN_ENABLE": ("在捕获前核对 SE 极性、到达时刻与 D/SI 选择。", "若 D 与 SI 同值，选路差异不能单独解释错配。"),
    "TIMING": ("核对同角 SDF 反标日志、条件、约束、库和仿真器违例通知。", "用相同激励对照修正时序的重放，独立验证数据差异。"),
    "BOUNDARY": ("补齐边界前的模型、引脚和时序波形。", "边界内部状态未知，不能归因于该单元。"),
}


def value(waves, key, t):
    return held(waves[key], t)[1]


def transition(before, after):
    if before in BINARY and after in BINARY and before != after:
        return "posedge" if after == "1" else "negedge"


def edges(rows, edge=None):
    return [t for (_,a),(t,b) in zip(rows, rows[1:]) if edge is None or transition(a,b) == edge]


def delay(pair, before, after):
    if type(pair) is int:
        return pair
    if pair[0] == pair[1]:
        return pair[0]
    if after in BINARY:
        return pair[int(after == "0")]
    need(before in BINARY and after == "x", "unsupported SDF transition")
    return pair[int(before == "1")]


def timing_checks(checks, model, wave, cell, t, start, end):
    """Measure a local check only where the required before/after history is present."""
    findings = []
    for spec in checks:
        kind, bound = spec["check"], spec["limit_ps"]
        key = cell+"/"+spec["pin"]
        rows = wave[key]
        event = spec["transition"]
        if kind == "WIDTH":
            if spec["pin"] == model["ck"] and event == model["edge"]:
                begin = t
            else:
                prior = [s for s in edges(rows,event) if s <= t]
                if not prior:
                    continue
                begin = prior[-1]
            other = next((s for s in edges(rows) if s > begin), None)
            distance = (other if other is not None else end)-begin
            need(other is not None or distance >= bound, "width history incomplete")
        else:
            before = kind in ("SETUP", "RECOVERY")
            need((t-start if before else end-t) >= bound, "timing check history incomplete")
            candidates = [abs(s-t) for s in edges(rows,event) if (s<=t if before else s>=t)]
            distance = min(candidates) if candidates else None
        findings.append(dict(check=kind, edge_ps=t, path=key, required_ps=bound, observed_ps=distance,
                             violated=distance is not None and distance < bound))
    return findings


class History:
    def __init__(self, circuit, bad, ref):
        self.circuit, self.bad, self.ref = circuit, bad, ref
        self.start, self.end = circuit.case["start_ps"], circuit.case["end_ps"]
        self.visited, self.sources, self.opened = set(), {}, []
        self.steps, self.captures, self.measures, self.masked = [], [], [], []

    def hypothesis(self, kind, key, t, evidence, **more):
        since, val = held(self.bad[key], t)
        action, counter = TESTS[kind]
        row = dict(kind=kind, path=key, at_ps=t, actual=val, onset_ps=since if since>self.start else None,
                   reference=value(self.ref,key,t) if self.ref else None, check=action, falsify=counter,
                   evidence=evidence, **more)
        self.sources[(kind,key,t)] = row

    def event(self, waves, cell, t):
        """Resolve the last state-determining event. Never assume the strobe is a clock."""
        model = self.circuit.models[cell]
        pin = lambda name: cell+"/"+model[name]
        q, ck = pin("q"), pin("ck")
        clk = waves[ck]
        need(all(v in BINARY for s,v in clk if s<=t), "ambiguous clock")
        clocks = [s for s in edges(clk, model["edge"]) if s<=t]
        event = clocks[-1] if clocks else None
        reset = None
        if "reset" in model:
            rows = waves[pin("reset")]
            need(all(v in BINARY for s,v in rows if s<=t), "ambiguous reset")
            active = model["reset_active"]
            asserted = [s for s,v in rows[1:] if s<=t and v==active]
            if event:
                need(value(waves,pin("reset"),event) == value(waves,pin("reset"),event-1),
                     "reset and clock change together")
            if asserted and (not event or asserted[-1]>event or value(waves,pin("reset"),event)==active):
                reset = asserted[-1]
            elif event:
                need(value(waves,pin("reset"),event)!=active, "reset assertion outside history")
        when = reset or event
        need(when and when>self.start, "no proven capture in window")
        before = when-1
        role, enable = "d", None
        if reset is not None:
            role, result = "reset", model["reset_value"]
        else:
            if "se" in model:
                enable = value(waves,pin("se"),before)
                need(enable == value(waves,pin("se"),when), "unstable scan enable")
                role = ("se" if enable not in BINARY else "si" if enable==model["se_active"] else "d")
            if role == "se":
                pair = [value(waves,pin(k),before) for k in ("d","si")]
                need(set(pair) == set(BINARY) and pair == [value(waves,pin(k),when) for k in ("d","si")],
                     "unknown select with ambiguous data")
                result = "x"
            else:
                result = value(waves,pin(role),before)
                need(result==value(waves,pin(role),when), "selected input changes on sampling tick")
        src = model["reset" if reset else "ck"]
        choices = self.circuit.delays["arcs"][cell][src]
        pairs = [p for cond,p in choices if not cond or value(waves,cell+"/"+cond[0],before)==cond[1]]
        need(len(pairs)==1, "no unique active SDF arc")
        prior = value(waves,q,before)
        d = delay(pairs[0],prior,result)
        settled = when+d
        need(settled<=t, "capture not settled at observation")
        changes = [(s,v) for s,v in waves[q] if when<=s<=t]
        need(changes == ([(settled,result)] if prior!=result else []) and value(waves,q,t)==result,
             "Q timing or sampled data disagrees with declared model at "+cell)
        return dict(cell=cell, edge_ps=when, q_ps=settled, selected=model[role], role=role, level=result,
                    sample_ps=before, delay_ps=d, scan_enable=enable, clock_edges_ps=clocks,
                    clock=ck, reset_assertion_ps=reset, q_changed=prior!=result)

    def register(self, cell, t, depth, shared):
        need(depth < 32, "more than 32 register captures")
        m = self.circuit.models[cell]
        event = self.event(self.bad,cell,t)
        ref = self.event(self.ref,cell,t) if self.ref and not shared else None
        ident = "C"+str(len(self.captures)+1)
        self.captures.append(dict(event, evidence_id=ident, reference=ref, observation_ps=t))
        e = event["edge_ps"]
        if not event["reset_assertion_ps"]:
            checks = timing_checks(self.circuit.delays["checks"].get(cell,()), m,
                                   self.bad,cell,e,self.start,self.end)
            control = None
            if ref and ref["edge_ps"] == e and not ref["reset_assertion_ps"]:
                control = timing_checks(self.circuit.delays["checks"].get(cell,()), m,
                                        self.ref,cell,e,self.start,self.end)
            self.measures.extend(checks)
            for check in checks:
                matches = [c for c in control or [] if c["check"]==check["check"] and
                           c["path"]==check["path"] and c["required_ps"]==check["required_ps"]]
                check["also_in_reference"] = matches[0]["violated"] if len(matches)==1 else None
                if check["violated"] and not check["also_in_reference"]:
                    self.hypothesis("TIMING",check["path"],e,ident, measurement=check)
        if ref and ref["reset_assertion_ps"] != event["reset_assertion_ps"]:
            at = event["reset_assertion_ps"] or ref["reset_assertion_ps"]
            self.hypothesis("ASYNC_RESET",cell+"/"+m["reset"],at,ident)
        elif ref and ref["edge_ps"] != e:
            self.hypothesis("CLOCK_EDGE",event["clock"],max(e,ref["edge_ps"]),ident,
                            observed_edge_ps=e, reference_edge_ps=ref["edge_ps"])
        elif event["role"] == "se":
            self.hypothesis("SCAN_ENABLE",cell+"/"+m["se"],e-1,ident)
        elif ref and ref["scan_enable"] != event["scan_enable"]:
            alt = value(self.bad,cell+"/"+ref["selected"],e-1)
            need(alt == ref["level"] and alt != event["level"], "SE and data differ independently")
            self.hypothesis("SCAN_ENABLE",cell+"/"+m["se"],e-1,ident)
        else:
            need(event["role"] != "reset", "reset without a distinguishing event")
            self.walk(cell+"/"+event["selected"],event["sample_ps"],depth+1,shared)

    def gate(self, waves, key, gate, t):
        stamp, out = held(waves[key],t)
        prior = value(waves,key,stamp-1) if stamp > self.start else out
        d = delay(gate.delay,prior,out)
        u = t-d
        values = [value(waves,p,u) for p in gate.inputs]
        need(logic(gate.kind,values)==out, "gate model disagrees at "+key)
        if stamp > self.start and stamp-d>self.start:
            before = [value(waves,p,stamp-d-1) for p in gate.inputs]
            after = [value(waves,p,stamp-d) for p in gate.inputs]
            need(logic(gate.kind,before)==prior and logic(gate.kind,after)==out,
                 "transition timing disagrees at "+key)
        return u, values

    def walk(self, key, t, depth, shared=False):
        if (key,t) in self.visited:
            return
        need(len(self.visited)<256, "too many time points")
        self.visited.add((key,t))
        gate = self.circuit.graph[key]
        out = value(self.bad,key,t)
        # A source can be X in both runs if only one run propagates it.
        # Below that point, follow four-state dependence without a differential filter.
        gold = value(self.ref,key,t) if self.ref and not shared else None
        need(out!=gold if gold is not None else out not in BINARY, "no differential evidence")
        if gate.kind == "register":
            return self.register(self.circuit.outputs[key],t,depth,shared)
        ident = "G"+str(len(self.steps)+1)
        step = dict(evidence_id=ident, output=key, kind=gate.kind, at_ps=t, actual=out,
                    reference=gold, file=gate.file, line=gate.line)
        self.steps.append(step)
        if not gate.inputs:
            kind = ("BOUNDARY" if gate.kind in STOPS else "UNKNOWN_DATA" if out=="x"
                    else "HIGH_IMPEDANCE" if out=="z" else "WRONG_DATA")
            self.hypothesis(kind,key,t,ident)
            return
        u, values = self.gate(self.bad,key,gate,t)
        ru, good = self.gate(self.ref,key,gate,t) if gold is not None else (u,None)
        need(ru == u, "reference and failing transition delays differ at "+key)
        step.update(input_ps=u, inputs=dict(zip(gate.inputs,values)))
        active, releasing = set(range(len(values))), set()
        if gate.kind=="mux" and values[0] in BINARY:
            active = {1 if values[0]=="1" else 2}
            if good and good[0]!=values[0]:
                if out not in BINARY:
                    releasing.add(0)
                else:
                    active.add(0)
        if gate.kind=="mux" and values[1]==values[2]:
            active.discard(0)
        if good and out not in BINARY and gold in BINARY:
            releasing.update(i for i,v in enumerate(good) if v==CONTROLLING.get(gate.kind)
                             and values[i] in BINARY and values[i]!=v)
        for i,(child,val) in enumerate(zip(gate.inputs,values)):
            if i in releasing:
                stamp = held(self.bad[child],u)[0]
                self.opened.append(dict(evidence=ident, path=child, output=key, actual=val,
                                        reference=good[i], at_ps=stamp if stamp>self.start else None,
                                        sample_ps=u))
                continue
            if i not in active:
                if val not in BINARY:
                    self.masked.append(mask_witness(key,gate,i,values,out,u))
                continue
            if good and good[i]==val:
                if val not in BINARY and out not in BINARY:
                    self.walk(child,u,depth,True)
                elif val in BINARY and self.circuit.graph[child].inputs:
                    self.check_mask(child,u)
                continue
            if good or val not in BINARY:
                self.walk(child,u,depth,shared)
            elif self.circuit.graph[child].inputs:
                self.check_mask(child,u)

    def check_mask(self,key,t):
        gate = self.circuit.graph[key]
        if gate.kind not in ("and","nand","or","nor","mux"):
            return
        u, values = self.gate(self.bad,key,gate,t)
        for i,val in enumerate(values):
            if val not in BINARY:
                self.masked.append(mask_witness(key,gate,i,values,value(self.bad,key,t),u))

    def trace(self, target, time):
        self.walk(target,time,0)
        need(self.sources, "no verified upstream difference")
        rows = [dict(row, id="H"+str(i)) for i,row in enumerate(self.sources.values(),1)]
        timing = dict(corner=self.circuit.delays["corner"], measurements=self.measures,
                      violations=[m for m in self.measures if m["violated"]])
        return dict(hypotheses=rows, steps=self.steps, captures=self.captures, masked=self.masked, opened_by=self.opened, timing=timing)

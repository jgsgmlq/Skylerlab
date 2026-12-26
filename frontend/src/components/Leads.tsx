import { Badge, Btn } from "./ui";
import { api } from "../api";
import { navigate } from "../router";
import { useApp } from "../store";
import type { AgentQuestion, Lead, Proposal } from "../types";

/** What to do with a research direction the system noticed. */
export function LeadActions({ lead, onChanged }: { lead: Lead; onChanged?: () => void }) {
  const { run } = useApp();
  if (lead.status === "dismissed") return <Badge>已忽略</Badge>;
  if (lead.status === "accepted") {
    return <Badge tone="live">{lead.target_type === "question" ? "已转为跟踪问题" : "已立项研究"}</Badge>;
  }
  return (
    <div className="row">
      <Btn
        size="small"
        variant="primary"
        onClick={() =>
          void run(async () => {
            const result = await api.researchLead(lead.id);
            onChanged?.();
            navigate(`/research?run=${result.run.id}`);
          })
        }
      >
        立项研究
      </Btn>
      <Btn size="small" onClick={() => void run(async () => { await api.trackLead(lead.id); onChanged?.(); }, "已加入 Agent 研究雷达")}>
        转为跟踪问题
      </Btn>
      <Btn size="small" variant="ghost" onClick={() => void run(async () => { await api.patchLead(lead.id, "dismissed"); onChanged?.(); }, "已忽略")}>
        忽略
      </Btn>
    </div>
  );
}

export function QuestionActions({ question, onChanged }: { question: AgentQuestion; onChanged?: () => void }) {
  const { run } = useApp();
  if (question.status !== "proposed") return null;
  return (
    <div className="row">
      <Btn size="small" variant="primary" icon="play" onClick={() => void run(async () => { await api.patchQuestion(question.id, { status: "active" }); onChanged?.(); }, "已开始跟踪")}>
        开始跟踪
      </Btn>
      <Btn size="small" variant="ghost" onClick={() => void run(async () => { await api.deleteQuestion(question.id); onChanged?.(); }, "已忽略")}>
        忽略
      </Btn>
    </div>
  );
}

/** Suggestions collected during a scan or a research run. They never act on their own. */
export function ProposalList({ proposals, onChanged }: { proposals: Proposal[]; onChanged?: () => void }) {
  const { run } = useApp();
  if (!proposals.length) return null;
  const kindLabel: Record<string, string> = { question: "跟踪问题", extension: "延伸方向", topic: "新增分类" };
  return (
    <div className="stack" style={{ gap: 0 }}>
      {proposals.map((proposal, index) => (
        <div key={`${proposal.type}-${proposal.title}-${index}`} className="lead">
          <span className="lead-idx mono">{String(index + 1).padStart(2, "0")}</span>
          <div className="lead-body">
            <div className="lead-title">
              <Badge tone={proposal.type === "topic" ? "tech" : "opinion"}>{kindLabel[proposal.type] ?? "建议"}</Badge>
              <span>{proposal.title}</span>
              {proposal.created === false && <span className="small muted">（已存在）</span>}
            </div>
            {proposal.reason && <div className="lead-reason">{proposal.reason}</div>}
            <div className="row">
              {proposal.type === "question" && proposal.id && (
                <>
                  <Btn size="small" variant="primary" onClick={() => void run(async () => { await api.patchQuestion(proposal.id!, { status: "active" }); onChanged?.(); }, "已开始跟踪")}>
                    开始跟踪
                  </Btn>
                  <Btn size="small" variant="ghost" onClick={() => void run(async () => { await api.deleteQuestion(proposal.id!); onChanged?.(); }, "已忽略")}>
                    忽略
                  </Btn>
                </>
              )}
              {proposal.type === "extension" && (
                <Btn
                  size="small"
                  variant="primary"
                  onClick={() =>
                    void run(async () => {
                      const created = await api.research({ question: proposal.title, depth: "standard", hints: proposal.reason });
                      navigate(`/research?run=${created.id}`);
                    })
                  }
                >
                  立项研究
                </Btn>
              )}
              {proposal.type === "topic" && <Btn size="small" onClick={() => navigate("/library?manage=1")}>去知识库确认分类</Btn>}
            </div>
          </div>
        </div>
      ))}
    </div>
  );
}

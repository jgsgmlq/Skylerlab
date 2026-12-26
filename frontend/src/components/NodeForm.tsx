import { useState } from "react";
import { api } from "../api";
import { Btn, Segmented } from "./ui";
import { useApp } from "../store";
import type { KbNode } from "../types";

const KINDS: { value: string; label: string; title?: string }[] = [
  { value: "branch", label: "分支", title: "只用来分组，下面挂卡片或别的分支" },
  { value: "architecture", label: "架构卡", title: "一种 agent 架构" },
  { value: "method", label: "方法卡", title: "一种做法" },
  { value: "tool", label: "工具卡", title: "一个工具或框架" },
  { value: "benchmark", label: "基准卡", title: "一个基准" },
];

/** Puts a branch or an empty card under a node. The machine fills an empty card as articles come in. */
export function NodeForm({ parentId, onDone, onCancel }: { parentId: string; onDone: (node: KbNode) => void; onCancel: () => void }) {
  const { run } = useApp();
  const [name, setName] = useState("");
  const [kind, setKind] = useState("branch");

  const add = async (event: React.FormEvent) => {
    event.preventDefault();
    const clean = name.trim();
    if (!clean) return;
    const made = await run(
      () => api.addNode({ parent_id: parentId, kind: kind === "branch" ? "branch" : "card", card_kind: kind === "branch" ? "" : kind, name: clean }),
      kind === "branch" ? `已加分支「${clean}」` : `已加卡片「${clean}」，之后的文章会往里填`,
    );
    if (made) onDone(made);
  };

  return (
    <form className="k-form" onSubmit={(event) => void add(event)}>
      <input
        className="input"
        autoFocus
        aria-label="名字"
        placeholder={kind === "branch" ? "分支的名字" : "卡片的名字，例如 LLM-as-judge"}
        value={name}
        onChange={(event) => setName(event.target.value)}
      />
      <Segmented value={kind} options={KINDS} onChange={setKind} />
      <div className="row">
        <Btn type="submit" variant="primary" disabled={!name.trim()}>
          加到这里
        </Btn>
        <Btn onClick={onCancel}>取消</Btn>
      </div>
    </form>
  );
}

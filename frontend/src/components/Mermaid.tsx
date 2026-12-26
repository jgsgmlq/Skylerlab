import { useEffect, useId, useState } from "react";
import { useApp } from "../store";
import { Spinner } from "./ui";

/** Renders a Mermaid diagram; a syntax error shows the source instead of breaking the page. */
export function Mermaid({ code }: { code: string }) {
  const [svg, setSvg] = useState("");
  const [error, setError] = useState<string | null>(null);
  const id = useId().replace(/[^a-zA-Z0-9]/g, "");
  const theme = useApp().theme;

  useEffect(() => {
    let cancelled = false;
    setSvg("");
    setError(null);
    void (async () => {
      try {
        const mermaid = (await import("mermaid")).default;
        mermaid.initialize({ startOnLoad: false, securityLevel: "strict", theme: theme === "dark" ? "dark" : "neutral" });
        const rendered = await mermaid.render(`mmd${id}`, code);
        if (!cancelled) setSvg(rendered.svg);
      } catch (cause) {
        if (!cancelled) setError(cause instanceof Error ? cause.message : String(cause));
      }
    })();
    return () => {
      cancelled = true;
    };
  }, [code, theme, id]);

  if (error) {
    return (
      <details className="mermaid">
        <summary className="small">Mermaid 图表语法有误，显示源码</summary>
        <pre>{code}</pre>
      </details>
    );
  }
  if (!svg) {
    return (
      <div className="mermaid">
        <Spinner />
      </div>
    );
  }
  // Mermaid's own renderer produced this markup with securityLevel "strict".
  return <div className="mermaid" dangerouslySetInnerHTML={{ __html: svg }} />;
}

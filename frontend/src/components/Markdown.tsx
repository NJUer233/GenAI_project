import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

/** 渲染模型输出的 Markdown（表格、列表）。react-markdown 默认不渲染原始 HTML，可防 XSS */
export function Markdown({ text }: { text: string }) {
  return (
    <div className="md">
      <ReactMarkdown
        remarkPlugins={[remarkGfm]}
        components={{
          a: ({ href, children }) => (
            <a href={href} target="_blank" rel="noopener noreferrer">
              {children}
            </a>
          ),
        }}
      >
        {text}
      </ReactMarkdown>
    </div>
  );
}

/** 把文本中的 [请补充：…] 占位高亮出来，提醒用户自己填 */
export function WithPlaceholders({ text }: { text: string }) {
  const parts = text.split(/(\[请补充[^\]]*\]|\[完成后填写[^\]]*\]|\[(?:PHONE|EMAIL|ID_CARD|WECHAT|ADDRESS)\])/g);
  return (
    <span className="prewrap">
      {parts.map((p, i) =>
        /^\[(请补充|完成后填写)/.test(p) ? (
          <mark key={i} className="placeholder">
            {p}
          </mark>
        ) : /^\[(PHONE|EMAIL|ID_CARD|WECHAT|ADDRESS)\]$/.test(p) ? (
          <mark key={i} className="redacted" title="发送给模型前已脱敏">
            {p}
          </mark>
        ) : (
          <span key={i}>{p}</span>
        ),
      )}
    </span>
  );
}

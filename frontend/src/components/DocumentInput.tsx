import { useRef, useState } from "react";
import { api } from "../api/endpoints";
import type { DocumentOut } from "../api/types";
import { useMeta } from "../lib/meta";
import { errMsg } from "../lib/hooks";
import { Button, ErrorBox, Tabs, Working } from "./ui";

type Mode = "text" | "file" | "url";

/** 新建简历 / JD：粘贴文本、上传文件、（JD）招聘链接。创建时后端会用模型解析出结构化信息 */
export function DocumentInput({ kind, onCreated }: { kind: "resume" | "jd"; onCreated: (d: DocumentOut) => void }) {
  const meta = useMeta();
  const [mode, setMode] = useState<Mode>("text");
  const [text, setText] = useState("");
  const [url, setUrl] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  const exts = (meta?.supported_uploads ?? ["pdf", "docx", "txt", "md"]).filter((e) => meta?.features.vision || !["png", "jpg", "jpeg", "webp"].includes(e));
  const maxMb = meta?.max_upload_mb ?? 10;
  const maxChars = meta?.max_text_chars ?? 30000;
  const what = kind === "resume" ? "简历" : "JD";

  const tabs: { key: Mode; label: string }[] = [
    { key: "text", label: "粘贴文本" },
    { key: "file", label: "上传文件" },
    ...(kind === "jd" ? [{ key: "url" as Mode, label: "招聘链接" }] : []),
  ];

  const submit = async () => {
    setError(null);
    if (mode === "file" && file && file.size > maxMb * 1024 * 1024) {
      setError(`文件超过 ${maxMb} MB`);
      return;
    }
    setBusy(true);
    try {
      const d =
        mode === "text" ? await api.createTextDocument(kind, text) : mode === "url" ? await api.createUrlDocument(url.trim()) : await api.uploadDocument(kind, file!);
      setText("");
      setUrl("");
      setFile(null);
      onCreated(d);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  const ready = mode === "text" ? text.trim().length >= 20 : mode === "url" ? /^https?:\/\/\S+/.test(url.trim()) : !!file;

  return (
    <div className="doc-input">
      <Tabs tabs={tabs} active={mode} onChange={setMode} />
      {mode === "text" && (
        <>
          <textarea
            className="textarea"
            rows={10}
            maxLength={maxChars}
            placeholder={kind === "resume" ? "把简历全文粘贴到这里（手机号、邮箱等会在发送给模型前自动隐去）" : "把岗位描述（职责 + 任职要求）粘贴到这里"}
            value={text}
            onChange={(e) => setText(e.target.value)}
          />
          <div className="muted small right">
            {text.length} / {maxChars}
          </div>
        </>
      )}
      {mode === "file" && (
        <div
          className={`dropzone ${file ? "has-file" : ""}`}
          onClick={() => fileRef.current?.click()}
          onDragOver={(e) => e.preventDefault()}
          onDrop={(e) => {
            e.preventDefault();
            const f = e.dataTransfer.files?.[0];
            if (f) setFile(f);
          }}
        >
          <input ref={fileRef} type="file" hidden accept={exts.map((e) => `.${e}`).join(",")} onChange={(e) => setFile(e.target.files?.[0] ?? null)} />
          {file ? (
            <>
              <strong>{file.name}</strong>
              <span className="muted small">{(file.size / 1024).toFixed(0)} KB · 点击更换</span>
            </>
          ) : (
            <>
              <strong>点击选择或拖入文件</strong>
              <span className="muted small">
                支持 {exts.join(" / ").toUpperCase()}，不超过 {maxMb} MB
              </span>
            </>
          )}
        </div>
      )}
      {mode === "url" && (
        <>
          <input className="input" placeholder="https://jobs.example.com/position/123" value={url} onChange={(e) => setUrl(e.target.value)} />
          <div className="muted small">需要登录或由脚本渲染的页面可能抓不到正文，这时请改用粘贴文本。</div>
        </>
      )}
      <ErrorBox error={error} />
      {busy ? (
        <Working label={`正在解析${what}`} hint="模型会提取结构化信息，通常需要 5–15 秒" />
      ) : (
        <Button variant="primary" disabled={!ready} onClick={submit}>
          保存并解析{what}
        </Button>
      )}
    </div>
  );
}

export function docTitle(d: DocumentOut): string {
  const s = d.structured;
  if (d.kind === "jd" && s?.job_title) return s.company ? `${s.job_title} · ${s.company}` : s.job_title;
  if (d.filename) return d.filename;
  const first = d.text.split("\n").map((l) => l.trim()).find((l) => l.length > 0) ?? "";
  return first.slice(0, 30) || (d.kind === "resume" ? "简历" : "JD");
}

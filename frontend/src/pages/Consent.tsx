import { useState } from "react";
import { auth } from "../api/client";
import { api } from "../api/endpoints";
import { Button, ErrorBox } from "../components/ui";
import { errMsg } from "../lib/hooks";

export default function Consent() {
  const [agree, setAgree] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const start = async () => {
    setBusy(true);
    setError(null);
    try {
      const s = await api.createSession();
      if (s.token) auth.set(s.token, s.expires_at);
    } catch (e) {
      setError(errMsg(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="consent-page">
      <div className="consent-card">
        <div className="brand brand-lg">
          <span className="brand-logo">C</span>
          <span>CareerPilot</span>
        </div>
        <h1>求职准备，从一份真实的诊断开始</h1>
        <p className="lead">
          上传简历和岗位 JD，逐条找出匹配证据和差距；生成针对性的面试题、打分反馈和多轮模拟面试；
          规划练手项目、调研公司、写求职文书，并跟踪每一次投递。
        </p>
        <ul className="feature-grid">
          <li>
            <strong>不编造</strong>
            <span>每条结论都回查简历原文，查不到的会降级并标出</span>
          </li>
          <li>
            <strong>可练习</strong>
            <span>面试题、回答反馈、压力面模拟，看得到每次的进步</span>
          </li>
          <li>
            <strong>可行动</strong>
            <span>补强计划和练手项目，链接都来自真实检索结果</span>
          </li>
        </ul>

        <div className="privacy">
          <h3>隐私说明</h3>
          <ul>
            <li>你的简历和 JD 会发送给大模型服务处理；发送前会自动隐去手机号、邮箱、身份证号等信息。</li>
            <li>本系统不需要注册，数据只属于当前浏览器的这个会话，24 小时后自动删除。</li>
            <li>你可以随时导出全部数据，或一键删除。</li>
          </ul>
          <label className="check">
            <input type="checkbox" checked={agree} onChange={(e) => setAgree(e.target.checked)} />
            我已阅读并同意以上隐私说明
          </label>
        </div>
        <ErrorBox error={error} />
        <Button variant="primary" className="btn-block" disabled={!agree} loading={busy} onClick={start}>
          开始使用
        </Button>
      </div>
    </div>
  );
}

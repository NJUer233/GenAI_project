import { useEffect, useSyncExternalStore } from "react";
import { Navigate, Route, Routes } from "react-router-dom";
import { auth } from "./api/client";
import { api } from "./api/endpoints";
import { useLoad } from "./lib/hooks";
import { MetaCtx } from "./lib/meta";
import { parseDate } from "./lib/format";
import Layout from "./pages/Layout";
import Consent from "./pages/Consent";
import Dashboard from "./pages/Dashboard";
import Applications from "./pages/Applications";
import NewApplication from "./pages/NewApplication";
import ApplicationDetail from "./pages/ApplicationDetail";
import Documents from "./pages/Documents";
import Assistant from "./pages/Assistant";

export default function App() {
  const token = useSyncExternalStore(auth.subscribe, auth.token);
  const meta = useLoad(() => api.meta(), []);

  // 本地记录的过期时间已过：直接回到同意页，不必等第一次请求返回 401
  useEffect(() => {
    const exp = parseDate(auth.expiresAt());
    if (token && exp && exp.getTime() < Date.now()) auth.clear();
  }, [token]);

  if (!token) return <Consent />;
  return (
    <MetaCtx.Provider value={meta.data}>
      <Routes>
        <Route element={<Layout />}>
          <Route index element={<Dashboard />} />
          <Route path="applications" element={<Applications />} />
          <Route path="applications/new" element={<NewApplication />} />
          <Route path="applications/:id" element={<ApplicationDetail />} />
          <Route path="applications/:id/:tab" element={<ApplicationDetail />} />
          <Route path="documents" element={<Documents />} />
          <Route path="assistant" element={<Assistant />} />
          <Route path="assistant/:cid" element={<Assistant />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Route>
      </Routes>
    </MetaCtx.Provider>
  );
}

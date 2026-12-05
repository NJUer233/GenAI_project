import { createContext, useContext } from "react";
import type { Meta } from "../api/types";

export const MetaCtx = createContext<Meta | null>(null);
/** 后端能力开关（是否配置了网页搜索、上传大小限制等），用于禁用不可用的功能 */
export const useMeta = () => useContext(MetaCtx);

import type {
  Project,
  ModelRecord,
  TreeNode,
  ElementDetail,
  PropertySummary,
  PropertyValueItem,
  ProjectQueryRequest,
  ProjectQueryResponse,
  LiveImportResponse,
  AskResponse,
  LLMStatusResponse,
  BuildingOverviewItem,
  ViewpointCreate,
  ViewpointResponse,
  ModelCheckResultRead,
  CheckSummaryResponse,
  IssueCreate,
  IssueResponse,
  IssueCommentRead,
  LinkedElementItem,
  ModelComparisonResponse,
  SpacesDashboardResponse,
  UnitItem,
  UnitQueryResponse,
  CommercialImportReport,
  AvailabilityResponse,
  ProjectKPIResponse,
  KPIHistoryItem,
  ModelDataHealth,
} from "./types";

const API_BASE = "";

export type { IssueCreate, IssueResponse, IssueCommentRead, LinkedElementItem, ViewpointCreate };

import { t } from "./i18n";
import { serverWords } from "./server_words";

let activeCsrfToken: string | null = null;

/**
 * Readable error text for a failed API call: uses the server's "detail" message when present and never shows
 * raw stack traces or HTML error pages.
 */
export async function apiErrorMessage(res: Response, action: string): Promise<string> {
  let detail = "";
  let lastDetail: unknown = null;
  try {
    const text = await res.text();
    try {
      const j = JSON.parse(text);
      const d = (j && (j.detail ?? j.message ?? j.error)) as unknown;
      lastDetail = d && typeof d === "object" && !Array.isArray(d) ? d : null;
      if (typeof d === "string") detail = d;
      else if (Array.isArray(d)) detail = d.map((x: any) => x?.msg || String(x)).join("; ");
    } catch {
      detail = "";
    }
  } catch {
    detail = "";
  }
  if (/Traceback|<html|\bat [\w.]+\(/i.test(detail)) detail = "";
  if (res.status === 402) {
    // web version: free credits used up; one subscription covers Masterplan Twin and REA Spacio
    const d = lastDetail as { message?: string; subscribe_url?: string } | null;
    const msg = serverWords((d && d.message) || "Your free credits are used up.");
    if (d && d.subscribe_url && typeof window !== "undefined" &&
        window.confirm(`${msg}\n\n${t("server.seePlans")}`)) {
      window.open(d.subscribe_url, "_blank", "noopener");
    }
    return `${action}: ${msg}`;
  }
  const status = res.status === 0 ? "network error" : `HTTP ${res.status}${res.statusText ? " " + res.statusText : ""}`;
  return `${action}: ${detail ? serverWords(detail) : status}`;
}

export interface SearchResultItem {
  kind: "space" | "storey" | "model";
  model_id: number;
  global_id: string | null;
  name: string;
  long_name: string;
  storey_name: string;
  storey_global_id: string | null;
  building_name: string;
  model_name: string;
  context: string;
}

export interface SearchResponse {
  query: string;
  results: SearchResultItem[];
  totals: { space: number; storey: number; model: number };
}

export async function searchProject(projectId: number, q: string, signal?: AbortSignal): Promise<SearchResponse> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/search?q=${encodeURIComponent(q)}`, { signal });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Search failed"));
  return res.json();
}

export function setCsrfToken(token: string | null) {
  activeCsrfToken = token;
}

export function getCsrfToken(): string | null {
  return activeCsrfToken;
}

export function getAuthHeaders(extraHeaders: Record<string, string> = {}): Record<string, string> {
  const headers = { ...extraHeaders };
  if (activeCsrfToken) {
    headers["X-CSRF-Token"] = activeCsrfToken;
  }
  return headers;
}

export interface AuthStatus {
  auth_enabled: boolean;
  authenticated: boolean;
  username?: string | null;
  role?: string | null;
  csrf_token?: string | null;
  firm_id?: number | null;
  firm_name?: string | null;
  firm_count?: number | null;
  // web version: sign-in and account at the shared REA account service
  hosted?: boolean;
  sign_in_url?: string | null;
  account_url?: string | null;
  billing?: Billing | null;
}

/** Web version: the person's own subscription, as the account service sees it. */
export interface Billing {
  state: "active" | "ending" | "past_due" | "paused" | "ended";
  active: boolean;
  ends_at?: string | null;
  url: string;
}

export interface UserItem {
  id: number;
  username: string;
  role: string;
  created_at: string;
  locked: boolean;
}

export async function getAuthStatus(): Promise<AuthStatus> {
  const res = await fetch(`${API_BASE}/api/auth/status`);
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch auth status"));
  const data: AuthStatus = await res.json();
  if (data.csrf_token) {
    setCsrfToken(data.csrf_token);
  }
  return data;
}

export async function loginUser(username: string, password: string): Promise<{ username: string; role: string; csrf_token: string }> {
  const res = await fetch(`${API_BASE}/api/auth/login`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ username, password }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Login failed");
  }
  const data = await res.json();
  setCsrfToken(data.csrf_token);
  return data;
}

export async function logoutUser(): Promise<void> {
  const res = await fetch(`${API_BASE}/api/auth/logout`, {
    method: "POST",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Sign out failed"));
  setCsrfToken(null);
}

export async function listUsers(): Promise<UserItem[]> {
  const res = await fetch(`${API_BASE}/api/users`);
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to list users"));
  return res.json();
}

export async function createUser(username: string, password: string, role: string): Promise<UserItem> {
  const res = await fetch(`${API_BASE}/api/users`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ username, password, role }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || "Failed to create user");
  }
  return res.json();
}

export async function deleteUser(userId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/users/${userId}`, {
    method: "DELETE",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to delete user"));
}

export async function getProjects(): Promise<Project[]> {
  const res = await fetch(`${API_BASE}/api/projects`);
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch projects"));
  return res.json();
}

export async function createProject(name: string, description?: string, is_confidential: boolean = false): Promise<Project> {
  const res = await fetch(`${API_BASE}/api/projects`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ name, description, is_confidential }),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to create project"));
  return res.json();
}

export async function renameProject(projectId: number, name: string): Promise<Project> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}`, {
    method: "PATCH",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ name }),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "The project was not renamed"));
  return res.json();
}

export async function deleteProject(projectId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}`, { method: "DELETE", headers: getAuthHeaders() });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "The project was not deleted"));
}

export async function deleteModel(modelId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/models/${modelId}`, { method: "DELETE", headers: getAuthHeaders() });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "The model was not deleted"));
}

export async function getModels(projectId: number): Promise<ModelRecord[]> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/models`);
  if (!res.ok) throw new Error(await apiErrorMessage(res, `Failed to fetch models for project ${projectId}`));
  return res.json();
}

export async function getModel(modelId: number): Promise<ModelRecord> {
  const res = await fetch(`${API_BASE}/api/models/${modelId}`);
  if (!res.ok) throw new Error(await apiErrorMessage(res, `Failed to fetch model ${modelId}`));
  return res.json();
}

export async function getModelTree(modelId: number): Promise<TreeNode[]> {
  const res = await fetch(`${API_BASE}/api/models/${modelId}/tree`);
  if (!res.ok) throw new Error(await apiErrorMessage(res, `Failed to fetch tree for model ${modelId}`));
  return res.json();
}

export async function getModelSpaces(modelId: number): Promise<string[]> {
  const res = await fetch(`${API_BASE}/api/models/${modelId}/spaces`);
  if (!res.ok) return [];
  return res.json();
}

export async function getModelElement(modelId: number, globalId: string): Promise<ElementDetail> {
  const res = await fetch(`${API_BASE}/api/models/${modelId}/elements/${encodeURIComponent(globalId)}`);
  if (!res.ok) {
    const errorBody = await res.json().catch(() => ({ detail: res.statusText }));
    const err = new Error(errorBody.detail || `Failed to fetch element (${res.status})`);
    (err as any).status = res.status;
    throw err;
  }
  return res.json();
}

import { FragCache } from "./fragCache";

export async function fetchModelFrag(modelId: number, sha256?: string): Promise<ArrayBuffer> {
  if (sha256) {
    const cached = await FragCache.get(modelId, sha256);
    if (cached) {
      console.log(`[FragCache] Cache HIT for model ${modelId} (${sha256.slice(0, 8)})`);
      return cached;
    }
  }

  const res = await fetch(`${API_BASE}/api/models/${modelId}/frag`);
  if (!res.ok) throw new Error(await apiErrorMessage(res, `Failed to fetch .frag for model ${modelId}`));
  const buffer = await res.arrayBuffer();

  if (sha256) {
    await FragCache.put(modelId, sha256, buffer);
  }

  return buffer;
}

export function uploadModel(
  projectId: number,
  file: File,
  onProgress?: (percent: number) => void
): Promise<{ model_id: number; status: string; job_id: number }> {
  return new Promise((resolve, reject) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", `${API_BASE}/api/models/upload`);
    if (activeCsrfToken) {
      xhr.setRequestHeader("X-CSRF-Token", activeCsrfToken);
    }

    if (xhr.upload && onProgress) {
      xhr.upload.onprogress = (event) => {
        if (event.lengthComputable) {
          const percent = Math.round((event.loaded / event.total) * 100);
          onProgress(percent);
        }
      };
    }

    xhr.onload = () => {
      if (xhr.status >= 200 && xhr.status < 300) {
        try {
          const data = JSON.parse(xhr.responseText);
          resolve(data);
        } catch (_e) {
          reject(new Error("Invalid JSON response from upload"));
        }
      } else {
        let msg = xhr.statusText;
        try {
          const err = JSON.parse(xhr.responseText);
          if (typeof err.detail === "string") {
            msg = serverWords(err.detail);
          } else if (err.detail && typeof err.detail === "object") {
            const d = err.detail as { message?: string; subscribe_url?: string };
            msg = d.message ? serverWords(d.message) : msg;
            if (
              xhr.status === 402 &&
              d.subscribe_url &&
              typeof window !== "undefined" &&
              window.confirm(
                `${msg}\n\n${t("server.seePlans")}`
              )
            ) {
              window.open(d.subscribe_url, "_blank", "noopener");
            }
          }
        } catch (_) {}
        reject(new Error(msg || `Upload failed with status ${xhr.status}`));
      }
    };

    xhr.onerror = () => reject(new Error("Network error during upload"));

    const formData = new FormData();
    formData.append("project_id", String(projectId));
    formData.append("file", file);
    xhr.send(formData);
  });
}

export async function pollModelUntilReady(
  modelId: number,
  onUpdate?: (model: ModelRecord) => void,
  maxAttempts = 120,
  intervalMs = 500
): Promise<ModelRecord> {
  for (let attempt = 0; attempt < maxAttempts; attempt++) {
    const model = await getModel(modelId);
    if (onUpdate) onUpdate(model);

    if (model.status === "ready") {
      return model;
    }
    if (model.status === "failed") {
      throw new Error(model.error_text || "Model conversion failed");
    }

    await new Promise((r) => setTimeout(r, intervalMs));
  }
  throw new Error(`Timeout waiting for model ${modelId} to become ready`);
}

export async function patchModelPlacement(
  modelId: number,
  placement: { place_x: number; place_y: number; place_z?: number; place_rot_deg: number }
): Promise<ModelRecord> {
  const res = await fetch(`${API_BASE}/api/models/${modelId}/placement`, {
    method: "PATCH",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({
      place_x: placement.place_x,
      place_y: placement.place_y,
      place_z: placement.place_z ?? 0,
      place_rot_deg: placement.place_rot_deg,
    }),
  });
  if (!res.ok) {
    const errorBody = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorBody.detail || `Failed to update placement (${res.status})`);
  }
  return res.json();
}

export async function moveModelToOwnProject(
  modelId: number,
  name?: string
): Promise<{ project_id: number; name: string; moved_model_ids?: number[] }> {
  const res = await fetch(`${API_BASE}/api/models/${modelId}/own-project`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(name ? { name } : {}),
  });
  if (!res.ok) {
    const errorBody = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorBody.detail || `Failed to move model to own project (${res.status})`);
  }
  return res.json();
}

export async function getProjectProperties(projectId: number): Promise<PropertySummary[]> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/properties`);
  if (!res.ok) throw new Error(await apiErrorMessage(res, `Failed to fetch properties for project ${projectId}`));
  return res.json();
}

export async function getPropertyValues(
  projectId: number,
  pset: string,
  name: string
): Promise<PropertyValueItem[]> {
  const params = new URLSearchParams({ pset, name });
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/property-values?${params.toString()}`);
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch property values"));
  return res.json();
}

export async function queryProjectElements(
  projectId: number,
  query: ProjectQueryRequest
): Promise<ProjectQueryResponse> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/query`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(query),
  });
  if (!res.ok) {
    const errorBody = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorBody.detail || `Query failed (${res.status})`);
  }
  return res.json();
}

export async function importLiveData(
  projectId: number,
  file: File,
  keyCol: string,
  keyType: string,
  modelId?: number,
  source?: string
): Promise<LiveImportResponse> {
  const formData = new FormData();
  formData.append("file", file);
  formData.append("key_col", keyCol);
  formData.append("key_type", keyType);
  if (modelId !== undefined && modelId !== null) {
    formData.append("model_id", String(modelId));
  }
  if (source) {
    formData.append("source", source);
  }

  const res = await fetch(`${API_BASE}/api/projects/${projectId}/live-import`, {
    method: "POST",
    headers: getAuthHeaders(),
    body: formData,
  });
  if (!res.ok) {
    const errorBody = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorBody.detail || `Live import failed (${res.status})`);
  }
  return res.json();
}

export async function getLLMStatus(): Promise<LLMStatusResponse> {
  const res = await fetch(`${API_BASE}/api/llm/status`);
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch LLM status"));
  return res.json();
}

export async function askAIAssistant(projectId: number, question: string): Promise<AskResponse> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/ask`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ question }),
  });
  if (!res.ok) {
    const errorBody = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(errorBody.detail || `Ask failed (${res.status})`);
  }
  return res.json();
}

export async function getAIProviders(): Promise<any> {
  const res = await fetch(`${API_BASE}/api/llm/providers`, { headers: getAuthHeaders() });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch AI providers"));
  return res.json();
}

export async function setupClaudeMCP(): Promise<any> {
  const res = await fetch(`${API_BASE}/api/llm/setup-claude-mcp`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({}),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to setup Claude MCP"));
  return res.json();
}

export async function connectLocalAI(model?: string, baseUrl?: string): Promise<any> {
  const res = await fetch(`${API_BASE}/api/llm/connect-local`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ model, base_url: baseUrl }),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to connect Local AI"));
  return res.json();
}

export async function connectCloudAI(provider: string, apiKey: string, model?: string): Promise<any> {
  const res = await fetch(`${API_BASE}/api/llm/connect-cloud`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ provider, api_key: apiKey, model }),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to connect Cloud AI"));
  return res.json();
}

export async function getMCPConfig(): Promise<any> {
  const res = await fetch(`${API_BASE}/api/llm/mcp-config`, { headers: getAuthHeaders() });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch MCP config"));
  return res.json();
}

export interface HealthDetails {
  database: {
    status: string;
    path: string;
    size_bytes: number;
  };
  disk_usage: {
    total_bytes: number;
    free_bytes: number;
    used_bytes: number;
    db_size_bytes: number;
    uploads_size_bytes: number;
    frags_size_bytes: number;
    logs_size_bytes: number;
    backups_size_bytes: number;
  };
  worker_queue: {
    pending: number;
    processing: number;
    completed: number;
    failed: number;
  };
  llm_usage_today: {
    requests: number;
    input_tokens: number;
    output_tokens: number;
    estimated_cost_usd: number;
  };
  version_info: {
    app_version: string;
    git_sha: string;
    python_version: string;
    node_version: string;
  };
  integrity: {
    valid: boolean;
    missing_files: Array<{ model_id: number; name: string; type: string; expected_path: string }>;
    unregistered_files: Array<{ type: string; path: string; size_bytes: number }>;
  };
  recent_errors: Array<{ timestamp: string; level: string; message: string }>;
}

export async function fetchHealthDetails(): Promise<HealthDetails> {
  const res = await fetch(`${API_BASE}/api/health/details`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    throw new Error(`Failed to fetch health details (${res.status})`);
  }
  return res.json();
}

export async function getBuildingsOverview(projectId: number): Promise<BuildingOverviewItem[]> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/buildings-overview`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch buildings overview"));
  return res.json();
}

export async function getViewpoints(projectId: number): Promise<ViewpointResponse[]> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/viewpoints`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch viewpoints"));
  return res.json();
}

export async function getViewpoint(viewpointId: number): Promise<ViewpointResponse> {
  const res = await fetch(`${API_BASE}/api/viewpoints/${viewpointId}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, `Failed to fetch viewpoint ${viewpointId}`));
  return res.json();
}

export async function createViewpoint(projectId: number, payload: ViewpointCreate): Promise<ViewpointResponse> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/viewpoints`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to create viewpoint"));
  return res.json();
}

export async function deleteViewpoint(viewpointId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/viewpoints/${viewpointId}`, {
    method: "DELETE",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to delete viewpoint"));
}

export async function runProjectChecks(projectId: number): Promise<ModelCheckResultRead[]> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/checks/run`, {
    method: "POST",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to run checks"));
  return res.json();
}

export async function getProjectChecks(projectId: number, severity?: string): Promise<ModelCheckResultRead[]> {
  const url = severity
    ? `${API_BASE}/api/projects/${projectId}/checks?severity=${encodeURIComponent(severity)}`
    : `${API_BASE}/api/projects/${projectId}/checks`;
  const res = await fetch(url, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch checks"));
  return res.json();
}

export async function getProjectChecksSummary(projectId: number): Promise<CheckSummaryResponse> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/checks/summary`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch checks summary"));
  return res.json();
}

export async function getProjectIssues(
  projectId: number,
  filters?: { status?: string; priority?: string; assigned_to?: string; concept_version_id?: number; has_markup?: boolean }
): Promise<IssueResponse[]> {
  const params = new URLSearchParams();
  if (filters?.status) params.append("status", filters.status);
  if (filters?.priority) params.append("priority", filters.priority);
  if (filters?.assigned_to) params.append("assigned_to", filters.assigned_to);
  if (filters?.concept_version_id != null) params.append("concept_version_id", String(filters.concept_version_id));
  if (filters?.has_markup != null) params.append("has_markup", filters.has_markup ? "true" : "false");

  const query = params.toString() ? `?${params.toString()}` : "";
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/issues${query}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch issues"));
  return res.json();
}

export async function getIssue(issueId: number): Promise<IssueResponse> {
  const res = await fetch(`${API_BASE}/api/issues/${issueId}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch issue"));
  return res.json();
}

export async function createIssue(projectId: number, payload: IssueCreate): Promise<IssueResponse> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/issues`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to create issue"));
  return res.json();
}

export async function updateIssue(issueId: number, payload: Partial<IssueCreate>): Promise<IssueResponse> {
  const res = await fetch(`${API_BASE}/api/issues/${issueId}`, {
    method: "PATCH",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(payload),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to update issue"));
  return res.json();
}

export async function deleteIssue(issueId: number): Promise<void> {
  const res = await fetch(`${API_BASE}/api/issues/${issueId}`, {
    method: "DELETE",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to delete issue"));
}

export async function addIssueComment(
  issueId: number,
  comment: string,
  extra?: { markup_json?: any; viewpoint_data?: any; snapshot_png_base64?: string | null }
): Promise<IssueCommentRead> {
  const res = await fetch(`${API_BASE}/api/issues/${issueId}/comments`, {
    method: "POST",
    headers: getAuthHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify({ comment, ...(extra || {}) }),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to add comment"));
  return res.json();
}

export function getExportBcfUrl(projectId: number): string {
  return `${API_BASE}/api/projects/${projectId}/issues/export-bcf`;
}

export async function importProjectBcf(projectId: number, file: File): Promise<IssueResponse[]> {
  const formData = new FormData();
  formData.append("file", file);

  const res = await fetch(`${API_BASE}/api/projects/${projectId}/issues/import-bcf`, {
    method: "POST",
    headers: getAuthHeaders(),
    body: formData,
  });
  if (!res.ok) {
    let err = res.statusText;
    try {
      const data = await res.json();
      if (data.detail) err = data.detail;
    } catch (_) {}
    throw new Error(`Failed to import BCF: ${err}`);
  }
  return res.json();
}

export interface DesignStudioConfig {
  enabled: boolean;
  name: string;
  url: string;
  health_url: string;
  error: string | null;
}

export interface DesignStudioStatus extends DesignStudioConfig {
  reachable: boolean;
  latency_ms: number | null;
  status_code: number | null;
  detail: string;
}

export async function getDesignStudioConfig(): Promise<DesignStudioConfig> {
  const res = await fetch(`${API_BASE}/api/design-options/config`, { headers: getAuthHeaders() });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to load Design Options Studio settings"));
  return res.json();
}

export async function checkDesignStudioStatus(): Promise<DesignStudioStatus> {
  const res = await fetch(`${API_BASE}/api/design-options/status`, { headers: getAuthHeaders() });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to check Design Options Studio"));
  return res.json();
}

export async function getModelVersions(modelId: number): Promise<ModelRecord[]> {
  const res = await fetch(`${API_BASE}/api/models/${modelId}/versions`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch model versions"));
  return res.json();
}

export async function compareModelVersions(baseModelId: number, targetModelId: number): Promise<ModelComparisonResponse> {
  const res = await fetch(`${API_BASE}/api/models/compare?base_model_id=${baseModelId}&target_model_id=${targetModelId}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    let err = res.statusText;
    try {
      const data = await res.json();
      if (data.detail) err = data.detail;
    } catch (_) {}
    throw new Error(`Comparison failed: ${err}`);
  }
  return res.json();
}

export function getComparisonExcelUrl(baseModelId: number, targetModelId: number): string {
  return `${API_BASE}/api/models/compare/export-excel?base_model_id=${baseModelId}&target_model_id=${targetModelId}`;
}

export async function getSpacesDashboard(
  projectId: number,
  dataset: string = "rooms",
  scheme?: string
): Promise<SpacesDashboardResponse> {
  const params = new URLSearchParams();
  if (dataset) params.set("dataset", dataset);
  if (scheme) params.set("scheme", scheme);

  const qs = params.toString() ? `?${params.toString()}` : "";
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/spaces/dashboard${qs}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) {
    let err = res.statusText;
    try {
      const data = await res.json();
      if (data.detail) err = data.detail;
    } catch (_) {}
    throw new Error(`Failed to fetch spaces dashboard: ${err}`);
  }
  return res.json();
}

export function getSpacesExcelUrl(projectId: number, dataset: string = "rooms", scheme?: string): string {
  const params = new URLSearchParams();
  if (dataset) params.set("dataset", dataset);
  if (scheme) params.set("scheme", scheme);
  const qs = params.toString() ? `?${params.toString()}` : "";
  return `${API_BASE}/api/projects/${projectId}/spaces/export-excel${qs}`;
}

export async function getProjectUnits(
  projectId: number,
  filters?: {
    building?: string;
    storey?: string;
    unit_type?: string;
    status?: string;
    min_area?: number;
    max_area?: number;
    min_price?: number;
    max_price?: number;
  }
): Promise<UnitQueryResponse> {
  const params = new URLSearchParams();
  if (filters?.building) params.set("building", filters.building);
  if (filters?.storey) params.set("storey", filters.storey);
  if (filters?.unit_type) params.set("unit_type", filters.unit_type);
  if (filters?.status) params.set("status", filters.status);
  if (filters?.min_area != null) params.set("min_area", String(filters.min_area));
  if (filters?.max_area != null) params.set("max_area", String(filters.max_area));
  if (filters?.min_price != null) params.set("min_price", String(filters.min_price));
  if (filters?.max_price != null) params.set("max_price", String(filters.max_price));

  const qs = params.toString() ? `?${params.toString()}` : "";
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/units${qs}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch units"));
  return res.json();
}

export async function getSingleUnit(projectId: number, unitKey: string): Promise<UnitItem> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/units/${encodeURIComponent(unitKey)}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, `Failed to fetch unit ${unitKey}`));
  return res.json();
}

export async function rebuildUnitRegister(projectId: number): Promise<any> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/units/rebuild`, {
    method: "POST",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to rebuild unit register"));
  return res.json();
}

export async function uploadUnitSchedule(projectId: number, file: File): Promise<any> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/units/excel-schedule`, {
    method: "POST",
    headers: getAuthHeaders(),
    body: formData,
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to upload unit schedule"));
  return res.json();
}

export async function importCommercialData(
  projectId: number,
  file: File,
  mode: string = "preview"
): Promise<CommercialImportReport> {
  const formData = new FormData();
  formData.append("file", file);
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/commercial/import?mode=${encodeURIComponent(mode)}`, {
    method: "POST",
    headers: getAuthHeaders(),
    body: formData,
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to import commercial data"));
  return res.json();
}

export async function getAvailabilityMatrix(projectId: number): Promise<AvailabilityResponse> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/sales/availability`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch availability matrix"));
  return res.json();
}

export function getAvailabilityExportUrl(projectId: number): string {
  return `${API_BASE}/api/projects/${projectId}/sales/availability/export`;
}

// ─────────────────────────────────────────────────────────────────────────────
// Step M1: Management KPI Dashboard
// ─────────────────────────────────────────────────────────────────────────────

export async function getProjectKPIs(
  projectId: number,
  building?: string,
  storey?: string
): Promise<ProjectKPIResponse> {
  const params = new URLSearchParams();
  if (building) params.set("building", building);
  if (storey) params.set("storey", storey);
  const qs = params.toString() ? `?${params.toString()}` : "";

  const res = await fetch(`${API_BASE}/api/projects/${projectId}/kpis${qs}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch project KPIs"));
  return res.json();
}

export async function getProjectKPIHistory(
  projectId: number,
  metric: string = "sold_pct",
  building?: string
): Promise<KPIHistoryItem[]> {
  const params = new URLSearchParams();
  if (metric) params.set("metric", metric);
  if (building) params.set("building", building);
  const qs = params.toString() ? `?${params.toString()}` : "";

  const res = await fetch(`${API_BASE}/api/projects/${projectId}/kpis/history${qs}`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch KPI history"));
  return res.json();
}

export async function triggerKPISnapshot(
  projectId: number
): Promise<{ status: string; snapshot_id: number; taken_at: string; reason: string }> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/kpis/snapshot`, {
    method: "POST",
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to create KPI snapshot"));
  return res.json();
}

export function getKPIExcelExportUrl(projectId: number, building?: string, storey?: string): string {
  const params = new URLSearchParams();
  if (building) params.set("building", building);
  if (storey) params.set("storey", storey);
  const qs = params.toString() ? `?${params.toString()}` : "";
  return `${API_BASE}/api/projects/${projectId}/kpis/export.xlsx${qs}`;
}

export function getKPIPDFExportUrl(projectId: number, building?: string, storey?: string): string {
  const params = new URLSearchParams();
  if (building) params.set("building", building);
  if (storey) params.set("storey", storey);
  const qs = params.toString() ? `?${params.toString()}` : "";
  return `${API_BASE}/api/projects/${projectId}/kpis/summary.pdf${qs}`;
}

export async function getProjectDataHealth(projectId: number): Promise<ModelDataHealth[]> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/data-health`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, "Failed to fetch data health"));
  return res.json();
}

export function getScheduleTemplateUrl(projectId: number): string {
  return `${API_BASE}/api/projects/${projectId}/units/schedule-template.xlsx`;
}

export interface ProjectLocation {
  lat: number;
  lon: number;
  source: string;
  true_north_deg: number;
}

export async function getProjectLocation(projectId: number): Promise<ProjectLocation> {
  const res = await fetch(`${API_BASE}/api/projects/${projectId}/location`, {
    headers: getAuthHeaders(),
  });
  if (!res.ok) throw new Error(await apiErrorMessage(res, 'Failed to fetch project location'));
  return await res.json();
}

/** A route that does not exist on the running server (FastAPI's plain "Not Found"): the screens were updated but the
 * server was not restarted. */
export async function isOldServer(r: Response): Promise<boolean> {
  if (r.status !== 404) return false;
  try { return (await r.clone().json())?.detail === "Not Found"; } catch { return false; }
}
export const OLD_SERVER_MSG = "This server is older than the screen: restart ArchiTwin Hub to load the new features.";

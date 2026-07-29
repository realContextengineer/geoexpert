import { createClient } from "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2/+esm";
import { SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY } from "./config.js";

const supabase = createClient(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, {
  auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true },
});

const state = {
  session: null, isOwner: false, posts: [], categories: [], policies: [],
  jobs: [], releases: [], selectedPost: null,
};
const $ = (id) => document.getElementById(id);
const show = (id, visible) => $(id).classList.toggle("is-hidden", !visible);
const message = (id, text, error = false) => {
  const el = $(id); el.textContent = text || ""; el.classList.toggle("is-error", error);
};
const escapeHtml = (value = "") => String(value).replace(/[&<>'"]/g, (character) => ({
  "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;",
})[character]);
const formatDate = (value, time = false) => value
  ? new Intl.DateTimeFormat("en-GB", time
    ? { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" }
    : { day: "2-digit", month: "short", year: "numeric" }).format(new Date(value))
  : "—";
const slugify = (value) => String(value).toLowerCase().trim()
  .replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
const errorText = (error) => error?.message || "Something went wrong. Nothing was changed.";

function renderQueue() {
  const list = $("queue-list");
  if (!state.posts.length) {
    list.innerHTML = '<p class="empty-state">No articles yet. Hermes drafts will appear here.</p>';
    return;
  }
  list.innerHTML = state.posts.map((post) => `
    <button class="queue-item ${state.selectedPost?.id === post.id ? "is-selected" : ""}" data-post-id="${escapeHtml(post.id)}" data-status="${escapeHtml(post.status || "draft")}" type="button">
      <span class="queue-marker">${escapeHtml((post.kicker || post.title || "A").slice(0, 1).toUpperCase())}</span>
      <span><h3>${escapeHtml(post.title)}</h3><span class="queue-meta">${escapeHtml(post.category_slug || "uncategorised")} · ${formatDate(post.updated_at)}</span></span>
      <span class="queue-status status-${escapeHtml(post.status || "draft")}">${escapeHtml(post.status || "draft")}</span>
    </button>`).join("");
  list.querySelectorAll("[data-post-id]").forEach((button) => {
    button.addEventListener("click", () => selectPost(button.dataset.postId));
  });
}

function renderJobs() {
  const list = $("agent-job-list");
  if (!state.jobs.length) {
    list.innerHTML = '<p class="empty-state">No Hermes jobs queued.</p>';
    return;
  }
  list.innerHTML = state.jobs.slice(0, 10).map((job) => {
    const brief = job.input?.brief || job.input?.question || job.input?.topic || "Bounded Studio job";
    return `<article class="job-row" data-status="${escapeHtml(job.status)}"><div><h3>${escapeHtml(job.job_type.replaceAll("_", " "))}</h3>
      <p>${escapeHtml(String(brief).slice(0, 180))}</p></div>
      <span class="status-badge status-${escapeHtml(job.status)}">${escapeHtml(job.status)} · ${formatDate(job.updated_at, true)}</span></article>`;
  }).join("");
}

function renderReleases() {
  const list = $("release-list");
  if (!state.releases.length) {
    list.innerHTML = '<p class="empty-state">No publication requests.</p>';
    return;
  }
  list.innerHTML = state.releases.slice(0, 10).map((release) => {
    const post = state.posts.find((item) => item.id === release.post_id);
    const decisionButtons = state.isOwner && release.status === "requested"
      ? `<div class="row-actions"><button class="button-primary" data-release-decision="approved" data-release-id="${release.id}" type="button">Approve</button>
         <button class="button-danger" data-release-decision="rejected" data-release-id="${release.id}" type="button">Reject</button></div>`
      : `<span class="status-badge">${escapeHtml(release.status)}</span>`;
    return `<article class="release-row" data-status="${escapeHtml(release.status)}"><div><h3>${escapeHtml(post?.title || "Article release")}</h3>
      <p>${escapeHtml(release.reason || "Publication requested")} · ${formatDate(release.created_at, true)}</p></div>${decisionButtons}</article>`;
  }).join("");
  list.querySelectorAll("[data-release-decision]").forEach((button) => {
    button.addEventListener("click", () => decideRelease(button.dataset.releaseId, button.dataset.releaseDecision));
  });
}

function renderAudit(rows) {
  const list = $("audit-list");
  if (!rows?.length) {
    list.innerHTML = '<p class="empty-state">No control events recorded yet.</p>';
    return;
  }
  list.innerHTML = rows.slice(0, 10).map((row) => `<div class="audit-row"><strong>${escapeHtml(row.action)}</strong><span>${escapeHtml(row.entity_type || "studio")}</span><time>${formatDate(row.created_at, true)}</time></div>`).join("");
}

function renderPolicies() {
  const editorial = state.policies.find((policy) => policy.scope === "editorial");
  if (!editorial) return;
  const activePublish = editorial.enabled && editorial.mode === "publish"
    && editorial.expires_at && new Date(editorial.expires_at) > new Date();
  const labels = { disabled: "Emergency stop", draft: "Draft only", review: "Review required", publish: "Auto-publish armed" };
  $("editorial-mode").textContent = activePublish
    ? labels.publish
    : editorial.mode === "publish" ? labels.review : (labels[editorial.mode] || labels.review);
  document.querySelector("[data-policy-scope='editorial']")?.setAttribute("data-mode", activePublish ? "publish" : editorial.mode);
  $("editorial-expires").textContent = activePublish
    ? `Expires ${formatDate(editorial.expires_at, true)}`
    : editorial.mode === "disabled" ? "Hermes editorial jobs stopped" : editorial.mode === "draft"
      ? "Hermes may draft but not request release" : "Every release needs owner approval";
}

function populateCategories() {
  $("post-category").innerHTML = '<option value="">Choose a topic</option>'
    + state.categories.map((category) => `<option value="${escapeHtml(category.slug)}">${escapeHtml(category.name)}</option>`).join("");
}

function clearEditor() {
  state.selectedPost = null;
  $("editor-title").textContent = "New draft.";
  $("editor-status").textContent = "DRAFT";
  ["post-id", "post-title", "post-slug", "post-kicker", "post-excerpt", "post-seo-title",
    "post-meta-description", "post-body", "post-evidence"].forEach((id) => { $(id).value = ""; });
  $("post-category").value = "";
  show("editor-card", true); renderQueue();
}

function selectPost(id) {
  const post = state.posts.find((candidate) => candidate.id === id);
  if (!post) return;
  state.selectedPost = post;
  $("editor-title").textContent = post.title || "Edit note.";
  $("editor-status").textContent = String(post.status || "draft").toUpperCase();
  $("post-id").value = post.id || "";
  $("post-title").value = post.title || "";
  $("post-slug").value = post.slug || "";
  $("post-kicker").value = post.kicker || "";
  $("post-excerpt").value = post.excerpt || "";
  $("post-seo-title").value = post.seo_title || "";
  $("post-meta-description").value = post.meta_description || "";
  $("post-body").value = post.body_markdown || "";
  $("post-evidence").value = Array.isArray(post.evidence_refs) ? post.evidence_refs.join("\n") : "";
  $("post-category").value = post.category_slug || "";
  show("editor-card", true); message("editor-message", ""); renderQueue();
}

function collectPost(status = "draft") {
  const title = $("post-title").value.trim();
  const body = $("post-body").value.trim();
  if (!title || !body) throw new Error("A title and article body are required.");
  const slug = $("post-slug").value.trim() || slugify(title);
  return {
    slug, title, kicker: $("post-kicker").value.trim() || null,
    excerpt: $("post-excerpt").value.trim() || null,
    body_markdown: body, category_slug: $("post-category").value || null,
    status, published_at: null,
    seo_title: $("post-seo-title").value.trim() || null,
    meta_description: $("post-meta-description").value.trim() || null,
    canonical_url: `https://aeoexpert.uk/insights/${slug}/`,
    author_name: "AEO Expert",
    evidence_refs: $("post-evidence").value.split("\n").map((line) => line.trim()).filter(Boolean),
  };
}

async function audit(action, entityType, entityId, payload = {}) {
  await supabase.from("studio_audit_log").insert({
    actor_user_id: state.session.user.id, actor_type: "human", action,
    entity_type: entityType, entity_id: entityId || null, payload,
  });
}

async function savePost(status = "draft") {
  try {
    const payload = collectPost(status);
    const id = $("post-id").value;
    const result = id
      ? await supabase.from("insights_posts").update(payload).eq("id", id).select().single()
      : await supabase.from("insights_posts").insert({ ...payload, created_by: state.session.user.id }).select().single();
    if (result.error) throw result.error;
    await audit(id ? `post.${status}.updated` : `post.${status}.created`, "insights_post", result.data.id, { status });
    message("editor-message", `Saved as ${status}.`);
    await refreshData(); selectPost(result.data.id);
  } catch (error) { message("editor-message", errorText(error), true); }
}

async function requestPublication() {
  try {
    if (!$("post-id").value) await savePost("review");
    const postId = $("post-id").value || state.selectedPost?.id;
    if (!postId) throw new Error("Save this article before requesting publication.");
    const { error } = await supabase.rpc("request_post_publication", {
      p_post_id: postId, p_reason: "Owner requested publication from AEO Expert Studio.",
    });
    if (error) throw error;
    message("editor-message", "Publication requested. Approve it in the release gate.");
    await refreshData();
  } catch (error) { message("editor-message", errorText(error), true); }
}

async function setEditorialPolicy(mode) {
  if (!state.isOwner) return;
  const duration = mode === "publish" ? 120 : null;
  const reasons = {
    disabled: "Owner activated the emergency editorial stop.",
    draft: "Owner limited Hermes to drafts only.",
    review: "Owner requires a human review for every release.",
    publish: "Owner armed a two-hour auto-publish override.",
  };
  const { error } = await supabase.rpc("set_editorial_authority", {
    p_mode: mode, p_duration_minutes: duration, p_reason: reasons[mode],
  });
  if (error) { message("studio-alert", errorText(error), true); return; }
  message("studio-alert", mode === "publish"
    ? "Auto-publish armed for two hours. Every use is logged; site-code authority remains locked."
    : reasons[mode]);
  await refreshData();
}

async function queueAgentJob(event) {
  event.preventDefault();
  const jobType = $("agent-job-type").value;
  const brief = $("agent-job-brief").value.trim();
  if (!brief) return;
  const input = jobType === "customer_question"
    ? { question: brief } : jobType === "article_draft"
      ? { topic: brief, brief } : { brief };
  const { error } = await supabase.rpc("create_agent_job", {
    p_job_type: jobType, p_input: input, p_target_post_id: null, p_priority: 0, p_idempotency_key: null,
  });
  if (error) { message("agent-job-message", errorText(error), true); return; }
  $("agent-job-brief").value = "";
  message("agent-job-message", "Job queued. The private AEO Expert bridge will claim it.");
  await refreshData();
}

async function decideRelease(id, decision) {
  if (!state.isOwner) return;
  if (decision === "approved" && !window.confirm("Approve this article for fixed-template rendering and release?")) return;
  const { error } = await supabase.rpc("decide_publish_request", {
    p_request_id: id, p_decision: decision, p_reason: decision === "approved"
      ? "Approved in AEO Expert Studio." : "Rejected in AEO Expert Studio.",
  });
  if (error) { message("studio-alert", errorText(error), true); return; }
  message("studio-alert", decision === "approved"
    ? "Release approved. The local publisher may now render it."
    : "Release rejected.");
  await refreshData();
}

async function refreshData() {
  const selectedId = state.selectedPost?.id;
  const results = await Promise.all([
    supabase.from("insights_posts").select("*").order("updated_at", { ascending: false }),
    supabase.from("insights_categories").select("*").order("sort_order"),
    supabase.from("agent_policies").select("*").order("scope"),
    supabase.from("agent_jobs").select("*").order("created_at", { ascending: false }).limit(10),
    supabase.from("publish_requests").select("*").order("created_at", { ascending: false }).limit(10),
    supabase.from("studio_audit_log").select("*").order("created_at", { ascending: false }).limit(10),
  ]);
  const firstError = results.find((result) => result.error)?.error;
  if (firstError) throw firstError;
  [state.posts, state.categories, state.policies, state.jobs, state.releases] =
    results.slice(0, 5).map((result) => result.data || []);
  populateCategories(); renderQueue(); renderPolicies(); renderJobs(); renderReleases();
  renderAudit(results[5].data || []);
  if (selectedId && state.posts.some((post) => post.id === selectedId)) selectPost(selectedId);
}

async function enterStudio(session) {
  state.session = session;
  $("account-email").textContent = session.user.email || "Authenticated owner";
  const [memberResult, ownerResult] = await Promise.all([
    supabase.rpc("is_studio_member", { p_user_id: session.user.id }),
    supabase.rpc("is_studio_owner", { p_user_id: session.user.id }),
  ]);
  if (memberResult.error || ownerResult.error) throw memberResult.error || ownerResult.error;
  state.isOwner = Boolean(ownerResult.data);
  show("auth-panel", false); show("claim-panel", !memberResult.data); show("studio-app", Boolean(memberResult.data));
  if (memberResult.data) await refreshData();
}

async function handleSession(session) {
  if (!session) {
    state.session = null; show("auth-panel", true); show("claim-panel", false); show("studio-app", false); return;
  }
  try { await enterStudio(session); }
  catch (error) { show("studio-app", false); message("auth-message", errorText(error), true); }
}

$("magic-link-form").addEventListener("submit", async (event) => {
  event.preventDefault(); message("auth-message", "Sending a secure sign-in link…");
  const { error } = await supabase.auth.signInWithOtp({
    email: $("email").value.trim(), options: { emailRedirectTo: `${window.location.origin}/studio/` },
  });
  message("auth-message", error ? errorText(error) : "Check your email. Return here using that link.", Boolean(error));
});
$("claim-owner").addEventListener("click", async () => {
  message("claim-message", "Claiming the first Studio owner role…");
  const { error } = await supabase.rpc("claim_first_studio_owner");
  if (error) { message("claim-message", errorText(error), true); return; }
  await enterStudio(state.session);
});
$("sign-out").addEventListener("click", () => supabase.auth.signOut());
$("new-draft").addEventListener("click", clearEditor);
$("draft-form").addEventListener("submit", (event) => { event.preventDefault(); savePost("draft"); });
$("mark-review").addEventListener("click", () => savePost("review"));
$("publish-post").addEventListener("click", requestPublication);
$("agent-job-form").addEventListener("submit", queueAgentJob);
document.querySelectorAll("[data-policy-action]").forEach((button) => {
  button.addEventListener("click", () => {
    const mode = button.dataset.policyAction;
    if (mode === "publish" && !window.confirm("Temporarily allow approved Hermes drafts to bypass manual release approval for two hours?")) return;
    if (mode === "disabled" && !window.confirm("Activate the emergency stop for Hermes editorial work?")) return;
    setEditorialPolicy(mode);
  });
});

supabase.auth.onAuthStateChange((_event, session) => window.setTimeout(() => handleSession(session), 0));
const initialSession = await supabase.auth.getSession();
handleSession(initialSession.data.session);

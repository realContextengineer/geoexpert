import { createClient } from "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2/+esm";
import { SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY } from "./config.js";

const supabase = createClient(SUPABASE_URL, SUPABASE_PUBLISHABLE_KEY, {
  auth: { persistSession: true, autoRefreshToken: true, detectSessionInUrl: true },
});

const state = { session: null, isOwner: false, posts: [], categories: [], policies: [], selectedPost: null };
const $ = (id) => document.getElementById(id);
const show = (id, visible) => $(id).classList.toggle("is-hidden", !visible);
const message = (id, text, error = false) => { const el = $(id); el.textContent = text || ""; el.classList.toggle("is-error", error); };
const escapeHtml = (value = "") => String(value).replace(/[&<>'"]/g, (character) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "'": "&#39;", '"': "&quot;" })[character]);
const formatDate = (value) => value ? new Intl.DateTimeFormat("en-GB", { day: "2-digit", month: "short", year: "numeric" }).format(new Date(value)) : "—";
const slugify = (value) => String(value).toLowerCase().trim().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");

function errorText(error) { return error?.message || "Something went wrong. Nothing was changed."; }

function renderQueue() {
  const list = $("queue-list");
  if (!state.posts.length) { list.innerHTML = '<p class="empty-state">No articles yet. Hermes drafts will appear here.</p>'; return; }
  list.innerHTML = state.posts.map((post) => `
    <button class="queue-item ${state.selectedPost?.id === post.id ? "is-selected" : ""}" data-post-id="${escapeHtml(post.id)}" type="button">
      <span class="queue-marker">${escapeHtml((post.kicker || post.title || "A").slice(0, 1).toUpperCase())}</span>
      <span><h3>${escapeHtml(post.title)}</h3><span class="queue-meta">${escapeHtml(post.category_slug || "uncategorised")} · ${formatDate(post.updated_at)}</span></span>
      <span class="queue-status">${escapeHtml(post.status || "draft")}</span>
    </button>`).join("");
  list.querySelectorAll("[data-post-id]").forEach((button) => button.addEventListener("click", () => selectPost(button.dataset.postId)));
}

function renderAudit(rows) {
  const list = $("audit-list");
  if (!rows?.length) { list.innerHTML = '<p class="empty-state">No control events recorded yet.</p>'; return; }
  list.innerHTML = rows.slice(0, 8).map((row) => `<div class="audit-row"><strong>${escapeHtml(row.action)}</strong><span>${escapeHtml(row.entity_type || "studio")}</span><time>${formatDate(row.created_at)}</time></div>`).join("");
}

function renderPolicies() {
  const editorial = state.policies.find((policy) => policy.scope === "editorial");
  if (!editorial) return;
  const active = editorial.enabled && editorial.mode === "publish" && (!editorial.expires_at || new Date(editorial.expires_at) > new Date());
  $("editorial-mode").textContent = active ? "Publishing override armed" : "Draft only";
  $("editorial-expires").textContent = active ? `Armed until ${formatDate(editorial.expires_at)}` : "Hermes cannot publish";
}

function populateCategories() {
  $("post-category").innerHTML = '<option value="">Choose a topic</option>' + state.categories.map((category) => `<option value="${escapeHtml(category.slug)}">${escapeHtml(category.name)}</option>`).join("");
}

function clearEditor() {
  state.selectedPost = null;
  $("editor-title").textContent = "New draft.";
  $("editor-status").textContent = "DRAFT";
  ["post-id", "post-title", "post-slug", "post-kicker", "post-excerpt", "post-seo-title", "post-meta-description", "post-body", "post-evidence"].forEach((id) => { $(id).value = ""; });
  $("post-category").value = "";
  show("editor-card", true);
  renderQueue();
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
  $("post-evidence").value = Array.isArray(post.evidence_refs) ? post.evidence_refs.join("\n") : (post.evidence_refs || "");
  $("post-category").value = post.category_slug || "";
  show("editor-card", true);
  message("editor-message", "");
  renderQueue();
}

function collectPost(status = "draft") {
  const title = $("post-title").value.trim();
  const body = $("post-body").value.trim();
  if (!title || !body) throw new Error("A title and article body are required.");
  return {
    slug: $("post-slug").value.trim() || slugify(title), title, kicker: $("post-kicker").value.trim() || null,
    excerpt: $("post-excerpt").value.trim() || null, body_markdown: body, category_slug: $("post-category").value || null,
    status, published_at: status === "published" ? new Date().toISOString() : null,
    seo_title: $("post-seo-title").value.trim() || null, meta_description: $("post-meta-description").value.trim() || null,
    canonical_url: `https://aeoexpert.uk/insights/${$("post-slug").value.trim() || slugify(title)}/`, author_name: "AEO Expert",
    evidence_refs: $("post-evidence").value.split("\n").map((line) => line.trim()).filter(Boolean),
  };
}

async function audit(action, entityType, entityId, payload = {}) {
  await supabase.from("studio_audit_log").insert({ actor_user_id: state.session.user.id, actor_type: "human", action, entity_type: entityType, entity_id: entityId || null, payload });
}

async function savePost(status = "draft") {
  try {
    const payload = collectPost(status);
    const id = $("post-id").value;
    let result;
    if (id) result = await supabase.from("insights_posts").update({ ...payload, reviewed_by: status === "published" ? state.session.user.id : null }).eq("id", id).select().single();
    else result = await supabase.from("insights_posts").insert({ ...payload, created_by: state.session.user.id }).select().single();
    if (result.error) throw result.error;
    await audit(id ? `post.${status}.updated` : `post.${status}.created`, "insights_post", result.data.id, { status });
    message("editor-message", status === "published" ? "Published record saved to Supabase." : `Saved as ${status}.`);
    await refreshData(); selectPost(result.data.id);
  } catch (error) { message("editor-message", errorText(error), true); }
}

async function setEditorialPolicy(enabled, mode) {
  if (!state.isOwner) return;
  const expiresAt = enabled && mode === "publish" ? new Date(Date.now() + 2 * 60 * 60 * 1000).toISOString() : null;
  const reason = enabled ? "Owner armed a two-hour editorial publishing override." : "Owner returned Hermes to draft-only mode.";
  const { error } = await supabase.from("agent_policies").update({ enabled, mode, expires_at: expiresAt, reason, updated_by: state.session.user.id, updated_at: new Date().toISOString() }).eq("scope", "editorial");
  if (error) { message("studio-alert", errorText(error), true); return; }
  await audit(enabled ? "policy.editorial.armed" : "policy.editorial.disarmed", "agent_policy", null, { mode, expires_at: expiresAt });
  message("studio-alert", enabled ? "Publishing override armed for two hours. Site-code authority remains locked." : "Hermes is back in draft-only mode.");
  await refreshData();
}

async function refreshData() {
  const [postsResult, categoriesResult, policiesResult, auditResult] = await Promise.all([
    supabase.from("insights_posts").select("*").order("updated_at", { ascending: false }),
    supabase.from("insights_categories").select("*").order("sort_order", { ascending: true }),
    supabase.from("agent_policies").select("*").order("scope"),
    supabase.from("studio_audit_log").select("*").order("created_at", { ascending: false }).limit(8),
  ]);
  if (postsResult.error) throw postsResult.error;
  state.posts = postsResult.data || []; state.categories = categoriesResult.data || []; state.policies = policiesResult.data || [];
  populateCategories(); renderQueue(); renderPolicies(); renderAudit(auditResult.data || []);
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
  if (memberResult.data) { await refreshData(); }
}

async function handleSession(session) {
  if (!session) { state.session = null; show("auth-panel", true); show("claim-panel", false); show("studio-app", false); return; }
  try { await enterStudio(session); } catch (error) { show("studio-app", false); message("auth-message", errorText(error), true); }
}

$("magic-link-form").addEventListener("submit", async (event) => {
  event.preventDefault(); message("auth-message", "Sending a secure sign-in link…");
  const { error } = await supabase.auth.signInWithOtp({ email: $("email").value.trim(), options: { emailRedirectTo: `${window.location.origin}/studio/` } });
  message("auth-message", error ? errorText(error) : "Check your email. This browser will remain signed in after you return.", Boolean(error));
});

$("claim-owner").addEventListener("click", async () => { message("claim-message", "Claiming the first Studio owner role…"); const { error } = await supabase.rpc("claim_first_studio_owner"); if (error) { message("claim-message", errorText(error), true); return; } await audit("studio.owner.claimed", "studio_role", state.session.user.id); await enterStudio(state.session); });
$("sign-out").addEventListener("click", () => supabase.auth.signOut());
$("new-draft").addEventListener("click", clearEditor);
$("draft-form").addEventListener("submit", (event) => { event.preventDefault(); savePost("draft"); });
$("mark-review").addEventListener("click", () => savePost("review"));
$("publish-post").addEventListener("click", () => { if (!state.isOwner) { message("editor-message", "Only the Studio admin can publish.", true); return; } if (window.confirm("Publish this note to the editorial data layer?")) savePost("published"); });
document.querySelectorAll("[data-policy-action]").forEach((button) => button.addEventListener("click", () => { if (button.dataset.policyAction === "publish" && !window.confirm("Arm Hermes to publish editorial records for two hours? Site-code authority stays locked.")) return; setEditorialPolicy(button.dataset.policyAction === "publish", button.dataset.policyAction === "publish" ? "publish" : "draft"); }));

supabase.auth.onAuthStateChange((_event, session) => { window.setTimeout(() => handleSession(session), 0); });
const initialSession = await supabase.auth.getSession();
handleSession(initialSession.data.session);

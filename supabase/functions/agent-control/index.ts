import { createClient } from "npm:@supabase/supabase-js@2";

type Json = null | boolean | number | string | Json[] | { [key: string]: Json };

const SUPABASE_URL = Deno.env.get("SUPABASE_URL") ?? "";
const SERVICE_ROLE_KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY") ?? "";
const BRIDGE_TOKEN = Deno.env.get("HERMES_BRIDGE_TOKEN") ?? "";
const supabase = createClient(SUPABASE_URL, SERVICE_ROLE_KEY, {
  auth: { persistSession: false, autoRefreshToken: false },
});

const headers = {
  "content-type": "application/json; charset=utf-8",
  "cache-control": "no-store",
};

function reply(status: number, payload: Record<string, Json>) {
  return new Response(JSON.stringify(payload), { status, headers });
}

function safeEqual(left: string, right: string): boolean {
  const encoder = new TextEncoder();
  const a = encoder.encode(left);
  const b = encoder.encode(right);
  if (a.length !== b.length) return false;
  let result = 0;
  for (let index = 0; index < a.length; index += 1) result |= a[index] ^ b[index];
  return result === 0;
}

function isBridgeRequest(request: Request): boolean {
  const supplied = request.headers.get("x-hermes-bridge-token") ?? "";
  return Boolean(BRIDGE_TOKEN) && safeEqual(supplied, BRIDGE_TOKEN);
}

function cleanSlug(value: unknown): string {
  return String(value ?? "")
    .toLowerCase()
    .trim()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+|-+$/g, "")
    .slice(0, 100);
}

function stringOrNull(value: unknown, maximum = 500): string | null {
  if (typeof value !== "string") return null;
  const cleaned = value.trim();
  return cleaned ? cleaned.slice(0, maximum) : null;
}

function evidenceRefs(value: unknown): string[] {
  if (!Array.isArray(value)) return [];
  return value
    .filter((item): item is string => typeof item === "string")
    .map((item) => item.trim().slice(0, 1000))
    .filter(Boolean)
    .slice(0, 40);
}

async function audit(action: string, entityType: string, entityId: string | null, payload: Record<string, Json> = {}) {
  const { error } = await supabase.from("studio_audit_log").insert({
    actor_type: "system",
    action,
    entity_type: entityType,
    entity_id: entityId,
    payload,
  });
  if (error) throw error;
}

async function claimJob(workerId: string, leaseSeconds: number) {
  const { data: policy, error: policyError } = await supabase
    .from("agent_policies")
    .select("enabled,mode")
    .eq("scope", "editorial")
    .single();
  if (policyError) throw policyError;
  if (!policy.enabled || policy.mode === "disabled") return null;

  const now = new Date();
  const { data: candidates, error } = await supabase
    .from("agent_jobs")
    .select("*")
    .or(`status.eq.queued,and(status.eq.claimed,lease_expires_at.lt.${now.toISOString()})`)
    .lt("attempts", 3)
    .order("priority", { ascending: false })
    .order("created_at", { ascending: true })
    .limit(5);
  if (error) throw error;

  for (const candidate of candidates ?? []) {
    const leaseExpiresAt = new Date(Date.now() + leaseSeconds * 1000).toISOString();
    const { data: claimed, error: claimError } = await supabase
      .from("agent_jobs")
      .update({
        status: "claimed",
        claimed_by: workerId,
        lease_expires_at: leaseExpiresAt,
        attempts: Number(candidate.attempts ?? 0) + 1,
        started_at: candidate.started_at ?? now.toISOString(),
      })
      .eq("id", candidate.id)
      .eq("status", candidate.status)
      .select("*")
      .maybeSingle();
    if (claimError) throw claimError;
    if (claimed) {
      await audit("agent_job.claimed", "agent_job", claimed.id, {
        job_type: claimed.job_type,
        worker_id: workerId,
      });
      return claimed;
    }
  }
  return null;
}

async function saveArticleDraft(job: Record<string, unknown>, output: Record<string, unknown>) {
  const title = stringOrNull(output.title, 180);
  const bodyMarkdown = stringOrNull(output.body_markdown, 100000);
  const slug = cleanSlug(output.slug || title);
  if (!title || !bodyMarkdown || !slug) {
    throw new Error("Article output requires title, slug and body_markdown.");
  }

  const post = {
    slug,
    title,
    kicker: stringOrNull(output.kicker, 120),
    excerpt: stringOrNull(output.excerpt, 600),
    body_markdown: bodyMarkdown,
    category_slug: stringOrNull(output.category_slug, 100),
    status: "draft",
    published_at: null,
    seo_title: stringOrNull(output.seo_title, 180),
    meta_description: stringOrNull(output.meta_description, 320),
    canonical_url: `https://aeoexpert.uk/insights/${slug}/`,
    author_name: "AEO Expert",
    evidence_refs: evidenceRefs(output.evidence_refs),
  };

  let query = supabase.from("insights_posts");
  const targetPostId = stringOrNull(job.target_post_id, 100);
  const result = targetPostId
    ? await query.update(post).eq("id", targetPostId).select("*").single()
    : await query.upsert(post, { onConflict: "slug" }).select("*").single();
  if (result.error) throw result.error;

  await audit("article.draft.saved", "insights_post", result.data.id, {
    job_id: String(job.id),
    evidence_count: post.evidence_refs.length,
  });
  return result.data;
}

async function createPublishRequest(postId: string, jobId: string | null, reason: string | null) {
  const { data: policy, error: policyError } = await supabase
    .from("agent_policies")
    .select("*")
    .eq("scope", "editorial")
    .single();
  if (policyError) throw policyError;
  if (!policy.enabled || policy.mode === "disabled" || policy.mode === "draft") {
    throw new Error("Editorial authority does not currently allow publication requests.");
  }

  const autoPublish = policy.mode === "publish"
    && policy.expires_at
    && new Date(policy.expires_at).getTime() > Date.now();
  const idempotencyKey = `post:${postId}:job:${jobId ?? "manual"}`;
  const payload = {
    post_id: postId,
    status: autoPublish ? "approved" : "requested",
    requested_by_actor: "hermes",
    request_reason: reason,
    approved_at: autoPublish ? new Date().toISOString() : null,
    override_used: Boolean(autoPublish),
    idempotency_key: idempotencyKey,
  };
  const { data, error } = await supabase
    .from("publish_requests")
    .upsert(payload, { onConflict: "idempotency_key" })
    .select("*")
    .single();
  if (error) throw error;
  await supabase.from("insights_posts").update({ status: "review" }).eq("id", postId);
  await audit(
    autoPublish ? "publish_request.override_approved" : "publish_request.created_by_hermes",
    "publish_request",
    data.id,
    { post_id: postId, job_id: jobId, override_used: Boolean(autoPublish) },
  );
  return data;
}

async function completeJob(jobId: string, workerId: string, output: Record<string, unknown>) {
  const { data: job, error: jobError } = await supabase
    .from("agent_jobs")
    .select("*")
    .eq("id", jobId)
    .eq("claimed_by", workerId)
    .in("status", ["claimed", "running"])
    .single();
  if (jobError) throw jobError;

  let post = null;
  let publishRequest = null;
  if (job.job_type === "article_draft") {
    post = await saveArticleDraft(job, output);
    if (output.request_publish === true) {
      publishRequest = await createPublishRequest(
        post.id,
        job.id,
        stringOrNull(output.publish_reason, 1000),
      );
    }
  }

  const { data, error } = await supabase
    .from("agent_jobs")
    .update({
      status: "completed",
      output,
      completed_at: new Date().toISOString(),
      lease_expires_at: null,
    })
    .eq("id", jobId)
    .eq("claimed_by", workerId)
    .select("*")
    .single();
  if (error) throw error;
  await audit("agent_job.completed", "agent_job", jobId, { job_type: job.job_type });
  return { job: data, post, publish_request: publishRequest };
}

async function claimRelease(workerId: string, leaseSeconds: number) {
  const { data: candidates, error } = await supabase
    .from("publish_requests")
    .select("*, post:insights_posts(*)")
    .eq("status", "approved")
    .order("created_at", { ascending: true })
    .limit(5);
  if (error) throw error;
  for (const candidate of candidates ?? []) {
    const { data, error: claimError } = await supabase
      .from("publish_requests")
      .update({
        status: "claimed",
        claimed_by: workerId,
        lease_expires_at: new Date(Date.now() + leaseSeconds * 1000).toISOString(),
      })
      .eq("id", candidate.id)
      .eq("status", "approved")
      .select("*")
      .maybeSingle();
    if (claimError) throw claimError;
    if (data) {
      await audit("publish_request.claimed", "publish_request", data.id, { worker_id: workerId });
      return { ...data, post: candidate.post };
    }
  }
  return null;
}

Deno.serve(async (request) => {
  if (request.method !== "POST") return reply(405, { error: "POST required." });
  if (!isBridgeRequest(request)) return reply(401, { error: "Bridge authentication failed." });

  try {
    const body = await request.json() as Record<string, unknown>;
    const action = stringOrNull(body.action, 80);
    const workerId = stringOrNull(body.worker_id, 120) ?? "aeoexpert-local";
    const leaseSeconds = Math.min(Math.max(Number(body.lease_seconds ?? 300), 60), 1800);

    if (action === "claim-job") {
      return reply(200, { job: await claimJob(workerId, leaseSeconds) as Json });
    }

    if (action === "heartbeat-job") {
      const jobId = stringOrNull(body.job_id, 100);
      if (!jobId) return reply(400, { error: "job_id is required." });
      const { data, error } = await supabase
        .from("agent_jobs")
        .update({
          status: "running",
          lease_expires_at: new Date(Date.now() + leaseSeconds * 1000).toISOString(),
        })
        .eq("id", jobId)
        .eq("claimed_by", workerId)
        .select("id,status,lease_expires_at")
        .single();
      if (error) throw error;
      return reply(200, { job: data as Json });
    }

    if (action === "complete-job") {
      const jobId = stringOrNull(body.job_id, 100);
      if (!jobId || !body.output || typeof body.output !== "object" || Array.isArray(body.output)) {
        return reply(400, { error: "job_id and an output object are required." });
      }
      const result = await completeJob(jobId, workerId, body.output as Record<string, unknown>);
      return reply(200, result as unknown as Record<string, Json>);
    }

    if (action === "fail-job") {
      const jobId = stringOrNull(body.job_id, 100);
      if (!jobId) return reply(400, { error: "job_id is required." });
      const { data, error } = await supabase
        .from("agent_jobs")
        .update({
          status: "failed",
          error_message: stringOrNull(body.error, 2000) ?? "Bridge job failed.",
          completed_at: new Date().toISOString(),
          lease_expires_at: null,
        })
        .eq("id", jobId)
        .eq("claimed_by", workerId)
        .select("id,status")
        .single();
      if (error) throw error;
      await audit("agent_job.failed", "agent_job", jobId, {});
      return reply(200, { job: data as Json });
    }

    if (action === "request-publish") {
      const postId = stringOrNull(body.post_id, 100);
      if (!postId) return reply(400, { error: "post_id is required." });
      const requestRow = await createPublishRequest(
        postId,
        stringOrNull(body.job_id, 100),
        stringOrNull(body.reason, 1000),
      );
      return reply(200, { publish_request: requestRow as Json });
    }

    if (action === "claim-release") {
      return reply(200, { release: await claimRelease(workerId, leaseSeconds) as Json });
    }

    if (action === "complete-release") {
      const requestId = stringOrNull(body.request_id, 100);
      const postId = stringOrNull(body.post_id, 100);
      if (!requestId || !postId) return reply(400, { error: "request_id and post_id are required." });
      const now = new Date().toISOString();
      const deployed = body.deployed === true;
      const { data: release, error: releaseError } = await supabase
        .from("publish_requests")
        .update({
          status: deployed ? "published" : "rendered",
          rendered_files: Array.isArray(body.rendered_files) ? body.rendered_files : [],
          release_result: body.release_result && typeof body.release_result === "object" ? body.release_result : {},
          completed_at: now,
          lease_expires_at: null,
        })
        .eq("id", requestId)
        .eq("claimed_by", workerId)
        .select("*")
        .single();
      if (releaseError) throw releaseError;
      const { error: postError } = await supabase.from("insights_posts").update(
        deployed
          ? { status: "published", published_at: now }
          : { status: "review", published_at: null },
      ).eq("id", postId);
      if (postError) throw postError;
      await audit(deployed ? "publish_request.published" : "publish_request.rendered", "publish_request", requestId, {
        post_id: postId,
        deployed,
        rendered_files: Array.isArray(body.rendered_files) ? body.rendered_files : [],
      });
      return reply(200, { release: release as Json });
    }

    if (action === "fail-release") {
      const requestId = stringOrNull(body.request_id, 100);
      if (!requestId) return reply(400, { error: "request_id is required." });
      const { data, error } = await supabase
        .from("publish_requests")
        .update({
          status: "failed",
          error_message: stringOrNull(body.error, 2000) ?? "Static release failed.",
          completed_at: new Date().toISOString(),
          lease_expires_at: null,
        })
        .eq("id", requestId)
        .eq("claimed_by", workerId)
        .select("id,status")
        .single();
      if (error) throw error;
      await audit("publish_request.failed", "publish_request", requestId, {});
      return reply(200, { release: data as Json });
    }

    if (action === "visibility-snapshot") {
      const snapshot = body.snapshot;
      if (!snapshot || typeof snapshot !== "object" || Array.isArray(snapshot)) {
        return reply(400, { error: "snapshot object is required." });
      }
      const { data, error } = await supabase
        .from("visibility_snapshots")
        .insert(snapshot)
        .select("*")
        .single();
      if (error) throw error;
      await audit("visibility.snapshot.saved", "visibility_snapshot", data.id, {
        source: data.source,
        is_public: data.is_public,
      });
      return reply(200, { snapshot: data as Json });
    }

    if (action === "purge-expired") {
      const { data, error } = await supabase.rpc("purge_expired_agent_jobs");
      if (error) throw error;
      await audit("agent_jobs.expired_purged", "agent_job", null, { deleted: Number(data ?? 0) });
      return reply(200, { deleted: Number(data ?? 0) });
    }

    return reply(400, { error: "Unknown bridge action." });
  } catch (error) {
    const message = error instanceof Error ? error.message : "Agent control request failed.";
    return reply(500, { error: message.slice(0, 2000) });
  }
});

// SPDX-FileCopyrightText: 2026 irot
// SPDX-License-Identifier: Apache-2.0
/* Placerule 0.1 reader in JavaScript, written from SPEC.md sections 4.1, 5 and 6 only.
 * No dependencies. Runs in Node (>= 18) and, with a SHA-256 function passed in, in browsers.
 *
 * Scope: hash, validity window, expected hash, decisions. It does NOT validate documents
 * (that is SPEC 7: use `placerule validate` or the JSON Schema plus the semantic rules) and
 * expects documents that passed validation.
 */
const PlaceruleReader = (() => {
  const DAYS = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"]; // index = JS getDay()
  const RECORDING = ["record_video", "record_audio"];
  const RANK = { deny: 0, require: 1, allow: 2 };

  // --- SPEC 6: canonical form (JCS) and hash --------------------------------------------
  function canonical(value) {
    if (value === null || typeof value === "boolean") return String(value);
    if (typeof value === "number") {
      if (!Number.isFinite(value)) throw new Error("non-finite number cannot be canonicalized");
      return JSON.stringify(value); // ECMAScript number serialisation = JCS
    }
    if (typeof value === "string") return JSON.stringify(value);
    if (Array.isArray(value)) return "[" + value.map(canonical).join(",") + "]";
    const keys = Object.keys(value).sort(); // default sort = UTF-16 code units, as JCS requires
    return "{" + keys.map((k) => JSON.stringify(k) + ":" + canonical(value[k])).join(",") + "}";
  }

  function unsigned(doc) {
    const out = {};
    for (const k of Object.keys(doc)) if (k !== "signature") out[k] = doc[k];
    return out;
  }

  function docHash(doc, sha256hex) {
    return "sha256:" + sha256hex(canonical(unsigned(doc)));
  }

  // --- local time in the place's time zone ----------------------------------------------
  function localClock(date, timeZone) {
    const parts = {};
    for (const p of new Intl.DateTimeFormat("en-US", {
      timeZone, hour12: false, weekday: "short", hour: "2-digit", minute: "2-digit", second: "2-digit",
    }).formatToParts(date)) parts[p.type] = p.value;
    const hour = parseInt(parts.hour, 10) % 24; // some engines print 24 at midnight
    const day = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(parts.weekday);
    return { minutes: hour * 60 + parseInt(parts.minute, 10) + parseInt(parts.second, 10) / 60, day };
  }

  const toMinutes = (hhmm) => parseInt(hhmm.slice(0, 2), 10) * 60 + parseInt(hhmm.slice(3, 5), 10);

  function inWindow(tw, clock) {
    const start = toMinutes(tw.from), end = toMinutes(tw.to);
    const dayOk = (d) => !tw.days || tw.days.includes(DAYS[(d + 7) % 7]);
    if (start < end) return clock.minutes >= start && clock.minutes < end && dayOk(clock.day);
    // the window crosses midnight; `days` names the day on which it starts
    return (clock.minutes >= start && dayOk(clock.day)) || (clock.minutes < end && dayOk(clock.day - 1));
  }

  // --- SPEC 4.1: conditions, "unknown is cautious" --------------------------------------
  function conditionState(cond, q, clock) {
    if (!cond) return "true";
    const states = [];
    if (cond.time) states.push(inWindow(cond.time, clock) ? "true" : "false");
    const reported = q.presence; // null/undefined = unknown, [] = nobody
    const anyOf = (list) => reported.length > 0 && (list.includes("people") || reported.some((p) => list.includes(p)));
    if (cond.when_present) states.push(reported == null ? "unknown" : anyOf(cond.when_present) ? "true" : "false");
    if (cond.when_absent) states.push(reported == null ? "unknown" : anyOf(cond.when_absent) ? "false" : "true");
    if (cond.mode) states.push(q.mode == null ? "unknown" : cond.mode.includes(q.mode) ? "true" : "false");
    if (states.includes("false")) return "false";
    return states.includes("unknown") ? "unknown" : "true";
  }

  const applies = (effect, state) => (effect === "allow" ? state === "true" : state !== "false");
  const taskMatches = (pattern, task) => (pattern.endsWith("*") ? task.startsWith(pattern.slice(0, -1)) : task === pattern);
  const entryOf = (e) => (typeof e === "string" ? { pattern: e } : e);

  function zoneScore(sel, zone) {
    if (sel === "*") return 0;
    if (!zone) return null;
    if (typeof sel === "object") return sel.zone_type === zone.zone_type ? 1 : null;
    return sel === zone.zone_id ? 2 : null;
  }

  function agentScore(rule, q) {
    if (rule.agent === "*") return 0;
    if (rule.agent !== q.agent) return null;
    const f = rule.agent_filter;
    if (!f) return 1;
    if (("manufacturer" in f && f.manufacturer !== q.manufacturer) || ("model" in f && f.model !== q.model)) return null;
    return 2;
  }

  function mergeRequirements(list) {
    const out = {};
    for (const r of list) {
      for (const k of ["escort", "announce"]) if (r[k]) out[k] = true;
      for (const k of ["speed_max_mps", "max_duration_min"]) if (k in r) out[k] = k in out ? Math.min(out[k], r[k]) : r[k];
      if ("notify" in r) {
        out.notify = out.notify || [];
        if (!out.notify.includes(r.notify)) out.notify.push(r.notify);
      }
    }
    if (out.notify) out.notify.sort();
    return out;
  }

  function decide(doc, zone, q, clock) {
    if (q.task && zone) {
      for (const e of (zone.forbidden_task_types || []).map(entryOf)) {
        if (taskMatches(e.pattern, q.task) && applies("deny", conditionState(e.condition, q, clock))) {
          return { effect: "deny", rule_id: null, reason: "task_forbidden" };
        }
      }
      const allowed = (zone.allowed_task_types || []).map(entryOf);
      if (allowed.length && !allowed.some((e) => taskMatches(e.pattern, q.task) && applies("allow", conditionState(e.condition, q, clock)))) {
        return { effect: "deny", rule_id: null, reason: "task_not_allowed" };
      }
    }
    const candidates = [];
    for (const rule of doc.rules) {
      const actions = Array.isArray(rule.action) ? rule.action : [rule.action];
      if (!actions.includes(q.action)) continue;
      const zs = zoneScore(rule.zone, zone);
      const as = agentScore(rule, q);
      if (zs === null || as === null) continue;
      if (!applies(rule.effect, conditionState(rule.condition, q, clock))) continue;
      candidates.push({ rule, score: 3 * zs + as });
    }
    const absolute = candidates.find((c) => c.rule.absolute);
    if (absolute) return { effect: "deny", rule_id: absolute.rule.rule_id, reason: "absolute_rule" };
    if (!candidates.length) return { effect: doc.defaults[q.action], rule_id: null, reason: "default" };
    const top = Math.max(...candidates.map((c) => c.score));
    const best = candidates.filter((c) => c.score === top).map((c) => c.rule);
    const effect = best.map((r) => r.effect).sort((a, b) => RANK[a] - RANK[b])[0];
    const winners = best.filter((r) => r.effect === effect);
    const out = { effect, rule_id: winners[0].rule_id, reason: "rule" };
    if (effect === "require") out.requirements = mergeRequirements(winners.map((r) => r.requirement));
    return out;
  }

  // --- the reader --------------------------------------------------------------------------
  /* doc: a validated Placerule or null; options: {sha256hex, expectedHash} */
  function reader(doc, options) {
    let problem = null, ref = null;
    if (doc == null) problem = "not_found";
    else {
      ref = { id: doc.id, revision: doc.revision, hash: docHash(doc, options.sha256hex) };
      if (options.expectedHash && options.expectedHash !== ref.hash) problem = "hash_mismatch";
    }
    const zones = new Map(problem ? [] : doc.zones.map((z) => [z.zone_id, z]));

    function fallback(q, reason) {
      const out = { effect: RECORDING.includes(q.action) ? "deny" : "unregulated", rule_id: null, reason, source: "fallback" };
      return out;
    }

    function ask(q) {
      if (problem) return fallback(q, "no_valid_placerule");
      const at = new Date(q.at);
      if (at < new Date(doc.valid_from) || (doc.valid_until && at >= new Date(doc.valid_until))) {
        return fallback(q, "outside_validity");
      }
      const clock = localClock(at, doc.place.timezone);
      const zone = zones.get(q.zone) || null;
      const finish = (r) => ({ ...r, source: "placerule" });
      if (q.action !== "traverse") return finish(decide(doc, zone, q, clock));
      // passing through a zone means being in it (SPEC 4.1 point 8)
      const enter = decide(doc, zone, { ...q, action: "enter" }, clock);
      if (enter.reason === "absolute_rule") return finish(enter);
      const result = decide(doc, zone, q, clock);
      if (result.reason === "default" && enter.effect === "deny") {
        return finish({ effect: "deny", rule_id: enter.rule_id, reason: "enter_denied" });
      }
      return finish(result);
    }

    return { ask, problem, ref };
  }

  return { canonical, docHash, reader };
})();

if (typeof module !== "undefined" && module.exports) module.exports = PlaceruleReader;

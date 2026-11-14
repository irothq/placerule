// SPDX-FileCopyrightText: 2026 irot
// SPDX-License-Identifier: Apache-2.0
/* Placerule Light demo: plain sentences (de, en, es) -> Placerule rules.
 * Deterministic patterns, no AI and no network. A sentence that is not understood is returned
 * in `unparsed` with the reason; nothing is guessed. Works in the browser and in Node.
 */
const PlaceruleNL = (() => {
  const fold = (s) =>
    s.toLowerCase()
      .replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
      .normalize("NFD").replace(/[̀-ͯ]/g, "");

  const tokens = (s) => fold(s).split(/[^a-z0-9:]+/).filter(Boolean);

  const cleanId = (name) =>
    fold(name).replace(/[^a-z0-9._-]+/g, "-").replace(/^[-._]+|[-._]+$/g, "").slice(0, 64) || "zone";

  // phrase found as consecutive tokens; a one-word phrase of 5+ letters also matches as prefix
  function findPhrase(toks, phrase) {
    const p = phrase.split(" ");
    for (let i = 0; i + p.length <= toks.length; i++) {
      let ok = true;
      for (let j = 0; j < p.length; j++) {
        const t = toks[i + j];
        const exact = t === p[j];
        const prefix = p.length === 1 && p[0].length >= 5 && t.startsWith(p[0]);
        if (!exact && !prefix) { ok = false; break; }
      }
      if (ok) return i;
    }
    return -1;
  }
  const hasAny = (toks, phrases) => phrases.some((ph) => findPhrase(toks, ph) >= 0);

  const AGENTS = [
    ["cleaning_robot", ["saugroboter", "staubsauger", "sauger", "putzroboter", "wischroboter", "robot vacuum",
      "vacuum", "cleaning robot", "robot de limpieza", "robot aspirador", "aspiradora"]],
    ["transport_robot", ["transportroboter", "transport robot", "robot de transporte"]],
    ["delivery_robot", ["lieferroboter", "delivery robot", "robot de reparto"]],
    ["care_robot", ["pflegeroboter", "care robot", "robot de cuidado", "robot asistencial"]],
    ["drone", ["drohne", "drone", "dron"]],
    ["teleoperator", ["fernsteuerung", "fernbediener", "teleoperator", "remote operator", "teleoperador"]],
    ["humanoid", ["humanoid"]],
  ];

  // order matters: audio before video ("Ton aufnehmen"), doors before enter
  const ACTIONS = [
    ["record_audio", ["mikrofon", "ton", "audio", "mithoeren", "abhoeren", "microphone", "listen", "microfono", "escuchar"]],
    ["record_video", ["filmen", "gefilmt", "filmt", "kamera", "video", "fotos", "fotografieren", "film", "filming",
      "camera", "photos", "grabar", "camara", "fotografiar"]],
    ["open_door", ["tuer oeffnen", "tueren oeffnen", "open door", "open doors", "open the door", "abrir puertas",
      "abrir la puerta"]],
    ["charge", ["laden", "aufladen", "charge", "charging", "cargar", "cargarse"]],
    ["manipulate", ["anfassen", "beruehren", "bedienen", "greifen", "touch", "handle", "tocar", "manipular"]],
    ["speak", ["sprechen", "reden", "spricht", "talk", "speak", "hablar", "hable"]],
    ["enter", ["betreten", "betritt", "hinein", "ins", "in die", "enter", "go into", "entrar", "entre en"]],
  ];

  const NEGATION = ["kein", "keine", "keinen", "keiner", "keinem", "nicht", "nie", "niemals", "nichts", "verboten",
    "no", "not", "never", "cannot", "cant", "mustnt", "nothing", "ningun", "ninguna", "nunca", "jamas", "nada", "prohibido"];
  const ABSOLUTE = ["nie", "niemals", "never", "nunca", "jamas"];
  const ONLY = ["nur", "only", "solo"];
  const ALLOW = ["darf", "duerfen", "erlaubt", "may", "can", "allowed", "puede", "pueden", "permitido"];
  const SLOW = ["langsam", "slowly", "despacio"];
  const ESCORT = ["begleitung", "escort", "escorted", "acompanado"];

  const PRESENCE = [
    // [phrases, condition key, value]; removed from the sentence before looking for negations
    [["wenn niemand", "wenn keiner", "when nobody", "when no one", "cuando no hay nadie", "si no hay nadie"], "when_absent", "people"],
    [["wenn jemand", "when someone", "when somebody", "cuando hay alguien", "si hay alguien"], "when_present", "people"],
    [["wenn kinder", "kinder da", "when children", "when kids", "children are", "cuando hay ninos", "si hay ninos"], "when_present", "children"],
    [["wenn gaeste", "when guests", "cuando hay invitados"], "when_present", "guests"],
  ];
  const NIGHT = ["nachts", "at night", "por la noche", "de noche"];
  const DAYTIME = ["tagsueber", "during the day", "durante el dia"];
  const WEEKEND = ["wochenende", "weekend", "weekends", "fin de semana"];
  const WEEKDAYS = ["werktags", "wochentags", "weekdays", "entre semana", "laborables"];

  const TIME_RE = /(?:zwischen|von|between|from|entre)\s+(?:las\s+)?(\d{1,2})(?::(\d{2}))?\s*(uhr|h|am|pm)?\s+(?:und|bis|and|to|y|a)\s+(?:las\s+)?(\d{1,2})(?::(\d{2}))?\s*(uhr|h|am|pm)?/;

  function hhmm(h, m, suffix) {
    let hour = parseInt(h, 10);
    if (suffix === "pm" && hour < 12) hour += 12;
    if (suffix === "am" && hour === 12) hour = 0;
    if (hour > 24 || hour < 0) return null;
    const out = String(hour).padStart(2, "0") + ":" + (m || "00");
    return out === "24:00" ? "24:00" : (hour === 24 ? null : out);
  }

  function findTime(folded, toks) {
    const m = folded.match(TIME_RE);
    if (m) {
      const from = hhmm(m[1], m[2], m[3]);
      const to = hhmm(m[4], m[5], m[6]);
      if (from && to && from !== "24:00") return { from, to };
    }
    if (hasAny(toks, NIGHT)) return { from: "22:00", to: "07:00" };
    if (hasAny(toks, DAYTIME)) return { from: "07:00", to: "22:00" };
    return null;
  }

  function guessZoneType(name, keywords) {
    for (const [type, words] of keywords) {
      for (const t of tokens(name)) {
        if (words.some((k) => t === k || t.startsWith(k) || t.endsWith(k))) return type;
      }
    }
    return null;
  }

  function findRoom(toks, rooms) {
    const sorted = [...rooms].sort((a, b) => tokens(b.name).length - tokens(a.name).length);
    for (const room of sorted) {
      const rt = tokens(room.name);
      for (let i = 0; i + rt.length <= toks.length; i++) {
        let ok = true;
        for (let j = 0; j < rt.length; j++) {
          const t = toks[i + j];
          const last = j === rt.length - 1;
          if (!(t === rt[j] || (last && /^(s|n|en|e|es)$/.test(t.slice(rt[j].length)) && t.startsWith(rt[j])))) {
            ok = false; break;
          }
        }
        if (ok) return room;
      }
    }
    return null;
  }

  function invert(window) {
    return { from: window.to === "24:00" ? "00:00" : window.to, to: window.from };
  }

  function parseSentence(sentence, rooms, keywords) {
    const original = sentence.trim();
    let folded = fold(original);
    const condition = {};
    for (const [phrases, key, value] of PRESENCE) {
      for (const ph of phrases) {
        if (folded.includes(ph)) {
          condition[key] = [value];
          folded = folded.replace(ph, " ");
        }
      }
    }
    const toks = folded.split(/[^a-z0-9:]+/).filter(Boolean);

    let action = null;
    for (const [a, words] of ACTIONS) if (hasAny(toks, words)) { action = a; break; }
    if (!action) return { unparsed: original, reason: "no action recognised" };

    let agent = "*";
    for (const [a, words] of AGENTS) if (hasAny(toks, words)) { agent = a; break; }

    const room = findRoom(toks, rooms);
    let zone = "*";
    if (room) zone = room.zone_id;
    else {
      const t = guessZoneType(toks.join(" "), keywords);
      if (t) zone = { zone_type: t };
    }

    const time = findTime(folded, toks);
    const only = hasAny(toks, ONLY);
    const negated = hasAny(toks, NEGATION);
    let effect;
    const rule = {};
    if (only && time) {
      effect = "deny";
      condition.time = invert(time);
    } else if (only) {
      return { unparsed: original, reason: "'only' without a time window needs two rules; write them separately" };
    } else {
      if (time) condition.time = time;
      if (negated) {
        effect = "deny";
        if (hasAny(toks, ABSOLUTE)) rule.absolute = true;
      } else if (hasAny(toks, SLOW) || hasAny(toks, ESCORT)) {
        effect = "require";
        rule.requirement = {};
        if (hasAny(toks, SLOW)) rule.requirement.speed_max_mps = 0.3;
        if (hasAny(toks, ESCORT)) rule.requirement.escort = true;
      } else if (hasAny(toks, ALLOW)) {
        effect = "allow";
      } else {
        return { unparsed: original, reason: "neither allowed nor forbidden" };
      }
    }
    if (condition.time) {
      if (hasAny(toks, WEEKEND)) condition.time.days = ["sat", "sun"];
      else if (hasAny(toks, WEEKDAYS)) condition.time.days = ["mon", "tue", "wed", "thu", "fri"];
    }
    const out = { agent, zone, action, effect };
    if (rule.absolute) out.absolute = true;
    if (Object.keys(condition).length) out.condition = condition;
    if (rule.requirement) out.requirement = rule.requirement;
    return { rule: out };
  }

  const DEFAULTS = {
    enter: "allow", traverse: "allow", stop: "allow", manipulate: "deny", record_video: "deny",
    record_audio: "deny", speak: "allow", charge: "deny", use_lift: "deny", open_door: "deny",
  };

  /* input: {place_name, contact, language, timezone, valid_from, rooms: [{name, zone_type?, polygon}], sentences: [..]} */
  function buildDocument(input, keywords) {
    const rooms = input.rooms.map((r) => ({
      ...r,
      zone_id: cleanId(r.name),
      zone_type: r.zone_type || guessZoneType(r.name, keywords) || "room",
    }));
    const rules = [];
    const unparsed = [];
    for (const s of input.sentences.filter((x) => x.trim())) {
      const res = parseSentence(s, rooms, keywords);
      if (res.rule) {
        rules.push({ rule_id: String(rules.length + 1), ...res.rule, label: { [input.language]: s.trim() } });
      } else {
        unparsed.push({ sentence: res.unparsed, reason: res.reason });
      }
    }
    const doc = {
      "@context": "https://irot.com/ns/placerule/0.1/context.jsonld",
      type: "Placerule",
      placerule_version: "0.1",
      id: "urn:placerule:home:" + cleanId(input.place_name),
      revision: 1,
      profile: "light",
      language: input.language,
      valid_from: input.valid_from,
      publisher: { role: input.role || "resident", contact: input.contact },
      place: { name: input.place_name, kind: "home", timezone: input.timezone },
      map: { kind: "plan", ref: input.map_ref || "sketch drawn in the Placerule Light demo", unit: "m" },
      zones: rooms.map((r) => {
        const z = { zone_id: r.zone_id, zone_type: r.zone_type, label: { [input.language]: r.name }, polygon: r.polygon };
        return z;
      }),
      rules,
      defaults: { ...DEFAULTS },
      responsible: { role: input.role || "resident", contact: input.contact },
    };
    return { doc, unparsed, too_many_rules: rules.length > 10 };
  }

  return { fold, tokens, cleanId, guessZoneType, parseSentence, buildDocument };
})();

if (typeof module !== "undefined" && module.exports) module.exports = PlaceruleNL;

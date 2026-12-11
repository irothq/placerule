// SPDX-FileCopyrightText: 2026 irot
// SPDX-License-Identifier: Apache-2.0
/* The door page of a Placerule: what a person sees after scanning the QR code at the door.
 * Everything here is plain data -> text. The document is untrusted input: it only ever reaches the page
 * through textContent and setAttribute with fixed names, never as markup. Needs PlaceruleReader.
 * Logic (functions) is tested in Node; mount() builds the DOM and is looked at in a browser.
 */
const PlaceruleDoor = (() => {
  const LANGS = ["en", "de", "es", "fr"];
  const ACTION_COLUMNS = ["enter", "traverse", "stop", "manipulate", "record_video", "record_audio", "speak", "charge", "use_lift", "open_door"];

  // --- texts ---------------------------------------------------------------------------------
  const T = {
    en: {
      title: "Rules of this place for robots and machines",
      lead: "Whoever runs this place has written down what machines may do here. Any robot can read the same document.",
      integrity: "Is this page genuine?", now: "What may a machine do here?", matrix: "Zone by zone", map: "Plan",
      rules: "The rules in words", about: "About this page",
      match: "The document on this page has exactly the hash printed on the label you scanned.",
      mismatch: "The hash on the label does NOT match this page. Do not rely on it.",
      nohash: "Opened without the label's hash (no QR scan). Compare the hash below with the label if it matters.",
      robotsSame: "The file that robots read (placerule.json) has the same hash.",
      robotsDiff: "The file that robots read (placerule.json) is DIFFERENT from this page.",
      robotsUnchecked: "The file robots read could not be compared (page opened from a file or offline).",
      hash: "Hash", revision: "Revision", validity: "Valid", from: "from", until: "until", open: "open end",
      validNow: "Valid now.", notYet: "Not valid yet.", expired: "No longer valid.",
      publisher: "Published by", responsible: "Questions and problems", place: "Place", signedBy: "Signature",
      signed: "Signed (Ed25519).", unsigned: "Not signed.",
      machine: "Machine", date: "Date", time: "Time", people: "Who is present", mode: "Mode", level: "Floor",
      unknown: "Not known (cautious)", nobody: "Nobody", allLevels: "All floors",
      zoneCol: "Zone", legendTitle: "Entering this zone", placeTime: "Date and time are in the place's time zone",
      allowed: "Allowed", denied: "Not allowed", conditions: "Only with conditions", unregulated: "Not regulated here",
      who: "Who", what: "What", where: "Where", effect: "Rule", when: "When",
      everyone: "All machines", everywhere: "everywhere", everyZone: "every {type}", always: "always",
      absolute: "never, without exception", escort: "escorted", announce: "announce itself", maxSpeed: "at most {v} m/s",
      maxDuration: "at most {v} min", notify: "notify {v}", maker: "maker {v}", model: "model {v}",
      onlyWhenPresent: "while {v} present", onlyWhenAbsent: "while {v} absent", inMode: "in mode {v}", between: "{a}–{b}",
      reason: "Why", rule: "rule", reasons: { rule: "rule", default: "default of this place", absolute_rule: "absolute rule",
        enter_denied: "entering is not allowed", task_forbidden: "task forbidden", task_not_allowed: "task not listed",
        no_valid_placerule: "no valid document", outside_validity: "outside the validity period" },
      law: "Placerule states what the person in charge of this place wants. It does not cite or replace the law and does not certify anything.",
      code: "Specification and code", noscript: "This page needs JavaScript to show the rules. The machine-readable document is placerule.json.",
      requires: "requires", details: "Details", close: "Close",
    },
    de: {
      title: "Regeln dieses Ortes für Roboter und Maschinen",
      lead: "Wer diesen Ort betreibt, hat aufgeschrieben, was Maschinen hier dürfen. Jeder Roboter kann dasselbe Dokument lesen.",
      integrity: "Ist diese Seite echt?", now: "Was darf eine Maschine hier?", matrix: "Zone für Zone", map: "Plan",
      rules: "Die Regeln in Worten", about: "Über diese Seite",
      match: "Das Dokument auf dieser Seite hat genau den Hash, der auf dem gescannten Schild steht.",
      mismatch: "Der Hash auf dem Schild passt NICHT zu dieser Seite. Nicht darauf verlassen.",
      nohash: "Ohne den Hash des Schilds geöffnet (kein QR-Scan). Vergleichen Sie den Hash unten mit dem Schild, wenn es darauf ankommt.",
      robotsSame: "Die Datei, die Roboter lesen (placerule.json), hat denselben Hash.",
      robotsDiff: "Die Datei, die Roboter lesen (placerule.json), ist ANDERS als diese Seite.",
      robotsUnchecked: "Die Datei der Roboter ließ sich nicht vergleichen (Seite aus Datei oder offline geöffnet).",
      hash: "Hash", revision: "Fassung", validity: "Gültig", from: "ab", until: "bis", open: "ohne Ende",
      validNow: "Jetzt gültig.", notYet: "Noch nicht gültig.", expired: "Nicht mehr gültig.",
      publisher: "Herausgegeben von", responsible: "Fragen und Probleme", place: "Ort", signedBy: "Signatur",
      signed: "Signiert (Ed25519).", unsigned: "Nicht signiert.",
      machine: "Maschine", date: "Datum", time: "Uhrzeit", people: "Wer ist anwesend", mode: "Betriebsart", level: "Etage",
      unknown: "Unbekannt (vorsichtig)", nobody: "Niemand", allLevels: "Alle Etagen",
      zoneCol: "Zone", legendTitle: "Diese Zone betreten", placeTime: "Datum und Uhrzeit gelten in der Zeitzone des Ortes",
      allowed: "Erlaubt", denied: "Nicht erlaubt", conditions: "Nur mit Auflagen", unregulated: "Hier nicht geregelt",
      who: "Wer", what: "Was", where: "Wo", effect: "Regel", when: "Wann",
      everyone: "Alle Maschinen", everywhere: "überall", everyZone: "jede Zone vom Typ {type}", always: "immer",
      absolute: "nie, ohne Ausnahme", escort: "in Begleitung", announce: "sich ankündigen", maxSpeed: "höchstens {v} m/s",
      maxDuration: "höchstens {v} min", notify: "{v} benachrichtigen", maker: "Hersteller {v}", model: "Modell {v}",
      onlyWhenPresent: "solange {v} anwesend", onlyWhenAbsent: "solange {v} nicht anwesend", inMode: "in der Betriebsart {v}", between: "{a}–{b} Uhr",
      reason: "Warum", rule: "Regel", reasons: { rule: "Regel", default: "Voreinstellung dieses Ortes", absolute_rule: "absolute Regel",
        enter_denied: "Betreten ist nicht erlaubt", task_forbidden: "Aufgabe verboten", task_not_allowed: "Aufgabe nicht aufgeführt",
        no_valid_placerule: "kein gültiges Dokument", outside_validity: "außerhalb der Gültigkeit" },
      law: "Placerule hält fest, was die verantwortliche Person dieses Ortes will. Es zitiert oder ersetzt kein Recht und bescheinigt nichts.",
      code: "Spezifikation und Code", noscript: "Diese Seite braucht JavaScript, um die Regeln zu zeigen. Das maschinenlesbare Dokument ist placerule.json.",
      requires: "verlangt", details: "Einzelheiten", close: "Schließen",
    },
    es: {
      title: "Reglas de este lugar para robots y máquinas",
      lead: "Quien está a cargo de este lugar ha escrito lo que las máquinas pueden hacer aquí. Cualquier robot puede leer el mismo documento.",
      integrity: "¿Es auténtica esta página?", now: "¿Qué puede hacer una máquina aquí?", matrix: "Zona por zona", map: "Plano",
      rules: "Las reglas con palabras", about: "Sobre esta página",
      match: "El documento de esta página tiene exactamente el hash impreso en la etiqueta que escaneó.",
      mismatch: "El hash de la etiqueta NO coincide con esta página. No se fíe de ella.",
      nohash: "Abierta sin el hash de la etiqueta (sin escanear el QR). Compare el hash de abajo con la etiqueta si le importa.",
      robotsSame: "El archivo que leen los robots (placerule.json) tiene el mismo hash.",
      robotsDiff: "El archivo que leen los robots (placerule.json) es DISTINTO de esta página.",
      robotsUnchecked: "No se pudo comparar el archivo de los robots (página abierta desde un archivo o sin conexión).",
      hash: "Hash", revision: "Revisión", validity: "Vigencia", from: "desde", until: "hasta", open: "sin fin",
      validNow: "Vigente ahora.", notYet: "Aún no vigente.", expired: "Ya no vigente.",
      publisher: "Publicado por", responsible: "Preguntas y problemas", place: "Lugar", signedBy: "Firma",
      signed: "Firmado (Ed25519).", unsigned: "Sin firmar.",
      machine: "Máquina", date: "Fecha", time: "Hora", people: "Quién está presente", mode: "Modo", level: "Planta",
      unknown: "No se sabe (con cautela)", nobody: "Nadie", allLevels: "Todas las plantas",
      zoneCol: "Zona", legendTitle: "Entrar en esta zona", placeTime: "La fecha y la hora son las de la zona horaria del lugar",
      allowed: "Permitido", denied: "No permitido", conditions: "Solo con condiciones", unregulated: "Aquí no está regulado",
      who: "Quién", what: "Qué", where: "Dónde", effect: "Regla", when: "Cuándo",
      everyone: "Todas las máquinas", everywhere: "en todas partes", everyZone: "cada {type}", always: "siempre",
      absolute: "nunca, sin excepción", escort: "acompañado", announce: "anunciarse", maxSpeed: "como máximo {v} m/s",
      maxDuration: "como máximo {v} min", notify: "avisar a {v}", maker: "fabricante {v}", model: "modelo {v}",
      onlyWhenPresent: "mientras haya {v}", onlyWhenAbsent: "mientras no haya {v}", inMode: "en modo {v}", between: "de {a} a {b}",
      reason: "Por qué", rule: "regla", reasons: { rule: "regla", default: "valor por defecto de este lugar", absolute_rule: "regla absoluta",
        enter_denied: "no se permite entrar", task_forbidden: "tarea prohibida", task_not_allowed: "tarea no incluida",
        no_valid_placerule: "no hay documento válido", outside_validity: "fuera de la vigencia" },
      law: "Placerule recoge lo que quiere la persona a cargo de este lugar. No cita ni sustituye la ley y no certifica nada.",
      code: "Especificación y código", noscript: "Esta página necesita JavaScript para mostrar las reglas. El documento legible por máquinas es placerule.json.",
      requires: "exige", details: "Detalles", close: "Cerrar",
    },
    fr: {
      title: "Règles de ce lieu pour les robots et les machines",
      lead: "La personne responsable de ce lieu a écrit ce que les machines peuvent y faire. Tout robot peut lire le même document.",
      integrity: "Cette page est-elle authentique ?", now: "Que peut faire une machine ici ?", matrix: "Zone par zone", map: "Plan",
      rules: "Les règles en mots", about: "À propos de cette page",
      match: "Le document de cette page a exactement le hash imprimé sur l’étiquette que vous avez scannée.",
      mismatch: "Le hash de l’étiquette ne correspond PAS à cette page. Ne vous y fiez pas.",
      nohash: "Ouverte sans le hash de l’étiquette (pas de scan du QR). Comparez le hash ci-dessous avec l’étiquette si cela compte.",
      robotsSame: "Le fichier que lisent les robots (placerule.json) a le même hash.",
      robotsDiff: "Le fichier que lisent les robots (placerule.json) est DIFFÉRENT de cette page.",
      robotsUnchecked: "Le fichier des robots n’a pas pu être comparé (page ouverte depuis un fichier ou hors ligne).",
      hash: "Hash", revision: "Révision", validity: "Validité", from: "du", until: "au", open: "sans fin",
      validNow: "Valide actuellement.", notYet: "Pas encore valide.", expired: "Plus valide.",
      publisher: "Publié par", responsible: "Questions et problèmes", place: "Lieu", signedBy: "Signature",
      signed: "Signé (Ed25519).", unsigned: "Non signé.",
      machine: "Machine", date: "Date", time: "Heure", people: "Qui est présent", mode: "Mode", level: "Étage",
      unknown: "Inconnu (par prudence)", nobody: "Personne", allLevels: "Tous les étages",
      zoneCol: "Zone", legendTitle: "Entrer dans cette zone", placeTime: "La date et l’heure sont celles du fuseau horaire du lieu",
      allowed: "Autorisé", denied: "Interdit", conditions: "Seulement sous conditions", unregulated: "Non réglementé ici",
      who: "Qui", what: "Quoi", where: "Où", effect: "Règle", when: "Quand",
      everyone: "Toutes les machines", everywhere: "partout", everyZone: "chaque {type}", always: "toujours",
      absolute: "jamais, sans exception", escort: "accompagné", announce: "s’annoncer", maxSpeed: "au plus {v} m/s",
      maxDuration: "au plus {v} min", notify: "prévenir {v}", maker: "fabricant {v}", model: "modèle {v}",
      onlyWhenPresent: "tant que {v} présent", onlyWhenAbsent: "tant que {v} absent", inMode: "en mode {v}", between: "de {a} à {b}",
      reason: "Pourquoi", rule: "règle", reasons: { rule: "règle", default: "valeur par défaut de ce lieu", absolute_rule: "règle absolue",
        enter_denied: "l’entrée est interdite", task_forbidden: "tâche interdite", task_not_allowed: "tâche non listée",
        no_valid_placerule: "aucun document valide", outside_validity: "hors de la période de validité" },
      law: "Placerule consigne ce que veut la personne responsable de ce lieu. Il ne cite ni ne remplace la loi et ne certifie rien.",
      code: "Spécification et code", noscript: "Cette page a besoin de JavaScript pour afficher les règles. Le document lisible par machine est placerule.json.",
      requires: "exige", details: "Détails", close: "Fermer",
    },
  };

  const WORDS = {
    en: {
      agent: { "*": "All machines", cleaning_robot: "Cleaning robots", transport_robot: "Transport robots", delivery_robot: "Delivery robots",
        care_robot: "Care robots", drone: "Drones", teleoperator: "Teleoperated machines", humanoid: "Humanoid robots", other: "Other machines" },
      action: { enter: "Enter", traverse: "Pass through", stop: "Stop", manipulate: "Touch or move things", record_video: "Record video",
        record_audio: "Record audio", speak: "Speak", charge: "Charge", use_lift: "Use the lift", open_door: "Open doors" },
      zone: { room: "room", corridor: "corridor", bathroom: "bathroom", kitchen: "kitchen", stairs: "stairs", elevator: "lift", lobby: "lobby",
        storage: "storage room", outdoor: "outdoor area", patient_room: "patient room", treatment_room: "treatment room", office: "office",
        bedroom: "bedroom", technical_room: "technical room", reception: "reception", public_sidewalk: "public footpath" },
      presence: { people: "people", children: "children", patients: "patients", guests: "guests", staff: "staff", residents: "residents" },
      mode: { normal: "normal", night: "night", guests: "guests", cleaning: "cleaning", emergency: "emergency", closed: "closed" },
      day: { mon: "Mon", tue: "Tue", wed: "Wed", thu: "Thu", fri: "Fri", sat: "Sat", sun: "Sun" },
    },
    de: {
      agent: { "*": "Alle Maschinen", cleaning_robot: "Reinigungsroboter", transport_robot: "Transportroboter", delivery_robot: "Lieferroboter",
        care_robot: "Pflegeroboter", drone: "Drohnen", teleoperator: "Ferngesteuerte Maschinen", humanoid: "Humanoide Roboter", other: "Andere Maschinen" },
      action: { enter: "Betreten", traverse: "Durchfahren", stop: "Anhalten", manipulate: "Dinge berühren oder bewegen", record_video: "Video aufnehmen",
        record_audio: "Ton aufnehmen", speak: "Sprechen", charge: "Laden", use_lift: "Aufzug benutzen", open_door: "Türen öffnen" },
      zone: { room: "Raum", corridor: "Flur", bathroom: "Bad", kitchen: "Küche", stairs: "Treppe", elevator: "Aufzug", lobby: "Eingangshalle",
        storage: "Lager", outdoor: "Außenbereich", patient_room: "Patientenzimmer", treatment_room: "Behandlungsraum", office: "Büro",
        bedroom: "Schlafzimmer", technical_room: "Technikraum", reception: "Empfang", public_sidewalk: "öffentlicher Gehweg" },
      presence: { people: "Personen", children: "Kinder", patients: "Patienten", guests: "Gäste", staff: "Personal", residents: "Bewohner" },
      mode: { normal: "Normal", night: "Nacht", guests: "Gäste", cleaning: "Reinigung", emergency: "Notfall", closed: "geschlossen" },
      day: { mon: "Mo", tue: "Di", wed: "Mi", thu: "Do", fri: "Fr", sat: "Sa", sun: "So" },
    },
    es: {
      agent: { "*": "Todas las máquinas", cleaning_robot: "Robots de limpieza", transport_robot: "Robots de transporte", delivery_robot: "Robots de reparto",
        care_robot: "Robots de cuidados", drone: "Drones", teleoperator: "Máquinas teleoperadas", humanoid: "Robots humanoides", other: "Otras máquinas" },
      action: { enter: "Entrar", traverse: "Pasar por", stop: "Detenerse", manipulate: "Tocar o mover cosas", record_video: "Grabar vídeo",
        record_audio: "Grabar audio", speak: "Hablar", charge: "Cargarse", use_lift: "Usar el ascensor", open_door: "Abrir puertas" },
      zone: { room: "sala", corridor: "pasillo", bathroom: "baño", kitchen: "cocina", stairs: "escalera", elevator: "ascensor", lobby: "vestíbulo",
        storage: "almacén", outdoor: "zona exterior", patient_room: "habitación de paciente", treatment_room: "sala de tratamiento", office: "oficina",
        bedroom: "dormitorio", technical_room: "sala técnica", reception: "recepción", public_sidewalk: "acera pública" },
      presence: { people: "personas", children: "niños", patients: "pacientes", guests: "huéspedes", staff: "personal", residents: "residentes" },
      mode: { normal: "normal", night: "noche", guests: "huéspedes", cleaning: "limpieza", emergency: "emergencia", closed: "cerrado" },
      day: { mon: "lun", tue: "mar", wed: "mié", thu: "jue", fri: "vie", sat: "sáb", sun: "dom" },
    },
    fr: {
      agent: { "*": "Toutes les machines", cleaning_robot: "Robots de nettoyage", transport_robot: "Robots de transport", delivery_robot: "Robots de livraison",
        care_robot: "Robots de soins", drone: "Drones", teleoperator: "Machines télécommandées", humanoid: "Robots humanoïdes", other: "Autres machines" },
      action: { enter: "Entrer", traverse: "Traverser", stop: "S’arrêter", manipulate: "Toucher ou déplacer des objets", record_video: "Enregistrer de la vidéo",
        record_audio: "Enregistrer du son", speak: "Parler", charge: "Se recharger", use_lift: "Prendre l’ascenseur", open_door: "Ouvrir les portes" },
      zone: { room: "pièce", corridor: "couloir", bathroom: "salle de bain", kitchen: "cuisine", stairs: "escalier", elevator: "ascenseur", lobby: "hall",
        storage: "réserve", outdoor: "espace extérieur", patient_room: "chambre de patient", treatment_room: "salle de soins", office: "bureau",
        bedroom: "chambre", technical_room: "local technique", reception: "accueil", public_sidewalk: "trottoir public" },
      presence: { people: "des personnes", children: "des enfants", patients: "des patients", guests: "des clients", staff: "du personnel", residents: "des résidents" },
      mode: { normal: "normal", night: "nuit", guests: "clients", cleaning: "nettoyage", emergency: "urgence", closed: "fermé" },
      day: { mon: "lun", tue: "mar", wed: "mer", thu: "jeu", fri: "ven", sat: "sam", sun: "dim" },
    },
  };

  // --- small helpers ---------------------------------------------------------------------------
  const lang = (l) => (LANGS.includes(l) ? l : "en");
  const fmt = (s, vars) => s.replace(/\{(\w+)\}/g, (_, k) => (k in vars ? vars[k] : ""));
  const word = (l, kind, key) => (WORDS[lang(l)][kind] || {})[key] || key;
  const text = (l, key) => T[lang(l)][key] || T.en[key] || key;

  function pickLabel(labels, preferred, docLanguage) {
    if (!labels || typeof labels !== "object") return null;
    for (const k of [preferred, docLanguage, "en"]) if (typeof labels[k] === "string") return labels[k];
    const first = Object.values(labels).find((v) => typeof v === "string");
    return first || null;
  }

  function zoneName(doc, zone, l) {
    return pickLabel(zone.label, lang(l), doc.language) || zone.zone_id;
  }

  // --- SHA-256 (synchronous: the reader hashes while the page is built) ----------------------------
  const K = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01,
    0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc,
    0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da, 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070, 0x19a4c116, 0x1e376c08,
    0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);

  function sha256hex(str) {
    const bytes = new TextEncoder().encode(str);
    const total = ((bytes.length + 9 + 63) >> 6) << 6;
    const buf = new Uint8Array(total);
    buf.set(bytes);
    buf[bytes.length] = 0x80;
    const view = new DataView(buf.buffer);
    view.setUint32(total - 8, Math.floor((bytes.length * 8) / 0x100000000));
    view.setUint32(total - 4, (bytes.length * 8) >>> 0);
    const h = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
    const w = new Uint32Array(64);
    const rotr = (x, n) => (x >>> n) | (x << (32 - n));
    for (let off = 0; off < total; off += 64) {
      for (let i = 0; i < 16; i++) w[i] = view.getUint32(off + i * 4);
      for (let i = 16; i < 64; i++) {
        const s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >>> 3);
        const s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >>> 10);
        w[i] = (w[i - 16] + s0 + w[i - 7] + s1) >>> 0;
      }
      let [a, b, c, d, e, f, g, hh] = h;
      for (let i = 0; i < 64; i++) {
        const S1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
        const t1 = (hh + S1 + ((e & f) ^ (~e & g)) + K[i] + w[i]) >>> 0;
        const S0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
        const t2 = (S0 + ((a & b) ^ (a & c) ^ (b & c))) >>> 0;
        hh = g; g = f; f = e; e = (d + t1) >>> 0; d = c; c = b; b = a; a = (t1 + t2) >>> 0;
      }
      h[0] += a; h[1] += b; h[2] += c; h[3] += d; h[4] += e; h[5] += f; h[6] += g; h[7] += hh;
    }
    return Array.from(h, (x) => x.toString(16).padStart(8, "0")).join("");
  }

  // --- the hash on the label -------------------------------------------------------------------
  function parseFragment(fragment) {
    const m = /^#?hr-hash=(sha256:[0-9a-f]{64})$/.exec(fragment || "");
    return m ? m[1] : null;
  }

  function integrity(doc, expected) {
    const hash = PlaceruleReader.docHash(doc, sha256hex);
    return { hash, status: expected == null ? "none" : expected === hash ? "match" : "mismatch" };
  }

  function validity(doc, now) {
    const t = now.getTime();
    if (t < new Date(doc.valid_from).getTime()) return "not_yet";
    if (doc.valid_until && t >= new Date(doc.valid_until).getTime()) return "expired";
    return "valid";
  }

  // --- time in the place's time zone ----------------------------------------------------------------
  function wallParts(ms, tz) {
    const p = {};
    for (const x of new Intl.DateTimeFormat("en-CA", { timeZone: tz, hourCycle: "h23", year: "numeric", month: "2-digit", day: "2-digit",
      hour: "2-digit", minute: "2-digit", second: "2-digit" }).formatToParts(new Date(ms))) p[x.type] = x.value;
    return { y: +p.year, m: +p.month, d: +p.day, h: +p.hour % 24, mi: +p.minute, s: +p.second };
  }

  function placeNow(now, tz) {
    const w = wallParts(now.getTime(), tz);
    const pad = (n) => String(n).padStart(2, "0");
    return { date: `${w.y}-${pad(w.m)}-${pad(w.d)}`, time: `${pad(w.h)}:${pad(w.mi)}` };
  }

  /* "2027-03-10" + "23:30" read as wall-clock time in `tz` -> the instant. */
  function placeInstant(dateStr, timeStr, tz) {
    const [y, m, d] = dateStr.split("-").map(Number);
    const [hh, mm] = timeStr.split(":").map(Number);
    const target = Date.UTC(y, m - 1, d, hh, mm);
    let guess = target;
    for (let i = 0; i < 3; i++) {
      const w = wallParts(guess, tz);
      guess += target - Date.UTC(w.y, w.m - 1, w.d, w.h, w.mi, w.s);
    }
    return new Date(guess);
  }

  // --- rules in words (a table, so no grammar to get wrong) ----------------------------------------------
  function describeWhere(doc, rule, l) {
    const z = rule.zone;
    if (z === "*") return text(l, "everywhere");
    if (typeof z === "object") return fmt(text(l, "everyZone"), { type: word(l, "zone", z.zone_type) });
    const zone = doc.zones.find((x) => x.zone_id === z);
    return zone ? zoneName(doc, zone, l) : z;
  }

  function listJoin(items) {
    return items.join(", ");
  }

  function describeWhen(rule, l) {
    const c = rule.condition;
    if (!c) return text(l, "always");
    const out = [];
    if (c.time) {
      let s = fmt(text(l, "between"), { a: c.time.from, b: c.time.to });
      if (c.time.days) s += " (" + c.time.days.map((d) => word(l, "day", d)).join(", ") + ")";
      out.push(s);
    }
    if (c.when_present) out.push(fmt(text(l, "onlyWhenPresent"), { v: listJoin(c.when_present.map((p) => word(l, "presence", p))) }));
    if (c.when_absent) out.push(fmt(text(l, "onlyWhenAbsent"), { v: listJoin(c.when_absent.map((p) => word(l, "presence", p))) }));
    if (c.mode) out.push(fmt(text(l, "inMode"), { v: listJoin(c.mode.map((m) => word(l, "mode", m))) }));
    return out.join("; ");
  }

  function describeRequirement(req, l) {
    const out = [];
    if (req.escort) out.push(text(l, "escort"));
    if (req.announce) out.push(text(l, "announce"));
    if (req.speed_max_mps != null) out.push(fmt(text(l, "maxSpeed"), { v: req.speed_max_mps }));
    if (req.max_duration_min != null) out.push(fmt(text(l, "maxDuration"), { v: req.max_duration_min }));
    for (const n of [].concat(req.notify || [])) out.push(fmt(text(l, "notify"), { v: n }));
    return out;
  }

  function describeRules(doc, l) {
    return doc.rules.map((r) => {
      const actions = [].concat(r.action).map((a) => word(l, "action", a));
      let who = word(l, "agent", r.agent);
      const f = r.agent_filter;
      if (f) who += " (" + [f.manufacturer && fmt(text(l, "maker"), { v: f.manufacturer }), f.model && fmt(text(l, "model"), { v: f.model })].filter(Boolean).join(", ") + ")";
      const kind = r.effect === "allow" ? "allowed" : r.effect === "deny" ? "denied" : "conditions";
      let effect = text(l, kind);
      if (r.absolute) effect += " — " + text(l, "absolute");
      if (r.effect === "require") effect += ": " + describeRequirement(r.requirement || {}, l).join(", ");
      return { id: r.rule_id, who, what: actions.join(", "), where: describeWhere(doc, r, l), effect, kind, when: describeWhen(r, l) };
    });
  }

  // --- the matrix: ask the reader ---------------------------------------------------------------------
  function cellKind(answer) {
    if (answer.effect === "allow") return "allowed";
    if (answer.effect === "deny") return "denied";
    if (answer.effect === "require") return "conditions";
    return "unregulated";
  }

  function matrix(doc, reader, q, l, level) {
    const zones = doc.zones.filter((z) => !level || z.level === level);
    return zones.map((zone) => ({
      zone, name: zoneName(doc, zone, l), type: word(l, "zone", zone.zone_type),
      cells: ACTION_COLUMNS.map((action) => {
        const answer = reader.ask({ ...q, zone: zone.zone_id, action });
        return { action, kind: cellKind(answer), answer,
          requirements: answer.requirements ? describeRequirement(answer.requirements, l) : [] };
      }),
    }));
  }

  // --- plan -------------------------------------------------------------------------------------------------
  function mapModel(doc, level) {
    const zones = doc.zones.filter((z) => !level || z.level === level);
    if (!zones.length) return null;
    const geo = doc.map.kind === "wgs84";
    const lat0 = geo ? zones[0].polygon[0][1] : 0;
    const kx = geo ? Math.cos((lat0 * Math.PI) / 180) : 1;
    const pts = zones.map((z) => z.polygon.map(([x, y]) => [x * kx, y]));
    const all = pts.flat();
    const minX = Math.min(...all.map((p) => p[0])), maxX = Math.max(...all.map((p) => p[0]));
    const minY = Math.min(...all.map((p) => p[1])), maxY = Math.max(...all.map((p) => p[1]));
    const pad = Math.max(maxX - minX, maxY - minY) * 0.03 || 1;
    const flip = (p) => [p[0] - minX + pad, maxY - p[1] + pad];
    const out = zones.map((z, i) => {
      const poly = pts[i].map(flip);
      const cx = poly.reduce((s, p) => s + p[0], 0) / poly.length, cy = poly.reduce((s, p) => s + p[1], 0) / poly.length;
      return { id: z.zone_id, points: poly.map((p) => p[0].toFixed(3) + "," + p[1].toFixed(3)).join(" "), cx, cy,
        width: Math.max(...poly.map((p) => p[0])) - Math.min(...poly.map((p) => p[0])) };
    });
    return { viewBox: [0, 0, maxX - minX + 2 * pad, maxY - minY + 2 * pad], zones: out, unit: geo ? "deg" : doc.map.unit || "m" };
  }

  function levels(doc) {
    return (doc.map.levels || []).map((lv) => ({ id: lv.level, label: pickLabel(lv.label, "en", doc.language) || lv.level }));
  }

  // --- DOM (browser only; text only, never markup) ------------------------------------------------------------
  function mount(root, doc, options) {
    const opts = options || {};
    const st = { lang: lang(opts.lang), agent: "transport_robot", presence: "unknown", mode: "unknown", level: "", selected: null };
    const place = placeNow(opts.now || new Date(), doc.place.timezone);
    st.date = place.date; st.time = place.time;
    const expected = parseFragment(opts.fragment);
    const info = integrity(doc, expected);
    const reader = PlaceruleReader.reader(doc, { sha256hex, expectedHash: null });

    const h = (tag, attrs, ...kids) => {
      const el = document.createElement(tag);
      for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, v);
      for (const k of kids.flat()) if (k != null) el.append(k.nodeType ? k : document.createTextNode(String(k)));
      return el;
    };
    const svg = (tag, attrs, ...kids) => {
      const el = document.createElementNS("http://www.w3.org/2000/svg", tag);
      for (const [k, v] of Object.entries(attrs || {})) if (v != null) el.setAttribute(k, v);
      for (const k of kids.flat()) if (k != null) el.append(k.nodeType ? k : document.createTextNode(String(k)));
      return el;
    };
    const t = (k) => text(st.lang, k);
    const badge = (kind, label) => h("span", { class: "tag " + kind }, { allowed: "✓ ", denied: "✗ ", conditions: "⚠ ", unregulated: "• " }[kind] || "", label);
    let robotsLine = null;

    function query() {
      const at = placeInstant(st.date, st.time, doc.place.timezone).toISOString();
      const q = { agent: st.agent, at };
      if (st.presence === "none") q.presence = [];
      else if (st.presence !== "unknown") q.presence = [st.presence];
      if (st.mode !== "unknown") q.mode = st.mode;
      return q;
    }

    function select(id, label, options, value, onchange) {
      const sel = h("select", { id }, options.map(([v, text_]) => h("option", { value: v }, text_)));
      sel.value = value;
      sel.addEventListener("change", () => onchange(sel.value));
      return h("label", { for: id }, h("span", null, label), sel);
    }

    function render() {
      root.replaceChildren();
      document.documentElement.setAttribute("lang", st.lang);
      const nameLine = pickLabel(doc.place.label, st.lang, doc.language) || doc.place.name;
      const head = h("header", { class: "wrap" },
        h("div", { class: "langs", role: "group", "aria-label": "language" }, LANGS.map((l) => {
          const b = h("button", { type: "button", class: "lang", "aria-pressed": String(l === st.lang) }, l.toUpperCase());
          b.addEventListener("click", () => { st.lang = l; render(); });
          return b;
        })),
        h("p", { class: "eyebrow" }, "irot Placerule"),
        h("h1", null, nameLine),
        h("p", { class: "lead" }, t("title") + ". " + t("lead")));

      // integrity
      const kind = info.status === "match" ? "allowed" : info.status === "mismatch" ? "denied" : "unregulated";
      const v = validity(doc, opts.now || new Date());
      const vtext = { valid: t("validNow"), not_yet: t("notYet"), expired: t("expired") }[v];
      robotsLine = h("p", { class: "robots" }, "…");
      const integ = h("section", { class: "wrap card", "aria-labelledby": "h-int" },
        h("h2", { id: "h-int" }, t("integrity")),
        h("p", null, badge(kind, t({ match: "match", mismatch: "mismatch", none: "nohash" }[info.status]))),
        robotsLine,
        h("dl", null,
          h("dt", null, t("hash")), h("dd", { class: "mono" }, info.hash),
          h("dt", null, t("revision")), h("dd", null, String(doc.revision)),
          h("dt", null, t("validity")), h("dd", null,
            `${t("from")} ${doc.valid_from}`, " ", doc.valid_until ? `${t("until")} ${doc.valid_until}` : `(${t("open")})`, " ",
            badge(v === "valid" ? "allowed" : "denied", vtext)),
          h("dt", null, t("signedBy")), h("dd", null, doc.signature ? t("signed") + " " + doc.signature.kid : t("unsigned")),
          h("dt", null, t("publisher")), h("dd", null, [doc.publisher.organisation, doc.publisher.role, doc.publisher.contact].filter(Boolean).join(" · ")),
          h("dt", null, t("responsible")), h("dd", null, [doc.responsible && doc.responsible.role, doc.responsible && doc.responsible.contact].filter(Boolean).join(" · "))));

      // controls
      const agentOptions = Object.keys(WORDS.en.agent).filter((a) => a !== "*").map((a) => [a, word(st.lang, "agent", a)]);
      const presenceOptions = [["unknown", t("unknown")], ["none", t("nobody")]].concat(Object.keys(WORDS.en.presence).map((p) => [p, word(st.lang, "presence", p)]));
      const modeOptions = [["unknown", t("unknown")]].concat(Object.keys(WORDS.en.mode).map((m) => [m, word(st.lang, "mode", m)]));
      const lvls = levels(doc);
      const dateInput = h("input", { type: "date", id: "f-date", value: st.date });
      dateInput.addEventListener("change", () => { if (dateInput.value) { st.date = dateInput.value; render(); } });
      const timeInput = h("input", { type: "time", id: "f-time", value: st.time });
      timeInput.addEventListener("change", () => { if (timeInput.value) { st.time = timeInput.value; render(); } });
      const controls = h("div", { class: "controls" },
        select("f-agent", t("machine"), agentOptions, st.agent, (x) => { st.agent = x; render(); }),
        h("label", { for: "f-date" }, h("span", null, t("date")), dateInput),
        h("label", { for: "f-time" }, h("span", null, t("time")), timeInput),
        select("f-presence", t("people"), presenceOptions, st.presence, (x) => { st.presence = x; render(); }),
        select("f-mode", t("mode"), modeOptions, st.mode, (x) => { st.mode = x; render(); }),
        lvls.length > 1 ? select("f-level", t("level"), [["", t("allLevels")]].concat(lvls.map((x) => [x.id, x.label])), st.level, (x) => { st.level = x; render(); }) : null);

      // matrix
      const rows = matrix(doc, reader, query(), st.lang, st.level || null);
      const table = h("table", { class: "matrix" },
        h("thead", null, h("tr", null, h("th", { scope: "col" }, t("zoneCol")), ACTION_COLUMNS.map((a) => h("th", { scope: "col" }, word(st.lang, "action", a))))),
        h("tbody", null, rows.map((r) => h("tr", null,
          h("th", { scope: "row" }, r.name, h("span", { class: "type" }, r.type)),
          r.cells.map((c) => {
            const b = h("button", { type: "button", class: "cell " + c.kind, "aria-label": `${r.name}, ${word(st.lang, "action", c.action)}: ${t(c.kind)}` },
              { allowed: "✓", denied: "✗", conditions: "⚠", unregulated: "•" }[c.kind]);
            b.addEventListener("click", () => { st.selected = { zone: r.zone.zone_id, name: r.name, cell: c }; render(); });
            return h("td", null, b);
          })))));
      const legend = h("p", { class: "legend" }, ["allowed", "denied", "conditions", "unregulated"].map((k) => badge(k, t(k))), " ", t("placeTime"), ": ", doc.place.timezone);
      let detail = null;
      if (st.selected) {
        const a = st.selected.cell.answer;
        detail = h("div", { class: "detail", role: "status" },
          h("strong", null, `${st.selected.name} — ${word(st.lang, "action", st.selected.cell.action)}: `), badge(st.selected.cell.kind, t(st.selected.cell.kind)),
          h("p", null, `${t("reason")}: ${t("reasons")[a.reason] || a.reason}`, a.rule_id ? ` (${t("rule")} ${a.rule_id})` : ""),
          st.selected.cell.requirements.length ? h("p", null, `${t("requires")}: ${st.selected.cell.requirements.join(", ")}`) : null);
      }
      const matrixSection = h("section", { class: "wrap card", "aria-labelledby": "h-now" },
        h("h2", { id: "h-now" }, t("now")), controls, h("h3", null, t("matrix")), legend, h("div", { class: "scroll" }, table), detail);

      // plan: enter decision per zone
      const model = mapModel(doc, st.level || (lvls[0] && lvls.length > 1 ? lvls[0].id : null));
      let planSection = null;
      if (model) {
        const enter = new Map(rows.map((r) => [r.zone.zone_id, r.cells[0].kind]));
        const [vx, vy, vw, vh] = model.viewBox;
        const fontSize = vw / 45;
        planSection = h("section", { class: "wrap card", "aria-labelledby": "h-map" }, h("h2", { id: "h-map" }, t("map") + " — " + t("legendTitle")),
          svg("svg", { viewBox: `${vx} ${vy} ${vw} ${vh}`, class: "plan", role: "img", "aria-label": t("map") },
            svg("defs", null, svg("pattern", { id: "hatch", width: String(vw / 60), height: String(vw / 60), patternUnits: "userSpaceOnUse", patternTransform: "rotate(45)" },
              svg("line", { x1: "0", y1: "0", x2: "0", y2: String(vw / 60), class: "hatch" }))),
            model.zones.map((z) => {
              const kind = enter.get(z.id) || "unregulated";
              const label = (rows.find((r) => r.zone.zone_id === z.id) || { name: z.id }).name;
              return svg("g", null,
                svg("polygon", { points: z.points, class: "zone " + kind }),
                kind === "denied" ? svg("polygon", { points: z.points, class: "zone-hatch", fill: "url(#hatch)" }) : null,
                svg("text", { x: String(z.cx), y: String(z.cy), "text-anchor": "middle", "font-size": String(fontSize), class: "zlabel" },
                  z.width > fontSize * 0.62 * label.length ? label : ""));
            })),
          legend);
      }

      // rules
      const rules = describeRules(doc, st.lang);
      const rulesSection = h("section", { class: "wrap card", "aria-labelledby": "h-rules" }, h("h2", { id: "h-rules" }, t("rules")),
        h("div", { class: "scroll" }, h("table", { class: "rules" },
          h("thead", null, h("tr", null, ["who", "what", "where", "effect", "when"].map((k) => h("th", { scope: "col" }, t(k))))),
          h("tbody", null, rules.map((r) => h("tr", null, h("td", null, r.who), h("td", null, r.what), h("td", null, r.where),
            h("td", null, badge(r.kind, r.effect)), h("td", null, r.when)))))));

      const foot = h("footer", { class: "wrap" }, h("p", null, t("law")),
        h("p", null, t("code") + ": ", h("a", { href: "https://github.com/irothq/placerule", rel: "noopener noreferrer" }, "github.com/irothq/placerule")),
        h("p", { class: "meta" }, "irot"));
      root.append(head, integ, matrixSection, planSection, rulesSection, foot);
    }
    render();

    // The file robots read must be the same document: compare it with what this page was built from.
    if (typeof fetch === "function" && opts.checkFile !== false) {
      const setRobots = (key) => { if (robotsLine) robotsLine.textContent = text(st.lang, key); st.robots = key; };
      fetch("placerule.json", { cache: "no-store" }).then((r) => (r.ok ? r.text() : Promise.reject(new Error("http")))).then((body) => {
        try {
          const other = JSON.parse(body);
          setRobots(PlaceruleReader.docHash(other, sha256hex) === info.hash ? "robotsSame" : "robotsDiff");
        } catch (e) { setRobots("robotsDiff"); }
      }).catch(() => setRobots("robotsUnchecked"));
    } else if (robotsLine) {
      robotsLine.textContent = text(st.lang, "robotsUnchecked");
    }
    return { state: st, info, render };
  }

  return { LANGS, T, WORDS, sha256hex, parseFragment, integrity, validity, placeNow, placeInstant, describeRules, matrix, mapModel,
    levels, pickLabel, zoneName, describeRequirement, mount };
})();

if (typeof module !== "undefined" && module.exports) module.exports = PlaceruleDoor;

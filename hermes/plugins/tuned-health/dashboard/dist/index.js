/* tuned-health: the Health page. Plain JavaScript, no build step: edit this file directly.
   It shows what ~/.hermes/plugins/tuned-health/runner.py last wrote, and can start a new check. */
(() => {
  const SDK = window.__HERMES_PLUGIN_SDK__;
  const React = SDK.React;
  const { useState, useEffect, useCallback, useRef } = SDK.hooks;
  const h = React.createElement;
  const API = "/api/plugins/tuned-health";
  const WORD = { pass: "Working", warn: "Needs a look", fail: "Failing", skip: "Not run" };
  const GROUPS = [
    ["connector", "Connectors"],
    ["program", "Programs"],
    ["plugin", "Plugins"],
    ["dashboard", "Dashboard pages"],
  ];
  const STALE_HOURS = 26;

  function ago(epoch, now) {
    const s = Math.max(0, (now || Date.now() / 1000) - epoch);
    if (s < 90) return "just now";
    if (s < 3600) return Math.round(s / 60) + " min ago";
    if (s < 86400) return Math.round(s / 3600) + " hours ago";
    return Math.round(s / 86400) + " days ago";
  }

  function hermesName(hermes) {
    if (!hermes || !hermes.version) return "unknown";
    return "v" + hermes.version + (hermes.sha ? " (" + hermes.sha.slice(0, 8) + ")" : "");
  }

  function headline(status) {
    const failing = status.counts.fail;
    if (status.overall === "fail") return failing + (failing === 1 ? " thing is failing" : " things are failing");
    if (status.overall === "warn") return "Working, with " + status.counts.warn + (status.counts.warn === 1 ? " thing" : " things") + " to look at";
    return "Everything is working";
  }

  function unitSummary(unit) {
    const by = (s) => unit.checks.filter((c) => c.status === s).length;
    if (by("fail")) return by("fail") + " failing";
    if (by("warn")) return by("warn") + " to look at";
    const ran = by("pass");
    return ran ? ran + (ran === 1 ? " check passed" : " checks passed") : "not run";
  }

  function Dot({ status }) {
    return h("span", { className: "th-dot th-" + status, "aria-hidden": "true" });
  }

  function Check({ check }) {
    const shown = check.status === "fail" || check.status === "warn";
    return h(
      "li",
      { className: "th-check th-check-" + check.status },
      h(Dot, { status: check.status }),
      h(
        "div",
        { className: "th-check-body" },
        h("div", { className: "th-check-title" }, check.title, h("span", { className: "th-word" }, WORD[check.status] || check.status)),
        check.detail ? h("div", { className: shown ? "th-detail" : "th-detail th-dim" }, check.detail) : null,
        shown && check.fix ? h("div", { className: "th-fix" }, h("b", null, "Where to look: "), check.fix) : null
      )
    );
  }

  function Unit({ unit, open, onToggle, repairsDir }) {
    return h(
      "div",
      { className: "th-unit th-unit-" + unit.status },
      h(
        "button",
        { className: "th-unit-head", onClick: onToggle, "aria-expanded": open ? "true" : "false" },
        h(Dot, { status: unit.status }),
        h("span", { className: "th-unit-label" }, unit.label || unit.name),
        h("span", { className: "th-unit-sum" }, unitSummary(unit)),
        h("span", { className: "th-chev", "aria-hidden": "true" }, open ? "–" : "+")
      ),
      open
        ? h(
            "div",
            { className: "th-unit-body" },
            h("ul", { className: "th-checks" }, unit.checks.map((c) => h(Check, { key: c.id, check: c }))),
            unit.status === "fail"
              ? h("div", { className: "th-brief" }, "Repair brief: ", h("code", null, repairsDir + "/" + unit.name + ".md"))
              : null
          )
        : null
    );
  }

  function HealthPage() {
    const [data, setData] = useState(null);
    const [error, setError] = useState("");
    const [open, setOpen] = useState({});
    const [asked, setAsked] = useState("");
    const timer = useRef(null);

    const load = useCallback(() => {
      return SDK.fetchJSON(API + "/status")
        .then((d) => {
          setData(d);
          setError("");
          if (!d.running) setAsked("");
          return d;
        })
        .catch((e) => setError(String((e && e.message) || e || "The Health page could not load.")));
    }, []);

    useEffect(() => {
      load();
      timer.current = setInterval(load, 4000);
      return () => clearInterval(timer.current);
    }, [load]);

    const start = (mode) => {
      setAsked(mode);
      SDK.fetchJSON(API + "/run", {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Tuned-Health": "1" },
        body: JSON.stringify({ mode }),
      })
        .then(() => setTimeout(load, 800))
        .catch((e) => {
          setAsked("");
          setError(String((e && e.message) || e));
        });
    };

    if (!data) return h("div", { className: "th-root" }, h("div", { className: "th-loading" }, error || "Loading…"));
    const status = data.status;
    const busy = data.running || !!asked;
    const buttons = h(
      "div",
      { className: "th-actions" },
      h("button", { className: "th-btn th-btn-main", disabled: busy, onClick: () => start("quick") }, busy ? "Checking…" : "Check now"),
      h("button", { className: "th-btn", disabled: busy, onClick: () => start("full"), title: "Also sends each model one word, to prove the logins answer" }, "Full check")
    );

    if (!status) {
      return h(
        "div",
        { className: "th-root" },
        h("div", { className: "th-top" }, h("div", null, h("h2", { className: "th-headline" }, "No check has run yet"), h("div", { className: "th-dim" }, "Run one to see each plugin and connector.")), buttons)
      );
    }

    const hours = (data.now - status.epoch) / 3600;
    const isOpen = (u) => (u.name in open ? open[u.name] : u.status === "fail" || u.status === "warn");
    const kinds = GROUPS.map(([kind]) => kind);
    const groups = GROUPS.map(([kind, title]) => [title, status.units.filter((u) => (kinds.includes(u.kind) ? u.kind : "plugin") === kind)]).filter(([, units]) => units.length);
    const notes = [];
    if (status.hermes && status.hermes.changed)
      notes.push("Hermes has changed since the last full check (it was " + hermesName(status.hermes.previous) + "). Run a full check to test the model logins as well.");
    if (hours > STALE_HOURS) notes.push("This result is " + Math.round(hours) + " hours old. Run a check for a current one.");
    if (status.overall === "fail")
      notes.push("To have it repaired, send /health fix in a chat with Hermes. It works from the repair brief written for each failing item.");
    if (status.alert && status.alert.errors && status.alert.errors.length) notes.push("The alert for this result could not be delivered: " + status.alert.errors.join("; "));
    if (!data.alert_targets || !data.alert_targets.length) notes.push("Alerts are switched off: a failure shows here and in /health, but no message is sent.");

    return h(
      "div",
      { className: "th-root" },
      h(
        "div",
        { className: "th-top th-top-" + status.overall },
        h(
          "div",
          null,
          h("h2", { className: "th-headline" }, h(Dot, { status: status.overall }), headline(status)),
          h(
            "div",
            { className: "th-dim" },
            (status.mode === "full" ? "Full check" : "Quick check") + ", " + ago(status.epoch, data.now) + " · Hermes " + hermesName(status.hermes) + (status.hermes && !status.hermes.gateway_running ? " · gateway not running" : "")
          )
        ),
        buttons
      ),
      error ? h("div", { className: "th-note th-note-bad" }, error) : null,
      notes.map((n, i) => h("div", { className: "th-note", key: i }, n)),
      groups.map(([title, units]) =>
        h(
          "section",
          { className: "th-group", key: title },
          h("h3", { className: "th-group-title" }, title),
          units.map((u) => h(Unit, { key: u.name, unit: u, open: isOpen(u), repairsDir: data.repairs_dir, onToggle: () => setOpen({ ...open, [u.name]: !isOpen(u) }) }))
        )
      ),
      data.history && data.history.length
        ? h(
            "section",
            { className: "th-group" },
            h("h3", { className: "th-group-title" }, "Recent checks"),
            h(
              "ul",
              { className: "th-history" },
              data.history.map((r, i) =>
                h(
                  "li",
                  { key: i },
                  h(Dot, { status: r.overall }),
                  h("span", { className: "th-mono" }, String(r.at || "").slice(0, 16).replace("T", " ")),
                  h("span", null, (r.mode === "full" ? "Full" : "Quick") + ", " + (r.failing && r.failing.length ? r.failing.length + " failing" : r.overall === "warn" ? "working, with warnings" : "all working")),
                  h("span", { className: "th-dim" }, r.hermes || "")
                )
              )
            )
          )
        : null
    );
  }

  window.__HERMES_PLUGINS__.register("tuned-health", HealthPage);
})();

(function () {
    "use strict";

    var rtf = new Intl.RelativeTimeFormat("fr", { numeric: "auto" });
    var UNITS = [["year", 31536000], ["month", 2592000], ["week", 604800], ["day", 86400], ["hour", 3600], ["minute", 60], ["second", 1]];

    function relative(date) {
        var s = (date.getTime() - Date.now()) / 1000;
        for (var i = 0; i < UNITS.length; i++) {
            var val = s / UNITS[i][1];
            if (Math.abs(val) >= 1 || UNITS[i][0] === "second") {
                return rtf.format(Math.round(val), UNITS[i][0]);
            }
        }
        return "";
    }

    function duree(ms) {
        var m = Math.max(0, Math.round(ms / 60000));
        if (m < 1) { return "moins d’une minute"; }
        var h = Math.floor(m / 60), r = m % 60;
        if (!h) { return m + " min"; }
        return h + " h" + (r ? " " + String(r).padStart(2, "0") : "");
    }

    function tick() {
        document.querySelectorAll("time[data-relative]").forEach(function (el) {
            el.textContent = relative(new Date(el.getAttribute("datetime")));
        });
        document.querySelectorAll("[data-countdown]").forEach(function (el) {
            var reste = new Date(el.getAttribute("data-countdown")).getTime() - Date.now();
            el.textContent = reste > 0 ? "dans " + duree(reste) : "imminente";
        });
    }
    tick();
    setInterval(tick, 15000);

    /* ---- confirmation avant une action (ex. incident de test) ---- */
    document.addEventListener("submit", function (e) {
        var msg = e.target.getAttribute && e.target.getAttribute("data-confirm");
        if (msg && !window.confirm(msg)) { e.preventDefault(); }
    });

    /* ---- état en direct du tableau de bord ---- */
    var live = document.querySelector("[data-live-url]");
    if (!live) { return; }

    var url = live.getAttribute("data-live-url");
    var alertesConnues = (live.getAttribute("data-alertes") || "").split(",").filter(Boolean).join(",");
    function fr(x, d) { return x.toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d }); }
    function majMetric(nom, valeur) {
        var box = live.querySelector('[data-metric="' + nom + '"]');
        if (!box) { return; }
        var min = parseFloat(box.getAttribute("data-min")), max = parseFloat(box.getAttribute("data-max"));
        var v = box.querySelector("[data-value]");
        if (v) { v.textContent = fr(valeur, 1); }
        box.classList.toggle("is-out", valeur < min || valeur > max);
        var lo = parseFloat(box.getAttribute("data-scale-min")), hi = parseFloat(box.getAttribute("data-scale-max"));
        var pct = Math.min(100, Math.max(0, (valeur - lo) / (hi - lo) * 100));
        var mk = box.querySelector(".range-marker");
        if (mk) { mk.style.left = pct + "%"; }
    }
    function formulaireEnCours() {
        /* ne pas recharger la page si l'utilisateur est en train de valider un incident */
        var a = document.activeElement;
        return a && a.form && a.form.classList.contains("ack");
    }
    function poll() {
        fetch(url, { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : null; }).then(function (e) {
            if (!e) { return; }
            var st = live.querySelector("[data-statut]");
            var changement = (e.alertes_ids || []).join(",") !== alertesConnues || (st && st.getAttribute("data-statut") !== e.statut);
            if (changement && !formulaireEnCours()) { window.location.reload(); return; }
            if (e.mesure) {
                majMetric("temp", e.mesure.temperature);
                majMetric("hum", e.mesure.humidity);
                live.querySelectorAll("[data-last-time]").forEach(function (t) {
                    t.setAttribute("datetime", e.mesure.date);
                    t.title = new Date(e.mesure.date).toLocaleString("fr-FR");
                });
                tick();
            }
        }).catch(function () {});
    }
    setInterval(poll, 15000);
})();

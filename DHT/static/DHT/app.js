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

    var NS = "http://www.w3.org/2000/svg";
    function svgEl(name, attrs) {
        var el = document.createElementNS(NS, name);
        Object.keys(attrs).forEach(function (k) { el.setAttribute(k, attrs[k]); });
        return el;
    }

    /* Mini-courbe 24 h en SVG pur : rapide, aucune bibliothèque. */
    function sparkline(svg, data, metric) {
        var col = metric === "temp" ? 1 : 4;
        var lo = data.seuils[metric === "temp" ? "temp_min" : "hum_min"];
        var hi = data.seuils[metric === "temp" ? "temp_max" : "hum_max"];
        var pts = data.points.filter(function (p) { return p[col] != null; });
        while (svg.firstChild) { svg.removeChild(svg.firstChild); }
        if (pts.length < 2) { return; }
        /* dessin à la taille réelle : pas de déformation quand la carte s'agrandit */
        var W = Math.max(svg.clientWidth, 100), H = Math.max(svg.clientHeight, 40), pad = 6;
        svg.setAttribute("viewBox", "0 0 " + W + " " + H);
        var vals = pts.map(function (p) { return p[col]; }).concat([lo, hi]);
        var vmin = Math.min.apply(null, vals), vmax = Math.max.apply(null, vals);
        var marge = (vmax - vmin) * 0.1 || 1;
        vmin -= marge; vmax += marge;
        var t0 = data.debut, t1 = data.fin;
        function x(t) { return ((t - t0) / (t1 - t0)) * W; }
        function y(v) { return pad + (1 - (v - vmin) / (vmax - vmin)) * (H - 2 * pad); }
        svg.appendChild(svgEl("rect", { x: 0, y: y(hi), width: W, height: Math.max(0, y(lo) - y(hi)), "class": "spark-band" }));
        var d = "", enCours = false;
        data.points.forEach(function (p) {
            if (p[col] == null) { enCours = false; return; }
            d += (enCours ? "L" : "M") + x(p[0]).toFixed(1) + " " + y(p[col]).toFixed(1);
            enCours = true;
        });
        svg.appendChild(svgEl("path", { d: d + "", "class": "spark-line", "vector-effect": "non-scaling-stroke" }));
        pts.forEach(function (p) {
            if (p[col] > hi || p[col] < lo) {
                svg.appendChild(svgEl("circle", { cx: x(p[0]), cy: y(p[col]), r: 2, "class": "spark-out" }));
            }
        });
    }

    var sparkUrl = live.getAttribute("data-spark-url"), sparkData = null;
    function drawSparks() {
        if (!sparkData) { return; }
        live.querySelectorAll("[data-spark]").forEach(function (svg) { sparkline(svg, sparkData, svg.getAttribute("data-spark")); });
    }
    function loadSparks() {
        if (!sparkUrl) { return; }
        fetch(sparkUrl, { credentials: "same-origin" }).then(function (r) { return r.ok ? r.json() : null; }).then(function (data) {
            if (data) { sparkData = data; drawSparks(); }
        }).catch(function () {});
    }
    var resizeTimer = null;
    window.addEventListener("resize", function () { clearTimeout(resizeTimer); resizeTimer = setTimeout(drawSparks, 150); });
    loadSparks();
    setInterval(loadSparks, 120000);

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
                var t = live.querySelector("[data-last-time]");
                if (t) {
                    t.setAttribute("datetime", e.mesure.date);
                    t.title = new Date(e.mesure.date).toLocaleString("fr-FR");
                }
                tick();
            }
        }).catch(function () {});
    }
    setInterval(poll, 15000);
})();

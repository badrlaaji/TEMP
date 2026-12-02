/* Page « graphe détaillé » d'une grandeur (température ou humidité).
 *
 *  - intervalle rapide ou personnalisé, sans rechargement de page (URL partageable) ;
 *  - zoom (molette, boutons, barre du bas) : la zone zoomée est rechargée à une
 *    résolution plus fine, jusqu'aux mesures brutes ;
 *  - parcours point par point (clic, flèches, boutons, saut d'écart en écart) ;
 *  - export CSV exactement de l'intervalle affiché.
 */
(function () {
    "use strict";

    var root = document.getElementById("mesure");
    var el = document.getElementById("chart");
    if (!root || !el) { return; }
    if (!window.echarts) {
        el.innerHTML = '<div class="chart-fallback">Le graphique n’a pas pu être chargé.</div>';
        return;
    }

    /* ------------------------------------------------------------------ config */
    var API = root.dataset.api, CSV = root.dataset.csv, GRANDEUR = root.dataset.grandeur;
    var METRIC = root.dataset.metric, UNIT = root.dataset.unit, LABEL = root.dataset.label;
    var COL = METRIC === "temp" ? { val: 1, lo: 2, hi: 3 } : { val: 4, lo: 5, hi: 6 };
    var N = 7;
    var POINTS_PERIODE = 1500, POINTS_DETAIL = 1200;

    var css = getComputedStyle(document.documentElement);
    function cv(name, fb) { return (css.getPropertyValue(name) || "").trim() || fb; }
    var C = {
        line: cv("--series-" + METRIC, METRIC === "temp" ? "#257de0" : "#00a888"),
        band: cv("--series-" + METRIC + "-band", "rgba(37,125,224,.16)"),
        critical: cv("--critical", "#dc3c3d"),
        ink: cv("--ink", "#1d2b25"), muted: cv("--muted", "#6f7a72"),
        grid: cv("--line", "#e8e2d7"), surface: cv("--surface", "#fffefa"),
    };

    var fmtLong = new Intl.DateTimeFormat("fr-FR", { weekday: "long", day: "numeric", month: "long", year: "numeric", hour: "2-digit", minute: "2-digit", second: "2-digit" });
    var fmtCourt = new Intl.DateTimeFormat("fr-FR", { weekday: "short", day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" });
    var fmtTip = new Intl.DateTimeFormat("fr-FR", { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit", second: "2-digit" });
    function num(x, d) { return x == null || isNaN(x) ? "–" : Number(x).toLocaleString("fr-FR", { minimumFractionDigits: d, maximumFractionDigits: d }); }
    function entier(x) { return Number(x).toLocaleString("fr-FR"); }
    function pad2(n) { return String(n).padStart(2, "0"); }
    function localInput(ms) {
        var d = new Date(ms);
        return d.getFullYear() + "-" + pad2(d.getMonth() + 1) + "-" + pad2(d.getDate()) + "T" + pad2(d.getHours()) + ":" + pad2(d.getMinutes());
    }
    function $(id) { return document.getElementById(id); }

    /* ------------------------------------------------------------------ état */
    var S = {
        query: null,      // {periode, ancre} ou {debut, fin}
        base: null,       // réponse de l'API pour l'intervalle complet
        pts: [],          // points affichés (base + détail fusionné)
        detail: null,     // dernière réponse « détail » (fenêtre zoomée)
        win: null,        // [début, fin] de la vue zoomée (ms) ou null
        sel: null,        // horodatage du point sélectionné
        seq: 0, seqDetail: 0,
    };

    var chart = echarts.init(el, null, { renderer: "canvas", locale: "FR" });

    /* ------------------------------------------------------------------ utilitaires données */
    function seuils() {
        var s = S.base.seuils;
        return METRIC === "temp" ? [s.temp_min, s.temp_max] : [s.hum_min, s.hum_max];
    }
    function valide(p) { return p && p[COL.val] != null; }
    function horsPlage(v) { var b = seuils(); return v < b[0] || v > b[1]; }

    function indexProche(t) {
        /* recherche dichotomique du point valide le plus proche de t */
        var pts = S.pts, lo = 0, hi = pts.length - 1;
        if (hi < 0) { return -1; }
        while (lo < hi) {
            var mid = (lo + hi) >> 1;
            if (pts[mid][0] < t) { lo = mid + 1; } else { hi = mid; }
        }
        var best = -1, bestD = Infinity;
        for (var k = Math.max(0, lo - 3); k <= Math.min(pts.length - 1, lo + 3); k++) {
            if (valide(pts[k]) && Math.abs(pts[k][0] - t) < bestD) { best = k; bestD = Math.abs(pts[k][0] - t); }
        }
        if (best < 0) {
            for (var i = 0; i < pts.length; i++) {
                if (valide(pts[i]) && Math.abs(pts[i][0] - t) < bestD) { best = i; bestD = Math.abs(pts[i][0] - t); }
            }
        }
        return best;
    }

    function fusion(base, det) {
        var a = base.filter(function (p) { return p[0] < det.debut; });
        var b = base.filter(function (p) { return p[0] > det.fin; });
        return a.concat(det.points, b);
    }

    function plageY(points) {
        var b = seuils(), vals = [];
        points.forEach(function (p) { if (valide(p)) { vals.push(p[COL.lo], p[COL.hi]); } });
        if (!S.win) { vals.push(b[0], b[1]); }
        if (!vals.length) { vals = [b[0], b[1]]; }
        var mn = Math.min.apply(null, vals), mx = Math.max.apply(null, vals);
        var marge = Math.max((mx - mn) * 0.12, METRIC === "temp" ? 0.2 : 1);
        mn -= marge; mx += marge;
        if (METRIC === "hum") { mn = Math.max(0, mn); mx = Math.min(100, mx); }
        return [+mn.toFixed(2), +mx.toFixed(2)];
    }

    function pointsVisibles() {
        if (!S.win) { return S.pts; }
        return S.pts.filter(function (p) { return p[0] >= S.win[0] && p[0] <= S.win[1]; });
    }

    /* ------------------------------------------------------------------ graphe */
    function seriesData() {
        var pts = S.pts, b = seuils();
        return {
            line: pts.map(function (p) { return [p[0], p[COL.val]]; }),
            envLo: pts.map(function (p) { return [p[0], p[COL.lo]]; }),
            envDiff: pts.map(function (p) { return [p[0], p[COL.lo] == null ? null : +(p[COL.hi] - p[COL.lo]).toFixed(2)]; }),
            out: pts.filter(function (p) { return valide(p) && (p[COL.val] < b[0] || p[COL.val] > b[1]); })
                .map(function (p) { return [p[0], p[COL.val]]; }),
        };
    }

    function zonesIncidents() {
        var d = S.base;
        return (d.alertes || []).filter(function (a) {
            return a.type === "hors_ligne" || a.type.indexOf(METRIC) === 0;
        }).map(function (a) {
            return [
                { xAxis: Math.max(a.debut, d.debut), itemStyle: { color: a.type === "hors_ligne" ? "rgba(91,95,102,.09)" : "rgba(220,60,61,.09)" } },
                { xAxis: Math.min(a.fin, d.fin) },
            ];
        });
    }

    function optionComplete() {
        var d = S.base, b = seuils(), sd = seriesData(), y = plageY(S.pts);
        var dig = METRIC === "temp" ? 1 : 0;
        return {
            animation: false,
            textStyle: { fontFamily: "IBM Plex Sans, Helvetica Neue, Arial, sans-serif" },
            grid: { left: 52, right: 20, top: 16, bottom: 74 },
            xAxis: {
                type: "time", min: d.debut, max: d.fin,
                axisLine: { lineStyle: { color: C.grid } }, axisTick: { show: false },
                axisLabel: { color: C.muted, fontSize: 11, hideOverlap: true }, splitLine: { show: false },
            },
            yAxis: {
                type: "value", min: y[0], max: y[1], scale: true,
                axisLabel: { color: C.muted, fontSize: 11, formatter: function (x) { return num(x, METRIC === "temp" && y[1] - y[0] < 4 ? 1 : 0); } },
                splitLine: { lineStyle: { color: C.grid } },
            },
            dataZoom: [
                { id: "in", type: "inside", xAxisIndex: 0, filterMode: "none", zoomOnMouseWheel: true, moveOnMouseMove: true, moveOnMouseWheel: false, minValueSpan: 60 * 1000 },
                {
                    id: "sl", type: "slider", xAxisIndex: 0, filterMode: "none", height: 26, bottom: 12, minValueSpan: 60 * 1000,
                    borderColor: C.grid, fillerColor: "rgba(196,166,106,.16)", handleStyle: { color: "#c4a66a" },
                    moveHandleStyle: { color: "#c4a66a" }, textStyle: { color: C.muted, fontSize: 10 },
                    dataBackground: { lineStyle: { color: "#b8b0a0" }, areaStyle: { color: "rgba(184,176,160,.2)" } },
                    labelFormatter: function (v) { return new Date(v).toLocaleString("fr-FR", { day: "2-digit", month: "2-digit", hour: "2-digit", minute: "2-digit" }); },
                },
            ],
            tooltip: {
                trigger: "axis", confine: true,
                axisPointer: { type: "line", lineStyle: { color: "#9aa39c", width: 1 } },
                backgroundColor: C.surface, borderColor: C.grid, padding: [7, 10],
                textStyle: { color: C.ink, fontSize: 12 },
                formatter: function (items) {
                    var it = items.filter(function (i) { return i.seriesId === "main"; })[0];
                    if (!it || it.value[1] == null) { return ""; }
                    var v = it.value[1], ok = !horsPlage(v);
                    return '<div style="color:' + C.muted + '">' + fmtTip.format(new Date(it.value[0])) + "</div>" +
                        "<b>" + num(v, 1) + " " + UNIT + "</b> " +
                        '<span style="color:' + (ok ? "#006c10" : "#a32526") + '">' + (ok ? "✓" : "▲ hors limites") + "</span>" +
                        '<div style="color:' + C.muted + ';font-size:11px;margin-top:2px">clic pour sélectionner</div>';
                },
            },
            series: [
                { id: "env-lo", type: "line", data: sd.envLo, stack: "env", symbol: "none", lineStyle: { opacity: 0 }, silent: true, tooltip: { show: false }, z: 1 },
                { id: "env-diff", type: "line", data: sd.envDiff, stack: "env", symbol: "none", lineStyle: { opacity: 0 }, areaStyle: { color: C.band }, silent: true, tooltip: { show: false }, z: 1 },
                {
                    id: "main", name: LABEL, type: "line", data: sd.line, showSymbol: false, symbol: "circle", symbolSize: 6,
                    connectNulls: false, sampling: "lttb", lineStyle: { width: 2, color: C.line },
                    itemStyle: { color: C.line, borderColor: C.surface, borderWidth: 2 }, emphasis: { disabled: true }, z: 3,
                    markArea: { silent: true, label: { show: false }, data: [[{ yAxis: b[0], itemStyle: { color: "rgba(10,172,35,.07)" } }, { yAxis: b[1] }]].concat(zonesIncidents()) },
                    markLine: {
                        silent: true, symbol: "none", lineStyle: { type: "dashed", color: "#8a948c", width: 1 },
                        label: { position: "insideEndTop", color: C.muted, fontSize: 11, formatter: function (x) { return x.name + " " + num(x.value, dig) + " " + UNIT; } },
                        data: [{ yAxis: b[1], name: "max" }, { yAxis: b[0], name: "min" }],
                    },
                },
                { id: "out", type: "scatter", data: sd.out, symbolSize: 7, z: 4, silent: true, tooltip: { show: false }, itemStyle: { color: C.critical, borderColor: C.surface, borderWidth: 1.5 } },
                {
                    id: "sel", type: "scatter", data: [], symbolSize: 15, z: 6, silent: true, tooltip: { show: false },
                    itemStyle: { color: C.surface, borderColor: C.ink, borderWidth: 3 },
                    markLine: { silent: true, symbol: "none", label: { show: false }, lineStyle: { color: C.ink, width: 1, type: "solid", opacity: 0.45 }, data: [] },
                },
            ],
        };
    }

    function majSeries() {
        var sd = seriesData(), y = plageY(pointsVisibles());
        chart.setOption({
            yAxis: { min: y[0], max: y[1] },
            series: [
                { id: "env-lo", data: sd.envLo }, { id: "env-diff", data: sd.envDiff },
                { id: "main", data: sd.line, showSymbol: pointsVisibles().length < 120 }, { id: "out", data: sd.out },
            ],
        });
    }

    function vide(message) {
        chart.clear();
        chart.setOption({
            graphic: { type: "text", left: "center", top: "middle", style: { text: message, fill: C.muted, fontSize: 14, fontFamily: "IBM Plex Sans, sans-serif" } },
        });
    }

    /* ------------------------------------------------------------------ chargement */
    function qs(obj) {
        var u = new URLSearchParams();
        Object.keys(obj).forEach(function (k) { if (obj[k] != null && obj[k] !== "") { u.set(k, obj[k]); } });
        return u.toString();
    }
    function get(params) {
        return fetch(API + "?" + qs(params), { credentials: "same-origin", headers: { Accept: "application/json" } })
            .then(function (r) { if (!r.ok) { throw new Error(r.status); } return r.json(); });
    }

    function chargerPeriode(query) {
        S.query = query;
        var seq = ++S.seq;
        S.seqDetail++;
        majBoutonsPeriode();
        history.replaceState(null, "", "?" + qs(query));
        chart.showLoading("default", { text: "Chargement…", color: C.line, textColor: C.muted, maskColor: "rgba(255,254,250,.7)" });
        var p = Object.assign({ max: POINTS_PERIODE }, query);
        get(p).then(function (data) {
            if (seq !== S.seq) { return; }
            chart.hideLoading();
            S.base = data; S.pts = data.points; S.win = null; S.detail = null;
            $("f-debut").value = localInput(data.debut);
            $("f-fin").value = localInput(data.fin);
            majKpis(data.stats);
            $("lg-env").hidden = !data.pas_secondes;
            if (!data.points.length) {
                vide("Aucune mesure sur cet intervalle");
                S.sel = null; majInspecteur();
            } else {
                chart.setOption(optionComplete(), true);
                var dernier = -1;
                for (var i = S.pts.length - 1; i >= 0; i--) { if (valide(S.pts[i])) { dernier = i; break; } }
                selectionner(dernier, false);
            }
            majResume(); majCsv();
        }).catch(function () {
            if (seq !== S.seq) { return; }
            chart.hideLoading();
            vide("Impossible de charger les données. Réessaie.");
            $("summary").textContent = "Erreur de chargement.";
        });
    }

    var minuteurZoom = null;
    chart.on("datazoom", function () {
        clearTimeout(minuteurZoom);
        minuteurZoom = setTimeout(surZoom, 180);
    });

    function fenetreCourante() {
        /* étendue réelle de l'axe X après zoom (filterMode "none" : l'axe suit la fenêtre) */
        var d = S.base;
        try {
            var ext = chart.getModel().getComponent("xAxis", 0).axis.scale.getExtent();
            return [Math.max(d.debut, ext[0]), Math.min(d.fin, ext[1])];
        } catch (err) {
            var dz = chart.getOption().dataZoom[0], span = d.fin - d.debut;
            return [d.debut + span * (dz.start || 0) / 100, d.debut + span * (dz.end == null ? 100 : dz.end) / 100];
        }
    }

    function surZoom() {
        if (!S.base || !S.base.points.length) { return; }
        var w = fenetreCourante(), d = S.base;
        var complet = (w[1] - w[0]) >= (d.fin - d.debut) * 0.985;
        S.win = complet ? null : w;
        if (complet) {
            S.seqDetail++;
            if (S.pts !== d.points) { S.pts = d.points; S.detail = null; }
            majSeries(); majSelection(); majResume(); majCsv();
            return;
        }
        majSeries(); majResume(); majCsv();
        if (!d.pas_secondes) { return; } // déjà en mesures brutes
        var det = S.detail;
        if (det && w[0] >= det.debut && w[1] <= det.fin && (w[1] - w[0]) > (det.fin - det.debut) * 0.4) { return; }
        var marge = (w[1] - w[0]) * 0.25;
        var a = Math.max(d.debut, w[0] - marge), b = Math.min(d.fin, w[1] + marge);
        var seq = ++S.seqDetail;
        get({ debut: new Date(a).toISOString(), fin: new Date(b).toISOString(), max: POINTS_DETAIL }).then(function (data) {
            if (seq !== S.seqDetail || !S.win) { return; }
            S.detail = data;
            S.pts = fusion(S.base.points, data);
            majSeries(); majSelection(); majResume();
        }).catch(function () {});
    }

    /* ------------------------------------------------------------------ sélection d'un point */
    function selectionner(i, recentrer) {
        if (i < 0 || !valide(S.pts[i])) { return; }
        S.sel = S.pts[i][0];
        if (recentrer !== false && S.win && (S.sel < S.win[0] || S.sel > S.win[1])) {
            var w = S.win[1] - S.win[0], d = S.base;
            var a = Math.min(Math.max(d.debut, S.sel - w / 2), d.fin - w);
            chart.dispatchAction({ type: "dataZoom", dataZoomIndex: 0, startValue: a, endValue: a + w });
        }
        majSelection();
    }

    function majSelection() {
        if (S.sel == null || !S.pts.length) { majInspecteur(); return; }
        var i = indexProche(S.sel);
        if (i < 0) { majInspecteur(); return; }
        var p = S.pts[i];
        S.sel = p[0];
        chart.setOption({ series: [{ id: "sel", data: [[p[0], p[COL.val]]], markLine: { data: [{ xAxis: p[0] }] } }] });
        majInspecteur(i);
    }

    function majInspecteur(i) {
        var vide = i == null || i < 0;
        $("pt").hidden = vide;
        $("pt-empty").hidden = !vide;
        if (vide) { return; }
        var p = S.pts[i], v = p[COL.val], b = seuils(), dig = METRIC === "temp" ? 1 : 0;
        $("pt-date").textContent = fmtLong.format(new Date(p[0]));
        $("pt-val").textContent = num(v, 1);
        var st = $("pt-status");
        if (v > b[1]) {
            st.innerHTML = '<span class="status status-critical">▲ Trop haute</span>';
            $("pt-ecart").textContent = "+" + num(v - b[1], 1) + " " + UNIT + " au-dessus du max (" + num(b[1], dig) + ")";
        } else if (v < b[0]) {
            st.innerHTML = '<span class="status status-critical">▼ Trop basse</span>';
            $("pt-ecart").textContent = num(b[0] - v, 1) + " " + UNIT + " sous le min (" + num(b[0], dig) + ")";
        } else {
            st.innerHTML = '<span class="status status-good">✓ Dans la plage</span>';
            var dmin = v - b[0], dmax = b[1] - v;
            $("pt-ecart").textContent = "marge " + num(Math.min(dmin, dmax), 1) + " " + UNIT + " avant le seuil " + (dmax < dmin ? "max" : "min");
        }
        var n = p[N] || 1;
        $("pt-agg-row").hidden = false;
        $("pt-agg").textContent = n > 1
            ? "moyenne de " + entier(n) + " mesures · min " + num(p[COL.lo], 1) + " · max " + num(p[COL.hi], 1)
            : "mesure brute";
        var valides = 0, rang = 0;
        for (var k = 0; k < S.pts.length; k++) { if (valide(S.pts[k])) { valides++; if (k <= i) { rang = valides; } } }
        $("pt-pos").textContent = entier(rang) + " / " + entier(valides);
    }

    function naviguer(action, rapide) {
        if (!S.pts.length) { return; }
        var i = S.sel == null ? -1 : indexProche(S.sel), pts = S.pts, k, pas = rapide ? 10 : 1;
        if (action === "first" || action === "last") {
            var r = action === "first" ? pts.map(function (_, j) { return j; }) : pts.map(function (_, j) { return pts.length - 1 - j; });
            for (k = 0; k < r.length; k++) { if (valide(pts[r[k]])) { return selectionner(r[k]); } }
            return;
        }
        if (action === "prev" || action === "next") {
            var dir = action === "next" ? 1 : -1, trouves = 0, cible = i;
            for (k = i + dir; k >= 0 && k < pts.length; k += dir) {
                if (valide(pts[k])) { cible = k; trouves++; if (trouves >= pas) { break; } }
            }
            return selectionner(cible);
        }
        if (action === "next-out" || action === "prev-out") {
            var d2 = action === "next-out" ? 1 : -1;
            for (k = i + d2; k >= 0 && k < pts.length; k += d2) {
                if (valide(pts[k]) && horsPlage(pts[k][COL.val])) { return selectionner(k); }
            }
            flash(d2 > 0 ? "Aucun écart après ce point." : "Aucun écart avant ce point.");
        }
    }

    function flash(msg) {
        var s = $("summary"), ancien = s.textContent;
        s.textContent = msg;
        s.classList.add("is-flash");
        setTimeout(function () { s.classList.remove("is-flash"); majResume(); }, 1600);
        return ancien;
    }

    chart.getZr().on("click", function (e) {
        if (!S.pts.length || !chart.containPixel({ gridIndex: 0 }, [e.offsetX, e.offsetY])) { return; }
        var t = chart.convertFromPixel({ gridIndex: 0 }, [e.offsetX, e.offsetY])[0];
        selectionner(indexProche(t), false);
        el.focus({ preventScroll: true });
    });

    el.addEventListener("keydown", function (e) {
        var map = { ArrowRight: "next", ArrowLeft: "prev", Home: "first", End: "last" };
        if (map[e.key]) { e.preventDefault(); naviguer(map[e.key], e.shiftKey); return; }
        if (e.key === "+" || e.key === "=") { e.preventDefault(); zoomer(0.5); }
        if (e.key === "-") { e.preventDefault(); zoomer(2); }
        if (e.key === "0") { e.preventDefault(); zoomer(0); }
    });

    document.querySelectorAll("[data-nav]").forEach(function (b) {
        b.addEventListener("click", function () { naviguer(b.getAttribute("data-nav"), false); });
    });

    /* ------------------------------------------------------------------ zoom */
    function zoomer(facteur) {
        if (!S.base || !S.base.points.length) { return; }
        var d = S.base;
        if (!facteur) { chart.dispatchAction({ type: "dataZoom", dataZoomIndex: 0, start: 0, end: 100 }); return; }
        var w = fenetreCourante();
        var centre = S.sel != null && S.sel >= w[0] && S.sel <= w[1] ? S.sel : (w[0] + w[1]) / 2;
        var larg = Math.min(d.fin - d.debut, Math.max(60000, (w[1] - w[0]) * facteur));
        var a = Math.min(Math.max(d.debut, centre - larg / 2), d.fin - larg);
        chart.dispatchAction({ type: "dataZoom", dataZoomIndex: 0, startValue: a, endValue: a + larg });
    }
    $("z-in").addEventListener("click", function () { zoomer(0.5); });
    $("z-out").addEventListener("click", function () { zoomer(2); });
    $("z-reset").addEventListener("click", function () { zoomer(0); });
    $("png").addEventListener("click", function () {
        var a = document.createElement("a");
        a.href = chart.getDataURL({ type: "png", pixelRatio: 2, backgroundColor: "#ffffff" });
        a.download = GRANDEUR + "_" + localInput(Date.now()).replace(/[:T]/g, "-") + ".png";
        document.body.appendChild(a); a.click(); a.remove();
    });

    /* ------------------------------------------------------------------ résumé, KPI, CSV */
    function libellePas(pas) {
        if (!pas) { return "mesures brutes"; }
        if (pas < 60) { return "moyenne par " + pas + " s"; }
        if (pas < 3600) { return "moyenne par " + pas / 60 + " min"; }
        if (pas < 86400) { return "moyenne par " + pas / 3600 + " h"; }
        return "moyenne par jour";
    }

    function majResume() {
        var d = S.base;
        if (!d) { return; }
        var t = "Du " + fmtCourt.format(new Date(d.debut)) + " au " + fmtCourt.format(new Date(d.fin)) +
            " · " + entier(d.stats.nombre || 0) + " mesure" + ((d.stats.nombre || 0) > 1 ? "s" : "");
        if (S.win) {
            var pasVue = S.detail && S.pts !== d.points ? S.detail.pas_secondes : d.pas_secondes;
            t += "  —  Vue zoomée : " + fmtCourt.format(new Date(S.win[0])) + " → " + fmtCourt.format(new Date(S.win[1])) + " (" + libellePas(pasVue) + ")";
        } else if (d.points.length) {
            t += " · " + libellePas(d.pas_secondes);
        }
        $("summary").textContent = t;
    }

    function majKpis(st) {
        var dig = METRIC === "temp" ? 1 : 0, k = METRIC;
        function set(nom, html) { var e = root.querySelector('[data-kpi="' + nom + '"]'); if (e) { e.innerHTML = html; } }
        var u = "<small>" + UNIT + "</small>";
        if (!st || !st.nombre) {
            ["moy", "min", "max", "conf", "tcm", "n"].forEach(function (x) { set(x, "–"); });
            $("kpi-meter").firstElementChild.style.width = "0";
            return;
        }
        set("moy", num(st[k + "_moy"], dig) + u);
        set("min", num(st[k + "_min"], dig) + u);
        set("max", num(st[k + "_max"], dig) + u);
        var conf = st["conformite_" + k];
        set("conf", num(conf, 1) + "<small>%</small>");
        var m = $("kpi-meter");
        m.className = "meter" + (conf < 90 ? " is-low" : conf < 99 ? " is-mid" : "");
        m.firstElementChild.style.width = conf.toFixed(0) + "%";
        set("tcm", num(st.temp_tcm, 1) + u);
        set("n", entier(st.nombre));
    }

    function majCsv() {
        var d = S.base, a = $("csv");
        if (!d) { return; }
        var w = S.win || [d.debut, d.fin];
        a.href = CSV + "?" + qs({ grandeur: GRANDEUR, debut: new Date(w[0]).toISOString(), fin: new Date(w[1]).toISOString() });
        $("csv-label").textContent = S.win ? "Exporter la vue zoomée (CSV)" : "Exporter CSV";
        a.title = "Export " + LABEL.toLowerCase() + " du " + fmtCourt.format(new Date(w[0])) + " au " + fmtCourt.format(new Date(w[1]));
        a.classList.toggle("is-disabled", !d.points.length);
    }

    /* ------------------------------------------------------------------ choix de l'intervalle */
    function majBoutonsPeriode() {
        document.querySelectorAll("#quick [data-periode]").forEach(function (b) {
            b.setAttribute("aria-current", S.query.periode === b.getAttribute("data-periode") ? "true" : "false");
        });
    }
    document.querySelectorAll("#quick [data-periode]").forEach(function (b) {
        b.addEventListener("click", function () {
            var code = b.getAttribute("data-periode");
            chargerPeriode(code === "tout" ? { periode: "tout" } : { periode: code, ancre: "derniere" });
        });
    });
    $("range-form").addEventListener("submit", function (e) {
        e.preventDefault();
        var a = $("f-debut").value, b = $("f-fin").value;
        if (!a || !b) { return; }
        if (a > b) { var t = a; a = b; b = t; }
        chargerPeriode({ debut: a, fin: b });
    });

    window.addEventListener("resize", function () { chart.resize(); });

    /* ------------------------------------------------------------------ démarrage */
    var u = new URLSearchParams(location.search);
    if (u.get("debut") && u.get("fin")) {
        chargerPeriode({ debut: u.get("debut"), fin: u.get("fin") });
    } else {
        var per = u.get("periode") || "24h";
        chargerPeriode(per === "tout" ? { periode: "tout" } : { periode: per, ancre: "derniere" });
    }
})();

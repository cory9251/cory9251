/* Shared chunked video uploader for the funnel pages: hcobSendVideo(apiBase, reqId, token, file, onPct) -> Promise<boolean> */
(function () {
  var CHUNK = 4 * 1024 * 1024;
  function retry(fn, n) {
    return fn().catch(function (e) { if (n <= 0) throw e; return new Promise(function (r) { setTimeout(r, 1200); }).then(function () { return retry(fn, n - 1); }); });
  }
  function json(r) { return r.json().catch(function () { return {}; }).then(function (d) { if (!r.ok || d.ok === false) throw new Error(d.detail || "upload"); return d; }); }
  window.hcobIsVideo = function (f) { return !!f && (/^video\//.test(f.type || "") || /\.(mov|mp4|m4v|3gp|webm|mkv|avi)$/i.test(f.name || "")); };
  window.hcobSendVideo = function (api, reqId, token, file, onPct) {
    var base = api + "/quote/" + reqId + "/upload";
    return fetch(base + "/init", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ token: token, filename: file.name || "video.mp4", size: file.size, content_type: file.type || null }) })
      .then(json)
      .then(function (d) {
        var total = Math.max(1, Math.ceil(file.size / CHUNK)), i = 0;
        function next() {
          if (i >= total) return Promise.resolve();
          var idx = i; i += 1;
          return retry(function () {
            var fd = new FormData(); fd.append("token", token); fd.append("chunk", file.slice(idx * CHUNK, Math.min(file.size, (idx + 1) * CHUNK)), "part");
            return fetch(base + "/" + d.upload_id + "/chunk?index=" + idx, { method: "POST", body: fd }).then(function (r) { if (!r.ok) throw new Error("chunk"); });
          }, 3).then(function () { if (onPct) onPct(Math.round((idx + 1) / total * 100)); return next(); });
        }
        return next().then(function () {
          return retry(function () {
            return fetch(base + "/" + d.upload_id + "/complete", { method: "POST", headers: { "Content-Type": "application/json" },
              body: JSON.stringify({ token: token, total_chunks: total }) }).then(json);
          }, 2);
        });
      })
      .then(function () { return true; })
      .catch(function () { return false; });
  };
})();

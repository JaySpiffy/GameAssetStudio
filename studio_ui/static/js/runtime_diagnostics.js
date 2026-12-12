(() => {
  const el = id => document.getElementById(id);
  el("runtimeDoctorClose").onclick = () => el("runtimeDoctorDialog").close();
  el("runtimeDoctorBtn").onclick = async () => {
    el("runtimeDoctorDialog").showModal();
    el("runtimeDoctorStatus").textContent = "Checking shared storage and local services…";
    el("runtimeDoctorChecks").replaceChildren();
    el("runtimeDoctorDetails").textContent = "";
    try {
      const response = await fetch("/api/doctor");
      if (!response.ok) throw new Error("Setup check could not complete. Check the Studio service.");
      const data = await response.json();
      el("runtimeDoctorStatus").textContent = data.ok ? "Shared storage and connection checks passed. Model requirements depend on the selected workflow." : "Setup needs attention before local generation.";
      for (const check of data.checks) {
        const li = document.createElement("li");
        const status = check.status === "unknown" ? "Unknown" : check.deferred ? "Deferred" : check.ok ? "Passed" : check.blocking === false ? "Advisory" : "Failed";
        li.textContent = `${status}: ${check.check.replaceAll("_", " ")}${check.ok ? "" : " — " + check.message}`;
        el("runtimeDoctorChecks").append(li);
      }
      const build = data.runtime_build;
      if (data.audio) {
        const li = document.createElement("li");
        li.textContent = `Audio service: ${data.audio.service_status}. Neural engine weights, dependencies and licence conditions are listed below; presence does not prove a successful model load.`;
        el("runtimeDoctorChecks").append(li);
        for (const [name, engine] of Object.entries(data.audio.engines || {})) {
          const row = document.createElement("li");
          const ready = engine.readiness || {};
          row.textContent = `${name}: ${ready.status || 'unknown'} — weights: ${ready.weights?.status || 'unknown'}; dependencies: ${ready.dependencies?.status || 'unknown'}; licence: ${ready.license?.status || 'unknown'}`;
          el("runtimeDoctorChecks").append(row);
        }
      }
      if (build.server_restart_required || build.worker_restart_required) {
        const li = document.createElement("li");
        li.textContent = build.server_restart_required ? "Studio code changed on disk. Restart Studio when jobs are idle." : "The worker will refresh before its next job.";
        el("runtimeDoctorChecks").append(li);
      }
      el("runtimeDoctorDetails").textContent = JSON.stringify({build, models: data.models, audio: data.audio}, null, 2);
    } catch (error) {
      el("runtimeDoctorStatus").textContent = error.message;
    }
  };
})();
